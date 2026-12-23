"""Tests for pattern_service: one wrong and one right sample for every rule."""
import json
import subprocess
import sys
import time
from pathlib import Path

from clacoto.pattern_.pattern_lint_test import _write_sample
from clacoto.pattern_.pattern_service import (
    pattern_service_active,
    pattern_service_command,
    pattern_service_environment,
    pattern_service_health,
    pattern_service_health_live,
    pattern_service_match,
    pattern_service_name,
    pattern_service_place,
    pattern_service_port,
    pattern_service_runtime,
    pattern_service_unit_installed,
)
import clacoto.pattern_.pattern_service as service_pattern
from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_unit


def test_pattern_service_match_recognises_record_and_template(tmp_path):
    """A service_/service.py file and a hand-written template match the service kind."""
    service = _sample(tmp_path)
    template = _write_sample(tmp_path, 'sample_plugin/install_/sample-plugin.service.tmpl', 'x\n')
    assert pattern_service_match(service) is True
    assert pattern_service_match(template) is True
    assert pattern_service_match(tmp_path / 'README.md') is False


def test_pattern_service_match_skips_a_record_rebuilt_from_read_data(tmp_path):
    """`ServiceRecord(**fields)` declares nothing; one named field, or the record file, does."""
    reader = _write_sample(tmp_path, 'sample_plugin/reader.py', 'record = ServiceRecord(**fields)\n')
    mixed = _write_sample(tmp_path, 'sample_plugin/mixed.py',
                          "record = ServiceRecord(name='sample', **fields)\n")
    record = _write_sample(tmp_path, 'sample_plugin/service_/service.py',
                           'record = ServiceRecord(**fields)\n')
    assert pattern_service_match(reader) is False
    assert pattern_service_match(mixed) is True
    assert pattern_service_match(record) is True


def test_service_place_wrong(tmp_path):
    """A record declared outside service_/service.py is a finding with its file and line."""
    wrong = _write_sample(tmp_path, 'sample_plugin/wrong.py', _record_text())
    found = pattern_service_place(wrong)
    assert len(found) == 1
    assert 'service_/service.py' in found[0]['expected']
    assert 'wrong.py' in found[0]['found']
    assert found[0]['line'] == 4


def test_service_place_right(tmp_path):
    """A record in the package service_/service.py passes."""
    assert pattern_service_place(_sample(tmp_path)) == []


def test_service_place_wrong_duplicate_name(tmp_path):
    """A second record with the same name in the record file is a finding."""
    text = _record_text() + '\n' + _record_text()
    found = pattern_service_place(_sample(tmp_path, record_text=text))
    assert len(found) == 1
    assert 'declared once' in found[0]['expected']
    assert 'declared 2 times' in found[0]['found']


def test_service_name_wrong(tmp_path):
    """A name that does not start with the plugin name is a finding."""
    found = pattern_service_name(_sample(tmp_path, record_text=_record_text(name='other-demo')))
    assert len(found) == 1
    assert 'sample-plugin' in found[0]['expected']
    assert 'other-demo' in found[0]['found']


def test_service_name_wrong_without_hyphen_boundary(tmp_path):
    """The plugin name must be followed by a hyphen, not just another letter."""
    found = pattern_service_name(_sample(tmp_path, record_text=_record_text(name='sample-pluginfoo')))
    assert len(found) == 1
    assert "starts with 'sample-plugin-'" in found[0]['expected']


def test_service_name_wrong_another_installed_plugin(tmp_path, monkeypatch):
    """A base plugin does not own the name of another installed plugin."""
    monkeypatch.setattr(service_pattern, '_pattern_service_installed_plugin_names',
                        lambda: ['base-plugin', 'base-plugin-other'])
    service = _sample(tmp_path, plugin_name='base-plugin',
                      record_text=_record_text(name='base-plugin-other'))
    found = pattern_service_name(service)
    assert len(found) == 1
    assert 'another installed plugin' in found[0]['expected']
    assert 'base-plugin-other' in found[0]['found']


def test_service_name_right(tmp_path):
    """A name starting with the plugin name passes."""
    assert pattern_service_name(_sample(tmp_path)) == []


def test_service_port_wrong_second_write(tmp_path, monkeypatch):
    """Writing the port number a second time in package Python is a finding."""
    monkeypatch.setattr(service_pattern, '_pattern_service_installed_records', lambda: [])
    service = _sample(tmp_path)
    _write_sample(tmp_path, 'sample_plugin/server.py', 'PORT = 18998\n')
    found = pattern_service_port(service)
    assert len(found) == 1
    assert 'written once' in found[0]['expected']
    assert 'written 2 times' in found[0]['found']


