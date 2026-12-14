"""Tests of the `PostToolUse` hook on Bash: the show journal → one `systemMessage` to the human.

The hook does not guess by the search output — the search itself writes the journal (`tool_/tool_find_journal.py`), and the hook
reads the journal of its session and shows what it has not shown yet, moving after the show the cursor.
So the records here are put into the journal by hand (one JSON line per show) — the hook is responsible for the look of
the message and for the cursor, not for the shape of the record.

Checked: the new records of this session and only them; shown once and then silence; the header
of the chain and the numbering of the steps; the choice signs (confirmation, change by the reranker, `↺`, "nothing found");
flat search in one line; a saved recipe; the cut of a long recipe and the counter beyond the show;
the color and its switch; broken input and a foreign tool — a silent zero.

Network, models, and the real `tool_find` the tests do not call; the journal and the cursor — under `tmp_path`, the home
directory the tests do not touch at all.
"""
import json
import os
import subprocess
import sys
import time

import pytest

import clacoto.tool_.tool_find_journal as journal
from claude_hook import claude_hook_recipe_show as gate

SESSION = 's-1'          # the default records session: the same as in `CLAUDE_CODE_SESSION_ID`
RECIPES = 'recipes.jsonl'   # the journal name in the tests: the path is set by the fixture below
HOOK = os.path.join(os.path.dirname(os.path.abspath(gate.__file__)), 'claude_hook_recipe_show.py')


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """The journal and cursor directory — under tmp_path, the color is off: the home cache and ANSI pass by."""
    monkeypatch.setattr(gate, 'TOOL_FIND_JOURNAL_DIR', tmp_path)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / RECIPES))
    monkeypatch.setenv(gate.RECIPE_SHOW_COLOR_ENV, '0')     # text without ANSI: the lines are comparable
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', SESSION)


def test_nothing_new_says_nothing_and_writes_no_cursor(tmp_path):
    """Empty journal: not a line outward, not a cursor — the hook stands on every Bash and is silent."""
    assert gate.claude_hook_recipe_show_text({}) == ''
    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0

    assert not (tmp_path / RECIPES).exists()                # the read is enough, the file is not created
    assert not list(tmp_path.glob('cursor-*'))              # the cursor moves only by a show


def test_only_this_session_records_are_shown(tmp_path):
    """Shows the records of its session: foreign records pass by, the cursor of each session is its own."""
    _add(_journal(tmp_path), 'запрос первой сессии', when=1.0)
    _add(_journal(tmp_path), 'запрос второй сессии', when=2.0, session='s-2')

    said = gate.claude_hook_recipe_show_text({'session_id': SESSION})
    other = gate.claude_hook_recipe_show_text({'session_id': 's-2'})

    assert said.splitlines() == ['Recipe: "запрос первой сессии"']
    assert other.splitlines() == ['Recipe: "запрос второй сессии"']


def test_shown_once_then_silence_and_the_cursor_moves(tmp_path, capsys):
    """Shown once: the message outward, the cursor at the time of the last shown, then — silence."""
    path = _journal(tmp_path)
    _add(path, 'первый запрос', when=1.0)
    _add(path, 'второй запрос', when=2.0)

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    said = json.loads(capsys.readouterr().out)
    assert _cursor(tmp_path, SESSION) == 2.0                # the cursor — the time of the last show
    _add(path, 'третий запрос', when=3.0)
    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    rest = json.loads(capsys.readouterr().out)

    assert said['systemMessage'].startswith('\n')           # the beginning — from a new line, without a sign
    assert said['systemMessage'].splitlines()[1:] == ['Recipe: "первый запрос"', '',
                                                     'Recipe: "второй запрос"']
    assert rest['systemMessage'].splitlines()[1:] == ['Recipe: "третий запрос"']
    assert _cursor(tmp_path, SESSION) == 3.0                # the cursor went further after the next show
    assert gate.claude_hook_recipe_show_text({'session_id': SESSION}) == ''   # and there is nothing more


def test_cursor_skips_older_and_survives_garbage(tmp_path):
    """The cursor older than the record — already shown, pass by; garbage in the cursor — like "nothing shown yet"."""
    path = _journal(tmp_path)
    _add(path, 'старый запрос', when=1.0)
    _add(path, 'новый запрос', when=3.0)
    _add(path, 'запрос чужой сессии', when=4.0, session='s-2')
    (tmp_path / f'cursor-{SESSION}').write_text('2.0\n', encoding='utf-8')
    (tmp_path / 'cursor-s-2').write_text('garbage\n', encoding='utf-8')

    mine = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()
    other = gate.claude_hook_recipe_show_text({'session_id': 's-2'}).splitlines()

    assert mine == ['Recipe: "новый запрос"']               # t=1.0 already shown by the cursor
    assert other == ['Recipe: "запрос чужой сессии"']       # the cursor does not read — we show everything


