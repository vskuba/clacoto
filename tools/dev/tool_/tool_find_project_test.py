"""Тесты базы проектного поиска: делегирование, склейка, откат, заголовок (без сети).

Общий слой подменный: `tool_find` в модуле базы заменяется фикстурой, чтобы опись
четырёхсот файлов не участвовала в проверке склейки — здесь проверяется, что база делает
с её результатом. Живой вызов остаётся там, где база отвечает за формат целиком: заголовок
`Корни поиска:` сверяется с выводом самого `tool_find`.
"""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tool_.tool_find import TOOL_FIND_LIMIT, TOOL_FIND_ROOTS_ENV, tool_find_text
from tool_.tool_find_project import ToolFindProject, tool_find_project_main
import tool_.tool_find_project as base_module
import tool_.tool_find_steps as steps_module
import tool_.tool_usage as usage_module

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path):
    """Проектный корень `proj/src` с namespace-ами `ci_` и `db_` и `bin/cai` рядом."""
    base = tmp_path / 'proj'
    _write(base / 'src/ci_/acme_ci_which.py', '''
        def acme_ci_which(repo):
            """Показать, какой CI собирает этот репозиторий."""
    ''')
    _write(base / 'src/db_/db_query.py', '''
        def db_query(sql):
            """Разовый запрос к базе."""
    ''')
    _write(base / 'bin/cai', '#!/bin/sh\n')
    (base / '.git').mkdir()
    return base / 'src'


def test_base_requires_roots_only_and_names_the_common_entry():
    """Обязательное у наследника одно — `roots()`; имя входа общее для всех проектов."""
    assert ToolFindProject.__abstractmethods__ == frozenset({'roots'})

    with pytest.raises(TypeError):
        ToolFindProject()

    class One(ToolFindProject):
        def roots(self):
            return []

    assert One().entry() == '.clacoto/bin/cct find'


def test_default_runner_is_the_common_entry():
    """Класс, не переопределивший `entry()`, зовёт найденное `.clacoto/bin/cct <module>`."""
    class Plain(ToolFindProject):
        def roots(self):
            return []

    assert Plain()._runner() == '.clacoto/bin/cct'


def test_journal_label_prefers_project_name(monkeypatch):
    """Подпись журнала: `CLACOTO_NAME` важнее имени входа — общий bin не скрывает проект."""
    import tool_.tool_usage as usage
    logged = []
    monkeypatch.setattr(usage, 'tool_usage_log', lambda *a, **k: logged.append(a))
    monkeypatch.setenv('CLACOTO_NAME', 'sferum')
    _Finder([])._log('запрос', [])
    monkeypatch.delenv('CLACOTO_NAME')
    _Finder([])._log('запрос', [])

    assert logged[0][1] == 'sferum'
    assert logged[1][1] == 'proj'          # по-старому: basename от `bin/proj find`


def test_defaults_are_empty_and_limit_is_shared_one():
    """`docs()` и `local()` по умолчанию пусты, `limit` у базы общий с `tool_find`."""
    finder = _Finder([])

    assert finder.docs() == []
    assert finder.local('что угодно', TOOL_FIND_LIMIT) == []
    assert finder.limit == TOOL_FIND_LIMIT


def test_project_roots_go_to_shared_search_as_roots(project, monkeypatch):
    """Свои корни — это `roots` общего `tool_find`, а не отдельный местный ранжировщик."""
    calls = _layer(monkeypatch, [])

    _Finder([project]).search('какой репозиторий')

    assert calls['roots'] == [str(project)]
    assert calls['query'] == 'какой репозиторий'


def test_local_strong_hit_goes_first_shared_order_kept(project, monkeypatch):
    """Сильная своя находка встаёт над общим списком, порядок общего не трогается."""
    shared = [_shared('db_query', 'db_/db_query.py'), _shared('ns_thing', 'ns_/ns_thing.py')]
    _layer(monkeypatch, shared)
    mine = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py')

    hits = _Finder([project], [mine]).search('какой репозиторий')

    assert hits[0] is mine
    assert [hit['name'] for hit in hits[1:]] == ['db_query', 'ns_thing']


