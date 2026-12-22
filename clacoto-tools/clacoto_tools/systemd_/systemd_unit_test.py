"""The generic user-unit installer against a temporary HOME, systemctl mocked.

Covers: the beside-interpreter ExecStart resolution, the template token fill, the timestamped
backup of a differing previous unit, the idempotent identical re-run, the reload + enable calls,
and the dry-run that writes nothing and runs nothing.
"""
import time
from pathlib import Path
from types import SimpleNamespace

from clacoto_tools.systemd_.systemd_unit import (SYSTEMD_UNIT_EXEC_TOKEN, systemd_unit_backup,
                                           systemd_unit_exec_start, systemd_unit_install,
                                           systemd_unit_render)

_NOW = 1700000000
_TEMPLATE = '[Service]\nExecStart=' + SYSTEMD_UNIT_EXEC_TOKEN + ' serve\n'


def test_exec_start_is_the_script_beside_the_interpreter(tmp_path):
    """The console script beside the given python resolves; without it the answer is empty."""
    python = tmp_path / 'venv' / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\n', encoding='utf-8')
    assert systemd_unit_exec_start(str(python), 'clacoto-x') == ''
    script = python.parent / 'clacoto-x'
    script.write_text('#!/bin/sh\n', encoding='utf-8')
    assert systemd_unit_exec_start(str(python), 'clacoto-x') == str(script)


def test_exec_start_stays_in_the_venv_behind_a_symlinked_python(tmp_path, monkeypatch):
    """⚠ A real venv's `bin/python` is a symlink to the system interpreter: resolving it
    leaves the venv, and the console script beside the symlink vanishes from the answer —
    the path is made absolute, its symlinks are left alone (a relative `python` is made
    absolute against the current directory)."""
    system = tmp_path / 'sys' / 'bin'
    system.mkdir(parents=True)
    (system / 'python').write_text('#!/bin/sh\n', encoding='utf-8')        # the fake system python
    venv = tmp_path / 'venv' / 'bin'
    venv.mkdir(parents=True)
    link = venv / 'python'
    link.symlink_to(system / 'python')                                      # the way a real venv points
    script = venv / 'clacoto-x'
    script.write_text('#!/bin/sh\n', encoding='utf-8')                     # pip put it beside the link

    assert systemd_unit_exec_start(str(link), 'clacoto-x') == str(script)
    monkeypatch.chdir(tmp_path)
    assert systemd_unit_exec_start('venv/bin/python', 'clacoto-x') == str(script)


def test_render_fills_the_exec_token():
    """The template's @EXEC_START@ becomes the command; the rest of the template stays."""
    text = systemd_unit_render(_TEMPLATE, '/stable/bin/clacoto-x')
    assert 'ExecStart=/stable/bin/clacoto-x serve' in text
    assert SYSTEMD_UNIT_EXEC_TOKEN not in text


def test_backup_is_timestamped(tmp_path):
    """A backup copies the bytes under a `.bak.<stamp>` sibling named from `now`."""
    path = tmp_path / 'x.service'
    path.write_text('old\n', encoding='utf-8')
    backup = systemd_unit_backup(path, now=_NOW)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(_NOW))
    assert backup == path.with_name(f'x.service.bak.{stamp}')
    assert backup.read_text(encoding='utf-8') == 'old\n'


def test_install_writes_backups_and_enables(tmp_path):
    """A differing previous unit is backed up; the new text lands; reload + enable --now run."""
    dest = tmp_path / '.config' / 'systemd' / 'user' / 'x.service'
    dest.parent.mkdir(parents=True)
    dest.write_text('# an older unit\n', encoding='utf-8')
    run, calls = _fake_systemctl()
    text = systemd_unit_render(_TEMPLATE, '/stable/bin/clacoto-x')
    report = systemd_unit_install(dest, text, 'x.service', now=_NOW, runner=run)
    assert report['action'] == 'written'
    assert dest.read_text(encoding='utf-8') == text
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(_NOW))
    assert dest.with_name(f'x.service.bak.{stamp}').read_text(encoding='utf-8') == '# an older unit\n'
    assert calls == [['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'enable', '--now', 'x.service']]


def test_install_identical_is_idempotent(tmp_path):
    """An identical previous unit is left byte-identical and makes no backup."""
    dest = tmp_path / 'x.service'
    text = systemd_unit_render(_TEMPLATE, '/stable/bin/clacoto-x')
    dest.write_text(text, encoding='utf-8')
    run, _calls = _fake_systemctl()
    report = systemd_unit_install(dest, text, 'x.service', now=_NOW, runner=run)
    assert report['action'] == 'written' and report['backup'] is None
    assert list(tmp_path.glob('x.service.bak.*')) == []


def test_install_dry_run_writes_nothing_runs_nothing(tmp_path):
    """Dry-run announces the write and the commands, creates no file, calls no systemctl."""
    dest = tmp_path / '.config' / 'systemd' / 'user' / 'x.service'
    run, calls = _fake_systemctl()
    report = systemd_unit_install(dest, 'text', 'x.service', dry_run=True, runner=run)
    assert report['action'] == 'would write' and report['backup'] is None
    assert calls == []
    assert not dest.exists()
    assert 'systemctl --user daemon-reload' in report['commands']
    assert 'systemctl --user enable --now x.service' in report['commands']


def test_install_without_enable_runs_only_reload(tmp_path):
    """`enable=False` reloads the unit and leaves autostart to the timer."""
    dest = tmp_path / 'x.service'
    run, calls = _fake_systemctl()
    report = systemd_unit_install(dest, 'text', 'x.service', runner=run, enable=False)
    assert report['action'] == 'written'
    assert calls == [['systemctl', '--user', 'daemon-reload']]
    assert report['commands'] == ['systemctl --user daemon-reload']


def _fake_systemctl():
    """A runner that records the calls; nothing real runs."""
    calls = []

    def run(args, **kwargs):
        calls.append(list(args))
        return SimpleNamespace(stdout='', returncode=0)

    return run, calls
