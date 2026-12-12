"""Колонка инструментов: подсказка со списками по проектам и сама колонка «⚒запуски/поиски»."""
import json
import re

import pytest

from claude_.session import claude_session_switch as switch


@pytest.fixture(autouse=True)
def no_extensions(monkeypatch):
    """Расширений харнеса нет: значки и подсказки колонки «фон» — нейтральные, без чужих моторов."""
    monkeypatch.setattr(switch.claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix='': [])


def _row(**over):
    """Строка сессии с фиксированными значениями для проверки геометрии колонок."""
    row = {'pid': 42, 'sessionId': 's1', 'title': 'Дашборд сессий', 'cwd': '/home/user/clacoto',
           'pane': '', 'host': 'PyCharm', 'job': '', 'visible': True, 'status': 'idle', 'ready': False,
           'agents': [{'motor': 2}], 'question': '', 'goal': {}, 'wakeup': {}, 'shells': [], 'kind': 'idle',
           'tokens_in': 1200, 'tokens_out': 345, 'window_in': 8000, 'window_out': 900, 'window_pct': 42,
           'tools': {'runs': 1522, 'finds': 319}, 'account': ''}
    row.update(over)
    return row


def _orphan(**over):
    """Сирота без владельца экрана: те же клетки, что и у сессии, но пустые."""
    row = {'owner': 's2', 'pid': 43, 'project': 'claude-shell', 'title': 'Фоновый мотор',
           'state': 'скрыта', 'copies': 1, 'agents': []}
    row.update(over)
    return row


