"""Тесты замера `tool_find`: одна проверка на строку, провал называет запрос (§6.1).

Строки и эталоны живут в `tool_find_bench` данными; замер идёт по живому репозиторию —
ожидаемые ответы настоящие инструменты. Замер строится один раз за процесс (модульная
фикстура): опись корня кэшируется на процесс, а повторять поиск на каждую проверку —
два счёта описи впустую; весь файл укладывается в ~10 с даже без разнесения по воркерам.
Последние тесты — обобщение: чужие строки и чужой поиск прогоняются теми же правилами.
"""
import pytest

from tool_.tool_find_bench import (BENCH_CHAINS, BENCH_FLAT, _bench_row_checks, _bench_row_good,
                                   main, tool_find_bench)

ALL_ROWS = [(query, want) for query, want in BENCH_FLAT] + list(BENCH_CHAINS)


@pytest.fixture(scope='module')
def bench():
    """Замер один раз за модуль: каждая проверка ниже смотрит уже готовую строку."""
    return tool_find_bench()


@pytest.mark.parametrize('query,expected', ALL_ROWS, ids=[query for query, _ in ALL_ROWS])
def test_bench_row(bench, query, expected):
    """Строка замера верна: №1 (или слабый ответ) для запроса, выбор шагов для цепочки."""
    row = next(one for one in bench if one['query'] == query)
    # у цепочки эталон в строке — список шагов, у одиночной (имя или кортеж) — как в данных
    want = list(expected) if 'seen' in row else expected
    assert row['expected'] == want, f'{query}: эталон в данных сменился'
    assert row['actual'], f'{query}: выдача пуста'
    assert row['ok'], f'{query}: эталон {expected}, факт {row["actual"]}'


def test_bench_covers_all_rows(bench):
    """Замер отдаёт строку на каждый запрос данных: 18 одиночных и 3 цепочки."""
    queries = [row['query'] for row in bench]
    assert queries == [query for query, _ in ALL_ROWS]
    assert all({'query', 'expected', 'actual', 'ok', 'weak_path'} <= set(row) for row in bench)


def test_bench_lazy_gate_covers_both_branches():
    """Ленивый порог внутри замера: сильная строка добор не зовёт (`weak_path` ложь),
    слабая — зовёт и остаётся верной на эталоне `weak`: обе ветки под проверкой."""
    rows = tool_find_bench(
        flat=[('сильный', 'good'), ('слабый', 'weak')], chains=[],
        find=lambda query, **_: [_hit('good')] * 3 if query == 'сильный'
        else [_hit('bad', coverage=0.2)])
    strong, weak = rows
    assert strong['ok'] and not strong['weak_path']
    assert weak['ok'] and weak['weak_path']


# ————— обобщение: чужие строки и чужой поиск —————


def _hit(name, coverage=0.9):
    """Находка вида записей поиска: имя да покрытие — остального verdictу не надо."""
    return {'kind': 'func', 'where': f'acme_/{name}.py', 'name': name, 'coverage': coverage}


def test_bench_runs_project_rows_through_project_search():
    """Проектный замер: свои строки и свой поиск — тот же verdict по чужим ответам,
    и свой предикат слабости: у своих находок местного индекса `coverage` нет."""
    answers = {'дашборд': [_hit('dashboard_login')], 'тишина': []}
    rows = tool_find_bench(
        flat=[('дашборд', 'dashboard_login'), ('тишина', 'weak')],
        chains=[('войти, найти транзакцию', ('dashboard_login', 'dashboard_tx_find'))],
        weak=lambda hits: not hits,
        find=lambda query, **_: answers.get(query, []),
        find_steps=lambda query: {'steps': [{'found': [_hit('dashboard_login')]},
                                           {'found': [_hit('dashboard_tx_find')]}]})
    assert [row['ok'] for row in rows] == [True, True, True]
    assert rows[1]['actual'] == []


