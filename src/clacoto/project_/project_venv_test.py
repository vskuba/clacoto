"""`project_venv_test`: the environment install — states, refusals, idempotence.

No real venv and pip: `subprocess.run` is a stand-in, the directories are genuine, and
`shutil.which` is a stand-in too: the parse must give one answer on any machine, with uv or without
it. The home directory and a background `CLACOTO_PYTHON` are wiped.
"""
import os
import sys
from pathlib import Path

import pytest

from clacoto.project_ import project_venv


@pytest.fixture(autouse=True)
def _quiet_machine(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('CLACOTO_PYTHON', raising=False)
    monkeypatch.setattr(project_venv.shutil, 'which', lambda name: None)


class _FakeRun:
    """A stand-in `subprocess.run`: the import probe and the venv/pip commands differ by their makeup."""

    def __init__(self, probe_ok=True, create_ok=True, install_ok=True):
        self.probe_ok, self.create_ok, self.install_ok = probe_ok, create_ok, install_ok
        self.calls = []

    def __call__(self, cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)

        class Done:
            returncode = 0
            stdout, stderr = '', ''

        done = Done()
        if '-c' in cmd:                                   # the import probe
            if not self.probe_ok:
                done.returncode, done.stderr = 1, "dotenv: No module named 'dotenv'"
        elif 'venv' in cmd:                               # `python3 -m venv` / `uv venv`
            if not self.create_ok:
                done.returncode, done.stderr = 1, 'ensurepip is not available'
        elif 'pip' in cmd:                                # pip install / uv pip install
            if not self.install_ok:
                done.returncode, done.stderr = 1, 'no matching distribution'
        return done


def _venv_project(tmp_path, executable=True):
    """A root with a ready `.venv/bin/python`: an imaginary file, but executable — as the parse requires."""
    root = tmp_path / 'shop'
    (root / '.venv' / 'bin').mkdir(parents=True)
    py = root / '.venv' / 'bin' / 'python'
    py.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    py.chmod(0o755 if executable else 0o644)
    return root


def _kinds(fake):
    """Which commands actually ran: probe / create / install."""
    return ['probe' if '-c' in c else 'create' if 'venv' in c else
            'install' if 'pip' in c else 'other' for c in fake.calls]


def test_missing_venv_is_created_and_reboot_is_requested(tmp_path, monkeypatch):
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(tmp_path / 'shop')
    assert got['state'] == 'created' and got['reboot'] and not got['error']
    assert got['python'] == str(tmp_path / 'shop' / '.venv' / 'bin' / 'python')
    assert _kinds(fake) == ['create', 'install']          # created and installed, the probe was not played


def test_living_venv_is_left_alone(tmp_path, monkeypatch):
    root = _venv_project(tmp_path)
    fake = _FakeRun(probe_ok=True)
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(root)
    assert got['state'] == 'ok' and not got['reboot'] and not got['error']
    assert _kinds(fake) == ['probe']                      # a live venv: the probe only, no install


def test_venv_without_dependencies_is_toppped_up_not_recreated(tmp_path, monkeypatch):
    root = _venv_project(tmp_path)
    fake = _FakeRun(probe_ok=False)
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(root)
    assert got['state'] == 'installed' and got['reboot']
    assert _kinds(fake) == ['probe', 'install']           # installed into the existing one


def test_unexecutable_venv_python_is_broken_not_recreated(tmp_path, monkeypatch):
    root = _venv_project(tmp_path, executable=False)
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(root)
    assert got['state'] == 'broken' and '--clear' in got['error']
    assert fake.calls == []                               # a broken one is not recreated silently


def test_venv_symlink_is_reported_only(tmp_path, monkeypatch):
    root = tmp_path / 'shop'
    (root / 'elsewhere').mkdir(parents=True)
    (root / '.venv').symlink_to(root / 'elsewhere')
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(root)
    assert got['state'] == 'symlink' and not got['error']
    assert all(kind == 'probe' for kind in _kinds(fake))  # no creation and no install into a foreign venv


def test_external_python_is_reported_only(tmp_path, monkeypatch):
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(tmp_path)
    assert got['state'] == 'external' and got['python'] == sys.executable
    assert fake.calls == []


def test_no_venv_flag_is_diagnosis_only(tmp_path, monkeypatch):
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(tmp_path / 'shop', no_venv=True)
    assert got['state'] == 'skipped' and not got['error']
    assert fake.calls == []


def test_create_failure_is_red_with_manual_fix(tmp_path, monkeypatch):
    fake = _FakeRun(create_ok=False)
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(tmp_path / 'shop')
    assert got['state'] == 'failed' and got['error'] and not got['reboot']
    assert 'python3 -m venv' in got['error'] and 'requirements-tools.txt' in got['error']


def test_install_failure_names_the_requirements_file(tmp_path, monkeypatch):
    root = _venv_project(tmp_path)
    fake = _FakeRun(probe_ok=False, install_ok=False)
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(root)
    assert got['state'] == 'failed' and 'requirements-tools.txt' in got['error']


def test_uv_is_preferred_when_present(tmp_path, monkeypatch):
    monkeypatch.setattr(project_venv.shutil, 'which',
                        lambda name: '/usr/local/bin/uv' if name == 'uv' else None)
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    got = project_venv.project_venv_ensure(tmp_path / 'shop')
    assert got['state'] == 'created'
    assert fake.calls[0][:2] == ['/usr/local/bin/uv', 'venv']
    assert fake.calls[1][:2] == ['/usr/local/bin/uv', 'pip']


def test_probe_passes_dependency_names(tmp_path, monkeypatch):
    root = _venv_project(tmp_path)
    fake = _FakeRun()
    monkeypatch.setattr(project_venv.subprocess, 'run', fake)
    project_venv.project_venv_ensure(root)
    probe = fake.calls[0]
    assert '-c' in probe
    assert all(name in probe for name in project_venv.PROJECT_VENV_PROBE_MODULES)


def test_every_action_is_said_before_it_is_done(tmp_path, monkeypatch):
    """Every action prints before its command: a slow install does not look like a hang."""
    heard = []
    root = tmp_path / 'shop'
    monkeypatch.setattr(project_venv.subprocess, 'run', _FakeRun())
    got = project_venv.project_venv_ensure(root, say=heard.append)
    assert heard and any('I create' in line for line in heard)
    assert len(heard) == len(got['lines'])                # exactly what was printed was said
