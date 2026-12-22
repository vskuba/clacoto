"""What actually changed in a file — and what only moved.

Search: move-aware change detection, changed lines after reorder, moved definitions not changed.
Documentation: code_change

A `git diff` says a line is *added* wherever it appears on the `+` side — and a definition
that only changed place reads as a block of added lines. The stop/look split of the lint and
cyrillic checks needs a finer answer: which lines are really new or edited, and which are
the same text carried to a new spot.

Two readings of one move, and a line passes when either holds:

* **the line moved** — its exact text was removed from the same file: the same words left
  one spot and arrived at another, nothing was written (a `SequenceMatcher` pairing between
  the base and the now text);
* **the definition moved** — a function or class whose `ast.dump` (positions stripped) is
  identical to a same-named definition of the base revision: the body was not touched at
  all, only its place — even when the text shifted (a re-indent, a new seam).

A definition that was edited *and* moved fails both readings on its edited lines: the edit
is a change, and a finding on it owes the rule as `stop`.
"""
import ast
import copy
import difflib
import re
from collections import Counter
from pathlib import Path

from clacoto_tools.git_.git_command import git_command_ask, git_command_run

# The definition kinds whose body a move may carry whole.
CODE_CHANGE_DEF_KINDS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

# A `+`-side hunk header: which new line numbers appeared.
CODE_CHANGE_DIFF_ADDED = re.compile(r'^@@ [^+]*\+(\d+)(?:,(\d+))?')


def code_change_ranges(base_text: str, now_text: str, strip_docstrings: bool = False) -> list:
    """The line ranges of `now_text` that are really added or edited — moves are out.

    Search: changed line ranges after a move, moved lines not counted as changed.

    A line counts as changed when its text was not simply carried to a new spot: the same
    text removed elsewhere in the same file, or a definition whose body is identical to a
    same-named definition of the base. Returns `(start, end)` pairs, 1-based and inclusive
    on both ends — the shape a `git diff -U0` hunk header carries.

    Args:
        base_text: the file before the change.
        now_text: the file after the change.
        strip_docstrings: also drop docstring-only edits — a definition whose sole change
            is its leading docstring reads as unchanged, and every leading docstring span
            (module/class/function) is taken out. The code rules judge by this reading;
            the docstring rules keep the full one.

    Returns:
        `(start, end)` pairs of changed line numbers; empty when the file only moved.
    """
    base_lines = base_text.splitlines()
    now_lines = now_text.splitlines()

    opcodes = difflib.SequenceMatcher(None, base_lines, now_lines,
                                      autojunk=False).get_opcodes()

    freed = Counter()
    for tag, i1, i2, j1, j2 in opcodes:
        if tag in ('delete', 'replace'):
            freed.update(base_lines[i1:i2])

    touched = set()
    for tag, i1, i2, j1, j2 in opcodes:
        if tag in ('insert', 'replace'):
            for j in range(j1, j2):
                text = now_lines[j]
                if freed[text]:
                    freed[text] -= 1        # the line only moved — its text left a spot
                else:
                    touched.add(j)

    touched -= _moved_definition_lines(base_text, now_text, strip_docstrings)

    return _merge_ranges(touched)