def test_local_hit_already_in_shared_output_is_not_repeated(project, monkeypatch):
    """Модуль, который общий слой показал, вторично своим блоком не всплывает."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = _mine('db_query', project / 'db_/db_query.py')

    hits = _Finder([project], [mine]).search('разовый запрос к базе')

    assert [hit['name'] for hit in hits] == ['db_query']


def test_strong_local_hit_lifts_its_module_from_deep_in_shared_list(project, monkeypatch):
    """Дубль своей сильной находки не тонет: запись того же модуля в общем списке встаёт первой."""
    shared = [_shared('ns_a', 'ns_/ns_a.py'), _shared('ns_b', 'ns_/ns_b.py'),
              _shared('db_helper', 'db_/db_query.py'), _shared('db_query_other', 'db_/db_query.py')]
    _layer(monkeypatch, shared)
    mine = _mine('db_query', project / 'db_/db_query.py')

    hits = _Finder([project], [mine]).search('разовый запрос к базе')

    assert [hit['name'] for hit in hits] == ['db_helper', 'ns_a', 'ns_b', 'db_query_other']


def test_lifted_module_keeps_local_score_order_among_local_hits(project, monkeypatch):
    """Поднятая запись встаёт на место своей местной находки, а не после всех своих."""
    shared = [_shared('ns_a', 'ns_/ns_a.py'), _shared('db_helper', 'db_/db_query.py')]
    _layer(monkeypatch, shared)
    best = dict(_mine('db_query', project / 'db_/db_query.py'), score=9.0)
    weaker = dict(_mine('acme_ci_which', project / 'ci_/acme_ci_which.py'), score=3.0)

    hits = _Finder([project], [best, weaker]).search('разовый запрос к базе')

    assert [hit['name'] for hit in hits] == ['db_helper', 'acme_ci_which', 'ns_a']


def test_local_hit_of_shared_module_named_by_dotted_module_is_not_repeated(project, monkeypatch):
    """Своя запись с дот-именем `module` опознаётся как тот же модуль, а не как новая."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = {'name': 'db_query', 'module': 'db_.db_query', 'summary': 'Запрос', 'score': 4.0}

    hits = _Finder([project], [mine]).search('разовый запрос к базе')

    assert [hit['name'] for hit in hits] == ['db_query']


def test_local_hit_of_other_function_in_shared_module_survives(project, monkeypatch):
    """Своя находка про другую функцию того же модуля — это новая находка, не повтор."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = _mine('db_export', project / 'db_/db_query.py')

    hits = _Finder([project], [mine]).search('разовый запрос к базе')

    assert hits[0] is mine


def test_local_hit_below_strong_threshold_stays_out(project, monkeypatch):
    """Слабое совпадение местного индекса поверх общего ответа не ставится: его читают первым."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py', score=1.0)

    hits = _Finder([project], [mine]).search('какой репозиторий')

    assert [hit['name'] for hit in hits] == ['db_query']


def test_local_block_capped_at_prepend(project, monkeypatch):
    """Своих находок над общим списком не больше `prepend`: индекс не заглушает общий ответ."""
    _layer(monkeypatch, [])
    mine = [_mine(f'ci_part{i}', project / f'ci_/ci_part{i}.py') for i in range(5)]

    hits = _Finder([project], mine, prepend=2).search('какой репозиторий')

    assert [hit['name'] for hit in hits] == ['ci_part0', 'ci_part1']


