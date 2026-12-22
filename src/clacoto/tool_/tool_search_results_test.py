"""The search-results reference cases: real records, exact marks and no local reranker.

Search: search results cases tests, search terminal formats, reference frames structure.
"""

from clacoto.tool_.tool_search_results import tool_search_results_cases


def test_cases_cover_every_search_display_and_the_agent_rerank():
    """Every requested display is one case, with the live-looking marks and the captured rerank."""
    cases = {case['id']: case for case in _cases()['cases']}
    assert list(cases) == ['found', 'weak', 'not-found', 'memory', 'chain', 'source-tags',
                           'more', 'by-meaning', 'hook-points', 'gate', 'rerank', 'none-fits']
    assert _rows(cases['found']) == ['TOOL SEARCH  [FOUND]  "demo query"',
                                     '  ◼◼◼◼◼◼◼◼◼◼  100%  demo_tool']
    assert _rows(cases['weak']) == ['TOOL SEARCH  [NOT SURE]  "legacy query"',
                                    '  ◼◼◼◼◼◼◼◻◻◻  67%  legacy_tool']
    assert _rows(cases['not-found']) == [
        'TOOL SEARCH  [NOT FOUND]  "headless chrome screenshot of a page with console errors"']
    assert _rows(cases['chain'])[-1] == 'TOOL SEARCH  step 2/2  [NOT FOUND]  "do b"'
    assert _rows(cases['more']) == ['  9 more — `--all`']
    assert 'Settings → Search & memory' in cases['not-found']['note']
    assert cases['rerank']['state'] == 'works'
    assert any('1. demo_tool' in row for row in _rows(cases['rerank']))
    assert not any('Outcome: chosen' in row for row in _rows(cases['rerank']))
    assert cases['none-fits']['state'] == 'works'
    assert 'UserPromptSubmit' in cases['hook-points']['title']
    assert 'PostToolUse:Bash' in cases['hook-points']['title']
    # The agent-as-reranker wording is here; the removed local llama.cpp reranker is not.
    blob = str(cases).lower()
    assert 'llama' not in blob and 'local reranker' not in blob
    assert 'rerank' in blob


def test_an_empty_journal_still_answers_the_reference_shape():
    """With no records the cases keep their documented shapes and never claim a live capture."""
    data = tool_search_results_cases(journal=[], now=1797768000)
    cases = {case['id']: case for case in data['cases']}
    assert data['ok'] is True and len(cases) == 12
    assert _rows(cases['found'])
    assert cases['rerank']['state'] == 'planned'
    assert any('1. deploy_precheck_main' in row for row in _rows(cases['rerank']))
    assert any('Outcome: chosen' in row for row in _rows(cases['rerank']))


def test_a_linked_used_after_pick_shows_the_rank_and_override_note(tmp_path):
    """The About rerank case reads the public outcome fields and does not call it a plain miss."""
    root = tmp_path / 'proj'
    (root / '.clacoto').mkdir(parents=True)
    journal = _journal() + [
        {'t': 3000.0, 'kind': 'find.show', 'session': 'card-z', 'origin': 'dsh-subagent',
         'cwd': str(root),
         'payload': {'kind': 'flat', 'query': 'screenshot of a web page', 'memory': 'none',
                     'search_id': 's-link', 'choices': [
                         {'tool': 'pkg.first', 'label': 'first', 'summary': 'First.',
                          'run': 'cct pkg.first'},
                         {'tool': 'pkg.web_shot', 'label': 'web_shot',
                          'summary': 'Take a screenshot.', 'run': 'cct pkg.web_shot'}]}},
        {'t': 3080.0, 'kind': 'find.choice', 'session': 'card-z', 'origin': 'dsh-subagent',
         'payload': {'search_id': 's-link', 'query': 'screenshot of a web page',
                     'outcome': 'none_fit'}},
        {'t': 3100.0, 'kind': 'tool.run', 'session': 'card-z', 'cwd': str(root),
         'payload': {'name': 'pkg.web_shot', 'via': 'cli'}},
    ]
    data = tool_search_results_cases(journal=journal, now=1797768000)
    cases = {case['id']: case for case in data['cases']}
    text = '\n'.join(_rows(cases['rerank']))
    assert 'Outcome: used_after_pick' in text and 'rank 2' in text
    assert 'earlier none_fit overridden' in text
    assert cases['rerank']['state'] == 'works'


def _cases():
    return tool_search_results_cases(journal=_journal(), now=1797768000)


def _rows(case):
    return [row.get('text') for row in case['rows']]


def _journal():
    return [
        {'t': 999.0, 'kind': 'tool.find', 'session': 'card-a',
         'payload': {'query': 'demo query', 'hits': ['pkg.demo_tool'], 'n': 12,
                     'best': 1.0, 'weak': False}},
        {'t': 1000.0, 'kind': 'find.show', 'session': 'card-a', 'origin': 'dsh-subagent',
         'payload': {'kind': 'flat', 'query': 'demo query', 'memory': 'none',
                     'search_id': 's1', 'choices': [
                         {'tool': 'pkg.demo_tool', 'label': 'demo_tool',
                          'summary': 'Demo tool.', 'run': 'cct pkg.demo_tool'},
                         {'tool': 'pkg.other', 'label': 'other_tool',
                          'summary': 'Other.', 'run': 'cct pkg.other'}],
                     'steps': [{'text': 'demo query', 'lexical': 'demo_tool',
                                'lexical_score': 30.0, 'confidence': 100.0,
                                'verdict': 'confident'}]}},
        {'t': 1100.0, 'kind': 'find.show', 'session': 'card-a', 'origin': 'dsh-subagent',
         'payload': {'kind': 'flat', 'query': 'legacy query', 'memory': 'none',
                     'steps': [{'text': 'legacy query', 'lexical': 'legacy_tool',
                                'lexical_score': 10.0, 'confidence': 67.0,
                                'weak': True, 'verdict': 'weak'}]}},
        {'t': 1150.0, 'kind': 'find.choice', 'session': 'card-a', 'origin': 'dsh-subagent',
         'payload': {'search_id': 's1', 'query': 'demo query', 'outcome': 'none_fit'}},
        {'t': 1200.0, 'kind': 'find.show', 'session': 'card-a', 'origin': 'dsh-subagent',
         'payload': {'kind': 'chain', 'query': 'do a then do b', 'memory': 'none',
                     'steps': [{'text': 'do a', 'lexical': 'demo_tool',
                                'lexical_score': 30.0, 'confidence': 91.0,
                                'verdict': 'confident'},
                               {'text': 'do b', 'lexical': 'other_tool',
                                'lexical_score': 10.0, 'confidence': 10.0,
                                'verdict': 'confident'}]}},
    ]
