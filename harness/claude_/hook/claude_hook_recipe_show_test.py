"""Тесты хука `PostToolUse` на Bash: журнал показов → одно `systemMessage` человеку.

Хук не угадывает по выводу поиска — поиск сам пишет журнал (`tool_/tool_find_journal.py`), а хук
читает журнал своей сессии и показывает то, чего ещё не показывал, двигая после показа курсор.
Поэтому записи здесь кладутся в журнал руками (по строке JSON на показ) — хук отвечает за вид
сообщения и за курсор, а не за форму записи.

Проверяется: новые записи этой сессии и только они; показ один раз и потом тишина; заголовок
цепочки и номерация шагов; знаки выбора (подтверждение, смена реранкером, `↺`, «не нашлось»);
плоский поиск одной строкой; сохранённый рецепт; обрезка длинного рецепта и счётчик сверх показа;
цвет и его выключатель; битый ввод и чужой инструмент — молчаливый ноль.

Сети, моделей и реального `tool_find` тесты не зовут; журнал и курсор — под `tmp_path`, домашний
каталог тесты не трогают вовсе.
"""
import json
import os
import subprocess
import sys
import time

import pytest

import tool_.tool_find_journal as journal
from claude_.hook import claude_hook_recipe_show as gate

SESSION = 's-1'          # сессия записей по умолчанию: та же, что и в `CLAUDE_CODE_SESSION_ID`
RECIPES = 'recipes.jsonl'   # имя журнала в тестах: путь задаёт фикстура ниже
HOOK = os.path.join(os.path.dirname(os.path.abspath(gate.__file__)), 'claude_hook_recipe_show.py')


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """Каталог журнала и курсора — под tmp_path, цвет выключен: домашний кэш и ANSI мимо."""
    monkeypatch.setattr(gate, 'TOOL_FIND_JOURNAL_DIR', tmp_path)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / RECIPES))
    monkeypatch.setenv(gate.RECIPE_SHOW_COLOR_ENV, '0')     # текст без ANSI: строки сравнимы
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', SESSION)


def test_nothing_new_says_nothing_and_writes_no_cursor(tmp_path):
    """Пустой журнал: ни строки наружу, ни курсора — хук стоит на каждом Bash и молчит."""
    assert gate.claude_hook_recipe_show_text({}) == ''
    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0

    assert not (tmp_path / RECIPES).exists()                # чтения достаточно, файл не создаётся
    assert not list(tmp_path.glob('cursor-*'))              # курсор двигается только показом


def test_only_this_session_records_are_shown(tmp_path):
    """Показывает записи своей сессии: чужие записи мимо, курсор у каждой сессии свой."""
    _add(_journal(tmp_path), 'запрос первой сессии', when=1.0)
    _add(_journal(tmp_path), 'запрос второй сессии', when=2.0, session='s-2')

    said = gate.claude_hook_recipe_show_text({'session_id': SESSION})
    other = gate.claude_hook_recipe_show_text({'session_id': 's-2'})

    assert said.splitlines() == ['Рецепт: «запрос первой сессии»']
    assert other.splitlines() == ['Рецепт: «запрос второй сессии»']


def test_shown_once_then_silence_and_the_cursor_moves(tmp_path, capsys):
    """Показ один раз: сообщение наружу, курсор на время последнего показанного, дальше — тишина."""
    path = _journal(tmp_path)
    _add(path, 'первый запрос', when=1.0)
    _add(path, 'второй запрос', when=2.0)

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    said = json.loads(capsys.readouterr().out)
    assert _cursor(tmp_path, SESSION) == 2.0                # курсор — время последнего показа
    _add(path, 'третий запрос', when=3.0)
    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    rest = json.loads(capsys.readouterr().out)

    assert said['systemMessage'].startswith('\n')           # начало — с новой строки, без значка
    assert said['systemMessage'].splitlines()[1:] == ['Рецепт: «первый запрос»', '',
                                                     'Рецепт: «второй запрос»']
    assert rest['systemMessage'].splitlines()[1:] == ['Рецепт: «третий запрос»']
    assert _cursor(tmp_path, SESSION) == 3.0                # курсор пошёл дальше за следующим показом
    assert gate.claude_hook_recipe_show_text({'session_id': SESSION}) == ''   # и больше ничего нет


