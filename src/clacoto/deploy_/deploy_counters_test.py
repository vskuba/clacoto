"""Tests for deploy_counters: the shared-counter merge rules, the drift repair and the goldens.

Every repository is synthetic: the two counter files written as the layer shapes them (the
frozen-names tuple, the version constant with its history comment). Mid-pick cases start from
a real `git cherry-pick` conflict — the three index stages are git's own; the repair cases
work on a clean tree. The generators and the golden command are replaced where the test is
about the RULE, not the renderer; `deploy_regen_test.py` covers the renderers themselves.
"""
import json
import subprocess

from pathlib import Path

from clacoto.deploy_.deploy_counters import (DEPLOY_COUNTERS_API_FILE, DEPLOY_COUNTERS_STATS_FILE,
                                             deploy_counters_merge, deploy_counters_read,
                                             deploy_counters_regen, deploy_counters_repair)


# ————— the mid-pick merge —————

def test_names_union_and_level_takes_max_plus_one(tmp_path):
    """Two branches, each froze its own name and bumped the level to 6: the merged pick unions
    the names and lifts the level above both — the union freezes more surface than either."""
    repo = _counters_repo(tmp_path)
    _branch(repo, 'left', level=6, names=('a:one', 'a:two', 'a:left'), version=9)
    _branch(repo, 'right', level=6, names=('a:one', 'a:two', 'a:right'), version=10)
    _integrate(repo, 'left', 'right')                           # conflicts in both files

    got = deploy_counters_merge(repo)

    assert got['ok'], got['refused']
    assert sorted(got['files']) == sorted([DEPLOY_COUNTERS_API_FILE, DEPLOY_COUNTERS_STATS_FILE])
    text = _read(repo, DEPLOY_COUNTERS_API_FILE)
    assert 'CLACOTO_API_LEVEL = 7' in text
    assert "'a:left'," in text and "'a:right'," in text         # the union of both sides
    assert '<<<<<<<' not in text
    assert 'TOOL_STATS_MODEL_VERSION = 11' in _read(repo, DEPLOY_COUNTERS_STATS_FILE)
    assert 'max(both)+1' in json.dumps(got['merged'])


def test_level_only_conflict_takes_the_larger_side(tmp_path):
    """Only the number moved (the names stayed): the larger side serves, no extra bump."""
    repo = _counters_repo(tmp_path)
    _branch(repo, 'left', level=6)
    _branch(repo, 'right', level=7)
    _integrate(repo, 'left', 'right')

    got = deploy_counters_merge(repo)

    assert got['ok'], got['refused']
    assert 'CLACOTO_API_LEVEL = 7' in _read(repo, DEPLOY_COUNTERS_API_FILE)
    assert 'a:one' in _read(repo, DEPLOY_COUNTERS_API_FILE)


def test_the_pick_continues_through_the_counters_callback(tmp_path):
    """As the git_pick regen callback the merge returns the files to stage and the pick lands."""
    from clacoto_tools.git_.git_pick import git_pick_apply
    repo = _counters_repo(tmp_path)
    # the level lines take DIFFERENT numbers: not an additive hunk — the mechanical resolver
    # cannot weave them, so the counters callback is the one that finishes the pick
    _branch(repo, 'left', level=6, names=('a:one', 'a:two', 'a:left'))
    _branch(repo, 'right', level=7, names=('a:one', 'a:two', 'a:right'))
    _git(repo, 'checkout', '-qb', 'integrated', 'master')
    _git(repo, 'cherry-pick', _rev(repo, 'left'))
    sha = _rev(repo, 'right')

    got = git_pick_apply(repo, sha, regen=lambda where: deploy_counters_regen(where))

    assert got['status'] == 'picked'
    assert DEPLOY_COUNTERS_API_FILE in got['regenerated']
    text = _read(repo, DEPLOY_COUNTERS_API_FILE)
    assert '<<<<<<<' not in text
    assert 'CLACOTO_API_LEVEL = 8' in text              # max(6, 7) + 1, the names union moved
    assert "'a:left'," in text and "'a:right'," in text
    assert _git(repo, 'log', '-1', '--format=%s').startswith('right api')


def test_a_real_code_conflict_in_a_counter_file_stays_a_failure(tmp_path):
    """The clash reaches a line outside the declarations: the rules refuse, the markers stay."""
    repo = _counters_repo(tmp_path)
    _branch(repo, 'left', level=6, api_extra='RUNNER = "left"\n')
    _branch(repo, 'right', level=6, api_extra='RUNNER = "right"\n')
    _integrate(repo, 'left', 'right')

    got = deploy_counters_merge(repo)

    assert not got['ok']
    assert DEPLOY_COUNTERS_API_FILE in got['refused']
    assert '<<<<<<<' in _read(repo, DEPLOY_COUNTERS_API_FILE)
    _git(repo, 'cherry-pick', '--abort', check=False)


