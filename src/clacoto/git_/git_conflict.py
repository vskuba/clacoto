"""Resolve the mechanical kinds of merge / cherry-pick conflicts; report the rest.

Search: resolve a cherry-pick conflict keeping both sides, merge conflict union of both sides,
git conflict base ours theirs stages, additive hunk union, registry tail union, conflict report,
resolve git merge conflict markers take one side, take one side of a conflict hunk.

Most conflicts of a busy integration loop are not semantic: both sides appended at the same
spot — a new entry in a registry dict/tuple, a new markdown table row, an import line each,
a new test function each, a new constant each. This module reads the three stages of every
unmerged file (base `:1`, ours `:2`, theirs `:3`), re-merges them with `git merge-file --diff3`
and classifies each conflict hunk:

| kind            | shape                                                          | taken                    |
|-----------------|----------------------------------------------------------------|--------------------------|
| identical       | ours == theirs                                                 | one copy                 |
| ours-only       | theirs == base                                                 | ours                     |
| theirs-only     | ours == base                                                   | theirs                   |
| additive        | both sides = base + their own inserted lines                   | union, ours then theirs  |
| collection-tail | base ends a Python collection `…X)` / `…X}` / `…X]`, each side  | token-level union of the |
|                 | appended its own entries before the closing token              | entries, ast-validated   |
| imports         | every line of the hunk is a Python import                      | union, deduped           |
| table-rows      | every line of the hunk is a markdown table row (`| …`)         | union, deduped           |
| anything else   | both sides changed the same lines                              | UNRESOLVED, markers stay |

Identical added lines are deduped; a resolved `.py` file must pass `ast.parse` — a union that
breaks the syntax restores the markers for the whole file and is reported. Unresolved hunks
keep their markers and are reported with line numbers and base/ours/theirs excerpts. Shared
counters (an API level, a stats model version) are deliberately NOT a kind here: their merge
needs the ecosystem rule (`deploy_.deploy_counters`), not a line-level pick.

⚠ Nothing is staged, committed or continued: the caller decides (`deploy_integrate` stages
and continues a fully resolved pick; the checks after it are the safety net). `--dry` writes
nothing at all. Line numbers of unresolved hunks refer to the diff3 render of the stages.

CLI:

    cct git_.git_conflict [<repo>] [--dry]
"""
import argparse
import ast
import difflib
import re
import sys
import tempfile
import textwrap

from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.git_.git_command import git_command_run

# Git questions are local and fast; a hang must not hold the integration loop.
GIT_CONFLICT_TIMEOUT = 60.0

# How many lines of each side an unresolved hunk shows in the report.
GIT_CONFLICT_EXCERPT_LINES = 5

# The blob modes a text merge may read; a symlink or a gitlink is not a text conflict.
GIT_CONFLICT_TEXT_MODES = frozenset(('100644', '100755'))

# An import line: `import x` or `from x import y`, leading whitespace allowed.
GIT_CONFLICT_IMPORT_RE = re.compile(r'^\s*(import\s+\S|from\s+\S+\s+import\s)')

# The closing tokens of a Python collection literal and their opening twins.
GIT_CONFLICT_CLOSE_OPEN = {'}': '{', ')': '(', ']': '['}


def git_conflict_resolve(repo='.', dry=False) -> dict:
    """Resolve the mechanical conflict hunks in `repo`; write the resolved files, report the rest.

    Search: resolve a cherry-pick conflict keeping both sides, resolve merge conflict hunks,
    union both sides of a git conflict, auto-resolve additive conflict hunks,
    resolve git merge conflict markers take one side, take one side of a conflict hunk.

    Args:
        repo: a repository with a merge or cherry-pick in progress (any worktree of it).
        dry: classify and report without writing a single file.

    Returns:
        dict: `{'ok', 'repo', 'dry', 'files', 'resolved', 'resolved_hunks', 'unresolved_hunks',
        'note'}` — `ok` is True when every unmerged file came out fully resolved; `files` holds
        one entry per unmerged file: `{'file', 'resolved', 'hunks', 'auto', 'kinds', 'note',
        'unresolved': [{'line', 'reason', 'base', 'ours', 'theirs'}]}`; `resolved` lists the
        files written clean (empty under `dry`). No unmerged files — `ok` True with a note.

    ⚠ Nothing is staged, committed or continued, and an unresolved file is left exactly as
    the merge wrote it: markers in place, human edits untouched. A resolved `.py` file that
    fails `ast.parse` keeps its markers too — the union is reverted, not trusted.
    """
    base = Path(repo).resolve()
    res = {'ok': False, 'repo': str(base), 'dry': bool(dry), 'files': [], 'resolved': [],
           'resolved_hunks': 0, 'unresolved_hunks': 0, 'note': ''}
    rc, _, err = _git(base, 'rev-parse', '--git-dir')
    if rc != 0:
        raise RuntimeError(f'{base} is not a git repository: {err.strip()[:200]}')
    stages = _unmerged_stages(base)
    if not stages:
        res['ok'] = True
        res['note'] = 'no unmerged files — nothing to resolve'
        return res
    for file in sorted(stages):
        entry = _resolve_file(base, file, stages[file], dry)
        res['files'].append(entry)
        res['resolved_hunks'] += entry['auto']
        res['unresolved_hunks'] += len(entry['unresolved'])
        if entry['resolved'] and not dry:
            res['resolved'].append(file)
    res['ok'] = all(one['resolved'] for one in res['files'])
    return res