def test_bench_chain_step_passes_when_expected_visible_in_more():
    """Видимость шага: эталон засчитывается и вторым — pick шага или видимое «ещё»
    (`TOOL_FIND_STEPS_PER_STEP` находок), порядок пиков точности не добавляет."""
    def steps(query, **_):
        return {'steps': [{'found': [_hit('other_first'), _hit('dashboard_login')]},
                          {'found': [_hit('dashboard_tx_find')]}]}

    rows = tool_find_bench(flat=[], find_steps=steps,
                           chains=[('войти, найти транзакцию', ('dashboard_login', 'dashboard_tx_find'))])
    assert rows[0]['ok'] is True
    assert rows[0]['actual'] == ['other_first', 'dashboard_tx_find']
    assert rows[0]['seen'] == [['other_first', 'dashboard_login'], ['dashboard_tx_find']]


def test_bench_chain_fails_when_step_missing():
    """Пропавший шаг невидим и валит строку, даже если каждый показанный шаг верен."""
    def steps(query, **_):
        return {'steps': [{'found': [_hit('dashboard_login')]}]}

    rows = tool_find_bench(flat=[], find_steps=steps,
                           chains=[('войти, найти транзакцию', ('dashboard_login', 'dashboard_tx_find'))])
    assert rows[0]['ok'] is False
    assert rows[0]['actual'] == ['dashboard_login']


def test_bench_chain_without_find_steps_searches_pieces_by_finder():
    """Цепочка без `find_steps`: запрос режется, каждый шаг ищется переданным поиском —
    проекту достаточно назвать `find`, свой ранжировщик цепочки не обязателен."""
    seen = []

    def find(query, limit=None, **_):
        seen.append(query)
        name = {'снять дашик': 'dashboard_shot', 'слить логи': 'logs_rollout'}.get(query)
        return [_hit(name)] if name else []

    rows = tool_find_bench(flat=[], find=find,
                           chains=[('снять дашик, слить логи', ('dashboard_shot', 'logs_rollout'))])
    assert rows[0]['ok'] is True
    assert rows[0]['actual'] == ['dashboard_shot', 'logs_rollout']
    assert 'снять дашик' in seen and 'слить логи' in seen


def test_bench_flat_tuple_accepts_any_of_the_names():
    """Эталон-кортеж: №1 верен любой из допустимых имён — у намерения без единственного
    инструмента (как «хочу залогиниться» в строках замера) №1 любой из набора проходит."""
    rows = tool_find_bench(flat=[('дашборд', ('dashboard_login', 'dashboard_alt'))],
                           find=lambda query, **_: [_hit('dashboard_alt')])
    assert rows[0]['ok'] is True
    assert rows[0]['expected'] == ('dashboard_login', 'dashboard_alt')
    rows = tool_find_bench(flat=[('дашборд', ('dashboard_login', 'dashboard_alt'))],
                           find=lambda query, **_: [_hit('other_name')])
    assert rows[0]['ok'] is False


def test_bench_row_counts_single_and_tuple_expected():
    """Счёт проверок строки: одиночная — одна (в том числе с кортежем эталона), цепочка —
    по шагам; провал одиночной строки — ноль пройденных."""
    assert _bench_row_checks({'expected': 'db_query'}) == 1
    assert _bench_row_checks({'expected': ('a', 'b')}) == 1
    assert _bench_row_checks({'expected': ['a', 'b'], 'seen': [['a'], ['b']]}) == 2
    assert _bench_row_good({'expected': ('a', 'b'), 'actual': ['c'], 'ok': False}) == 0
    assert _bench_row_good({'expected': ['a', 'b'], 'seen': [['a'], ['c']], 'ok': False}) == 1


def test_bench_cli_help_prints_usage(capsys):
    """`--help` печатает справку и выходит с кодом 0: CLI замера — настоящий разбор аргументов."""
    with pytest.raises(SystemExit) as info:
        main(['--help'])
    assert info.value.code == 0
    assert 'usage' in capsys.readouterr().out
