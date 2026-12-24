"""
Overengineering signs in finished code: scaffolding that outlived its reason.

Search: overengineering signs in finished code, scaffolding that outlived its reason, wrappers and dead options audit
Documentation: code_overengineering

    PYTHONPATH=.clacoto/core python -m code_.code_overengineering src            # the whole tree
    PYTHONPATH=.clacoto/core python -m code_.code_overengineering a.py b.py      # a batch of files

New code is rarely written "for growth" — edits are what make it over-complicated. There
were three implementations, two were removed, but the abstraction stayed; there were two
modes, nobody enables the second anymore, but the parameter and the branch for it live on;
a function was renamed and the old name was kept as a wrapper "just in case". Each such
trace is harmless on its own and looks like part of the design — the reader builds a
reasoning on it ("there must be several implementations here") and spends time on machinery
that no longer exists.

That is why the tool looks at **the whole file, not the diff**: the review gate
(`claude_hook_gate_code_review`) calls it by the batch files, and an agent who entered an
old file for a single line sees the remains of past edits around it.

## The signs — only those that are decidable without context

| kind | what is found | why it is overengineering |
|------|---------------|---------------------------|
| `passthrough` | a function that only forwards its parameters to another one | an extra name: a second entrance to the same thing |
| `fixed_param` | a private function with a parameter that has a default, and the calls never change it or always pass the same value | variability that no longer exists |
| `single_impl` | an abstract class (ABC / Protocol / stubs only) with ≤1 heir | an abstraction over a single case |
| `class_as_function` | a class made of `__init__` and one method | state for the sake of a single call |

⚠⚠ `fixed_param` judges **private functions only**. For a private one the callers live in
its own file — the conclusion is exact; for a public one they may be in any project the
layer is plugged into, and "nobody passes it here" means nothing (the same reason as
`code_dead --private`).

⚠ `single_impl` searches heirs by text over `root` (`class X(...Base...)`), not by a graph:
registration through a registry, `type()`, or a config will fool it. That is why it is a
candidate.

PHP is handled by the neighbour `code_overengineering_php` (nikic/php-parser from the
project's vendor, the same signs except `class_as_function`). If `php` or the parser is not
found — the report has a `skipped` row, not a quiet "clean". JS and others —
`rule/code_structure.md` §6, looked at by whoever made the edit.

## What is deliberately absent here

"Too many layers", "a factory for a factory's sake", "a config nobody changes" — these are
judgement questions: a machine without context will give more false finds than true ones,
and a false "simplify" costs more than silence — it gets carried out.
"""
import argparse
import ast
import re
from pathlib import Path

from clacoto.code_.code_overengineering_php import code_overengineering_php

CODE_OVERENGINEERING_SKIP = ('node_modules', '.git', 'dist', 'build', 'vendor', '.venv', 'venv',
                             '__pycache__', '.mypy_cache')
CODE_OVERENGINEERING_ABSTRACT_BASES = ('ABC', 'Protocol', 'ABCMeta')


def code_overengineering(paths, root=None) -> list[dict]:
    """Find scaffolding that outlived its reason in files: wrappers, dead options, abstractions over a single case.

    Search: find overengineering in files, wrappers over a single case, dead options and premature abstractions

    Args:
        paths: `.py`/`.php` paths or directories; a directory is walked entirely.
        root: where to look for heirs of `single_impl`; empty — the common root of `paths`.

    Returns:
        list[dict]: {'kind', 'file', 'line', 'name', 'hint'} per files and lines.
            Empty — no signs were found (and not "there is no over-complication":
            judgement questions the tool does not decide, see the module docstring).

    ⚠ An unreadable or unparseable file is skipped silently — the findings from the rest
    matter more than falling on one (the gate calls this on every batch of edits).
    """
    files = code_overengineering_files(paths)
    php_files = code_overengineering_files(paths, ('.php',))
    base = Path(root) if root else _common_root(files + php_files)
    texts = {}              # root texts for heir search — read once, lazily
    out = []

    for spot in files:
        try:
            tree = ast.parse(spot.read_text(encoding='utf-8'))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue

        out.extend(dict(one, file=str(spot)) for one in _passthrough(tree))
        out.extend(dict(one, file=str(spot)) for one in _fixed_param(tree))
        out.extend(dict(one, file=str(spot)) for one in _class_as_function(tree))
        out.extend(dict(one, file=str(spot)) for one in _single_impl(tree, base, texts))

    php_found, php_skip = code_overengineering_php(php_files, base)
    out.extend(php_found)

    if php_skip:
        out.append({'kind': 'skipped', 'file': str(base), 'line': 0, 'name': f'{len(php_files)} .php',
                    'hint': php_skip})

    return sorted(out, key=lambda one: (one['file'], one['line'], one['kind']))


