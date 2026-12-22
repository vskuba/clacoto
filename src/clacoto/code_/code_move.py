"""Moving a top-level definition whole: header, decorators, body, seams.

Search: move a function, move a definition, reorder privates, definition move.
Documentation: code_move

The rule — `docs/rule/code_layout.md` §1: privates at the bottom, publics on top; while editing
a file, the order is fixed at the same time. Before the tool the block moved by hand: a
heredoc with `assert old in text`, a cut by line index, a seam of four empty lines at the
cut place. Measured in one session: four refactoring steps, two close misses — the site's
condition went out together with the docstring, the seams were fixed on the second pass.

## What it does

* takes the definition whole: decorators, body, and the header comment above it without a
  blank line — the comment moves together with its work;
* places it by the rule: exactly two blank lines between definitions, the target header is
  not cut apart;
* shows `needs` — names that the moved block reads in the source and that the destination
  lacks: candidates to become parameters (like `shifts`, almost lost in a manual cut).

## ⚠ What it does not decide

It does not decide whether to move — a move changes the reading order and sometimes the
behaviour, that is a human decision, like with `code_lint --fix`. It does not merge twins
into a pattern — that is `code_twin`.
"""
import argparse
import ast
import difflib
import os
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit


def code_move(path, name: str, *, to=None, before: str = '', after: str = '',
              apply: bool = False) -> dict:
    """Move a top-level definition — within a file or to another file.

    Search: move a definition to another file, relocate a function within a file, cut and paste a top level definition

    Args:
        path: the source file.
        name: the name of the top-level `def`/class/constant.
        to: the destination; empty — the same file.
        before: stand before this definition of the destination (with its header).
        after: stand after it. Exactly one pointer is required.
        apply: write the files; without it only the new text is returned.

    Returns:
        `{'name', 'origin', 'dest', 'needs', 'added_imports', 'before', 'files'}`:
        `before` and `files` are the texts before and after the move (written only with
        `apply`), `needs` are the source names that the block reads but the destination
        lacks: they are passed as parameters or also carried along.

    Raises:
        RuntimeError: the file is missing, the name is not found, no pointer or two of
        them, the pointer in the destination is not found.
    """
    src, dst = Path(path), Path(to) if to else Path(path)
    if not src.exists():
        raise RuntimeError(f'no such file: {path}')
    if bool(before) == bool(after):
        raise RuntimeError('exactly one pointer is needed: before or after')

    cross = str(dst) != str(src)
    if cross and not dst.exists():
        raise RuntimeError(f'no such destination: {to}')

    before_texts = {str(src): src.read_text(encoding='utf-8')}
    if cross:
        before_texts[str(dst)] = dst.read_text(encoding='utf-8')
    texts = dict(before_texts)

    origin_tree = ast.parse(before_texts[str(src)])
    node = _find(origin_tree.body, name)
    block = _block_of(texts[str(src)], node)
    texts[str(src)] = _cut(texts[str(src)], node)

    dest_key = str(dst)
    anchor = _find(ast.parse(texts[dest_key]).body, before or after)
    texts[dest_key] = _place(texts[dest_key], anchor, block, bool(before))
    added = []

    if cross:
        line = f'from {_dotted(src)} import {name}'
        texts[dest_key] = _import_into(texts[dest_key], line)
        added = [line]

    helper = _defined(origin_tree)
    dest_defined = _defined(ast.parse(texts[dest_key]))
    needs = sorted(_reads(block) & helper - dest_defined - {name})

    if apply:
        for one, body in texts.items():
            Path(one).write_text(body, encoding='utf-8')

    return {'name': name, 'origin': str(src), 'dest': str(dst), 'needs': needs,
            'added_imports': added, 'before': before_texts, 'files': texts}


def code_move_diff(res: dict) -> str:
    """Diffs of the move: what changed in the touched files.

    Search: diffs of the definition move, what changed in touched files, review the move before applying
    """
    out = []

    for one, body in res['files'].items():
        out.extend(difflib.unified_diff(res['before'][one].splitlines(),
                                        body.splitlines(),
                                        fromfile=one, tofile=one + ' →', n=1))
    return '\n'.join(out)


