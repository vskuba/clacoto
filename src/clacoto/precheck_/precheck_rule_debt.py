"""The `debt` precheck rule: one check, one answer.

Search: debt precheck rule, lint debt ratchet, whole-tree rule counts grew.
Documentation: deploy_precheck
"""
import hashlib
import json
import os
import subprocess
import tempfile
from clacoto.clacoto.clacoto_journal import clacoto_journal_append
from clacoto.deploy_.deploy_place import deploy_place
from clacoto_tools.config_.config_root import config_root_project_main
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_DEBT_SHOW, DEPLOY_PRECHECK_DEBT_TOP_FILES

def precheck_rule_debt(base: Path, going) -> list[dict]:
    """The debt ratchet: a rule whose whole-tree `--full` count grew since the base holds the deploy.

    Search: debt precheck rule, deploy precheck debt check.

    ## ⚠⚠ Why counts when `lint` already reads the files

    `lint` judges **changed** code, so a rule's whole-repo debt — the `--full` picture —
    stays invisible: a fresh repo showed 642 findings nobody ever counted, and nothing
    stopped the 643rd. Growth usually surfaces as a `lint` stop anyway, but not always:
    an untracked new file is outside `_changed`, so `lint` hides it and the ratchet does
    not. The ratchet is the backstop for every such hole, and its side product — the
    per-rule counts of every run — is what makes the debt visible in the stats report
    (`docs/rule/pattern_tool.md`).

    ⚠ Shrinking counts never hold the deploy: paying debt down is optional, adding it
    is not. The comparison is against the **base tree** (the selected base ref), not
    the branch tip — what the repo inherits is what it may not grow on top of.

    ⚠ The base counts are the slow half: the base tree is unpacked once per tree hash
    into `~/.cache/clacoto/lint_debt/` and re-linted only when the base moves.
    """
    spots = precheck_base.precheck_base_code_dir_names(base, *precheck_base.DEPLOY_PRECHECK_SRCS, precheck_base.DEPLOY_PRECHECK_HOOKS)
    if not spots:
        return [precheck_base.precheck_base_note('debt', f'{precheck_base.DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    now = _debt_now(base, spots)
    before = _debt_base(base, spots)
    _debt_record(base, now, before)

    if before is None:
        return [precheck_base.precheck_base_note('debt', f'base {precheck_base.precheck_base_base_ref(base)} is not visible — the ratchet is silent')]

    out = []
    for kind in sorted(set(now['counts']) | set(before['counts'])):
        low, high = int(before['counts'].get(kind, 0)), int(now['counts'].get(kind, 0))
        if high <= low:
            continue
        fresh = sorted(now['ids'].get(kind, ()) - set(before['ids'].get(kind, ())))
        more = f' … and {len(fresh) - DEPLOY_PRECHECK_DEBT_SHOW} more' \
            if len(fresh) > DEPLOY_PRECHECK_DEBT_SHOW else ''
        out.append({'check': 'debt', 'level': DEPLOY_PRECHECK_STOP, 'where': '',
                    'what': f"{kind} debt grew {low} → {high}"
                            + (f': new {", ".join(fresh[:DEPLOY_PRECHECK_DEBT_SHOW])}{more}' if fresh else '')})
    return out

def _debt_now(base: Path, spots) -> dict:
    """The current per-rule counts and offender ids of the tree under check."""
    return _debt_snapshot(precheck_base.precheck_base_lint_rows(base, spots), base)

def _debt_base(base: Path, spots):
    """The base tree's per-rule counts and ids, cached by tree hash; None — the base is invisible.

    Search: lint debt counts of the base revision, cache code_lint by tree hash.
    """
    place = deploy_place(base)
    ref = precheck_base.precheck_base_base_ref(base)
    # A package in a subfolder is compared with its own folder of the base, not with the root of the repository.
    tree = precheck_base.precheck_base_git_answer(place['git_root'], 'rev-parse', '--verify', '--quiet',
                       f"{ref}:{place['subdir']}" if place['subdir'] else f'{ref}^{{tree}}')
    if not tree:
        return None
    moved = _debt_moved(base, spots)
    cache = _debt_cache_file(tree, moved)
    try:
        if cache.is_file():
            snap = json.loads(cache.read_text(encoding='utf-8'))
            snap['ids'] = {one: set(mark) for one, mark in snap['ids'].items()}
            return snap
    except (OSError, ValueError):
        pass                             # a cache is a cache — a broken one just recomputes

    rows = _debt_base_snapshot(base, tree, spots, moved)
    if rows is None:
        return None
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'counts': rows['counts'],
                                     'ids': {one: sorted(mark)
                                            for one, mark in rows['ids'].items()}},
                                    ensure_ascii=False), encoding='utf-8')
        for old in sorted(cache.parent.glob('*.json'),
                          key=lambda one: one.stat().st_mtime, reverse=True)[20:]:
            old.unlink(missing_ok=True)  # a bounded cache: the newest trees, the rest is dust
    except OSError:
        pass
    return rows

