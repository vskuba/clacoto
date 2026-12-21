"""The live-example model on a fake journal: one real chain, reconstructed steps named, everything scrubbed.

Search: live example chain tests, terminal cycle from journal, about live example extraction tests.
"""

import json
import re
from datetime import datetime, timezone

from clacoto.tool_.outcome.outcome_base import outcome_base_intent_id

from clacoto.tool_.tool_live_example import (_tool_live_example_step,
                                             tool_live_example_chain)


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


def test_a_different_wording_finds_the_same_tool_without_memory(tmp_path):
    """A later query with another wording finds the chosen tool; memory is not the answer."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    query = 'precheck stops before merge'
    _local(project, query, {
        'find_t': 1100.1, 'source': 'retro', 'reads': 0, 'queries': [query],
        'record': {'outcome': 'Precheck stops before merge', 'kind': 'own-code',
                   'do': ['found pkg.deploy_precheck by grepping src/'],
                   'queries': [query]}})
    chain = tool_live_example_chain(journal=_paraphrase_journal(project),
                                     retro=_paraphrase_retro(query))
    steps = {s['id']: s for s in chain['steps']}
    # The first search was weak; its top finding is not the tool the retro names.
    assert steps['search']['tool'] == 'pkg.gate_tool'
    assert steps['search']['verdict'] == 'weak'
    # The task is rebuilt from the retro text, which names the chosen tool explicitly.
    assert steps['task']['tool'] == 'pkg.deploy_precheck'
    assert steps['task']['reconstructed'] is True
    assert 'pkg.deploy_precheck' in steps['task']['text']
    # The later search is a different wording, no memory flag, and the same tool.
    assert steps['hit']['query'] == 'precheck' and steps['hit']['t'] == 2000.0
    assert steps['hit']['tool'] == 'pkg.deploy_precheck'
    assert steps['hit']['verdict'] == 'confident'
    assert steps['hit']['memory'] == 'none' and steps['hit']['same_query'] is False
    assert steps['memory']['draft'] is True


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


def test_the_landed_confidence_floor_decides_the_verdict():
    """A numeric confidence is clamped by the landed floors; no confidence keeps the stored word."""
    def step(payload):
        return _tool_live_example_step({'payload': payload})

    assert step({'steps': [{'lexical': 'a', 'confidence': 45.59, 'verdict': 'confident'}]})['verdict'] == 'none'
    assert step({'steps': [{'lexical': 'a', 'confidence': 67.0, 'verdict': 'confident'}]})['verdict'] == 'weak'
    assert step({'steps': [{'lexical': 'a', 'confidence': 90.0, 'verdict': 'confident'}]})['verdict'] == 'confident'
    assert step({'steps': [{'lexical': 'a', 'verdict': 'confident'}]})['verdict'] == 'confident'
    assert step({'steps': [{'lexical': 'a', 'weak': True}]})['verdict'] == 'weak'


def test_a_later_search_below_the_confidence_floor_is_not_found(tmp_path):
    """A stored confident hit with confidence below the weak floor is not this chain's hit."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    query = 'precheck stops before merge'
    _local(project, query, {
        'find_t': 1100.1, 'source': 'retro', 'reads': 0, 'queries': [query],
        'record': {'outcome': 'Precheck stops before merge', 'kind': 'own-code',
                   'do': ['found pkg.deploy_precheck by grepping src/'],
                   'queries': [query]}})
    journal = _paraphrase_journal(project)
    for event in journal:
        if event.get('kind') == 'find.show' and event.get('t') == 2000.0:
            event['payload']['steps'][0]['confidence'] = 45.59
    chain = tool_live_example_chain(journal=journal, retro=_paraphrase_retro(query))
    steps = {s['id']: s for s in chain['steps']}
    assert 'hit' not in steps


