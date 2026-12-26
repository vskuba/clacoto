"""Resolve the shared counters of an integration by rule, not by hand.

Search: resolve a shared counter conflict, api level union of names, stats model version max,
repair counter drift, regenerate docs after a pick, dashboard golden regeneration on integrate.
Documentation: deploy_counters

In a busy integration period several branches touch the same few SHARED numbers and lists:
`CLACOTO_API_LEVEL` / `CLACOTO_API_NAMES` in `clacoto_api.py`, `TOOL_STATS_MODEL_VERSION` in
`tool_stats.py`, plus everything rendered from them — the env/alias registry pages, the About
page and its packaged copy, the api-names/about docs blocks. Two branches that each froze a
name both claim the next API level: the mechanical resolver unions the name tuples but cannot
decide the number, and the precheck `api` check stops the result (names moved, level did not).
This module owns the ecosystem rules so the integrate loop applies them automatically:

| situation                                                      | the resolution                 |
|----------------------------------------------------------------|--------------------------------|
| the two sides of a pick each added frozen names                | names: union (ours + theirs'    |
|                                                                | additions), level: max(both)+1  |
| a pick where the merged names differ from the default branch's | level = max(both) + 1           |
| a pick where the names did NOT move, both sides re-levelled    | level = max(both)               |
| `TOOL_STATS_MODEL_VERSION` moved on both sides of a pick       | max(both) + 1                   |
| drift: the merged tree's version sits BELOW the default's      | max(tree, base) + 1             |
| drift: the merged names differ from the default's, level did   | level = base + 1                |
| the tree moved a counter                                       | generated docs regenerate from  |
|                                                                | the merged tree (`deploy_regen`)|
| the profile declares `regen_goldens` (new optional dsh.json    | it runs after the picks; the    |
| key, the dashboard render-identity command)                    | changed goldens commit and are  |
|                                                                | reported as a `counters` row    |

⚠ The rules never decide a REAL code question. A conflicted file that is not one of the two
counter files, a counter file whose conflict touches a line outside the named declarations, a
value that is not a plain whole-line integer, a names collection that does not parse — all
refuse: the markers stay, `deploy_.deploy_regen` gets the generated-docs remainder, and
anything left aborts the pick with the original conflict report and its file list. The suite
stays the safety net, and the batch bisect (`deploy_.deploy_batch`) names the culprit branch.

    cct deploy_.deploy_counters <repo> [--base master]   # repair drift in a clean tree
    cct deploy_.deploy_counters <repo> --plan            # what the rules say, write nothing

Mid-pick the loop hands `deploy_counters_regen` to `git_.git_pick` as the regeneration
callback: counter hunks resolve from the index stages first, then `deploy_regen_conflicts`
gets the rest. Post-pick the loop calls `deploy_counters_repair` for the drift table above.
"""
import argparse
import ast
import difflib
import json
import re
import subprocess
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

from clacoto.deploy_.deploy_profile import (deploy_profile_command, deploy_profile_env,
                                           deploy_profile_fill_token)
from clacoto_tools.git_.git_command import git_command_ask, git_command_run

# The files carrying the shared counters, repo-relative, and the constants each declares.
DEPLOY_COUNTERS_API_FILE = 'src/clacoto/clacoto/clacoto_api.py'
DEPLOY_COUNTERS_STATS_FILE = 'src/clacoto/tool_/tool_stats.py'
DEPLOY_COUNTERS_BY_FILE = {
    DEPLOY_COUNTERS_API_FILE: ('CLACOTO_API_LEVEL', 'CLACOTO_API_NAMES'),
    DEPLOY_COUNTERS_STATS_FILE: ('TOOL_STATS_MODEL_VERSION',),
}

# The marker subject of the commit the loop makes after a counters repair; the scratch-branch
# alignment of the next run recognises its own pass by it and keeps it.
DEPLOY_COUNTERS_COMMIT_MARK = 'chore: shared counters resolved for the integrated set'

# A whole-line integer constant assignment, its trailing comment allowed and preserved by the
# rewrite (the version history notes ride on it). Continuation comment lines belong to the
# declaration's region and never make a refusal.
DEPLOY_COUNTERS_INT_RE = re.compile(r'^(\s*)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\d+)(\s*#.*)?$')

# The opening line of a named collection: `NAME = (` / `[` / `{`.
DEPLOY_COUNTERS_LIST_RE = re.compile(r'^(\s*)([A-Za-z_][A-Za-z0-9_]*)\s*=\s*[(\[{]')