def code_overengineering_files(paths, suffixes=('.py',)) -> list:
    """Files with the wanted extensions from a list of paths; directories — a walk without the service ones (vendor and so on).

    Search: files with wanted extensions from paths, skip vendor and service dirs when collecting, which files to audit
    """
    out = []

    for one in paths or []:
        spot = Path(one)

        if spot.is_dir():
            out.extend(p for p in sorted(spot.rglob('*'))
                       if p.suffix in suffixes and p.is_file()
                       and not any(part in CODE_OVERENGINEERING_SKIP
                                   for part in p.relative_to(spot).parts))
        elif spot.suffix in suffixes and spot.is_file():
            out.append(spot)

    return out


def code_overengineering_format(found) -> str:
    """A report in words by files. Empty — `No signs were found.`

    Search: overengineering report by files, no signs were found message, render the audit
    """
    if not found:
        return 'No signs were found.'

    out = [f'Candidates: {len(found)}.']
    file_now = ''

    for one in found:
        if one['file'] != file_now:
            file_now = one['file']
            out.append(f'\n── {file_now}')

        out.append(f"   {one['line']:>5}  {one['kind']:17} {one['name']} — {one['hint']}")

    out.append('\n⚠ These are candidates: a wrapper can be a public name for compatibility, '
               'an abstraction — a boundary of someone else\'s format. Keep it — put the reason in the docstring.')

    return '\n'.join(out)


def main() -> int:
    """CLI: the exit code — the number of findings (0 — clean).

    Search: overengineering audit from the command line, run the overengineering check as cli, exit code counts findings
    """
    ap = argparse.ArgumentParser(description='Overengineering signs in finished code.')
    ap.add_argument('paths', nargs='*', default=['.'], help='files or directories')
    ap.add_argument('--root', default=None, help='where to look for heirs of abstractions')
    ns = ap.parse_args()

    found = code_overengineering(ns.paths, ns.root)
    print(code_overengineering_format(found))

    return min(len(found), 100)




def _common_root(files) -> Path:
    """The common directory of the files — the heirs are searched there."""
    if not files:
        return Path('.')

    parents = [set(p.resolve().parents) for p in files]
    common = set.intersection(*parents)

    return max(common, key=lambda p: len(p.parts)) if common else Path('.')


def _passthrough(tree) -> list:
    """Functions whose body is a single `return f(...)` with their own parameters in order."""
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.decorator_list:
            continue

        if node.name.startswith('__') and node.name.endswith('__'):
            continue           # protocol (`__aexit__` → nested object) — not a second name

        body = _body(node)

        if len(body) != 1 or not isinstance(body[0], ast.Return):
            continue

        call = body[0].value
        call = call.value if isinstance(call, ast.Await) else call

        if not isinstance(call, ast.Call):
            continue

        if isinstance(call.func, ast.Name) and call.func.id.startswith('_'):
            continue           # a public door to its own private implementation — code_structure.md §4, not an extra layer

        params = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                  if a.arg not in ('self', 'cls')]
        passed = [a.id for a in call.args if isinstance(a, ast.Name)]
        passed += [k.value.id for k in call.keywords if isinstance(k.value, ast.Name)]
        extra = len(call.args) + len(call.keywords) - len(passed)

        if params and passed == params and not extra:
            out.append({'kind': 'passthrough', 'line': node.lineno, 'name': node.name,
                        'hint': f'only forwards the parameters to `{ast.unparse(call.func)}` — '
                                'a second name for one action'})

    return out


def _fixed_param(tree) -> list:
    """Private function parameters that the calls in the file never change or pass with one value."""
    calls = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name:
                calls.setdefault(name, []).append(node)

    out = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        if not node.name.startswith('_') or node.name.startswith('__') or node.name not in calls:
            continue

        out.extend(_fixed_param_of(node, calls[node.name]))

    return out


