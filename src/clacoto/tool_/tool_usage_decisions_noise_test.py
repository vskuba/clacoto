"""Tests for the tool-decisions noise filters on synthetic journals.

One group per rule: synthetic-event exclusion, the junk-query filter, the project topic check,
the shown-but-never-run sibling ratio / by-design rarity, the bench/test/fixture shown-not-run guard,
the crash-vs-refusal split, and the naming grammar. Generic phrases and a fixed clock keep the
recency deterministic; the thresholds mirror the live-journal analysis in docs/guide/project_usage.md §6.
"""
from pathlib import Path

from clacoto.tool_.tool_usage import (tool_usage_event_live, tool_usage_is_crash,
                                      tool_usage_log, tool_usage_synthetic_scope,
                                      TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SYNTHETIC_ENV)
from clacoto.tool_.tool_usage_decisions import (
    TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_FIX, TOOL_USAGE_DECISION_IMPROVE,
    tool_usage_decisions)

NOW = 1_900_000_000
DAY = 86400


# ── Rule 1: synthetic events are not evidence ──────────────────────────────────────────────

def test_synthetic_marked_find_and_run_are_excluded():
    events = [_find(NOW - DAY, 'send a fax to email', session='s1', synthetic=True),
              _find(NOW - DAY, 'fax to email', session='s2', synthetic=True),
              _run(NOW - DAY, 'pdf_.pdf_rotate', 70, session='s1', synthetic=True)]
    assert _report(events)['decisions'] == []


def test_synthetic_marker_written_at_source(tmp_path, monkeypatch):
    """The synthetic env flag marks the record at write time; clearing it leaves the next record live."""
    path = str(tmp_path / 'usage.jsonl')
    monkeypatch.setenv('TOOL_USAGE_OFF', '0')
    monkeypatch.delenv(TOOL_USAGE_PROBE_ENV, raising=False)
    monkeypatch.setenv(TOOL_USAGE_SYNTHETIC_ENV, '1')
    tool_usage_log('find', 'alpha', path, query='probe', session='s1', cwd=str(tmp_path))
    monkeypatch.delenv(TOOL_USAGE_SYNTHETIC_ENV)
    # An explicit live cwd: the suite may run from a card worktree, whose cwd is synthetic by rule.
    tool_usage_log('find', 'alpha', path, query='real', session='s1', cwd=str(tmp_path))
    import json
    rows = [json.loads(line) for line in tmp_path.joinpath('usage.jsonl').read_text().splitlines()]
    assert rows[0]['synthetic'] is True and 'synthetic' not in rows[1]


def test_synthetic_scope_sets_and_restores_env(monkeypatch):
    monkeypatch.delenv(TOOL_USAGE_SYNTHETIC_ENV, raising=False)
    import os
    with tool_usage_synthetic_scope():
        assert os.environ[TOOL_USAGE_SYNTHETIC_ENV] == '1'
    assert TOOL_USAGE_SYNTHETIC_ENV not in os.environ


def test_session_less_real_intent_is_kept():
    # The live journal shows real intents without a session id; a blanket no-session rule
    # would drop them. With project affinity and content words, a session-less query survives.
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello greeting'}]
    events = [_find(NOW - DAY, 'demo hello world', session=''),
              _find(NOW - DAY, 'demo hello', session='')]
    creates = _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1


def test_session_less_probe_noise_is_dropped():
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello greeting'}]
    events = [_find(NOW - DAY, '...', session=''),                 # junk
              _find(NOW - DAY, 'mermaid diagram node', session='')]  # foreign topic
    report = _report(events, inventory)
    assert _by_kind(report, TOOL_USAGE_DECISION_CREATE) == []
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_event_live_predicate():
    assert tool_usage_event_live({'session': 's1'}) is True
    assert tool_usage_event_live({}) is True                       # session-less is not blanket-dead
    assert tool_usage_event_live({'synthetic': True, 'session': 's1'}) is False


# ── Rule 2: the junk-query filter ──────────────────────────────────────────────────────────