# A string entry of a collection, with or without its trailing comma.
DEPLOY_COUNTERS_ENTRY_RE = re.compile(r"""^\s*(['"])(.*?)\1,?\s*$""")

# A closing token on its own line.
DEPLOY_COUNTERS_CLOSE_LINES = frozenset((')', ']', '}', '))', ']:', '},'))

# One regeneration/golden run's ceiling, seconds: the renderers walk the tree with ast, fast;
# a golden sweep renders pages and may take longer — a hang must not hold the loop.
DEPLOY_COUNTERS_RUN_TIMEOUT = 900.0

# Git questions of this module are local and fast.
DEPLOY_COUNTERS_GIT_TIMEOUT = 60.0

# The repo's check profile — the same file `deploy_integrate` reads. The path stands here
# so the golden step reads it without importing the integrate module back: that module
# imports this one at load, the ring must not close.
DEPLOY_COUNTERS_PROFILE = '.clacoto/dsh.json'


def deploy_counters_regen(repo, python=None) -> list:
    """The pick-conflict resolver of the shared counters; the files it rewrote, or None.

    Search: resolve counter conflict during cherry-pick, union api names on a pick, api level
    max plus one on conflict, stats model version conflict resolve.

    The `regen` callback of `git_.git_pick` in the integrate loop: counter files resolve from
    the index stages first; whatever is still conflicted goes to
    `deploy_.deploy_regen.deploy_regen_conflicts` (the generated docs). A refusal — a real
    code conflict anywhere in the pick — returns None and the pick aborts as before.
    """
    got = deploy_counters_merge(repo, python=python)
    return got['files'] if got['ok'] else None


def deploy_counters_merge(repo, python=None) -> dict:
    """Mid-pick: resolve shared-counter hunks from the three stages; report every decision.

    Search: resolve counter files during a cherry-pick, merge api names union from stages,
    counters merge report.

    Returns:
        dict: `{'ok', 'files', 'merged', 'refused'}` — `ok` True when every conflicted hunk
        came out resolved (counter files by the rules, the rest by the regen machinery);
        `files` the paths to stage; `merged` one note per decision (`{'file', 'what'}`);
        `refused` the files that stayed conflicted. Written files stay written on a refusal —
        the caller's abort restores the branch.
    """
    root = Path(repo).resolve()
    res = {'ok': False, 'files': [], 'merged': [], 'refused': []}
    stages = _unmerged_stages(root)
    if not stages:
        res['refused'].append('no unmerged files')
        return res
    for file in sorted(stages):
        counters = DEPLOY_COUNTERS_BY_FILE.get(file)
        if not counters or not all(one in stages[file] for one in (1, 2, 3)):
            continue
        blob = {one: _stage_text(root, stages[file][one][1]) for one in (1, 2, 3)}
        if any(one is None for one in blob.values()):
            continue
        got = _merge_counter_file(file, counters, blob[1], blob[2], blob[3])
        if got is None:
            continue                            # not the counters' shape — regen or a human
        merged, notes = got
        (root / file).write_text(merged, encoding='utf-8')
        res['files'].append(file)
        res['merged'].extend(notes)
    rest = [one for one in sorted(stages) if _working_marked(root, one)]
    if rest:
        from clacoto.deploy_.deploy_regen import deploy_regen_conflicts
        regen = deploy_regen_conflicts(root, python=python)
        if regen is None:
            res['refused'].extend(one for one in rest if one not in res['files'])
            return res
        res['files'].extend(one for one in regen if one not in res['files'])
    res['refused'] = [one for one in sorted(stages) if _working_marked(root, one)]
    res['ok'] = not res['refused']
    res['files'] = sorted(set(res['files']))
    return res