def code_change_map(repo, base=None) -> dict:
    """`{absolute file path: {'new', 'ranges', 'code_ranges'}}` — the move-aware change map.

    Search: changed files map, move-aware diff ranges per file, which files depart.

    Two readings per file: `ranges` keeps every edited line (the docstring rules judge by
    it), `code_ranges` also drops docstring-only edits — a definition whose sole change is
    its leading docstring reads as unchanged there (the code rules judge by it).

    The same trio of `git diff` calls the departing-file selection uses — `base...HEAD`,
    `HEAD`, and the index — so the two answers cannot disagree about what "changed"
    means. Each file's ranges come out of `code_change_ranges` over the two texts the
    diff compares; a file whose texts cannot be read falls back to the raw hunk ranges.
    Untracked files are new: everything in them is a change. Without a single commit the
    diff plans have nothing to compare — every file in the index is new.

    Args:
        repo: a file or a directory inside the repository (the spot being checked).
        base: a base revision to compare against, or None — HEAD only.

    Returns:
        The map, or None outside a repository: with no history to compare, everything
        is fresh code.
    """
    spot = Path(repo) if Path(repo).is_dir() else Path(repo).parent

    rc, got, _err = git_command_run(spot, 'rev-parse', '--show-toplevel')
    if rc != 0:
        return None

    top = Path(got.strip())
    rc, _head, _err = git_command_run(top, 'rev-parse', '--verify', '-q', 'HEAD')
    has_head = rc == 0

    plans = []

    if has_head:
        if base:
            merge = git_command_ask(top, 'merge-base', base, 'HEAD').strip()
            plans.append((['diff', '-U0', f'{base}...HEAD'], merge or base, 'HEAD'))

        plans.append((['diff', '-U0', 'HEAD'], 'HEAD', None))       # None — the working tree
        plans.append((['diff', '-U0', '--cached'], 'HEAD', ':'))    # ':' — the index blob

    out = {}
    blobs = {}

    for args, before_ref, after_kind in plans:
        rc, diff_text, _err = git_command_run(top, *args)

        if rc != 0:
            continue

        for rel, info in _diff_files(diff_text).items():
            file = str((top / rel).resolve())

            if info['new']:
                out.setdefault(file, {'new': True, 'ranges': [], 'code_ranges': []})
                continue

            before = _blob(top, blobs, before_ref, rel)
            after = _blob(top, blobs, after_kind, rel) if after_kind else _worktree(top, rel)

            if before is not None and after is not None:
                ranges = code_change_ranges(before, after)
                code_ranges = code_change_ranges(before, after, strip_docstrings=True)
            else:
                ranges = code_ranges = info['ranges']

            entry = out.setdefault(file, {'new': False, 'ranges': [], 'code_ranges': []})
            entry['ranges'].extend(ranges)
            entry['code_ranges'].extend(code_ranges)

    rc, listed, _err = git_command_run(top, 'ls-files', '--others', '--exclude-standard')

    if rc == 0:
        for one in listed.splitlines():
            if one.strip():
                out[str((top / one).resolve())] = {'new': True, 'ranges': [], 'code_ranges': []}

    if not has_head:
        # No commit yet — nothing to compare against, so the whole index is fresh code.
        rc, listed, _err = git_command_run(top, 'ls-files')

        if rc == 0:
            for one in listed.splitlines():
                if one.strip():
                    out.setdefault(str((top / one).resolve()),
                                   {'new': True, 'ranges': [], 'code_ranges': []})

    return out


def code_change_stops(change: dict, line: int = 0) -> bool:
    """Does a finding at `line` owe the rule as `stop` — `line` 0 or None: the whole file.

    Search: finding level from a change map, stop or look for one line.

    A new file owes everything; in a changed file the line must sit in a range that a
    move did not take out. An absent change means no history to compare — everything stops.
    """
    if not change:
        return True

    if change.get('new'):
        return True

    if not line:
        return bool(change.get('ranges'))

    return any(start <= line <= end for start, end in change.get('ranges', ()))


