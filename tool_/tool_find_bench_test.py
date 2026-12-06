"""Тесты замера `tool_find`: одна проверка на строку, провал называет запрос (§6.1).

Строки и эталоны живут в `tool_find_bench` данными; замер идёт по живому репозиторию —
ожидаемые ответы настоящие инструменты. Замер строится один раз за процесс (модульная
фикстура): опись корня кэшируется на процесс, а повторять поиск на каждую проверку —
два счёта описи впустую; весь файл укладывается в ~10 с даже без разнесения по воркерам.
"""
import pytest

from tool_.tool_find_bench import BENCH_CHAINS, BENCH_FLAT, tool_find_bench

ALL_ROWS = [(query, want) for query, want in BENCH_FLAT] + list(BENCH_CHAINS)


@pytest.fixture(scope='module')
def bench():
    """Замер один раз за модуль: каждая проверка ниже смотрит уже готовую строку."""
    return tool_find_bench()


@pytest.mark.parametrize('query,expected', ALL_ROWS, ids=[query for query, _ in ALL_ROWS])
def test_bench_row(bench, query, expected):
    """Строка замера верна: №1 (или слабый ответ) для запроса, выбор шагов для цепочки."""
    row = next(one for one in bench if one['query'] == query)
    want = expected if isinstance(expected, str) else list(expected)  # у цепочки эталон — список шагов
    assert row['expected'] == want, f'{query}: эталон в данных сменился'
    assert row['actual'], f'{query}: выдача пуста'
    assert row['ok'], f'{query}: эталон {expected}, факт {row["actual"]}'


def test_bench_covers_all_rows(bench):
    """Замер отдаёт строку на каждый запрос данных: 18 одиночных и 3 цепочки."""
    queries = [row['query'] for row in bench]
    assert queries == [query for query, _ in ALL_ROWS]
    assert all({'query', 'expected', 'actual', 'ok'} <= set(row) for row in bench)