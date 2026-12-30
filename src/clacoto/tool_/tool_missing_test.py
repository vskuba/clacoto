"""Tests of the miss registry: a line per step with no suitable tool, the repeats summary, backfill.

The registry is appended from the impressions journal (`tool_find_journal_add`), so checked here are
the line's shape (project, query, step, human context), silence without a miss and without a file,
context built from a fabricated transcript (a human remark, not a tool output), read filters, the
summary grouping (case, spaces, trailing dot — one line) and the idempotence of `--backfill` with the
context **before** the record time.

No network and no live transcripts: journal, registry and transcript are under `tmp_path`, the tests
do not touch the home cache.
"""
import datetime
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from clacoto.clacoto.clacoto_git_test_helpers import _commit, _git, _real_repo

import clacoto.tool_.tool_find_journal as journal
import clacoto.tool_.tool_missing as missing


def test_add_writes_one_row_per_miss_step(tmp_path):
    """Every step with a miss verdict is a registry line; steps with a candidate pass by."""
    record = _record([{'text': 'find the payment', 'lexical': 'db_query', 'verdict': 'confident'},
                      _miss('send the callback again')])

    assert missing.tool_missing_add(record) == 1

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['session'] == 's-1' and row['project'] == tmp_path.name     # git missed — the cwd name
    assert row['query'] == record['query'] and row['step'] == 'send the callback again'
    assert row['lexical'] == 'notify_send' and row['lexical_score'] == 3.2
    assert 'reranker' not in row and 'reranker_score' not in row
    assert abs(row['t'] - record['t']) < 0.01


def test_add_without_miss_never_reads_transcript(tmp_path, monkeypatch):
    """No miss — the registry is silent and the transcript is not opened: the record is not worth the search."""
    calls = []
    monkeypatch.setattr(missing, 'claude_session_transcript_path',
                        lambda session, cwd='': calls.append(session) or '')

    assert missing.tool_missing_add(_record([{'text': 'step', 'lexical': 'a', 'reranker': 'a',
                                              'reranker_score': 0.7, 'reranker_none': False}])) == 0
    assert not calls and not (tmp_path / 'missing.jsonl').exists()


def test_add_without_transcript_keeps_record_without_context(tmp_path, monkeypatch):
    """No transcript (the session is not from Claude Code) — the registry line is still written, without context."""
    monkeypatch.setattr(missing, 'claude_session_transcript_path', lambda session, cwd='': '')

    assert missing.tool_missing_add(_record([_miss('send the callback again')])) == 1

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['context'] == ''


def test_context_is_last_human_message_trimmed(tmp_path, monkeypatch):
    """The context is the last human remark: tool outputs and harness inserts pass by, newer lines — into spaces."""
    _transcript_at(tmp_path, monkeypatch, [
        {'type': 'user', 'message': {'role': 'user', 'content': 'Need\n\nto manually send\nthe callback'},
         'timestamp': _iso(time.time() - 300)},
        {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'ok'}]}},
        {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'command output'}]}},
        {'type': 'user', 'isMeta': True, 'message': {'content': 'Stop hook feedback: finish it'}},
    ])

    assert missing.tool_missing_add(_record([_miss('send the callback again')])) == 1

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['context'] == 'Need to manually send the callback'


def test_context_of_endless_reply_trims_to_four_hundred(tmp_path, monkeypatch):
    """A remark longer than 400 characters — trimmed with an ellipsis, the table does not spread from it."""
    _transcript_at(tmp_path, monkeypatch, [
        {'type': 'user', 'message': {'role': 'user', 'content': 'x' * 900}, 'timestamp': _iso(time.time())}])

    missing.tool_missing_add(_record([_miss('send the callback again')]))

    row, = _registry(tmp_path / 'missing.jsonl')
    assert len(row['context']) == missing.TOOL_MISSING_CONTEXT_CHARS + 1
    assert row['context'].endswith(missing.TOOL_MISSING_ELLIPSIS)


def test_journal_miss_lands_in_registry(tmp_path, monkeypatch):
    """A flat-search miss: the journal wrote a line and appended the registry at the same place."""
    monkeypatch.setattr(missing, 'claude_session_transcript_path', lambda session, cwd='': '')

    assert journal.tool_find_journal_flat('something rare', [{'name': 'a_tool', 'weight': 1.0, 'confidence': 5.0}])

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['step'] == 'something rare' and row['session'] == 's-1'


def test_off_switch_writes_nothing(tmp_path, monkeypatch):
    """`TOOL_USAGE_OFF=1` turns off both the journal and the registry: both records are on one switch."""
    monkeypatch.setenv(missing.TOOL_MISSING_OFF_ENV, '1')

    assert missing.tool_missing_add(_record([_miss('send the callback again')])) == 0
    assert not (tmp_path / 'missing.jsonl').exists()


def test_load_filters_days_and_project(tmp_path):
    """Reading: the window in days and the project name; a broken line passes by, not an error."""
    path = tmp_path / 'missing.jsonl'
    now = time.time()
    path.write_text('\n'.join([
        json.dumps({'t': now - 8 * 86400, 'session': 's-1', 'project': 'alpha', 'step': 'old'}),
        json.dumps({'t': now - 60, 'session': 's-1', 'project': 'alpha', 'step': 'fresh'}),
        json.dumps({'t': now - 60, 'session': 's-2', 'project': 'beta', 'step': 'other project'}),
        'not json',
    ]), encoding='utf-8')

    assert [r['step'] for r in missing.tool_missing_load(path=path)] == ['old', 'fresh', 'other project']
    assert [r['step'] for r in missing.tool_missing_load(days=7, path=path)] == ['fresh', 'other project']
    assert [r['step'] for r in missing.tool_missing_load(project='alpha', path=path)] == ['old', 'fresh']


def test_report_groups_repeats_regardless_of_letters_and_dots(tmp_path):
    """The summary: one intent in different spelling — one line; the count, sessions, times — collapsed."""
    path = tmp_path / 'missing.jsonl'
    now = time.time()
    rows = [{'t': now - 200, 'session': 's-1', 'project': 'alpha', 'step': 'send the callback again',
             'context': 'early context', 'lexical': 'notify_send', 'reranker': None, 'reranker_score': 0.05},
            {'t': now - 100, 'session': 's-2', 'project': 'alpha', 'step': 'Send  the callback   again.',
             'context': 'late context', 'lexical': 'callback_send', 'reranker': None, 'reranker_score': 0.01},
            {'t': now - 50, 'session': 's-1', 'project': 'alpha', 'step': 'misc',
             'context': '', 'lexical': None, 'reranker': None, 'reranker_score': None}]
    path.write_text('\n'.join(json.dumps(r) for r in rows), encoding='utf-8')

    report = missing.tool_missing_report()

    first, second = report                                   # the repeats in front, the singleton after
    assert first['count'] == 2 and first['sessions'] == 2 and first['project'] == 'alpha'
    assert first['first_t'] == pytest.approx(now - 200) and first['last_t'] == pytest.approx(now - 100)
    assert first['context'] == 'late context'            # the context of the group's last record
    assert first['lexical'] == 'callback_send'
    assert second['count'] == 1


def test_report_table_shortens_context(tmp_path):
    """The table: header and columns; the context in the table is no longer than 120 characters."""
    path = tmp_path / 'missing.jsonl'
    path.write_text(json.dumps({'t': time.time(), 'session': 's-1', 'project': 'alpha',
                                'step': 'send the callback again', 'context': 'x' * 300}),
                    encoding='utf-8')

    table = missing.tool_missing_text(missing.tool_missing_report())

    assert table.splitlines()[0].startswith('Times | Project | Query | Sessions | Last time')
    assert len(table.splitlines()[1].split(' | ')[-1]) == missing.TOOL_MISSING_TABLE_CONTEXT_CHARS + 1


def test_backfill_imports_once_and_takes_context_before_record(tmp_path, monkeypatch):
    """`--backfill`: the journal misses land in the registry once; the context is the remark BEFORE the record time."""
    stamp = time.time() - 3600
    journal.tool_find_journal_add('find the payment, send the callback', journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                                  [{'text': 'send the callback again', 'reranker_none': True,
                                    'lexical': 'notify_send', 'reranker_score': 0.03}], path=tmp_path / 'recipes.jsonl')
    record, = journal.tool_find_journal_load(path=tmp_path / 'recipes.jsonl')
    record['t'] = stamp                              # the record into the past: checking the time cut
    (tmp_path / 'recipes.jsonl').write_text(json.dumps(record), encoding='utf-8')
    _transcript_at(tmp_path, monkeypatch, [
        {'type': 'user', 'message': {'role': 'user', 'content': 'was checking the payment in stage'},
         'timestamp': _iso(stamp - 60)},
        {'type': 'user', 'message': {'role': 'user', 'content': 'a line after the record'},
         'timestamp': _iso(stamp + 600)},
    ])
    registry = tmp_path / 'other.jsonl'         # not the env one: the journal's live append does not flow here
    assert missing.tool_missing_backfill(journal=tmp_path / 'recipes.jsonl', path=registry) == 1
    assert missing.tool_missing_backfill(journal=tmp_path / 'recipes.jsonl', path=registry) == 0

    row, = _registry(registry)
    assert row['step'] == 'send the callback again' and row['session'] == 's-1'
    assert row['context'] == 'was checking the payment in stage'


def test_backfill_skips_rows_already_in_registry(tmp_path):
    """Deduplication by (session, time, step): the same time and step a second time — zero lines."""
    stamp = 1234567890.5
    registry = tmp_path / 'other.jsonl'
    journal_path = tmp_path / 'recipes.jsonl'
    journal.tool_find_journal_add('query', journal.TOOL_FIND_JOURNAL_KIND_FLAT,
                                  [{'text': 'rare step', 'reranker_none': True}],
                                  path=journal_path)
    rows = journal.tool_find_journal_load(path=journal_path)
    rows[0]['t'] = stamp
    journal_path.write_text(json.dumps(rows[0]), encoding='utf-8')
    registry.write_text(json.dumps({'t': stamp, 'session': 's-1', 'project': 'x', 'step': 'rare step'}),
                        encoding='utf-8')

    assert missing.tool_missing_backfill(journal=journal_path, path=registry) == 0
    assert len(_registry(registry)) == 1


def test_cli_table_and_json(tmp_path, capsys):
    """CLI: an empty registry — an honest line; with data — a table or JSON by the flag."""
    assert missing._main([]) == 0
    assert 'No misses' in capsys.readouterr().out

    (tmp_path / 'missing.jsonl').write_text(
        json.dumps({'t': time.time(), 'session': 's-1', 'project': 'alpha',
                    'step': 'send the callback again', 'context': 'was checking the payment'}), encoding='utf-8')

    assert missing._main(['--json']) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]['project'] == 'alpha' and rows[0]['count'] == 1

    assert missing._main(['--project', 'alpha', '--limit', '1']) == 0
    assert 'send the callback again' in capsys.readouterr().out


def test_project_of_falls_back_to_cwd(tmp_path, monkeypatch):
    """The project name — the basename of the git toplevel; git silent or broken — the basename of cwd."""
    def _broken(*args, **kwargs):
        raise OSError('git missing')

    monkeypatch.setattr(missing.subprocess, 'run', _broken)
    assert missing._project_of(str(tmp_path)) == tmp_path.name


def test_load_merges_journal_with_legacy_fallback(tmp_path, monkeypatch):
    """The reader cutover: `find.miss` events project into rows; the legacy registry fills the
    pre-journal history; a dual-written pair is not doubled; a journal-only miss flows through;
    the days/project filters and the read valve hold on the merged stream."""
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    legacy = tmp_path / 'missing.jsonl'
    now = time.time()
    old = {'t': now - 30 * 86400, 'session': 's-1', 'project': tmp_path.name, 'cwd': str(tmp_path),
           'query': 'old query', 'step': 'old step', 'lexical': None, 'reranker': None,
           'reranker_score': None, 'context': ''}
    legacy.write_text(json.dumps(old) + '\n', encoding='utf-8')   # legacy-only history, pre-journal
    assert missing.tool_missing_add(_record([_miss('fresh step')])) == 1   # dual-written
    assert [r['step'] for r in missing.tool_missing_load()] == ['old step', 'fresh step']
    clacoto_journal_append(kind='find.miss', session='s-1', project=tmp_path.name,
                           payload={'query': 'q', 'step': 'journal only', 'lexical': None,
                                    'reranker': None, 'reranker_score': None, 'context': '',
                                    'cwd': str(tmp_path)})
    assert [r['step'] for r in missing.tool_missing_load()] == ['old step', 'fresh step', 'journal only']
    assert [r['step'] for r in missing.tool_missing_load(days=7)] == ['fresh step', 'journal only']
    assert missing.tool_missing_load(project='absent') == []
    monkeypatch.setenv('CLACOTO_JOURNAL_READ', '0')               # the valve: legacy alone
    assert [r['step'] for r in missing.tool_missing_load()] == ['old step', 'fresh step']


def test_load_ignores_glued_chain_phrase_rows(tmp_path, monkeypatch):
    """Old registry rows that glued a chain's whole phrase are not miss steps.

    The exact shape is a row with no chain id or index whose step equals its query, matching a
    chain record's query or the space-joined step texts of that chain in the same session.
    A flat miss with the same step-equals-query shape stays.
    """
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    split_query = 'search the internet with a query and get result links'
    connector_query = ('Find the last error in the app log, then find the code line that raised '
                       'it, then write a short markdown note about it')
    assert journal.tool_find_journal_add(
        split_query, journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
        [{'text': 'search the internet with a query', 'verdict': 'confident',
          'lexical': 'logs_hits', 'lexical_score': 20.28, 'confidence': 100.0,
          'chain_id': 'cid-split', 'step_index': 1, 'agent': False},
         {'text': 'get result links', 'verdict': 'weak',
          'lexical': 'git_command_need', 'lexical_score': 10.61, 'confidence': 63.5,
          'chain_id': 'cid-split', 'step_index': 2, 'agent': False}],
        search_id='sid-split', chain_id='cid-split', split_by='connector')
    assert journal.tool_find_journal_add(
        connector_query, journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
        [{'text': 'Find the last error in the app log', 'verdict': 'confident',
          'chain_id': 'cid-connector', 'step_index': 1, 'agent': False},
         {'text': 'find the code line that raised it', 'verdict': 'weak',
          'chain_id': 'cid-connector', 'step_index': 2, 'agent': False},
         {'text': 'write a short markdown note about it', 'verdict': 'weak',
          'chain_id': 'cid-connector', 'step_index': 3, 'agent': False}],
        search_id='sid-connector', chain_id='cid-connector', split_by='connector')
    now = time.time()
    legacy = tmp_path / 'missing.jsonl'
    legacy.write_text('\n'.join(json.dumps(row) for row in [
        {'t': now - 30, 'session': 's-1', 'project': tmp_path.name, 'cwd': str(tmp_path),
         'query': split_query, 'step': split_query, 'lexical': None, 'context': ''},
        {'t': now - 20, 'session': 's-1', 'project': tmp_path.name, 'cwd': str(tmp_path),
         'query': connector_query, 'step': connector_query, 'lexical': None, 'context': ''},
        {'t': now - 10, 'session': 's-2', 'project': tmp_path.name, 'cwd': str(tmp_path),
         'query': 'a flat miss', 'step': 'a flat miss', 'lexical': None, 'context': ''},
    ]), encoding='utf-8')

    rows = missing.tool_missing_load()
    assert [row['step'] for row in rows] == ['a flat miss']
    assert rows[0]['session'] == 's-2'


def test_load_keeps_a_single_step_chain_miss(tmp_path, monkeypatch):
    """A one-step chain's miss is a real step, not a glued phrase, even when step equals query."""
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    step = {'text': 'send a fax', 'lexical': None, 'lexical_score': None, 'reranker': None,
            'reranker_score': None, 'reranker_none': True, 'affinity_moved': False, 'weak': True}
    assert journal.tool_find_journal_add('send a fax', journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                                         [step], search_id='sid-fax')
    rows = missing.tool_missing_load()
    assert [row['step'] for row in rows] == ['send a fax']


def test_project_of_uses_the_plugin_package_root(tmp_path):
    """A run inside a plugin package is filed under the plugin, not its parent repository."""
    plugins = tmp_path / 'plugins'
    plugin = plugins / 'alpha' / 'src'
    plugin.mkdir(parents=True)
    (plugin.parent / '.clacoto').mkdir()
    (plugin.parent / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    _git(plugins, 'init', '-q')

    assert missing._project_of(str(plugin)) == 'alpha'


def test_project_of_answers_nested_pyproject_worktree_and_plugins(tmp_path):
    """Real git: nested pyproject is not a project; worktree and plugin packages answer their own name."""
    repo = _real_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _commit(repo)

    assert missing._project_of(str(repo / 'backend' / 'src')) == 'repo'
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    (worktree / 'backend' / 'src').mkdir(parents=True)
    assert missing._project_of(str(worktree / 'backend' / 'src')) == worktree.name

    plugins = _real_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.clacoto').mkdir()
    (alpha / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.claude-plugin').mkdir()
    (beta / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "beta", "version": "0.1.0"}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _commit(plugins)

    assert missing._project_of(str(alpha / 'src')) == 'alpha'
    assert missing._project_of(str(beta / 'src')) == 'beta'


def _iso(stamp: float) -> str:
    """The ISO time of a transcript line from unix time — as Claude Code writes it."""
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


@pytest.fixture(autouse=True)
def _cache_to_tmp(tmp_path, monkeypatch):
    """The registry, journal and cwd under tmp_path; the switch is off, the session is fixed."""
    monkeypatch.setenv(missing.TOOL_MISSING_FILE_ENV, str(tmp_path / 'missing.jsonl'))
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / 'recipes.jsonl'))
    monkeypatch.delenv(missing.TOOL_MISSING_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-1')
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _registry(path: Path) -> list:
    """The registry lines as dictionaries — what was appended to the disk."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def _transcript(tmp_path, rows) -> Path:
    """A fabricated transcript: lines like in `~/.claude/projects/.../<session>.jsonl`."""
    path = tmp_path / 'session.jsonl'
    path.write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows), encoding='utf-8')
    return path


def _transcript_at(tmp_path, monkeypatch, rows):
    """The transcript is swapped: instead of searching `~/.claude` — a fabricated file."""
    path = _transcript(tmp_path, rows)
    monkeypatch.setattr(missing, 'claude_session_transcript_path', lambda session, cwd='': str(path))
    return path


def _record(steps, stamp=None, query='first step, send the callback again'):
    """An impressions journal record with steps — exactly what `tool_find_journal_add` passes."""
    return {'t': stamp if stamp is not None else time.time(), 'session': 's-1',
            'cwd': os.getcwd(), 'kind': 'chain', 'query': query, 'steps': steps}


def _miss(text, lexical='notify_send', score=0.04):
    return {'text': text, 'lexical': lexical, 'lexical_score': 3.2, 'reranker': None,
            'reranker_score': score, 'reranker_none': True, 'affinity_moved': False}