def test_captured_choices_and_the_chosen_outcome_come_from_the_journal(tmp_path):
    """The landed search hook captures choices and the agent's pick; the model reads both."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    query = 'precheck stops before merge'
    _local(project, query, {
        'find_t': 1100.1, 'source': 'retro', 'reads': 0, 'queries': [query],
        'record': {'outcome': 'Precheck stops before merge', 'kind': 'own-code',
                   'do': ['found pkg.deploy_precheck by grepping src/'],
                   'queries': [query]}})
    journal = _paraphrase_journal(project)
    first = next(event for event in journal
                 if event.get('kind') == 'find.show' and event.get('t') == 1000.0)
    first['payload']['search_id'] = 's1'
    first['payload']['choices'] = [
        {'tool': 'pkg.gate_tool', 'label': 'gate_tool', 'summary': 'Gate.', 'run': 'cct pkg.gate_tool'},
        {'tool': 'pkg.deploy_precheck', 'label': 'deploy_precheck',
         'summary': 'Precheck.', 'run': 'cct pkg.deploy_precheck'},
    ]
    journal.append({
        't': 1080.0, 'kind': 'find.choice', 'session': 'worker',
        'payload': {'search_id': 's1', 'query': query,
                    'outcome': 'chosen:pkg.deploy_precheck',
                    'tool': 'pkg.deploy_precheck', 'name': 'deploy_precheck',
                    'run': 'cct pkg.deploy_precheck'}})
    chain = tool_live_example_chain(journal=journal, retro=_paraphrase_retro(query))
    steps = {s['id']: s for s in chain['steps']}
    assert steps['rerank']['state'] == 'works'
    assert steps['rerank']['reconstructed'] is False
    assert steps['rerank']['choices'][0]['tool'] == 'pkg.gate_tool'
    assert steps['outcome']['state'] == 'works'
    assert steps['outcome']['outcome'] == 'chosen'
    assert steps['outcome']['tool'] == 'pkg.deploy_precheck'
    assert steps['outcome']['reconstructed'] is False


def test_a_newer_captured_choice_chain_beats_an_older_retro_loop(tmp_path):
    """A real choices capture is preferred over an older complete loop without one."""
    project = tmp_path / 'secretproj'
    project.mkdir()
    old_query = 'precheck stops before merge'
    _local(project, old_query, {
        'find_t': 1100.1, 'source': 'retro', 'reads': 0, 'queries': [old_query],
        'record': {'outcome': 'Precheck stops before merge', 'kind': 'own-code',
                   'do': ['found pkg.deploy_precheck by grepping src/'],
                   'queries': [old_query]}})
    journal = _paraphrase_journal(project)
    query = 'screenshot of a web page'
    show_t = 3000.0
    journal += [
        {'t': show_t - 0.1, 'kind': 'tool.find', 'session': 'card-new', 'cwd': str(project),
         'payload': {'query': query, 'hits': ['pkg.browser_capture'], 'n': 4,
                     'best': 1.0, 'weak': False}},
        {'t': show_t, 'kind': 'find.show', 'session': 'card-new', 'cwd': str(project),
         'payload': {'query': query, 'memory': 'none', 'search_id': 's-new',
                     'choices': [
                         {'tool': 'pkg.browser_capture', 'label': 'browser_capture',
                          'summary': 'Capture a page.', 'run': 'cct pkg.browser_capture'},
                         {'tool': 'pkg.web_shot', 'label': 'web_shot',
                          'summary': 'Take a screenshot.', 'run': 'cct pkg.web_shot'}],
                     'steps': [{'text': query, 'lexical': 'browser_capture',
                                'lexical_score': 21.16, 'confidence': 100.0,
                                'verdict': 'confident', 'ambiguous': True}]}},
        {'t': show_t + 80.0, 'kind': 'find.choice', 'session': 'card-new', 'cwd': str(project),
         'payload': {'search_id': 's-new', 'query': query, 'outcome': 'none_fit'}},
        {'t': show_t + 100.0, 'kind': 'tool.run', 'session': 'card-new', 'cwd': str(project),
         'payload': {'name': 'pkg.web_shot', 'via': 'cli'}},
    ]
    chain = tool_live_example_chain(journal=journal, retro=_paraphrase_retro(old_query))
    steps = {s['id']: s for s in chain['steps']}
    assert chain['query'] == query
    assert list(steps) == ['prompt', 'search', 'rerank', 'outcome', 'task']
    assert steps['rerank']['state'] == 'works'
    assert steps['rerank']['confidence'] == 100.0
    assert steps['rerank']['ambiguous'] is True
    assert steps['rerank']['choices'][1]['tool'] == 'pkg.web_shot'
    assert steps['outcome']['state'] == 'works'
    assert steps['outcome']['outcome'] == 'used_after_pick'
    assert steps['outcome']['rank'] == 2 and steps['outcome']['rank_1'] is False
    assert steps['outcome']['picked_from_list'] is True
    assert steps['outcome']['source'] == 'later_tool_run'
    assert 'none_fit' in steps['outcome']['note'] and 'later tool.run' in steps['outcome']['note']
    assert steps['outcome']['later_run']['choice'] == 2
    assert steps['task']['after_outcome'] is True and steps['task']['linked'] is True
    assert steps['task']['ran'] == 'pkg.web_shot'
    assert steps['task']['t'] == show_t + 100.0
    assert chain['reconstructed'] == ['prompt']


def test_a_later_choice_run_outside_the_link_window_is_not_linked(tmp_path):
    """The bounded window keeps an expired later run as none_fit, with the window note."""
    project = tmp_path / 'secretproj'
    (project / '.clacoto').mkdir(parents=True)
    journal = _choice_chain_journal(project, run_t=4000.0)
    chain = tool_live_example_chain(journal=journal)
    steps = {s['id']: s for s in chain['steps']}
    assert steps['outcome']['outcome'] == 'none_fit'
    assert steps['outcome']['state'] == 'partly'
    assert 'link window' in steps['outcome']['note']
    assert steps['task']['linked'] is False


def test_a_later_choice_run_in_another_session_is_not_linked(tmp_path):
    """The link window belongs to the searching session; another session's run does not link."""
    project = tmp_path / 'secretproj'
    (project / '.clacoto').mkdir(parents=True)
    journal = _choice_chain_journal(project, run_t=3100.0, run_session='other-session')
    chain = tool_live_example_chain(journal=journal)
    steps = {s['id']: s for s in chain['steps']}
    assert steps['outcome']['outcome'] == 'none_fit'
    assert steps['outcome']['state'] == 'works'
    assert 'task' not in steps


