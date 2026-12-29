"""Tests for `deploy_matrix`: floor/newest dependency runs and the downstream direction.

Everything is synthetic in `tmp_path`: fake dependency packages live in a local git repo with
version tags (no network, no package index), the tested repo's suite is a small Python probe,
and the land loop runs with the test worktree base under `tmp_path`. Git identity comes from
the environment, never from `git config`.
"""
import json
import os
import subprocess

from pathlib import Path

import pytest

import clacoto.deploy_.deploy_integrate as di
import clacoto.deploy_.deploy_matrix as dm
from clacoto.deploy_ import deploy_workdirs as wd
from clacoto.deploy_.deploy_workdirs_test import _scratch_dirs


# ————— dependency range and source resolution —————

def test_ends_resolve_floor_and_newest_within_the_upper_bound(tmp_path):
    """The floor is the declared lower bound; newest is the highest source tag under <2."""
    dep = _matrix_dep_repo(tmp_path)
    repo = _matrix_repo(tmp_path, dep)

    ends = dm.deploy_matrix_ends(repo)

    assert len(ends) == 1
    assert ends[0]['name'] == 'fakedep'
    assert ends[0]['floor'] == '1.0.0'
    assert ends[0]['newest'] == '1.1.0'
    assert ends[0]['newest_tag'] == 'v1.1.0'


def test_source_resolves_from_an_environment_reference(tmp_path, monkeypatch):
    """`matrix_source` may name an environment variable holding the local source path."""
    dep = _matrix_dep_repo(tmp_path)
    repo = _matrix_repo(tmp_path, dep)
    monkeypatch.setenv('FAKE_DEP_SOURCE', str(dep))

    ends = dm.deploy_matrix_ends(repo)

    assert Path(ends[0]['source']) == dep.resolve()


# ————— the land test step at floor and newest —————

def test_both_ends_green_logs_the_dependency_detail_line(tmp_path):
    """Both matrix ends pass: the test row carries `dep <name> floor <v> · newest <v>`."""
    dep = _matrix_dep_repo(tmp_path, broken_at='')
    repo = _matrix_repo(tmp_path, dep, seen=tmp_path / 'seen.txt')

    res = _matrix_run_land(repo, tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'test')
    assert row['result'] == 'ok'
    assert 'dep fakedep floor 1.0.0 · newest 1.1.0' in row['detail']
    seen = (tmp_path / 'seen.txt').read_text(encoding='utf-8').splitlines()
    assert seen == ['1.0.0', '1.1.0']


def test_newest_broken_stops_the_land_naming_newest(tmp_path):
    """Floor passes and newest fails: the land stops and names the newest end and version."""
    dep = _matrix_dep_repo(tmp_path, broken_at='1.1.0')
    repo = _matrix_repo(tmp_path, dep, seen=tmp_path / 'seen.txt')
    tip = _matrix_git(repo, 'rev-parse', 'master')

    res = _matrix_run_land(repo, tmp_path)

    assert not res['ok']
    assert 'fakedep newest 1.1.0 failed' in res['error']
    row = next(one for one in res['steps'] if one['step'] == 'test')
    assert row['result'] == 'fail'
    assert 'fakedep newest 1.1.0 failed' in row['detail']
    assert res['log'] and Path(res['log']).is_file()
    assert 'fakedep is broken' in Path(res['log']).read_text(encoding='utf-8')
    assert _matrix_git(repo, 'rev-parse', 'master') == tip


def test_floor_broken_stops_the_land_naming_floor(tmp_path):
    """A red floor stops before newest and names the floor end and version."""
    dep = _matrix_dep_repo(tmp_path, broken_at='1.0.0')
    repo = _matrix_repo(tmp_path, dep, seen=tmp_path / 'seen2.txt')

    res = _matrix_run_land(repo, tmp_path)

    assert not res['ok']
    assert 'fakedep floor 1.0.0 failed' in res['error']
    assert (tmp_path / 'seen2.txt').read_text(encoding='utf-8').splitlines() == ['1.0.0']


