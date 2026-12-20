"""Tests of `uvicorn_stale`: an edit against the panel's process and dead .pyc — offline.

docker and git are substituted: what is checked is the parsing of `docker ps`/`inspect`
(the start's UTC time, a refusal without a container), the parsing of
`git status --porcelain` (renames, quotes, service directories) and the "older than the
process" decision itself by mtime, and the list of .pyc that outlived their modules.
"""
import contextlib
import os
import subprocess
from datetime import datetime, timedelta, timezone

import clacoto_tools.uvicorn_.uvicorn_stale as stale_mod
from clacoto_tools.uvicorn_.uvicorn_stale import uvicorn_stale_check

STARTED = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


# ————— the restart decision —————

def test_uvicorn_stale_flags_files_fresher_than_start(tmp_path, monkeypatch):
    """A file changed after the container's start — the panel runs old code: restart."""
    _touch(tmp_path / 'fresh.py', 60)
    _touch(tmp_path / 'old.py', -3600)
    _touch(tmp_path / 'pkg' / 'renamed.py', 10)
    _scenario(monkeypatch, STARTED, ['fresh.py', 'old.py', 'deleted.py',
                                     'pkg/renamed.py'])
    got = uvicorn_stale_check(tmp_path)
    assert got['stale'] == ['fresh.py', 'pkg/renamed.py']
    assert got['restart'] and got['started'] == STARTED.isoformat()


def test_uvicorn_stale_quiet_when_nothing_fresh(tmp_path, monkeypatch):
    """There are changes, but all older than the start — the panel runs the latest code."""
    _touch(tmp_path / 'old.py', -10)
    _scenario(monkeypatch, STARTED, ['old.py'])
    got = uvicorn_stale_check(tmp_path)
    assert got['stale'] == [] and not got['restart']


def test_uvicorn_stale_silent_without_container(tmp_path, monkeypatch):
    """The panel is not raised — there is no "older": there is nothing to compare mtime against."""
    _touch(tmp_path / 'fresh.py', 60)
    _scenario(monkeypatch, None, ['fresh.py'])
    got = uvicorn_stale_check(tmp_path)
    assert got == {'started': '', 'stale': [], 'dead_pyc': [], 'restart': False}


# ————— dead .pyc —————

def test_uvicorn_stale_lists_only_orphaned_pyc(tmp_path, monkeypatch):
    """A .pyc without its .py nearby — into the list; a live one, __init__ and cache out of the tree — past."""
    _touch(tmp_path / 'pkg' / '__init__.py', 0)
    _touch(tmp_path / 'pkg' / 'live.py', 0)
    (tmp_path / 'pkg' / '__pycache__').mkdir(parents=True, exist_ok=True)
    for name in ('live.cpython-312.pyc', '__init__.cpython-312.pyc',
                 'ghost.cpython-311.pyc'):
        (tmp_path / 'pkg' / '__pycache__' / name).write_bytes(b'x')
    _touch(tmp_path / '.venv' / 'lib' / 'ghost2.py', 0)
    (tmp_path / '.venv' / 'lib' / '__pycache__').mkdir(parents=True, exist_ok=True)
    (tmp_path / '.venv' / 'lib' / '__pycache__' / 'ghost3.cpython-311.pyc').write_bytes(b'x')
    _scenario(monkeypatch, STARTED, [])
    got = uvicorn_stale_check(tmp_path)
    assert got['dead_pyc'] == ['pkg/__pycache__/ghost.cpython-311.pyc']


def test_uvicorn_stale_reads_container_start_utc():
    """A `Z` at the end — UTC, not the local zone: comparing with mtime otherwise lies by the hour."""
    run = _Run({'docker ps': 'app-uvicorn-1\tc4fe\nnginx\t9a\n',
                'docker inspect': '2026-01-02T03:04:05Z\n'})
    with _fake_run(run):
        got = stale_mod._started_at('uvicorn')
    assert got == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert run.calls == ['docker ps --format {{.Names}}\t{{.ID}}',
                         'docker inspect -f {{.State.StartedAt}} c4fe']


def test_uvicorn_stale_start_none_without_matching_container():
    """There is no container for the service — None, and inspect is not disturbed at all."""
    run = _Run({'docker ps': 'nginx\t9a\n'})
    with _fake_run(run):
        assert stale_mod._started_at('uvicorn') is None
    assert len(run.calls) == 1


def test_uvicorn_stale_start_none_when_docker_absent():
    """Docker is not installed — not trouble but "nothing to compare against": None, OSError inside."""
    run = _Run({'docker ps': ''}, raises={'docker ps': FileNotFoundError()})
    with _fake_run(run):
        assert stale_mod._started_at('uvicorn') is None


def test_uvicorn_stale_start_none_on_broken_inspect():
    """Inspect belched or came back empty — None: there is no reason to guess the start time."""
    run = _Run({'docker ps': 'app-uvicorn\t1\n', 'docker inspect': ''},
               raises={'docker inspect': subprocess.CalledProcessError(1, 'x')})
    with _fake_run(run):
        assert stale_mod._started_at('uvicorn') is None
    run = _Run({'docker ps': 'app-uvicorn\t1\n', 'docker inspect': 'no-date\n'})
    with _fake_run(run):
        assert stale_mod._started_at('uvicorn') is None


# ————— changed files of the git tree —————

def test_uvicorn_stale_parses_porcelain_renames_and_skips_dirs(tmp_path):
    """A rename — the new name; quotes removed; .venv/.git/node_modules — past."""
    out = (' M app.py\n?? new.py\n D deleted.py\nR  old.py -> renamed.py\n'
           ' M .venv/lib/x.py\n M node_modules/y.js\n M .git/config\n'
           'M  "my file.py"\n')
    with _fake_run(_Run({'git status': out})):
        got = stale_mod._changed(tmp_path)
    assert got == ['app.py', 'new.py', 'deleted.py', 'renamed.py', 'my file.py']


def _touch(path, offset_s):
    """A file with mtime `offset_s` seconds relative to the container's start."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('x', encoding='utf-8')
    ts = (STARTED + timedelta(seconds=offset_s)).timestamp()
    os.utime(path, (ts, ts))


@contextlib.contextmanager
def _fake_run(run):
    """subprocess.run substituted for the test's duration — docker and git are not disturbed."""
    old = subprocess.run
    subprocess.run = run
    try:
        yield run
    finally:
        subprocess.run = old


def _scenario(monkeypatch, started, changed):
    monkeypatch.setattr(stale_mod, '_started_at', lambda service: started)
    monkeypatch.setattr(stale_mod, '_changed', lambda base: list(changed))


# ————— the container's start time —————

class _Run:
    """A stand-in for subprocess.run: stdout by a command substring; a foreign command — trouble."""

    def __init__(self, table, raises=None):
        self.table, self.raises, self.calls = table, raises or {}, []

    def __call__(self, cmd, **kw):
        joined = ' '.join(cmd)
        self.calls.append(joined)
        for key, exc in self.raises.items():
            if key in joined:
                raise exc
        for key, out in self.table.items():
            if key in joined:
                return subprocess.CompletedProcess(cmd, 0, out, '')
        raise AssertionError(f'the command was not expected: {joined}')