def deploy_counters_repair(repo, base='', python=None, sides=None, profile=None) -> dict:
    """Post-pick: the drift rules over the merged tree — counters, generated docs, goldens.

    Search: repair counter drift after picks, api level bump when names differ from master,
    model version below the default branch, run regen_goldens after a cherry-pick.

    Args:
        repo: the integration worktree whose tree is repaired.
        base: the default-branch ref the merged declarations compare against; empty — HEAD.
        python: the interpreter for the regen/golden runs; None — this process's one.
        sides: the requested refs whose branches contributed names; when TWO or more of them
            (or a side plus the default) added names of their own, the level the picked commits
            carry is not enough for the union — max over base and all sides + 1.
        profile: the repo's check profile when the caller already holds it (the integrate
            loop passes the worktree's own); None — the golden step reads the profile file.

    Returns:
        dict: `{'ok', 'changes', 'regenerated', 'error'}` — `changes` one entry per repaired
        line `{'file', 'what'}`; `regenerated` the docs/golden files this pass rewrote;
        `error` a golden/generator failure the caller reports as a failed step.

    ⚠ Writes the counter lines, reruns the layer's generators over the merged tree and the
    profile's `regen_goldens` command; never stages, commits or continues — the loop commits
    the pass under `DEPLOY_COUNTERS_COMMIT_MARK`.
    """
    root = Path(repo).resolve()
    res = {'ok': True, 'changes': [], 'regenerated': [], 'error': ''}
    tree = deploy_counters_read(root)
    base_decl = deploy_counters_read(root, base or 'HEAD')
    wanted = _repair_target_level(tree, base_decl, root, sides or [])
    changes = []
    if wanted is not None and isinstance(tree.get('level'), int) and tree['level'] < wanted:
        got = _set_int_line(root, DEPLOY_COUNTERS_API_FILE, 'CLACOTO_API_LEVEL', wanted)
        if got:
            changes.append({'file': DEPLOY_COUNTERS_API_FILE,
                            'what': f'CLACOTO_API_LEVEL {got["old"]} -> {wanted} '
                                    '(the merged names differ from the default branch — max+1)'})
    changes += _repair_stats_version(root, tree, base_decl)
    res['changes'] = changes
    if changes:
        from clacoto.deploy_.deploy_regen import deploy_regen_pages_and_blocks
        res['regenerated'] = deploy_regen_pages_and_blocks(root, python=python)
    goldens, error = _regen_goldens(root, python, profile)
    res['error'] = error
    if goldens:
        res['regenerated'] = sorted(set(res['regenerated']) | set(goldens))
    res['ok'] = not error
    return res


def deploy_counters_read(repo, ref='') -> dict:
    """The shared counters of `repo`: from the working tree, or from `ref`'s blobs.

    Search: read api level and names, read tool stats model version, counters at a ref.

    Returns:
        dict: `{'level', 'names', 'version', 'files'}` — ints or None, `names` the frozen
        tuple (None when unreadable), `files` which counter files exist here. Never raises.
    """
    root = Path(repo)
    api_text = _read_file(root, DEPLOY_COUNTERS_API_FILE, ref)
    stats_text = _read_file(root, DEPLOY_COUNTERS_STATS_FILE, ref)
    decl = _api_decl(api_text)
    return {'level': (decl or {}).get('level'), 'names': (decl or {}).get('names'),
            'version': _int_constant(stats_text, 'TOOL_STATS_MODEL_VERSION')
            if stats_text is not None else None,
            'files': {DEPLOY_COUNTERS_API_FILE: api_text is not None,
                      DEPLOY_COUNTERS_STATS_FILE: stats_text is not None}}


def deploy_counters_format(res: dict) -> str:
    """The counters pass as short lines: what moved, what regenerated, what refused.

    Search: counters report lines, what the counter rules changed, refused counter conflict.
    """
    lines = [f'{one["file"]}: {one["what"]}' for one in res.get('changes') or res.get('merged') or []]
    lines += [f'regenerated {one}' for one in res.get('regenerated', [])]
    if res.get('refused'):
        lines.append('refused (real code): ' + ', '.join(res['refused']))
    if res.get('error'):
        lines.append(f'FAILED: {res["error"]}')
    return '\n'.join(lines) if lines else 'nothing to repair'


# ————— the mid-pick merge —————

def _merge_counter_file(file: str, counters: tuple, base: str, ours: str, theirs: str):
    """One conflicted counter file against its three stages: (merged text, notes), None on refusal."""
    if 'CLACOTO_API_NAMES' in counters:
        return _merge_api_file(file, base, ours, theirs)
    return _merge_version_file(file, base, ours, theirs, counters[0])