def test_matrix_venv_cache_is_keyed_by_base_sha_lock_and_version(tmp_path):
    """The cached matrix venvs sit under base sha + lock hash + dist + version."""
    dep = _matrix_dep_repo(tmp_path, broken_at='')
    repo = _matrix_repo(tmp_path, dep, seen=tmp_path / 'seen3.txt')
    base = tmp_path / 'base'
    res = _matrix_run_land(repo, tmp_path)
    assert res['ok'], res['error']

    base_sha = _matrix_git(repo, 'rev-parse', 'master')
    cache = tmp_path / 'base' / f'{repo.name}-land' / 'matrix' / 'deps'
    floor_venv = cache / base_sha / 'nolock' / 'fakedep' / '1.0.0' / 'venv'
    newest_venv = cache / base_sha / 'nolock' / 'fakedep' / '1.1.0' / 'venv'
    assert (floor_venv / 'bin' / 'python').is_file()
    assert (newest_venv / 'bin' / 'python').is_file()


def test_a_green_matrix_run_leaves_no_scratch_in_the_temp_root(tmp_path):
    """Both matrix ends pass and the temp root holds only caches — no run scratch survives."""
    dep = _matrix_dep_repo(tmp_path, broken_at='')
    repo = _matrix_repo(tmp_path, dep)

    res = _matrix_run_land(repo, tmp_path)

    assert res['ok'], res['error']
    assert _scratch_dirs(tmp_path / 'base') == []


def test_a_red_matrix_run_leaves_no_scratch_and_sweeps_a_crashed_one(tmp_path):
    """A matrix that stops at the broken newest leaves nothing; its next start sweeps the
    scratch a killed run left, whatever the verdict."""
    dep = _matrix_dep_repo(tmp_path, broken_at='1.1.0')
    repo = _matrix_repo(tmp_path, dep)

    res = _matrix_run_land(repo, tmp_path)
    base = tmp_path / 'base'

    assert not res['ok'] and 'newest 1.1.0 failed' in res['error']
    assert _scratch_dirs(base) == []                     # a stopped run cleans up after itself

    zombie = base / f'{repo.name}-land' / 'matrix-dead0001'   # a killed run's snapshot
    zombie.mkdir(parents=True)
    (zombie / wd.DEPLOY_WORKDIRS_OWNER_FILE).write_text(
        json.dumps({'pid': 4294967295, 'tool': 'deploy_matrix', 'started': 0}),
        encoding='utf-8')                                # an owner pid that cannot exist

    res = _matrix_run_land(repo, tmp_path)

    assert not res['ok']
    assert not zombie.exists()                           # swept at the run start: owner is dead
    assert _scratch_dirs(base) == []


# ————— downstream suites against the candidate build —————

def test_downstream_green_runs_against_the_candidate(tmp_path, monkeypatch):
    """A downstream suite that imports the candidate passes and the row reports it."""
    core = _matrix_downstream_repo(tmp_path)
    candidate = _matrix_candidate_repo(tmp_path, core, value='good')
    monkeypatch.setenv('FAKE_CORE_REPO', str(core))

    res = _matrix_run_land(candidate, tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'downstream')
    assert row['result'] == 'ok' and 'downstream core ok' in row['detail']


def test_downstream_break_stops_the_land(tmp_path, monkeypatch):
    """A downstream suite broken by the candidate build stops the land with its log."""
    core = _matrix_downstream_repo(tmp_path)
    candidate = _matrix_candidate_repo(tmp_path, core, value='broken')
    monkeypatch.setenv('FAKE_CORE_REPO', str(core))
    tip = _matrix_git(candidate, 'rev-parse', 'master')

    res = _matrix_run_land(candidate, tmp_path)

    assert not res['ok']
    assert 'downstream core failed' in res['error']
    row = next(one for one in res['steps'] if one['step'] == 'downstream')
    assert row['result'] == 'fail'
    assert res['log'] and Path(res['log']).is_file()
    assert 'downstream saw broken' in Path(res['log']).read_text(encoding='utf-8')
    assert _matrix_git(candidate, 'rev-parse', 'master') == tip


# ————— the public CLI outside land —————

def test_deploy_matrix_cli_runs_the_same_matrix_outside_land(tmp_path):
    """`deploy_matrix` / its CLI runs floor+newest outside land and prints the detail line."""
    dep = _matrix_dep_repo(tmp_path, broken_at='')
    repo = _matrix_repo(tmp_path, dep, seen=tmp_path / 'seen4.txt')
    root = tmp_path / 'cli-base'

    got = dm.deploy_matrix_run(repo, fast=False, worktree_root=str(root))

    assert got['ok'], got['error']
    assert 'dep fakedep floor 1.0.0 · newest 1.1.0' in got['detail']
    assert [one['end'] for one in got['deps']['runs']] == ['floor', 'newest']
    assert dm.deploy_matrix_main([str(repo), '--full', '--worktree-root',
                                  str(root)]) == 0


