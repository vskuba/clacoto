"""Tests for the base-at-master overlay an extension's test step runs against.

Every repository is a throwaway git repo in `tmp_path`; the overlay venv is built from the
interpreter running the suite or a plain venv, so no shared environment is ever modified and
no network or real base checkout is touched.
"""
import json
import os
import subprocess
import sys
import time
import zipfile

from pathlib import Path

import pytest

from clacoto.deploy_ import deploy_baseland as bl
from clacoto.deploy_ import deploy_profile as dp
from clacoto.deploy_ import deploy_workdirs as wd
from clacoto.deploy_.deploy_workdirs_test import _scratch_dirs


def test_depends_reads_profile_pyproject_optional_deps_and_manifest(tmp_path):
    """The declaration may be the profile key, a project dependency, or the plugin manifest."""
    repo = tmp_path / 'ext'
    repo.mkdir()
    assert bl.deploy_baseland_depends(repo) is False

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\ndependencies = ["PyYAML>=6", "clacoto>=0.1.0"]\n',
        encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is True

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\ndependencies = ["PyYAML>=6"]\n'
        '[project.optional-dependencies]\ndev = ["clacoto[api] @ git+https://example/base.git"]\n',
        encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is True

    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\ndependencies = ["PyYAML>=6"]\n', encoding='utf-8')
    manifest = repo / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({'dependencies': ['clacoto@marketplace']}), encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is True

    manifest.write_text(json.dumps({'dependencies': ['other@marketplace']}), encoding='utf-8')
    assert bl.deploy_baseland_depends(repo) is False
    assert bl.deploy_baseland_depends(repo, {'depends_on_base': True}) is True
    assert bl.deploy_baseland_depends(
        repo, {'depends_on_base': True, 'depends_on_base_off': True}) is True
    assert bl.deploy_baseland_depends(
        tmp_path, {'depends_on_base': False}) is False


def test_explicit_base_path_wins_and_relative_paths_resolve_against_the_extension(tmp_path):
    """`base_repo` (and its aliases/object form) names the checkout; a relative path joins root."""
    repo = tmp_path / 'ext'
    repo.mkdir()
    base = tmp_path / 'fakelab'
    base.mkdir()
    assert bl.deploy_baseland_repo(repo, {'base_repo': str(base)}) == base
    assert bl.deploy_baseland_repo(repo, {'base_path': '../fakelab'}) == tmp_path / 'fakelab'
    assert bl.deploy_baseland_repo(repo, {'base_repo': {'repo': str(base)}}) == base
    assert bl.deploy_baseland_repo(repo, {'depends_on_base': str(base)}) == base


def test_sha_is_the_current_local_default_branch_tip(tmp_path):
    """The base sha follows the base repo's local default branch as it stands now."""
    base = _base_repo(tmp_path)
    branch, first = bl.deploy_baseland_sha(base)
    assert branch == 'master'
    _commit(base, 'src/clacoto/__init__.py', "MARK = 'second'\n", 'move master')
    branch2, second = bl.deploy_baseland_sha(base)
    assert branch2 == 'master' and second != first