def git_conflict_format(res: dict) -> str:
    """The resolution as a short table — file, hunks, auto-resolved — and the unresolved hunks.

    Search: git conflict report table, unresolved hunk excerpts, conflict resolution summary.
    """
    verdict = 'ok' if res['ok'] else 'UNRESOLVED'
    dry = ' (dry run, nothing written)' if res['dry'] else ''
    lines = [f'git conflict {res["repo"]}: {verdict} — {res["resolved_hunks"]} hunk(s) '
             f'auto-resolved, {res["unresolved_hunks"]} unresolved{dry}']
    if res['note']:
        lines.append(res['note'])
    if res['files']:
        lines.append(f'{"file":<60} {"hunks":>5} {"auto":>5}  status')
        for one in res['files']:
            status = ', '.join(one['kinds']) if one['resolved'] else (one['note'] or 'unresolved')
            lines.append(f'{one["file"]:<60} {one["hunks"]:>5} {one["auto"]:>5}  {status}')
    for one in res['files']:
        for hunk in one['unresolved']:
            lines.append(f'  {one["file"]}:{hunk["line"]} — {hunk["reason"]}')
            for side in ('base', 'ours', 'theirs'):
                if hunk[side]:
                    body = hunk[side].replace('\n', '\n      ')
                    lines.append(f'    {side}: {body}')
    return '\n'.join(lines)


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(
        prog='git_conflict',
        description='Resolve the mechanical merge/cherry-pick conflict hunks; report the rest.')
    ap.add_argument('repo', nargs='?', default='.',
                    help='repository with a merge or cherry-pick in progress (default: cwd)')
    ap.add_argument('--dry', action='store_true',
                    help='classify and report without writing any file')
    ns = ap.parse_args(argv)
    try:
        res = git_conflict_resolve(ns.repo, dry=ns.dry)
    except RuntimeError as bad:
        print(f'git_conflict: {bad}', file=sys.stderr)
        return 2
    print(git_conflict_format(res))
    return 0 if res['ok'] else 1


def _resolve_file(root: Path, file: str, stages: dict, dry: bool) -> dict:
    """One unmerged file: classify its hunks, write the clean union or leave the markers."""
    entry = {'file': file, 'resolved': False, 'hunks': 0, 'auto': 0, 'kinds': [],
             'unresolved': [], 'note': ''}
    missing = [stage for stage in (1, 2, 3) if stage not in stages]
    if missing:
        reason = ('add/add conflict — no base stage' if missing == [1] else
                  f'delete/modify conflict — stage(s) {", ".join(map(str, missing))} missing')
        return _refused(entry, reason)
    modes = {stages[stage][0] for stage in (1, 2, 3)}
    if not modes <= GIT_CONFLICT_TEXT_MODES:
        return _refused(entry, f'not a regular text blob — mode(s) {", ".join(sorted(modes))}')
    texts = {}
    for stage in (1, 2, 3):
        rc, blob, err = _git(root, 'cat-file', 'blob', stages[stage][1], text=False)
        if rc != 0:
            return _refused(entry, f'stage {stage} unreadable: {err.strip()[:120]}')
        try:
            texts[stage] = blob.decode('utf-8')
        except UnicodeDecodeError:
            return _refused(entry, 'not UTF-8 text')
        if '\x00' in texts[stage]:
            return _refused(entry, 'binary content')
    merged = _merge_diff3(root, texts[2], texts[1], texts[3])
    segments = _parse_diff3(merged)
    hunks = [seg for kind, seg in segments if kind == 'hunk']
    entry['hunks'] = len(hunks)
    out, unresolved = [], []
    for kind, seg in segments:
        if kind == 'clean':
            out.extend(seg)
            continue
        choice, name, reason = _classify(seg, file)
        if choice is None:
            unresolved.append({'line': seg['line'], 'reason': reason, **_excerpts(seg)})
            entry['kinds'].append('unresolved')
        else:
            out.extend(choice)
            entry['kinds'].append(name)
            entry['auto'] += 1
    if unresolved:
        entry['unresolved'] = unresolved
        entry['note'] = f'{len(unresolved)} hunk(s) not mechanical — markers left in place'
        return entry
    text = ''.join(out)
    if file.endswith('.py'):
        try:
            ast.parse(text)
        except SyntaxError as bad:
            entry['auto'] = 0
            entry['kinds'] = ['reverted'] * len(hunks)
            entry['unresolved'] = [
                {'line': one['line'],
                 'reason': f'reverted: the union broke Python syntax ({bad.msg} at line {bad.lineno})',
                 **_excerpts(one)} for one in hunks]
            entry['note'] = 'the union broke Python syntax — markers restored'
            return entry
    entry['resolved'] = True
    entry['note'] = ', '.join(entry['kinds']) if hunks else 'clean re-merge of the stages'
    if not dry:
        (root / file).write_text(text, encoding='utf-8')
    return entry