def test_service_port_wrong_second_write_in_string(tmp_path, monkeypatch):
    """A port number written again inside a Python string is a finding too."""
    monkeypatch.setattr(service_pattern, '_pattern_service_installed_records', lambda: [])
    service = _sample(tmp_path)
    _write_sample(tmp_path, 'sample_plugin/server.py', 'PORT = "18998"\n')
    found = pattern_service_port(service)
    assert len(found) == 1
    assert 'written 2 times' in found[0]['found']


def test_service_port_wrong_collision(tmp_path, monkeypatch):
    """Two services sharing a port are findings for each record."""
    monkeypatch.setattr(service_pattern, '_pattern_service_installed_records', lambda: [])
    other = _record_text(name='sample-plugin-other', port=18998, health='/health')
    found = pattern_service_port(_sample(tmp_path, record_text=_record_text() + '\n' + other))
    assert len(found) >= 2
    assert sum('unique among installed services' in one['expected'] for one in found) == 2


def test_service_port_right(tmp_path, monkeypatch):
    """A port written only in the record passes."""
    monkeypatch.setattr(service_pattern, '_pattern_service_installed_records', lambda: [])
    assert pattern_service_port(_sample(tmp_path)) == []


def test_service_command_wrong(tmp_path):
    """A command whose console script is absent from pyproject is a finding."""
    found = pattern_service_command(_sample(tmp_path, scripts=['another-script']))
    assert len(found) == 1
    assert 'sample-plugin-server' in found[0]['expected']
    assert "no console script 'sample-plugin-server'" in found[0]['found']


def test_service_command_right(tmp_path):
    """A command whose console script exists passes."""
    assert pattern_service_command(_sample(tmp_path)) == []


def test_service_environment_wrong_path(tmp_path):
    """An interpreter path in the record command is a finding naming service and field."""
    text = _record_text(command='/home/user/venv/bin/python serve')
    found = pattern_service_environment(_sample(tmp_path, record_text=text))
    assert len(found) >= 1
    assert any('sample-plugin-demo' in one['expected'] and "field 'command'" in one['expected']
               for one in found)


def test_service_environment_wrong_template(tmp_path):
    """A hand-written service template left in the package is a finding."""
    template = _write_sample(tmp_path, 'sample_plugin/install_/sample-plugin.service.tmpl', 'x\n')
    found = pattern_service_environment(template)
    assert len(found) == 1
    assert 'rendered from service_/service.py' in found[0]['expected']
    assert 'hand-written template' in found[0]['found']


def test_service_environment_right(tmp_path):
    """A record with a console script and no environment path passes."""
    assert pattern_service_environment(_sample(tmp_path)) == []


def test_service_health_wrong(tmp_path):
    """A ported service with no health path is a finding."""
    found = pattern_service_health(_sample(tmp_path, record_text=_record_text(health='')))
    assert len(found) == 1
    assert "health path '/health'" in found[0]['expected']
    assert "health ''" in found[0]['found']


def test_service_health_right(tmp_path):
    """A ported service with a health path passes the lint half."""
    assert pattern_service_health(_sample(tmp_path)) == []


def test_service_unit_installed_wrong(tmp_path, monkeypatch):
    """A missing installed unit is a live finding."""
    runtime = _runtime(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(tmp_path / 'units'))
    found = pattern_service_unit_installed(_sample(tmp_path))
    assert len(found) == 1
    assert 'installed unit sample-plugin-demo.service equals rendered unit' in found[0]['expected']
    assert found[0]['found'] == 'missing'


def test_service_unit_installed_right(tmp_path, monkeypatch):
    """An installed unit equal to the rendered text passes."""
    runtime = _runtime(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    units = tmp_path / 'units'
    units.mkdir()
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(units))
    service = _sample(tmp_path)
    record = _record()
    (units / 'sample-plugin-demo.service').write_text(
        systemd_service_record_unit(record, runtime), encoding='utf-8')
    assert pattern_service_unit_installed(service) == []


def test_service_active_wrong(tmp_path, monkeypatch):
    """An inactive unit is a live finding."""
    monkeypatch.setattr(service_pattern, '_pattern_service_status',
                        lambda unit: {'state': 'inactive'})
    found = pattern_service_active(_sample(tmp_path))
    assert len(found) == 1
    assert 'unit sample-plugin-demo.service active' in found[0]['expected']
    assert 'inactive' in found[0]['found']


def test_service_active_right(tmp_path, monkeypatch):
    """An active unit passes."""
    monkeypatch.setattr(service_pattern, '_pattern_service_status',
                        lambda unit: {'state': 'active'})
    assert pattern_service_active(_sample(tmp_path)) == []