def test_junk_queries_never_become_create():
    for junk in ('...', 'db', 'a', '"..."'):
        events = [_find(NOW - DAY, junk, session='s1'), _find(NOW - DAY, junk, session='s2')]
        assert _by_kind(_report(events), TOOL_USAGE_DECISION_CREATE) == [], junk


def test_single_token_query_is_junk():
    events = [_find(NOW - DAY, 'screenshot', session='s1'),
              _find(NOW - DAY, 'screenshot', session='s2')]
    assert _by_kind(_report(events), TOOL_USAGE_DECISION_CREATE) == []


def test_two_token_real_query_is_not_junk():
    events = [_find(NOW - DAY, 'send a fax to email', session='s1'),
              _find(NOW - DAY, 'fax to email', session='s2')]
    assert len(_by_kind(_report(events), TOOL_USAGE_DECISION_CREATE)) == 1


def test_junk_signal_is_dropped():
    signals = [{'source': 'r', 'ts': NOW - DAY, 'kind': 'searched_not_found',
                'query': 'db', 'session': 's1', 'project': 'alpha'}]
    assert _by_kind(_report([], signals=signals), TOOL_USAGE_DECISION_CREATE) == []


# ── Rule 3: the project topic check ─────────────────────────────────────────────────────────

def test_foreign_topic_cluster_is_dropped():
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello greeting'}]
    events = [_find(NOW - DAY, 'mermaid diagram node color', session='s1'),
              _find(NOW - DAY, 'mermaid node color', session='s2')]
    report = _report(events, inventory)
    assert _by_kind(report, TOOL_USAGE_DECISION_CREATE) == []
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_on_topic_cluster_is_kept():
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello greeting'}]
    events = [_find(NOW - DAY, 'demo hello world', session='s1'),
              _find(NOW - DAY, 'demo hello', session='s2')]
    assert len(_by_kind(_report(events, inventory), TOOL_USAGE_DECISION_CREATE)) == 1


def test_generic_word_alone_is_not_affinity():
    # 'page' appears in the inventory summary but is a generic word: a query whose only
    # overlap is 'page' is not about this project's tools.
    inventory = [{'module': 'demo_.demo_shot', 'summary': 'capture the page'}]
    events = [_find(NOW - DAY, 'color node page theme', session='s1'),
              _find(NOW - DAY, 'node page theme', session='s2')]
    report = _report(events, inventory)
    assert _by_kind(report, TOOL_USAGE_DECISION_CREATE) == []
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_distinctive_word_gives_affinity():
    inventory = [{'module': 'demo_.demo_shot', 'summary': 'capture the page'}]
    events = [_find(NOW - DAY, 'demo capture shot', session='s1'),
              _find(NOW - DAY, 'demo shot', session='s2')]
    assert len(_by_kind(_report(events, inventory), TOOL_USAGE_DECISION_CREATE)) == 1


def test_topic_check_skipped_without_inventory():
    """Without an inventory the topic check is skipped and the create stays."""
    events = [_find(NOW - DAY, 'send a fax to email', session='s1'),
              _find(NOW - DAY, 'fax to email', session='s2')]
    assert len(_by_kind(_report(events, inventory=None), TOOL_USAGE_DECISION_CREATE)) == 1


def test_foreign_signal_create_is_filtered():
    """A foreign-signal create is filtered out of the decision."""
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello greeting'}]
    signals = [{'source': 'r', 'ts': NOW - DAY, 'kind': 'searched_not_found',
                'query': 'send a fax to email', 'session': 's1', 'project': 'alpha'}]
    assert _by_kind(_report([], inventory, signals=signals), TOOL_USAGE_DECISION_CREATE) == []


# ── Rule 4: shown-but-never-run needs a sibling ratio or by-design rarity ──────────────────

