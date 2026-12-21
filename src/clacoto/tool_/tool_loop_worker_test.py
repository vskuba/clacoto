"""Tests of the detached loop verdict worker entry: one computation, failure record, lock release."""

import os
from pathlib import Path

from clacoto.tool_ import tool_loop_worker as W


def test_worker_computes_and_releases_the_lock(tmp_path, monkeypatch):
    """The worker entry computes the project verdict and drops its own lock."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    root = tmp_path / 'proj'
    root.mkdir()
    calls = []
    monkeypatch.setattr(W, 'tool_loop_verdict_compute',
                        lambda root_arg, project, now=None: calls.append(
                            (root_arg, project, now)) or {'ok': True})
    lock = W.tool_loop_verdict_lock_path(root)
    lock.parent.mkdir(parents=True)
    lock.write_text(f'{os.getpid()} 1.0\n', encoding='utf-8')
    assert W.tool_loop_worker_main(['--root', str(root), '--project', 'proj']) == 0
    assert len(calls) == 1 and calls[0][0] == str(root) and calls[0][1] == 'proj'
    assert not lock.exists()


def test_worker_stores_an_error_record_and_releases_the_lock(tmp_path, monkeypatch):
    """A build failure stores an error verdict and still releases the project lock."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    root = tmp_path / 'proj'
    root.mkdir()
    saved = []
    monkeypatch.setattr(W, 'tool_loop_verdict_compute',
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('boom')))
    monkeypatch.setattr(W, 'tool_loop_verdict_save',
                        lambda root_arg, record: saved.append(record) or True)
    lock = W.tool_loop_verdict_lock_path(root)
    lock.parent.mkdir(parents=True)
    lock.write_text(f'{os.getpid()} 1.0\n', encoding='utf-8')
    assert W.tool_loop_worker_main(['--root', str(root), '--project', 'proj']) == 1
    assert len(saved) == 1 and saved[0]['ok'] is False
    assert 'RuntimeError: boom' in saved[0]['error']
    assert not lock.exists()
