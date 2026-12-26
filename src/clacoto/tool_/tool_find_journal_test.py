"""Search journal tests: writing one search, reading by session and time, writing from the entries.

The journal is data, not text: the hook shows the session the new lines and moves its cursor, so
here the record shape is checked (the kind, the choice steps, the numbered choices, the saved
recipe), the silence of the switch and of write failures, the read filters — and that every text
entry of the search leaves the record itself, without a call to the hook.

No network, no models and no reranker are called: the journal lives under `tmp_path`, and the
tests do not touch the home cache at all.
"""
import json
import os
import stat
import time
from pathlib import Path

import pytest

import clacoto.tool_.tool_find as tf_module
import clacoto.tool_.tool_find_journal as journal
import clacoto.tool_.tool_find_project as project_module

RECIPES = 'recipes.jsonl'  # the journal name in tests: the fixture below sets its path


def test_journal_dir_follows_the_journal_file_environment(tmp_path):
    """The session files live beside the journal file: the environment names its folder."""
    assert journal.tool_find_journal_dir() == tmp_path        # the fixture's env file is under tmp_path


def test_journal_dir_falls_back_to_the_constant_without_environment(tmp_path, monkeypatch):
    """No `TOOL_FIND_JOURNAL_FILE` — the folder is the (test-repointed) module constant."""
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_FILE_ENV)
    assert journal.tool_find_journal_dir() == tmp_path        # the fixture re-pointed TOOL_FIND_JOURNAL_DIR


def test_chain_record_holds_kind_query_steps_and_recipe():
    """The chain record: the kind, the query, the choice steps (the top find, the choices, the shift) and the top of the recipe."""
    result = {
        'steps': [
            {'text': 'check the rollout in prod', 'found': [{'name': 'db_query', 'weight': 1.7, 'confidence': 5.0}], 'moved': False},
            {'text': 'look at errors in the logs', 'found': [{'name': 'logs_count'}], 'moved': True},
            {'text': 'write a comment in Jira', 'found': [], 'moved': False},
        ],
        'saved_recipe': {'title': 'check the rollout and write in Jira', 'similarity': 0.42}}
    query = 'check the rollout in prod, then look at errors in the logs'

    assert journal.tool_find_journal_chain(query, result)

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_CHAIN
    assert record['query'] == query
    assert record['session'] == 's-journal' and record['cwd'] == os.getcwd()
    assert isinstance(record['t'], float) and record['t'] > 0   # the write time is a number, not a string or date
    assert record['search_id']
    assert record['steps'][0] == {'text': 'check the rollout in prod', 'lexical': 'db_query',
                                  'lexical_score': 1.7, 'confidence': 5.0,
                                  'affinity_moved': False, 'weak': True,
                                  'verdict': 'none',      # confidence 5% is below the weak floor
                                  'cache': 'miss', 'memory': 'none',
                                  'choices': [], 'ambiguous': False}
    assert record['steps'][1]['affinity_moved'] is True
    assert record['steps'][1]['choices'] == [_choice('logs_count')]
    assert record['steps'][2] == {'text': 'write a comment in Jira', 'lexical': None, 'lexical_score': None,
                                  'confidence': None, 'affinity_moved': False, 'weak': True,
                                  'verdict': 'none',      # no findings at all
                                  'cache': 'miss', 'memory': 'none',
                                  'choices': [], 'ambiguous': False}
    assert record['cache'] == 'miss' and record['memory'] == 'none'   # record-level flags (M3)
    assert record['choices'] == [_choice('logs_count')]
    assert record['verdict'] == 'none' and record['ambiguous'] is False
    assert record['saved_recipe'] == {'title': 'check the rollout and write in Jira', 'similarity': 0.42}
    assert 'reranker' not in record['steps'][0] and 'reranker_score' not in record['steps'][0]


def test_flat_record_is_one_step_holding_the_query():
    """The flat search: the kind `flat`, one step — the query itself, the top of the finds and the numbered choices."""
    hits = [{'name': 'browser_capture_shot'}, {'name': 'browser_open'}]

    assert journal.tool_find_journal_flat('take a page screenshot', hits)

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_FLAT
    assert record['query'] == 'take a page screenshot'
    assert record['steps'] == [{'text': 'take a page screenshot', 'lexical': 'browser_capture_shot',
                                'lexical_score': None, 'confidence': None,
                                'affinity_moved': False, 'weak': True,
                                'verdict': 'weak',        # the fake top carries no confidence — no reason to trust it
                                'cache': 'miss', 'memory': 'none',
                                'choices': [_choice('browser_capture_shot'), _choice('browser_open')],
                                'shown': [_choice('browser_capture_shot'), _choice('browser_open')],
                                'ambiguous': False}]
    assert record['choices'] == [_choice('browser_capture_shot'), _choice('browser_open')]
    assert record['saved_recipe'] is None                 # there was no recipe — null, not an empty dict


