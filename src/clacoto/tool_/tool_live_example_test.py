"""The live-example model on a fake journal: one real chain, reconstructed steps named, everything scrubbed.

Search: live example chain tests, terminal cycle from journal, about live example extraction tests.
"""

import json
import re
from datetime import datetime, timezone

from clacoto.tool_.outcome.outcome_base import outcome_base_intent_id

from clacoto.tool_.tool_live_example import tool_live_example_chain


def test_chain_reads_search_retro_memory_and_the_later_hit(tmp_path):
    """The complete chain reads search, retro, memory and the later hit, scrubbed."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    _local(project, 'demo need', {
        'find_t': 1100.1, 'source': 'retro', 'reads': 1, 'queries': ['demo need'],
        'record': {'outcome': 'Demo need', 'kind': 'own-code',
                   'do': ['ran pkg.demo_tool at /home/secret/project'],
                   'look': ['/home/secret/project/file.py']}})
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc).timestamp()
    chain = tool_live_example_chain(journal=_journal(project), retro=_retro(), now=now)
    assert chain['ok']
    assert chain['query'] == 'demo need'
    assert chain['project'] == '<project>'
    assert chain['reconstructed'] == ['prompt', 'rerank', 'outcome']
    assert re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', chain['captured'])
    steps = {s['id']: s for s in chain['steps']}
    assert list(steps) == ['prompt', 'search', 'rerank', 'task', 'outcome', 'retro', 'memory',
                           'hit']
    # The prompt is never journaled; the rest are real records.
    assert steps['prompt']['text'] == 'demo need' and steps['prompt']['reconstructed'] is True
    # The probe row is not the search: the real row is the one the card saw.
    assert steps['search']['t'] == 1000.0
    assert steps['search']['tool'] == 'pkg.demo_tool'
    assert steps['search']['weight'] == 12.5
    assert steps['search']['n'] == 4 and steps['search']['best'] == 1.0
    assert steps['search']['weak'] is False and steps['search']['reconstructed'] is False
    # The matching tool.run is real; its command body is not in the journal, so the retro text
    # is the only description carried beside it.
    assert steps['task']['tool'] == 'pkg.demo_tool' and steps['task']['via'] == 'cli'
    assert steps['task']['reconstructed'] is False
    assert steps['rerank']['state'] == 'planned' and steps['rerank']['reconstructed'] is True
    assert steps['rerank']['choices'][0]['tool'] == 'pkg.demo_tool'
    assert steps['outcome']['outcome'] == 'chosen'
    assert steps['outcome']['tool'] == 'pkg.demo_tool'
    assert steps['outcome']['source'] == 'next_tool_call'
    assert steps['retro']['hook'] == 'Stop'
    assert steps['retro']['stop']['total_ms'] == 6.0
    assert steps['memory']['outcome'] == 'Demo need'
    assert steps['memory']['outcome_kind'] == 'own-code'
    assert steps['memory']['draft'] is True and steps['memory']['trusted'] is False
    assert steps['memory']['source'] == 'retro' and steps['memory']['reads'] == 1
    assert steps['hit']['memory'] == 'draft' and steps['hit']['same_query'] is True
    assert steps['hit']['tool'] == 'pkg.demo_tool' and steps['hit']['weight'] == 10.2
    # Privacy: secrets, paths, URLs and the project name never leave the model.
    blob = json.dumps(chain, ensure_ascii=False)
    for secret in ('hunter2', '/home/secret', 'https://example.com', 'secretproj'):
        assert secret not in blob, secret


def test_a_missing_matching_tool_run_marks_the_task_step_reconstructed(tmp_path):
    """A missing matching tool.run is marked reconstructed rather than invented."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    _local(project, 'demo need', {
        'find_t': 1100.1, 'source': 'retro', 'reads': 0, 'queries': ['demo need'],
        'record': {'outcome': 'Demo need', 'kind': 'own-code',
                   'do': ['ran pkg.demo_tool'], 'queries': ['demo need']}})
    chain = tool_live_example_chain(journal=_journal(project, with_tool_run=False),
                                     retro=_retro())
    steps = {s['id']: s for s in chain['steps']}
    assert steps['task']['reconstructed'] is True
    assert steps['task']['tool'] == 'pkg.demo_tool'
    assert 'pkg.demo_tool' in steps['task']['text']
    assert 'task' in chain['reconstructed']
    assert chain['reconstructed'] == ['prompt', 'rerank', 'task', 'outcome']