# ————— monorepo tags —————

def test_prefixed_tags_key_as_their_version_and_name_their_package():
    """`clacoto-v1.2.3` and `clacoto-tools-v1.2.3` key as 1.2.3 and say whose release they are."""
    assert dm._matrix_version_key('clacoto-v1.2.3') == (1, 2, 3)
    assert dm._matrix_version_key('clacoto-tools-v1.2.3') == (1, 2, 3)
    assert dm._matrix_version_key('v1.2.3') == (1, 2, 3)
    assert dm._matrix_clean_version('clacoto-tools-v1.2.3') == '1.2.3'
    assert dm._matrix_tag_package('clacoto-v1.2.3') == 'clacoto'
    assert dm._matrix_tag_package('clacoto-tools-v1.2.3') == 'clacoto-tools'
    assert dm._matrix_tag_package('v1.2.3') == ''


def test_source_tags_keep_the_dependency_own_and_the_bare(tmp_path):
    """A dependency takes the tags naming it plus the bare ones, never the sibling package's."""
    src = tmp_path / 'mono-src'
    src.mkdir()
    _matrix_git(src, 'init', '-q', '-b', 'master')
    _matrix_commit(src, 'a.txt', 'x\n', 'base')
    _matrix_git(src, 'tag', 'v0.9.0')
    _matrix_git(src, 'tag', 'clacoto-v1.1.0')
    _matrix_git(src, 'tag', 'clacoto-tools-v1.0.1')

    core = dm._matrix_source_tags(src, dep='clacoto')
    tools = dm._matrix_source_tags(src, dep='clacoto-tools')

    assert {'v0.9.0', 'clacoto-v1.1.0'} <= set(core)
    assert 'clacoto-tools-v1.0.1' not in core
    assert 'clacoto-tools-v1.0.1' in tools


# ————— helpers —————

_MATRIX_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


@pytest.fixture(autouse=True)
def _matrix_matrix_git_identity(monkeypatch):
    """Every test commit carries the test identity from the environment."""
    for key, value in _MATRIX_IDENTITY.items():
        monkeypatch.setenv(key, value)


def _matrix_dep_repo(tmp_path, broken_at='') -> Path:
    """A fake dependency source repo with tags v1.0.0, v1.1.0 and an out-of-range v2.0.0."""
    repo = tmp_path / 'fake-dep-source'
    repo.mkdir(parents=True)
    _matrix_git(repo, 'init', '-q', '-b', 'master')
    for version in ('1.0.0', '1.1.0', '2.0.0'):
        broken = bool(broken_at) and version == broken_at
        package = repo / 'src' / 'fakedep'
        package.mkdir(parents=True, exist_ok=True)
        (package / '__init__.py').write_text(
            f"VERSION = {version!r}\nBROKEN = {broken!r}\n", encoding='utf-8')
        _matrix_git(repo, 'add', '-A')
        _matrix_git(repo, 'commit', '-qm', f'release {version}')
        _matrix_git(repo, 'tag', f'v{version}')
    return repo