def test_cursor_skips_older_and_survives_garbage(tmp_path):
    """Курсор старше записи — уже показано, мимо; мусор в курсоре — как «ещё ничего не показывали»."""
    path = _journal(tmp_path)
    _add(path, 'старый запрос', when=1.0)
    _add(path, 'новый запрос', when=3.0)
    _add(path, 'запрос чужой сессии', when=4.0, session='s-2')
    (tmp_path / f'cursor-{SESSION}').write_text('2.0\n', encoding='utf-8')
    (tmp_path / 'cursor-s-2').write_text('мусор\n', encoding='utf-8')

    mine = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()
    other = gate.claude_hook_recipe_show_text({'session_id': 's-2'}).splitlines()

    assert mine == ['Рецепт: «новый запрос»']               # t=1.0 уже показан курсором
    assert other == ['Рецепт: «запрос чужой сессии»']       # курсор не читается — показываем всё


def test_chain_record_shows_header_steps_and_saved_recipe(tmp_path):
    """Цепочка: заголовок без значка, номер шага с текстом и знаками выбора, строка сохранённого рецепта."""
    _add(_journal(tmp_path), 'проверить выкладку на проде, потом посмотреть ошибки в логах', when=1.0,
         steps=[_step('проверить выкладку на проде', lexical='logs_rollout'),
                _step('посмотреть ошибки в логах', lexical='logs_count', reranker='logs_errors',
                      score=0.88, moved=True),
                _step('написать комментарий в Jira', lexical='jira_api_comment', score=0.05, none=True)],
         saved={'title': 'проверить выкладку и написать в Jira', 'similarity': 0.42})

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Рецепт: «проверить выкладку на проде, потом посмотреть ошибки в логах»',
                     '1. «проверить выкладку на проде» → logs_rollout ✓',
                     '2. «посмотреть ошибки в логах» → logs_count ↺ ✓ → logs_errors ✓ (0.88)',
                     '3. «написать комментарий в Jira» → jira_api_comment ✓ '
                     '→ нет подходящего инструмента (0.05)',
                     '📒 найден сохранённый рецепт: проверить выкладку и написать в Jira (сходство 0.42)']


def test_flat_record_is_one_line_without_header(tmp_path):
    """Плоский поиск: одна строка «Поиск: …», без заголовка и без нумерации шагов."""
    _add(_journal(tmp_path), 'снять скриншот страницы', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('снять скриншот страницы', lexical='browser_capture_shot',
                      reranker='browser_capture_shot', score=0.95)])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Поиск: «снять скриншот страницы» → browser_capture_shot ✓ (0.95)']


def test_step_without_any_choice_says_not_found(tmp_path):
    """Ни лексики, ни выбора реранкера: шаг честным «— не нашлось», а не именем без букв."""
    _add(_journal(tmp_path), 'непонятный запрос', when=1.0,
         steps=[_step('непонятный запрос'), _step('второй шаг', lexical='db_query')])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Рецепт: «непонятный запрос»', '1. «непонятный запрос» — не нашлось',
                     '2. «второй шаг» → db_query ✓']


def test_legacy_record_without_kind_renders_as_chain(tmp_path):
    """Старая запись журнала (без `kind` и без рецепта) — цепочка: хук читает журнал и чужих рук."""
    path = _journal(tmp_path)
    _add(path, 'запрос старой записи', when=1.0, kind=None, steps=[_step('запрос старой записи')])
    _add(path, 'запрос без шагов', when=2.0, steps=[])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Рецепт: «запрос старой записи»', '1. «запрос старой записи» — не нашлось',
                     '', 'Рецепт: «запрос без шагов»']        # шагов нет — только заголовок


def test_long_recipe_is_cut_to_the_line_cap(tmp_path):
    """Рецепт длиннее `MESSAGE_MAX_LINES` строк обрезается: заголовок, шаги и «…» на последнем месте."""
    _add(_journal(tmp_path), 'длинный запрос', when=1.0,
         steps=[_step(f'шаг номер {n}', lexical=f'tool_{n}') for n in range(1, 21)])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert len(lines) == gate.MESSAGE_MAX_LINES
    assert lines[0] == 'Рецепт: «длинный запрос»' and lines[1].startswith('1. «шаг номер 1»')
    assert lines[-1] == '…'


