"""Tests of the `PostToolUse` hook on Bash: the show journal → one `systemMessage` to the human.

The hook does not guess by the search output — the search itself writes the journal (`tool_/tool_find_journal.py`), and the hook
reads the journal of its session and shows what it has not shown yet, moving after the show the cursor.
So the records here are put into the journal by hand (one JSON line per show) — the hook is responsible for the look of
the message and for the cursor, not for the shape of the record.

Checked: the new records of this session and only them; shown once and then silence; the header
of the chain and the numbering of the steps; the choice signs (confirmation, `↺`, weak `?`, "nothing found", numbered agent choices);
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
from claude_hook.claude_hook import claude_hook_cli

SESSION = 's-1'          # the default records session: the same as in `CLAUDE_CODE_SESSION_ID`
RECIPES = 'recipes.jsonl'   # the journal name in the tests: the path is set by the fixture below
HOOK = os.path.join(os.path.dirname(os.path.abspath(gate.__file__)), 'claude_hook_recipe_show.py')


def test_nothing_new_says_nothing_and_writes_no_cursor(tmp_path):
    """Empty journal: not a line outward, not a cursor — the hook stands on every Bash and is silent."""
    assert _text({}) == ''
    assert gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'}) == {}

    assert not (tmp_path / RECIPES).exists()                # the read is enough, the file is not created
    assert not list(tmp_path.glob('cursor-*'))              # the cursor moves only by a show


def test_paint_parts_uses_the_search_palette_and_color_switch(monkeypatch):
    """The shared painter colours each role with the search line's own palette constants."""
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV, raising=False)
    assert gate.RECIPE_SHOW_PART_COLORS['label'] == gate.RECIPE_SHOW_BLUE
    assert gate.RECIPE_SHOW_PART_COLORS['query'] == gate.RECIPE_SHOW_BLUE
    assert gate.RECIPE_SHOW_PART_COLORS['arrow'] == gate.RECIPE_SHOW_ORANGE
    assert gate.RECIPE_SHOW_PART_COLORS['tool_final'] == gate.RECIPE_SHOW_GREEN
    assert gate.RECIPE_SHOW_PART_COLORS['check_final'] == gate.RECIPE_SHOW_GREEN
    assert gate.RECIPE_SHOW_PART_COLORS['check_weak'] == gate.RECIPE_SHOW_YELLOW
    assert gate.RECIPE_SHOW_PART_COLORS['nothing'] == gate.RECIPE_SHOW_RED
    assert gate.RECIPE_SHOW_PART_COLORS['action'] == gate.RECIPE_SHOW_GREEN
    assert gate.RECIPE_SHOW_PART_COLORS['number'] == gate.RECIPE_SHOW_BLUE
    assert gate.RECIPE_SHOW_PART_COLORS['dim'] == gate.RECIPE_SHOW_DIM
    assert gate.RECIPE_SHOW_PART_COLORS['answer_good'] == gate.RECIPE_SHOW_GREEN
    assert gate.RECIPE_SHOW_PART_COLORS['answer_weak'] == gate.RECIPE_SHOW_YELLOW
    assert gate.RECIPE_SHOW_PART_COLORS['answer_miss'] == gate.RECIPE_SHOW_RED
    assert gate.RECIPE_SHOW_PART_COLORS['command'] == gate.RECIPE_SHOW_BLUE
    line = gate.claude_hook_recipe_show_paint_parts([
        ('label', 'Search: '), ('query', '"q"'), ('plain', ' '), ('arrow', '→'),
        ('plain', ' '), ('tool_final', 'tool'), ('warning', ' ⚠'), ('dim', ' · '),
        ('number', '6'), ('action', 'improve'), ('answer_good', 'yes'),
        ('answer_weak', 'later'), ('answer_miss', 'never'), ('command', 'cct-loop-answer')])
    assert line.startswith(gate.RECIPE_SHOW_BLUE + 'Search: ')
    assert gate.RECIPE_SHOW_ORANGE + '→' in line
    assert gate.RECIPE_SHOW_GREEN + 'tool' in line
    assert gate.RECIPE_SHOW_YELLOW + ' ⚠' in line
    assert gate.RECIPE_SHOW_DIM + ' · ' in line
    assert gate.RECIPE_SHOW_BLUE + '6' in line
    assert gate.RECIPE_SHOW_GREEN + 'improve' in line
    assert gate.RECIPE_SHOW_GREEN + 'yes' in line
    assert gate.RECIPE_SHOW_YELLOW + 'later' in line
    assert gate.RECIPE_SHOW_RED + 'never' in line
    assert gate.RECIPE_SHOW_BLUE + 'cct-loop-answer' in line
    assert line.endswith(gate.RECIPE_SHOW_RESET)
    monkeypatch.setenv(gate.RECIPE_SHOW_COLOR_ENV, '0')
    assert gate.claude_hook_recipe_show_paint_parts([
        ('label', 'a'), ('arrow', '→')]) == 'a→'