def test_chain_record_shows_header_steps_and_saved_recipe(tmp_path):
    """The chain: the header without a sign, the step number with the text and the choice signs, the line of the saved recipe."""
    _add(_journal(tmp_path), 'проверить выкладку на проде, потом посмотреть ошибки в логах', when=1.0,
         steps=[_step('проверить выкладку на проде', lexical='logs_rollout'),
                _step('посмотреть ошибки в логах', lexical='logs_count', reranker='logs_errors',
                      score=0.88, moved=True),
                _step('написать комментарий в Jira', lexical='jira_api_comment', score=0.05, none=True)],
         saved={'title': 'проверить выкладку и написать в Jira', 'similarity': 0.42})

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "проверить выкладку на проде, потом посмотреть ошибки в логах"',
                     '1. "проверить выкладку на проде" → logs_rollout ✓',
                     '2. "посмотреть ошибки в логах" → logs_count ↺ ✓ → logs_errors ✓ (0.88)',
                     '3. "написать комментарий в Jira" → jira_api_comment ✓ '
                     '→ no suitable tool (0.05)',
                     '📒 saved recipe found: проверить выкладку и написать в Jira (similarity 0.42)']


def test_flat_record_is_one_line_without_header(tmp_path):
    """The flat search: one line "Search: …", without the header and without the step numbering."""
    _add(_journal(tmp_path), 'снять скриншот страницы', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('снять скриншот страницы', lexical='browser_capture_shot',
                      reranker='browser_capture_shot', score=0.95)])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "снять скриншот страницы" → browser_capture_shot ✓ (0.95)']


def test_step_without_any_choice_says_not_found(tmp_path):
    """Neither the lexical nor the reranker choice: the step honest "— nothing found", not a name without letters."""
    _add(_journal(tmp_path), 'непонятный запрос', when=1.0,
         steps=[_step('непонятный запрос'), _step('второй шаг', lexical='db_query')])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "непонятный запрос"', '1. "непонятный запрос" — nothing found',
                     '2. "второй шаг" → db_query ✓']


def test_legacy_record_without_kind_renders_as_chain(tmp_path):
    """The old journal record (without `kind` and without the recipe) — the chain: the hook reads the journal and foreign hands."""
    path = _journal(tmp_path)
    _add(path, 'запрос старой записи', when=1.0, kind=None, steps=[_step('запрос старой записи')])
    _add(path, 'запрос без шагов', when=2.0, steps=[])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "запрос старой записи"', '1. "запрос старой записи" — nothing found',
                     '', 'Recipe: "запрос без шагов"']        # no steps — only the header


def test_long_recipe_is_cut_to_the_line_cap(tmp_path):
    """The recipe longer than `MESSAGE_MAX_LINES` lines is cut: the header, the steps, and "…" in the last place."""
    _add(_journal(tmp_path), 'длинный запрос', when=1.0,
         steps=[_step(f'шаг номер {n}', lexical=f'tool_{n}') for n in range(1, 21)])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert len(lines) == gate.MESSAGE_MAX_LINES
    assert lines[0] == 'Recipe: "длинный запрос"' and lines[1].startswith('1. "шаг номер 1"')
    assert lines[-1] == '…'


def test_more_recipes_than_the_cap_counts_the_rest(tmp_path, capsys):
    """The recipes are more than `RECIPE_SHOW_MAX_RECIPES`: that many are shown, then the counter; the cursor — by the shown."""
    path = _journal(tmp_path)
    for n in range(1, 11):
        _add(path, f'запрос номер {n}', when=float(n))

    blocks = gate.claude_hook_recipe_show_text({'session_id': SESSION}).split('\n\n')

    assert len(blocks) == gate.RECIPE_SHOW_MAX_RECIPES + 1  # the recipes plus the counter
    assert blocks[0] == 'Recipe: "запрос номер 1"' and blocks[-1] == '… 2 more'
    assert _cursor(tmp_path, SESSION) == 0.0                # `_text` — a pure show, the cursor does not move

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    capsys.readouterr()                                     # the show outward, then — only the cursor
    assert _cursor(tmp_path, SESSION) == float(gate.RECIPE_SHOW_MAX_RECIPES)   # beyond the show — they wait
    rest = gate.claude_hook_recipe_show_text({'session_id': SESSION}).split('\n\n')

    assert rest == ['Recipe: "запрос номер 9"', 'Recipe: "запрос номер 10"']