def test_service_health_live_wrong(tmp_path, monkeypatch):
    """A health answer other than 200 is a live finding with its reason."""
    monkeypatch.setattr(service_pattern, '_pattern_service_health_ask',
                        lambda record: {'ok': False, 'status': 503,
                                        'url': 'http://127.0.0.1:18998/health',
                                        'reason': 'HTTP 503'})
    found = pattern_service_health_live(_sample(tmp_path))
    assert len(found) == 1
    assert 'answers 200' in found[0]['expected']
    assert found[0]['found'] == 'HTTP 503'


def test_service_health_live_missing_answer_keeps_the_real_reason(tmp_path, monkeypatch):
    """A refused connection is reported as refused, not as a generic timeout."""
    monkeypatch.setattr(service_pattern, '_pattern_service_health_ask',
                        lambda record: {'ok': False, 'status': None,
                                        'url': 'http://127.0.0.1:18998/health',
                                        'reason': 'connection refused'})
    found = pattern_service_health_live(_sample(tmp_path))
    assert len(found) == 1
    assert found[0]['found'] == 'connection refused'
    assert 'timeout' not in found[0]['found']


def test_service_health_live_right(tmp_path, monkeypatch):
    """A 200 JSON answer with the service name and the runtime version passes."""
    runtime = _runtime(tmp_path, version='1.2.3')
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    monkeypatch.setattr(service_pattern, '_pattern_service_health_ask',
                        lambda record: {'ok': True, 'status': 200,
                                        'url': 'http://127.0.0.1:18998/health', 'reason': '',
                                        'json': {'service': 'sample-plugin-demo', 'version': '1.2.3'}})
    assert pattern_service_health_live(_sample(tmp_path)) == []


def test_service_health_live_wrong_version(tmp_path, monkeypatch):
    """The health version must equal the version installed in the runtime environment."""
    runtime = _runtime(tmp_path, version='1.2.4')
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    monkeypatch.setattr(service_pattern, '_pattern_service_health_ask',
                        lambda record: {'ok': True, 'status': 200,
                                        'url': 'http://127.0.0.1:18998/health', 'reason': '',
                                        'json': {'service': 'sample-plugin-demo', 'version': '1.2.3'}})
    found = pattern_service_health_live(_sample(tmp_path))
    assert len(found) == 1
    assert 'version 1.2.4' in found[0]['expected']
    assert "version '1.2.3'" in found[0]['found']


def test_service_health_live_wrong_service(tmp_path, monkeypatch):
    """The health JSON must name the service the record declares."""
    runtime = _runtime(tmp_path, version='1.2.3')
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    monkeypatch.setattr(service_pattern, '_pattern_service_health_ask',
                        lambda record: {'ok': True, 'status': 200,
                                        'url': 'http://127.0.0.1:18998/health', 'reason': '',
                                        'json': {'service': 'other', 'version': '1.2.3'}})
    found = pattern_service_health_live(_sample(tmp_path))
    assert len(found) == 1
    assert "health JSON service field 'sample-plugin-demo'" in found[0]['expected']