def _matrix_repo(tmp_path, dep, seen=None) -> Path:
    """A repo declaring fakedep>=1.0.0,<2 and a probe suite recording the imported versions."""
    repo = tmp_path / 'matrix-repo'
    repo.mkdir(parents=True)
    _matrix_git(repo, 'init', '-q', '-b', 'master')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "matrix-repo"\nversion = "0.1.0"\n'
        'dependencies = ["fakedep>=1.0.0,<2"]\n', encoding='utf-8')
    # The launcher starts every test with pytest, so the probe suite is a pytest test
    # recording the imported version into the seen file baked in by the fixture. The land
    # venv bridges only the fallback interpreter's site-packages: the editable install's
    # finder is not re-processed there, so `clacoto_tools` is missing for anything that
    # imports it. The probe needs pytest alone, so plugin autoload stays off: it neither
    # wants the layer's plugins nor tolerates failing on a missing one.
    seen_line = f"SEEN = {str(seen)!r}\n" if seen else "SEEN = ''\n"
    (repo / 'test_check.py').write_text(
        'from pathlib import Path\nimport fakedep\n'
        + seen_line +
        'def test_dependency_version():\n'
        '    """The suite records the imported version and fails on a broken one."""\n'
        '    if SEEN:\n'
        '        with Path(SEEN).open("a", encoding="utf-8") as handle:\n'
        '            handle.write(fakedep.VERSION + "\\n")\n'
        '    assert not fakedep.BROKEN, "fakedep is broken at " + fakedep.VERSION\n',
        encoding='utf-8')
    _matrix_git(repo, 'add', '-A')
    _matrix_git(repo, 'commit', '-qm', 'base files')
    _matrix_profile(
        repo,
        test='PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 {python} -m pytest -q '
             '-p no:cacheprovider test_check.py',
        matrix_deps=['fakedep'], matrix_source={'fakedep': str(dep)})
    _matrix_git(repo, 'checkout', '-qb', 'feature')
    _matrix_commit(repo, 'note.txt', 'feature change\n', 'feature change')
    _matrix_git(repo, 'checkout', '-q', 'master')
    return repo


def _matrix_candidate_repo(tmp_path, core, value='good') -> Path:
    """A tools-side candidate whose package the downstream suite imports."""
    repo = tmp_path / 'candidate-tools'
    repo.mkdir(parents=True)
    _matrix_git(repo, 'init', '-q', '-b', 'master')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "candidate-tools"\nversion = "1.0.0"\n', encoding='utf-8')
    package = repo / 'src' / 'fake_tools'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text(f"VALUE = {value!r}\n", encoding='utf-8')
    _matrix_profile(repo, test='true', downstream=[{
        'repo': 'FAKE_CORE_REPO', 'suite': '{python} check.py'}])
    _matrix_git(repo, 'add', '-A')
    _matrix_git(repo, 'commit', '-qm', 'candidate base')
    _matrix_git(repo, 'checkout', '-qb', 'feature')
    _matrix_commit(repo, 'note.txt', 'feature change\n', 'feature change')
    _matrix_git(repo, 'checkout', '-q', 'master')
    return repo


def _matrix_downstream_repo(tmp_path) -> Path:
    """A downstream checkout whose suite imports the candidate package."""
    repo = tmp_path / 'core'
    repo.mkdir(parents=True)
    _matrix_git(repo, 'init', '-q', '-b', 'master')
    (repo / 'check.py').write_text(
        'import sys\nimport fake_tools\n'
        'if fake_tools.VALUE != "good":\n'
        '    print("downstream saw " + fake_tools.VALUE, file=sys.stderr)\n'
        '    raise SystemExit(1)\n'
        'print("downstream ok")\n', encoding='utf-8')
    _matrix_git(repo, 'add', '-A')
    _matrix_git(repo, 'commit', '-qm', 'downstream suite')
    return repo


def _matrix_profile(repo, **overrides) -> None:
    """Write and commit the check profile with the given keys."""
    commands = {'precheck': 'true', 'lint': 'true', 'test': 'true', 'smoke': 'true'}
    commands.update(overrides)
    (repo / '.clacoto').mkdir(exist_ok=True)
    (repo / di.DEPLOY_INTEGRATE_PROFILE).write_text(json.dumps(commands), encoding='utf-8')
    _matrix_git(repo, 'add', di.DEPLOY_INTEGRATE_PROFILE)
    staged = subprocess.run(['git', '-C', str(repo), 'diff', '--cached', '--quiet'],
                            capture_output=True, timeout=60)
    if staged.returncode != 0:
        _matrix_git(repo, 'commit', '-qm', 'check profile')


def _matrix_run_land(repo, tmp_path) -> dict:
    """Run the integration loop with the worktree base under the test tmp directory."""
    return di.deploy_integrate(repo, ['feature'], worktree_root=str(tmp_path / 'base'),
                               fast=False)


def _matrix_commit(repo, file, text, message) -> None:
    """Write one file and commit it under the test identity."""
    (repo / file).write_text(text, encoding='utf-8')
    _matrix_git(repo, 'add', '-A')
    _matrix_git(repo, 'commit', '-qm', message)


def _matrix_git(repo, *args) -> str:
    """A git call that must succeed; the test identity rides in the environment."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_MATRIX_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
