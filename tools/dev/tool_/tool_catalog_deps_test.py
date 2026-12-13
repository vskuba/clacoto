# -*- coding: utf-8 -*-
"""
Зависимости в описи: каких библиотек нет в окружении — поиск помечает находку.

Проверяем обещание из `docs/tool_find.md`: у находки, чей модуль зовёт библиотеку,
которой в этом окружении нет, в выдаче стоит ⚠ с именем библиотеки; у находок
полностью сборных — нет. Ловим и обратную сторону: запасной импорт из `try:` и
местные пакеты пугать не должны.
"""

import textwrap
from pathlib import Path

import pytest

import tool_.tool_catalog as tc
from tool_.tool_catalog import tool_catalog
from tool_.tool_find import tool_find, tool_find_text

NEEDS = '''
    """Страницы pdf — по библиотеке, которой может не быть."""

    import sure_absent_mod_7c2                 # верхняя: на уровне модуля

    def needs_pdf_read(src):
        """Прочитать страницы pdf файла."""
        from sure_absent_pkg_9e1 import Reader # нижняя: ленивая, в теле функции
        return Reader(src)
'''

FINE = '''
    """Системные мелочи — только стандартная библиотека."""

    import sys

    def fine_sys_now():
        """Вернуть номер версии Python."""
        return sys.version
'''

LOCAL = '''
    """Своё, из этого же корня: импорт пакета-пространства."""

    import shop_ns_

    def local_shop_total():
        """Посчитать сумму по чеку."""
        return shop_ns_.total()
'''

GUARDED = '''
    """Запасной ускоритель: без него работаем медленнее, но работаем."""

    try:
        import totally_missing_opt_zz
    except ImportError:
        totally_missing_opt_zz = None

    def guarded_fast(text):
        """Ускоренно разобрать текст, если ускоритель на месте."""
        return text
'''


@pytest.fixture
def layer(tmp_path: Path) -> Path:
    """Слой из четырёх модулей: с промахом, чистый, местный, запасный."""
    for name, source in (('needs_/needs_pdf', NEEDS), ('fine_/fine_sys', FINE),
                         ('local_/local_use', LOCAL), ('guarded_/guarded_opt', GUARDED)):
        folder = tmp_path / name.rsplit('/', 1)[0]
        folder.mkdir(parents=True)
        (folder / (name.rsplit('/', 1)[1] + '.py')).write_text(
            textwrap.dedent(source), encoding='utf-8')

    (tmp_path / 'shop_ns_').mkdir()           # местное пространство имён — «своё»
    return tmp_path


def by_where(records: list) -> dict:
    """Записи модулей слоя по имени модуля: срез живого слоя от чужих корней."""
    return {Path(r['where']).parts[0]: r for r in records if r['kind'] == 'func'
            and Path(r['where']).parts[0] in {'needs_', 'fine_', 'local_', 'guarded_'}}


def test_missing_and_clean(layer):
    """Ленивый импорт с работы, промах на уровне модуля — в `missing`; stdlib — нет."""
    marks = by_where(tool_catalog(layer))

    assert marks['needs_']['missing'] == ('sure_absent_mod_7c2', 'sure_absent_pkg_9e1')
    assert marks['fine_']['missing'] == ()
    assert marks['local_']['missing'] == ()       # имена с `_` на конце — местные
    assert marks['guarded_']['missing'] == ()     # `try:` — запасной, не пугаем


def test_marker_in_find_text(layer):
    """В выдаче поиска ⚠ с именем библиотеки стоит только у проблемной находки."""
    found = [f for f in tool_find('страницы pdf прочитать', roots=[layer], limit=300)
             if f['where'].startswith('needs_')]
    assert found

    text = tool_find_text(found)
    assert '⚠ missing sure_absent_mod_7c2' in text
    assert 'sure_absent_pkg_9e1' in text          # обе названы, не первая же

    clean = tool_find_text([f for f in tool_find('вернуть версию python', roots=[layer],
                                                 limit=300) if f['where'].startswith('fine_')])
    assert '⚠' not in clean


def test_marker_survives_cache_hit(layer, tmp_path, monkeypatch):
    """Попадание в кеш — метка на месте: её ставят заново, окружение кешу не видно."""
    box = tmp_path / 'kesh'
    monkeypatch.setattr(tc, '_cache_path', lambda base: box / f'{base.name}.json')

    first = by_where(tc._catalog(layer))
    second = by_where(tc._catalog(layer))
    assert second['needs_']['missing'] == first['needs_']['missing'] == \
        ('sure_absent_mod_7c2', 'sure_absent_pkg_9e1')


def test_check_glitch_means_present(layer, monkeypatch):
    """Проверка сбилась — считаем, что библиотека есть: зря пугать находку нечем."""
    def _boom(name):
        raise ValueError('finder не в себе')

    monkeypatch.setattr(tc.importlib.util, 'find_spec', _boom)
    marks = by_where(tool_catalog(layer))

    assert marks['needs_']['missing'] == ()
