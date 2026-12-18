"""Checks for `clacoto_versions`: the status report model, the text, the plugin-mode rows.

Search: clacoto_versions tests, cct status report, version mismatch flag, plugin manifest row.

The entry-point and plugin seams are faked per test; nothing here installs or reads the real
machine's registry beyond the read-only base version.
"""
import json

from clacoto.clacoto import clacoto_versions as cv
from clacoto.clacoto.clacoto_api import CLACOTO_API_LEVEL


def test_report_has_base_and_extensions(monkeypatch):
    """The model carries the base version + level and one row per extension."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report', lambda: [_entry('ext-a')])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [])
    rep = cv.clacoto_versions()
    assert rep['base']['name'] == 'clacoto'
    assert rep['base']['api_level'] == CLACOTO_API_LEVEL
    assert rep['base']['version']
    assert [one['name'] for one in rep['extensions']] == ['ext-a']
    assert rep['problems'] == 0


def test_pip_row_wins_over_the_plugin_row_of_the_same_name(monkeypatch):
    """One row per name: the pip entry point is canonical, the plugin copy is its shadow."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report',
                        lambda: [_entry('ext-a', version='2.0.0')])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [_plugin('ext-a', version='1.0.0')])
    rep = cv.clacoto_versions()
    assert len(rep['extensions']) == 1
    assert rep['extensions'][0]['version'] == '2.0.0'
    assert rep['extensions'][0]['source'] == 'pip'


def test_problems_are_counted(monkeypatch):
    """Every row with a problem counts toward the mismatch total."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report',
                        lambda: [_entry('ok'), _entry('bad', problem='needs a newer base')])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [_plugin('worse', problem='no registration')])
    rep = cv.clacoto_versions()
    assert rep['problems'] == 2


def test_text_flags_a_mismatch_and_stays_readable(monkeypatch):
    """The text names the base, the level, and marks each problem row MISMATCH."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report',
                        lambda: [_entry('good'), _entry('bad', problem='needs base API level 9')])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [])
    text = cv.clacoto_versions_text(cv.clacoto_versions())
    assert 'API level' in text and 'clacoto' in text
    assert 'MISMATCH: needs base API level 9' in text
    assert '1 mismatch(es)' in text
    assert 'good' in text


def test_text_without_problems_says_so(monkeypatch):
    """A clean machine prints the rows and no mismatch footer."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report', lambda: [_entry('good')])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [])
    text = cv.clacoto_versions_text(cv.clacoto_versions())
    assert 'MISMATCH' not in text


def test_plugin_row_reads_the_manifest_clacoto_block(tmp_path):
    """A plugin-mode plugin declares its floor in the manifest's `clacoto` block."""
    install = tmp_path / 'install'
    manifest = install / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        'name': 'demo', 'version': '1.2.3',
        'clacoto': {'contract': 1, 'name': 'demo', 'min_api_level': CLACOTO_API_LEVEL,
                    'min_base_version': '0.0.0'},
    }), encoding='utf-8')
    row = cv._plugin_row('demo', install)
    assert row['version'] == '1.2.3'
    assert row['min_api_level'] == CLACOTO_API_LEVEL
    assert not row['problem']


def test_plugin_row_without_registration_is_flagged(tmp_path):
    """A clacoto-dependent plugin with no registration block is named, not dropped."""
    install = tmp_path / 'install'
    manifest = install / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({'name': 'demo', 'version': '1.0.0'}), encoding='utf-8')
    row = cv._plugin_row('demo', install)
    assert row['problem'] and 'registration' in row['problem']


def test_plugin_row_too_new_api_is_flagged(tmp_path):
    """A plugin asking for a newer API level than installed carries the check's line."""
    install = tmp_path / 'install'
    manifest = install / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        'name': 'demo', 'version': '1.0.0',
        'clacoto': {'min_api_level': CLACOTO_API_LEVEL + 5},
    }), encoding='utf-8')
    row = cv._plugin_row('demo', install)
    assert row['problem'] and 'API level' in row['problem']


def test_cli_json_round_trips(monkeypatch, capsys):
    """`--json` prints the model; the default prints the text; both exit 0."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report', lambda: [_entry('ext-a')])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [])
    assert cv._main(['--json']) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['base']['api_level'] == CLACOTO_API_LEVEL
    assert cv._main([]) == 0
    assert 'API level' in capsys.readouterr().out


def _entry(name, version='1.0.0', min_api=0, min_base='0.0.0', problem=None):
    """A fake pip-mode report row."""
    return {'name': name, 'version': version, 'min_api_level': min_api,
            'min_base_version': min_base, 'source': 'pip', 'problem': problem}


def _plugin(name, version='1.0.0', min_api=0, min_base='0.0.0', problem=None):
    """A fake plugin-mode report row."""
    return {'name': name, 'version': version, 'min_api_level': min_api,
            'min_base_version': min_base, 'source': 'plugin', 'problem': problem}