def test_healthy_family_suppresses_shown_never_run():
    inventory = [{'module': 'release_.release_branch', 'summary': 'delete the branch'},
                 {'module': 'release_.release_', 'summary': 'release the package'}]
    events = [_find(NOW - DAY, 'release branch', hits=['release_.release_branch'], session='s1'),
              _find(NOW - DAY, 'release branch', hits=['release_.release_branch'], session='s2'),
              _find(NOW - DAY, 'release package', hits=['release_.release_'], session='s1'),
              _find(NOW - DAY, 'release package', hits=['release_.release_'], session='s2'),
              _run(NOW - DAY, 'release_.release_', 0, session='s1'),
              _run(NOW - 2 * DAY, 'release_.release_', 0, session='s2'),
              _run(NOW - 3 * DAY, 'release_.release_', 0, session='s3')]
    # siblings run 3 >= shown 2 over a mature window: the family converts, a rare alternative
    assert _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_IMPROVE) == []


def test_under_run_family_keeps_shown_never_run():
    inventory = [{'module': 'release_.release_branch', 'summary': 'delete the branch'},
                 {'module': 'release_.release_', 'summary': 'release the package'}]
    events = [_find(NOW - DAY, 'release branch', hits=['release_.release_branch'], session='s1'),
              _find(NOW - 2 * DAY, 'release branch', hits=['release_.release_branch'], session='s2'),
              _find(NOW - 3 * DAY, 'release branch', hits=['release_.release_branch'], session='s3'),
              _find(NOW - DAY, 'release package', hits=['release_.release_'], session='s1'),
              _find(NOW - DAY, 'release package', hits=['release_.release_'], session='s2'),
              _find(NOW - DAY, 'release package', hits=['release_.release_'], session='s3'),
              _run(NOW - DAY, 'release_.release_', 0, session='s1'),
              _find(NOW - 2 * DAY, 'release package', hits=['release_.release_'], session='s2'),
              _find(NOW - 3 * DAY, 'release package', hits=['release_.release_'], session='s3')]
    # siblings run 1 < shown 7 over a mature window: the family does not convert — a defect stands
    improves = _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_IMPROVE)
    assert [d['key'] for d in improves] == ['release_.release_branch']


def test_rare_by_design_declaration_suppresses(tmp_path):
    module = tmp_path / 'release_branch.py'
    module.write_text('"""Delete the branch after a release.\n\nRare: a one-off cleanup, not a routine step.\n"""\n',
                      encoding='utf-8')
    inventory = [{'module': 'release_.release_branch', 'summary': 'delete the branch',
                  'path': str(module)}]
    events = [_find(NOW - DAY, 'release branch', hits=['release_.release_branch'], session='s1'),
              _run(NOW - 2 * DAY, 'other_.other_x', 0, session='s2'),
              _run(NOW - 3 * DAY, 'other_.other_x', 0, session='s3')]
    assert _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_IMPROVE) == []


# ── Rule 5: a bench / test / fixture shown never run is not an improve ───────────────────

def test_non_tools_shown_never_run_are_not_improves():
    """A bench, a test or a fixture shown and never run makes no proposal: it is not a tool."""
    for module in ('demo_.demo_bench', 'demo_.demo_test', 'demo_.fixture_data'):
        inventory = [{'module': module, 'summary': 'x'}]
        events = [_find(NOW - i * DAY, 'bench query', hits=[module], session=f's{i}')
                  for i in range(1, 4)]
        assert _by_kind(_report(events + [_run(NOW - DAY, 'other_.other_x', 0),
                                          _run(NOW - 2 * DAY, 'other_.other_x', 0)], inventory),
                        TOOL_USAGE_DECISION_IMPROVE) == [], module


def test_bench_shown_never_run_is_not_an_improve():
    inventory = [{'module': 'demo_.demo_bench', 'summary': 'bench'}]
    events = [_find(NOW - DAY, 'bench query', hits=['demo_.demo_bench'], session='s1')]
    assert _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_IMPROVE) == []


# ── Rule 6: crash = rc 70 / a crashing signal / a declared code; stops and refusals are not ──

def test_refusal_codes_are_not_crashes():
    for rc in (1, 2, 3, 4, 5, 6, 10, 23, 120):
        events = [_run(NOW - DAY, 'pdf_.pdf_rotate', rc, session='s1'),
                  _run(NOW - DAY, 'pdf_.pdf_rotate', rc, session='s2')]
        assert _by_kind(_report(events), TOOL_USAGE_DECISION_FIX) == [], rc


