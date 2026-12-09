"""Тесты дискового кеша описи (`tool_catalog`): кеш ускоряет, но не устаревает.

Главный тест — `test_edit_seen_next_search`: правку докстринга следующий поиск
видит сразу, без всяких флагов. Остальные держат обещания меньше: атомарную
замену файла, молчаливую стойкость к битому кешу, выключатель и правило pytest
(под тестами без явного каталога — никакого `~/.cache`).
"""
import json
import os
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
    return sorted(Path(cache_dir).glob('*.json')) if cache_dir.is_dir() else []


def test_edit_seen_next_search(cache_dir, layer):
    """Правка докстринга видна следующему поиску: кеш не устаревает молча.

    Проверка — через `tool_catalog`, а не `tool_find`: у поиска есть свой кеш
    описей на процесс («файлы за один запуск не меняются»), в тесте же они
    меняются между вызовами как раз посреди запуска.
    """
    assert 'кадры' in tool_catalog(layer)[0]['summary']

    edited = SOURCE.replace('Считать кадры старой плёнки',
                            'Кадрировать плёнку ровно по краям кадра')
    assert len(edited) != len(SOURCE)  # иначе отпечаток мог бы не двинуться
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
    """Правка без изменения размера — тоже правка: `mtime` двигает отпечаток."""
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
    """Файл, которого не было, меняет отпечаток: опись видит его сразу."""
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').write_text(
        '"""\nРезка плёнки.\n"""\n\n\ndef film_cut(strip):\n    """Резать плёнку по перфорации."""\n'
        '    return strip\n', encoding='utf-8')

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' in names


def test_deleted_file_goes_away(cache_dir, layer):
    """Удалённый файл исчезает и из кеша: отпечаток без него другой."""
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Резать плёнку."""\n    return strip\n', encoding='utf-8')
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').unlink()

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' not in names


def test_write_is_atomic(cache_dir, layer):
    """Файл кеша — только готовый JSON: временных огрызков после записи не лежит."""
    tool_catalog(layer)
    files = _cache_files(cache_dir)
    assert len(files) == 1
    assert {x.name for x in cache_dir.iterdir()} == {files[0].name}   # огрызков не осталось
    json.loads(files[0].read_text(encoding='utf-8'))          # читается целиком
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
    _cache_files(cache_dir)[0].write_text('{"schema": "v1", "records": [', encoding='utf-8')

    records = tool_catalog(layer)
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']
    json.loads(_cache_files(cache_dir)[0].read_text(encoding='utf-8'))


def test_foreign_schema_ignored(cache_dir, layer):
    """Файл другой версии формата не читается — обход, и файл переписан."""
    tool_catalog(layer)
    path = _cache_files(cache_dir)[0]
    payload = json.loads(path.read_text(encoding='utf-8'))
    payload['schema'] = 'v0'
    path.write_text(json.dumps(payload), encoding='utf-8')

    records = tool_catalog(layer)
    assert records
    assert json.loads(path.read_text(encoding='utf-8'))['schema'] == tc.TOOL_CATALOG_CACHE_SCHEMA


def test_switch_off_builds_every_time(cache_dir, layer, monkeypatch):
    """`TOOL_CATALOG_CACHE=0` — никакого кеша: ни файла, ни пощады обходу."""
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or tc._functions(base))

    tool_catalog(layer)
    tool_catalog(layer)
    assert len(calls) == 2
    assert not _cache_files(cache_dir)


def test_under_pytest_home_untouched(layer, monkeypatch):
    """Без явного каталога под pytest кеш не пишется вовсе — домашний диск чист."""
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, raising=False)
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_ENV, raising=False)
    assert tool_catalog(layer)               # опись при этом обычная
    assert tc._cache_path(layer) is None     # писать было некуда — и не писали
