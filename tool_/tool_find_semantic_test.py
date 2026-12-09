"""Тесты смыслового добора `tool_find` с поддельным кодировщиком — без скачивания модели.

Фикстуры — маленькое дерево проекта с двумя namespace: экранная семья (`ui_`) и база
(`db_`). Кодировщик поддельный: векторы по ключевым словам, поэтому тесты проверяют
ранжирование, исключение `shown`, лимит и отрисовку блока без bge-m3 и без сети. Кеш —
файл в `tmp_path`: тесты проверяют, что перекодируются только изменившиеся докстринги.
"""
import textwrap
from pathlib import Path

import pytest

import tool_.tool_find_steps as steps_module
import tool_.tool_find_semantic as sem
from tool_.tool_find_semantic import ToolFindSemanticIndex, tool_find_semantic_block, tool_find_semantic_hits


@pytest.fixture
def tree(tmp_path):
    """Маленькое дерево проекта: два namespace — экран (`ui_`) и база (`db_`)."""
    base = tmp_path / 'proj'
    _write(base / 'ui_/ui_screen.py', '''
        def ui_screen_shot():
            """Снять скриншот окна."""

        def ui_screen_wake():
            """Разбудить экран."""
    ''')
    _write(base / 'db_/db_run.py', '''
        def db_run(sql):
            """Выполнить один запрос.

            Ищут словами: запрос к базе; прогон SQL;
            """
        ''')
    return base


def test_switch_off_gives_no_block(monkeypatch):
    """`TOOL_FIND_SEMANTIC=0` — добор выключен: находок нет, блок пустая строка."""
    monkeypatch.setenv(sem.TOOL_FIND_SEMANTIC_ENV, '0')
    assert tool_find_semantic_hits('скриншот экрана') == []
    assert tool_find_semantic_block('скриншот экрана') == ''


def test_hint_names_the_flag_only_while_enabled(monkeypatch):
    """Подсказка про добор живёт, пока смысл включен; выключенный смысл не рекламируют.
    Ни одна из веток не прогревает модель: подсказка заглядывает только в env."""
    monkeypatch.delenv(sem.TOOL_FIND_SEMANTIC_ENV, raising=False)
    assert sem.tool_find_semantic_hint() == f'  по смыслу — `{sem.TOOL_FIND_SEMANTIC_FLAG}`'
    monkeypatch.setenv(sem.TOOL_FIND_SEMANTIC_ENV, '0')
    assert sem.tool_find_semantic_hint() == ''


def test_hits_ranked_shown_excluded(tree, tmp_path):
    """Находки упорядочены близостью, `shown` не повторяется, косинус не больше 1."""
    index = ToolFindSemanticIndex([tree], encoder=_fake_encoder, cache=tmp_path / 'hits.npz')
    hits = index.hits('скриншот экрана', shown={'ui_screen_shot'}, limit=5)
    names = [hit['name'] for hit in hits]
    assert names == ['ui_screen_wake', 'db_run']
    assert hits[0]['coverage'] == 1.0
    assert hits[1]['coverage'] < hits[0]['coverage']
    assert all(hit['root'] == 'proj' for hit in hits)


def test_hits_limit_and_blank(tree, tmp_path):
    """`limit` обрезает список; пустой запрос — пустые находки."""
    index = ToolFindSemanticIndex([tree], encoder=_fake_encoder, cache=tmp_path / 'limit.npz')
    assert [hit['name'] for hit in index.hits('скриншот экрана', limit=1)] == ['ui_screen_shot']
    assert index.hits('   ') == []
    assert index.hits('') == []


def test_block_renders_header_and_hits(monkeypatch, tree):
    """Блок: шапка «по смыслу:», затем находки — имя, метка корня, косинус, строчка описания."""
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', tree)  # общий слой — это дерево: тест герметичен
    block = tool_find_semantic_block('скриншот экрана', roots=[tree])
    lines = block.split('\n')
    assert lines[0] == '  по смыслу:'
    hit_lines = [line for line in lines if line.startswith('      🔧')]
    assert len(hit_lines) == sem.TOOL_FIND_SEMANTIC_TOP
    assert any('ui_screen_shot' in line for line in hit_lines)
    assert any('[proj]' in line for line in hit_lines)
    assert any('— Снять скриншот окна' in line for line in hit_lines)
    assert any('0.77' in line for line in hit_lines)  # косинус db_run — 0.77, округлённый до сотых
    assert not block.endswith('\n')