def strip_ansi(text: str) -> str:
    """Текст строки без цветов (SGR) и ссылок (OSC 8) — для проверки геометрии сетки."""
    return re.sub(r'\x1b\[[0-9;]*m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)


def test_tools_tip_lists_project_first_then_shared_layer():
    tools = {'runs': 4, 'finds': 1, 'failed': 0, 'tools': {'web_.web_shot': 3, 'db_.db_query': 1},
             'projects': {'cai': {'db_.db_query': 1}, 'clacoto': {'web_.web_shot': 3}}}
    text = switch._claude_session_switch_tools_block('Эта сессия', tools)
    assert text.index('Проект cai') < text.index('db_.db_query') < text.index('Универсальные — Clacoto') \
        < text.index('web_.web_shot')


def test_tools_tip_without_projects_keeps_one_list():
    text = switch._claude_session_switch_tools_block('Эта сессия', {'runs': 1, 'tools': {'a_.a_x': 1}})
    assert '<br>1. a_.a_x — 1' in text and 'Проект' not in text


def test_tools_cell_shows_runs_and_finds():
    """«⚒запуски/поиски»: обе части в одну строку, всё вправо; запуски сиреневые (183),
    поиски приглушённые (103). Ни запусков, ни поисков — серый прочерк, без значка."""
    assert switch._claude_session_switch_tools({'runs': 1522, 'finds': 319}) == \
        '\x1b[38;5;183m⚒1522/\x1b[38;5;103m319\x1b[0m'
    assert switch._claude_session_switch_tools({'runs': 0, 'finds': 5}) == \
        '\x1b[38;5;183m     ⚒0/\x1b[38;5;103m5\x1b[0m'
    assert switch._claude_session_switch_tools({}) == '\x1b[90m        –\x1b[0m'


def test_tools_cell_compresses_long_numbers():
    """Длинные числа сжимаются, как сегодня: запуски от 10000, поиски от 1000 — «9k+»."""
    assert switch._claude_session_switch_tools({'runs': 12345, 'finds': 1234}) == \
        '\x1b[38;5;183m ⚒9k+/\x1b[38;5;103m9k+\x1b[0m'


def test_tools_cell_is_always_nine_cells():
    """Ширина постоянная при любых числах — сетка статусной строки не плывёт."""
    for tools in ({}, {'runs': 7}, {'finds': 319}, {'runs': 9999, 'finds': 999},
                  {'runs': 12345, 'finds': 1234}):
        assert len(strip_ansi(switch._claude_session_switch_tools(tools))) == \
            switch.CLAUDE_SESSION_SWITCH_TOOLS_WIDTH, tools


def test_tools_cell_ignores_recipe_records():
    """Колонка «⚒» от записей-рецептов не меняется (колонку «℞» сняли 2026-12-07)."""
    assert switch._claude_session_switch_tools({'runs': 7, 'recipes': 3}) == \
        '\x1b[38;5;183m     ⚒7/\x1b[38;5;103m0\x1b[0m'
    assert not hasattr(switch, '_claude_session_switch_recipes')


def test_tools_column_cells_and_tip_zones(monkeypatch, tmp_path):
    """Сетка: колонка инструментов — 9 клеток сразу за состоянием; у сироты те же пустые клетки;
    зоны подсказок следуют за колонкой (инструменты 98–107, моторы от 140)."""
    monkeypatch.setattr(switch, 'claude_session_live_list', lambda: [_row()])
    monkeypatch.setattr(switch, 'claude_session_live_orphans', lambda every: [_orphan()])
    monkeypatch.setattr(switch, 'claude_session_restore_snapshot', lambda every: None)
    monkeypatch.setattr(switch, 'claude_session_close_armed', lambda: set())
    monkeypatch.setattr(switch, 'CLAUDE_SESSION_SWITCH_TITLES', str(tmp_path / 'titles.json'))
    lines = [strip_ansi(line) for line in switch.claude_session_switch_table(2).split('\n')]
    row, orphan = lines[0], lines[1]
    after = 13 + switch.CLAUDE_SESSION_SWITCH_NAME   # клетка сразу за пластиной названия (80 клеток)
    assert row[12:after].strip() == 'clacoto: Дашборд сессий'   # префикс — имя папки cwd
    assert row[after + 3:after + 7] == '–   '                      # цели нет — прочерк
    assert row[after + 9:after + 17] == 'ждёт    '                 # состояние, 8 клеток
    assert row[after + 18:after + 27] == '⚒1522/319'               # инструменты, 9 клеток
    assert row[after + 28:after + 40] == '    1k/345  '            # токены сессии
    assert row[after + 41:after + 53] == '    8k/900  '            # окно подписки
    assert row[after + 54:after + 58] == ' 42%'                    # доля окна
    assert row[after + 60] == '2'                                  # значок субагента: нейтральная плашка с номером
    assert orphan[after + 18:after + 27] == ' ' * 9                # сирота: те же 9 пустых клеток
    assert orphan[after + 60] == '–'                               # фоновых работ нет — прочерк
    tips = json.loads((tmp_path / 'titles.json').read_text(encoding='utf-8'))
    tools_tip = next(tip for tip in tips if tip['full'].startswith('<html><b>Эта сессия</b>'))
    assert (tools_tip['from'], tools_tip['to']) == (switch.CLAUDE_SESSION_SWITCH_NAME + 18,
                                                    switch.CLAUDE_SESSION_SWITCH_NAME + 27)
    agent_tip = next(tip for tip in tips if tip['full'].startswith('<html><b>2</b>'))
    assert (agent_tip['from'], agent_tip['to']) == (switch.CLAUDE_SESSION_SWITCH_NAME + 60,
                                                    switch.CLAUDE_SESSION_SWITCH_NAME + 61)


def test_pin_cell_two_wide_takes_the_gap_between_cross_and_radio():
    """« ⚑ » — три клетки между крестиком и радио, по пробелу с боков. Не эмодзи:
    терминал IDE их не рисует."""
    assert strip_ansi(switch._claude_session_switch_pin(False)) == ' ⚑ '
    # Взведённый перенос — на красном фоне, как краснеющий крестик, — значок тот же.
    assert strip_ansi(switch._claude_session_switch_pin(True)) == ' ⚑ '
    assert '\x1b[1;97;41m⚑' in switch._claude_session_switch_pin(True)
    # Цвет — можно ли перенести: голубой — можно, красный — сессия работает.
    assert switch.CLAUDE_SESSION_SWITCH_PIN_OK + '⚑' in switch._claude_session_switch_pin(False)
    assert switch.CLAUDE_SESSION_SWITCH_PIN_NO + '⚑' in switch._claude_session_switch_pin(False, busy=True)