def _choice_chain_journal(project, *, run_t, run_session='card-new'):
    query = 'screenshot of a web page'
    show_t = 3000.0
    return [
        {'t': show_t, 'kind': 'find.show', 'session': 'card-new', 'cwd': str(project),
         'payload': {'query': query, 'memory': 'none', 'search_id': 's-chain',
                     'choices': [
                         {'tool': 'pkg.browser_capture', 'label': 'browser_capture',
                          'summary': 'Capture a page.', 'run': 'cct pkg.browser_capture'},
                         {'tool': 'pkg.web_shot', 'label': 'web_shot',
                          'summary': 'Take a screenshot.', 'run': 'cct pkg.web_shot'}],
                     'steps': [{'text': query, 'lexical': 'browser_capture',
                                'lexical_score': 21.16, 'confidence': 100.0,
                                'verdict': 'confident', 'ambiguous': True}]}},
        {'t': show_t + 80.0, 'kind': 'find.choice', 'session': 'card-new', 'cwd': str(project),
         'payload': {'search_id': 's-chain', 'query': query, 'outcome': 'none_fit'}},
        {'t': run_t, 'kind': 'tool.run', 'session': run_session, 'cwd': str(project),
         'payload': {'name': 'pkg.web_shot', 'via': 'cli'}},
    ]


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
                                'lexical_score': 12.5, 'confidence': 60.0,
                                'verdict': 'weak'}]}},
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