def test_rc70_and_signals_are_crashes():
    for rc in (70, 137, -9, -11, -6):
        events = [_run(NOW - DAY, 'pdf_.pdf_rotate', rc, session='s1'),
                  _run(NOW - DAY, 'pdf_.pdf_rotate', rc, session='s2')]
        assert len(_by_kind(_report(events), TOOL_USAGE_DECISION_FIX)) == 1, rc


def test_stopped_runs_open_no_fix_proposal():
    """SIGTERM, SIGINT, SIGHUP and timeout stops are not crashes and never propose a fix."""
    for rc in (-15, 143, -2, 130, -1, 129, 124):
        events = [_run(NOW - DAY, 'pdf_.pdf_rotate', rc, session='s1'),
                  _run(NOW - DAY, 'pdf_.pdf_rotate', rc, session='s2')]
        assert _by_kind(_report(events), TOOL_USAGE_DECISION_FIX) == [], rc


def test_declared_crash_code_makes_a_refusal_a_crash(tmp_path):
    module = tmp_path / 'pdf_rotate.py'
    module.write_text('"""Rotate a pdf.\n\nCrash codes: 3\n"""\n', encoding='utf-8')
    inventory = [{'module': 'pdf_.pdf_rotate', 'summary': 'rotate', 'path': str(module)}]
    events = [_run(NOW - DAY, 'pdf_.pdf_rotate', 3, session='s1'),
              _run(NOW - DAY, 'pdf_.pdf_rotate', 3, session='s2')]
    assert len(_by_kind(_report(events, inventory), TOOL_USAGE_DECISION_FIX)) == 1


def test_declared_usage_and_no_result_codes_are_not_crashes(tmp_path):
    """Declared usage / no-result codes are working answers, not crashes."""
    module = tmp_path / 'demo_tool.py'
    module.write_text('"""Demo.\n\nCrash codes: 70\nUsage codes: 1, 2\n'
                      'No-result codes: 3\nRefusal codes: 4\n"""\n', encoding='utf-8')
    inventory = [{'module': 'demo_.demo_tool', 'summary': 'demo', 'path': str(module)}]
    for rc in (1, 2, 3, 4):
        events = [_run(NOW - DAY, 'demo_.demo_tool', rc, session='s1'),
                  _run(NOW - DAY, 'demo_.demo_tool', rc, session='s2')]
        assert _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_FIX) == [], rc
    events = [_run(NOW - DAY, 'demo_.demo_tool', 70, session='s1'),
              _run(NOW - DAY, 'demo_.demo_tool', 70, session='s2')]
    assert len(_by_kind(_report(events, inventory), TOOL_USAGE_DECISION_FIX)) == 1


def test_is_crash_predicate():
    assert tool_usage_is_crash(70) and tool_usage_is_crash(137) and tool_usage_is_crash(-9)
    assert tool_usage_is_crash(-11) and tool_usage_is_crash(-6)
    assert not tool_usage_is_crash(0) and not tool_usage_is_crash(1) and not tool_usage_is_crash(3)
    # Stopped from outside by a person or a time limit is not a crash.
    for rc in (-15, 143, -2, 130, -1, 129, 124):
        assert not tool_usage_is_crash(rc), rc
    assert tool_usage_is_crash(3, crash_codes={3})
    assert not tool_usage_is_crash(None)