def _merge_api_file(file: str, base: str, ours: str, theirs: str):
    """clacoto_api.py: union the frozen names, the level follows the ecosystem rule.

    Names: every entry the picked side added over the fork that ours does not have lands
    after ours' own entries — the union of both branches' frozen surfaces. Level: when the
    merged names differ from the fork's, the union freezes MORE surface than either side
    alone, so the number both sides reached is not enough — max(ours, theirs) + 1; when the
    names did not move and only the level did, the larger side serves. Every line the merge
    differs by on either side must be a declaration line of this file — a conflict that
    touched anything else refuses, whole file, as a real code conflict.
    """
    decl = {}
    for side, text in (('base', base), ('ours', ours), ('theirs', theirs)):
        got = _api_decl(text)
        if got is None or not isinstance(got['level'], int) or got['names'] is None:
            return None
        decl[side] = got
    extra = [one for one in decl['theirs']['names']
             if one not in decl['base']['names'] and one not in decl['ours']['names']]
    merged_names = [*decl['ours']['names'], *extra]
    names_moved = tuple(merged_names) != decl['base']['names']
    levels = (decl['base']['level'], decl['ours']['level'], decl['theirs']['level'])
    level = max(levels[1], levels[2]) + 1 if names_moved else max(levels[1], levels[2])
    merged = _apply_api_edits(ours, level, extra)
    if merged is None:
        return None
    for side_text in (ours, theirs):
        if not _changes_confined(side_text, merged, file):
            return None
    try:
        ast.parse(merged)
    except (SyntaxError, ValueError):
        return None
    out = []
    if level != decl['ours']['level']:
        why = ('the merged names differ from the default branch — max(both)+1'
               if names_moved else 'both sides re-levelled the same surface — max(both)')
        out.append({'file': file, 'what': f'CLACOTO_API_LEVEL {decl["ours"]["level"]} -> {level} '
                    f'({why})'})
    if extra:
        shown = ', '.join(extra[:3]) + (f' +{len(extra) - 3} more' if len(extra) > 3 else '')
        out.append({'file': file, 'what': f'CLACOTO_API_NAMES += {shown} (union of both sides)'})
    return merged, (out or [{'file': file, 'what': 'CLACOTO_API_* already consistent'}])


def _merge_version_file(file: str, base: str, ours: str, theirs: str, name: str):
    """The version-counter case: a whole-line integer moved on both sides — max(both) + 1.

    One side of ours == the fork means the pick applies its value cleanly (mechanical, not
    our business); a value below the default branch's is the drift case the repair pass owns.
    A line with a trailing comment or any conflict outside the declaration refuses.
    """
    values = {}
    for side, text in (('base', base), ('ours', ours), ('theirs', theirs)):
        got = _int_constant(text, name)
        if got is None:
            return None
        values[side] = got
    if values['ours'] != values['base'] and values['theirs'] == values['base']:
        return None
    target = (max(values['ours'], values['theirs']) + 1
              if values['ours'] != values['theirs'] else values['ours'])
    merged = _rewrite_int_line(ours, name, target)
    if merged is None:
        return None
    if not _changes_confined(theirs, merged, file):
        return None
    try:
        ast.parse(merged)
    except (SyntaxError, ValueError):
        return None
    return merged, [{'file': file, 'what': f'{name} {values["ours"]}/{values["theirs"]} -> '
                     f'{target} (both sides moved it — max(both)+1)'}]


def _apply_api_edits(ours: str, level: int, extra_names: list):
    """The ours text with the level line rewritten and the new names inserted before the tail."""
    merged = _rewrite_int_line(ours, 'CLACOTO_API_LEVEL', level)
    if merged is None or not extra_names:
        return merged
    lines = merged.splitlines(keepends=True)
    start = next((i for i, one in enumerate(lines)
                  if (m := DEPLOY_COUNTERS_LIST_RE.match(one.rstrip('\n')))
                  and m.group(2) == 'CLACOTO_API_NAMES'), None)
    if start is None:
        return None
    close = next((i for i in range(start + 1, len(lines))
                  if lines[i].strip().rstrip(',') in DEPLOY_COUNTERS_CLOSE_LINES), None)
    if close is None:
        return None
    indents = [len(one) - len(one.lstrip()) for one in lines[start + 1:close]
               if one.strip() and not one.strip().startswith('#')]
    indent = ' ' * (min(indents) if indents else 4)
    ending = '\n' if lines[close - 1].endswith('\n') or lines[close].endswith('\n') else ''
    if lines[close - 1].strip() and DEPLOY_COUNTERS_ENTRY_RE.match(lines[close - 1].rstrip()) \
            and not lines[close - 1].rstrip().endswith(','):
        lines[close - 1] = lines[close - 1].rstrip('\r\n') + ',' + ending
    insert = [f'{indent}{one!r},{ending}' for one in extra_names]
    lines[close:close] = insert
    return ''.join(lines)