def _block_of(text: str, node) -> str:
    """The block whole: the header comment without a blank line, decorators, body."""
    lines = text.splitlines(keepends=True)
    start = min([node.lineno] + [d.lineno for d in getattr(node, 'decorator_list', [])]) - 1
    while start > 0 and lines[start - 1].lstrip().startswith('#'):
        start -= 1
    return ''.join(lines[start:node.end_lineno]).rstrip('\n')


def _cut(text: str, node) -> str:
    """The text without the block: exactly two blank lines remain at the seam."""
    lines = text.splitlines(keepends=True)
    start = min([node.lineno] + [d.lineno for d in getattr(node, 'decorator_list', [])]) - 1
    while start > 0 and lines[start - 1].lstrip().startswith('#'):
        start -= 1
    left = ''.join(lines[:start]).rstrip('\n')
    right = ''.join(lines[node.end_lineno:]).lstrip('\n')
    if not left:
        return right + '\n' if right else ''
    return left + '\n\n\n' + (right + '\n' if right else '')


def _place(text: str, anchor, block: str, edge_before: bool) -> str:
    """Insert the block at the definition: before its header or after the body."""
    lines = text.splitlines(keepends=True)
    at = anchor.lineno - 1
    if edge_before:
        while at > 0 and lines[at - 1].lstrip().startswith('#'):
            at -= 1
    else:
        at = anchor.end_lineno
    left = ''.join(lines[:at]).rstrip('\n')
    right = ''.join(lines[at:]).lstrip('\n')
    if not left:
        return block + '\n\n\n' + right if right else block + '\n'
    tail = '\n\n\n' + right if right else '\n'
    return left + '\n\n\n' + block + tail


def _import_into(text: str, line: str) -> str:
    """The import line — under the last top-level import of the file."""
    tree = ast.parse(text)
    last = max((n.end_lineno for n in tree.body
                if isinstance(n, (ast.Import, ast.ImportFrom))), default=0)
    lines = text.splitlines(keepends=True)
    if not last:
        return line + '\n\n' + text
    return ''.join(lines[:last]).rstrip('\n') + '\n' + line + '\n' + ''.join(lines[last:]).lstrip('\n')


def _find(body: list, name: str):
    """The top-level definition by name — `def`, class, or constant."""
    for node in body:
        if getattr(node, 'name', '') == name:
            return node
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            tg = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in tg):
                return node
    raise RuntimeError(f'no such definition: {name}')


def _defined(tree: ast.Module) -> set:
    """Names declared at the top level of the module."""
    out = set()

    for n in tree.body:
        if getattr(n, 'name', ''):
            out.add(n.name)
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            tg = n.targets if isinstance(n, ast.Assign) else [n.target]
            out |= {t.id for t in tg if isinstance(t, ast.Name)}
    return out


def _reads(block: str) -> set:
    """Names that the block reads."""
    return {n.id for n in ast.walk(ast.parse(block)) if isinstance(n, ast.Name)}


def _dotted(src: Path) -> str:
    """`.clacoto/app/x.py` → `.clacoto.app.x` — how the module is called from outside."""
    parts = [p for p in Path(src).with_suffix('').parts if p not in ('/', '\\')]
    return '.'.join(parts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Move a top-level definition whole (code_layout.md §1).')
    parser.add_argument('path', help='the source file')
    parser.add_argument('name', help='what moves')
    parser.add_argument('--to', default=None, help='the destination; empty — the same file')
    pos = parser.add_mutually_exclusive_group(required=True)
    pos.add_argument('--before', default='', help='stand before this definition')
    pos.add_argument('--after', default='', help='stand after it')
    parser.add_argument('--apply', action='store_true', help='write; without it — a diff')
    args = parser.parse_args()

    try:
        got = code_move(args.path, args.name, to=args.to,
                            before=args.before, after=args.after, apply=args.apply)
        print(code_move_diff(got))
        if got['needs']:
            print('the block needs, but the destination lacks:', ' '.join(got['needs']))
        if got['added_imports']:
            print('added:', ' '.join(got['added_imports']))
    except (RuntimeError, SyntaxError) as err:
        raise SystemExit(f'error: {err}')

    raise SystemExit(0)