def _docstring_span(node):
    """The 1-based line span of a module/class/function's leading docstring, or None.

    The leading `Expr` holding a string constant is the docstring (`ast.get_docstring`'s
    own reading); its span is what a docstring-only edit touches.
    """
    body = getattr(node, 'body', None)

    if body and isinstance(body[0], ast.Expr) \
            and isinstance(getattr(body[0], 'value', None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[0].lineno, body[0].end_lineno or body[0].lineno

    return None


def _stripped_dump(node) -> str:
    """`ast.dump` of a definition with its leading docstring dropped — the code alone.

    A definition whose only edit is its docstring has the same stripped dump as the base:
    the code rules read it as unchanged, while the docstring rules still see the edit.
    """
    if _docstring_span(node) is None:
        return ast.dump(node)

    clone = copy.copy(node)
    clone.body = node.body[1:]

    return ast.dump(clone)


def _moved_definition_lines(base_text: str, now_text: str,
                            strip_docstrings: bool = False) -> set:
    """Now-side 0-based lines of definitions whose body is identical to a same-named
    definition of the base: a move even when the text shifted (a re-indent, a new seam).

    With `strip_docstrings`, the comparison drops the leading docstring of every body, so
    a definition whose sole change is its docstring reads as moved too — and every leading
    docstring span (module/class/function) is taken out outright: a docstring edit is not
    a code change. The docstring rules keep the full reading (`strip_docstrings` false).
    """
    try:
        base_tree = ast.parse(base_text)
        now_tree = ast.parse(now_text)
    except SyntaxError:
        return set()

    dump = _stripped_dump if strip_docstrings else ast.dump
    base_bodies = {}

    for node in ast.walk(base_tree):
        if isinstance(node, CODE_CHANGE_DEF_KINDS):
            base_bodies.setdefault(node.name, set()).add(dump(node))

    out = set()

    for node in ast.walk(now_tree):
        if isinstance(node, CODE_CHANGE_DEF_KINDS):
            if dump(node) in base_bodies.get(node.name, ()):
                out.update(range(node.lineno - 1, node.end_lineno or node.lineno))

    if strip_docstrings:
        for node in ast.walk(now_tree):
            if isinstance(node, (ast.Module, *CODE_CHANGE_DEF_KINDS)):
                span = _docstring_span(node)

                if span:
                    out.update(range(span[0] - 1, span[1]))

    return out


def _diff_files(text: str) -> dict:
    """The files a `-U0` diff touches: `{relative path: {'new', 'ranges'}}` with the raw
    hunk ranges — the fallback when the two texts of a file cannot be read."""
    out = {}
    current = None
    new_pending = False

    for line in text.splitlines():
        if line.startswith('--- /dev/null'):
            new_pending = True                                # the next `+++ b/` opens a new file
        elif line.startswith('+++ b/'):
            current = line[6:]
            out[current] = {'new': new_pending, 'ranges': []}
            new_pending = False
        elif line.startswith('+++ ') or line.startswith('diff --git '):
            current = None
            new_pending = False
        elif line.startswith('rename to '):
            current = line[10:]                               # a pure rename: no hunk, no change
            out.setdefault(current, {'new': False, 'ranges': []})
        elif line.startswith('@@') and current is not None:
            got = CODE_CHANGE_DIFF_ADDED.match(line)

            if got:
                start = int(got[1])
                count = int(got[2] or 1)

                if count:
                    out[current]['ranges'].append((start, start + count - 1))

    return out


def _blob(top: Path, blobs: dict, ref: str, rel: str):
    """The text of one file at a git ref; None when the ref has no such file or the
    bytes do not decode — the caller then falls back to the raw hunk ranges."""
    key = (ref, rel)

    if key not in blobs:
        spec = f':{rel}' if ref == ':' else f'{ref}:{rel}'    # ':' — the index blob itself

        try:
            rc, out, _err = git_command_run(top, 'show', spec)
        except UnicodeDecodeError:
            out = None
        else:
            out = out if rc == 0 else None

        blobs[key] = out

    return blobs[key]


def _worktree(top: Path, rel: str):
    """The text of one file in the working tree; None when it cannot be read."""
    try:
        return (top / rel).read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        return None


def _merge_ranges(lines: set) -> list:
    """Contiguous 0-based line numbers into `(start, end)` pairs, 1-based inclusive."""
    out = []

    for line in sorted(lines):
        if out and line == out[-1][1]:
            out[-1][1] = line + 1
        else:
            out.append([line + 1, line + 1])

    return [(start, end) for start, end in out]