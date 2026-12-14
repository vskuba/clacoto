"""`project_layout_test`: the layout reader — the names from the file, any failure gives the full default set.

The reader knows the single `config/layout.json` of this checkout of the layer, so the test feeds
it a temporary file and zeroes the cache between the scenes. The rule held here: half "from the
config, half from the head" does not happen — either all five names from the file, or all five by default.
"""
import json
from pathlib import Path

from clacoto.project_ import project_layout


REPO = Path(__file__).resolve().parents[3]    # the root of the layer: `config/layout.json` from the root


def _read(monkeypatch, tmp_path, content) -> dict:
    """A scene: the config `content` (text) in place of the file, the cache reset — what the reader returns."""
    file = tmp_path / 'layout.json'
    if content is not None:
        file.write_text(content, encoding='utf-8')
    monkeypatch.setattr(project_layout, 'PROJECT_LAYOUT_FILE', str(file))
    monkeypatch.setattr(project_layout, '_LAYOUT', None)
    return project_layout.project_layout()


def test_missing_file_gives_defaults(monkeypatch, tmp_path):
    assert _read(monkeypatch, tmp_path, None) == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_values_come_from_file(monkeypatch, tmp_path):
    want = {'dir': '.cct', 'core': 'core', 'tools': 'tools', 'report': 'out'}
    got = _read(monkeypatch, tmp_path, json.dumps(want))
    assert got == want


def test_unknown_keys_do_not_stick(monkeypatch, tmp_path):
    raw = dict(project_layout.PROJECT_LAYOUT_DEFAULTS, extra='garbage')
    got = _read(monkeypatch, tmp_path, json.dumps(raw))
    assert got == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_broken_json_gives_full_defaults(monkeypatch, tmp_path):
    got = _read(monkeypatch, tmp_path, '{"dir": ".cct",')     # a truncated file
    assert got == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_one_bad_name_drops_whole_config(monkeypatch, tmp_path):
    # one doubtful name makes the whole file doubtful: the set must come from one version; valid
    # names from the same read lines must not outlive the broken ones
    raw = dict(project_layout.PROJECT_LAYOUT_DEFAULTS, dir='../wretched')
    got = _read(monkeypatch, tmp_path, json.dumps(raw))
    assert got == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_not_a_dict_gives_defaults(monkeypatch, tmp_path):
    assert _read(monkeypatch, tmp_path, '[".clacoto"]') == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_cache_survives_file_change(monkeypatch, tmp_path):
    first = _read(monkeypatch, tmp_path, json.dumps(dict(project_layout.PROJECT_LAYOUT_DEFAULTS,
                                                        src='one')))
    file = Path(project_layout.PROJECT_LAYOUT_FILE)
    file.write_text(json.dumps(dict(project_layout.PROJECT_LAYOUT_DEFAULTS, src='two')),
                    encoding='utf-8')
    assert project_layout.project_layout() == first          # one value per process


def test_shipped_config_matches_defaults():
    """The native `config/layout.json` must equal the default values:

    nothing configures the layout yet, and the whole layer lives on the reference; if the file
    drifts from the reference the test reminds that the defaults are due to change along with it.
    """
    file = REPO / 'config' / 'layout.json'
    assert json.loads(file.read_text(encoding='utf-8')) == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_name_guard_rejects_tricks():
    for bad in ('.', '..', '', 'a/b', 'папка', 'a b', 7, None):   # a Cyrillic name is not a trick: the guard is by shape
        assert not project_layout._ok_name(bad), bad
    for good in ('.clacoto', 'src', 'bin', 'my-dir_1', '.hidden'):
        assert project_layout._ok_name(good), good
