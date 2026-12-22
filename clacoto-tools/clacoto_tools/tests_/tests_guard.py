"""
Acceptance guard that does not catch its own explanations.

Search: acceptance guard without its own explanations, assert on code ignoring comments and docstrings, guard that the code really calls
Documentation: tests_panel

An acceptance guard is a test that watches not behaviour but structure: "the rule
lives in one place", "this regex did not come back", "the transition stands before the call".
It is written by substring search, and that is where it breaks: **the name of the removed rule
is named in a comment next to the replacement** — otherwise the next reader will not understand
why it is so — and the search finds the explanation instead of the return.

Measured: three times in one session. The test searched for `_telegram_notify_login`,
`initiative`, `<think>.*?</think>` — and each time went red on a comment
that itself explained the edit.

## What it answers

| | the question it answers |
|---|---|
| `tests_guard_code()` | "is this in the code at all" — without comments and docstrings |
| `tests_guard_calls()` | "is it called" — by parsing calls |
| `tests_guard_kwargs()` | "how exactly is it called" — with which arguments |
| `tests_guard_text()` | the same for non-Python: SQL, markup, styles |

⚠ **Choose by the question, not by convenience.** `tests_guard_code` removes
explanations, but sees a function declared nearby — it is code. Asking "is the handler
subscribed" must go to `tests_guard_calls`: a name declared and not
called does not exist for it. Measurement on a live case:

    by substring search : True   ← false alarm, the name is in a comment
    tests_guard_code   : True   ← honest: the function is declared nearby
    tests_guard_calls  : False  ← correct answer: not subscribed

## ⚠ String literals stay

The temptation to throw out strings too is great, but the sought thing often **is a string**: a regex,
a variable name in a prompt, a piece of SQL. Remove them — the guard will stop seeing even
a returned rule. So comments and docstrings go, and literals live.

## ⚠ This is not about behaviour

The acceptance guard complements the work check, it does not replace it. It answers "the rule
is in place", and only that; whether it does the right thing — an ordinary test knows.
"""
import argparse
import ast
import inspect
import re
import sys
import textwrap
from pathlib import Path

# Comments stripped from non-Python text: SQL, JS, markup.
# ⚠ `#` is also a MySQL comment, but in CSS it is a color and in markup an anchor;
# so it is stripped only where it stands at the start of a line. `--` has no such
# neighbour, so it is stripped even mid-line (an SQL comment).
TESTS_GUARD_COMMENT_RE = (
    (re.compile(r'/\*.*?\*/', re.S), ' '),
    (re.compile(r'<!--.*?-->', re.S), ' '),
    (re.compile(r'^\s*#.*$', re.M), ''),
    (re.compile(r'(?<!<)--.*$', re.M), ''),
    (re.compile(r'(?<![:\w])//.*$', re.M), ''),
)


def tests_guard_code(target) -> str:
    """
    Acceptance guard: code without comments and docstrings, search by substring.

    Search: assert on code without comments, substring search in the executable code only, acceptance check ignores docstrings

    Args:
        target: a function, class, module or file path.

    Returns:
        The source with comments and docstrings removed. Literals intact.

    Raises:
        ValueError: the source cannot be read or parsed.

    ⚠ Exactly docstrings, not "the first line": nested functions and classes have
    their own, and the explanation most often lies right there.
    """
    try:
        tree = ast.parse(_source_of(target))
    except SyntaxError as err:
        # outward — only ValueError: on "cannot read" it is raised by `_source_of`,
        # and on "cannot parse" the docstring promises the same
        raise ValueError(f'source cannot be parsed: {err}') from err

    for node in ast.walk(tree):
        body = getattr(node, 'body', None)
        if not isinstance(body, list):
            continue
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            body.pop(0)

    return ast.unparse(tree)


def tests_guard_calls(target) -> set:
    """
    Which functions are really called inside.

    Search: which functions are really called inside, assert the call list of the code, does this code actually call the function

    Args:
        target: a function, class, module or file path.

    Returns:
        Called names: `foo`, `obj.method` — as written in the code.

    ⚠ By parsing calls, not by name search: mentioning a function in a comment,
    string or docstring is not the same as calling it. That is exactly what event
    subscription guards went red on.
    """
    out = set()
    for node in ast.walk(ast.parse(_source_of(target))):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        if name:
            out.add(name)

    return out


def tests_guard_kwargs(target, call: str = '') -> dict:
    """
    With which named arguments functions are called.

    Search: named arguments the call passes, assert kwargs of a call inside code, did the call pass the flag

    Args:
        target: where to look.
        call: only this call; empty — all.

    Returns:
        `{call name: {argument: value text}}`.

    ⚠ Needed where **how** it was called matters, not what: `mail=True` versus
    `initiative=…` — different prompt branches, and only here can they be told apart.
    """
    out = {}
    for node in ast.walk(ast.parse(_source_of(target))):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node.func)
        if not name or (call and name != call):
            continue
        got = {kw.arg: ast.unparse(kw.value) for kw in node.keywords if kw.arg}
        if got:
            out.setdefault(name, {}).update(got)

    return out


def tests_guard_text(text: str) -> str:
    """
    Text without comments — for non-Python: SQL, markup, styles.

    Search: strip comments from non python text, guard sql markup styles without comments, comment free view of any text

    Args:
        text: file content.

    Returns:
        The same, but without `--`, `#` at line start, `/* */`, `<!-- -->` and `//`.

    ⚠ There is no parsing here, only crossing out: fully parsing markup
    costs more than the guard is worth. So the rule is reversed — **in comments next
    to such a check the sought thing is written in words**, not as it looks in code.
    """
    out = str(text)
    for pattern, repl in TESTS_GUARD_COMMENT_RE:
        out = pattern.sub(repl, out)

    return out


def _source_of(target) -> str:
    """Source of the target: a path, module, class or function."""
    if isinstance(target, (str, Path)):
        path = Path(target)
        if path.exists():
            return path.read_text(encoding='utf-8')
        raise ValueError(f'no such file: {target}')

    try:
        return textwrap.dedent(inspect.getsource(target))
    except (OSError, TypeError) as err:
        raise ValueError(f'source cannot be read: {err}') from err


def _call_name(node) -> str:
    """Name of the called: `foo`, `mod.foo`, `obj.method`."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)

        return f'{parent}.{node.attr}' if parent else node.attr

    return ''


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Code without explanations: for acceptance guards.')
    parser.add_argument('command', choices=['code', 'calls', 'kwargs', 'text'])
    parser.add_argument('path', help='file')
    parser.add_argument('--call', default='', help='for kwargs: only this call')
    args = parser.parse_args()

    try:
        if args.command == 'code':
            print(tests_guard_code(args.path))
        elif args.command == 'calls':
            print('\n'.join(sorted(tests_guard_calls(args.path))))
        elif args.command == 'kwargs':
            for name, kw in sorted(tests_guard_kwargs(args.path, args.call).items()):
                print(f'{name}: ' + ', '.join(f'{k}={v}' for k, v in sorted(kw.items())))
        else:
            print(tests_guard_text(Path(args.path).read_text(encoding='utf-8')))
    except (ValueError, SyntaxError) as err:
        raise SystemExit(f'error: {err}')