# ————— the post-pick drift rules —————

def _repair_target_level(tree: dict, base: dict, root: Path, sides: list):
    """The level the merged tree must carry: None when nothing moved, else the target.

    Names differ from the default branch's: with ONE contributing side the branch owns its
    bump (a missing bump there is its own precheck failure, not ours to hide) — the target is
    the default's level + 1 only when the tree did not move. With TWO or more sides each
    adding names, the union freezes more surface than any side's bump covered: the target is
    max over the default, the tree and every contributing side, + 1.
    """
    if tree.get('names') is None or base.get('names') is None:
        return None
    if tuple(tree['names']) == tuple(base['names']):
        return None
    if not isinstance(tree.get('level'), int) or not isinstance(base.get('level'), int):
        return None
    contributions = []
    for ref in sides:
        got = deploy_counters_read(root, ref)
        if got['names'] is None or got['level'] is None:
            continue
        if tuple(got['names']) != tuple(base['names']):
            contributions.append(got)
    if len(contributions) >= 2 or not contributions:
        target = max([base['level'], tree['level'], *[one['level'] for one in contributions]])
        return target + 1
    target = max(base['level'], tree['level'])
    return target + 1 if tree['level'] <= base['level'] else None


def _repair_stats_version(root: Path, tree: dict, base: dict) -> list:
    """A version below the default branch's (a stale branch, drift): max(both) + 1."""
    if not isinstance(tree.get('version'), int) or not isinstance(base.get('version'), int):
        return []
    if tree['version'] >= base['version']:
        return []
    target = base['version'] + 1
    got = _set_int_line(root, DEPLOY_COUNTERS_STATS_FILE, 'TOOL_STATS_MODEL_VERSION', target)
    if got is None:
        return []
    return [{'file': DEPLOY_COUNTERS_STATS_FILE,
             'what': f'TOOL_STATS_MODEL_VERSION {got["old"]} -> {target} '
                     '(below the default branch — max(both)+1)'}]


# ————— reading and writing the declaration lines —————

def _api_decl(text):
    """The `{'level', 'names'}` declarations of clacoto_api.py as data, via `ast`; None broken.

    The module is never imported: a conflicted or half-merged file must read as text.
    """
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    level, names = None, None
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        key = node.targets[0].id
        if key == 'CLACOTO_API_LEVEL' and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, int):
            level = node.value.value
        elif key == 'CLACOTO_API_NAMES' and isinstance(node.value, (ast.Tuple, ast.List)):
            names = tuple(one.value for one in node.value.elts if isinstance(one.value, str))
    return {'level': level, 'names': names}


def _int_constant(text, name):
    """The value of a whole-line `NAME = N`; None when absent, marked, or commented over."""
    if text is None:
        return None
    for line in text.splitlines():
        match = DEPLOY_COUNTERS_INT_RE.match(line)
        if match and match.group(2) == name:
            return int(match.group(3))
    return None


def _rewrite_int_line(text: str, name: str, value: int):
    """The text with the `NAME = N` line set to `value`, its trailing comment kept.

    Only the number moves: the version history note that rides on the line stays byte for
    byte. A name that appears on no qualifying line answers None — the caller refuses.
    """
    out, hit = [], False
    pattern = re.compile(rf'^\s*{re.escape(name)}\s*=(?!=)')
    for line in text.splitlines(keepends=True):
        match = DEPLOY_COUNTERS_INT_RE.match(line.rstrip('\n'))
        if match and match.group(2) == name:
            hit = True
            ending = '\n' if line.endswith('\n') else ''
            out.append(f'{match.group(1)}{name} = {value}{match.group(4) or ""}{ending}')
        else:
            if pattern.match(line) and not DEPLOY_COUNTERS_INT_RE.match(line.rstrip('\n')):
                return None       # the constant is written in a shape we must not touch
            out.append(line)
    return ''.join(out) if hit else None


def _set_int_line(root: Path, rel: str, name: str, value: int):
    """Rewrite the whole-line integer constant in a file; `{'old', 'new'}` when it moved."""
    path = root / rel
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return None
    old = _int_constant(text, name)
    if old is None or old == value:
        return None
    merged = _rewrite_int_line(text, name, value)
    if merged is None:
        return None
    path.write_text(merged, encoding='utf-8')
    return {'old': old, 'new': value}


