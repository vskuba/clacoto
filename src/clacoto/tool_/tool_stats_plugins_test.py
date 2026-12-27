"""Checks for the add-on inventory in `meta.plugins`: entries, services and release moments.

Search: plugin stats tests, add-on service state tests, release moment tests, meta.plugins tests.

The installed distributions, service entry points and systemctl answers are all faked; no test
calls the real metadata registry or systemctl.
"""
import json
from types import SimpleNamespace

from clacoto.clacoto.clacoto_extensions import clacoto_extensions_installed
from clacoto.tool_.tool_stats_plugins import tool_stats_plugins_collect
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord

NOW = 1_800_000_000.0


def test_plugins_sorted_with_service_and_timer_and_an_addon_without_services(tmp_path, monkeypatch):
    """Two installed add-ons: one declares a service and timer, one declares nothing."""
    _metadata(monkeypatch, {
        'clacoto.extensions': [
            _extension_point('alpha-addon', 'alpha_addon', '1.2.3'),
            _extension_point('zeta-addon', 'zeta_addon', '2.0.0'),
        ],
        'clacoto.services': [
            _service_point('alpha-addon', 'alpha_addon.service_.service:SERVICES', [
                ServiceRecord(name='example-panel', description='Example panel',
                              command='example-panel serve', schedule='*:0/5'),
            ]),
        ],
    })
    calls = []
    runner = _runner(calls, '''
Id=example-panel.service
LoadState=loaded
ActiveState=active
SubState=running
StateChangeTimestamp=@1700000000

Id=example-panel.timer
LoadState=loaded
ActiveState=active
SubState=waiting
StateChangeTimestamp=@1700000100
''')
    found = tool_stats_plugins_collect(
        now=NOW, journal_path=str(tmp_path / 'empty.jsonl'),
        data_dir=str(tmp_path / 'no-data'), runner=runner)

    assert [one['id'] for one in found] == ['alpha-addon', 'zeta-addon']
    alpha, zeta = found
    assert alpha['version'] == '1.2.3' and alpha['released'] is None
    assert alpha['checked'] == NOW
    assert alpha['services'] == [
        {'name': 'example-panel', 'kind': 'service', 'state': 'running',
         'since': 1700000000.0},
        {'name': 'example-panel', 'kind': 'timer', 'state': 'waiting',
         'since': 1700000100.0},
    ]
    assert zeta == {'id': 'zeta-addon', 'version': '2.0.0', 'released': None,
                    'checked': NOW, 'services': []}
    assert len(calls) == 1
    argv, kwargs = calls[0]
    assert argv[:3] == ['systemctl', '--user', 'show']
    assert 'example-panel.service' in argv and 'example-panel.timer' in argv
    assert kwargs['timeout'] == 5.0
    assert not any(word in argv for word in ('start', 'stop', 'restart'))


def test_failed_unit_is_failed_and_dated(tmp_path, monkeypatch):
    """A failed unit maps to `failed` with its last state-change second."""
    _metadata(monkeypatch, {
        'clacoto.extensions': [_extension_point('alpha-addon', 'alpha_addon', '1.2.3')],
        'clacoto.services': [
            _service_point('alpha-addon', 'alpha_addon.service_.service:SERVICES', [
                ServiceRecord(name='example-panel', description='Example panel',
                              command='example-panel serve'),
            ]),
        ],
    })
    runner = _runner([], '''
Id=example-panel.service
LoadState=loaded
ActiveState=failed
SubState=failed
StateChangeTimestamp=@1700000200
''')
    plugin = tool_stats_plugins_collect(
        now=NOW, journal_path=str(tmp_path / 'empty.jsonl'),
        data_dir=str(tmp_path / 'no-data'), runner=runner)[0]
    assert plugin['services'] == [
        {'name': 'example-panel', 'kind': 'service', 'state': 'failed',
         'since': 1700000200.0},
    ]


def test_missing_systemd_is_unknown_not_an_error(tmp_path, monkeypatch):
    """A machine without systemctl gives `unknown` for every declared service."""
    _metadata(monkeypatch, {
        'clacoto.extensions': [_extension_point('alpha-addon', 'alpha_addon', '1.2.3')],
        'clacoto.services': [
            _service_point('alpha-addon', 'alpha_addon.service_.service:SERVICES', [
                ServiceRecord(name='example-panel', description='Example panel',
                              command='example-panel serve'),
            ]),
        ],
    })

    def missing(argv, **kwargs):
        raise FileNotFoundError('systemctl')

    plugin = tool_stats_plugins_collect(
        now=NOW, journal_path=str(tmp_path / 'empty.jsonl'),
        data_dir=str(tmp_path / 'no-data'), runner=missing)[0]
    assert plugin['services'] == [
        {'name': 'example-panel', 'kind': 'service', 'state': 'unknown', 'since': None},
    ]
    assert plugin['checked'] == NOW