def test_prepare_builds_a_cached_land_venv_seeing_the_base_src(tmp_path):
    """The land venv imports the base snapshot, not an installed snapshot, and caches by sha."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    branch, sha = bl.deploy_baseland_sha(base)
    land_root = tmp_path / 'land'

    first = bl.deploy_baseland_prepare(ext, base, sha, land_root, fallback_python=sys.executable)
    assert first['mode'] == 'venv', first['error']
    assert first['base_sha'] == sha
    assert Path(first['venv']).is_relative_to(land_root / sha)
    assert Path(first['python']).is_relative_to(Path(first['venv']))
    done = subprocess.run([first['python'], '-c',
                           'import clacoto; print(clacoto.MARK)'],
                          capture_output=True, text=True, check=False, cwd=str(tmp_path),
                          env=dp.deploy_profile_env())  # the probe never inherits the caller's PYTHONPATH — the loop's own contract
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'first'

    again = bl.deploy_baseland_prepare(ext, base, sha, land_root, fallback_python=sys.executable)
    assert again['python'] == first['python']
    assert again['base_src'] == first['base_src']

    _commit(base, 'src/clacoto/__init__.py', "MARK = 'second'\n", 'move master')
    _, moved = bl.deploy_baseland_sha(base)
    second = bl.deploy_baseland_prepare(ext, base, moved, land_root, fallback_python=sys.executable)
    assert second['python'] != first['python']
    assert second['base_sha'] == moved
    done = subprocess.run([second['python'], '-c',
                           'import clacoto; print(clacoto.MARK)'],
                          capture_output=True, text=True, check=False, cwd=str(tmp_path),
                          env=dp.deploy_profile_env())
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'second'


def test_prepare_installs_the_extensions_pinned_dependency(tmp_path):
    """A pin newer than the fallback interpreter's copy wins; the fallback stays untouched."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    fallback_python = _fallback_with_package(tmp_path, 'pinnedkit', '1.0')
    wheel2 = _wheel(tmp_path, 'pinnedkit', '2.0')
    (ext / 'requirements-pinned.txt').write_text(
        f'pinnedkit @ file://{wheel2}\n', encoding='utf-8')
    _, sha = bl.deploy_baseland_sha(base)
    land_root = tmp_path / 'land'

    prepared = bl.deploy_baseland_prepare(
        ext, base, sha, land_root, fallback_python=str(fallback_python))
    assert prepared['mode'] == 'venv', prepared['error']
    assert prepared['lock_sha']
    assert _package_version(prepared['python'], 'pinnedkit') == '2.0'
    assert _package_version(fallback_python, 'pinnedkit') == '1.0'
    assert Path(prepared['venv']).is_relative_to(land_root / sha / prepared['lock_sha'])

    again = bl.deploy_baseland_prepare(
        ext, base, sha, land_root, fallback_python=str(fallback_python))
    assert again['python'] == prepared['python']

    wheel3 = _wheel(tmp_path, 'pinnedkit', '3.0')
    (ext / 'requirements-pinned.txt').write_text(
        f'pinnedkit @ file://{wheel3}\n', encoding='utf-8')
    moved = bl.deploy_baseland_prepare(
        ext, base, sha, land_root, fallback_python=str(fallback_python))
    assert moved['lock_sha'] != prepared['lock_sha']
    assert moved['python'] != prepared['python']
    assert _package_version(moved['python'], 'pinnedkit') == '3.0'


def test_prepare_takes_the_member_package_from_the_snapshot_not_from_the_pin(tmp_path):
    """The extension's pin of clacoto-tools hides the member package of the base under test."""
    base = _base_repo(tmp_path)
    _commit(base, 'clacoto-tools/clacoto_tools/__init__.py', "__version__ = 'snapshot'\n", 'member')
    ext = tmp_path / 'ext'
    ext.mkdir()
    pins = [f'{name} @ file://{_wheel(tmp_path, package, "0.9")}\n'
            for name, package in (('clacoto-tools', 'clacoto_tools'), ('pinnedkit', 'pinnedkit'))]
    (ext / 'requirements-pinned.txt').write_text(''.join(pins), encoding='utf-8')
    _, sha = bl.deploy_baseland_sha(base)
    prepared = bl.deploy_baseland_prepare(
        ext, base, sha, tmp_path / 'land', fallback_python=sys.executable)
    assert prepared['mode'] == 'venv', prepared['error']
    assert _package_version(prepared['python'], 'clacoto_tools') == 'snapshot'
    assert _package_version(prepared['python'], 'pinnedkit') == '0.9'


def test_an_install_that_stood_still_is_started_again_and_a_refusal_is_not(tmp_path, monkeypatch):
    """A hung installer costs one short try, not the whole release; a real error is told at once."""
    lock = {'source': 'requirements', 'file': str(tmp_path / 'pins.txt'), 'hash': 'abc'}
    (tmp_path / 'pins.txt').write_text('httpx==0.28\n', encoding='utf-8')
    monkeypatch.setattr(bl, '_baseland_which', lambda name: '/bin/uv')
    for answers, runs, told in (([(None, 'timed out after 240 s'), (0, '')], 2, ''),
                                ([(1, 'no such version')], 1, 'no such version')):
        venv, waited = tmp_path / f'venv{runs}', []
        venv.mkdir()
        monkeypatch.setattr(bl, '_baseland_run', lambda cmd, cwd='', timeout=0, env=None, told=iter(answers):
                            (waited.append(timeout), next(told))[1])
        assert bl._baseland_install_pins(tmp_path, lock, tmp_path / 'cache', venv, 'python') == told
        assert len(waited) == runs and waited == sorted(waited)