def test_ambiguous_search_lists_its_choices():
    """A close top and runner-up are ambiguous: the step lists them with the lead marker."""
    hits = [{'name': 'first', 'weight': 30.0, 'coverage': 1.0, 'confidence': 100.0},
            {'name': 'second', 'weight': 25.0, 'coverage': 1.0, 'confidence': 100.0}]

    journal.tool_find_journal_flat('choose a page tool', hits)

    record, = journal.tool_find_journal_load()
    step, = record['steps']

    assert step['ambiguous'] is True
    assert [choice['name'] for choice in step['choices']] == ['first', 'second']
    assert record['ambiguous'] is True


def test_empty_flat_search_still_writes_its_query():
    """An empty output — the record is still there: a step with the query and without a choice; the human sees "nothing found"."""
    journal.tool_find_journal_flat('an unclear query', [])

    record, = journal.tool_find_journal_load()

    assert record['steps'] == [{'text': 'an unclear query', 'lexical': None, 'lexical_score': None,
                                'confidence': None, 'affinity_moved': False, 'weak': True,
                                'verdict': 'none', 'cache': 'miss', 'memory': 'none',
                                'choices': [], 'ambiguous': False}]


def test_weak_search_is_remembered_as_a_miss():
    """A weak flat search and a weak chain step carry `weak`: the hook shows the miss, not a success check."""
    journal.tool_find_journal_flat('resolve merge conflict markers', [{'name': 'confluence_apm'}], weak=True)
    journal.tool_find_journal_chain('parse the logs, then file a task',
                                    {'steps': [{'text': 'parse the logs', 'found': [{'name': 'logs_count'}],
                                                'moved': False, 'weak': True}]})

    flat, chain = journal.tool_find_journal_load()

    assert flat['steps'][0]['weak'] is True and chain['steps'][0]['weak'] is True


def test_one_word_query_reads_the_verdict_by_the_lead():
    """The journal counts the query's content words itself: the same rows read `weak` for a one-word query and `confident` for a two-word one — there the cover promises nothing, here it promises all."""
    tied = [{'name': 'widget_box', 'weight': 30.0, 'coverage': 1.0, 'confidence': 100.0},
            {'name': 'widget_store', 'weight': 28.0, 'coverage': 1.0, 'confidence': 100.0}]

    journal.tool_find_journal_flat('widget', tied)
    journal.tool_find_journal_flat('widget box', tied)

    one, two = journal.tool_find_journal_load()

    assert one['steps'][0]['verdict'] == 'weak'         # both hold `widget` wholly — one guess, twice written
    assert two['steps'][0]['verdict'] == 'confident'    # both words wholly covered — another matter


def test_verdict_follows_the_confidence_floor_setting(tmp_path, monkeypatch):
    """The journal writes the verdict through the same settings the hook reads: raising
    `search.found_min_percent` turns the same hit from confident to not found, and an explicit
    weak band below it writes weak."""
    hits = [{'name': 'browser_capture', 'weight': 10.0, 'coverage': 1.0, 'confidence': 10.0}]
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '5.0')
    journal.tool_find_journal_flat('capture a page screenshot', hits)
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '20.0')
    journal.tool_find_journal_flat('capture a page screenshot', hits)
    monkeypatch.setenv('CLACOTO_SEARCH_WEAK_MIN_PERCENT', '5.0')
    journal.tool_find_journal_flat('capture a page screenshot', hits)

    low, high, band = journal.tool_find_journal_load()
    assert low['steps'][0]['verdict'] == 'confident'
    assert high['steps'][0]['verdict'] == 'none' and high['steps'][0]['weak'] is True
    assert band['steps'][0]['verdict'] == 'weak' and band['steps'][0]['weak'] is True


