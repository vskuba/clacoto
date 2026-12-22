"""The public unit-install seam against a temporary tree, systemctl mocked.

Covers the session installer's acceptance the plugins relied on: a differing unit is backed
up with a stamp and rewritten, an identical one is left byte-identical while systemctl still
runs, dry-run writes nothing and runs nothing in both states, a missing unit is created —
and the whole seam is `systemd_unit_install` with `skip_unchanged`, not a second copy.
"""
import time
from types import SimpleNamespace

from clacoto_tools.systemd_.systemd_service import systemd_service_install

_NOW = 1700000000
_TEXT = '[Service]\nExecStart=/stable/bin/clacoto-x serve\n'


def test_install_creates_a_missing_unit_and_enables(tmp_path):
    """No unit yet: it lands with its parent folders, no backup, reload + enable --now run."""
    dest = tmp_path / '.config' / 'systemd' / 'user' / 'x.service'
    run, calls = _fake_systemctl()
    report = systemd_service_install(dest, _TEXT, 'x.service', now=_NOW, runner=run)
    assert report['action'] == 'written'
    assert dest.read_text(encoding='utf-8') == _TEXT
    assert list(tmp_path.glob('**/x.service.bak.*')) == []
    assert calls == [['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'enable', '--now', 'x.service']]


def test_install_backs_up_a_differing_unit(tmp_path):
    """A changed upgrade: the old bytes survive under a stamped `.bak`, the new text lands."""
    dest = tmp_path / 'x.service'
    dest.write_text('# an older unit\n', encoding='utf-8')
    run, calls = _fake_systemctl()
    report = systemd_service_install(dest, _TEXT, 'x.service', now=_NOW, runner=run)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(_NOW))
    assert report['action'] == 'written'
    assert dest.with_name(f'x.service.bak.{stamp}').read_text(encoding='utf-8') == '# an older unit\n'
    assert report['backup'] == str(dest.with_name(f'x.service.bak.{stamp}'))
    assert len(calls) == 2


def test_install_identical_touches_nothing_yet_still_enables(tmp_path):
    """⚠ The seam's point: an identical unit is not rewritten and not backed up — and
    systemctl runs anyway, the service has to be enabled even when the file did not move."""
    dest = tmp_path / 'x.service'
    dest.write_text(_TEXT, encoding='utf-8')
    before = dest.stat().st_mtime_ns
    run, calls = _fake_systemctl()
    report = systemd_service_install(dest, _TEXT, 'x.service', now=_NOW, runner=run)
    assert report['action'] == 'unchanged' and report['backup'] is None
    assert dest.stat().st_mtime_ns == before                      # not even rewritten
    assert list(tmp_path.glob('x.service.bak.*')) == []
    assert calls == [['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'enable', '--now', 'x.service']]


def test_install_dry_run_announces_per_state(tmp_path):
    """Dry-run: a differing unit — 'would write', nothing exists, nothing runs; identical —
    'unchanged', still nothing runs."""
    differ = tmp_path / 'd.service'
    differ.write_text('# old\n', encoding='utf-8')
    same = tmp_path / 's.service'
    same.write_text(_TEXT, encoding='utf-8')
    run, calls = _fake_systemctl()

    assert systemd_service_install(differ, _TEXT, 'd.service', dry_run=True, runner=run)['action'] == 'would write'
    assert systemd_service_install(same, _TEXT, 's.service', dry_run=True, runner=run)['action'] == 'unchanged'
    assert systemd_service_install(tmp_path / 'n.service', _TEXT, 'n.service',
                           dry_run=True, runner=run)['action'] == 'would write'

    assert calls == []
    assert differ.read_text(encoding='utf-8') == '# old\n'
    assert not (tmp_path / 'n.service').exists()


def test_install_seam_is_the_unit_installer_with_skip(tmp_path, monkeypatch):
    """`systemd_service_install` delegates to `systemd_unit_install` with the flag on — one mechanics.

    Search: unit install seam delegates skip unchanged one mechanics
    """
    import clacoto_tools.systemd_.systemd_service as seam

    seen = {}

    def _spy(unit_path, text, service, *, dry_run=False, now=None, runner=None,
            skip_unchanged=False):
        seen.update(path=unit_path, text=text, service=service, dry=dry_run,
                    now=now, skip=skip_unchanged)
        return {'action': 'seen'}

    monkeypatch.setattr(seam, 'systemd_unit_install', _spy)
    report = systemd_service_install(tmp_path / 'x.service', _TEXT, 'x.service', now=_NOW)

    assert report == {'action': 'seen'}
    assert seen['skip'] is True and seen['service'] == 'x.service' and seen['now'] == _NOW
    assert seen['path'] == tmp_path / 'x.service'


def _fake_systemctl():
    """A runner that records the calls; nothing real runs."""
    calls = []

    def run(args, **kwargs):
        calls.append(list(args))
        return SimpleNamespace(stdout='', returncode=0)

    return run, calls
