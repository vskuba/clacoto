"""CSS as code: whether it reaches the browser whole, and where it got lost if not.

Search: css parse check, broken css file, unclosed css comment, css brace check
Documentation: css_check

The neighbor is `js_check`: that one is about the browser's JS parsing, this one
about the browser's CSS parsing. The need for a separate tool is the same and for
the same reason: **CSS has no exceptions**. A broken file does not crash — the
browser's parser throws away what it did not understand and moves on. No console
error, no journal entry, not a line in devtools: the rule simply did not apply.

The measured case the module was written for. Comment text ran past its `/* … */`:

    ...the edit in it changes every panel of the ecosystem. *​/
       ⚠ No width ceiling: the city grid... *​/
    .data-page { width: 100%; padding: 24px 20px; }

The parser swallowed `.data-page` whole. The page stood past the screen with no
scroll, `getComputedStyle` showed `padding: 0px` though `24px 20px` was set, and
for a week the search looked in the wrong place — in the frame's container.

## ⚠ What is looked for, and what is not

What is looked for are **parse breakages** after which the browser loses rules:
an unclosed comment, `*/` with no opening, an unclosed or extra brace. This is
not a linter: nothing here about unknown properties, ordering, or vendor
prefixes — stylelint does those, and it requires node and a config.

The check is our own rather than a third-party library for exactly that reason:
one concern, zero dependencies, works where everything else in the layer works.

## ⚠⚠ Strings and comments are parsed in one pass

Not one after the other: `content: "/*"` is a valid string, and `/* "unclosed
quote */` is a valid comment. Parse them in two passes and each one lies at the
other's input. The same pitfall is documented for `sql_split`
(`docs/sql_split.md`) — there a copy that knew nothing of comments diverged from
one that did across 136 of 232 migration files.
"""
import argparse
from pathlib import Path

# How many source characters to show at the breakage: a line stays visible whole,
# and we do not drag a minified file's wall into the output.
CSS_CHECK_CHUNK = 120


def css_check(path) -> dict:
    """Whether the CSS reaches the browser whole; where it is lost if not.

    Search: is the css intact, find broken css rules, css parse breakage

    Args:
        path: path to a `.css`.

    Returns:
        {'intact': bool, 'what': 'what is broken' or '', 'where': 'file:line',
         'chunk': a source piece at the breakage, 'rules': how many rules
         parsed}: in a whole file `what`/`where`/`chunk` are empty.

    ⚠ `rules` is more useful than it looks: a file can be "whole" and nearly
    empty — if rules suddenly halved, look not here but in whatever builds it.
    """
    path = Path(path)
    text = path.read_text(encoding='utf-8', errors='replace')
    found = _css_scan(text)

    if not found:
        return {'intact': True, 'what': '', 'where': '', 'chunk': '',
                'rules': _css_rules(text)}

    what, at = found

    return {'intact': False, 'what': what,
            'where': f'{path}:{1 + text.count(chr(10), 0, at)}',
            'chunk': _css_chunk(text, at), 'rules': _css_rules(text)}


def css_check_tree(root, pattern: str = '*.css') -> list:
    """Check every CSS of a tree; return **only the broken ones**.

    Search: check all css in a tree, find broken stylesheets, css files check walk

    Args:
        root: the directory to walk.
        pattern: the file mask — narrowed when the tree also holds foreign statics.

    Returns:
        a list of `css_check` answers for broken files; empty — all are whole.
    """
    return [answer for file in sorted(Path(root).rglob(pattern))
            if not (answer := css_check(file))['intact']]


# ── Private ────────────────────────────────────────────────────────────────

