"""Тесты дискового кеша описи (`tool_catalog`): кеш ускоряет, но не устаревает.

Главный тест — `test_edit_seen_next_search`: правку докстринга следующий поиск
видит сразу, без всяких флагов. Остальные держат обещания меньше: годность кеша
по меткам дерева (правка, добавление, удаление), равенство попадании и свежего
обхода, атомарную замену файла, молчаливую стойкость к битому кешу и к сбою
записи, выключатель и правило pytest (под тестами без явного пути — никакого
`~/.cache`).
"""
import os
import pickle
import textwrap
import threading
import time
from pathlib import Path

import pytest

import tool_.tool_catalog as tc
from tool_.tool_catalog import tool_catalog

SOURCE = '''
    """Модуль про плёнку."""

    def film_scan(frame):
        """Считать кадры старой плёнки."""
        return frame
'''


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    """Кеш — на диске теста: домашний `~/.cache` тесты не пишут и не читают."""
    directory = tmp_path / 'cache'
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, str(directory))
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_ENV, raising=False)
    return directory


@pytest.fixture
def layer(tmp_path):
    """Поддельный слой из одного модуля; правки — переписыванием этого файла."""
    base = tmp_path / 'layer'
    module = base / 'film_' / 'film_scan.py'
    module.parent.mkdir(parents=True)
    module.write_text(textwrap.dedent(SOURCE), encoding='utf-8')
    return base


def _cache_files(cache_dir):
    return sorted(Path(cache_dir).glob('*.pickle')) if cache_dir.is_dir() else []


def test_edit_seen_next_search(cache_dir, layer):
    """Правка докстринга видна следующему поиску: кеш не устаревает молча.

    Проверка — через `tool_catalog`, а не `tool_find`: у поиска есть свой кеш
    описей на процесс («файлы за один запуск не меняются»), в тесте же они
    меняются между вызовами как раз посреди запуска.
    """
    assert 'кадры' in tool_catalog(layer)[0]['summary']

    edited = SOURCE.replace('Считать кадры старой плёнки',
                            'Кадрировать плёнку ровно по краям кадра')
    assert len(edited) != len(SOURCE)  # иначе метка файла могла бы не двинуться
    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(edited), encoding='utf-8')
    # метка времени — явно дальше прежней: на файловой системе с грубыми часами
    # две быстрые записи могли бы попасть в один такт, а правка обязана быть видна
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    found = tool_catalog(layer)
    assert 'Кадрировать' in found[0]['summary']
    assert _cache_files(cache_dir)             # и файл кеша переписан, а не проигнорирован


def test_same_size_edit_seen(cache_dir, layer):
    """Правка без изменения размера — тоже правка: метка файла двигается."""
    tool_catalog(layer)                       # кеш построен

    same_size = SOURCE.replace('старой', 'тёмной')   # те же 6 букв — размер тот же
    assert len(same_size) == len(SOURCE)
    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(same_size), encoding='utf-8')
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    records = tool_catalog(layer)
    assert 'тёмной' in records[0]['summary']


def test_cache_hit_skips_walk(cache_dir, layer, monkeypatch):
    """Второй вызов того же дерева обход не делает — в этом весь кеш."""
    tool_catalog(layer)
    calls = []

    def _boom(base):
        calls.append(base)
        return tc._build(base)

    monkeypatch.setattr(tc, '_build', _boom)
    records = tool_catalog(layer)
    assert not calls, 'кеш годен — обход вызван'
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']


def test_new_file_goes_to_catalog(cache_dir, layer):
    """Файл, которого не было, двигает метку папки: опись видит его сразу."""
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').write_text(
        '"""\nРезка плёнки.\n"""\n\n\ndef film_cut(strip):\n    """Резать плёнку по перфорации."""\n'
        '    return strip\n', encoding='utf-8')

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' in names