def test_prepare_exports_uv_lock_when_no_requirements_export_is_committed(tmp_path):
    """A repo with only `uv.lock` gets its locked pins installed into the land venv."""
    uv = bl._baseland_which('uv')
    if not uv:
        pytest.skip('uv is not installed')
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    fallback_python = _fallback_with_package(tmp_path, 'pinnedkit', '1.0')
    wheel = _wheel(tmp_path, 'pinnedkit', '2.0')
    (ext / 'pyproject.toml').write_text(
        '[project]\nname = "extdemo"\nversion = "0.1.0"\nrequires-python = ">=3.10"\n'
        f'dependencies = ["pinnedkit @ file://{wheel}"]\n', encoding='utf-8')
    locked = subprocess.run([uv, 'lock', '--offline'], cwd=str(ext), capture_output=True,
                            text=True, env={**os.environ, 'UV_OFFLINE': '1'}, timeout=60)
    assert locked.returncode == 0, locked.stderr
    _, sha = bl.deploy_baseland_sha(base)

    prepared = bl.deploy_baseland_prepare(
        ext, base, sha, tmp_path / 'land', fallback_python=str(fallback_python))
    assert prepared['mode'] == 'venv', prepared['error']
    assert Path(prepared['lock_file']).name == 'uv.lock'
    assert _package_version(prepared['python'], 'pinnedkit') == '2.0'
    assert _package_version(fallback_python, 'pinnedkit') == '1.0'


def test_prepare_keeps_the_fallback_interpreter_untouched(tmp_path):
    """The overlay lives only in the land dir; the fallback interpreter's files stay untouched."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    _, sha = bl.deploy_baseland_sha(base)
    fallback = Path(sys.executable)
    fallback_root = fallback.absolute().parent.parent
    def _snapshot():
        # Bytecode files are not content: parallel workers import from the fallback venv
        # and write __pycache__ entries between the two snapshots.
        return {str(one): one.stat().st_mtime_ns
                for one in fallback_root.rglob('*')
                if one.is_file() and '__pycache__' not in one.parts}
    before = _snapshot()
    prepared = bl.deploy_baseland_prepare(ext, base, sha, tmp_path / 'land',
                                          fallback_python=str(fallback))
    assert prepared['mode'] == 'venv', prepared['error']
    assert not Path(prepared['python']).resolve().is_relative_to(fallback_root.resolve())
    after = _snapshot()
    assert after == before


def test_a_run_leaves_no_scratch_and_a_later_run_finishes_a_crashed_one(tmp_path):
    """The owner principle for the land cache: a run leaves no scratch; a later run sweeps
    what a killed run left and retires the base dirs of commits older than the kept few."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    land = tmp_path / 'repo-land'                        # land-form name: hygiene acts here
    _, sha1 = bl.deploy_baseland_sha(base)
    res = bl.deploy_baseland_prepare(ext, base, sha1, land, fallback_python=sys.executable)
    assert not res['error'], res['error']
    assert _scratch_dirs(land) == []                     # the snapshot moved into its cache place

    _age(land / sha1, hours=3)                           # the key stops counting as just used
    _commit(base, 'src/clacoto/__init__.py', "MARK = 'second'\n", 'move master')
    _, sha2 = bl.deploy_baseland_sha(base)
    zombie = land / 'base-zombie01'                      # what a killed run left behind
    zombie.mkdir()
    (zombie / wd.DEPLOY_WORKDIRS_OWNER_FILE).write_text(
        json.dumps({'pid': 4294967295, 'tool': 'deploy_baseland', 'started': 0}),
        encoding='utf-8')                                # an owner pid that cannot exist

    res = bl.deploy_baseland_prepare(ext, base, sha2, land, fallback_python=sys.executable)

    assert not res['error'], res['error']
    assert not zombie.exists()                           # swept at the run start: owner is dead

    _commit(base, 'src/clacoto/__init__.py', "MARK = 'third'\n", 'move master again')
    _, sha3 = bl.deploy_baseland_sha(base)
    res = bl.deploy_baseland_prepare(ext, base, sha3, land, fallback_python=sys.executable)
    assert not res['error'], res['error']

    # The quota bites only once more keys exist than the run reuses: with two kept, the third
    # commit's start of a run retires the oldest — key 1, three idle hours old, goes.
    res = bl.deploy_baseland_prepare(ext, base, sha3, land, fallback_python=sys.executable)
    assert not res['error'], res['error']
    assert not (land / sha1).exists()                    # retained: aged past busy and quota
    assert (land / sha2).is_dir() and (land / sha3 / 'base').is_dir()
    assert _scratch_dirs(land) == []