def test_a_conflict_only_in_foreign_files_leaves_the_merge_refusing(tmp_path):
    """Files the rules do not own: nothing to merge, the callback refuses, regen gets its turn."""
    repo = _counters_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'left')
    _commit(repo, 'notes.md', 'left\n', 'left notes')
    sha = _rev(repo, 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'right')
    _commit(repo, 'notes.md', 'right\n', 'right notes')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'cherry-pick', sha, check=False)
    _git(repo, 'cherry-pick', _rev(repo, 'right'), check=False)

    got = deploy_counters_merge(repo)

    assert not got['ok']
    assert got['files'] == []


# ————— the drift repair —————

def test_repair_bumps_the_level_when_names_moved_without_it(tmp_path):
    """A branch landed names, the level stayed the default's: the tree takes base + 1."""
    repo = _counters_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, DEPLOY_COUNTERS_API_FILE, _api_text(level=5, names=('a:one', 'a:two', 'a:new')),
            'names without a bump')
    _integrate(repo, 'feature')

    got = deploy_counters_repair(repo, base='master')

    assert [one['file'] for one in got['changes']] == [DEPLOY_COUNTERS_API_FILE]
    assert 'CLACOTO_API_LEVEL = 6' in _read(repo, DEPLOY_COUNTERS_API_FILE)


def test_repair_lifts_the_level_over_both_sides_when_two_branches_added_names(tmp_path):
    """Two branches, each froze a name and bumped to 6: the union needs the level above both."""
    repo = _counters_repo(tmp_path)
    _branch(repo, 'left', level=6, names=('a:one', 'a:two', 'a:left'))
    _branch(repo, 'right', level=6, names=('a:one', 'a:right', 'a:two'))   # added elsewhere
    _integrate(repo, 'left', 'right')                                      # both apply clean

    got = deploy_counters_repair(repo, base='master', sides=[_rev(repo, 'left'),
                                                             _rev(repo, 'right')])

    assert 'CLACOTO_API_LEVEL = 7' in _read(repo, DEPLOY_COUNTERS_API_FILE)
    assert got['changes'] and 'max+1' in got['changes'][0]['what']


def test_repair_takes_the_max_when_the_tree_sits_below_the_default(tmp_path):
    """A stale branch's version under a moved default (drift, no conflict): max + 1 over both."""
    repo = _counters_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'stale')
    _commit(repo, DEPLOY_COUNTERS_STATS_FILE,
            '"""Stats."""\nTOOL_STATS_MODEL_VERSION = 9  # 9: an old shape\n', 'stale version')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, DEPLOY_COUNTERS_STATS_FILE,
            '"""Stats."""\nTOOL_STATS_MODEL_VERSION = 12  # 12: the default moved\n',
            'default moves')
    _git(repo, 'checkout', '-q', 'stale')                      # the integrated tree sits at 9

    got = deploy_counters_repair(repo, base='master')

    assert got['changes'], got
    assert 'TOOL_STATS_MODEL_VERSION = 13' in _read(repo, DEPLOY_COUNTERS_STATS_FILE)
    assert 'max(both)+1' in got['changes'][0]['what']


def test_repair_leaves_consistent_counters_alone(tmp_path):
    """Nothing moved: no changes, no writes, the version note untouched."""
    repo = _counters_repo(tmp_path)
    before = _read(repo, DEPLOY_COUNTERS_STATS_FILE)

    got = deploy_counters_repair(repo, base='master')

    assert got == {'ok': True, 'changes': [], 'regenerated': [], 'error': ''}
    assert _read(repo, DEPLOY_COUNTERS_STATS_FILE) == before


def test_read_answers_nones_for_a_repo_without_the_counters(tmp_path):
    """A plain project repo: the counters simply are not there, and nothing raises."""
    repo = tmp_path / 'plain'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'file.txt', 'x\n', 'base')

    assert deploy_counters_read(repo) == {'level': None, 'names': None, 'version': None,
                                          'files': {DEPLOY_COUNTERS_API_FILE: False,
                                                    DEPLOY_COUNTERS_STATS_FILE: False}}


# ————— the goldens —————

