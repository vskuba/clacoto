"""Tests for the service record: validation, rendering, install, check command, health, discovery."""
from types import SimpleNamespace

import pytest

from clacoto_tools.systemd_.systemd_service_record import (
    ServiceRecord,
    systemd_service_record_command_check,
    systemd_service_record_discover,
    systemd_service_record_health_ask,
    systemd_service_record_install,
    systemd_service_record_timer,
    systemd_service_record_unit,
)


def test_service_record_validation_names_service_and_field():
    """A bad port or a missing health path names the service and the field."""
    with pytest.raises(ValueError, match="service 'clacoto-demo': field 'port'"):
        _record(port='not-a-number')
    with pytest.raises(ValueError, match="service 'clacoto-demo': field 'health'"):
        _record(health='')
    with pytest.raises(ValueError, match="must be '/health'"):
        _record(health='/api/health')
    with pytest.raises(ValueError, match="service 'clacoto-demo': field 'command'"):
        _record(command='/home/user/venv/bin/python serve')
    with pytest.raises(ValueError, match="service 'clacoto-demo': field 'env'"):
        _record(env={'BAD NAME': 'x'})


def test_systemd_service_record_unit_renders_exec_start_and_port(tmp_path):
    """The unit runs the current console script, adds the port and the restart policy."""
    runtime = _runtime(tmp_path)
    text = systemd_service_record_unit(_record(), runtime)
    assert f'ExecStart={runtime}/bin/clacoto-demo-server serve --port 18998' in text
    assert 'Environment="CLACOTO_DEMO_ROOT=%h"' in text
    assert 'Restart=on-failure' in text
    assert 'RestartSec=2' in text
    assert 'WantedBy=default.target' in text
    assert 'StartLimitIntervalSec=0' in text


def test_systemd_service_record_unit_ignores_may_restart_for_restart_directive(tmp_path):
    """may_restart is release policy; the running unit always restarts on failure."""
    runtime = _runtime(tmp_path)
    text = systemd_service_record_unit(_record(may_restart=False), runtime)
    assert 'Restart=on-failure' in text
    assert 'RestartSec=2' in text
    assert 'StartLimitIntervalSec=0' in text


def test_systemd_service_record_timer_renders_calendar_schedule(tmp_path):
    """A calendar schedule keeps Persistent and does not add OnActiveSec."""
    runtime = _runtime(tmp_path)
    record = _record(port=0, health='', schedule='*:0/5', may_restart=False, wait_s=0)
    unit = systemd_service_record_unit(record, runtime)
    timer = systemd_service_record_timer(record, runtime)
    assert 'Type=oneshot' in unit and 'WantedBy=default.target' not in unit
    assert 'OnCalendar=*:0/5' in timer
    assert 'Persistent=true' in timer
    assert 'OnActiveSec' not in timer
    assert 'Unit=clacoto-demo.service' in timer
    assert 'WantedBy=timers.target' in timer


def test_systemd_service_record_timer_interval_fires_on_activation(tmp_path):
    """An interval timer starts counting when activated and has no calendar-only Persistent."""
    runtime = _runtime(tmp_path)
    record = _record(port=0, health='', schedule='5min', may_restart=False, wait_s=0)
    timer = systemd_service_record_timer(record, runtime)
    assert 'OnActiveSec=5min' in timer
    assert 'OnUnitActiveSec=5min' in timer
    assert 'Persistent=true' not in timer


def test_systemd_service_record_timer_empty_for_running_service(tmp_path):
    """A service without a schedule has no timer."""
    assert systemd_service_record_timer(_record(), _runtime(tmp_path)) == ''


def test_systemd_service_record_install_unchanged_writes_and_runs_nothing(tmp_path):
    """An unchanged unit is not rewritten, backed up or passed to systemctl."""
    runtime = _runtime(tmp_path)
    unit_dir = tmp_path / 'units'
    record = _record()
    first_run, first_calls = _fake_systemctl()
    first = systemd_service_record_install(record, runtime, unit_dir=unit_dir, runner=first_run)
    assert first['action'] == 'written' and first['backup'] is None
    assert len(first_calls) == 2
    before = (unit_dir / 'clacoto-demo.service').stat().st_mtime_ns
    run, calls = _fake_systemctl()
    second = systemd_service_record_install(record, runtime, unit_dir=unit_dir, runner=run)
    assert second['action'] == 'unchanged' and second['backup'] is None
    assert second['commands'] == [] and calls == []
    assert (unit_dir / 'clacoto-demo.service').stat().st_mtime_ns == before