def _paraphrase_journal(project):
    cwd = str(project / '.claude' / 'worktrees' / 'card-gone')
    return [
        {'t': 999.9, 'kind': 'tool.find', 'session': 'card-a', 'cwd': cwd,
         'payload': {'query': 'precheck stops before merge',
                     'hits': ['pkg.gate_tool', 'pkg.deploy_precheck'], 'n': 4,
                     'best': 1.0, 'weak': False}},
        {'t': 1000.0, 'kind': 'find.show', 'session': 'card-a', 'cwd': cwd,
         'origin': 'dsh-subagent',
         'payload': {'query': 'precheck stops before merge', 'memory': 'similar',
                     'steps': [{'text': 'precheck stops before merge',
                                'lexical': 'gate_tool', 'lexical_score': 7.43,
                                'verdict': 'weak'}]}},
        {'t': 1100.0, 'kind': 'hook.timing', 'session': 'worker',
         'payload': {'event': 'Stop', 'total_ms': 6.0,
                     'timings': {'outcome_draft': 5.0, 'outcome': 1.0}}},
        # An unrelated later query also lands on the same tool; it must not be the hit.
        {'t': 1499.9, 'kind': 'tool.find', 'session': 'card-x', 'cwd': cwd,
         'payload': {'query': 'release checklist', 'hits': ['pkg.deploy_precheck'], 'n': 4,
                     'best': 1.0, 'weak': False}},
        {'t': 1500.0, 'kind': 'find.show', 'session': 'card-x', 'cwd': cwd,
         'payload': {'query': 'release checklist', 'memory': 'none',
                     'steps': [{'text': 'release checklist', 'lexical': 'deploy_precheck',
                                'lexical_score': 24.0, 'verdict': 'confident'}]}},
        # A search under an unattributed cwd is not this project's hit either.
        {'t': 1199.9, 'kind': 'tool.find', 'session': 'card-z',
         'cwd': str(project.parent / 'other-card'),
         'payload': {'query': 'precheck', 'hits': ['pkg.deploy_precheck'], 'n': 4,
                     'best': 1.0, 'weak': False}},
        {'t': 1200.0, 'kind': 'find.show', 'session': 'card-z',
         'cwd': str(project.parent / 'other-card'),
         'payload': {'query': 'precheck', 'memory': 'none',
                     'steps': [{'text': 'precheck', 'lexical': 'deploy_precheck',
                                'lexical_score': 24.0, 'verdict': 'confident'}]}},
        {'t': 1999.9, 'kind': 'tool.find', 'session': 'card-b', 'cwd': cwd,
         'payload': {'query': 'precheck', 'hits': ['pkg.deploy_precheck'], 'n': 4,
                     'best': 1.0, 'weak': False}},
        {'t': 2000.0, 'kind': 'find.show', 'session': 'card-b', 'cwd': cwd,
         'payload': {'query': 'precheck', 'memory': 'none',
                     'steps': [{'text': 'precheck', 'lexical': 'deploy_precheck',
                                'lexical_score': 24.0, 'verdict': 'confident'}]}},
    ]


def _paraphrase_retro(query):
    return [{'ts': 1100.0, 'card': 'card-a', 'session': 'worker', 'source': 'card',
             'project': '/home/secret/project',
             'items': {'searched_not_found': [{
                 'query': query,
                 'what_i_did_instead': 'found pkg.deploy_precheck by grepping src/'}]}}]


def _retro():
    return [{'ts': 1100.0, 'card': 'card-a', 'session': 'worker', 'source': 'card',
             'project': '/home/secret/project',
             'items': {'searched_not_found': [{
                 'query': 'demo need',
                 'what_i_did_instead': ('ran pkg.demo_tool on secretproj at /home/secret/project '
                                        'with {"api_key": "hunter2"} and saw https://example.com/x')}]}}]