def test_a_failing_run_leaves_no_scratch_behind(tmp_path):
    """A prepare that dies mid-snapshot still cleans its scratch — the finally is the owner."""
    base = _base_repo(tmp_path)
    ext = tmp_path / 'ext'
    ext.mkdir()
    land = tmp_path / 'repo-land'
    _, sha = bl.deploy_baseland_sha(base)
    blocker = land / sha / 'base'
    blocker.parent.mkdir(parents=True)
    blocker.write_text('not a directory', encoding='utf-8')   # the atomic move cannot land here

    with pytest.raises(OSError):
        bl.deploy_baseland_prepare(ext, base, sha, land, fallback_python=sys.executable)

    assert _scratch_dirs(land) == []


def test_the_cleanup_keeps_an_old_copy_that_is_used_again(tmp_path):
    """A copy made long ago and taken by this run is the newest by use, so newer unused ones go first."""
    repo, land = _base_repo(tmp_path), tmp_path / 'demo-land'
    copy, _dirty = bl._baseland_clean_copy(repo, land)
    _age(copy, 90)
    for at in range(wd.DEPLOY_WORKDIRS_KEEP + 1):
        other = land / 'clean' / (str(at) * 40)
        other.mkdir()
        _age(other, 40 + at)
    assert bl._baseland_clean_copy(repo, land)[0] == copy
    dropped = wd.deploy_workdirs_retain(land)['dropped']
    assert copy.is_dir() and dropped, dropped


def _age(path: Path, hours: int) -> None:
    """Make a cache key look last used `hours` ago — down to its newest floor."""
    when = time.time() - hours * 3600
    try:
        os.utime(path, (when, when))
    except OSError:
        pass
    for here, dirs, files in os.walk(path):
        for name in dirs + files:
            spot = Path(here) / name
            if spot.is_symlink():                       # a venv's links carry no use signal
                continue
            try:
                os.utime(spot, (when, when))
            except OSError:
                pass


def _fallback_with_package(tmp_path, name, version) -> Path:
    """A throwaway venv interpreter that already carries an older package version."""
    venv = tmp_path / f'fallback-{version}'
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venv)],
                   check=True, capture_output=True, text=True, timeout=60)
    site = next(venv.glob('lib/python*/site-packages'))
    (site / name).mkdir()
    (site / name / '__init__.py').write_text(f"__version__ = {version!r}\n", encoding='utf-8')
    return venv / 'bin' / 'python'


def _wheel(tmp_path, name, version) -> Path:
    """A minimal pure-python wheel whose package exposes its version."""
    path = tmp_path / f'{name}-{version}-py3-none-any.whl'
    dist = f'{name}-{version}.dist-info'
    files = {
        f'{name}/__init__.py': f"__version__ = {version!r}\n",
        f'{dist}/METADATA': f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n',
        f'{dist}/WHEEL': 'Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\n'
                         'Tag: py3-none-any\n',
        f'{dist}/RECORD': '',
    }
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for entry, body in files.items():
            archive.writestr(entry, body)
    return path


def _package_version(python, name) -> str:
    """The version of a package as the given interpreter imports it."""
    done = subprocess.run([str(python), '-c', f'import {name}; print({name}.__version__)'],
                          capture_output=True, text=True, check=False, cwd='/',
                          env=dp.deploy_profile_env())
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _base_repo(tmp_path) -> Path:
    """A fake base repo on master whose src/clacoto package exposes a marker."""
    repo = tmp_path / 'fakelab'
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'src/clacoto/__init__.py', "MARK = 'first'\n", 'base')
    return repo


def _commit(repo, file, text, message) -> None:
    """Write one file and commit it under the test identity."""
    target = repo / file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


def _git(repo, *args) -> str:
    """A git call that must succeed; this standalone test file keeps a deliberate duplicate."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
