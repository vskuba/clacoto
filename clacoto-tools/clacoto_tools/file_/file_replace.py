"""Exact literal text replacement in a file — safe for hand-edited configs and shell scripts.

Search: exact literal text replacement in a file, swap substrings in a shell script safely, no regex surprises in hand edited configs
Documentation: file_replace

The case that motivated it: swapping three exact substrings inside one long sed
line of ~/.claude/statusline.sh — an ANSI escape written as \\x1b[33m, a shell
expansion ${VAR} and a Cyrillic label. sed/perl would demand a fragile second
layer of escaping for every backslash, dollar and slash; here strings are
literal, so what you pass is exactly what is found and written.

The contract is all-or-nothing: every pair is validated against the evolving
text first (each old must occur exactly `count` times, or at least once when
count=0), and only then is the file written once — atomically, with a
timestamped backup, the original mode and newlines kept byte for byte.
"""
import argparse
import difflib
import json
import os
import shutil
import sys
from datetime import datetime

from clacoto_tools.file_.file_write_atomic import file_write_atomic


def file_replace(path: str, pairs: list, *, count: int = 1,
                 backup: bool = True, dry_run: bool = False) -> dict:
    """Replace exact literal substrings in a file — all pairs or nothing, with a backup.

    Search: replace exact text in a file, literal string replace in a file, substitute text without regex, edit config line safely, replace a substring with backup

    Args:
        path: text file, read and written as UTF-8 with newlines untouched.
        pairs: list of (old, new) string pairs, applied in order to the evolving
            text — a later pair may target what an earlier one produced.
        count: required occurrences of every old (default 1); 0 — all, at least one.
        backup: copy the original to '<path>.bak-<YYYYmmdd-HHMMSS>' before
            writing (shutil.copy2: mode and mtime preserved); a second backup in
            the same second gets a `-2`, `-3`, … suffix instead of overwriting.
        dry_run: compute the counts and the diff only, write nothing.

    Returns:
        {'path': str, 'backup': backup path or '' (none/dry run),
         'replaced': [per-pair occurrence counts], 'diff': unified diff str}.

    Raises:
        ValueError: an old occurs the wrong number of times (the message names
            the pair and the found count), an old is empty, count < 0, or pairs
            are malformed. Nothing is written in that case.
        FileNotFoundError: path does not exist.

    ⚠ Strings are literal: no regex and no escape processing — r'\\x1b[33m'
    matches the characters backslash-x-1-b, not an ESC byte. Newlines are
    preserved exactly (read and write with newline=''), CRLF stays CRLF.
    """
    if count < 0:
        raise ValueError(f'count must be >= 0, got {count}')
    pairs = _pairs_checked(pairs)
    with open(path, encoding='utf-8', newline='') as f:
        original = f.read()
    text = original
    replaced = []
    for i, (old, new) in enumerate(pairs, 1):
        found = text.count(old)
        want = 'at least 1' if count == 0 else f'exactly {count}'
        if found < 1 or (count and found != count):
            raise ValueError(f'pair {i} ({old!r}): found {found} occurrences, '
                             f'expected {want}; nothing written')
        text = text.replace(old, new) if count == 0 else text.replace(old, new, count)
        replaced.append(found)
    diff = ''.join(difflib.unified_diff(original.splitlines(keepends=True),
                                        text.splitlines(keepends=True),
                                        fromfile=path, tofile=path))
    if dry_run:
        return {'path': path, 'backup': '', 'replaced': replaced, 'diff': diff}
    bak = ''
    if backup:
        base = path + '.bak-' + datetime.now().strftime('%Y%m%d-%H%M%S')
        bak = base
        n = 2
        while os.path.exists(bak):
            bak = f'{base}-{n}'
            n += 1
        shutil.copy2(path, bak)
    _text_write_atomic(path, text)
    return {'path': path, 'backup': bak, 'replaced': replaced, 'diff': diff}


def main() -> None:
    """CLI: python -m file_.file_replace <path> --old TEXT --new TEXT … [--pairs-json FILE].

    Search: literal replace from the command line, file replace old new as cli pairs, swap exact substrings in a file from the shell
    """
    ap = argparse.ArgumentParser(
        description='Replace exact literal substrings in a file, all pairs or nothing.')
    ap.add_argument('path')
    ap.add_argument('--old', action='append', default=[], metavar='TEXT',
                    help='literal text to find (repeatable, paired with --new by order)')
    ap.add_argument('--new', action='append', default=[], metavar='TEXT',
                    help='replacement text (repeatable, paired with --old by order)')
    ap.add_argument('--pairs-json', metavar='FILE',
                    help='JSON file: a list of [old, new] pairs, for text with '
                         'awkward shell quoting')
    ap.add_argument('--count', type=int, default=1,
                    help='required occurrences per old (default 1; 0 — all, at least one)')
    ap.add_argument('--no-backup', action='store_true',
                    help='skip the .bak-<timestamp> copy')
    ap.add_argument('--dry-run', action='store_true',
                    help='print the diff, write nothing')
    ns = ap.parse_args()
    if len(ns.old) != len(ns.new):
        ap.error('--old and --new must come in pairs of equal number')
    pairs = list(zip(ns.old, ns.new))
    if ns.pairs_json:
        with open(ns.pairs_json, encoding='utf-8') as f:
            pairs += [tuple(p) for p in json.load(f)]
    if not pairs:
        ap.error('no pairs: give --old/--new or --pairs-json')
    try:
        res = file_replace(ns.path, pairs, count=ns.count,
                           backup=not ns.no_backup, dry_run=ns.dry_run)
    except (ValueError, OSError) as e:
        print(f'✗ {e}', file=sys.stderr)
        raise SystemExit(1)
    if res['diff']:
        print(res['diff'], end='')
    if res['backup']:
        print(f'backup: {res["backup"]}')
    note = ' (dry run, nothing written)' if ns.dry_run else ''
    print(f'replaced: {res["replaced"]}{note}')


# ── implementation details ──

def _pairs_checked(pairs) -> list:
    """Validate the pair list shape: (old, new) strings, old non-empty."""
    out = []
    for i, pair in enumerate(pairs, 1):
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError(f'pair {i}: expected (old, new), got {pair!r}')
        old, new = pair
        if not isinstance(old, str) or not isinstance(new, str):
            raise ValueError(f'pair {i}: old and new must be strings, got {pair!r}')
        if not old:
            raise ValueError(f'pair {i}: old must not be empty')
        out.append((old, new))
    if not out:
        raise ValueError('pairs must not be empty')
    return out


def _text_write_atomic(path: str, text: str) -> None:
    """Write via a temp file in the same dir + os.replace, keeping the file mode.

    The mechanics live in the public `file_.file_write_atomic`; this is the
    alias the module has always answered to, kept for anyone calling it.
    """
    file_write_atomic(path, text)


if __name__ == '__main__':
    main()