def test_service_runtime_wrong(tmp_path, monkeypatch):
    """A process outside the runtime environment is a live finding."""
    runtime = _runtime(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    monkeypatch.setattr(service_pattern, '_pattern_service_status',
                        lambda unit: {'state': 'active', 'pid': 123})
    monkeypatch.setattr(service_pattern, '_pattern_service_process_path',
                        lambda pid: '/opt/other/bin/python')
    found = pattern_service_runtime(_sample(tmp_path))
    assert len(found) == 1
    assert 'process runs from' in found[0]['expected']
    assert found[0]['found'] == '/opt/other/bin/python'


def test_service_runtime_right_scheduled_is_skipped(tmp_path, monkeypatch):
    """A scheduled oneshot has no long-running process to inspect."""
    monkeypatch.setattr(service_pattern, '_pattern_service_status',
                        lambda unit: (_ for _ in ()).throw(AssertionError('must not ask')))
    found = pattern_service_runtime(_sample(tmp_path, record_text=_record_text(schedule='hourly')))
    assert found == []


def test_service_runtime_right(tmp_path, monkeypatch):
    """A process whose script directory is under the runtime started after the switch passes."""
    runtime = _runtime(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
    monkeypatch.setattr(service_pattern, '_pattern_service_status',
                        lambda unit: {'state': 'active', 'pid': 123})
    monkeypatch.setattr(service_pattern, '_pattern_service_process_path',
                        lambda pid: str(runtime / 'bin' / 'python'))
    monkeypatch.setattr(service_pattern, '_pattern_service_runtime_changed', lambda runtime: 1)
    monkeypatch.setattr(service_pattern, '_pattern_service_process_start', lambda pid: 2)
    assert pattern_service_runtime(_sample(tmp_path)) == []


def test_service_runtime_real_venv_layout_and_old_process(tmp_path, monkeypatch):
    """A real venv symlink passes; retargeting current makes the old process a finding."""
    runtime = tmp_path / 'venvs' / 'current'
    gen1 = tmp_path / 'venvs' / 'gen1'
    gen2 = tmp_path / 'venvs' / 'gen2'
    for gen in (gen1, gen2):
        (gen / 'bin').mkdir(parents=True)
        (gen / 'bin' / 'python').symlink_to(sys.executable)
    runtime.symlink_to(gen1)
    script = gen1 / 'bin' / 'sample-plugin-server'
    script.write_text(f'#!{runtime}/bin/python\nimport time\ntime.sleep(30)\n', encoding='utf-8')
    script.chmod(0o755)
    time.sleep(0.1)
    process = subprocess.Popen([str(runtime / 'bin' / 'sample-plugin-server')])
    try:
        for _ in range(100):
            if service_pattern._pattern_service_process_path(process.pid):
                break
            time.sleep(0.01)
        assert service_pattern._pattern_service_process_path(process.pid) == str(
            runtime / 'bin' / 'sample-plugin-server')
        monkeypatch.setenv('CLACOTO_SERVICE_RUNTIME', str(runtime))
        monkeypatch.setattr(service_pattern, '_pattern_service_status',
                            lambda unit: {'state': 'active', 'pid': process.pid})
        assert pattern_service_runtime(_sample(tmp_path)) == []
        time.sleep(0.1)
        runtime.unlink()
        runtime.symlink_to(gen2)
        found = pattern_service_runtime(_sample(tmp_path))
        assert len(found) == 1
        assert 'process started after' in found[0]['expected']
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_pattern_reader_keeps_replaces_and_after_release(tmp_path):
    """The reader takes the record's own field names: replaces and after_release are read."""
    path = _write_sample(
        tmp_path, 'sample_plugin/service_/service.py',
        'from clacoto_tools.systemd_.systemd_service_record import ServiceRecord\n\n'
        'SERVICES = [ServiceRecord(\n'
        "    name='sample-plugin', description='Demo', command='demo-serve', port=0,\n"
        "    replaces=('old-demo.service',), after_release='cct deploy_.deploy_ship demo --resume')]\n")
    rows = service_pattern._pattern_service_objects(path)
    assert len(rows) == 1
    _row, record, error = rows[0]
    assert error == ''
    assert record.replaces == ('old-demo.service',)
    assert record.after_release == 'cct deploy_.deploy_ship demo --resume'


def _sample(root, record_text=None, scripts=None, plugin_name='sample-plugin'):
    _write_sample(root, '.claude-plugin/plugin.json', json.dumps({
        'name': plugin_name, 'version': '0.1.0', 'description': 'A sample plugin.'}))
    _write_sample(root, 'pyproject.toml', (
        '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n\n'
        '[project.scripts]\n' + ''.join(
            f'{name} = "sample_plugin.server:main"\n' for name in (scripts or ['sample-plugin-server']))))
    _write_sample(root, 'sample_plugin/__init__.py', '')
    _write_sample(root, 'sample_plugin/service_/service.py', record_text or _record_text())
    return root / 'sample_plugin' / 'service_/service.py'


def _record_text(**overrides):
    values = {
        'name': 'sample-plugin-demo',
        'description': 'Sample demo service',
        'command': 'sample-plugin-server serve',
        'port': 18998,
        'health': '/health',
        'may_restart': True,
        'wait_s': 2,
        'schedule': '',
        'env': {},
    }
    values.update(overrides)
    lines = ['from clacoto_tools.systemd_.systemd_service_record import ServiceRecord', '', 'SERVICES = [']
    lines.append('    ServiceRecord(')
    for key, value in values.items():
        lines.append(f'        {key}={value!r},')
    lines.extend(['    ),', ']', ''])
    return '\n'.join(lines)


def _runtime(tmp_path, version='1.2.3'):
    root = tmp_path / 'venvs' / 'current'
    (root / 'bin').mkdir(parents=True)
    (root / 'bin' / 'python').write_text('', encoding='utf-8')
    (root / 'bin' / 'sample-plugin-server').write_text('', encoding='utf-8')
    dist = root / 'lib' / 'python3.14' / 'site-packages' / f'sample_plugin-{version}.dist-info'
    dist.mkdir(parents=True)
    (dist / 'METADATA').write_text(f'Metadata-Version: 2.1\nName: sample_plugin\nVersion: {version}\n',
                                   encoding='utf-8')
    return root


def _record():
    from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
    return ServiceRecord(
        name='sample-plugin-demo', description='Sample demo service',
        command='sample-plugin-server serve', port=18998, health='/health',
        may_restart=True, wait_s=2, schedule='', env={})