def test_more_recipes_than_the_cap_counts_the_rest(tmp_path, capsys):
    """Рецептов больше `RECIPE_SHOW_MAX_RECIPES`: показывается столько, дальше счётчик; курсор — по показанному."""
    path = _journal(tmp_path)
    for n in range(1, 11):
        _add(path, f'запрос номер {n}', when=float(n))

    blocks = gate.claude_hook_recipe_show_text({'session_id': SESSION}).split('\n\n')

    assert len(blocks) == gate.RECIPE_SHOW_MAX_RECIPES + 1  # рецепты плюс счётчик
    assert blocks[0] == 'Рецепт: «запрос номер 1»' and blocks[-1] == '… ещё 2'
    assert _cursor(tmp_path, SESSION) == 0.0                # `_text` — чистый показ, курсор не двигает

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    capsys.readouterr()                                     # показ наружу, дальше — только курсор
    assert _cursor(tmp_path, SESSION) == float(gate.RECIPE_SHOW_MAX_RECIPES)   # сверх показа — ждут
    rest = gate.claude_hook_recipe_show_text({'session_id': SESSION}).split('\n\n')

    assert rest == ['Рецепт: «запрос номер 9»', 'Рецепт: «запрос номер 10»']


def test_color_is_off_without_ansi_and_on_with_it(tmp_path, monkeypatch):
    """Цвет: `CLAUDE_RECIPE_SHOW_COLOR=0` — знаки обычными символами; иначе — ANSI по строкам."""
    _add(_journal(tmp_path), 'раскрашенный запрос', when=1.0,
         steps=[_step('шаг подтверждён', lexical='logs_rollout'),
                _step('шаг сменил реранкер', lexical='logs_count', reranker='logs_errors',
                      score=0.88, moved=True)])

    plain = gate.claude_hook_recipe_show_text({'session_id': SESSION})
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV)
    painted = gate.claude_hook_recipe_show_text({'session_id': SESSION})

    assert '\x1b' not in plain and '→ logs_rollout ✓' in plain and '↺ ✓ → logs_errors ✓ (0.88)' in plain
    for mark in (*gate._MARKS, gate._TOOL_OPEN, gate._TOOL_CLOSE, gate._TOOL_REJECTED, gate._TOOL_FINAL):
        assert mark not in painted                       # все метки знаков раскрашены, ни одна не осталась
    for color in (gate.RECIPE_SHOW_BLUE, gate.RECIPE_SHOW_ORANGE, gate.RECIPE_SHOW_YELLOW,
                  gate.RECIPE_SHOW_GREEN):
        assert color in painted
    assert f'{gate.RECIPE_SHOW_ORANGE}→{gate.RECIPE_SHOW_BLUE}' in painted       # стрелка оранжевая
    assert f'{gate.RECIPE_SHOW_YELLOW}✓{gate.RECIPE_SHOW_BLUE}' in painted       # смена — жёлтая ✓
    assert f'{gate.RECIPE_SHOW_GREEN}logs_errors{gate.RECIPE_SHOW_BLUE}' in painted  # выбор — зелёным
    assert all(line.endswith(gate.RECIPE_SHOW_RESET) for line in painted.split('\n'))