def _fixed_param_of(func, calls) -> list:
    """`fixed_param` findings for one function across all its calls."""
    positional = [a.arg for a in func.args.posonlyargs + func.args.args]
    offset = 1 if positional[:1] in (['self'], ['cls']) else 0
    defaults = dict(zip(positional[len(positional) - len(func.args.defaults):], func.args.defaults))
    defaults.update({a.arg: d for a, d in zip(func.args.kwonlyargs, func.args.kw_defaults) if d is not None})
    out = []

    for param, default in defaults.items():
        if isinstance(default, ast.Constant) and default.value is None:
            continue           # `argv=None` and the like — a substitution point for tests, they live in another file

        index = positional.index(param) - offset if param in positional else None
        values = []

        for call in calls:
            if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                values = None          # *args / **kwargs — cannot see what is passed
                break

            given = next((k.value for k in call.keywords if k.arg == param), None)

            if given is None and index is not None and 0 <= index < len(call.args):
                given = call.args[index]

            if given is not None:
                values.append(_literal(given))

        if values is None:
            continue

        if not values:
            out.append({'kind': 'fixed_param', 'line': func.lineno, 'name': f'{func.name}({param})',
                        'hint': f'none of the {len(calls)} calls changes the default '
                                f'`{ast.unparse(default)}` — an option with no user'})
        elif len(values) == len(calls) > 1 and len(set(values)) == 1 and values[0] is not None:
            out.append({'kind': 'fixed_param', 'line': func.lineno, 'name': f'{func.name}({param})',
                        'hint': f'all {len(calls)} calls pass `{values[0]}` — '
                                'the parameter distinguishes nothing'})

    return out


def _class_as_function(tree) -> list:
    """Classes that besides `__init__` have exactly one method and no inheritance."""
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.bases or node.decorator_list:
            continue

        methods = [m for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
        names = {m.name for m in methods}
        others = [m for m in methods if m.name != '__init__']

        if '__init__' in names and len(others) == 1 and not others[0].name.startswith('__'):
            out.append({'kind': 'class_as_function', 'line': node.lineno, 'name': node.name,
                        'hint': f'`__init__` + `{others[0].name}` — a function would have been enough'})

    return out


def _single_impl(tree, base, texts) -> list:
    """The file's abstract classes that turned out to have no more than one heir across the root."""
    out = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or not _is_abstract(node):
            continue

        heirs = _heirs(node.name, base, texts)

        if len(heirs) <= 1:
            who = f'the only one — `{heirs[0]}`' if heirs else 'none'
            out.append({'kind': 'single_impl', 'line': node.lineno, 'name': node.name,
                        'hint': f'abstraction, heirs: {who}'})

    return out


def _is_abstract(node) -> bool:
    """ABC / Protocol by bases, or all methods are stubs (`...`, `pass`, `raise NotImplementedError`)."""
    bases = {ast.unparse(b).split('.')[-1].split('[')[0] for b in node.bases}
    bases |= {ast.unparse(k.value).split('.')[-1] for k in node.keywords if k.arg == 'metaclass'}

    if bases & set(CODE_OVERENGINEERING_ABSTRACT_BASES):
        return True

    methods = [m for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]

    return bool(methods) and all(_is_stub(m) for m in methods)


def _is_stub(func) -> bool:
    """The method body is a stub without behaviour."""
    body = _body(func)

    if len(body) != 1:
        return False

    one = body[0]

    # ⚠ `pass` does not count as a stub: a class made of `pass` alone is a deliberate
    # null-object ("quiet" logger, empty handler), not an abstraction.
    if isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant) and one.value.value is Ellipsis:
        return True

    return isinstance(one, ast.Raise) and 'NotImplementedError' in ast.unparse(one)


def _heirs(name, base, texts) -> list:
    """Class names under `base` that have `name` among their bases (text search)."""
    pattern = re.compile(r'^\s*class\s+(\w+)\s*\(([^)]*\b' + re.escape(name) + r'\b[^)]*)\)', re.M)
    out = []

    if not texts:
        for spot in code_overengineering_files([base]):
            try:
                texts[spot] = spot.read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError):
                continue

    for text in texts.values():
        if name in text:
            out.extend(m.group(1) for m in pattern.finditer(text) if m.group(1) != name)

    return sorted(set(out))


def _literal(node):
    """The text of a literal (number, string, tuple of constants) or None — the value is not visible from the call.

    ⚠ "All calls pass the same" is judged only for literals: the same variable name in
    three places — three different values.
    """
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None

    return ast.unparse(node)


def _body(func) -> list:
    """The function body without the docstring."""
    body = list(func.body)

    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]

    return body


def _call_name(call) -> str:
    """The name of the callee: `f(...)` → f, `self.f(...)` / `x.f(...)` → f."""
    if isinstance(call.func, ast.Name):
        return call.func.id

    return call.func.attr if isinstance(call.func, ast.Attribute) else ''


if __name__ == '__main__':
    raise SystemExit(main())