def _changes_confined(side: str, merged: str, file: str) -> bool:
    """Every line this side differs by from the merged text is a declaration line of the file.

    A conflicted counter file is the counters' business only while both sides differ from the
    merge result exclusively inside the named declarations (the level/version line, the names
    collection). A difference on any other line means the conflict reached real code — refuse,
    and the pick aborts with the original report.
    """
    counters = DEPLOY_COUNTERS_BY_FILE.get(file, ())
    for a, b in ((side, merged), (merged, side)):
        la, lb = a.splitlines(), b.splitlines()
        blocks, start = [], None
        for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, la, lb,
                                                             autojunk=False).get_opcodes():
            if tag == 'equal':
                if start is not None:
                    blocks.append((start, i1))
                    start = None
            elif start is None:
                start = i1
        if start is not None:
            blocks.append((start, len(la)))
        for one, two in blocks:
            if not _region_ok(la[one:two], counters):
                return False
    return True


def _region_ok(lines: list, counters) -> bool:
    """The differing region is made only of counter lines, collection entries and structure."""
    for line in lines:
        stripped = line.strip()
        match = DEPLOY_COUNTERS_INT_RE.match(line.rstrip())
        if match and match.group(2) in counters:
            continue
        opener = DEPLOY_COUNTERS_LIST_RE.match(line.rstrip())
        if opener and opener.group(2) in counters:
            continue
        if not stripped or stripped.startswith('#') or stripped.rstrip(',') in \
                DEPLOY_COUNTERS_CLOSE_LINES:
            continue
        if DEPLOY_COUNTERS_ENTRY_RE.match(line) and ':' in stripped:
            continue
        return False
    return True


def _working_marked(root: Path, file: str) -> bool:
    """Whether the working copy of an unmerged path still carries conflict markers."""
    try:
        text = (root / file).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return any(line.startswith('<<<<<<<') for line in text.splitlines())


def _unmerged_stages(root: Path) -> dict:
    """`{path: {stage: (mode, sha)}}` for every unmerged file of the pick in progress.

    Any file whose stages are not all regular text blobs answers {} — this resolver of
    counters is a text resolver; git keeps its own word for the rest.
    """
    out = git_command_ask(root, 'ls-files', '-u', '-z', timeout=DEPLOY_COUNTERS_GIT_TIMEOUT)
    if not out:
        rc, plain, _ = git_command_run(root, 'ls-files', '--unmerged',
                                       timeout=DEPLOY_COUNTERS_GIT_TIMEOUT)
        if rc != 0:
            return {}
        out = '\0'.join(plain.splitlines()) + '\0'
    stages = {}
    for record in out.split('\0'):
        if not record.strip():
            continue
        parts = record.split('\t', 1)
        if len(parts) != 2:
            return {}
        meta, path = parts
        bits = meta.split()
        if len(bits) != 3 or bits[0] not in ('100644', '100755'):
            return {}
        stages.setdefault(path, {})[int(bits[2])] = (bits[0], bits[1])
    return stages


def _stage_text(root: Path, sha: str):
    """The text of one index stage blob; None when unreadable or binary."""
    rc, blob, _ = git_command_run(root, 'cat-file', 'blob', sha, text=False,
                                  timeout=DEPLOY_COUNTERS_GIT_TIMEOUT)
    if rc != 0 or not isinstance(blob, bytes) or b'\x00' in blob:
        return None
    try:
        return blob.decode('utf-8')
    except UnicodeDecodeError:
        return None


# ————— the generators and the goldens —————