def test_latest_live_switch_of_the_installed_version_wins(tmp_path, monkeypatch):
    """Two live switches of one version: the later journal event names the release moment."""
    _metadata(monkeypatch, {
        'clacoto.extensions': [_extension_point('alpha-addon', 'alpha_addon', '1.2.3')],
        'clacoto.services': [],
    })
    journal = tmp_path / 'journal.jsonl'
    rows = [
        _release_row(100.5, 'alpha-addon', '1.2.3', 'live'),
        _release_row(200.25, 'alpha-addon', '1.2.3', 'live'),
        _release_row(250.0, 'alpha-addon', '9.9.9', 'live'),
        _release_row(300.0, 'alpha-addon', '1.2.3', 'failed'),
        _release_row(350.0, 'beta-addon', '1.2.3', 'live'),
    ]
    journal.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    plugin = tool_stats_plugins_collect(
        now=NOW, journal_path=str(journal), data_dir=str(tmp_path / 'no-data'))[0]
    assert plugin['released'] == 200.25


def test_latest_live_release_list_record_wins(tmp_path, monkeypatch):
    """Release list records are a second source: their latest live journal entry wins."""
    _metadata(monkeypatch, {
        'clacoto.extensions': [_extension_point('alpha-addon', 'alpha_addon', '1.2.3')],
        'clacoto.services': [],
    })
    releases = tmp_path / 'data' / 'releases'
    releases.mkdir(parents=True)
    for name, when in [('first.json', '2026-01-01T00:00:00Z'),
                       ('second.json', '2026-01-02T00:00:00Z')]:
        (releases / name).write_text(json.dumps({
            'created': '2025-12-31T00:00:00Z',
            'result': 'live',
            'packages': [{'name': 'alpha-addon', 'version': '1.2.3'}],
            'journal': [{'at': when, 'result': 'live'}],
        }), encoding='utf-8')

    plugin = tool_stats_plugins_collect(
        now=NOW, journal_path=str(tmp_path / 'empty.jsonl'),
        data_dir=str(tmp_path / 'data'))[0]
    assert plugin['released'] == 1767312000.0


def test_core_and_libraries_are_not_addons(tmp_path, monkeypatch):
    """Only distributions registered in the extension group count as add-ons."""
    _metadata(monkeypatch, {
        'clacoto.extensions': [_extension_point('alpha-addon', 'alpha_addon', '1.2.3')],
        'clacoto.services': [
            _service_point('clacoto-tools', 'tools_lib.service_.service:SERVICES', [
                ServiceRecord(name='library-unit', description='Library unit',
                              command='library-unit serve'),
            ]),
        ],
        'console_scripts': [_extension_point('clacoto', 'clacoto_core', '0.1.176')],
    })
    found = tool_stats_plugins_collect(
        now=NOW, journal_path=str(tmp_path / 'empty.jsonl'),
        data_dir=str(tmp_path / 'no-data'))
    assert [one['id'] for one in found] == ['alpha-addon']
    assert clacoto_extensions_installed() == [{'id': 'alpha-addon', 'version': '1.2.3'}]


class _Point:
    def __init__(self, name, value, obj, dist):
        self.name = name
        self.value = value
        self._obj = obj
        self.dist = dist

    def load(self):
        if isinstance(self._obj, Exception):
            raise self._obj
        return self._obj


def _extension_point(addon_id, module, version):
    point = _Point(addon_id, f'{module}.extension:extension', RuntimeError('metadata only'),
                   SimpleNamespace(name=addon_id, version=version))
    return point


def _service_point(addon_id, value, records):
    return _Point('service-entry', value, records,
                  SimpleNamespace(name=addon_id, version='1.2.3'))


def _metadata(monkeypatch, groups):
    import importlib.metadata
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda *, group=None: list(groups.get(group) or []))


def _runner(calls, stdout):
    def run(argv, **kwargs):
        calls.append((list(argv), kwargs))
        return SimpleNamespace(stdout=stdout, stderr='', returncode=0)
    return run


def _release_row(t, package, version, result):
    return {'t': t, 'kind': 'deploy.release',
            'payload': {'action': 'switch', 'result': result, 'package': package,
                        'version_to': version}}
