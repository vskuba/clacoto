"""Tests for synthetic journal marking: DSH card shells, board sessions, worktree probes.

Marked at the source (`tool_usage_log`) and judged at read time for old unmarked records
(`tool_usage_event_live`); the decisions report and the weak-query stats exclude them,
`--with-synthetic` / `with_synthetic=True` shows them. Every journal lives in `tmp_path`;
the console markers are set per test (the suite guard clears the launching console's own).
The explicit verification-probe opt-out (`CLACOTO_USAGE_PROBE=1`, `cct find --probe`) is
tested here too: a probe is marked synthetic at the source, a real session's search stays real.
"""
import json
import os

from clacoto.tool_.tool_usage import (tool_usage_journal_event_actor, tool_usage_event_live,
                                      tool_usage_log, tool_usage_synthetic_origin)
from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE,
                                                TOOL_USAGE_DECISION_FIX,
                                                tool_usage_decisions,
                                                tool_usage_decisions_pending)

NOW = 1_900_000_000
DAY = 86400
WORKTREE = '/home/user/proj/.claude/worktrees/dsh-card-1215-100552-8706'


def test_dsh_shell_env_marks_synthetic_at_source(tmp_path, monkeypatch):
    """A DSH shell session marks the journal record synthetic at the source."""
    path = str(tmp_path / 'u.jsonl')
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('DSH_SHELL', '1')
    monkeypatch.setenv('DSH_SESSION_ID', 'continuous-11111111-2222-3333-4444-555555555555')
    assert tool_usage_log('find', 'alpha', path, query='resolve git merge conflict markers',
                          hits=[], session='s1')
    row = json.loads((tmp_path / 'u.jsonl').read_text(encoding='utf-8'))
    assert row['synthetic'] is True and row['origin'] == 'dsh-subagent'
    assert not tool_usage_event_live(row)


def test_dsh_shell_beside_a_claude_console_is_live(tmp_path, monkeypatch):
    """A DSH shell beside a live Claude console session stays live, not synthetic."""
    path = str(tmp_path / 'u.jsonl')
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('DSH_SHELL', '1')
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
    tool_usage_log('find', 'alpha', path, query='real intent', hits=[], session='s1',
                   cwd=str(tmp_path))
    row = json.loads((tmp_path / 'u.jsonl').read_text(encoding='utf-8'))
    assert 'synthetic' not in row and 'origin' not in row
    assert tool_usage_event_live(row)


def test_board_session_marked_without_shell_env(tmp_path, monkeypatch):
    """A continuous board session id marks the record synthetic even without the shell env."""
    path = str(tmp_path / 'u.jsonl')
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('DSH_SHELL', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('DSH_SESSION_ID', 'continuous-11111111-2222-3333-4444-555555555555')
    tool_usage_log('find', 'alpha', path, query='rewrite git history remove secrets', hits=[])
    row = json.loads((tmp_path / 'u.jsonl').read_text(encoding='utf-8'))
    assert row['synthetic'] is True and row['origin'] == 'dsh-session'


def test_worktree_cwd_marked_at_source(tmp_path, monkeypatch):
    """A card worktree cwd marks the record synthetic at the source."""
    path = str(tmp_path / 'u.jsonl')
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('DSH_SHELL', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    tool_usage_log('find', 'alpha', path, query='probe', hits=[], session='demo-before',
                   cwd=WORKTREE)
    row = json.loads((tmp_path / 'u.jsonl').read_text(encoding='utf-8'))
    assert row['synthetic'] is True and row['origin'] == 'dsh-worktree'


def test_probe_env_flag_still_marks(tmp_path, monkeypatch):
    """The synthetic env flag marks a run record with origin probe."""
    path = str(tmp_path / 'u.jsonl')
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setenv('TOOL_USAGE_SYNTHETIC', '1')
    tool_usage_log('run', 'alpha', path, name='x', rc=0, session='s1')
    row = json.loads((tmp_path / 'u.jsonl').read_text(encoding='utf-8'))
    assert row['synthetic'] is True and row['origin'] == 'probe'


def test_old_records_judged_at_read_time():
    # No `synthetic` flag — the record alone decides: a board session id is a card, a
    # `dsh-*` worktree cwd is the agent's own checkout (Gap B), a plain session is live.
    """Old unmarked records are judged at read time by cwd and session id."""
    assert tool_usage_event_live({'kind': 'find', 'cwd': WORKTREE, 'session': 'demo-before'})
    assert not tool_usage_event_live({'kind': 'find', 'cwd': '/var/www/app',
                                      'session': 'continuous-afd67bff-682a-4076-a876-b2f58c6eaee3'})
    assert tool_usage_event_live({'kind': 'find', 'cwd': '/var/www/app',
                                  'session': 'c0adac9d-6090-4461-b577-321e76656e7b'})
    assert tool_usage_event_live({'kind': 'find', 'cwd': '/tmp/alpha'})       # session-less live intent
    assert tool_usage_synthetic_origin('', '/a/.claude/worktrees/dsh-x/sub') == 'dsh-worktree'
    assert tool_usage_synthetic_origin('', '/a/.claude/worktrees/other-card') == ''
    assert tool_usage_synthetic_origin('continuous-x', '') == 'dsh-session'
    assert tool_usage_synthetic_origin('s1', '/tmp/alpha') == ''


def test_actor_names_the_work_of_a_card_and_the_agent():
    """`tool_usage_journal_event_actor` splits live work by who did it: a card is a subagent, its
    probe is neither, the agent's own session in a `dsh-*` copy is the agent."""
    card = 'continuous-afd67bff-682a-4076-a876-b2f58c6eaee3'
    agent = 'c0adac9d-6090-4461-b577-321e76656e7b'
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': card, 'cwd': '/var/www/app'}) == 'subagent'
    assert tool_usage_journal_event_actor({'kind': 'run', 'session': 's1', 'cwd': '/var/www/app',
                                   'synthetic': True, 'origin': 'dsh-subagent'}) == 'subagent'
    assert tool_usage_journal_event_actor({'kind': 'run', 'session': 's1', 'cwd': '/var/www/app',
                                   'synthetic': True, 'origin': 'dsh-session'}) == 'subagent'
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': card, 'cwd': '/var/www/app',
                                   'synthetic': True, 'origin': 'probe'}) == ''
    assert tool_usage_journal_event_actor({'kind': 'run', 'session': agent, 'cwd': WORKTREE,
                                   'synthetic': True, 'origin': 'dsh-worktree'}) == 'agent'
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': agent, 'cwd': WORKTREE}) == 'agent'
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': 's1', 'cwd': '/tmp/alpha'}) == 'agent'
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': 's1', 'cwd': '/tmp/alpha',
                                   'synthetic': True, 'origin': 'probe'}) == ''
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': 's1', 'cwd': '/tmp/deploy_smoke_x'}) == ''
    assert tool_usage_journal_event_actor({'kind': 'find', 'session': 's1', 'cwd': '/tmp/alpha',
                                   'synthetic': True}) == ''
    assert tool_usage_event_live({'kind': 'find', 'session': agent, 'cwd': WORKTREE}) is True
    assert tool_usage_event_live({'kind': 'find', 'session': card, 'cwd': '/var/www/app'}) is False


def test_decisions_exclude_old_probe_records_and_with_synthetic_shows_them():
    """Decisions exclude old probe records by default; with_synthetic shows them."""
    probe = _find(NOW - DAY, 'resolve git merge conflict markers take one side',
                  session='demo-before', cwd='/tmp/deploy_smoke_abc')
    real = _find(NOW - DAY, 'send a fax to email', session='s1')
    crash = _run(NOW - DAY, 'pdf_.pdf_rotate', 70, session='demo-after', cwd='/tmp/deploy_smoke_abc')
    report = tool_usage_decisions([probe, real, crash], now=NOW)
    assert [d['kind'] for d in report['decisions']] == [TOOL_USAGE_DECISION_CREATE]
    assert report['decisions'][0]['title'] == 'send a fax to email'
    assert report['finds'] == {'total': 1, 'weak': 1, 'zero': 1}
    shown = tool_usage_decisions([probe, real, crash], now=NOW, with_synthetic=True)
    kinds = {d['kind'] for d in shown['decisions']}
    assert kinds == {TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_FIX}
    assert shown['finds']['total'] == 2


def test_pending_excludes_synthetic_unless_asked():
    """The pending summary excludes synthetic records unless with_synthetic is asked."""
    crash = _run(NOW - DAY, 'pdf_.pdf_rotate', 70, cwd='/tmp/deploy_smoke_abc')
    assert tool_usage_decisions_pending([crash], cache=False) == \
        '0 new tool decisions (create 0, improve 0, fix 0)'
    assert tool_usage_decisions_pending([crash], cache=False, with_synthetic=True) == \
        '1 new tool decisions (create 0, improve 0, fix 1)'


def test_pending_cache_keys_separate_the_synthetic_view():
    """The pending cache keys the synthetic view separately so one view never serves the other line."""
    crash = _run(NOW - DAY, 'pdf_.pdf_rotate', 70, cwd='/tmp/deploy_smoke_abc')
    # The same journal mtime under both views: the cache must not serve one view's line to the other.
    assert tool_usage_decisions_pending([crash], journal_mtime=123.0) == \
        '0 new tool decisions (create 0, improve 0, fix 0)'
    assert tool_usage_decisions_pending([crash], journal_mtime=123.0, with_synthetic=True) == \
        '1 new tool decisions (create 0, improve 0, fix 1)'
    assert tool_usage_decisions_pending([crash], journal_mtime=123.0) == \
        '0 new tool decisions (create 0, improve 0, fix 0)'