def test_a_trusted_record_answers_the_later_hit_and_marks_the_step_trusted(tmp_path):
    """A trusted record answers the later hit and the memory step says trusted."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    _trusted(project, 'demo need', {
        'outcome': 'Demo need', 'kind': 'own-code', 'do': ['ran pkg.demo_tool'],
        'queries': ['demo need']})
    chain = tool_live_example_chain(journal=_journal(project), retro=_retro())
    steps = {s['id']: s for s in chain['steps']}
    assert steps['memory']['trusted'] is True and steps['memory']['draft'] is False
    assert steps['hit']['memory'] == 'draft'


def test_no_chain_is_an_honest_empty_model(tmp_path):
    """An empty journal and retro answer an honest empty model."""
    chain = tool_live_example_chain(journal=[], retro=[], now=1797768000)
    assert chain['ok'] is False
    assert chain['steps'] == []
    assert chain['reconstructed'] == []


def _local(project, query, state):
    path = project / '.clacoto' / 'memory' / 'local' / (outcome_base_intent_id(query) + '.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding='utf-8')


def _trusted(project, query, record):
    path = project / '.clacoto' / 'memory' / (outcome_base_intent_id(query) + '.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding='utf-8')


def _journal(project, *, with_tool_run=True, with_hit=True):
    # A deleted card worktree: the model must still resolve the main project root.
    cwd = str(project / '.claude' / 'worktrees' / 'card-gone')
    events = [
        {'t': 999.9, 'kind': 'tool.find', 'session': 'card-a', 'cwd': cwd,
         'payload': {'query': 'demo need', 'hits': ['pkg.demo_tool'], 'n': 4,
                     'best': 1.0, 'weak': False}},
        {'t': 1000.0, 'kind': 'find.show', 'session': 'card-a', 'cwd': cwd,
         'synthetic': True, 'origin': 'dsh-subagent',
         'payload': {'query': 'demo need', 'memory': 'none',
                     'steps': [{'text': 'demo need', 'lexical': 'demo_tool',
                                'lexical_score': 12.5, 'verdict': 'confident'}]}},
        # A probe row with the same query sits later and must be ignored.
        {'t': 1002.0, 'kind': 'find.show', 'session': 'card-a', 'cwd': cwd,
         'synthetic': True, 'origin': 'probe',
         'payload': {'query': 'demo need', 'memory': 'none',
                     'steps': [{'text': 'demo need', 'lexical': 'probe_tool',
                                'lexical_score': 99.0, 'verdict': 'confident'}]}},
        {'t': 1100.0, 'kind': 'hook.timing', 'session': 'worker',
         'payload': {'event': 'Stop', 'total_ms': 6.0,
                     'timings': {'outcome_draft': 5.0, 'outcome': 1.0}}},
    ]
    if with_tool_run:
        events.append({'t': 1050.0, 'kind': 'tool.run', 'session': 'worker', 'cwd': str(project),
                       'payload': {'name': 'pkg.demo_tool', 'src': 'bash', 'via': 'cli'}})
    if with_hit:
        events += [
            {'t': 1999.9, 'kind': 'tool.find', 'session': 'card-b', 'cwd': cwd,
             'payload': {'query': 'demo need', 'hits': ['pkg.demo_tool'], 'n': 4,
                         'best': 1.0, 'weak': False}},
            {'t': 2000.0, 'kind': 'find.show', 'session': 'card-b', 'cwd': cwd,
             'payload': {'query': 'demo need', 'memory': 'draft',
                         'steps': [{'text': 'demo need', 'lexical': 'demo_tool',
                                    'lexical_score': 10.2, 'verdict': 'confident'}]}},
        ]
    return events


def _retro():
    return [{'ts': 1100.0, 'card': 'card-a', 'session': 'worker', 'source': 'card',
             'project': '/home/secret/project',
             'items': {'searched_not_found': [{
                 'query': 'demo need',
                 'what_i_did_instead': ('ran pkg.demo_tool on secretproj at /home/secret/project '
                                        'with {"api_key": "hunter2"} and saw https://example.com/x')}]}}]