def test_color_is_off_without_ansi_and_on_with_it(tmp_path, monkeypatch):
    """The color: `CLAUDE_RECIPE_SHOW_COLOR=0` — the signs by ordinary characters; otherwise — ANSI by the lines."""
    _add(_journal(tmp_path), 'раскрашенный запрос', when=1.0,
         steps=[_step('шаг подтверждён', lexical='logs_rollout'),
                _step('шаг сменил реранкер', lexical='logs_count', reranker='logs_errors',
                      score=0.88, moved=True)])

    plain = gate.claude_hook_recipe_show_text({'session_id': SESSION})
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV)
    painted = gate.claude_hook_recipe_show_text({'session_id': SESSION})

    assert '\x1b' not in plain and '→ logs_rollout ✓' in plain and '↺ ✓ → logs_errors ✓ (0.88)' in plain
    for mark in (*gate._MARKS, gate._TOOL_OPEN, gate._TOOL_CLOSE, gate._TOOL_REJECTED, gate._TOOL_FINAL):
        assert mark not in painted                       # all the sign marks are painted, none is left
    for color in (gate.RECIPE_SHOW_BLUE, gate.RECIPE_SHOW_ORANGE, gate.RECIPE_SHOW_YELLOW,
                  gate.RECIPE_SHOW_GREEN):
        assert color in painted
    assert f'{gate.RECIPE_SHOW_ORANGE}→{gate.RECIPE_SHOW_BLUE}' in painted       # the arrow is orange
    assert f'{gate.RECIPE_SHOW_YELLOW}✓{gate.RECIPE_SHOW_BLUE}' in painted       # the change — yellow ✓
    assert f'{gate.RECIPE_SHOW_GREEN}logs_errors{gate.RECIPE_SHOW_BLUE}' in painted  # the choice — by green
    assert all(line.endswith(gate.RECIPE_SHOW_RESET) for line in painted.split('\n'))


def test_unreadable_journal_says_nothing_without_crash(tmp_path, monkeypatch, capsys):
    """The journal does not read (the path — a directory): the show is silent, the return code zero, the move does not hold."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path))

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    assert capsys.readouterr().out == ''


def test_malformed_stdin_exits_zero_without_output(tmp_path):
    """The broken stdin — a silent zero: the show hook has no right to make noise and hold the move."""
    for raw in (b'{not json', b'', b'[1,2]', b'\x00\xff'):
        got = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, timeout=30,
                             check=False, env=_hook_env(tmp_path))

        assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''

    assert not (tmp_path / '.cache').exists()             # and there is no cursor: there was no show


def test_other_tool_stays_silent(tmp_path):
    """The foreign tool (not Bash) — there is no gap: the journal does not read, the cursor does not move."""
    _add(_journal(tmp_path), 'запрос поиска', when=1.0)

    got = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Read', 'tool_input': {'file_path': 'README.md'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    cursor = tmp_path / '.cache' / 'claude_recipe_show'

    assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''
    assert not cursor.exists() or not list(cursor.glob('cursor-*'))


def test_end_to_end_subprocess_shows_and_moves_cursor(tmp_path):
    """By a live process with HOME in a temporary house: the journal by the home path, the show outward, the cursor moves."""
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
    assert said.splitlines() == ['', 'Search: "снять скриншот страницы" → browser_capture_shot ✓ (0.95)',
                                 '', 'Recipe: "проверить выкладку, потом написать в Jira"',
                                 '1. "проверить выкладку" → db_query ✓',
                                 '📒 saved recipe found: проверить выкладку (similarity 0.51)']
    assert _cursor(home, SESSION) == 2.0                 # the cursor — by the home path, for the time of the show


# ── the implementation details: below the public ones (code_rules.md, §3) ──

def _journal(tmp_path):
    """The journal file of the tests: the same path as the fixture `_journal_to_tmp` sets."""
    return tmp_path / RECIPES


def _hook_env(tmp_path):
    """The environment of the live process of the hook: the journal and the cursor — by the home path, the color is off.

    `PYTEST_CURRENT_TEST` is removed: under pytest the journal by default does not read, and the live process of the hook —
    is just the ordinary launch outside pytest.
    """
    env = {key: value for key, value in os.environ.items()
           if key not in (journal.TOOL_FIND_JOURNAL_FILE_ENV, 'PYTEST_CURRENT_TEST')}

    return {**env, 'HOME': str(tmp_path), gate.RECIPE_SHOW_COLOR_ENV: '0'}


def _cursor(tmp_path, session):
    """The session cursor as a number in the cursor directory; no file — 0.0 (nothing shown yet)."""
    try:
        return float((tmp_path / f'cursor-{session}').read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        return 0.0


def _add(path, query, kind=journal.TOOL_FIND_JOURNAL_KIND_CHAIN, steps=(), saved=None,
         session=SESSION, when=None):
    """To append a journal record: the steps — the choice dictionaries, the time — by the hours (the order of appending)."""
    record = {'t': time.time() if when is None else when, 'session': session, 'cwd': '/work/project',
              'kind': kind, 'query': query, 'steps': [dict(step) for step in steps],
              'saved_recipe': saved}

    with path.open('a', encoding='utf-8') as out:
        out.write(json.dumps(record, ensure_ascii=False) + '\n')


def _step(text, lexical=None, reranker=None, score=None, none=False, moved=False):
    """The step of the record: six fields of choice; what is not set — empty (the shape of the record is kept by the journal)."""
    return {'text': text, 'lexical': lexical, 'reranker': reranker, 'reranker_score': score,
            'reranker_none': none, 'affinity_moved': moved}