"""Tests of `claude_session_backend`: the request to change the backend — the name, the parent, the file, the signal — offline.

`/proc` is replaced by a make-believe file system, the catalogue of requests lives in `tmp_path`, `os.kill`
is a stub: the module's own logic is checked (the backend name, the search for the parent wrapper, the
atomic laying of the request, the parsing of `stat`/`comm`/`environ`), not live processes.
"""
import builtins
import os
import signal
from io import BytesIO, StringIO

import pytest

import clacoto.claude_.session.claude_session_backend as backend

REAL_OPEN = builtins.open


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """The requests go to tmp, the signals into a journal; there is no live `~/.cache` and no live processes."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(backend, 'claude_session_backend_dir', lambda: str(tmp_path / 'backends'))
    monkeypatch.setenv(backend.CLAUDE_SESSION_WRAPPER_ENV, 'wrap-shell')
    sent = []
    monkeypatch.setattr(backend.os, 'kill', lambda pid, sig: sent.append((pid, sig)))
    return sent


# ————— the request to change the backend —————

def test_request_writes_backend_file_and_signals_wrapper(tmp_path, monkeypatch, sandbox):
    """The wrapper is found — the backend name lies in the file named by the pid of the wrapper, SIGUSR1 was sent to it."""
    monkeypatch.setattr(backend, '_claude_session_backend_parent', lambda pid: 4321)
    assert backend.claude_session_backend_request(12345, 'qwen') == ''
    with open(tmp_path / 'backends' / '4321', encoding='utf-8') as handle:
        assert handle.read() == 'qwen'
    assert sandbox == [(4321, signal.SIGUSR1)]
    assert not list((tmp_path / 'backends').glob('*.tmp')), 'the draft file was not removed'


def test_request_rejects_name_that_is_not_an_identifier(sandbox):
    """A backend name is an identifier only: with a space, a dot or a slash — a refusal without a signal."""
    for bad in ('', 'qwen pro', 'q.wen', '../etc', 'qwen;rm'):
        assert 'an unknown backend name' in backend.claude_session_backend_request(1, bad), bad
    assert sandbox == []


def test_request_refuses_bare_claude_without_wrapper(monkeypatch, sandbox):
    """A bare `claude` (not under a wrapper) has nothing to switch it — a refusal, no signal went to anybody."""
    monkeypatch.setattr(backend, '_claude_session_backend_parent', lambda pid: 0)
    reason = backend.claude_session_backend_request(999_999, 'claude')
    assert 'not under a wrapper' in reason and 'nobody is there to restart it' in reason
    assert sandbox == []


def test_request_reports_wrapper_that_refused_the_signal(monkeypatch, sandbox):
    """The wrapper did not take the signal — a refusal in words with the pid, not silence with an unmet request."""
    monkeypatch.setattr(backend, '_claude_session_backend_parent', lambda pid: 4321)

    def refuse(pid, sig):
        raise ProcessLookupError(3, 'No such process')

    monkeypatch.setattr(backend.os, 'kill', refuse)
    reason = backend.claude_session_backend_request(12345, 'qwen')
    assert '4321' in reason and 'did not take the signal' in reason


# ————— the wrapper takes the request —————

def test_take_returns_request_once_and_removes_file(tmp_path):
    """A request is read once: the second time gives empty, no file is left on disk."""
    folder = tmp_path / 'backends'
    folder.mkdir(parents=True)
    (folder / '4321').write_text('qwen\n', encoding='utf-8')
    assert backend.claude_session_backend_take(4321) == 'qwen'
    assert backend.claude_session_backend_take(4321) == ''
    assert not (folder / '4321').exists()


def test_take_without_request_is_empty():
    """No request — empty rather than an exception: the wrapper calls this on every signal."""
    assert backend.claude_session_backend_take(999_999) == ''


# ————— the parent wrapper by /proc —————

def test_parent_finds_wrapper_by_comm_and_mark(monkeypatch):
    """The parent is the wrapper with a mark in the environment of `claude`: its pid is the answer."""
    _fake_proc(monkeypatch, {
        '/proc/12345/stat': '12345 (claude) S 4321 12345 12345 0 -1 4194304 1 1 0 0 0 0 0 0 20 0 1 0 999',
        '/proc/4321/comm': 'wrap-shell\n',
        '/proc/12345/environ': b'PATH=/usr/bin\0WRAP_SHELL_BACKEND=claude\0HOME=/home/u\0',
    })
    assert backend._claude_session_backend_parent(12345) == 4321


def test_parent_of_plain_shell_is_zero(monkeypatch):
    """The parent is a plain shell, not a wrapper: nobody is there to switch anything."""
    _fake_proc(monkeypatch, {
        '/proc/12345/stat': '12345 (claude) S 700 700 700 0 -1 4194304 1 1 0 0 0 0 0 0 20 0 1 0 999',
        '/proc/700/comm': 'bash\n',
        '/proc/12345/environ': b'WRAP_SHELL_BACKEND=claude\0',
    })
    assert backend._claude_session_backend_parent(12345) == 0


def test_parent_of_wrapper_without_mark_is_zero(monkeypatch):
    """The wrapper predates the SIGUSR1 handler (there is no mark in the environment): the signal would kill the session."""
    _fake_proc(monkeypatch, {
        '/proc/12345/stat': '12345 (claude) S 4321 12345 12345 0 -1 4194304 1 1 0 0 0 0 0 0 20 0 1 0 999',
        '/proc/4321/comm': 'wrap-shell\n',
        '/proc/12345/environ': b'PATH=/usr/bin\0HOME=/home/u\0',
    })
    assert backend._claude_session_backend_parent(12345) == 0


def test_parent_of_missing_or_dead_process_is_zero(monkeypatch):
    """Neither `/proc` nor the pid could be read — 0, with no exception going out."""
    _fake_proc(monkeypatch, {})
    assert backend._claude_session_backend_parent(12345) == 0
    _fake_proc(monkeypatch, {'/proc/12345/stat': 'junk instead of stat'})
    assert backend._claude_session_backend_parent(12345) == 0


def test_pid_may_come_as_a_string(monkeypatch):
    """The pid arrives from the status line as a string — the parsing of `/proc` does not break from that."""
    _fake_proc(monkeypatch, {
        '/proc/12345/stat': '12345 (claude) S 4321 12345 12345 0 -1 4194304 1 1 0 0 0 0 0 0 20 0 1 0 999',
        '/proc/4321/comm': 'wrap-shell\n',
        '/proc/12345/environ': b'WRAP_SHELL_BACKEND=claude\0',
    })
    assert backend._claude_session_backend_parent('12345') == 4321


# ————— wrapper detection: env / .clacoto/.env / request folder / bare —————

def test_wrapper_from_machine_local_env(tmp_path, monkeypatch):
    """The project machine file `.clacoto/.env` names the wrapper; the mark follows the name."""
    monkeypatch.delenv(backend.CLAUDE_SESSION_WRAPPER_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_LOCAL_ENV', raising=False)
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    cfg = tmp_path / '.clacoto'
    cfg.mkdir(parents=True)
    (cfg / '.env').write_text('CLAUDE_SESSION_WRAPPER=file-wrap\n', encoding='utf-8')
    assert backend.claude_session_backend_wrapper() == 'file-wrap'
    assert backend.claude_session_backend_mark() == 'FILE_WRAP_BACKEND'


def test_wrapper_from_newest_request_folder(tmp_path, monkeypatch):
    """No variable — the wrapper that left a request folder most recently is the one in use."""
    monkeypatch.delenv(backend.CLAUDE_SESSION_WRAPPER_ENV, raising=False)
    cache = tmp_path / '.cache'
    cache.mkdir()
    (cache / 'old-wrap-backend').mkdir()
    (cache / 'new-wrap-backend').mkdir()
    os.utime(cache / 'old-wrap-backend', (1000, 1000))
    os.utime(cache / 'new-wrap-backend', (2000, 2000))
    assert backend.claude_session_backend_wrapper() == 'new-wrap'


def test_wrapper_plain_when_nothing_found(tmp_path, monkeypatch):
    """Neither a variable nor a request folder — sessions start as a bare `claude`."""
    monkeypatch.delenv(backend.CLAUDE_SESSION_WRAPPER_ENV, raising=False)
    assert backend.claude_session_backend_wrapper() == backend.CLAUDE_SESSION_BACKEND_PLAIN


def _fake_proc(monkeypatch, files):
    """A make-believe `/proc`: the paths are read from `files` (bytes — like a real `environ`)."""
    def fake_open(path, mode='r', **kwargs):
        if path not in files:
            raise FileNotFoundError(2, 'No such file or directory', path)
        data = files[path]
        return BytesIO(data) if 'b' in mode else StringIO(data)

    monkeypatch.setattr(builtins, 'open', fake_open)