def _css_scan(text: str):
    """The first parse breakage: `(what, offset)`; a whole file — `None`.

    One pass with three states — comment, string, brace depth. The order of
    checks inside matters: the comment outranks the string (`/* " */` is a
    comment), the string outranks the braces (`content: "}"` does not close a
    brace).
    """
    at, size, depth, opened = 0, len(text), 0, []

    while at < size:
        two = text[at:at + 2]

        if two == '/*':
            end = text.find('*/', at + 2)
            if end < 0:
                return 'unclosed comment — everything to the end of the file is eaten', at
            at = end + 2
            continue

        if two == '*/':
            return ('`*/` with no opening — the comment closed early, and its tail '
                    'reads as code: the browser will drop the next rule'), at

        if text[at:at + 4].lower() == 'url(':
            # a url-token swallows everything up to `)`: comment markers inside it
            # are address text, not a comment (CSS Syntax, consume a url token).
            at = _css_url_end(text, at)
            continue

        char = text[at]
        if char in '"\'':
            at = _css_string_end(text, at)
            continue

        if char == '{':
            opened.append(at)
            depth += 1
        elif char == '}':
            if not depth:
                return 'stray `}` — the block was closed twice', at
            depth -= 1
            opened.pop()

        at += 1

    if depth:
        return f'`{{` unclosed ({depth} of them) — the file tail sits inside a block', opened[0]

    return None


def _css_string_end(text: str, at: int) -> int:
    """The offset right after the string literal that started at `at`.

    ⚠ An unclosed string is not this module's error: the browser reads it to the
    end of the line and drops one rule, not the file. Hence the exit on `\\n` —
    otherwise one forgotten quote would declare the whole tail broken.
    """
    quote, at = text[at], at + 1
    while at < len(text):
        if text[at] == '\\':
            at += 2
            continue
        if text[at] in (quote, '\n'):
            return at + 1
        at += 1

    return at


def _css_url_end(text: str, at: int) -> int:
    """The offset right after `url(...)`: a url-token swallows everything up to `)` inclusive.

    ⚠ `/*` and `*/` markers inside a url-token are address text, not a comment:
    `url(http://x/*y)` is a valid value, the browser loses no rule.
    Quotes inside the swallow are strings: a `)` inside a url string does not close it.
    """
    at += 4  # past `url(`
    while at < len(text):
        if text[at] in '"\'':
            at = _css_string_end(text, at)
            continue
        if text[at] == ')':
            return at + 1
        at += 1

    return at


def _css_rules(text: str) -> int:
    """How many rule blocks the file has — crudely, by opening braces outside strings."""
    at, size, count = 0, len(text), 0
    while at < size:
        two = text[at:at + 2]
        if two == '/*':
            end = text.find('*/', at + 2)
            at = size if end < 0 else end + 2
            continue
        if text[at:at + 4].lower() == 'url(':
            at = _css_url_end(text, at)
            continue
        if text[at] in '"\'':
            at = _css_string_end(text, at)
            continue
        count += text[at] == '{'
        at += 1

    return count


def _css_chunk(text: str, at: int) -> str:
    """A source piece around the breakage — one line, so it fits in the output."""
    start = text.rfind('\n', 0, at) + 1
    end = text.find('\n', at)
    line = text[start:end if end > 0 else len(text)].strip()

    return line[:CSS_CHECK_CHUNK]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        prog='python3 -m css_.css_check',
        description='Whether CSS reaches the browser whole: comments and braces.')
    parser.add_argument('path', help='a .css file or a directory to walk')
    parser.add_argument('--pattern', default='*.css',
                        help='file mask when walking a directory')
    args = parser.parse_args()

    target = Path(args.path)
    if target.is_dir():
        broken = css_check_tree(target, args.pattern)
        for row in broken:
            print(f'✗ {row["where"]} — {row["what"]}\n    {row["chunk"]}')
        print(f'broken files: {len(broken)}' if broken else 'all CSS intact')
    else:
        answer = css_check(target)
        if answer['intact']:
            print(f'intact {target} · rules: {answer["rules"]}')
        else:
            print(f'✗ {answer["where"]} — {answer["what"]}\n    {answer["chunk"]}')
