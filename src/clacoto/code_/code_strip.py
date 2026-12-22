"""
A name is struck out from places — and from the lines that described it: tails do not go silent.

Search: strike a name from places and lines, delete a feature without silent tails, remove a name and rename the wordings
Documentation: code_impact

`code_impact` answers where the name stands. Removing it — is half the job: above the
removed line stays a comment that spoke about it. That is how the edit "the name left the
substitution" left a three-line comment above a surviving line: the last line of the
comment held no word — and the block survived half, and the next reader took the half for a
live explanation of the neighbour.

Here the worker sits above `code_impact`'s findings: a line where the name was a whole
entry (a dict key, an argument, a constant) is removed together with the comment attached
above it about the name; everything where the name is a part of a surviving line or prose
stays for the human and is named in the report. Knows nothing about the project: the name
and root are passed by whoever calls.

    PYTHONPATH=.clacoto/core python -m code_.code_strip companion_id src/
    PYTHONPATH=.clacoto/core python -m code_.code_strip companion_id src/ --apply
"""
import argparse
import re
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

from clacoto.code_.code_impact import code_impact

# A line where the name is a whole entry: a dict key (`'name': ...`), a named argument
# (`name=...`), a constant assignment. Only such lines are removed whole; the rest is a
# surviving line with a foreign name, it needs a human.
CODE_STRIP_ENTRY = 'entry — the line is removed'
CODE_STRIP_BLOCK = 'tail above a removed entry — removed with it'
CODE_STRIP_PART = 'part of a surviving line — edited by hand'
CODE_STRIP_WORD = 'word in prose — rewritten by hand'


def code_strip(name: str, root: str = '.', apply: bool = False) -> list[dict]:
    """Remove the name from the places where it was a whole entry, and name the tails.

    Search: remove a name from all its places, delete the feature entries safely, which tails mention the removed name

    Args:
        name: name, key, or constant — a whole word.
        root: where edits happen; the walk and layers — like `code_impact`'s.
        apply: True — strike entries and their blocks from files; empty — only a
            report, whoever calls does the editing.

    Returns:
        list[dict]: `{file, line, action, text}` — where it stood and what became
        of it: removed as an entry, removed as a tail above an entry, stayed a part
        of a line or a word in prose. The order — layer by layer, like `code_impact`:
        code → markup → tests → docs.

    ⚠⚠ Removed **whole** is the entry line and the whole continuous `#`-block above it,
    if the name is mentioned in at least one of its lines: half a block without the
    neighbouring entry reads as a live explanation of what survived.
    """
    entry = re.compile(rf'^[\x27"]?{re.escape(name)}[\x27"]?\s*[:,=]')
    word = re.compile(rf'(?<!\w){re.escape(name)}(?!\w)')
    base = Path(root)
    out = []

    hits = code_impact(name, root)
    for one_file in dict.fromkeys(one['file'] for one in hits):
        # in one pass: first the entries and their blocks (they mark the lines),
        # then the parsing of each finding by its mark — otherwise a comment above
        # the entry would be seen twice by the report: by its own word and by someone else's block.
        lines = (base / one_file).read_text(encoding='utf-8').splitlines()
        here = [h for h in hits if h['file'] == one_file]
        gone = set()
        for one in here:
            i = one['line'] - 1
            if i < len(lines) and entry.match(lines[i].strip()):
                gone |= {i} | _block(lines, i, word)

        for one in here:
            i = one['line'] - 1
            said = lines[i].strip() if i < len(lines) else ''
            if i in gone:
                action = (CODE_STRIP_ENTRY if entry.match(said)
                          else CODE_STRIP_BLOCK)
            elif said.startswith('#') or one['layer'] != 'code':
                action = CODE_STRIP_WORD
            else:
                action = CODE_STRIP_PART
            out.append({'file': one_file, 'line': one['line'],
                        'action': action, 'text': said[:160]})

        if apply:
            _cut(base / one_file, gone)

    return out


def code_strip_format(found: list) -> str:
    """A report in words: what is removed, what stays for the human.

    Search: strip report in words, what was removed and what stays for a human, render the strip result
    """
    if not found:
        return 'No places were found at all.'

    out = [f'Places: {len(found)}.']
    file_now = ''
    for one in found:
        if one['file'] != file_now:
            file_now = one['file']
            out.append(f'\n── {file_now}')
        out.append(f"   {one['line']:>5}  {one['action']:28} {one['text']}")

    return '\n'.join(out)


# ── implementation details ──

def _block(lines: list, at: int, word: re.Pattern) -> set:
    """Line numbers of the `#`-block attached from above to the line `at`.

    The name must stand in at least one line of the block — otherwise it is an
    explanation of the neighbour, not a tail of the entry, and it must not be removed.
    """
    start = at - 1
    if start < 0 or not lines[start].lstrip().startswith('#'):
        return set()
    while start > 0 and lines[start - 1].lstrip().startswith('#'):
        start -= 1
    block = set(range(start, at))
    return block if any(word.search(lines[b]) for b in block) else set()


def _cut(path: Path, nums: set) -> None:
    """Striking the marked lines (0-based numbers) from the file."""
    if not nums:
        return
    lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
    path.write_text(''.join(l for i, l in enumerate(lines)
                            if i not in nums), encoding='utf-8')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Remove the name from the places where it was a whole entry, '
                    'and name the tails.')
    ap.add_argument('name', help='name, key, or constant')
    ap.add_argument('root', nargs='?', default='.', help='where edits happen')
    ap.add_argument('--apply', action='store_true',
                    help='strike entries and their blocks from files')
    ns = ap.parse_args()
    print(code_strip_format(code_strip(ns.name, ns.root, ns.apply)))