def test_usage_cli_excludes_synthetic_and_with_synthetic_shows(tmp_path, monkeypatch, capsys):
    """The usage CLI excludes synthetic records by default and shows them with --with-synthetic."""
    from clacoto.tool_.tool_usage import _main
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    # Isolate from the machine: installed extensions contribute real usage_signals and the
    # settled-decisions file carries live records; this test asserts an exact decisions list.
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions.tool_usage_decisions_signals', lambda: [])
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions.tool_usage_decisions_state_load',
                        lambda: {})
    journal = tmp_path / 'u.jsonl'
    probe = _find(NOW - DAY, 'resolve git merge conflict markers take one side',
                  session='demo-before', cwd='/tmp/deploy_smoke_abc')
    real = _find(NOW - DAY, 'send a fax to email', session='s1')
    journal.write_text('\n'.join(json.dumps(e) for e in (probe, real)) + '\n', encoding='utf-8')
    assert _main(['--file', str(journal), '--json']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['finds']['total'] == 1
    assert [d['title'] for d in report['decisions']] == ['send a fax to email']
    assert _main(['--file', str(journal), '--json', '--with-synthetic']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['finds']['total'] == 2
    # The probe's need has a ready tool the search is sure about: it is counted, not proposed.
    assert len(report['decisions']) + report['counts']['found'] == 2
    # The default summary (stats + weak table) excludes the probe query too.
    assert _main(['--file', str(journal), '--all-projects']) == 0
    out = capsys.readouterr().out
    assert 'Search: 1 queries' in out and 'resolve git merge conflict' not in out
    assert _main(['--file', str(journal), '--all-projects', '--with-synthetic']) == 0
    out = capsys.readouterr().out
    assert 'Search: 2 queries' in out


def test_probe_env_marks_synthetic_at_source(tmp_path, monkeypatch):
    """The explicit verification-probe marker `CLACOTO_USAGE_PROBE=1` — the search is marked
    synthetic at the source (`origin: probe`); the query text is never judged for intent."""
    path = str(tmp_path / 'u.jsonl')
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    tool_usage_log('find', 'alpha', path, query='verify the deposit tool', hits=[], session='s1',
                   cwd=str(tmp_path))
    row = json.loads((tmp_path / 'u.jsonl').read_text(encoding='utf-8'))
    assert row['synthetic'] is True and row['origin'] == 'probe'
    assert not tool_usage_event_live(row)


def test_probe_scope_sets_the_marker_and_restores(monkeypatch):
    """`tool_usage_scope_probe` sets `CLACOTO_USAGE_PROBE=1` inside the scope and restores the
    environment after it — the scope `cct find --probe` wraps the run in."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_PROBE_ENV, tool_usage_scope_probe
    assert TOOL_USAGE_PROBE_ENV == 'CLACOTO_USAGE_PROBE'
    monkeypatch.delenv(TOOL_USAGE_PROBE_ENV, raising=False)
    with tool_usage_scope_probe():
        assert os.environ[TOOL_USAGE_PROBE_ENV] == '1'
    assert TOOL_USAGE_PROBE_ENV not in os.environ


def test_find_probe_flag_marks_the_journal_record(tmp_path, monkeypatch, capsys):
    """`cct find --probe` — a verification probe: every find record of the run is synthetic at
    the source. Offline: the semantic encoder is switched off."""
    from clacoto.tool_.tool_find import tool_find_main as find_main
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    find_main(['--probe', 'deposit page'])
    rows = [json.loads(line) for line in
            (tmp_path / 'u.jsonl').read_text(encoding='utf-8').splitlines()]
    finds = [r for r in rows if r['kind'] == 'find']
    assert finds and all(r['synthetic'] is True and r['origin'] == 'probe' for r in finds)


def test_the_answer_command_settles_a_row_only_the_stats_page_holds(tmp_path, monkeypatch, capsys):
    """`--decisions --shown` lists the waiting rows of the page, `--decide` settles one and the page loses it."""
    from clacoto.tool_ import tool_stats, tool_usage_sections
    from clacoto.tool_.tool_usage import _main
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'decisions.json'))
    monkeypatch.setattr(tool_usage_sections, 'TOOL_USAGE_SECTIONS', {})
    monkeypatch.setattr(tool_usage_sections, 'TOOL_USAGE_SECTIONS_FLOORED', False)
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions.tool_usage_decisions_signals', lambda: [])
    journal = tmp_path / 'other.jsonl'
    journal.write_text('', encoding='utf-8')
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    report = tool_usage_decisions([_find(NOW - DAY, 'send a fax to email', session='s', cwd='/var/www/app')],
                                  [], [], {}, now=NOW, light=False)
    row = report['decisions'][0]
    foreign = {**row, 'id': 'f' * 12, 'project_names': ['elsewhere']}
    report['decisions'].append(foreign)
    model = {'version': tool_stats.TOOL_STATS_MODEL_VERSION, 'meta': {'projects': ['app']}, 'sections': [{'id': 'retro', 'decisions': report}]}
    written = []
    monkeypatch.setattr(tool_stats, 'tool_stats_model_stored', lambda: model)
    monkeypatch.setattr(tool_stats, '_tool_stats_atomic_write', lambda path, text: written.append(text))
    assert _main(['--decisions', '--shown', '--json']) == 0
    assert [one['id'] for one in json.loads(capsys.readouterr().out)['decisions']] == [row['id']]
    assert _main(['--decide', row['id'], 'reject', '--note', 'no use']) == 0
    assert 'reject ' + row['id'] in capsys.readouterr().out
    assert [one['id'] for one in json.loads(written[0])['sections'][0]['decisions']['decisions']] == ['f' * 12]
    assert _main(['--decide', 'e' * 12, 'reject']) == 2


def _find(t, query, project='alpha', session='s1', hits=(), best=0.0, cwd='/tmp/alpha'):
    return {'t': t, 'kind': 'find', 'project': project, 'session': session,
            'cwd': cwd, 'query': query, 'hits': list(hits), 'n': len(hits),
            'best': best, 'weak': True}


def _run(t, name, rc, project='alpha', session='s1', cwd='/tmp/alpha'):
    return {'t': t, 'kind': 'run', 'project': project, 'session': session,
            'cwd': cwd, 'name': name, 'rc': rc, 'sec': 0.1}