def test_only_this_session_records_are_shown(tmp_path):
    """Shows the records of its session: foreign records pass by, the cursor of each session is its own."""
    _add(_journal(tmp_path), 'query of the first session', when=1.0)
    _add(_journal(tmp_path), 'query of the second session', when=2.0, session='s-2')

    said = _text({'session_id': SESSION})
    other = _text({'session_id': 's-2'})

    assert said.splitlines() == ['Recipe: "query of the first session"']
    assert other.splitlines() == ['Recipe: "query of the second session"']


def test_shown_once_then_silence_and_the_cursor_moves(tmp_path):
    """Shown once: the message outward, the cursor at the time of the last shown, then — silence."""
    path = _journal(tmp_path)
    _add(path, 'first query', when=1.0)
    _add(path, 'second query', when=2.0)

    said = gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})
    assert _cursor(tmp_path, SESSION) == 2.0                # the cursor — the time of the last show
    _add(path, 'third query', when=3.0)
    rest = gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['systemMessage'].startswith('\n')           # the beginning — from a new line, without a sign
    assert said['systemMessage'].splitlines()[1:] == ['Recipe: "first query"', '',
                                                     'Recipe: "second query"']
    assert rest['systemMessage'].splitlines()[1:] == ['Recipe: "third query"']
    assert _cursor(tmp_path, SESSION) == 3.0                # the cursor went further after the next show
    assert _text({'session_id': SESSION}) == ''   # and there is nothing more
    assert gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'}) == {}


def test_cursor_skips_older_and_survives_garbage(tmp_path):
    """The cursor older than the record — already shown, pass by; garbage in the cursor — like "nothing shown yet"."""
    path = _journal(tmp_path)
    _add(path, 'old query', when=1.0)
    _add(path, 'new query', when=3.0)
    _add(path, 'query of a foreign session', when=4.0, session='s-2')
    (tmp_path / f'cursor-{SESSION}').write_text('2.0\n', encoding='utf-8')
    (tmp_path / 'cursor-s-2').write_text('garbage\n', encoding='utf-8')

    mine = _text({'session_id': SESSION}).splitlines()
    other = _text({'session_id': 's-2'}).splitlines()

    assert mine == ['Recipe: "new query"']               # t=1.0 already shown by the cursor
    assert other == ['Recipe: "query of a foreign session"']       # the cursor does not read — we show everything


def test_chain_record_shows_header_steps_and_saved_recipe(tmp_path):
    """The chain: the header without a sign, the step number with the text and the choice signs, the line of the saved recipe."""
    _add(_journal(tmp_path), 'check the rollout in prod, then look at errors in the logs', when=1.0,
         steps=[_step('check the rollout in prod', lexical='logs_rollout'),
                _step('look at errors in the logs', lexical='logs_count', moved=True),
                _step('write a comment in Jira', lexical='jira_api_comment', weight=0.05,
                      confidence=5.0, verdict='none')],
         saved={'title': 'check the rollout and write in Jira', 'similarity': 0.42})

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "check the rollout in prod, then look at errors in the logs"',
                     '1. "check the rollout in prod" → logs_rollout ✓',
                     '2. "look at errors in the logs" → logs_count ↺ ✓',
                     '3. "write a comment in Jira" → not found ⚠ (closest: jira_api_comment 5%)',
                     '📒 saved recipe found: check the rollout and write in Jira (similarity 0.42)']