def _refused(entry: dict, reason: str) -> dict:
    """A file no text merge may touch: one unresolved entry with the reason, no hunks."""
    entry['note'] = reason
    entry['unresolved'] = [{'line': 0, 'reason': reason, 'base': '', 'ours': '', 'theirs': ''}]
    return entry


def _classify(hunk: dict, file: str) -> tuple:
    """One conflict hunk: (lines to take, kind name, reason) — lines None when unresolved."""
    base, ours, theirs = hunk['base'], hunk['ours'], hunk['theirs']
    if ours == theirs:
        return ours, 'identical', ''
    if ours == base:
        return theirs, 'theirs-only', ''
    if theirs == base:
        return ours, 'ours-only', ''
    union = _additive_union(base, ours, theirs)
    if union is not None:
        return union, 'additive', ''
    if file.endswith('.py'):
        union = _collection_tail_union(base, ours, theirs)
        if union is not None:
            return union, 'collection-tail', ''
        if _all_imports(base + ours + theirs):
            return _deduped(ours + theirs), 'imports', ''
    if _all_table_rows(base + ours + theirs):
        return _deduped(ours + theirs), 'table-rows', ''
    return None, 'unresolved', 'both sides changed the same lines (not additive)'


def _additive_union(base: list, ours: list, theirs: list):
    """Both sides inserted their own lines into the same base — weave the insertions.

    None when a side deleted or replaced a base line: that is not an addition. Identical
    added blocks at the same spot are taken once, and a block that is a prefix of the other
    is contained in it; different blocks keep every line — two appended functions share
    `pass` lines, and a line-wise dedupe would eat a body.
    """
    our_adds = _insertions(base, ours)
    their_adds = _insertions(base, theirs)
    if our_adds is None or their_adds is None:
        return None
    out = []
    for pos in range(len(base) + 1):
        left, right = our_adds.get(pos, []), their_adds.get(pos, [])
        if right[:len(left)] == left:
            out.extend(right)                       # ours contained in theirs (or equal)
        elif left[:len(right)] == right:
            out.extend(left)                        # theirs contained in ours
        else:
            out.extend(left + right)
        if pos < len(base):
            out.append(base[pos])
    return out


def _insertions(base: list, side: list):
    """Where the side inserted lines into the base: {base position: lines}; None if not purely additive."""
    adds = {}
    matcher = difflib.SequenceMatcher(None, base, side, autojunk=False)
    for tag, i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            continue
        if tag != 'insert':
            return None
        adds[i1] = side[j1:j2]
    return adds


def _collection_tail_union(base: list, ours: list, theirs: list):
    """The closing-token case: base ends `…X)` / `…X}` / `…X]`, each side appended entries.

    Both sides must keep the base body as a prefix and the same closing token; the entries
    are joined at token level (comma-separated) and the union must parse — standalone or
    wrapped in the matching opening token, since a hunk is usually a collection's tail.
    """
    flat = {'base': ''.join(base).rstrip(), 'ours': ''.join(ours).rstrip(),
            'theirs': ''.join(theirs).rstrip()}
    body = flat['base']
    if not body or body[-1] not in GIT_CONFLICT_CLOSE_OPEN:
        return None
    close = body[-1]
    if not (flat['ours'].endswith(close) and flat['theirs'].endswith(close)):
        return None
    stem = body[:-1].rstrip()
    trimmed = {side: flat[side][:-1].rstrip() for side in flat}
    if not (trimmed['ours'].startswith(stem) and trimmed['theirs'].startswith(stem)):
        return None
    our_extra = trimmed['ours'][len(stem):].strip().strip(',').strip()
    their_extra = trimmed['theirs'][len(stem):].strip().strip(',').strip()
    if not our_extra and not their_extra:
        return None
    if not our_extra:
        return theirs
    if not their_extra:
        return ours
    entries = our_extra if our_extra == their_extra else f'{our_extra}, {their_extra}'
    sep = '' if not stem or stem.endswith(',') else ','
    joined = f'{stem}{sep} {entries}{close}' if stem else f'{entries}{close}'
    if not _fragment_parses(joined, close):
        return None
    ending = '\n' if base and base[-1].endswith('\n') else ''
    return [joined + ending]