def test_cache_reencodes_only_changed_text(tmp_path, tree):
    """Кеш по хэшу текста: перестроение без правок не кодирует ничего; правка одного докстринга — один вектор."""
    cache = tmp_path / 'vec.npz'
    calls: list[str] = []

    def counting(texts):
        calls.extend(texts)
        return _fake_encoder(texts)

    ToolFindSemanticIndex([tree], encoder=counting, cache=cache)
    assert len(calls) == 5  # сводки двух функций + сводка и две фразы «Ищут словами» у db_run
    calls.clear()

    ToolFindSemanticIndex([tree], encoder=counting, cache=cache)
    assert calls == []  # все вектора уже в кеше

    _write(tree / 'ui_/ui_screen.py', '''
        def ui_screen_shot():
            """Захватить окно в файл."""

        def ui_screen_wake():
            """Разбудить экран."""
    ''')
    ToolFindSemanticIndex([tree], encoder=counting, cache=cache)
    assert calls == ['Захватить окно в файл.']  # перекодирована только изменившаяся сводка


def test_cache_merges_across_roots(tmp_path, tree):
    """Кэш общий для корней: после индекса второго корня векторы первого остаются в файле."""
    ToolFindSemanticIndex([tree], encoder=_fake_encoder)
    other = tmp_path / 'other'
    _write(other / 'api_/api_.py', '''
        def api_ping():
            """Ответить на пинг."""
    ''')
    ToolFindSemanticIndex([other], encoder=_fake_encoder)
    np = sem._semantic_np()
    with np.load(sem.TOOL_FIND_SEMANTIC_CACHE) as data:
        keys = {str(key) for key in data['keys']}
    assert len(keys) == 6  # пять юнитов первого корня и один второго пережили пересборку


def test_broken_root_is_skipped(monkeypatch, tmp_path, tree):
    """Корень, чья опись упала, пропускается; остальные корни индексируются как есть."""
    real = sem.tool_catalog

    def flaky(base):
        if base.name == 'broken':
            raise OSError('корень битый')
        return real(base)

    monkeypatch.setattr(sem, 'tool_catalog', flaky)
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', tmp_path / 'no_layer')   # слой пуст: тест о своих корнях
    hits = tool_find_semantic_hits('скриншот экрана', roots=[tree, tmp_path / 'broken'],
                                   limit=2, encoder=_fake_encoder)
    assert [hit['name'] for hit in hits] == ['ui_screen_shot', 'ui_screen_wake']


def test_project_block_splits_own_tree_and_shared_layer(monkeypatch, tmp_path):
    """Проектный блок половинами: свои (до `limit`) первыми, независимо от близости; слой — следом, не больше двух.

    Слойные «скриншот»-саммарейи ближе к запросу, чем свои: в общем списке близостей
    слой занял бы все места блока (замер Acme 07.12.2026 — добор не добавил ни одного
    своего инструмента). Половинки это лечают: свои видны всегда, когда они есть.
    """
    proj = tmp_path / 'proj'
    _write(proj / 'ui_/ui_screen.py', '''
        def ui_monitor_shot():
            """Картинка экрана монитора."""
    ''')
    _write(proj / 'db_/db_run.py', '''
        def db_run(sql):
            """Выполнить запрос."""
    ''')
    layer = tmp_path / 'layer'
    _write(layer / 'stream_/stream_.py', '''
        def stream_window():
            """Скриншот чужого окна."""

        def stream_screen():
            """Экран в потоке трансляции."""

        def stream_monitor():
            """Монитор по сети."""

        def stream_noise():
            """Пустяк не в тему."""
    ''')
    monkeypatch.setattr(sem, 'TOOL_CATALOG_ROOT', layer)   # общий слой — это дерево: тест герметичен
    monkeypatch.setattr(sem, 'TOOL_FIND_SEMANTIC_CACHE', tmp_path / 'halves.npz')
    hits = tool_find_semantic_hits('скриншот экрана', roots=[proj], encoder=_fake_encoder)
    names = [hit['name'] for hit in hits]
    assert names == ['ui_monitor_shot', 'db_run', 'stream_window', 'stream_screen']
    assert [hit['root'] for hit in hits] == ['proj', 'proj', 'layer', 'layer']


def test_str_root_direct_index(tree):
    """Индекс, созданный прямо со строковым корнем: строка нормализуется в путь, метка — имя каталога."""
    index = ToolFindSemanticIndex([str(tree)], encoder=_fake_encoder)
    hits = index.hits('скриншот экрана', limit=2)
    assert [hit['name'] for hit in hits] == ['ui_screen_shot', 'ui_screen_wake']
    assert all(hit['root'] == 'proj' for hit in hits)