def test_regen_goldens_runs_the_declared_command_and_reports_the_files(tmp_path):
    """The profile's optional `regen_goldens` runs in the worktree; its changed files come back."""
    repo = _counters_repo(tmp_path)
    (repo / 'golden.html').write_text('old\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'a golden')
    _profile(repo, {'regen_goldens': '{python} -c "open(\'golden.html\',\'w\').write(\'new\\n\')"'}
             )
    got = deploy_counters_repair(repo, base='master')

    assert got['regenerated'] == ['golden.html']
    assert (repo / 'golden.html').read_text(encoding='utf-8') == 'new\n'


def test_a_failing_golden_command_is_reported_as_the_error(tmp_path):
    """A golden regeneration that dies is the step's failure — never a silent skip."""
    repo = _counters_repo(tmp_path)
    _profile(repo, {'regen_goldens': 'exit 3'})

    got = deploy_counters_repair(repo, base='master')

    assert not got['ok']
    assert 'rc 3' in got['error']


def test_repair_uses_the_profile_the_caller_passes(tmp_path):
    """The integrate loop hands its own profile read down — the golden step runs from it."""
    repo = _counters_repo(tmp_path)
    (repo / 'golden.html').write_text('old\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'a golden')

    got = deploy_counters_repair(repo, base='master', profile={
        'regen_goldens': '{python} -c "open(\'golden.html\',\'w\').write(\'new\\n\')"'})

    assert got['regenerated'] == ['golden.html']
    assert (repo / 'golden.html').read_text(encoding='utf-8') == 'new\n'


def test_an_empty_profile_from_the_caller_runs_no_goldens(tmp_path):
    """An explicitly empty profile is the caller's answer — the file on disk is not consulted."""
    repo = _counters_repo(tmp_path)
    _profile(repo, {'regen_goldens': 'exit 3'})

    got = deploy_counters_repair(repo, base='master', profile={})

    assert got == {'ok': True, 'changes': [], 'regenerated': [], 'error': ''}


# ————— helpers —————

def _counters_repo(tmp_path) -> Path:
    """A synthetic repo carrying the two counter files at level 5, names two, version 8."""
    repo = tmp_path / 'demo'
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'file.txt', 'base\n', 'base')
    _commit(repo, DEPLOY_COUNTERS_API_FILE, _api_text(), 'api file')
    _commit(repo, DEPLOY_COUNTERS_STATS_FILE, _stats_text(), 'stats file')
    return repo


def _branch(repo, name, level=5, names=None, version=None, api_extra='', stats_extra=''):
    """A branch off master: one commit rewriting the counter files it moves."""
    names = ('a:one', 'a:two') if names is None else names
    _git(repo, 'checkout', '-qb', name)
    api = repo / DEPLOY_COUNTERS_API_FILE
    api.parent.mkdir(parents=True, exist_ok=True)
    api.write_text(_api_text(level=level, names=names, extra=api_extra), encoding='utf-8')
    if version is not None:
        stats = repo / DEPLOY_COUNTERS_STATS_FILE
        stats.parent.mkdir(parents=True, exist_ok=True)
        stats.write_text(_stats_text(version=version, extra=stats_extra), encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', f'{name} api')
    _git(repo, 'checkout', '-q', 'master')


def _integrate(repo, *names):
    """A scratch branch at master with the given branches cherry-picked, in order."""
    _git(repo, 'checkout', '-qb', 'integrated', 'master')
    for name in names:
        _git(repo, 'cherry-pick', _rev(repo, name), check=False)


def _api_text(level=5, names=('a:one', 'a:two'), extra=''):
    body = ''.join(f'    {one!r},\n' for one in names)
    return (f'"""Api."""\n{extra}CLACOTO_API_LEVEL = {level}\n\n'
            f'CLACOTO_API_NAMES = (\n{body})\n')


def _stats_text(version=8, extra=''):
    return (f'"""Stats."""\n{extra}TOOL_STATS_MODEL_VERSION = {version}  # {version}: a note\n')


def _commit(repo, file, text, message) -> None:
    path = repo / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _profile(repo, updates) -> None:
    """Merge keys into the repo's committed `.clacoto/dsh.json`."""
    spot = repo / '.clacoto' / 'dsh.json'
    spot.parent.mkdir(exist_ok=True)
    data = json.loads(spot.read_text(encoding='utf-8')) if spot.is_file() else {}
    data.update(updates)
    spot.write_text(json.dumps(data), encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'profile')


def _read(repo, rel) -> str:
    return (repo / rel).read_text(encoding='utf-8')


def _rev(repo, ref) -> str:
    return _git(repo, 'rev-parse', ref)


def _git(repo, *args, check=True) -> str:
    got = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                          '-c', 'core.hooksPath=/dev/null', '-C', str(repo), *args],
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0 or not check, (args, got.stderr)
    return got.stdout.strip()