def test_deleted_file_goes_away(cache_dir, layer):
    """Удалённый файл двигает метку папки: исчезает и из кеша тоже."""
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Резать плёнку."""\n    return strip\n', encoding='utf-8')
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').unlink()

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' not in names


def test_write_is_atomic(cache_dir, layer):
    """Файл кеша — только готовый pickle: временных огрызков после записи не лежит."""
    tool_catalog(layer)
    files = _cache_files(cache_dir)
    assert len(files) == 1
    assert {x.name for x in cache_dir.iterdir()} == {files[0].name}   # огрызков не осталось
    payload = pickle.loads(files[0].read_bytes())                # читается целиком
    assert sorted(payload) == ['dirs', 'entries', 'files', 'roots', 'version']
    assert payload['version'] == tc.TOOL_CATALOG_CACHE_VERSION
    assert oct(files[0].stat().st_mode & 0o777) == '0o600'    # как остальные файлы кеша


def test_parallel_builders_agree(cache_dir, layer):
    """Два сборщика одного корня не оставляют полосу: победитель виден целиком."""
    results = []

    def build():
        time.sleep(0.02)                     # сборщики стартуют почти одновременно
        results.append(len(tool_catalog(layer)))

    for _ in range(4):
        threading.Thread(target=build).start()
    deadline = time.time() + 10
    while len(results) < 4 and time.time() < deadline:
        time.sleep(0.05)
    assert len(results) == 4
    assert len(set(results)) == 1            # все увидели одну и ту же опись
    assert _cache_files(cache_dir)           # и все оставили один читаемый файл


def test_corrupt_cache_rebuilds(cache_dir, layer):
    """Битый файл кеша — не поломка: опись собирается заново и файл чинится."""
    tool_catalog(layer)
    _cache_files(cache_dir)[0].write_bytes(b'\x00\x01junk pickle bytes')

    records = tool_catalog(layer)
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']
    payload = pickle.loads(_cache_files(cache_dir)[0].read_bytes())
    assert payload['version'] == tc.TOOL_CATALOG_CACHE_VERSION


def test_foreign_version_ignored(cache_dir, layer):
    """Файл другой версии формата не читается — обход, и файл переписан."""
    tool_catalog(layer)
    path = _cache_files(cache_dir)[0]
    payload = pickle.loads(path.read_bytes())
    payload['version'] = 0
    path.write_bytes(pickle.dumps(payload))

    records = tool_catalog(layer)
    assert records
    assert pickle.loads(path.read_bytes())['version'] == tc.TOOL_CATALOG_CACHE_VERSION


def test_hit_equals_fresh_build(cache_dir, layer, monkeypatch):
    """Попадание в кеш отвечает ровно тем же, что свежий обход: кеш не искривляет ответ.

    Сравнение — с обходом при выключенном кеше: тот же список записей, поле в поле.
    """
    cached = tool_catalog(layer)
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
    fresh = tool_catalog(layer)
    assert cached == fresh


def test_touch_only_rebuilds(cache_dir, layer, monkeypatch):
    """Правка без смены содержимого (только `mtime`) — пересборка: кеш честнее, чем нужен.

    Метка файла — единственная память кеша о файле; сдвинулась метка — обход заново,
    даже если содержимое то же. Ответ при этом прежний.
    """
    before = tool_catalog(layer)
    original = tc._build
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or original(base))

    path = layer / 'film_' / 'film_scan.py'
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))  # содержимое то же

    after = tool_catalog(layer)
    assert len(calls) == 1                     # обход снова сделан — метка сдвинулась
    assert after == before                     # а ответ тот же


def test_roots_mismatch_rebuilds(cache_dir, tmp_path):
    """Один файл кеша на два разных корня: каждый получает свою опись, чужая не липнет."""
    first = tmp_path / 'layer_a'
    second = tmp_path / 'layer_b'
    for base, name, where, source in (
            (first, 'film_scan', 'film_', SOURCE),
            (second, 'strip_cut', 'strip_',
             SOURCE.replace('film_scan', 'strip_cut').replace('Модуль про плёнку', 'Модуль про полосы'))):
        module = base / where / f'{name}.py'
        module.parent.mkdir(parents=True)
        module.write_text(textwrap.dedent(source), encoding='utf-8')

    assert [r['name'] for r in tool_catalog(first) if r['kind'] == 'func'] == ['film_scan']
    assert [r['name'] for r in tool_catalog(second) if r['kind'] == 'func'] == ['strip_cut']
    assert [r['name'] for r in tool_catalog(first) if r['kind'] == 'func'] == ['film_scan']


def test_write_failure_does_not_raise(layer, monkeypatch, tmp_path):
    """Кеш не пишется (путь занят обычным файлом) — опись всё равно приходит."""
    blocked = tmp_path / 'a_regular_file'
    blocked.write_text('не каталог', encoding='utf-8')
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, str(blocked / 'cache.pickle'))

    records = tool_catalog(layer)
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']


def test_switch_off_builds_every_time(cache_dir, layer, monkeypatch):
    """`TOOL_CATALOG_CACHE=0` — никакого кеша: ни файла, ни пощады обходу."""
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or tc._functions(base))

    tool_catalog(layer)
    tool_catalog(layer)
    assert len(calls) == 2
    assert not _cache_files(cache_dir)


def test_empty_value_switches_off(cache_dir, layer, monkeypatch):
    """Пустое значение `TOOL_CATALOG_CACHE` — то же выключение: ни файла, ни пощады."""
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '')
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or tc._functions(base))

    tool_catalog(layer)
    assert len(calls) == 1
    assert not _cache_files(cache_dir)
    assert tc._cache_path(layer) is None


def test_under_pytest_home_untouched(layer, monkeypatch):
    """Без явного каталога под pytest кеш не пишется вовсе — домашний диск чист."""
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, raising=False)
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_ENV, raising=False)
    assert tool_catalog(layer)               # опись при этом обычная
    assert tc._cache_path(layer) is None     # писать было некуда — и не писали