def _regen_goldens(root: Path, python, profile=None) -> tuple:
    """The profile's optional `regen_goldens` command: (changed files, error).

    A repo whose dashboard render-identity goldens live outside the docs machinery declares
    its regeneration in `.clacoto/dsh.json`, e.g.
    `"regen_goldens": "PYTHONPATH=src:. {python} -m tool_.tool_dashboard_golden --regen"`.
    It runs in the worktree after the picks; the files it left modified are returned for the
    counters commit and reported in the row. No key — nothing runs; a failing or hanging
    command is the error the caller shows — never a silent skip. `profile` — the caller's
    own read of the profile when it holds one; None — the golden step reads the file.
    """
    command = _profile_golden_command(root, profile)
    if not command:
        return [], ''
    fill = {'python': python or sys.executable, 'repo': str(root), 'worktree': str(root),
            'layer_src': str(Path(__file__).resolve().parents[1].parent),
            'regen_python': python or deploy_profile_fill_token('regen_python', {})}
    try:
        argv = deploy_profile_command(command, fill)
    except RuntimeError as bad:
        return [], f'regen_goldens: {bad}'
    env = deploy_profile_env()
    try:
        done = subprocess.run(argv, cwd=str(root), env=env, capture_output=True, text=True,
                              timeout=DEPLOY_COUNTERS_RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [], f'regen_goldens timed out after {DEPLOY_COUNTERS_RUN_TIMEOUT:g} s'
    except OSError as bad:
        return [], f'regen_goldens could not run: {bad}'
    if done.returncode != 0:
        tail = ((done.stdout or '') + (done.stderr or '')).strip().splitlines()[-3:]
        return [], f'regen_goldens rc {done.returncode}: ' + ' / '.join(tail)
    out = git_command_ask(root, 'diff', '--name-only', timeout=DEPLOY_COUNTERS_GIT_TIMEOUT)
    untracked = git_command_ask(root, 'ls-files', '--others', '--exclude-standard',
                                timeout=DEPLOY_COUNTERS_GIT_TIMEOUT)
    return sorted(set(out.splitlines()) | set(untracked.splitlines())), ''


def _profile_golden_command(root: Path, profile=None):
    """The `regen_goldens` value of the repo's profile; '' when absent or unreadable.

    The caller that already holds the profile passes it in (the integrate loop); without
    one the profile file is read here — the trivial read stands inline on purpose:
    importing `deploy_integrate` back would close the ring, that module imports this one
    at load.
    """
    if profile is None:
        try:
            with open(Path(root) / DEPLOY_COUNTERS_PROFILE, encoding='utf-8') as handle:
                profile = json.load(handle)
        except (OSError, ValueError):
            profile = {}
        if not isinstance(profile, dict):
            profile = {}
    value = profile.get('regen_goldens')
    return value if isinstance(value, (str, list)) and value else ''


def _read_file(root: Path, rel: str, ref=''):
    """The file's text from the working tree, or from `ref`'s blob; None when neither answers."""
    if not ref:
        try:
            return (root / rel).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            return None
    rc, out, _ = git_command_run(root, 'show', f'{ref}:{rel}', text=False,
                                 timeout=DEPLOY_COUNTERS_GIT_TIMEOUT)
    if rc != 0:
        return None
    try:
        return out.decode('utf-8')
    except (UnicodeDecodeError, AttributeError):
        return None


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_counters',
        description='Resolve the shared counters of an integration by rule.')
    ap.add_argument('repo', nargs='?', default='.', help='the checkout to repair')
    ap.add_argument('--base', default='', help='the default branch to compare against; empty — HEAD')
    ap.add_argument('--plan', action='store_true', help='print what the rules say, write nothing')
    ap.add_argument('--json', action='store_true', help='answer with the machine report')
    ns = ap.parse_args(argv)
    if ns.plan:
        tree = deploy_counters_read(ns.repo)
        base = deploy_counters_read(ns.repo, ns.base or 'HEAD')
        report = {'ok': True, 'changes': _plan_changes(tree, base), 'regenerated': []}
    else:
        report = deploy_counters_repair(ns.repo, base=ns.base)
    print(json.dumps(report, ensure_ascii=False) if ns.json else deploy_counters_format(report))
    return 0 if report['ok'] else 1


def _plan_changes(tree: dict, base: dict) -> list:
    """What the drift rules WOULD say, computed from the two reads without writing."""
    out = []
    if (tree.get('names') is not None and base.get('names') is not None
            and tuple(tree['names']) != tuple(base['names'])
            and isinstance(tree.get('level'), int) and isinstance(base.get('level'), int)
            and tree['level'] <= base['level']):
        out.append({'file': DEPLOY_COUNTERS_API_FILE,
                    'what': f"CLACOTO_API_LEVEL {tree['level']} -> "
                            f"{base['level'] + 1} (names moved, the level did not)"})
    if (isinstance(tree.get('version'), int) and isinstance(base.get('version'), int)
            and tree['version'] < base['version']):
        out.append({'file': DEPLOY_COUNTERS_STATS_FILE,
                    'what': f"TOOL_STATS_MODEL_VERSION {tree['version']} -> "
                            f"{base['version'] + 1} (below the default branch)"})
    return out


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
