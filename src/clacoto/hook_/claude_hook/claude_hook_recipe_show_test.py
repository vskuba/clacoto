"""Tests of the `PostToolUse` hook on Bash: the show journal → one `systemMessage` to the human.

The hook does not guess by the search output — the search itself writes the journal (`tool_/tool_find_journal.py`), and the hook
reads the journal of its session and shows what it has not shown yet, moving after the show the cursor.
So the records here are put into the journal by hand (one JSON line per show) — the hook is responsible for the look of
the message and for the cursor, not for the shape of the record.

Checked: the new records of this session and only them; shown once and then silence; one `TOOL SEARCH`
block per search step, the FOUND / NOT SURE / NOT FOUND labels, the confidence bar of every row
that carries a weight, the aligned tool name and description, the cut to terminal width,
the blank line between blocks, the saved recipe line, the cut of a long block and the counter
beyond the show; the color, `NO_COLOR`, and the reset of every segment; broken input and a
foreign tool — a silent zero. The agent's numbered choices and instruction are checked to stay
byte-identical while the human hint has no paths and no run commands.

Network, models, and the real `tool_find` the tests do not call; the journal and the cursor — under `tmp_path`, the home
directory the tests do not touch at all.
"""
import json
import os
import re
import subprocess
import sys
import time

import pytest

import clacoto.tool_.tool_find_journal as journal
from clacoto.hook_.claude_hook import claude_hook_recipe_show as hook
from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli
from clacoto.widget_ import widget_terminal as draw

NOW = float(int(time.time()))   # the records are fresh: the hook reads one hour back
SESSION = 's-1'          # the default records session: the same as in `CLAUDE_CODE_SESSION_ID`
RECIPES = 'recipes.jsonl'   # the journal name in the tests: the path is set by the fixture below
HOOK = os.path.join(os.path.dirname(os.path.abspath(hook.__file__)), 'claude_hook_recipe_show.py')


def test_nothing_new_says_nothing_and_writes_no_cursor(tmp_path):
    """Empty journal: not a line outward, not a cursor — the hook stands on every Bash and is silent."""
    assert _text({}) == ''
    assert hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'}) == {}

    assert not (tmp_path / RECIPES).exists()                # the read is enough, the file is not created
    assert not list(tmp_path.glob('cursor-*'))              # the cursor moves only by a show


def test_only_this_session_records_are_shown(tmp_path):
    """Shows the records of its session: foreign records pass by, the cursor of each session is its own."""
    _add(_journal(tmp_path), 'query of the first session', when=NOW + 1.0)
    _add(_journal(tmp_path), 'query of the second session', when=NOW + 2.0, session='s-2')

    said = _text({'session_id': SESSION})
    other = _text({'session_id': 's-2'})

    assert said.splitlines() == ['TOOL SEARCH  [NOT FOUND]  "query of the first session"']
    assert other.splitlines() == ['TOOL SEARCH  [NOT FOUND]  "query of the second session"']


def test_shown_once_then_silence_and_the_cursor_moves(tmp_path):
    """Shown once: the message outward, the cursor at the time of the last shown, then — silence."""
    path = _journal(tmp_path)
    _add(path, 'first query', when=NOW + 1.0)
    _add(path, 'second query', when=NOW + 2.0)

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})
    assert _cursor(tmp_path, SESSION) == NOW + 2.0                # the cursor — the time of the last show
    _add(path, 'third query', when=NOW + 3.0)
    rest = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['systemMessage'].startswith('\n')           # the beginning — from a new line, without a sign
    assert said['systemMessage'].splitlines()[1:] == [
        'TOOL SEARCH  [NOT FOUND]  "first query"', '',
        'TOOL SEARCH  [NOT FOUND]  "second query"']
    assert rest['systemMessage'].splitlines()[1:] == ['TOOL SEARCH  [NOT FOUND]  "third query"']
    assert _cursor(tmp_path, SESSION) == NOW + 3.0                # the cursor went further after the next show
    assert _text({'session_id': SESSION}) == ''   # and there is nothing more
    assert hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'}) == {}


def test_cursor_skips_older_and_survives_garbage(tmp_path):
    """The cursor older than the record — already shown, pass by; garbage in the cursor — like "nothing shown yet"."""
    path = _journal(tmp_path)
    _add(path, 'old query', when=NOW + 1.0)
    _add(path, 'new query', when=NOW + 3.0)
    _add(path, 'query of a foreign session', when=NOW + 4.0, session='s-2')
    (tmp_path / f'cursor-{SESSION}').write_text(f'{NOW + 2.0}\n', encoding='utf-8')
    (tmp_path / 'cursor-s-2').write_text('garbage\n', encoding='utf-8')

    mine = _text({'session_id': SESSION}).splitlines()
    other = _text({'session_id': 's-2'}).splitlines()

    assert mine == ['TOOL SEARCH  [NOT FOUND]  "new query"']               # t=1.0 already shown by the cursor
    assert other == ['TOOL SEARCH  [NOT FOUND]  "query of a foreign session"']       # the cursor does not read — we show everything


def test_hint_blocks_follow_the_approved_design(tmp_path):
    """Each search is one block: dim `TOOL SEARCH`, the label, the phrase, and aligned rows with bars."""
    query_weak = 'session retrospective collect failures and lessons'
    choices = [
        _choice_row('toy_board_retro', 'One retrospective report over the cards', 12.3, 55.0),
        _choice_row('tool_stats_tokens_collect', 'Count transcript tokens per session', 8.9, 40.0),
    ]
    _add(_journal(tmp_path), query_weak, kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step(query_weak, lexical='toy_board_retro', weight=12.3, confidence=55.0,
                      verdict='weak', choices=choices, shown=choices)])
    found = [_choice_row('web_shot', 'A web page screenshot with headless Chrome', 18.4, 92.0)]
    _add(_journal(tmp_path), 'take a screenshot of a page',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 2.0,
         steps=[_step('take a screenshot of a page', lexical='web_shot', weight=18.4,
                      confidence=92.0, verdict='confident', shown=found)])
    _add(_journal(tmp_path), 'no such tool', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 3.0,
         steps=[_step('no such tool', lexical='other_tool', weight=1.0, confidence=10.0,
                      verdict='none')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT SURE]  "session retrospective collect failures and lessons"',
        '  ◼◼◼◼◼◼◻◻◻◻  55%  toy_board_retro            One retrospective report over the cards',
        '  ◼◼◼◼◻◻◻◻◻◻  40%  tool_stats_tokens_collect  Count transcript tokens per session',
        '',
        'TOOL SEARCH  [FOUND]  "take a screenshot of a page"',
        '  ◼◼◼◼◼◼◼◼◼◻  92%  web_shot  A web page screenshot with headless Chrome',
        '',
        'TOOL SEARCH  [NOT FOUND]  "no such tool"',
    ]


def test_chain_record_shows_one_block_per_step_and_the_saved_recipe(tmp_path):
    """The chain: one block per step with the dim step marker, then the saved recipe line."""
    _add(_journal(tmp_path), 'check the rollout in prod, then look at errors in the logs', when=NOW + 1.0,
         steps=[_step('check the rollout in prod', lexical='logs_rollout'),
                _step('look at errors in the logs', lexical='logs_count', moved=True),
                _step('write a comment in Jira', lexical='jira_api_comment', weight=0.05,
                      confidence=5.0, verdict='none')],
         saved={'title': 'check the rollout and write in Jira', 'similarity': 0.42})

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['TOOL SEARCH  step 1/3  [FOUND]  "check the rollout in prod"',
                     '  logs_rollout',
                     '',
                     'TOOL SEARCH  step 2/3  [FOUND]  "look at errors in the logs"',
                     '  logs_count',
                     '',
                     'TOOL SEARCH  step 3/3  [NOT FOUND]  "write a comment in Jira"',
                     '📒 saved recipe found: check the rollout and write in Jira (similarity 0.42)']


def test_flat_record_is_one_block_without_step_numbering(tmp_path):
    """The flat search: one block, the query as the phrase, the top tool as a row — no step marker."""
    _add(_journal(tmp_path), 'take a page screenshot',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('take a page screenshot', lexical='browser_capture_shot')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [FOUND]  "take a page screenshot"',
        '  browser_capture_shot']


def test_step_without_any_choice_is_not_found_without_rows(tmp_path):
    """No lexical choice: the step is NOT FOUND and has no rows under it."""
    _add(_journal(tmp_path), 'an unclear query', when=NOW + 1.0,
         steps=[_step('an unclear query'), _step('second step', lexical='db_query')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  step 1/2  [NOT FOUND]  "an unclear query"',
        '',
        'TOOL SEARCH  step 2/2  [FOUND]  "second step"',
        '  db_query']


def test_a_step_the_agent_does_itself_is_not_shown(tmp_path):
    """A step marked `agent:` was never searched: the one search left looks like a search of one query."""
    _add(_journal(tmp_path), 'edit the report, then send it', when=NOW + 1.0,
         steps=[{**_step('edit the report'), 'verdict': 'agent', 'agent': True},
                _step('send it', lexical='slack_send')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [FOUND]  "send it"',
        '  slack_send']


def test_only_the_searched_steps_are_counted(tmp_path):
    """Two searches around a step of the agent are step 1/2 and step 2/2."""
    _add(_journal(tmp_path), 'find it, edit it, send it', when=NOW + 1.0,
         steps=[_step('find it'), {**_step('edit it'), 'verdict': 'agent', 'agent': True},
                _step('send it', lexical='slack_send')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  step 1/2  [NOT FOUND]  "find it"',
        '',
        'TOOL SEARCH  step 2/2  [FOUND]  "send it"',
        '  slack_send']


def test_a_chain_of_agent_steps_alone_prints_nothing(tmp_path):
    """Nobody searched anything: no block at all."""
    _add(_journal(tmp_path), 'edit it, then read it', when=NOW + 1.0,
         steps=[{**_step(one), 'verdict': 'agent', 'agent': True} for one in ('edit it', 'read it')])

    assert not _text({'session_id': SESSION}).strip()


def test_weak_step_gets_the_not_sure_label_and_its_percent(tmp_path, monkeypatch):
    """A weak output — the honest miss: NOT SURE, a yellow bar and the row's own percent."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    _add(_journal(tmp_path), 'resolve git merge conflict markers',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('resolve git merge conflict markers', lexical='confluence_apm',
                      weight=0.31, confidence=10.0, weak=True)])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT SURE]  "resolve git merge conflict markers"',
        '  ◼◻◻◻◻◻◻◻◻◻  10%  confluence_apm']


def test_weak_chain_step_asks_with_its_bar(tmp_path, monkeypatch):
    """A weak step in a chain: its own block and its own percent."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    _add(_journal(tmp_path), 'parse the logs and file a task', when=NOW + 1.0,
         steps=[_step('parse the logs', lexical='logs_rollout',
                      weight=0.31, confidence=10.0, moved=True, weak=True)])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  step 1/1  [NOT SURE]  "parse the logs"',
        '  ◼◻◻◻◻◻◻◻◻◻  10%  logs_rollout']


def test_confident_step_shows_found_with_the_full_bar(tmp_path):
    """A confident step: FOUND and the row's 100% bar."""
    _add(_journal(tmp_path), 'capture a page screenshot',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('capture a page screenshot', lexical='browser_capture_shot',
                      weight=30.0, confidence=100.0, verdict='confident')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [FOUND]  "capture a page screenshot"',
        '  ◼◼◼◼◼◼◼◼◼◼  100%  browser_capture_shot']


def test_verdict_none_reads_not_found_without_rows(tmp_path):
    """The verdict `none` — NOT FOUND with no rows, even when an old record kept a lexical name."""
    _add(_journal(tmp_path), 'zyx wvu query', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('zyx wvu query', verdict='none')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT FOUND]  "zyx wvu query"']


def test_weak_verdict_asks_even_when_a_tool_was_chosen(tmp_path, monkeypatch):
    """The `weak` verdict is NOT SURE and shows the candidate row with its percent."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '10.0')
    _add(_journal(tmp_path), 'page screenshot', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('page screenshot', lexical='deposit_page',
                      weight=2.2, confidence=10.0, verdict='weak')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT SURE]  "page screenshot"',
        '  ◼◻◻◻◻◻◻◻◻◻  10%  deposit_page']


def test_confidence_below_the_floor_is_not_found_without_rows(tmp_path):
    """The owner's case: a stored confident verdict below the current confidence floor is
    clamped — NOT FOUND and no candidate rows, so the miss stays measurable."""
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('headless chrome screenshot of a page with console errors',
                      lexical='web_drive_eval', weight=24.65, confidence=41.0,
                      verdict='confident')])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['TOOL SEARCH  [NOT FOUND]  '
                     '"headless chrome screenshot of a page with console errors"']
    assert 'web_drive_eval' not in lines[0]
    assert '✓' not in lines[0] and '⚠' not in lines[0]


def test_confidence_floor_follows_the_setting(tmp_path, monkeypatch):
    """One setting is the source of truth: the same record reads FOUND above the floor, NOT SURE
    in the weak band, and NOT FOUND only when the weak band is closed."""
    _add(_journal(tmp_path), 'capture a page screenshot',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('capture a page screenshot', lexical='browser_capture_shot',
                      weight=30.0, confidence=82.0, verdict='confident')])

    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '80.0')
    assert 'TOOL SEARCH  [FOUND]  "capture a page screenshot"' in _text({'session_id': SESSION})
    assert '  ◼◼◼◼◼◼◼◼◻◻  82%  browser_capture_shot' in _text({'session_id': SESSION})

    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '90.0')
    assert 'TOOL SEARCH  [NOT SURE]  "capture a page screenshot"' in _text({'session_id': SESSION})

    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '0.0')
    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT FOUND]  "capture a page screenshot"']


def test_weak_band_is_optional_and_comes_from_the_setting(tmp_path, monkeypatch):
    """The default 50.0 weak band keeps a confidence below it a miss; setting
    `search.weak_min_percent` lower opens NOT SURE without touching the found floor."""
    _add(_journal(tmp_path), 'page screenshot', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('page screenshot', lexical='deposit_page',
                      weight=10.0, confidence=10.0, verdict='weak')])

    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT FOUND]  "page screenshot"']
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    assert _text({'session_id': SESSION}).splitlines() == [
        'TOOL SEARCH  [NOT SURE]  "page screenshot"',
        '  ◼◻◻◻◻◻◻◻◻◻  10%  deposit_page']


def test_legacy_record_without_kind_renders_as_chain(tmp_path):
    """The old journal record (without `kind` and without the recipe) — the chain: one block per step; no steps — only the header."""
    path = _journal(tmp_path)
    _add(path, 'query of an old record', when=NOW + 1.0, kind=None, steps=[_step('query of an old record')])
    _add(path, 'query without steps', when=NOW + 2.0, steps=[])

    lines = _text({'session_id': SESSION}).splitlines()

    assert lines == ['TOOL SEARCH  step 1/1  [NOT FOUND]  "query of an old record"',
                     '',
                     'TOOL SEARCH  [NOT FOUND]  "query without steps"']


def test_long_recipe_shows_every_step_block(tmp_path):
    """Every step gets its block, separated by an empty line; the record itself is not cut."""
    _add(_journal(tmp_path), 'long query', when=NOW + 1.0,
         steps=[_step(f'step number {n}', lexical=f'tool_{n}') for n in range(1, 21)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert len([line for line in lines if line.startswith('TOOL SEARCH')]) == 20
    assert lines[0] == 'TOOL SEARCH  step 1/20  [FOUND]  "step number 1"'
    assert lines[1] == '  tool_1'
    assert lines[-2:] == ['TOOL SEARCH  step 20/20  [FOUND]  "step number 20"',
                          '  tool_20']


def test_a_block_with_many_rows_is_cut_to_the_line_cap(tmp_path):
    """One block keeps `MESSAGE_MAX_LINES`: too many rows end with "…"."""
    choices = [_choice_row(f'tool_{n}', f'Description {n}.', 10.0, 60.0) for n in range(1, 21)]
    _add(_journal(tmp_path), 'many rows', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('many rows', lexical='tool_1', weight=10.0, confidence=60.0,
                      verdict='weak', choices=choices, shown=choices)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert len(lines) == hook.MESSAGE_MAX_LINES
    assert lines[-1] == '…'


def test_more_recipes_than_the_cap_counts_the_rest(tmp_path):
    """The recipes are more than `RECIPE_SHOW_MAX_RECIPES`: that many are shown, then the counter; the cursor — by the shown."""
    path = _journal(tmp_path)
    for n in range(1, 11):
        _add(path, f'query number {n}', when=NOW + n)

    blocks = _text({'session_id': SESSION}).split('\n\n')

    assert len(blocks) == hook.RECIPE_SHOW_MAX_RECIPES + 1  # the recipes plus the counter
    assert blocks[0] == 'TOOL SEARCH  [NOT FOUND]  "query number 1"' and blocks[-1] == '… 2 more'
    assert _cursor(tmp_path, SESSION) == 0.0                # `_text` — a pure show, the cursor does not move

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})
    assert _cursor(tmp_path, SESSION) == NOW + hook.RECIPE_SHOW_MAX_RECIPES   # beyond the show — they wait
    assert said['systemMessage'].split('\n\n')[-1] == '… 2 more'
    rest = _text({'session_id': SESSION}).split('\n\n')

    assert rest == ['TOOL SEARCH  [NOT FOUND]  "query number 9"',
                    'TOOL SEARCH  [NOT FOUND]  "query number 10"']


def test_color_is_off_without_ansi_and_on_with_it(tmp_path, monkeypatch):
    """The color: `CLAUDE_RECIPE_SHOW_COLOR=0` — plain text; otherwise — ANSI by the segments."""
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    _add(_journal(tmp_path), 'colored query', when=NOW + 1.0,
         steps=[_step('step confirmed', lexical='logs_rollout', weight=10.0,
                      confidence=90.0, verdict='confident'),
                _step('step weak', lexical='logs_count', moved=True, weight=0.3,
                      confidence=30.0, weak=True)])

    plain = _text({'session_id': SESSION})
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR')
    painted = _text({'session_id': SESSION})

    assert draw.RESET[0] not in plain and '[FOUND]' in plain and '[NOT SURE]' in plain
    assert '  logs_rollout' in plain and '  ◼◼◼◻◻◻◻◻◻◻  30%  logs_count' in plain
    assert '\ue001' not in painted and '\ue007' not in painted   # the sign marks are gone, the widget draws words
    assert draw.BASE not in painted         # the host's default blue never wraps the hint
    for color in (draw.TONE_COLOURS['good'], draw.TONE_COLOURS['warn'], draw.GRAY,
                  draw.BOLD_WHITE):
        assert color in painted
    assert draw.TONE_COLOURS['good'] + 'logs_rollout' in painted
    assert draw.TONE_COLOURS['warn'] + '◼◼◼' + draw.RESET in painted
    assert draw.TONE_COLOURS['good'] + '◼' * 9 + draw.RESET in painted
    assert draw.BOLD_WHITE + '"step confirmed"' in painted
    assert all(line.endswith(draw.RESET) for line in painted.splitlines() if line)


def test_no_color_uses_bracketed_labels_and_plain_rows(tmp_path, monkeypatch):
    """`NO_COLOR` wins over the color switch: brackets and no ANSI at all."""
    choices = [_choice_row('web_shot', 'A web page screenshot with headless Chrome', 18.4, 92.0)]
    _add(_journal(tmp_path), 'take a screenshot of a page',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('take a screenshot of a page', lexical='web_shot', weight=18.4,
                      confidence=92.0, verdict='confident', shown=choices)])
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR')
    monkeypatch.setenv('NO_COLOR', '1')

    plain = _text({'session_id': SESSION})

    assert draw.RESET[0] not in plain
    assert plain.splitlines() == [
        'TOOL SEARCH  [FOUND]  "take a screenshot of a page"',
        '  ◼◼◼◼◼◼◼◼◼◻  92%  web_shot  A web page screenshot with headless Chrome']

    monkeypatch.setenv('CLAUDE_RECIPE_SHOW_COLOR', '1')
    assert draw.RESET[0] not in _text({'session_id': SESSION})


def test_missing_weight_row_has_no_bar_and_no_percent(tmp_path):
    """A row without a weight keeps its name and description but has no bar and no percent."""
    weighed = _choice_row('weighed_tool', 'Has evidence.', 10.0, 60.0)
    missing = {'name': 'plain_tool', 'summary': 'No evidence row.'}
    _add(_journal(tmp_path), 'two rows', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('two rows', lexical='weighed_tool', weight=10.0, confidence=60.0,
                      verdict='weak', choices=[weighed, missing], shown=[weighed, missing])])

    lines = _text({'session_id': SESSION}).splitlines()

    weighed_line = next(line for line in lines if 'weighed_tool' in line)
    missing_line = next(line for line in lines if 'plain_tool' in line)
    assert '60%' in weighed_line and '◼' in weighed_line
    assert 'plain_tool' in missing_line and 'No evidence row.' in missing_line
    assert '%' not in missing_line and '◼' not in missing_line and '◻' not in missing_line


def test_each_row_uses_its_own_confidence_not_the_top_one(tmp_path):
    """The bar and the percent belong to every candidate, never a copy of the top's number."""
    rows = [_choice_row('first_tool', 'First.', 12.0, 55.0),
            _choice_row('second_tool', 'Second.', 8.0, 40.0),
            _choice_row('third_tool', 'Third.', 4.0, 25.0)]
    _add(_journal(tmp_path), 'per row confidence', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('per row confidence', lexical='first_tool', weight=12.0, confidence=55.0,
                      verdict='weak', choices=rows, shown=rows)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert any('◼' in line and '55%' in line and 'first_tool' in line for line in lines)
    assert any('◼' in line and '40%' in line and 'second_tool' in line for line in lines)
    assert any('◼' in line and '25%' in line and 'third_tool' in line for line in lines)


def test_narrow_width_shortens_descriptions_and_never_wraps(tmp_path, monkeypatch):
    """The known terminal width shortens descriptions; no line is wider than the terminal."""
    monkeypatch.setenv('COLUMNS', '60')
    rows = [_choice_row('a_very_long_tool_name_for_narrow', 'A long description that has to be shortened to fit the width', 12.0, 75.0)]
    _add(_journal(tmp_path), 'narrow width query with a long phrase that also has to be shortened',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('narrow width query with a long phrase that also has to be shortened',
                      lexical='a_very_long_tool_name_for_narrow', weight=12.0, confidence=75.0,
                      verdict='weak', choices=rows, shown=rows)])

    lines = _text({'session_id': SESSION}).splitlines()

    assert all(len(line) <= 60 for line in lines)
    assert any('…' in line for line in lines)


def test_ansi_colors_override_host_blue_and_reset_every_segment(tmp_path, monkeypatch):
    """Every styled segment resets first and after: bright roles never inherit or leak the blue."""
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR')
    monkeypatch.delenv('NO_COLOR', raising=False)
    rows = [_choice_row('web_shot', 'A web page screenshot with headless Chrome', 18.4, 92.0)]
    _add(_journal(tmp_path), 'take a screenshot of a page',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('take a screenshot of a page', lexical='web_shot', weight=18.4,
                      confidence=92.0, verdict='confident', shown=rows)])

    painted = _text({'session_id': SESSION})

    assert draw.BASE not in painted
    segment = re.compile(re.escape(draw.RESET) + r'(?:' + re.escape(draw.RESET[0]) + r'\[[0-9;]*m)+' + '[^' + re.escape(draw.RESET[0]) + ']*' + re.escape(draw.RESET))
    for line in painted.splitlines():
        if draw.RESET[0] not in line:
            continue
        assert line.endswith(draw.RESET)
        rest = segment.sub('', line)
        assert rest.strip() == ''                        # only plain spaces between reset segments
        assert draw.RESET[0] not in rest
    assert draw.TONE_COLOURS['good'] + 'web_shot' in painted
    assert draw.GRAY + 'A web page screenshot with headless Chrome' in painted
    assert draw.TONE_COLOURS['good'] + '◼' * 9 + draw.RESET in painted


def test_unreadable_journal_says_nothing_without_crash(tmp_path, monkeypatch, capsys):
    """The journal does not read (the path — a directory): the show is silent, the return code zero, the move does not hold."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path))

    assert claude_hook_cli(hook.claude_hook_recipe_show, hook.HOOK,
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
    _add(_journal(tmp_path), 'search query', when=NOW + 1.0)

    got = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Read', 'tool_input': {'file_path': 'README.md'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    cursor = tmp_path / '.cache' / 'claude_recipe_show'

    assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''
    assert not cursor.exists() or not list(cursor.glob('cursor-*'))


def test_an_old_search_is_neither_shown_nor_read(tmp_path, monkeypatch):
    """Without a cursor the hook asks the journal for the last hour only: its work does not grow with history."""
    path = _journal(tmp_path)
    _add(path, 'yesterday', when=NOW - 86400)
    asked = []
    real = journal.tool_find_journal_load
    monkeypatch.setattr(journal, 'tool_find_journal_load',
                        lambda **named: asked.append(named['since']) or real(**named))
    assert _text({'session_id': SESSION}) == ''
    assert asked and min(asked) >= NOW - hook.RECIPE_SHOW_BACK_S


def test_end_to_end_subprocess_shows_and_moves_cursor(tmp_path):
    """By a live process with HOME in a temporary house: the journal by the home path, the show outward, the cursor moves."""
    home = tmp_path / '.cache' / 'claude_recipe_show'
    home.mkdir(parents=True)
    with (home / RECIPES).open('w', encoding='utf-8') as out:
        out.write(json.dumps({'t': NOW + 1.0, 'session': SESSION, 'cwd': '/work/project',
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_FLAT, 'query': 'take a page screenshot',
                              'steps': [_step('take a page screenshot', lexical='browser_capture_shot')],
                              'saved_recipe': None}, ensure_ascii=False) + '\n')
        out.write(json.dumps({'t': NOW + 2.0, 'session': SESSION, 'cwd': '/work/project',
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
    assert said.splitlines() == ['', 'TOOL SEARCH  [FOUND]  "take a page screenshot"',
                                 '  browser_capture_shot',
                                 '', 'TOOL SEARCH  step 1/1  [FOUND]  "check the rollout"',
                                 '  db_query',
                                 '📒 saved recipe found: check the rollout (similarity 0.51)']
    assert _cursor(home, SESSION) == NOW + 2.0                 # the cursor — by the home path, for the time of the show


def test_choices_ride_additional_context_inside_hook_specific_output(tmp_path):
    """The owner case at 74.5% is the weak band: numbered choices reach the agent as
    hookSpecificOutput.additionalContext; the human hint shows a row and no numbered list."""
    choice = {'name': 'web_drive_eval', 'label': 'web_drive_eval', 'tool': 'web_drive_eval',
              'where': 'web_drive_eval.py', 'summary': 'Drive a browser page.',
              'run': 'cct web_drive_eval'}
    step = _step('headless chrome screenshot of a page with console errors',
                 lexical='web_drive_eval', weight=25.32, confidence=74.5, verdict='confident',
                 choices=[choice], ambiguous=False)
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, steps=[step], search_id='sid-hook')

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['hookSpecificOutput']['hookEventName'] == 'PostToolUse'
    context = said['hookSpecificOutput']['additionalContext']
    assert context.splitlines()[0].startswith('1. web_drive_eval')
    from clacoto.tool_.tool_find_choices import (TOOL_FIND_CHOICES_INSTRUCTION,
                                                 tool_find_choices_pending_load)
    assert context.splitlines()[-1] == TOOL_FIND_CHOICES_INSTRUCTION
    assert len(context.splitlines()) <= 6                      # compact choice block
    human = said['systemMessage']
    assert 'web_drive_eval' in human and 'Drive a browser page.' in human
    assert '1. web_drive_eval' not in human and TOOL_FIND_CHOICES_INSTRUCTION not in human
    assert '→' not in human and '✓' not in human and '⚠' not in human
    pending = tool_find_choices_pending_load(SESSION)
    assert pending and pending['search_id'] == 'sid-hook'
    assert pending['choices'][0]['run'] == 'cct web_drive_eval'


def test_equal_searches_of_one_command_show_once_with_their_number(tmp_path):
    """Two equal searches are one block with `×2`; another answer to the same query keeps its own block."""
    def step(name, weight, confidence):
        one = {'name': name, 'label': name, 'tool': f'pkg.{name}', 'where': f'src/{name}.py',
               'summary': 'A description.', 'run': f'cct pkg.{name}', 'weight': weight,
               'confidence': confidence, 'perfect_weight': 15.0}
        return _step('resize a picture', lexical=name, weight=weight, confidence=confidence,
                     verdict='weak', choices=[one], shown=[one], ambiguous=False)
    for number, made in enumerate((step('first_tool', 11.0, 74.0), step('first_tool', 11.0, 74.0),
                                   step('second_tool', 10.0, 67.0))):
        _add(_journal(tmp_path), 'resize a picture', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT,
             steps=[made], search_id=f'sid-{number}')

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})
    human = said['systemMessage']

    assert human.count('"resize a picture"') == 2, human
    assert human.count('×2') == 1 and human.index('×2') < human.index('second_tool'), human
    assert human.count('first_tool') == 1 and human.count('second_tool') == 1, human
    assert said['hookSpecificOutput']['additionalContext'].count('pkg.first_tool') == 1


def test_human_hint_hides_paths_commands_and_instruction_while_agent_text_is_byte_identical(tmp_path):
    """The human block names tools and descriptions only; the agent context stays exactly the old compact text."""
    from clacoto.tool_.tool_find_choices import (TOOL_FIND_CHOICES_INSTRUCTION,
                                                 tool_find_choices_context,
                                                 tool_find_choices_lines)
    first = {'name': 'first_tool', 'label': 'src/private/dir/first_tool.py:first_tool',
             'tool': 'pkg.first_tool', 'where': 'src/private/dir/first_tool.py',
             'summary': 'First description.', 'run': 'cct pkg.first_tool --secret-flag',
             'weight': 11.0, 'confidence': 74.5, 'perfect_weight': 14.8}
    second = {'name': 'second_tool', 'label': 'src/private/dir/second_tool.py:second_tool',
              'tool': 'pkg.second_tool', 'where': 'src/private/dir/second_tool.py',
              'summary': 'Second description.', 'run': 'cct pkg.second_tool --secret-flag',
              'weight': 9.0, 'confidence': 62.0, 'perfect_weight': 14.5}
    step = _step('headless chrome screenshot of a page with console errors',
                 lexical='first_tool', weight=11.0, confidence=74.5, verdict='weak',
                 choices=[first, second], shown=[first, second], ambiguous=False)
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, steps=[step], search_id='sid-byte')

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})
    human = said['systemMessage']
    context = said['hookSpecificOutput']['additionalContext']

    assert context == tool_find_choices_context([first, second])
    assert context == '\n'.join(tool_find_choices_lines([first, second], advice=True))
    assert context.splitlines()[-1] == TOOL_FIND_CHOICES_INSTRUCTION
    assert 'src/private/dir/' not in human and 'cct pkg.' not in human
    assert '--secret-flag' not in human and TOOL_FIND_CHOICES_INSTRUCTION not in human
    assert 'pick one of these' not in human
    assert 'first_tool' in human and 'First description.' in human
    assert 'second_tool' in human and 'Second description.' in human
    assert '  ◼◼◼◼◼◼◼◻◻◻  74%  first_tool' in human       # 74.5 rounds like the old percent format
    assert '  ◼◼◼◼◼◼◻◻◻◻  62%  second_tool' in human


def test_below_the_weak_floor_lists_no_choices_and_no_rows(tmp_path):
    """Below 50% the block is NOT FOUND, has no rows and no pending state."""
    choice = {'name': 'web_drive_eval', 'label': 'web_drive_eval', 'tool': 'web_drive_eval',
              'where': 'web_drive_eval.py', 'summary': 'Drive a browser page.',
              'run': 'cct web_drive_eval'}
    step = _step('headless chrome screenshot of a page with console errors',
                 lexical='web_drive_eval', weight=20.0, confidence=41.0, verdict='weak',
                 choices=[choice], ambiguous=False)
    _add(_journal(tmp_path), 'headless chrome screenshot of a page with console errors',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, steps=[step], search_id='sid-none')

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['systemMessage'].strip() == ('TOOL SEARCH  [NOT FOUND]  '
                                             '"headless chrome screenshot of a page with console errors"')
    assert 'web_drive_eval' not in said['systemMessage']
    assert 'hookSpecificOutput' not in said
    from clacoto.tool_.tool_find_choices import tool_find_choices_pending_load
    assert tool_find_choices_pending_load(SESSION) is None


def test_public_message_renderer_is_the_shared_human_hint(tmp_path):
    """One public renderer gives the same hint the hook puts into `systemMessage`."""
    rows = [_choice_row('web_shot', 'A web page screenshot with headless Chrome', 18.4, 92.0)]
    _add(_journal(tmp_path), 'take a screenshot of a page',
         kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=NOW + 1.0,
         steps=[_step('take a screenshot of a page', lexical='web_shot', weight=18.4,
                      confidence=92.0, verdict='confident', shown=rows)])
    shown, total = hook._new_records({'session_id': SESSION})

    said = hook.claude_hook_recipe_show({'session_id': SESSION, 'tool_name': 'Bash'})

    assert said['systemMessage'] == '\n' + hook.claude_hook_recipe_show_message(shown, total, width=100)


def test_bar_is_bricks_and_only_a_full_hundred_fills_it():
    """A nearly full bar must not look complete, and a tiny share must not look empty."""
    bricks = {percent: draw._bar(percent, 'good', False).count('◼')
              for percent in (0, 1, 55, 92, 97, 99.4, 99.6, 100)}
    assert bricks == {0: 0, 1: 1, 55: 6, 92: 9, 97: 9, 99.4: 9, 99.6: 10, 100: 10}


def test_colored_empty_bricks_are_gray_not_the_bar_color():
    """Empty bricks painted in the level color would read as filled ones."""
    painted = draw._bar(40, 'good', True)
    assert draw.TONE_COLOURS['good'] + '◼◼◼◼' + draw.RESET in painted
    assert draw.EMPTY_COLOUR + '◼' * 6 + draw.RESET in painted


# ── the implementation details: below the public ones (rule/code_layout.md, §1) ──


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
    monkeypatch.setenv('CLAUDE_RECIPE_SHOW_COLOR', '0')     # text without ANSI: the lines are comparable
    monkeypatch.delenv('NO_COLOR', raising=False)
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', SESSION)
    monkeypatch.setenv('COLUMNS', '100')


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
                          'CLACOTO_SEARCH_AMBIGUOUS_MARGIN', 'CLACOTO_SEARCH_CHOICES_K',
                          'NO_COLOR')}

    return {**env, 'HOME': str(tmp_path), 'CLAUDE_RECIPE_SHOW_COLOR': '0', 'COLUMNS': '100',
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
          weight=None, confidence=None, verdict=None, choices=None, shown=None,
          ambiguous=False):
    """The step of the record: the fields of choice; what is not set — empty (the shape of the record is kept by the journal).

    `weight` — the raw weight of the top finding (`lexical_score`), `confidence` — its
    normalized percent; not named — the field is not in the record: the shape of the records
    written before confidence existed. `verdict` — its verdict. `choices` — the numbered agent
    choices of a weak or ambiguous step; `shown` — the human hint's candidate rows."""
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
    if shown is not None:
        step['shown'] = list(shown)
    return step


def _choice_row(name, summary, weight, confidence):
    """One human row candidate with its own numeric evidence."""
    return {'name': name, 'summary': summary, 'weight': weight, 'confidence': confidence}


def _text(data: dict, width=None) -> str:
    """The rendered message for these records: the hook's parse + paint, no cursor moved.

    The show entry `claude_hook_recipe_show` is checked separately; the look of the message
    is measured here straight through `_new_records` + `_message_text` + `_paint`.
    """
    shown, total = hook._new_records(data)
    if not shown:
        return ''
    drawn = draw.widget_terminal(hook.claude_hook_recipe_show_widget(
        {'shown': shown, 'total': total, 'width': width}))
    return drawn[1:] if drawn.startswith('\n') else drawn