def test_systemd_service_record_install_backs_up_and_rewrites_changed(tmp_path):
    """A changed unit is backed up with a stamp and the new text lands."""
    runtime = _runtime(tmp_path)
    unit_dir = tmp_path / 'units'
    unit_dir.mkdir()
    path = unit_dir / 'clacoto-demo.service'
    path.write_text('# old\n', encoding='utf-8')
    run, calls = _fake_systemctl()
    report = systemd_service_record_install(_record(), runtime, unit_dir=unit_dir,
                                            now=1700000000, runner=run)
    assert report['action'] == 'written' and report['backup']
    assert path.read_text(encoding='utf-8').startswith('[Unit]')
    assert list(unit_dir.glob('clacoto-demo.service.bak.*'))
    assert calls == [['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'enable', '--now', 'clacoto-demo.service']]


def test_systemd_service_record_install_scheduled_installs_timer_and_no_service_enable(tmp_path):
    """A scheduled record reloads the service unit, then enables the timer."""
    runtime = _runtime(tmp_path)
    unit_dir = tmp_path / 'units'
    record = _record(port=0, health='', schedule='*:0/5', may_restart=False, wait_s=0)
    run, calls = _fake_systemctl()
    report = systemd_service_record_install(record, runtime, unit_dir=unit_dir, runner=run)
    assert report['action'] == 'written'
    assert (unit_dir / 'clacoto-demo.service').is_file()
    assert (unit_dir / 'clacoto-demo.timer').is_file()
    assert calls == [['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'daemon-reload'],
                     ['systemctl', '--user', 'enable', '--now', 'clacoto-demo.timer']]


def test_systemd_service_record_install_dry_run_touches_nothing(tmp_path):
    """Dry-run announces the writes, writes nothing and runs nothing."""
    runtime = _runtime(tmp_path)
    unit_dir = tmp_path / 'units'
    run, calls = _fake_systemctl()
    report = systemd_service_record_install(_record(), runtime, unit_dir=unit_dir,
                                            dry_run=True, runner=run)
    assert report['action'] == 'would write'
    assert report['commands'] and calls == []
    assert not unit_dir.exists()


def test_systemd_service_record_command_check_moves_port(tmp_path):
    """The pre-switch check command starts the same script on another port."""
    runtime = _runtime(tmp_path)
    command = systemd_service_record_command_check(_record(), runtime, 18999)
    assert command == f'{runtime}/bin/clacoto-demo-server serve --port 18999'
    with pytest.raises(ValueError, match="service 'clacoto-demo': field 'port'"):
        systemd_service_record_command_check(_record(), runtime, 18998)
    with pytest.raises(ValueError, match="service 'clacoto-demo': field 'port'"):
        systemd_service_record_command_check(_record(port=0, health=''), runtime, 18999)


def test_systemd_service_record_health_ask_answers_200():
    """A 200 response is a passing health answer."""
    record = _record()
    seen = {}

    def opener(url, timeout):
        seen['url'] = url
        return SimpleNamespace(status=200, read=lambda: b'{"service": "clacoto-demo", "version": "1.2.3"}', close=lambda: None)

    answer = systemd_service_record_health_ask(record, opener=opener)
    assert answer['ok'] is True and answer['status'] == 200
    assert answer['json'] == {'service': 'clacoto-demo', 'version': '1.2.3'}
    assert 'clacoto-demo' in answer['body']
    assert seen['url'] == 'http://127.0.0.1:18998/health'


def test_systemd_service_record_health_ask_other_status_fails_with_reason():
    """A non-200 status is a failure that carries the status and reason."""
    record = _record()

    def opener(url, timeout):
        return SimpleNamespace(status=503, read=lambda: b'busy', close=lambda: None)

    answer = systemd_service_record_health_ask(record, opener=opener)
    assert answer['ok'] is False and answer['status'] == 503
    assert '503' in answer['reason']
    assert answer['json'] is None


def test_systemd_service_record_health_ask_timeout_fails_with_reason():
    """A timeout is a failure with its reason, not an exception."""
    record = _record()

    def opener(url, timeout):
        raise TimeoutError('timed out')

    answer = systemd_service_record_health_ask(record, opener=opener)
    assert answer['ok'] is False and answer['status'] is None
    assert 'timed out' in answer['reason']


def test_systemd_service_record_discover_reads_the_one_entry_point_spelling(monkeypatch):
    """The entry point is <package>.service_.service:SERVICES and returns a list of records."""
    record = _record()

    class Point:
        name = 'sample-plugin'
        value = 'sample_plugin.service_.service:SERVICES'

        def load(self):
            return [record]

    seen = {}

    def entry_points(group):
        seen['group'] = group
        return [Point()]

    import clacoto_tools.systemd_.systemd_service_record as module
    monkeypatch.setattr(module.importlib.metadata, 'entry_points', entry_points)
    found = systemd_service_record_discover()
    assert seen['group'] == 'clacoto.services'
    assert found == {'records': [record], 'errors': []}


def test_systemd_service_record_discover_reports_a_package_that_fails_to_load(monkeypatch):
    """A broken package is returned as a package/reason error, not hidden from the release tool."""
    class Point:
        name = 'sample-plugin'
        value = 'sample_plugin.service_.service:SERVICES'

        def load(self):
            raise RuntimeError('boom')

    import clacoto_tools.systemd_.systemd_service_record as module
    monkeypatch.setattr(module.importlib.metadata, 'entry_points',
                        lambda group: [Point()])
    found = systemd_service_record_discover()
    assert found['records'] == []
    assert found['errors'] == [{'package': 'sample_plugin', 'reason': 'RuntimeError: boom'}]


def test_systemd_service_record_discover_groups_records_by_owner(monkeypatch):
    """`with_owners=True` adds the owning distribution name to the same discovery answer."""
    record = _record()

    class Point:
        name = 'service-entry'
        value = 'sample_plugin.service_.service:SERVICES'
        dist = SimpleNamespace(name='sample-addon', version='1.2.3')

        def load(self):
            return [record]

    import clacoto_tools.systemd_.systemd_service_record as module
    monkeypatch.setattr(module.importlib.metadata, 'entry_points',
                        lambda group: [Point()])
    found = systemd_service_record_discover(with_owners=True)
    assert found['records'] == [record]
    assert found['errors'] == []
    assert found['owners'] == {'sample-addon': [record]}


def test_systemd_service_record_discover_rejects_another_registration_shape(monkeypatch):
    """A callable, mapping or misspelled entry point is an error, not a silent skip."""
    class Point:
        name = 'sample-plugin'
        value = 'sample_plugin.service_.service:OTHER'

        def load(self):
            return [_record()]

    import clacoto_tools.systemd_.systemd_service_record as module
    monkeypatch.setattr(module.importlib.metadata, 'entry_points',
                        lambda group: [Point()])
    found = systemd_service_record_discover()
    assert found['records'] == []
    assert found['errors'][0]['package'] == 'sample_plugin'
    assert '<package>.service_.service:SERVICES' in found['errors'][0]['reason']


def _runtime(tmp_path):
    root = tmp_path / 'venvs' / 'current'
    (root / 'bin').mkdir(parents=True)
    (root / 'bin' / 'python').write_text('', encoding='utf-8')
    (root / 'bin' / 'clacoto-demo-server').write_text('', encoding='utf-8')
    return root


def _record(**overrides):
    data = {
        'name': 'clacoto-demo',
        'description': 'Demo service',
        'command': 'clacoto-demo-server serve',
        'port': 18998,
        'health': '/health',
        'may_restart': True,
        'wait_s': 2,
        'schedule': '',
        'env': {'CLACOTO_DEMO_ROOT': '%h'},
    }
    data.update(overrides)
    return ServiceRecord(**data)


def _fake_systemctl():
    calls = []

    def run(args, **kwargs):
        calls.append(list(args))
        return SimpleNamespace(stdout='', returncode=0)

    return run, calls
