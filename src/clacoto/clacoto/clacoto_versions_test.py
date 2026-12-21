"""Checks for `clacoto_versions`: the status report model, the text, the plugin-mode rows.

Search: clacoto_versions tests, cct status report, version mismatch flag, plugin manifest row.

The entry-point and plugin seams are faked per test; the tools row is simulated with a fake
`clacoto-tools` distribution in a throwaway site dir. Nothing here installs or reads the real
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


# ------------------------------------------------------------------- the tools row (the split)


def test_tools_row_missing_names_the_install(tmp_path, monkeypatch):
    """After the split no distribution answers: the row names the missing install as a problem."""
    import importlib.metadata

    def _missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, 'version', _missing)
    monkeypatch.setattr(cv, 'CLACOTO_TOOLS_CHECKOUT_PYPROJECT', tmp_path / 'nope.toml')
    row = cv.clacoto_tools_state()
    assert row['source'] == 'missing' and row['version'] == ''
    assert not row['fits'] and 'is not installed' in row['problem']
    line = cv.clacoto_tools_line(row)
    assert 'clacoto-tools: missing' in line and 'clacoto-tools is not installed' in line


def test_tools_row_checkout_reads_the_member_manifest(tmp_path, monkeypatch):
    """In a monorepo checkout the member's own manifest is the version: a source, not a miss."""
    import importlib.metadata

    def _missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, 'version', _missing)
    member = tmp_path / 'clacoto-tools' / 'pyproject.toml'
    member.parent.mkdir(parents=True)
    member.write_text('[project]\nname = "clacoto-tools"\nversion = "1.4.0"\n',
                      encoding='utf-8')
    monkeypatch.setattr(cv, 'CLACOTO_TOOLS_CHECKOUT_PYPROJECT', member)
    row = cv.clacoto_tools_state()
    assert row['source'] == 'checkout' and row['version'] == '1.4.0'
    assert row['fits'] and not row['problem']
    assert 'clacoto-tools 1.4.0 (checkout)' in cv.clacoto_tools_line(row)


def test_tools_row_checkout_outside_the_range_speaks_up(tmp_path, monkeypatch):
    """A member newer than the core's declared range is a mismatch, not a silent checkout row."""
    import importlib.metadata

    def _missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, 'version', _missing)
    member = tmp_path / 'clacoto-tools' / 'pyproject.toml'
    member.parent.mkdir(parents=True)
    member.write_text('[project]\nname = "clacoto-tools"\nversion = "9.0.0"\n',
                      encoding='utf-8')
    monkeypatch.setattr(cv, 'CLACOTO_TOOLS_CHECKOUT_PYPROJECT', member)
    row = cv.clacoto_tools_state()
    assert row['source'] == 'checkout' and not row['fits']
    assert 'outside the range' in row['problem']
    assert 'MISMATCH' in cv.clacoto_tools_line(row)


def test_tools_row_installed_carries_the_version(tmp_path, monkeypatch):
    """After the split the fake distribution answers: the version, the range, a silent verdict."""
    monkeypatch.syspath_prepend(str(_fake_tools_dist(tmp_path)))
    row = cv.clacoto_tools_state()
    assert row['source'] == 'installed' and row['version'] == '1.2.3'
    assert row['fits'] and not row['problem'] and row['range']
    line = cv.clacoto_tools_line(row)
    assert 'clacoto-tools 1.2.3 (installed)' in line and 'core range clacoto-tools' in line


def test_versions_report_carries_the_tools_problem(tmp_path, monkeypatch):
    """An installed tools outside the core's range is a row, a problem count and a MISMATCH line."""
    monkeypatch.setattr(cv, 'clacoto_extensions_report', lambda: [])
    monkeypatch.setattr(cv, '_plugin_rows', lambda: [])
    monkeypatch.syspath_prepend(str(_fake_tools_dist(tmp_path, '5.0.0')))
    rep = cv.clacoto_versions()
    assert rep['tools']['name'] == 'clacoto-tools' and not rep['tools']['fits']
    assert rep['problems'] == 1
    text = cv.clacoto_versions_text(rep)
    assert 'clacoto-tools 5.0.0' in text and 'MISMATCH' in text
    assert '1 mismatch(es)' in text


def test_range_comes_from_the_core_metadata(monkeypatch):
    """What the core's own metadata declares wins over the constant fallback."""
    import importlib.metadata

    monkeypatch.setattr(importlib.metadata, 'version', lambda name: '1.0.0')
    monkeypatch.setattr(importlib.metadata, 'requires',
                        lambda name: ['clacoto-tools (>=2.0,<3); extra == "x"']
                        if name == 'clacoto' else None)
    row = cv.clacoto_tools_state()
    assert row['range'] == '>=2.0,<3'
    assert not row['fits'] and 'outside the range' in row['problem']


def test_range_fits_compares_plainly():
    """The verdict is arithmetic on version tuples — the contract's `>=a,<b`, no library."""
    assert cv._range_fits('1.2.3', '>=1.0,<2')
    assert cv._range_fits('1.0', '>=1.0,<2')
    assert not cv._range_fits('2.0.0', '>=1.0,<2')
    assert not cv._range_fits('0.9.9', '>=1.0,<2')
    assert cv._range_fits('1.2.3', '')          # nothing to check the version against
    assert cv._range_fits('1.2.3', '>=1.0,<2.0')
    assert not cv._range_fits('1.2.3', '!=1.2.3')


def _entry(name, version='1.0.0', min_api=0, min_base='0.0.0', problem=None):
    """A fake pip-mode report row."""
    return {'name': name, 'version': version, 'min_api_level': min_api,
            'min_base_version': min_base, 'source': 'pip', 'problem': problem}


def _plugin(name, version='1.0.0', min_api=0, min_base='0.0.0', problem=None):
    """A fake plugin-mode report row."""
    return {'name': name, 'version': version, 'min_api_level': min_api,
            'min_base_version': min_base, 'source': 'plugin', 'problem': problem}


def _fake_tools_dist(tmp_path, version='1.2.3'):
    """A `clacoto-tools` installed into a throwaway site dir — the state after the split."""
    site = tmp_path / 'site'
    dist = site / f'clacoto_tools-{version}.dist-info'
    dist.mkdir(parents=True)
    (dist / 'METADATA').write_text(
        f'Metadata-Version: 2.1\nName: clacoto-tools\nVersion: {version}\n', encoding='utf-8')
    pkg = site / 'clacoto' / 'image_'
    pkg.mkdir(parents=True)
    (pkg / 'image_probe.py').write_text('def image_probe():\n    """A probe."""\n',
                                        encoding='utf-8')
    return site