def test_vendor_copy_inside_project_is_not_indexed(tmp_path):
    """Вендоренная копия py_modules внутри проекта своих векторов не получает: функция индексируется один раз."""
    root = tmp_path / 'shop'
    _write(root / 'cart_/cart_.py', '''
        def cart_total():
            """Итог корзины."""
    ''')
    _write(root / 'py_modules' / 'tool_' / 'tool_.py', '''
        def tool_helper():
            """Помощник из вендоренной копии."""
    ''')
    index = ToolFindSemanticIndex([str(root)], encoder=_fake_encoder)
    hits = index.hits('итог корзины', limit=10)
    assert [hit['name'] for hit in hits] == ['cart_total']
    assert all(hit['root'] == 'shop' for hit in hits)


def test_empty_index_gives_no_hits(tmp_path):
    """Индекс без корней — пустые находки; блок через общий слой при этом не пуст."""
    index = ToolFindSemanticIndex([], encoder=_fake_encoder, cache=tmp_path / 'empty.npz')
    assert index.hits('что угодно') == []
    assert tool_find_semantic_block('скриншот экрана', roots=[]).startswith('  по смыслу:')


def test_steps_text_has_block_per_step(monkeypatch, tree):
    """Выдача цепочки: под каждым шагом блок «по смыслу:», лексический заголовок цел."""
    monkeypatch.setattr(steps_module, 'tool_find_affinity',
                        lambda roots=None, journal=None: {'pairs': {}})

    def search(text, limit):
        hits = []
        if 'скриншот' in text:
            hits.append(_rec('ui_screen_shot', 'ui_/ui_screen.py'))
        if 'запрос' in text or 'баз' in text:
            hits.append(_rec('db_run', 'db_/db_run.py'))
        return hits

    result = steps_module.tool_find_steps('скриншот экрана; потом запрос к базе',
                                          roots=[tree], search=search)
    text = steps_module.tool_find_steps_text(result, roots=[tree])
    assert 'Цепочка из 2' in text
    assert text.count('по смыслу:') == 2  # блок под каждым шагом
    assert 'ui_screen_shot' in text  # лексический выбор шага остался в заголовке


def test_vendor_copy_is_not_separate_root():
    """Вендоренная копия `py_modules` внутри проекта — не отдельный корень; одиночная — сохраняется."""
    roots = sem._semantic_roots(['/a/proj', '/a/proj/py_modules'])
    assert [base.name for base in roots] == ['proj', sem.TOOL_CATALOG_ROOT.name]
    single = sem._semantic_roots(['/a/py_modules'])
    assert single[0].name == 'py_modules' and sem.TOOL_CATALOG_ROOT.resolve() in single
    assert sem._semantic_roots(None) == [sem.TOOL_CATALOG_ROOT.resolve()]


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch, tmp_path):
    """Добор включён, чужого окружения нет, кодировщик и кеш — тестовые."""
    monkeypatch.delenv(sem.TOOL_FIND_SEMANTIC_ENV, raising=False)
    monkeypatch.delenv('TOOL_FIND_ROOTS', raising=False)  # чужие корни не подмешиваются в добор
    monkeypatch.setattr(sem, '_SEMANTIC_ENCODER', _fake_encoder)
    monkeypatch.setattr(sem, '_SEMANTIC_INDEXES', {})
    monkeypatch.setattr(sem, '_SEMANTIC_WARNED', False)
    monkeypatch.setattr(sem, 'TOOL_FIND_SEMANTIC_CACHE', tmp_path / 'vectors.npz')


def _fake_encoder(texts):
    """Кодировщик по ключевым словам: слова экрана — один вектор, база — другой, остальное — третий."""
    vectors = []
    for text in texts:
        low = text.lower()
        if 'скриншот' in low or 'экран' in low:
            vectors.append([1.0, 0.1, 0.0])
        elif 'запрос' in low or 'sql' in low:
            vectors.append([0.7, 0.7, 0.0])
        else:
            vectors.append([0.0, 1.0, 0.0])
    return vectors


def _write(path: Path, text: str) -> None:
    """Записать файл, создав родителей; отступы трёхстрочника сняты."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')


def _rec(name: str, where: str, weight: float = 5.0) -> dict:
    """Запись находки общего слоя — та форма, что отдаёт `tool_find()`."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'О функции {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight}