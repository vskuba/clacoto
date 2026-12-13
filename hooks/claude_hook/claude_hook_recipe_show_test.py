"""Tests for the `PostToolUse` hook on Bash: journal of shows → one `systemMessage` to the human.

The hook does not guess from the search output — the search writes the journal itself
(`tool_/tool_find_journal.py`), and the hook reads its session's journal and shows what has not
been shown yet, moving the cursor after the show. So the records here are put into the journal by
hand (one JSON line per show) — the hook is responsible for the message shape and the cursor, not
for the record shape.

Checked: new records of this session and only they; shown once and then silence; the chain header
and step numbering; the choice signs (confirmation, reranker change, `↺`, "nothing found"); a flat
search on one line; a saved recipe; the long-recipe cut and the counter beyond the show; the colour
and its switch; broken input and a foreign tool — a silent zero.

The tests do not call the network, models, or a real `tool_find`; the journal and cursor are under
`tmp_path`, the home directory is not touched at all.
"""
import json
import os
import subprocess
import sys
import time

import pytest

import tool_.tool_find_journal as journal
from claude_hook import claude_hook_recipe_show as gate

SESSION = 's-1'          # the default records session: the same one as in `CLAUDE_CODE_SESSION_ID`
RECIPES = 'recipes.jsonl'   # the journal name in tests: the path is set by the fixture below
HOOK = os.path.join(os.path.dirname(os.path.abspath(gate.__file__)), 'claude_hook_recipe_show.py')


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """Journal and cursor directory under tmp_path, colour off: the home cache and ANSI are skipped."""
    monkeypatch.setattr(gate, 'TOOL_FIND_JOURNAL_DIR', tmp_path)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / RECIPES))
    monkeypatch.setenv(gate.RECIPE_SHOW_COLOR_ENV, '0')     # text without ANSI: lines are comparable
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', SESSION)


def test_nothing_new_says_nothing_and_writes_no_cursor(tmp_path):
    """Empty journal: no line outward, no cursor — the hook stands on every Bash and is silent."""
    assert gate.claude_hook_recipe_show_text({}) == ''
    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0

    assert not (tmp_path / RECIPES).exists()                # reading is enough, the file is not created
    assert not list(tmp_path.glob('cursor-*'))              # the cursor moves only on a show


def test_only_this_session_records_are_shown(tmp_path):
    """Shows the records of its own session: foreign records are skipped, every session has its own cursor."""
    _add(_journal(tmp_path), 'first session query', when=1.0)
    _add(_journal(tmp_path), 'second session query', when=2.0, session='s-2')

    said = gate.claude_hook_recipe_show_text({'session_id': SESSION})
    other = gate.claude_hook_recipe_show_text({'session_id': 's-2'})

    assert said.splitlines() == ['Recipe: "first session query"']
    assert other.splitlines() == ['Recipe: "second session query"']


def test_shown_once_then_silence_and_the_cursor_moves(tmp_path, capsys):
    """Shown once: the message outward, the cursor at the time of the last shown, then silence."""
    path = _journal(tmp_path)
    _add(path, 'first query', when=1.0)
    _add(path, 'second query', when=2.0)

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    said = json.loads(capsys.readouterr().out)
    assert _cursor(tmp_path, SESSION) == 2.0                # the cursor is the time of the last show
    _add(path, 'third query', when=3.0)
    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    rest = json.loads(capsys.readouterr().out)

    assert said['systemMessage'].startswith('\n')           # the start is a new line, without an icon
    assert said['systemMessage'].splitlines()[1:] == ['Recipe: "first query"', '',
                                                     'Recipe: "second query"']
    assert rest['systemMessage'].splitlines()[1:] == ['Recipe: "third query"']
    assert _cursor(tmp_path, SESSION) == 3.0                # the cursor moved on with the next show
    assert gate.claude_hook_recipe_show_text({'session_id': SESSION}) == ''   # and there is nothing else


def test_cursor_skips_older_and_survives_garbage(tmp_path):
    """A cursor older than a record — already shown, skipped; garbage in the cursor — like "nothing shown yet"."""
    path = _journal(tmp_path)
    _add(path, 'old query', when=1.0)
    _add(path, 'new query', when=3.0)
    _add(path, 'foreign session query', when=4.0, session='s-2')
    (tmp_path / f'cursor-{SESSION}').write_text('2.0\n', encoding='utf-8')
    (tmp_path / 'cursor-s-2').write_text('garbage\n', encoding='utf-8')

    mine = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()
    other = gate.claude_hook_recipe_show_text({'session_id': 's-2'}).splitlines()

    assert mine == ['Recipe: "new query"']                  # t=1.0 already shown by the cursor
    assert other == ['Recipe: "foreign session query"']     # the cursor is not read — show everything


def test_chain_record_shows_header_steps_and_saved_recipe(tmp_path):
    """Chain: header without an icon, step number with text and choice signs, saved-recipe line."""
    _add(_journal(tmp_path), 'check the rollout on prod, then look at the errors in the logs', when=1.0,
         steps=[_step('check the rollout on prod', lexical='logs_rollout'),
                _step('look at the errors in the logs', lexical='logs_count', reranker='logs_errors',
                      score=0.88, moved=True),
                _step('write a comment in Jira', lexical='jira_api_comment', score=0.05, none=True)],
         saved={'title': 'check the rollout and write in Jira', 'similarity': 0.42})

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "check the rollout on prod, then look at the errors in the logs"',
                     '1. "check the rollout on prod" → logs_rollout ✓',
                     '2. "look at the errors in the logs" → logs_count ↺ ✓ → logs_errors ✓ (0.88)',
                     '3. "write a comment in Jira" → jira_api_comment ✓ '
                     '→ no fitting tool (0.05)',
                     '📒 saved recipe found: check the rollout and write in Jira (similarity 0.42)']


def test_flat_record_is_one_line_without_header(tmp_path):
    """Flat search: one line "Search: …", without a header and without step numbering."""
    _add(_journal(tmp_path), 'capture a screenshot of the page', kind=journal.TOOL_FIND_JOURNAL_KIND_FLAT, when=1.0,
         steps=[_step('capture a screenshot of the page', lexical='browser_capture_shot',
                      reranker='browser_capture_shot', score=0.95)])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Search: "capture a screenshot of the page" → browser_capture_shot ✓ (0.95)']


def test_step_without_any_choice_says_not_found(tmp_path):
    """Neither lexical nor reranker choice: the step is an honest "— nothing found", not a name without letters."""
    _add(_journal(tmp_path), 'unclear request', when=1.0,
         steps=[_step('unclear request'), _step('second step', lexical='db_query')])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "unclear request"', '1. "unclear request" — nothing found',
                     '2. "second step" → db_query ✓']


def test_legacy_record_without_kind_renders_as_chain(tmp_path):
    """An old journal record (without `kind` and without a recipe) — a chain: the hook reads the journal by itself."""
    path = _journal(tmp_path)
    _add(path, 'old record query', when=1.0, kind=None, steps=[_step('old record query')])
    _add(path, 'query without steps', when=2.0, steps=[])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert lines == ['Recipe: "old record query"', '1. "old record query" — nothing found',
                     '', 'Recipe: "query without steps"']        # no steps — only the header


def test_long_recipe_is_cut_to_the_line_cap(tmp_path):
    """A recipe longer than `MESSAGE_MAX_LINES` lines is cut: header, steps, and "…" on the last place."""
    _add(_journal(tmp_path), 'long query', when=1.0,
         steps=[_step(f'step number {n}', lexical=f'tool_{n}') for n in range(1, 21)])

    lines = gate.claude_hook_recipe_show_text({'session_id': SESSION}).splitlines()

    assert len(lines) == gate.MESSAGE_MAX_LINES
    assert lines[0] == 'Recipe: "long query"' and lines[1].startswith('1. "step number 1"')
    assert lines[-1] == '…'


def test_more_recipes_than_the_cap_counts_the_rest(tmp_path, capsys):
    """More recipes than `RECIPE_SHOW_MAX_RECIPES`: that many are shown, then a counter; the cursor — by what was shown."""
    path = _journal(tmp_path)
    for n in range(1, 11):
        _add(path, f'query number {n}', when=float(n))

    blocks = gate.claude_hook_recipe_show_text({'session_id': SESSION}).split('\n\n')

    assert len(blocks) == gate.RECIPE_SHOW_MAX_RECIPES + 1  # recipes plus the counter
    assert blocks[0] == 'Recipe: "query number 1"' and blocks[-1] == '… 2 more'
    assert _cursor(tmp_path, SESSION) == 0.0                # `_text` is a pure show, it does not move the cursor

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    capsys.readouterr()                                     # the show outward, then only the cursor
    assert _cursor(tmp_path, SESSION) == float(gate.RECIPE_SHOW_MAX_RECIPES)   # beyond the show — they wait
    rest = gate.claude_hook_recipe_show_text({'session_id': SESSION}).split('\n\n')

    assert rest == ['Recipe: "query number 9"', 'Recipe: "query number 10"']


def test_color_is_off_without_ansi_and_on_with_it(tmp_path, monkeypatch):
    """Colour: `CLAUDE_RECIPE_SHOW_COLOR=0` — the signs as ordinary characters; otherwise — ANSI per line."""
    _add(_journal(tmp_path), 'painted query', when=1.0,
         steps=[_step('confirmed step', lexical='logs_rollout'),
                _step('reranker changed step', lexical='logs_count', reranker='logs_errors',
                      score=0.88, moved=True)])

    plain = gate.claude_hook_recipe_show_text({'session_id': SESSION})
    monkeypatch.delenv(gate.RECIPE_SHOW_COLOR_ENV)
    painted = gate.claude_hook_recipe_show_text({'session_id': SESSION})

    assert '\x1b' not in plain and '→ logs_rollout ✓' in plain and '↺ ✓ → logs_errors ✓ (0.88)' in plain
    for mark in (*gate._MARKS, gate._TOOL_OPEN, gate._TOOL_CLOSE, gate._TOOL_REJECTED, gate._TOOL_FINAL):
        assert mark not in painted                       # every sign mark is painted, none is left
    for color in (gate.RECIPE_SHOW_BLUE, gate.RECIPE_SHOW_ORANGE, gate.RECIPE_SHOW_YELLOW,
                  gate.RECIPE_SHOW_GREEN):
        assert color in painted
    assert f'{gate.RECIPE_SHOW_ORANGE}→{gate.RECIPE_SHOW_BLUE}' in painted       # the arrow is orange
    assert f'{gate.RECIPE_SHOW_YELLOW}✓{gate.RECIPE_SHOW_BLUE}' in painted       # the change — a yellow ✓
    assert f'{gate.RECIPE_SHOW_GREEN}logs_errors{gate.RECIPE_SHOW_BLUE}' in painted  # the choice — in green
    assert all(line.endswith(gate.RECIPE_SHOW_RESET) for line in painted.split('\n'))


def test_unreadable_journal_says_nothing_without_crash(tmp_path, monkeypatch, capsys):
    """The journal cannot be read (the path is a directory): the show is silent, exit code zero, the turn is not held."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path))

    assert gate.claude_hook_recipe_show_say({'session_id': SESSION}) == 0
    assert capsys.readouterr().out == ''


def test_malformed_stdin_exits_zero_without_output(tmp_path):
    """Broken stdin — a silent zero: a show hook has no right to make noise and hold the turn."""
    for raw in (b'{not json', b'', b'[1,2]', b'\x00\xff'):
        got = subprocess.run([sys.executable, HOOK], input=raw, capture_output=True, timeout=30,
                             check=False, env=_hook_env(tmp_path))

        assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''

    assert not (tmp_path / '.cache').exists()             # and no cursor either: there was no show


def test_other_tool_stays_silent(tmp_path):
    """A foreign tool (not Bash) — no gap: the journal is not read, the cursor does not move."""
    _add(_journal(tmp_path), 'search query', when=1.0)

    got = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Read', 'tool_input': {'file_path': 'README.md'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    cursor = tmp_path / '.cache' / 'claude_recipe_show'

    assert got.returncode == 0 and got.stdout == b'' and got.stderr == b''
    assert not cursor.exists() or not list(cursor.glob('cursor-*'))


def test_end_to_end_subprocess_shows_and_moves_cursor(tmp_path):
    """As a live process with HOME in a temporary home: the journal by the home path, the show outward, the cursor moves."""
    home = tmp_path / '.cache' / 'claude_recipe_show'
    home.mkdir(parents=True)
    with (home / RECIPES).open('w', encoding='utf-8') as out:
        out.write(json.dumps({'t': 1.0, 'session': SESSION, 'cwd': '/work/project',
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_FLAT, 'query': 'capture a screenshot of the page',
                              'steps': [_step('capture a screenshot of the page', lexical='browser_capture_shot',
                                              reranker='browser_capture_shot', score=0.95)],
                              'saved_recipe': None}, ensure_ascii=False) + '\n')
        out.write(json.dumps({'t': 2.0, 'session': SESSION, 'cwd': '/work/project',
                              'kind': journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                              'query': 'check the rollout, then write in Jira',
                              'steps': [_step('check the rollout', lexical='db_query')],
                              'saved_recipe': {'title': 'check the rollout', 'similarity': 0.51}},
                             ensure_ascii=False) + '\n')

    first = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Bash', 'tool_input': {'command': 'bin/cct find "…"'}}).encode(),
        capture_output=True, timeout=30, check=False, env=_hook_env(tmp_path))
    second = subprocess.run([sys.executable, HOOK], input=json.dumps(
        {'session_id': SESSION, 'tool_name': 'Bash'}).encode(), capture_output=True, timeout=30,
        check=False, env=_hook_env(tmp_path))
    said = json.loads(first.stdout.decode())['systemMessage']

    assert first.returncode == 0 and second.returncode == 0 and second.stdout == b''
    assert said.splitlines() == ['', 'Search: "capture a screenshot of the page" → browser_capture_shot ✓ (0.95)',
                                 '', 'Recipe: "check the rollout, then write in Jira"',
                                 '1. "check the rollout" → db_query ✓',
                                 '📒 saved recipe found: check the rollout (similarity 0.51)']
    assert _cursor(home, SESSION) == 2.0                 # the cursor is by the home path, at the time of the show


# ── implementation details: below the public ones (code_rules.md, §3) ──

def _journal(tmp_path):
    """The tests' journal file: the same path the `_journal_to_tmp` fixture sets."""
    return tmp_path / RECIPES


def _hook_env(tmp_path):
    """Environment of the live hook process: journal and cursor by the home path, colour off.

    `PYTEST_CURRENT_TEST` is removed: under pytest the journal by default is not read, while the live
    hook process is an ordinary run outside pytest.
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
    """Append a journal record: the steps are choice dicts, the time is by the clock (the append order)."""
    record = {'t': time.time() if when is None else when, 'session': session, 'cwd': '/work/project',
              'kind': kind, 'query': query, 'steps': [dict(step) for step in steps],
              'saved_recipe': saved}

    with path.open('a', encoding='utf-8') as out:
        out.write(json.dumps(record, ensure_ascii=False) + '\n')


def _step(text, lexical=None, reranker=None, score=None, none=False, moved=False):
    """A record step: six choice fields; what is not set — empty (the record shape is held by the journal)."""
    return {'text': text, 'lexical': lexical, 'reranker': reranker, 'reranker_score': score,
            'reranker_none': none, 'affinity_moved': moved}