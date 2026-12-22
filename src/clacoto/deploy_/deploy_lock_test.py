"""Checks for `deploy_lock`: regeneration commands and the drift gate's stop/look split.

Search: deploy_lock tests, lock drift gate tests, pinned export regeneration tests.
"""
import subprocess

from clacoto.deploy_ import deploy_lock as dl


def test_regenerate_runs_lock_then_export(tmp_path):
    """The two uv commands run in order, the export carrying the extras and no-emit packages."""
    run = _Run()
    report = dl.deploy_lock_regenerate(tmp_path, extras=('tools',), no_emit=('clacoto',), runner=run)
    assert report['error'] is None
    assert run.calls[0][0] == ['uv', 'lock']
    export_cmd = run.calls[1][0]
    assert export_cmd[:2] == ['uv', 'export']
    assert '--extra' in export_cmd and 'tools' in export_cmd
    assert '--no-emit-package' in export_cmd and 'clacoto' in export_cmd
    assert '--no-emit-project' in export_cmd and '--no-hashes' in export_cmd
    # The monorepo: a workspace export must never carry an editable member line.
    assert '--no-emit-workspace' in export_cmd


def test_regenerate_export_never_carries_member_editable(tmp_path):
    """The export command of the monorepo excludes workspace members — no `-e ./clacoto-tools`."""
    run = _Run()
    dl.deploy_lock_regenerate(tmp_path, runner=run)
    assert '--no-emit-workspace' in run.calls[1][0]


def test_regenerate_failure_is_reported_not_raised(tmp_path):
    """A failed uv is an error string in the report, never an exception."""
    report = dl.deploy_lock_regenerate(tmp_path, runner=_Run(fail=True))
    assert report['error'] and 'boom' in report['error']


def test_drift_no_declarations_is_a_note(tmp_path):
    """A repo with no dependency declarations skips with a note."""
    found = dl.deploy_lock_drift(tmp_path, changed=set())
    assert found and found[0]['level'] == ''


def test_drift_deps_changed_without_lock_is_stop(tmp_path, monkeypatch):
    """A dep declaration that moved while the lock did not is a stop."""
    base = _repo(tmp_path)
    monkeypatch.setattr(dl, '_lock_show', lambda b, n, ref=None: '[project]\ndependencies = ["old>=1"]\n')
    found = dl.deploy_lock_drift(base, changed={'pyproject.toml'})
    assert any(one['level'] == 'stop' and 'uv.lock was not regenerated' in one['what'] for one in found)


def test_drift_deps_changed_with_lock_is_clean(tmp_path, monkeypatch):
    """A dep change carried by a regenerated lock and export raises no finding."""
    base = _repo(tmp_path)
    monkeypatch.setattr(dl, '_lock_show', lambda b, n, ref=None: '[project]\ndependencies = ["old>=1"]\n')
    found = dl.deploy_lock_drift(base, changed={'pyproject.toml', dl.DEPLOY_LOCK_FILE,
                                                dl.DEPLOY_LOCK_EXPORT})
    assert not [one for one in found if one['level']]


def test_drift_lock_changed_without_export_is_stop(tmp_path, monkeypatch):
    """A regenerated lock without a refreshed export is a stop — the installers read the export."""
    base = _repo(tmp_path)
    monkeypatch.setattr(dl, '_lock_show', lambda b, n, ref=None: (base / 'pyproject.toml').read_text())
    found = dl.deploy_lock_drift(base, changed={dl.DEPLOY_LOCK_FILE})
    assert any(one['level'] == 'stop' and 'not re-exported' in one['what'] for one in found)


def test_drift_no_lock_with_changed_deps_is_look(tmp_path, monkeypatch):
    """No lock at all yet, deps changed — a look nudging adoption, not a stop."""
    base = _repo(tmp_path, lock=False, export=False)
    monkeypatch.setattr(dl, '_lock_show', lambda b, n, ref=None: '[project]\ndependencies = ["old>=1"]\n')
    found = dl.deploy_lock_drift(base, changed={'pyproject.toml'})
    assert any(one['level'] == 'look' for one in found)
    assert not any(one['level'] == 'stop' for one in found)


def test_drift_version_bump_alone_is_not_a_dep_change(tmp_path, monkeypatch):
    """A pyproject version bump without a dependency change does not demand a new lock."""
    base = _repo(tmp_path)
    (base / 'pyproject.toml').write_text(
        '[project]\nname = "x"\nversion = "5.5.5"\ndependencies = ["x>=1"]\n', encoding='utf-8')
    now = (base / 'pyproject.toml').read_text()
    monkeypatch.setattr(dl, '_lock_show', lambda b, n, ref=None: now.replace('5.5.5', '5.5.4'))
    found = dl.deploy_lock_drift(base, changed={'pyproject.toml'})
    assert not [one for one in found if one['level'] == 'stop']


def test_drift_compares_against_the_local_default_branch(tmp_path):
    """A committed dep change is caught against local main without an origin/master ref."""
    base = _repo(tmp_path)
    _git(base, 'init', '-q')
    _git(base, 'add', '-A')
    _git(base, 'commit', '-qm', 'base')
    _git(base, 'checkout', '-q', '-b', 'feature')
    (base / 'pyproject.toml').write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["x>=2"]\n', encoding='utf-8')
    _git(base, 'add', '-A')
    _git(base, 'commit', '-qm', 'bump dep')
    found = dl.deploy_lock_drift(base)
    assert any(one['level'] == 'stop' and 'uv.lock was not regenerated' in one['what']
               for one in found)


def test_pyproject_deps_slice_ignores_version():
    """The dep signature carries dependencies and uv sources, not the project version."""
    a = '[project]\nversion = "0.1.0"\ndependencies = ["x>=1"]\n'
    b = '[project]\nversion = "0.2.0"\ndependencies = ["x>=1"]\n'
    assert dl._lock_pyproject_deps(a) == dl._lock_pyproject_deps(b)
    c = '[project]\nversion = "0.1.0"\ndependencies = ["x>=2"]\n'
    assert dl._lock_pyproject_deps(a) != dl._lock_pyproject_deps(c)


def _git(cwd, *args):
    """Local git in a test repository, without global hooks and signatures."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


class _Run:
    """A recorded subprocess.run replacement: every call answers success unless told otherwise."""

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))

        class _Got:
            returncode = 1 if self.fail else 0
            stdout = ''
            stderr = 'boom' if self.fail else ''

        return _Got()


def _repo(tmp_path, *, lock=True, export=True, deps='clacoto>=0.1.0'):
    """A fake repo with a pyproject and optionally the lock and export files."""
    (tmp_path / 'pyproject.toml').write_text(
        f'[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["{deps}"]\n', encoding='utf-8')
    if lock:
        (tmp_path / dl.DEPLOY_LOCK_FILE).write_text('version = 1\n', encoding='utf-8')
    if export:
        (tmp_path / dl.DEPLOY_LOCK_EXPORT).write_text('clacoto==0.1.0\n', encoding='utf-8')
    return tmp_path