def test_flat_record_is_one_line_without_header(tmp_path):
    """The flat search: one line "Search: …", without the header and without the step numbering."""
    _add(_journal(tmp_path), 'take a page screenshot', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('take a page screenshot', lexical='browser_capture_shot')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "take a page screenshot" → browser_capture_shot ✓']


def test_step_without_any_choice_says_not_found(tmp_path):
    """No lexical choice: the step honestly says "— nothing found", not a name without letters."""
    _add(_journal(tmp_path), 'an unclear query', when=1.0,
         steps=[_step('an unclear query'), _step('second step', lexical='db_query')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "an unclear query"', '1. "an unclear query" — nothing found',
                     '2. "second step" → db_query ✓']


def test_weak_step_shows_question_mark_instead_of_check(tmp_path, monkeypatch):
    """A weak output — the honest miss: the final `?` instead of `✓` — the search showed a candidate but did not
    answer. The record carries no `verdict` — the shape written before verdicts existed: the `weak` flag decides."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    _add(_journal(tmp_path), 'resolve git merge conflict markers',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('resolve git merge conflict markers', lexical='confluence_apm',
                      weight=0.31, confidence=10.0, weak=True)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "resolve git merge conflict markers" → confluence_apm ? (10%)']


def test_weak_chain_step_asks_at_the_end(tmp_path, monkeypatch):
    """A weak step in a chain: the affinity shift keeps its `↺`, the final of the step — `?`."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    _add(_journal(tmp_path), 'parse the logs and file a task', when=1.0,
         steps=[_step('parse the logs', lexical='logs_rollout',
                      weight=0.31, confidence=10.0, moved=True, weak=True)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "parse the logs and file a task"',
                     '1. "parse the logs" → logs_rollout ↺ ? (10%)']


def test_confident_step_shows_check_with_the_confidence_percent(tmp_path):
    """A confident step: the green `✓` and the normalized confidence beside it — the check
    promises with a number, not by look alone."""
    _add(_journal(tmp_path), 'capture a page screenshot',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('capture a page screenshot', lexical='browser_capture_shot',
                      weight=30.0, confidence=100.0, verdict='confident')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "capture a page screenshot" → browser_capture_shot ✓ (100%)']


def test_verdict_none_reads_nothing_found_without_a_check(tmp_path):
    """The verdict `none` — the red "nothing found": no check and no weight; the verdict, not the
    empty fields, is what decides the line shape."""
    _add(_journal(tmp_path), 'zyx wvu query', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('zyx wvu query', verdict='none')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "zyx wvu query" — nothing found']


def test_weak_verdict_asks_even_when_a_tool_was_chosen(tmp_path, monkeypatch):
    """The `weak` verdict turns the final `✓` into `?`: the mark tells the verdict of the finding."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '10.0')
    _add(_journal(tmp_path), 'page screenshot', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('page screenshot', lexical='deposit_page',
                      weight=2.2, confidence=10.0, verdict='weak')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "page screenshot" → deposit_page ? (10%)']


def test_confidence_below_the_floor_says_not_found_with_the_closest(tmp_path):
    """The owner's case: a stored confident verdict below the current confidence floor is
    clamped — the line says "not found ⚠" and names the closest tool only in the parenthetical."""
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('headless chrome screenshot of a page with console errors',
                      lexical='web_drive_eval', weight=24.65, confidence=41.0,
                      verdict='confident')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "headless chrome screenshot of a page with console errors" '
                     '→ not found ⚠ (closest: web_drive_eval 41%)']
    assert lines[0].index('not found') < lines[0].index('closest: web_drive_eval')
    assert '✓' not in lines[0]


def test_confidence_floor_follows_the_setting(tmp_path, monkeypatch):
    """One setting is the source of truth: the same record reads found above the floor, in the
    weak band below it, and not found only when the weak band is closed."""
    _add(_journal(tmp_path), 'capture a page screenshot',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('capture a page screenshot', lexical='browser_capture_shot',
                      weight=30.0, confidence=82.0, verdict='confident')])

    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '80.0')
    assert '→ browser_capture_shot ✓ (82%)' in _text({'session_id': SESSION})

    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '90.0')
    assert '→ browser_capture_shot ? (82%)' in _text({'session_id': SESSION})

    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '0.0')
    assert '→ not found ⚠ (closest: browser_capture_shot 82%)' in _text({'session_id': SESSION})


def test_weak_band_is_optional_and_comes_from_the_setting(tmp_path, monkeypatch):
    """The default 50.0 weak band keeps a confidence below it a miss; setting
    `search.weak_min_percent` lower opens the yellow `?` band without touching the found floor."""
    _add(_journal(tmp_path), 'page screenshot', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('page screenshot', lexical='deposit_page',
                      weight=10.0, confidence=10.0, verdict='weak')])

    assert '→ not found ⚠ (closest: deposit_page 10%)' in _text({'session_id': SESSION})
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    assert '→ deposit_page ? (10%)' in _text({'session_id': SESSION})


def test_legacy_record_without_kind_renders_as_chain(tmp_path):
    """The old journal record (without `kind` and without the recipe) — the chain: the hook reads the journal and foreign hands."""
    path = _journal(tmp_path)
    _add(path, 'query of an old record', when=1.0, kind=None, steps=[_step('query of an old record')])
    _add(path, 'query without steps', when=2.0, steps=[])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "query of an old record"', '1. "query of an old record" — nothing found',
                     '', 'Recipe: "query without steps"']        # no steps — only the header


def test_long_recipe_is_cut_to_the_line_cap(tmp_path):
    """The recipe longer than `MESSAGE_MAX_LINES` lines is cut: the header, the steps, and "…" in the last place."""
    _add(_journal(tmp_path), 'long query', when=1.0,
         steps=[_step(f'step number {n}', lexical=f'tool_{n}') for n in range(1, 21)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert len(lines) == gate.MESSAGE_MAX_LINES
    assert lines[0] == 'Recipe: "long query"' and lines[1].startswith('1. "step number 1"')
    assert lines[-1] == '…'


def test_more_recipes_than_the_cap_counts_the_rest(tmp_path):
    """The recipes are more than `RECIPE_SHOW_MAX_RECIPES`: that many are shown, then the counter; the cursor — by the shown."""
    path = _journal(tmp_path)
    for n in range(1, 11):
        _add(path, f'query number {n}', when=float(n))

    blocks = _text({'session_id': SESSION}).split('\n\n')

    assert len(blocks) == gate.RECIPE_SHOW_MAX_RECIPES + 1  # the recipes plus the counter
    assert blocks[0] == 'Recipe: "query number 1"' and blocks[-1] == '… 2 more'
    assert _cursor(tmp_path, SESSION) == 0.0                # `_text` — a pure show, the cursor does not move

    said = gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})
    assert _cursor(tmp_path, SESSION) == float(gate.RECIPE_SHOW_MAX_RECIPES)   # beyond the show — they wait
    assert said['systemMessage'].split('\n\n')[-1] == '… 2 more'
    rest = _text({'session_id': SESSION}).split('\n\n')

    assert rest == ['Recipe: "query number 9"', 'Recipe: "query number 10"']


def test_color_is_off_without_ansi_and_on_with_it(tmp_path, monkeypatch):
    """The color: `CLAUDE_RECIPE_SHOW_COLOR=0` — the signs by ordinary characters; otherwise — ANSI by the lines."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    _add(_journal(tmp_path), 'colored query', when=1.0,
         steps=[_step('step confirmed', lexical='logs_rollout'),
                _step('step weak', lexical='logs_count', moved=True, weight=0.3,
                      confidence=30.0, weak=True)])

    plain = _text({'session_id': SESSION})
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV)
    painted = _text({'session_id': SESSION})

    assert '\x1b' not in plain and '→ logs_rollout ✓' in plain and '↺ ? (30%)' in plain
    for mark in (*gate._MARKS, gate._TOOL_OPEN, gate._TOOL_CLOSE, gate._TOOL_FINAL):
        assert mark not in painted                       # all the sign marks are painted, none is left
    for color in (gate.RECIPE_SHOW_BLUE, gate.RECIPE_SHOW_ORANGE, gate.RECIPE_SHOW_YELLOW,
                  gate.RECIPE_SHOW_GREEN):
        assert color in painted
    assert f'{gate.RECIPE_SHOW_ORANGE}→{gate.RECIPE_SHOW_BLUE}' in painted       # the arrow is orange
    assert f'{gate.RECIPE_SHOW_YELLOW}?{gate.RECIPE_SHOW_BLUE}' in painted       # the weak mark — yellow
    assert f'{gate.RECIPE_SHOW_GREEN}logs_rollout{gate.RECIPE_SHOW_BLUE}' in painted  # the choice — green
    assert all(line.endswith(gate.RECIPE_SHOW_RESET) for line in painted.split('\n'))


def test_unreadable_journal_says_nothing_without_crash(tmp_path, monkeypatch, capsys):
    """The journal does not read (the path — a directory): the show is silent, the return code zero, the move does not hold."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path))

    assert claude_hook_cli(gate.claude_hook_recipe_show, gate.HOOK,
                           {'session_id': SESSION, 'tool_name': 'Bash'}) == 0
    assert capsys.readouterr().out == ''                    # by contract the call goes through


def test_malformed_stdin_exits_zero_without_output(tmp_path):
    """The broken stdin — a silent zero: the show hook has no right to make noise and hold the move."""
    for raw in (b'{not json', b'', b'[1,2]', b'\x00\xff'):
        got = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, timeout=30,
                             check=False, env=_hook_env(tmp_path))

        assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''

    assert not (tmp_path / '.cache').exists()             # and there is no cursor: there was no show


def test_other_tool_stays_silent(tmp_path):
    """The foreign tool (not Bash) — there is no gap: the journal does not read, the cursor does not move."""
    _add(_journal(tmp_path), 'search query', when=1.0)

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
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_FLAT, 'query': 'take a page screenshot',
                              'steps': [_step('take a page screenshot', lexical='browser_capture_shot')],
                              'saved_recipe': None}, ensure_ascii=False) + '\n')
        out.write(json.dumps({'t': 2.0, 'session': SESSION, 'cwd': '/work/project',
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                              'query': 'check the rollout, then write in Jira',
                              'steps': [_step('check the rollout', lexical='db_query')],
                              'saved_recipe': {'title': 'check the rollout', 'similarity': 0.51}},
                             ensure_ascii=False) + '\n')

    first = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Bash', 'tool_input': {'command': 'bin/project_ai find "…"'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    second = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Bash'}).encode(), capture_output=True, timeout=30,
        check=False, env=_hook_env(tmp_path))
    said = json.loads(first.stdout.decode())['systemMessage']

    assert first.returncode == 0 and second.returncode == 0 and second.stdout == b''
    assert said.splitlines() == ['', 'Search: "take a page screenshot" → browser_capture_shot ✓',
                                 '', 'Recipe: "check the rollout, then write in Jira"',
                                 '1. "check the rollout" → db_query ✓',
                                 '📒 saved recipe found: check the rollout (similarity 0.51)']
    assert _cursor(home, SESSION) == 2.0                 # the cursor — by the home path, for the time of the show


def test_choices_ride_additional_context_inside_hook_specific_output(tmp_path):
    """The owner case at 74.5% is the weak band: numbered choices reach the agent as
    hookSpecificOutput.additionalContext, leave pending state, and the line is neither ✓ nor ⚠."""
    choice = {'name': 'web_drive_eval', 'label': 'web_drive_eval', 'tool': 'web_drive_eval',
              'where': 'web_drive_eval.py', 'summary': 'Drive a browser page.',
              'run': 'cct web_drive_eval'}
    step = _step('headless chrome screenshot of a page with console errors',
                 lexical='web_drive_eval', weight=25.32, confidence=74.5, verdict='confident',
                 choices=[choice], ambiguous=False)
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, steps=[step], search_id='sid-hook')

    said = gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['hookSpecificOutput']['hookEventName'] == 'PostToolUse'
    context = said['hookSpecificOutput']['additionalContext']
    assert context.splitlines()[0].startswith('1. web_drive_eval')
    from clacoto.tool_.tool_find_choices import (TOOL_FIND_CHOICES_INSTRUCTION,
                                                 tool_find_choices_pending_load)
    assert context.splitlines()[-1] == TOOL_FIND_CHOICES_INSTRUCTION
    assert len(context.splitlines()) <= 6                      # compact choice block
    assert '1. web_drive_eval' in said['systemMessage']
    assert '→ web_drive_eval ?' in said['systemMessage']
    assert 'not found' not in said['systemMessage']
    assert '✓' not in said['systemMessage'] and '⚠' not in said['systemMessage']
    pending = tool_find_choices_pending_load(SESSION)
    assert pending and pending['search_id'] == 'sid-hook'
    assert pending['choices'][0]['run'] == 'cct web_drive_eval'


def test_below_the_weak_floor_lists_no_choices_and_names_the_closest(tmp_path):
    """Below 50% the line is not found ⚠ with the closest tool, no numbered choices and no pending state."""
    choice = {'name': 'web_drive_eval', 'label': 'web_drive_eval', 'tool': 'web_drive_eval',
              'where': 'web_drive_eval.py', 'summary': 'Drive a browser page.',
              'run': 'cct web_drive_eval'}
    step = _step('headless chrome screenshot of a page with console errors',
                 lexical='web_drive_eval', weight=20.0, confidence=41.0, verdict='weak',
                 choices=[choice], ambiguous=False)
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, steps=[step], search_id='sid-none')

    said = gate.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['systemMessage'].strip() == ('Search: "headless chrome screenshot of a page with '
                                             'console errors" → not found ⚠ (closest: web_drive_eval 41%)')
    assert 'hookSpecificOutput' not in said
    from clacoto.tool_.tool_find_choices import tool_find_choices_pending_load
    assert tool_find_choices_pending_load(SESSION) is None


# ── the implementation details: below the public ones (code_rules.md, §3) ──


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """The journal and cursor directory — under tmp_path, the color is off: the home cache and ANSI pass by."""
    monkeypatch.setattr(journal, 'TOOL_FIND_JOURNAL_DIR', tmp_path)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / RECIPES))
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.delenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', raising=False)
    monkeypatch.delenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', raising=False)
    monkeypatch.delenv('CLACOTO_SEARCH_AMBIGUOUS_MARGIN', raising=False)
    monkeypatch.delenv('CLACOTO_SEARCH_CHOICES_K', raising=False)
    monkeypatch.setenv(gate.RECIPE_SHOW_COLOR_ENV, '0')     # text without ANSI: the lines are comparable
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', SESSION)


def _journal(tmp_path):
    """The journal file of the tests: the same path as the fixture `_journal_to_tmp` sets."""
    return tmp_path / RECIPES


def _hook_env(tmp_path):
    """The environment of the live process of the hook: the journal and the cursor — by the home path, the color is off.

    `PYTEST_CURRENT_TEST` is removed: under pytest the journal by default does not read, and the live process of the hook —
    is just the ordinary launch outside pytest.
    """
    env = {key: value for key, value in os.environ.items()
           if key not in (journal.TOOL_FIND_JOURNAL_FILE_ENV, 'PYTEST_CURRENT_TEST',
                          'CLACOTO_SEARCH_FOUND_MIN_PERCENT', 'CLACOTO_SEARCH_WEAK_MIN_PERCENT',
                          'CLACOTO_SEARCH_AMBIGUOUS_MARGIN', 'CLACOTO_SEARCH_CHOICES_K')}

    return {**env, 'HOME': str(tmp_path), gate.RECIPE_SHOW_COLOR_ENV: '0',
            'CLACOTO_SETTINGS_FILE': str(tmp_path / 'settings.json')}


def _cursor(tmp_path, session):
    """The session cursor as a number in the cursor directory; no file — 0.0 (nothing shown yet)."""
    try:
        return float((tmp_path / f'cursor-{session}').read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        return 0.0


def _add(path, query, kind=journal.TOOL_FIND_JOURNAL_KIND_CHAIN, steps=(), saved=None,
         session=SESSION, when=None, search_id=None):
    """To append a journal record: the steps — the choice dictionaries, the time — by the hours (the order of appending)."""
    record = {'t': time.time() if when is None else when, 'session': session, 'cwd': '/work/project',
              'kind': kind, 'query': query, 'steps': [dict(step) for step in steps],
              'saved_recipe': saved}
    if search_id is not None:
        record['search_id'] = search_id

    with path.open('a', encoding='utf-8') as out:
        out.write(json.dumps(record, ensure_ascii=False) + '\n')


def _step(text, lexical=None, moved=False, weak=False,
          weight=None, confidence=None, verdict=None, choices=None, ambiguous=False):
    """The step of the record: the fields of choice; what is not set — empty (the shape of the record is kept by the journal).

    `weight` — the raw weight of the top finding (`lexical_score`), `confidence` — its
    normalized percent; not named — the field is not in the record: the shape of the records
    written before confidence existed. `verdict` — its verdict. `choices` — the numbered agent
    choices of a weak or ambiguous step."""
    step = {'text': text, 'lexical': lexical, 'affinity_moved': moved, 'weak': weak}
    if weight is not None:
        step['lexical_score'] = weight
    if confidence is not None:
        step['confidence'] = confidence
    if verdict is not None:
        step['verdict'] = verdict
    if choices is not None:
        step['choices'] = list(choices)
        step['ambiguous'] = bool(ambiguous)
    return step


def _text(data: dict) -> str:
    """The rendered message for these records: the hook's parse + paint, no cursor moved.

    The show entry `claude_hook_recipe_show` is checked separately; the look of the message
    is measured here straight through `_new_records` + `_message_text` + `_paint`.
    """
    shown, total = gate._new_records(data)

    return gate._paint(gate._message_text(shown, total)) if shown else ''