def test_fallback_to_local_index_when_shared_search_raises(project, monkeypatch, capsys):
    """Без общего слоя поиск не обрывается: остаётся местный индекс, и человек warned."""
    def boom(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        raise RuntimeError('нет Clacoto')

    monkeypatch.setattr(base_module, 'tool_find', boom)
    weak = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py', score=0.5)

    hits = _Finder([project], [weak]).search('какой репозиторий')

    assert [hit['name'] for hit in hits] == ['acme_ci_which']  # делить на слабых нечего
    assert 'общий поиск не позвался' in capsys.readouterr().err
    assert 'местный индекс' in _Finder([project], [weak]).show(hits)


def test_show_explains_fallback_even_when_local_index_silent(project, monkeypatch, capsys):
    """Пустая выдача из-за мёртвого общего слоя не выглядит удачным ответом."""
    def boom(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        raise RuntimeError('нет Clacoto')

    monkeypatch.setattr(base_module, 'tool_find', boom)
    finder = _Finder([project])

    text = finder.show(finder.search('какой репозиторий'))

    assert 'общий поиск не позвался' in text
    assert 'искать нечем' in text
    capsys.readouterr()  # причина живёт в выдаче, stderr здесь ни при чём


def test_show_header_is_the_line_the_shared_cli_prints(project):
    """Заголовок `Корни поиска:` — строка самого `tool_find`, второго формата тест не терпит."""
    proc = subprocess.run(
        [sys.executable, '-m', 'tool_.tool_find', '--root', 'src', 'какой репозиторий'],
        # Чистое окружение без PYTEST_CURRENT_TEST — журнал статистики выключаем явно,
        # иначе подпроцесс пишет поиск в настоящий `~/.cache/tool_usage`.
        cwd=project.parent, env={'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1'},
        capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    finder = _Finder([project])
    assert finder.show(finder.search('какой репозиторий')).splitlines()[0] \
        == proc.stdout.splitlines()[0]
    assert '[proj/src]' in proc.stdout.splitlines()[0]


def test_show_holds_shared_hits_as_shared_search_prints_them(project, monkeypatch):
    """Делегированный вывод в строку попадает буквами `tool_find`, а не пересказом."""
    shared = [_shared('db_query', 'db_/db_query.py', weight=6.0)]
    _layer(monkeypatch, shared)
    finder = _Finder([project])

    text = finder.show(finder.search('разовый запрос к базе'))

    assert tool_find_text(shared) in text
    assert 'О функции db_query' in text


def test_cli_passes_words_and_limit_to_shared_search(project, monkeypatch, capsys):
    """`--limit` и слова запроса доходят до общего слоя однократно и без потерь."""
    calls = _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])

    _Finder([project]).main(['разовый', 'запрос', '--limit', '2'])

    out = capsys.readouterr().out
    assert 'db_/db_query.py:db_query' in out
    assert 'Корни поиска:' in out
    assert calls['query'] == 'разовый запрос' and calls['limit'] == 2


def test_cli_flat_skips_semantic_and_hints_on_strong_card(project, monkeypatch, capsys):
    """Уверенная лексика: проектный вход добор не зовёт — вместо блока одна строка подсказки."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _layer(monkeypatch, [_shared(f'db_q{n}', f'db_/db_{n}.py', weight=6.0 - n) for n in range(5)])
    asked = []
    monkeypatch.setattr(base_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    _Finder([project]).main(['разовый', 'запрос'])

    out = capsys.readouterr().out
    assert asked == [] and 'по смыслу — `--sem`' in out


def test_cli_flat_sem_flag_forces_semantic(project, monkeypatch, capsys):
    """`--sem` — явный зов: добор позван и на уверенной лексике, подсказка не печатается."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _layer(monkeypatch, [_shared(f'db_q{n}', f'db_/db_{n}.py', weight=6.0 - n) for n in range(5)])
    asked = []
    monkeypatch.setattr(base_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    _Finder([project]).main(['разовый', 'запрос', '--sem'])

    out = capsys.readouterr().out
    assert len(asked) == 1 and 'по смыслу' not in out


def test_cli_chain_sem_flag_reaches_steps(project, monkeypatch, capsys):
    """`--sem` доходит до шагов цепочки: добор позван на каждый, хотя лексика шагов верна."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    strong = [_shared('db_query', 'db_/db_query.py', weight=6.0)]
    _layer_by(monkeypatch, {'разовый запрос к базе': strong * 3, 'какой CI собирает': strong * 3})
    _offline_affinity(monkeypatch)
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    _Finder([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'какой', 'CI', 'собирает',
                             '--sem'])

    out = capsys.readouterr().out
    assert 'Цепочка из 2 шагов' in out and len(asked) == 2 and 'по смыслу' not in out


def test_cli_without_words_is_usage_with_code_two(capsys):
    """Пустой вызов — подсказка в `stderr` и код 2, а не карта и не молчаливый список."""
    with pytest.raises(SystemExit) as stop:
        _Finder([]).main([])

    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert 'usage: bin/proj find' in err and '--map' in err


def test_cli_map_shows_namespaces_of_project_and_shared_layers(project, monkeypatch, capsys):
    """`--map` — карта тех же корней: namespace-ы проекта и темы, кода общего слоя."""
    chart = {'roots': [{'tag': 'proj/src', 'namespaces': [('db_', 1, 1)]},
                       {'tag': 'clacoto', 'namespaces': [('tool_', 9, 4)]}],
             'namespaces': [('db_', 1, 1)], 'topics': [('tool_find', 'Найти инструмент')]}
    monkeypatch.setattr(base_module, 'tool_find_map', lambda roots=None, warn=True: chart)

    _Finder([project]).main(['--map'])

    out = capsys.readouterr().out
    assert '📦 NAMESPACE' in out and '[proj/src]' in out and '📄 ТЕМЫ' in out


def test_cli_multi_step_answers_chain_with_local_module(project, monkeypatch, capsys):
    """Многошаговый запрос — цепочка: каждый шаг ищется своим запросом, модуль проекта закрывает свой шаг.

    Цепочку база не реализует — она отдаёт её `tool_find_steps`; проверяется склейка:
    запись местного индекса без `kind` входит в шаг, а общий слой шага не утонул в
    словах соседнего."""
    calls = _layer_by(monkeypatch, {'разовый запрос к базе': [_shared('db_query', 'db_/db_query.py')],
                                    'какой CI собирает': []})
    _offline_affinity(monkeypatch)
    mine = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'какой CI' in query else []

    Local([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'какой', 'CI', 'собирает'])

    out = capsys.readouterr().out
    assert calls == ['разовый запрос к базе', 'какой CI собирает']  # не единым запросом
    assert 'Цепочка из 2 шагов' in out and 'Корни поиска:' in out
    assert '→ db_query' in out                            # шаг 1 — общий слой, своим запросом
    assert '→ acme_ci_which' in out                    # шаг 2 — своим модулем, не «не нашлось»
    assert '⚠ слабо' not in out                     # сильная своя находка шага не слабый
    assert '`bin/proj find --flat`' in out           # про плоский список сказано под цепочкой


def test_cli_chain_journals_one_event_per_step(project, monkeypatch, capsys):
    """Цепочка в журнале — по событию на шаг, как у `tool_find_steps`: не весь запрос и не дважды."""
    _layer_by(monkeypatch, {'разовый запрос к базе': [_shared('db_query', 'db_/db_query.py')],
                            'какой CI собирает': []})
    _offline_affinity(monkeypatch)
    events = _journal(monkeypatch)
    mine = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'какой CI' in query else []

    Local([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'какой', 'CI', 'собирает'])
    capsys.readouterr()

    finds = [e for e in events if e['kind'] == 'find']  # блок рецепта пишет свои события — отсеиваем
    assert [e['query'] for e in finds] == ['разовый запрос к базе', 'какой CI собирает']
    assert finds[0]['source'] == 'proj' and finds[0]['hits'] == ['db_.db_query']
    assert finds[1]['hits'] == ['ci_.acme_ci_which']
    assert finds[1]['weak'] is False  # шаг закрыт сильно — журнал не должен врать про слабость


def test_cli_single_step_is_flat_list_to_the_byte(project, monkeypatch, capsys):
    """Одношаговый запрос — выдача и журнал как до цепочек: `main` их не различает."""
    _layer_by(monkeypatch, {'разовый запрос к базе': [_shared('db_query', 'db_/db_query.py')]})
    _offline_affinity(monkeypatch)
    events = _journal(monkeypatch)
    finder = _Finder([project], [_mine('db_query', project / 'db_/db_query.py')])

    finder.main(['разовый', 'запрос', 'к', 'базе'])
    plain = capsys.readouterr().out

    finder.main(['разовый', 'запрос', 'к', 'базе', '--flat'])
    flat = capsys.readouterr().out

    assert plain == flat and 'Цепочка' not in plain
    finds = [e for e in events if e['kind'] == 'find']  # блок рецепта пишет свои события — отсеиваем
    assert [e['query'] for e in finds] == ['разовый запрос к базе'] * 2  # без проб цепочки


def test_cli_flat_flag_keeps_list_for_multi_step_query(project, monkeypatch, capsys):
    """`--flat` на том же запросе — старое поведение: цепочка не строится и не ищется по шагам."""
    calls = _layer_by(monkeypatch, {'разовый запрос к базе потом какой CI собирает':
                                    [_shared('db_query', 'db_/db_query.py')]})
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'какой', 'CI',
                             'собирает', '--flat'])

    out = capsys.readouterr().out
    assert 'Цепочка' not in out and 'Корни поиска:' in out
    assert calls == ['разовый запрос к базе потом какой CI собирает']  # один раз, целиком


def test_cli_chain_step_prefers_project_wrapper(project, monkeypatch, capsys):
    """Шаг выбрал обёрнутую функцию общего слоя — выбирают модуль проекта, адрес — в `wraps:`.

    Обёртка участвует шагом как обычная проектная запись (с `run`); скан импортов
    берётся у `tool_find_wraps` по корням проекта. Функция без обёртки в проекте
    остаётся как есть — перестановки из головы здесь не бывает.
    """
    _write(project / 'logs_/logs_.py', '''
        def logs_count(env):
            """Сколько строк в логах за смену."""
            from opensearch_.opensearch_ import opensearch_count
    ''')
    _layer_by(monkeypatch, {
        'посчитать ошибки в логах': [_shared('opensearch_count', 'opensearch_/opensearch_.py',
                                             weight=5.0),
                                     {**_shared('logs_count', 'logs_/logs_.py', weight=2.0),
                                      'run': 'bin/cai logs_.logs_count'}],
        'найти файлы билда': [_shared('circleci_api_pipelines', 'circleci_/circleci_api.py')]})
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['посчитать', 'ошибки', 'в', 'логах', 'потом', 'найти', 'файлы',
                             'билда'])

    out = capsys.readouterr().out
    assert '→ logs_count' in out                                   # шаг закрыт обёрткой
    assert 'wraps: opensearch_/opensearch_.py:opensearch_count' in out
    assert 'запуск: bin/cai logs_.logs_count' in out              # чем звать, а не только имя
    assert '→ circleci_api_pipelines' in out                      # без обёртки — как было
    assert out.count('wraps:') == 1

    _Finder([project]).main(['посчитать', 'ошибки', 'в', 'логах', 'потом', 'найти', 'файлы',
                             'билда', '--flat'])
    assert 'Цепочка' not in capsys.readouterr().out               # плоский путь обёрток не знает


def test_chain_step_votes_by_weight_not_by_halves(project, monkeypatch, capsys):
    """Кандидаты шага выстроены по весу: своя слабая находка не идёт впереди сильной
    функции общего слоя только потому, что она своя."""
    _layer_by(monkeypatch, {'покажи поды на проде':
                            [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=16.0)],
                            'сверь дашборд': []})
    _offline_affinity(monkeypatch)
    mine = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py', score=2.7)

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'поды' in query else []

    Local([project]).main(['покажи', 'поды', 'на', 'проде', 'потом', 'сверь', 'дашборд'])

    assert '→ logs_rollout' in capsys.readouterr().out  # 16 против 2.7 — слойный сильнее


def test_chain_step_winner_matches_flat_find_when_module_is_lifted(project, monkeypatch, capsys):
    """Те же слова — тот же победитель: что плоский поиск поднял первым (свой модуль,
    который слой показал где-то внизу списка), то берёт и шаг — вопреки весу вершины слоя."""
    _layer_by(monkeypatch, {'разовый запрос к базе':
                            [_shared('ns_heavy', 'ns_/ns_heavy.py', weight=16.0),
                             _shared('db_helper', 'db_/db_query.py', weight=5.0)],
                            'сверь дашборд': []})
    _offline_affinity(monkeypatch)
    mine = _mine('db_query', project / 'db_/db_query.py')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'дашборд' not in query else []

    finder = Local([project])
    assert finder.search('разовый запрос к базе')[0]['name'] == 'db_helper'   # поднятая — первой

    finder.main(['разовый', 'запрос', 'к', 'базе', 'потом', 'сверь', 'дашборд'])

    out = capsys.readouterr().out
    assert '→ db_helper' in out                                    # шаг — тот же победитель
    assert '→ ns_heavy' not in out                                 # решает порядок, не вес


def test_chain_wrapper_surfaces_by_deep_reprobe(project, monkeypatch, capsys):
    """Обёртки нет в коротком списке шага — шаг переспрашивают глубже: её видно в узком
    дозапросе — выбор меняется на обёртку, даже когда в коротком списке не было её слова."""
    _write(project / 'dash_/dash_.py', '''
        def dash_rollout(env):
            """Открыть экран выката."""
            from logs_.logs_rollout import logs_rollout
    ''')
    deep = [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=9.0)] + \
        [_shared(f'aa_{n}', f'aa_/aa_{n}.py', weight=float(9 - n)) for n in range(1, 7)] + \
        [{**_shared('dash_rollout', 'dash_/dash_.py', weight=0.3),
          'run': 'bin/cai dash_.dash_rollout'}]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in deep if query == 'покажи поды на проде'][:limit]

    monkeypatch.setattr(base_module, 'tool_find', fake)
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['покажи', 'поды', 'на', 'проде', 'потом', 'сверь', 'дашборд'])

    out = capsys.readouterr().out
    assert '→ dash_rollout' in out                                  # обёртка нашлась в глубине
    assert 'wraps: logs_/logs_rollout.py:logs_rollout' in out
    assert 'запуск: bin/cai dash_.dash_rollout' in out


def test_chain_wrapper_prefers_name_echo_over_weight(project, monkeypatch, capsys):
    """В глубине два кандидата той же обёртки: берут того, чьё имя повторяет слово
    обёрнутого (`dash_rollout` ← `logs_rollout`), а не просто первого по весу."""
    _write(project / 'dash_/dash_.py', '''
        def dash_rollout(env):
            """Открыть экран выката."""
            from logs_.logs_rollout import logs_rollout

        def dash_status(env):
            """Открыть статус проекта."""
            from logs_.logs_rollout import logs_rollout
    ''')
    deep = [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=9.0)] + \
        [_shared(f'aa_{n}', f'aa_/aa_{n}.py', weight=float(9 - n)) for n in range(1, 7)] + \
        [{**_shared('dash_status', 'dash_/dash_.py', weight=0.4),
          'run': 'bin/cai dash_.dash_status'},
         {**_shared('dash_rollout', 'dash_/dash_.py', weight=0.3),
          'run': 'bin/cai dash_.dash_rollout'}]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in deep if query == 'покажи поды на проде'][:limit]

    monkeypatch.setattr(base_module, 'tool_find', fake)
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['покажи', 'поды', 'на', 'проде', 'потом', 'сверь', 'дашборд'])

    out = capsys.readouterr().out
    assert '→ dash_rollout' in out                                  # имя перекликается — оно и выбор


def test_main_helper_wires_project_entry_in_three_lines(project, monkeypatch, capsys):
    """`tool_find_project_main(класс)` — тот же CLI, что `класс().main()`: проект пишет два слова."""
    calls = _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])

    class AcmeFind(ToolFindProject):
        def roots(self):
            return [project]

        def entry(self):
            return 'bin/cai find'

        def local(self, query, limit):
            return [_mine('acme_ci_which', project / 'ci_/acme_ci_which.py')][:limit]

    tool_find_project_main(AcmeFind, ['какой репозиторий'])

    out = capsys.readouterr().out
    assert 'Корни поиска:' in out and 'acme_ci_which' in out
    assert calls['roots'] == [str(project)]


def test_doc_dirs_reach_shared_search_as_roots(project, tmp_path, monkeypatch):
    """`docs()` — ещё один корень общего слоя: свои темы читаются им, не отдельным сканером."""
    docs = tmp_path / 'proj' / 'docs'
    docs.mkdir(parents=True)
    calls = _layer(monkeypatch, [])

    class WithDocs(_Finder):
        def docs(self):
            return [docs]

    WithDocs([project]).search('какой репозиторий')

    assert calls['roots'] == [str(project), str(docs)]


@pytest.fixture(autouse=True)
def _no_env_roots(monkeypatch):
    """Переменная окружения чужой машины не должна подмешивать свои корни в тесты."""
    monkeypatch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)


@pytest.fixture(autouse=True)
def _no_cwd_project(tmp_path, monkeypatch):
    """Авто-корень смотрит в cwd: тесты не подбирают git toplevel, откуда их запустили."""
    monkeypatch.chdir(tmp_path)


class _Finder(ToolFindProject):
    """Поддельный проект: корни из фикстуры, свои находки — список, положенный тестом.

    Поля базы (`strong`, `prepend`, `limit`) тест меняет именованным аргументом —
    заводить свои подклассы ради каждого порога дороже, чем одна опечатка в setattr.
    """

    def __init__(self, roots, mine=(), **fields):
        self._roots = list(roots)
        self.mine = list(mine)
        for key, value in fields.items():
            setattr(self, key, value)

    def roots(self):
        return self._roots

    def entry(self):
        return 'bin/proj find'

    def local(self, query, limit):
        return self.mine[:limit]


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding='utf-8')


def _shared(name, where, weight=3.0):
    """Находка общего слоя — полная запись, какую выдаёт `tool_find()` (`kind` обязателен)."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'О функции {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight}


def _mine(name, path, score=4.0):
    """Своя находка местного индекса: модуль проекта с его докстрингом, без `kind`."""
    return {'name': name, 'path': str(path), 'summary': 'Что умеет модуль', 'score': score}


def _layer(monkeypatch, hits):
    """Подменный общий слой: отдаёт готовую выдачу и запоминает, что ему передали."""
    calls: dict = {}

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        calls.update(query=query, limit=limit, roots=[str(item) for item in roots or []])
        return [dict(hit) for hit in hits]

    monkeypatch.setattr(base_module, 'tool_find', fake)
    return calls


def _layer_by(monkeypatch, by_query):
    """Подменный общий слой для цепочки: выдача по запросу шага, список запросов — по порядку."""
    calls: list[str] = []

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        calls.append(query)
        return [dict(hit) for hit in by_query.get(query, [])]

    monkeypatch.setattr(base_module, 'tool_find', fake)
    return calls


def _offline_affinity(monkeypatch):
    """Связанность областей — дело `tool_find_steps`, не склейки базы: пустая таблица без скана репозитория."""
    monkeypatch.setattr(steps_module, 'tool_find_affinity',
                        lambda roots=None, journal=None: {'pairs': {}})


def _journal(monkeypatch):
    """Журнал `tool_usage` — список в тесте: чем именно поиск записался (под pytest он молчит)."""
    events: list[dict] = []

    def fake(kind, project, path='', **fields):
        events.append(dict(kind=kind, source=project, **fields))
        return False

    monkeypatch.setattr(usage_module, 'tool_usage_log', fake)
    return events


def test_shadowed_layer_modules_leave_the_answer(monkeypatch):
    """Модуль слоя, который проект заменил своим, из выдачи уходит; остальное — как было."""
    import tool_.tool_find_project as tfp

    hits = [{'where': 'project_/project_db.py', 'name': 'project_db_query', 'summary': 'база'},
            {'where': 'mysql_/mysql_query.py', 'name': 'mysql_query_run', 'summary': 'база'}]
    monkeypatch.setattr(tfp, 'tool_find', lambda query, limit, roots: list(hits))

    class Find(tfp.ToolFindProject):
        def roots(self): return []
        def shadowed(self): return ['project_.project_db']

    mine, shared, failed = Find()._halves('база', 5)
    assert failed is None and mine == []
    assert [hit['where'] for hit in shared] == ['mysql_/mysql_query.py']


def test_shadowed_layer_modules_leave_the_answer_on_floors(monkeypatch):
    """Имя в `shadowed()` этажей не знает: запись `tools/<тема>/…` уходит так же."""
    import tool_.tool_find_project as tfp

    hits = [{'where': 'tools/dev/project_/project_logs.py', 'name': 'project_logs_search', 'summary': 'логи'},
            {'where': 'plugin/dsh_/dsh_wait.py', 'name': 'dsh_wait', 'summary': 'логи'},
            {'where': 'tools/data/mysql_/mysql_query.py', 'name': 'mysql_query_run', 'summary': 'логи'}]
    monkeypatch.setattr(tfp, 'tool_find', lambda query, limit, roots: list(hits))

    class Find(tfp.ToolFindProject):
        def roots(self): return []
        def shadowed(self): return ['project_.project_logs', 'dsh_.dsh_wait']

    _, shared, failed = Find()._halves('логи', 5)
    assert failed is None
    assert [hit['where'] for hit in shared] == ['tools/data/mysql_/mysql_query.py']


def test_show_card_flag_matches_shared_cli(project, monkeypatch):
    """Проектная выдача — тот же закон, что у общего CLI: без флага карточка, с `--all` — список."""
    shared = [_shared(f'db_q{n}', f'db_/db_{n}.py', weight=6.0 - n) for n in range(5)]
    _layer(monkeypatch, shared)
    finder = _Finder([project])

    card = finder.show(finder.search('разовый запрос к базе'), full=False)

    assert 'ещё 2 — `--all`' in card
    for hit in shared[:3]:
        assert f"🔧 {hit['where']}:{hit['name']}" in card
    assert f"🔧 {shared[4]['where']}" not in card

    whole = finder.show(finder.search('разовый запрос к базе'))          # по умолчанию — как было

    assert 'ещё' not in whole
    assert all(f"🔧 {hit['where']}:{hit['name']}" in whole for hit in shared)
    assert tool_find_text(shared) in whole
