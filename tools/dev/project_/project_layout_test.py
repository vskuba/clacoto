"""`project_layout_test`: читатель раскладки — имена из файла, любой сбой — полный набор по умолчанию.

Читатель знает единственный `config/layout.json` этого checkout слоя, поэтому
тест подсовывает ему временный файл и обнуляет кеш между сценами. Правило, за которое
здесь держатся: половины «из конфига, половины из головы» не бывает — либо все пять
имён из файла, либо все пять по умолчанию.
"""
import json
from pathlib import Path

from project_ import project_layout


REPO = Path(__file__).resolve().parents[3]    # корень слоя: `config/layout.json`` от корня


def _read(monkeypatch, tmp_path, content) -> dict:
    """Сцена: конфиг `content` (текст) на месте файла, кеш сброшен — что вернёт читатель."""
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
    raw = dict(project_layout.PROJECT_LAYOUT_DEFAULTS, extra='мусор')
    got = _read(monkeypatch, tmp_path, json.dumps(raw))
    assert got == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_broken_json_gives_full_defaults(monkeypatch, tmp_path):
    got = _read(monkeypatch, tmp_path, '{"dir": ".cct",')     # обрезанный файл
    assert got == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_one_bad_name_drops_whole_config(monkeypatch, tmp_path):
    # одно сомнительное имя — сомнителен весь файл: набор обязан быть из одной версии;
    # валидные имена из тех же прочитанных строк не должны переживать сбойные
    raw = dict(project_layout.PROJECT_LAYOUT_DEFAULTS, dir='../убогий')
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
    assert project_layout.project_layout() == first          # за процесс — одно значение


def test_shipped_config_matches_defaults():
    """Родной `config/layout.json` обязан равняться значениям по умолчанию:

    раскладка пока не настраивается ничем, и весь слой живёт на эталоне; если файл
    разъедется с эталоном — тест напомнит, что дефолты пора править вместе с ним.
    """
    file = REPO / 'config' / 'layout.json'
    assert json.loads(file.read_text(encoding='utf-8')) == project_layout.PROJECT_LAYOUT_DEFAULTS


def test_name_guard_rejects_tricks():
    for bad in ('.', '..', '', 'a/b', 'папка', 'a b', 7, None):   # длинное имя — не трюк: guard по форме
        assert not project_layout._ok_name(bad), bad
    for good in ('.clacoto', 'src', 'bin', 'my-dir_1', '.hidden'):
        assert project_layout._ok_name(good), good