def test_audited_verdict_codes_are_not_crashes():
    """The crash audit flagged these as overcounted: the fleet tool's success-with-findings
    code 10 and the CircleCI verdict codes 3/4/5 (plus the release refusal 2). The split must
    read them as answers, not defects — their real docstrings document them as exit codes, not
    crash codes — while a genuine traceback (70) on the same tool is still a fix decision."""
    layer = Path(__file__).resolve().parent.parent          # src/clacoto
    inventory = [
        {'module': 'rabbitmq_.rabbitmq_fleet', 'summary': 'queue overview',
         'path': str(layer / 'rabbitmq_/rabbitmq_fleet.py')},
        {'module': 'circleci_.circleci_watch', 'summary': 'watch ci',
         'path': str(layer / 'circleci_/circleci_watch.py')},
        {'module': 'circleci_.circleci_board', 'summary': 'ci board',
         'path': str(layer / 'circleci_/circleci_board.py')},
        {'module': 'circleci_.circleci_release', 'summary': 'tag release',
         'path': str(layer / 'circleci_/circleci_release.py')},
    ]
    verdicts = [('rabbitmq_.rabbitmq_fleet', 10),
                ('circleci_.circleci_watch', 3), ('circleci_.circleci_watch', 4),
                ('circleci_.circleci_board', 3), ('circleci_.circleci_board', 4),
                ('circleci_.circleci_board', 5),
                ('circleci_.circleci_release', 2), ('circleci_.circleci_release', 3),
                ('circleci_.circleci_release', 4), ('circleci_.circleci_release', 5)]
    for module, rc in verdicts:
        events = [_run(NOW - DAY, module, rc, session='s1'),
                  _run(NOW - DAY, module, rc, session='s2')]
        assert _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_FIX) == [], (module, rc)
    # a real traceback on one of the same tools is still a crash, not swept away by the filter
    events = [_run(NOW - DAY, 'circleci_.circleci_watch', 70, session='s1'),
              _run(NOW - DAY, 'circleci_.circleci_watch', 70, session='s2')]
    assert len(_by_kind(_report(events, inventory), TOOL_USAGE_DECISION_FIX)) == 1


# ── Rule 7: suggested names follow the naming grammar, or are omitted ──────────────────────

def test_suggested_name_is_object_only_and_starts_with_folder_word():
    events = [_find(NOW - DAY, 'send a fax to email', session='s1'),
              _find(NOW - DAY, 'fax to email', session='s2')]
    create = _by_kind(_report(events, light=False), TOOL_USAGE_DECISION_CREATE)[0]
    suggest = create['suggest']
    assert suggest['name'] == 'fax_email'                       # the action 'send' is dropped
    assert 'send' not in suggest['name']
    namespace = suggest['place'].split('/')[-2].rstrip('_')
    assert suggest['name'].split('_')[0] == namespace           # file starts with the folder word


def test_suggested_name_omitted_when_only_actions():
    events = [_find(NOW - DAY, 'run check', session='s1'),
              _find(NOW - DAY, 'run check', session='s2')]
    create = _by_kind(_report(events, search=lambda query, limit: [], light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert create['suggest'] == {}


def test_no_nonsense_doubled_name():
    events = [_find(NOW - DAY, 'count error issue', session='s1'),
              _find(NOW - DAY, 'count error issue', session='s2')]
    create = _by_kind(_report(events, search=lambda query, limit: [], light=False), TOOL_USAGE_DECISION_CREATE)[0]
    name = create['suggest'].get('name', '')
    assert name == 'error_issue'                                # full object words, action dropped
    assert name != 'task_task' and 'count' not in name          # no fallback, no truncated stem


def _find(t, query, project='alpha', session='s1', hits=(), best=0.0, synthetic=False):
    row = {'t': t, 'kind': 'find', 'project': project, 'session': session,
           'cwd': f'/tmp/{project}', 'query': query, 'hits': list(hits), 'n': len(hits),
           'best': best, 'weak': True}
    if synthetic:
        row['synthetic'] = True
    return row


def _run(t, name, rc, project='alpha', session='s1', synthetic=False):
    row = {'t': t, 'kind': 'run', 'project': project, 'session': session,
           'cwd': f'/tmp/{project}', 'name': name, 'rc': rc, 'sec': 0.1}
    if synthetic:
        row['synthetic'] = True
    return row


def _report(events, inventory=None, signals=None, state=None, **kw):
    kw.setdefault('now', NOW)
    kw.setdefault('days', 0)
    return tool_usage_decisions(events, inventory, signals, state, **kw)


def _by_kind(report, kind):
    return [d for d in report['decisions'] if d['kind'] == kind]