def test_unreadable_journal_says_nothing_without_crash(tmp_path, monkeypatch, capsys):
    """Журнал не читается (путь — каталог): показ молчит, код возврата нулевой, ход не держит."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path))

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    assert capsys.readouterr().out == ''


def test_malformed_stdin_exits_zero_without_output(tmp_path):
    """Битой stdin — молчаливый ноль: хук-показ не имеет права шуметь и держать ход."""
    for raw in (b'{not json', b'', b'[1,2]', b'\x00\xff'):
        got = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, timeout=30,
                             check=False, env=_hook_env(tmp_path))

        assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''

    assert not (tmp_path / '.cache').exists()             # и курсора нет: показа не было


def test_other_tool_stays_silent(tmp_path):
    """Чужой инструмент (не Bash) — зазора нет: журнал не читается, курсор не двигается."""
    _add(_journal(tmp_path), 'запрос поиска', when=1.0)

    got = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Read', 'tool_input': {'file_path': 'README.md'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    cursor = tmp_path / '.cache' / 'claude_recipe_show'

    assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''
    assert not cursor.exists() or not list(cursor.glob('cursor-*'))


def test_end_to_end_subprocess_shows_and_moves_cursor(tmp_path):
    """Живым процессом с HOME во временном дому: журнал по домашнему пути, показ наружу, курсор двигается."""
    home = tmp_path / '.cache' / 'claude_recipe_show'
    home.mkdir(parents=True)
    with (home / RECIPES).open('w', encoding='utf-8') as out:
        out.write(json.dumps({'t': 1.0, 'session': SESSION, 'cwd': '/work/project',
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_FLAT, 'query': 'снять скриншот страницы',
                              'steps': [_step('снять скриншот страницы', lexical='browser_capture_shot',
                                              reranker='browser_capture_shot', score=0.95)],
                              'saved_recipe': None}, ensure_ascii=False) + '\n')
        out.write(json.dumps({'t': 2.0, 'session': SESSION, 'cwd': '/work/project',
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                              'query': 'проверить выкладку, потом написать в Jira',
                              'steps': [_step('проверить выкладку', lexical='db_query')],
                              'saved_recipe': {'title': 'проверить выкладку', 'similarity': 0.51}},
                             ensure_ascii=False) + '\n')

    first = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Bash', 'tool_input': {'command': 'bin/project_ai find "…"'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    second = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Bash'}).encode(), capture_output=True, timeout=30,
        check=False, env=_hook_env(tmp_path))
    said = json.loads(first.stdout.decode())['systemMessage']

    assert first.returncode == 0 and second.returncode == 0 and second.stdout == b''
    assert said.splitlines() == ['', 'Поиск: «снять скриншот страницы» → browser_capture_shot ✓ (0.95)',
                                 '', 'Рецепт: «проверить выкладку, потом написать в Jira»',
                                 '1. «проверить выкладку» → db_query ✓',
                                 '📒 найден сохранённый рецепт: проверить выкладку (сходство 0.51)']
    assert _cursor(home, SESSION) == 2.0                 # курсор — по домашнему пути, на время показа


# ── детали реализации: ниже публичных (code_rules.md, §3) ──

def _journal(tmp_path):
    """Файл журнала тестов: тот же путь, что задаёт фикстура `_journal_to_tmp`."""
    return tmp_path / RECIPES


def _hook_env(tmp_path):
    """Окружение живого процесса хука: журнал и курсор — по домашнему пути, цвет выключен.

    `PYTEST_CURRENT_TEST` снят: под pytest журнал по умолчанию не читается, а живой процесс хука —
    как раз обычный запуск вне pytest.
    """
    env = {key: value for key, value in os.environ.items()
           if key not in (journal.TOOL_FIND_JOURNAL_FILE_ENV, 'PYTEST_CURRENT_TEST')}

    return {**env, 'HOME': str(tmp_path), gate.RECIPE_SHOW_COLOR_ENV: '0'}


def _cursor(tmp_path, session):
    """Курсор сессии как число в каталоге курсоров; нет файла — 0.0 (ещё ничего не показывали)."""
    try:
        return float((tmp_path / f'cursor-{session}').read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        return 0.0


def _add(path, query, kind=journal.TOOL_FIND_JOURNAL_KIND_CHAIN, steps=(), saved=None,
         session=SESSION, when=None):
    """Дописать запись журнала: шаги — словари выбора, время — по часам (порядок дописывания)."""
    record = {'t': time.time() if when is None else when, 'session': session, 'cwd': '/work/project',
              'kind': kind, 'query': query, 'steps': [dict(step) for step in steps],
              'saved_recipe': saved}

    with path.open('a', encoding='utf-8') as out:
        out.write(json.dumps(record, ensure_ascii=False) + '\n')


def _step(text, lexical=None, reranker=None, score=None, none=False, moved=False):
    """Шаг записи: шесть полей выбора; что не задано — пусто (форму записи держит журнал)."""
    return {'text': text, 'lexical': lexical, 'reranker': reranker, 'reranker_score': score,
            'reranker_none': none, 'affinity_moved': moved}