def _fragment_parses(text: str, close: str) -> bool:
    """Whether a merged collection tail parses — as it stands or wrapped in its opening token."""
    for candidate in (textwrap.dedent(text), GIT_CONFLICT_CLOSE_OPEN[close] + text):
        try:
            ast.parse(candidate)
            return True
        except (SyntaxError, ValueError):
            continue
    return False


def _all_imports(lines: list) -> bool:
    """Every non-blank line is an import statement — the hunk is an import block."""
    non_blank = [line for line in lines if line.strip()]
    return bool(non_blank) and all(GIT_CONFLICT_IMPORT_RE.match(line) for line in non_blank)


def _all_table_rows(lines: list) -> bool:
    """Every non-blank line is a markdown table row — the hunk is a table body."""
    non_blank = [line for line in lines if line.strip()]
    return bool(non_blank) and all(line.lstrip().startswith('|') for line in non_blank)


def _deduped(lines: list) -> list:
    """The lines in first-seen order, identical lines taken once."""
    return list(dict.fromkeys(lines))


def _merge_diff3(root: Path, ours: str, base: str, theirs: str) -> str:
    """The three-way merge of the stages with diff3 markers, git's own merge machinery."""
    with tempfile.TemporaryDirectory(prefix='git_conflict_') as tmp:
        paths = {}
        for name, text in (('ours', ours), ('base', base), ('theirs', theirs)):
            path = Path(tmp) / name
            path.write_text(text, encoding='utf-8')
            paths[name] = str(path)
        rc, out, err = _git(root, 'merge-file', '-p', '--diff3',
                            '-L', 'ours', '-L', 'base', '-L', 'theirs',
                            paths['ours'], paths['base'], paths['theirs'])
    if rc != 0 and (rc > 127 or err.strip()):
        raise RuntimeError(f'git merge-file failed: {(err or out).strip()[:200]}')
    return out


def _parse_diff3(text: str) -> list:
    """The diff3 render as segments: ('clean', lines) and ('hunk', {line, base, ours, theirs})."""
    lines = text.splitlines(keepends=True)
    segments, clean = [], []
    pos = 0
    while pos < len(lines):
        line = lines[pos]
        if not line.startswith('<<<<<<<'):
            clean.append(line)
            pos += 1
            continue
        if clean:
            segments.append(('clean', clean))
            clean = []
        hunk = {'line': pos + 1, 'ours': [], 'base': [], 'theirs': []}
        side = 'ours'
        pos += 1
        while pos < len(lines) and not lines[pos].startswith('>>>>>>>'):
            marker = lines[pos]
            if marker.startswith('|||||||'):
                side = 'base'
            elif marker.rstrip('\r\n') == '=======':
                side = 'theirs'
            else:
                hunk[side].append(marker)
            pos += 1
        pos += 1                                    # the >>>>>>> line itself
        segments.append(('hunk', hunk))
    if clean:
        segments.append(('clean', clean))
    return segments


def _excerpts(hunk: dict) -> dict:
    """The three sides of a hunk as short report excerpts, each capped at a few lines."""
    out = {}
    for side in ('base', 'ours', 'theirs'):
        lines = ''.join(hunk[side]).splitlines()
        shown = lines[:GIT_CONFLICT_EXCERPT_LINES]
        rest = len(lines) - len(shown)
        out[side] = '\n'.join(shown) + (f'\n... +{rest} line(s)' if rest > 0 else '')
    return out


def _unmerged_stages(root: Path) -> dict:
    """The unmerged files with their stages: {path: {stage: (mode, sha)}} from the index."""
    rc, out, err = _git(root, 'ls-files', '-u', '-z')
    if rc != 0:
        raise RuntimeError(f'git ls-files -u: {err.strip()[:200]}')
    stages = {}
    for record in out.split('\0'):
        if not record:
            continue
        meta, path = record.split('\t', 1)
        mode, sha, stage = meta.split()
        stages.setdefault(path, {})[int(stage)] = (mode, sha)
    return stages


def _git(root: Path, *args, text=True):
    """A git call that keeps the return code and the raw answer: (rc, stdout, stderr)."""
    return git_command_run(root, *args, text=text, timeout=GIT_CONFLICT_TIMEOUT)


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
