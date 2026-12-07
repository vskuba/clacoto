"""Подсказка колонки инструментов: списки по проектам — проект сверху, общий слой ниже."""
from claude_.session import claude_session_switch as switch


def test_tools_tip_lists_project_first_then_shared_layer():
    tools = {'runs': 4, 'finds': 1, 'failed': 0, 'tools': {'web_.web_shot': 3, 'db_.db_query': 1},
             'projects': {'cai': {'db_.db_query': 1}, 'py_modules': {'web_.web_shot': 3}}}
    text = switch._claude_session_switch_tools_block('Эта сессия', tools)
    assert text.index('Проект cai') < text.index('db_.db_query') < text.index('Универсальные — py_modules') \
        < text.index('web_.web_shot')


def test_tools_tip_without_projects_keeps_one_list():
    text = switch._claude_session_switch_tools_block('Эта сессия', {'runs': 1, 'tools': {'a_.a_x': 1}})
    assert '<br>1. a_.a_x — 1' in text and 'Проект' not in text


def strip_ansi(text: str) -> str:
    import re
    return re.sub(r'\x1b\[[0-9;]*m', '', text)


def test_recipes_cell_counts_recipes_not_runs():
    """«℞» — число показанных рецептов; колонка «⚒» от записей-рецептов не меняется."""
    assert switch._claude_session_switch_recipes({'recipes': 3}) == '\x1b[38;5;183m  ℞ 3\x1b[0m'
    assert switch._claude_session_switch_recipes({}) == '\x1b[90m    –\x1b[0m'
    assert switch._claude_session_switch_recipes({'runs': 7}) == '\x1b[90m    –\x1b[0m'  # ⚒-записи — мимо ℞
    assert switch._claude_session_switch_tools({'runs': 7, 'recipes': 3}) == '\x1b[38;5;183m  ⚒ 7\x1b[0m'


def test_recipes_cell_same_grid_as_tools():
    """Обе колонки — ровно 5 видимых клеток при тех же разрядах чисел: сетка не плывёт."""
    for count in (2, 53, 1493, 14930):
        tools = {'runs': count, 'recipes': count}
        for cell in (switch._claude_session_switch_tools(tools), switch._claude_session_switch_recipes(tools)):
            assert len(strip_ansi(cell)) == 5


def test_recipes_cell_digits_like_tools():
    # Формат — как у «⚒»: 4-значное число — значок вплотную, больше — «9k+», сетка 5 клеток.
    for count in (1234, 99999):
        assert strip_ansi(switch._claude_session_switch_recipes({'recipes': count})) \
            == strip_ansi(switch._claude_session_switch_tools({'runs': count})).replace('⚒', '℞')