def test_weak_band_journals_weak_and_numbered_choices():
    """The owner case at 74.5% writes verdict weak and the numbered choices the hook shows."""
    hits = [{'name': 'web_drive_eval', 'where': 'web_drive_eval.py',
             'summary': 'Drive a browser page.', 'weight': 25.32,
             'coverage': 1.0, 'confidence': 74.5}]
    journal.tool_find_journal_flat(
        'headless chrome screenshot of a page with console errors', hits)

    step = journal.tool_find_journal_load()[0]['steps'][0]
    assert step['confidence'] == 74.5
    assert step['verdict'] == 'weak' and step['weak'] is True
    assert step['choices'] and step['choices'][0]['name'] == 'web_drive_eval'
    assert step['shown'][0]['name'] == 'web_drive_eval'
    assert step['shown'][0]['weight'] == 25.32 and step['shown'][0]['confidence'] == 74.5


def test_confident_search_journals_its_shown_top_and_per_row_evidence():
    """A confident search has no agent choices but still gives the human hint its top row and numbers."""
    hits = [{'name': 'web_shot', 'where': 'web_shot.py', 'summary': 'Screenshot a page.',
             'weight': 18.4, 'confidence': 92.0, 'perfect_weight': 20.0, 'coverage': 1.0}]

    journal.tool_find_journal_flat('take a screenshot of a page', hits)

    step = journal.tool_find_journal_load()[0]['steps'][0]
    assert step['verdict'] == 'confident'
    assert step['choices'] == []
    assert [row['name'] for row in step['shown']] == ['web_shot']
    assert step['shown'][0]['weight'] == 18.4
    assert step['shown'][0]['confidence'] == 92.0
    assert step['shown'][0]['perfect_weight'] == 20.0


def test_record_stamps_the_layer_version_in_the_legacy_and_unified_journals(monkeypatch):
    """A new search record says which project layer wrote it, in both journal shapes."""
    from clacoto.clacoto import clacoto_hook_widgets
    from clacoto.clacoto import clacoto_journal
    seen = []
    monkeypatch.setattr(clacoto_journal, 'clacoto_journal_append',
                        lambda kind, payload, **kwargs: seen.append((kind, payload)))
    assert journal.tool_find_journal_flat('take a page screenshot', [])

    record, = journal.tool_find_journal_load()
    layer = clacoto_hook_widgets.clacoto_hook_widgets_layer_version()
    assert record['layer_version'] == layer
    assert seen and seen[0][0] == 'find.show' and seen[0][1]['layer_version'] == layer


def test_step_fields_survive_junk():
    """A step is not a dict and the fields are wrong: the record keeps its shape, the extra bypasses, a missing field is empty."""
    journal.tool_find_journal_add('query', journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                                  ['junk', None, {'text': 42, 'lexical': 'a_:b_tool',
                                                  'reranker_score': 'not a number', 'affinity_moved': 'yes'}])

    steps = journal.tool_find_journal_load()[0]['steps']
    empty = {'text': '', 'lexical': None, 'lexical_score': None, 'confidence': None,
             'affinity_moved': False, 'weak': False, 'verdict': 'confident',
             'cache': 'miss', 'memory': 'none', 'choices': [], 'ambiguous': False}

    assert steps[0] == empty and steps[1] == empty       # not a dict — a step without a shape, but the line is there
    assert steps[2] == {'text': '42', 'lexical': 'b_tool', 'lexical_score': None, 'confidence': None,
                        'affinity_moved': True, 'weak': False,
                        'verdict': 'confident', 'cache': 'miss', 'memory': 'none',
                        'choices': [], 'ambiguous': False}
    assert 'reranker' not in steps[2] and 'reranker_score' not in steps[2]


def test_saved_recipe_without_title_is_dropped():
    """A saved recipe without a title does not go into the journal; `id` serves instead of `title`."""
    journal.tool_find_journal_flat('first query', [], saved_recipe={'similarity': 0.5})
    journal.tool_find_journal_flat('second query', [], saved_recipe={'id': 'r-1', 'similarity': None})
    journal.tool_find_journal_flat('third query', [], saved_recipe='junk')

    saved = [record['saved_recipe'] for record in journal.tool_find_journal_load()]

    assert saved == [None, {'title': 'r-1', 'similarity': None}, None]


def test_tool_usage_off_writes_nothing(monkeypatch):
    """The measurement (`TOOL_USAGE_OFF=1`): the journal is not written at all — neither chain nor flat search."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, '1')

    assert not journal.tool_find_journal_chain('query', {'steps': []})
    assert not journal.tool_find_journal_flat('query', [{'name': 'db_query'}])


def test_probe_without_session_writes_nothing(monkeypatch):
    """A probe (`CLACOTO_USAGE_PROBE=1`) from a non-agent context — no session id — writes no show record:
    the deploy smoke searches reach no one's terminal and are attributed to no session."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV
    monkeypatch.setenv(TOOL_USAGE_PROBE_ENV, '1')
    for name in TOOL_USAGE_SESSION_ENV:
        monkeypatch.delenv(name, raising=False)

    assert not journal.tool_find_journal_flat('query a database', [{'name': 'db_query'}])
    assert not journal.tool_find_journal_chain('hello world', {'steps': []})
    assert journal.tool_find_journal_load() == []


def test_probe_with_a_session_still_shows(monkeypatch):
    """The agent's own probe in its session keeps the session id and still writes/shows: the show is
    per-session, it reaches only that agent (the fixture session is `s-journal`)."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_PROBE_ENV
    monkeypatch.setenv(TOOL_USAGE_PROBE_ENV, '1')

    assert journal.tool_find_journal_flat('agent probe', [{'name': 'db_query'}])

    record, = journal.tool_find_journal_load()
    assert record['session'] == 's-journal' and record['query'] == 'agent probe'


def test_records_append_in_order_not_replace(tmp_path):
    """Two searches — two lines in append order: the file is not overwritten."""
    journal.tool_find_journal_flat('first', [])
    journal.tool_find_journal_flat('second', [])

    queries = [record['query'] for record in journal.tool_find_journal_load()]

    assert queries == ['first', 'second']
    assert len((tmp_path / RECIPES).read_text(encoding='utf-8').splitlines()) == 2


def test_journal_file_is_private(tmp_path):
    """The journal file is 0600: it holds the human's queries and paths, strangers do not need to read them."""
    journal.tool_find_journal_flat('private query', [])

    assert stat.S_IMODE((tmp_path / RECIPES).stat().st_mode) == 0o600


def test_write_failure_is_silent_not_fatal(tmp_path):
    """The path is taken by a directory: the write does not happen, but there is no throw either — the show does not hold the run."""
    assert not journal.tool_find_journal_flat('query', [], path=tmp_path)
    assert not journal.tool_find_journal_add('query', journal.TOOL_FIND_JOURNAL_KIND_FLAT, [], path=tmp_path)


def test_load_filters_by_session_and_time(monkeypatch):
    """Reading: the filter by session and by time — own and new, the rest bypasses."""
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'a')
    journal.tool_find_journal_flat('query of the first', [])
    first = journal.tool_find_journal_load()[0]['t']

    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'b')
    journal.tool_find_journal_flat('query of the second', [])
    second = journal.tool_find_journal_load()[-1]['t']

    assert second > first                                # the write time grows: the filter has something to cut
    assert [record['query'] for record in journal.tool_find_journal_load(session='a')] == ['query of the first']
    assert [record['query'] for record in journal.tool_find_journal_load(session='b')] == ['query of the second']
    assert [record['query'] for record in journal.tool_find_journal_load(since=first)] == ['query of the second']
    assert journal.tool_find_journal_load(since=second) == []
    assert len(journal.tool_find_journal_load()) == 2    # without filters — all of them, in order


def test_load_skips_garbage_lines_and_missing_file(tmp_path):
    """The journal is someone else's file: garbage in lines bypasses, a broken path — an empty list, not a throw."""
    (tmp_path / RECIPES).write_text(
        '{"t": 1, "query": "alive"}\nnot json\n[1, 2]\n\n{"query": "without time"}\n', encoding='utf-8')

    assert journal.tool_find_journal_load() == [{'t': 1, 'query': 'alive'}]
    assert journal.tool_find_journal_load(path=tmp_path / 'no-file.jsonl') == []


def test_flat_cli_writes_a_flat_record(monkeypatch):
    """The flat entry (`--flat`) leaves the record itself: the kind `flat`, the query, the top of finds."""
    monkeypatch.setenv(tf_module.TOOL_FIND_ROOTS_ENV, str(_project(Path.cwd())))

    tf_module.tool_find_main(['one-off', 'database', 'query', '--flat'])

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_FLAT
    assert record['query'] == 'one-off database query'
    step, = record['steps']

    assert step['text'] == 'one-off database query' and step['lexical'] == 'db_query'
    assert 'reranker' not in step and 'reranker_score' not in step       # no external reranker in the record
    assert record['saved_recipe'] is None                                # no recipe found in the project


def test_chain_cli_writes_a_chain_record(monkeypatch):
    """A multi-step query — a chain record: one step per each step, the step order as in the output."""
    monkeypatch.setenv(tf_module.TOOL_FIND_ROOTS_ENV, str(_project(Path.cwd())))

    tf_module.tool_find_main(['one-off', 'database', 'query', 'then', 'open', 'the', 'console'])

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_CHAIN
    assert [step['text'] for step in record['steps']] == ['one-off database query', 'open the console']
    assert record['steps'][0]['lexical'] == 'db_query'      # the step took the top of its own project
    assert all(step['lexical'] for step in record['steps'])   # every step chose a tool


def test_project_entry_writes_a_record_per_show(monkeypatch):
    """The project entry writes the journal itself for both the chain and `--flat`: one record per show."""
    _project(Path.cwd())

    class AcmeFind(project_module.ToolFindProject):
        """The test project entry: the roots — a temporary project, the launch — like `bin/app find`."""

        def roots(self) -> list:
            return [str(Path.cwd() / 'proj' / 'src')]

        def entry(self) -> str:
            return 'bin/app find'

    AcmeFind().main(['one-off', 'database', 'query', 'then', 'open', 'the', 'console'])
    AcmeFind().main(['one-off', 'database', 'query', '--flat'])

    kinds = [record['kind'] for record in journal.tool_find_journal_load()]

    assert kinds == [journal.TOOL_FIND_JOURNAL_KIND_CHAIN, journal.TOOL_FIND_JOURNAL_KIND_FLAT]
    assert all(record['steps'] for record in journal.tool_find_journal_load())


def test_load_merges_journal_with_legacy_fallback(tmp_path, monkeypatch):
    """The reader cutover: `find.show` events project into records; the legacy file fills the
    history before the journal's first show and any later gap; a dual-written pair is not
    doubled; the `since` cursor and the session filter hold on the merged stream."""
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    legacy = tmp_path / RECIPES
    now = time.time()
    old = {'t': now - 30 * 86400, 'session': 's-journal', 'cwd': str(tmp_path), 'kind': 'flat',
           'query': 'old query', 'steps': [], 'saved_recipe': None}
    legacy.write_text(json.dumps(old) + '\n', encoding='utf-8')   # legacy-only history, pre-journal
    assert journal.tool_find_journal_flat('fresh query', [])      # dual-written
    assert [r['query'] for r in journal.tool_find_journal_load()] == ['old query', 'fresh query']
    gap = dict(old, t=now + 10, query='gap query')                # a writer without the dual-write
    with legacy.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(gap) + '\n')
    records = journal.tool_find_journal_load()
    assert [r['query'] for r in records] == ['old query', 'fresh query', 'gap query']
    fresh_t = records[1]['t']
    assert [r['query'] for r in journal.tool_find_journal_load(since=fresh_t)] == ['gap query']
    assert journal.tool_find_journal_load(session='other') == []
    monkeypatch.setenv('CLACOTO_JOURNAL_READ', '0')               # the valve: legacy alone, same answer
    assert [r['query'] for r in journal.tool_find_journal_load()] == ['old query', 'fresh query', 'gap query']


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """The journal goes under tmp_path, into an empty directory: the home cache and the network bypass."""
    path = tmp_path / RECIPES
    monkeypatch.setattr(journal, 'TOOL_FIND_JOURNAL_DIR', tmp_path)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(path))
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-journal')
    monkeypatch.delenv(tf_module.TOOL_FIND_ROOTS_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    return path


# ── implementation details: below the public ones (rule/code_layout.md, §1) ──

def _choice(name: str) -> dict:
    """The choice a bare fake finding becomes: name, label, tool, empty description and run line."""
    return {'name': name, 'label': name, 'tool': name, 'where': '', 'summary': '',
            'run': f'cct {name}'}


def _project(base: Path) -> Path:
    """A project directory with `src/` and docstrings for the test queries: the inventory is small, the search is fast."""
    for where, text in (
            ('src/db_/db_query.py',
             'def db_query(sql):\n    """One-off database query.\n\n'
             '    Search: one-off database query; a single query to the database."""\n'),
            ('src/ci_/acme_ci_which.py',
             'def acme_ci_which(repo):\n    """Show which CI builds this repository."""\n'),
            ('src/browser_/browser_open.py',
             'def browser_open(url):\n    """Open a page in the browser.\n\n'
             '    Search: open a page; open the console in the browser."""\n'),
            ('bin/app', '#!/bin/sh\n')):
        path = base / 'proj' / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    (base / 'proj' / '.git').mkdir()

    return base / 'proj' / 'src'