def _debt_base_snapshot(base: Path, tree: str, spots, moved=None):
    """The code dirs of the base tree, unpacked to a temp dir and counted; None — nothing to unpack.

    Search: lint a git revision without touching the tree, git archive unpack for debt.

    ⚠ `git archive` + `tar`: read-only, no second worktree, no new ref — the tree under
    check is never moved, and an odd checkout (a dirty file, a locked index) cannot
    distort the base counts.

    ⚠ A file that moved into a code dir brings its old debt along: it is counted at its former
    place and named by the new one, or a package folder renamed whole reads as all-new debt.
    """
    moved = moved or {}
    git_root = deploy_place(base)['git_root']        # from a subfolder git would look for that folder inside `tree`
    dirs = [one for one in spots if precheck_base.precheck_base_git_answer(git_root, 'ls-tree', '--name-only',
                                                tree, '--', one)]
    former = sorted({old.split('/')[0] for old in moved if '/' in old} - set(dirs))
    kept = tuple(f'{one}/' for one in dirs)
    dirs += former
    if not dirs:
        return None
    with tempfile.TemporaryDirectory(prefix='clacoto-debt-') as tmp:
        try:
            unpacked = subprocess.run(
                ['git', '-C', str(git_root), 'archive', '--format=tar', tree, '--', *dirs],
                capture_output=True, check=False)
            if unpacked.returncode != 0:
                return None
            extracted = subprocess.run(['tar', '-x', '-C', tmp, '-f', '-'],
                                       input=unpacked.stdout, capture_output=True, check=False)
            if extracted.returncode != 0:
                return None
            root = Path(tmp)
            rows = precheck_base.precheck_base_code_rows(root, [one for one in dirs if (root / one).is_dir()], '')
            counted = []
            for one in rows:
                where = os.path.relpath(str(one['file']), str(root))
                if where in moved or where.startswith(kept):
                    counted.append({**one, 'file': str(root / moved.get(where, where))})
            return _debt_snapshot(counted, root)
        except OSError:
            return None

def _debt_moved(base: Path, spots) -> dict:
    """`{former path: new path}` of the files that came into the code dirs from outside them.

    Search: files moved since the base revision, lint debt of renamed files.
    """
    inside = tuple(f'{one}/' for one in spots)
    answer = precheck_base.precheck_base_git_answer(base, 'diff', '-M', '--relative', '--name-status', '--diff-filter=R', '-l0',
                         precheck_base.precheck_base_base_ref(base), '--')
    pairs = [one.split('\t')[1:3] for one in answer.splitlines() if one.count('\t') == 2]
    return {old: new for old, new in pairs
            if new.startswith(inside) and not old.startswith(inside)}

def _debt_snapshot(rows, root) -> dict:
    """Counts per rule and `{kind: {relpath::name}}` from `code_lint` rows, paths under `root`.

    The snapshot also counts the STOP findings (a row without a level is a stop, as in
    `code_lint`) and the files with the most findings, capped — the `lint.debt` event's
    extra facts the report reads beside the per-rule counts.
    """
    counts, ids, files = {}, {}, {}
    stop = 0
    for one in rows:
        kind = one['kind']
        counts[kind] = counts.get(kind, 0) + 1
        if str(one.get('level', 'stop')) == 'stop':
            stop += 1
        try:
            where = os.path.relpath(str(one['file']), str(root))
        except ValueError:               # a foreign drive (Windows) — the absolute path is the id
            where = str(one['file'])
        ids.setdefault(kind, set()).add(f"{where}::{one['name']}")
        files[where] = files.get(where, 0) + 1
    top_files = [{'file': file, 'count': n} for file, n in
                 sorted(files.items(), key=lambda one: -one[1])[:DEPLOY_PRECHECK_DEBT_TOP_FILES]]
    return {'counts': counts, 'ids': ids, 'stop': stop, 'top_files': top_files}

def _debt_record(base: Path, now: dict, before) -> None:
    """One `lint.debt` journal event per run: the counts themselves — the report reads
    the trend, the ratchet never does. Failure-soft, like every journal write.

    Search: lint debt journal record, per-run debt counts event.

    ⚠ Attributed to the MAIN checkout: a run in a linked worktree is the repo's fact,
    the same subject the stats report buckets by (`tests.run` does the same).
    """
    try:
        counts = {one: int(now['counts'].get(one, 0))
                  for one in sorted(set(now['counts']) | set((before or {}).get('counts') or {}))}
        main = _debt_repo(base)
        name = main.name or base.name
        was = os.getcwd()
        try:
            if main.is_dir():
                os.chdir(main)
            clacoto_journal_append('lint.debt',
                                   {'repo': name, 'counts': counts,
                                    'stop': int(now.get('stop') or 0),
                                    'top_files': list(now.get('top_files') or [])},
                                   project=name)
        finally:
            os.chdir(was)
    except Exception:                    # noqa: BLE001 — the record must not break the checks
        pass

def _debt_repo(base: Path) -> Path:
    """The project root in the MAIN checkout — the name and subject the record is filed under."""
    try:
        root = config_root_project_main(base)
        return root if root is not None else base
    except Exception:                    # noqa: BLE001 — a repo fact must not break the record
        return base

def _debt_cache_file(tree: str, moved=None) -> Path:
    """The cache slot of one base tree and of the moves counted with it: the home is re-read at
    call time, so a test with a temporary home redirects the cache without re-import (`_target`
    journal way)."""
    mark = hashlib.sha256(json.dumps(moved, sort_keys=True).encode()).hexdigest()[:12] if moved else ''
    return Path.home() / '.cache' / 'clacoto' / 'lint_debt' / f"{tree}{'-' + mark if mark else ''}.json"

