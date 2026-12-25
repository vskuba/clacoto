"""Checks for `code_deps_map`: cycles, orphans, boundary crossings, the two renderers and the facts merge over the same facts."""
import json

from clacoto_tools.code_.deps.code_deps_map import (code_deps_map_facts_merge, code_deps_map_crossings, code_deps_map_cycles,
                                                  code_deps_map_json, code_deps_map_orphans, code_deps_map_text)


def test_cycles_are_found_between_modules_that_import_each_other():
    """A three-module loop is one cycle group; a plain outgoing edge joins nothing."""
    facts = _facts(['a', 'b', 'c', 'd'], [
        _edge('a', 'b'), _edge('b', 'c'), _edge('c', 'a'),   # a cycle
        _edge('a', 'd'),                                     # a plain edge
    ])

    assert code_deps_map_cycles(facts) == [['a', 'b', 'c']]


def test_a_cycle_of_two_is_a_cycle():
    """Two modules linked both ways are a cycle even across edge kinds."""
    facts = _facts(['x', 'y'], [_edge('x', 'y'), _edge('y', 'x', kind='call')])

    assert code_deps_map_cycles(facts) == [['x', 'y']]


def test_no_cycles_without_a_loop():
    """A one-way edge is not a cycle."""
    facts = _facts(['a', 'b'], [_edge('a', 'b')])

    assert code_deps_map_cycles(facts) == []


def test_orphans_are_modules_without_edges():
    """Only a module with no edge at all is an orphan."""
    facts = _facts(['a', 'b', 'lonely'], [_edge('a', 'b')])

    assert code_deps_map_orphans(facts) == ['lonely']


def test_crossings_count_edges_with_exactly_one_end_inside():
    """An edge is a crossing only when exactly one end sits inside the prefix."""
    facts = _facts(['code_.map.page', 'code_.page_tool', 'html_.report', 'css_.check'], [
        _edge('html_.report', 'code_.map.page'),    # crossing: html_ out, code_ in
        _edge('code_.map.page', 'code_.page_tool'),  # inside the prefix — not a crossing
        _edge('css_.check', 'html_.report'),         # outside the prefix — not a crossing
    ])

    crossings = code_deps_map_crossings(facts, ['code_'])

    assert len(crossings) == 1
    assert crossings[0]['boundary'] == 'code_'
    assert crossings[0]['edges'] == [_edge('html_.report', 'code_.map.page')]


def test_two_boundaries_report_their_own_crossings():
    """Each boundary prefix gets its own crossing block."""
    facts = _facts(['a', 'b', 'c'], [_edge('a', 'b'), _edge('b', 'c')])

    crossings = code_deps_map_crossings(facts, ['a', 'c'])

    assert [crossing['boundary'] for crossing in crossings] == ['a', 'c']
    assert len(crossings[0]['edges']) == 1 and len(crossings[1]['edges']) == 1


def test_text_carries_the_counts_and_the_sections():
    """The text map carries the header, kinds, cycles, orphans, crossings and external counts."""
    facts = _facts(['a', 'b', 'lonely'], [
        _edge('a', 'b', kind='from'), _edge('b', 'a', kind='call'),
    ], external={'json': 3})

    text = code_deps_map_text(facts, ['a'], 'demo folder')

    assert 'Dependency map — demo folder: 3 files, 3 modules, 2 edges' in text
    assert 'from 1' in text and 'call 1' in text
    assert 'Cycles (1):' in text and 'a, b' in text
    assert 'Orphans (1):' in text and 'lonely' in text
    assert 'Boundary "a" — 2 crossings:' in text   # a -> b and b -> a both step across
    assert 'json x3' in text


def test_text_without_boundary_has_no_crossings_section():
    """Without a boundary the text has no crossings section, and quiet sections say none."""
    facts = _facts(['a', 'b'], [_edge('a', 'b')])

    text = code_deps_map_text(facts)

    assert 'Boundary' not in text
    assert 'Cycles: none' in text and 'Orphans: none' in text


def test_text_lists_errors():
    """Parse errors are listed as file: error lines."""
    facts = _facts(['a'], [], errors=[{'file': 'broken.py', 'error': 'invalid syntax'}])

    text = code_deps_map_text(facts)

    assert 'Errors (1):' in text and 'broken.py: invalid syntax' in text


def test_json_is_serializable_and_carries_the_derived_picture():
    """The JSON picture serializes and carries the derived sections under summary."""
    facts = _facts(['a', 'b', 'lonely'], [_edge('a', 'b')], external={'json': 1})

    picture = code_deps_map_json(facts, ['a'], 'demo')
    dumped = json.dumps(picture)          # must not raise

    assert picture['label'] == 'demo'
    assert picture['summary']['files'] == 3
    assert picture['summary']['edges'] == 1
    assert picture['summary']['kinds']['import'] == 1
    assert picture['summary']['cycles'] == [] and picture['summary']['orphans'] == ['lonely']
    assert picture['summary']['crossings'][0]['boundary'] == 'a'
    assert picture['external'] == {'json': 1}
    assert dumped


def test_merge_folds_counts_edges_externals_and_langs():
    """The merge sums files and externals, unites langs and paths, and keeps every edge."""
    py = _facts(['a', 'b'], [_edge('a', 'b')], external={'json': 2})
    php = {'files': 1, 'paths': ['c.php'], 'langs': ['php'],
           'modules': {'c': {'name': 'c', 'package': '', 'file': 'c.php'}},
           'edges': [_edge('c', 'a', kind='call')], 'external': {'Vendor\\Thing': 1}, 'errors': []}

    merged = code_deps_map_facts_merge([py, php])

    assert merged['files'] == 3
    assert merged['langs'] == ['php', 'python']
    assert sorted(merged['modules']) == ['a', 'b', 'c']
    assert len(merged['edges']) == 2
    assert merged['external'] == {'json': 2, 'Vendor\\Thing': 1}


def test_merge_renames_a_clash_and_the_edges_follow():
    """A module name taken by an earlier language gets a numeric tail; its edges are rewritten."""
    first = _facts(['a', 'b'], [_edge('a', 'b')])
    second = _facts(['a'], [_edge('a', 'a', kind='call')])   # the same name, another file

    merged = code_deps_map_facts_merge([first, second])

    assert sorted(merged['modules']) == ['a', 'a_2', 'b']
    assert {'from': 'a_2', 'to': 'a_2', 'kind': 'call', 'line': 1} in merged['edges']
    assert merged['modules']['a_2']['file'] == 'a'           # the module record still describes its file


def test_merge_dedupes_edges_at_the_smallest_line_and_sums_shared_externals():
    """A repeated (from, to, kind) pair keeps the smallest line; a shared external name sums."""
    first = _facts(['a', 'b'], [_edge('a', 'b', line=5)], external={'json': 1})
    second = {'files': 1, 'paths': ['b.php'], 'langs': ['php'], 'modules': {},
              'edges': [_edge('a', 'b', line=2)], 'external': {'json': 2}, 'errors': []}

    merged = code_deps_map_facts_merge([first, second])

    assert merged['edges'] == [_edge('a', 'b', line=2)]
    assert merged['external'] == {'json': 3}


def test_merge_skips_an_empty_walk_but_keeps_errors():
    """A language with zero files contributes nothing, not even its marker; errors still travel."""
    empty = {'files': 0, 'paths': [], 'langs': ['python'], 'modules': {}, 'edges': [], 'external': {}, 'errors': []}
    broken = {'files': 1, 'paths': ['x.php'], 'langs': ['php'], 'modules': {}, 'edges': [], 'external': {},
              'errors': [{'file': 'x.php', 'error': 'syntax error at line 1'}]}

    merged = code_deps_map_facts_merge([empty, broken])

    assert merged['langs'] == ['php']
    assert merged['files'] == 1
    assert merged['errors'] == [{'file': 'x.php', 'error': 'syntax error at line 1'}]


def test_runtime_only_drops_type_edges_from_the_whole_picture():
    """A type-only cycle and crossing vanish under runtime_only; the runtime edge stays."""
    facts = _facts(['a', 'b', 'c'], [
        dict(_edge('a', 'b'), type=True), dict(_edge('b', 'a'), type=True),   # a type-only cycle
        dict(_edge('a', 'c'), type=True),                                     # a type-only crossing
        _edge('a', 'c', kind='from'),                                         # a runtime edge
    ])

    full = code_deps_map_json(facts, ['a'])
    runtime = code_deps_map_json(facts, ['a'], runtime_only=True)

    assert full['summary']['cycles'] == [['a', 'b']]
    assert full['summary']['type_edges'] == 3
    assert runtime['summary']['cycles'] == []
    assert runtime['summary']['edges'] == 1
    assert runtime['summary']['crossings'][0]['edges'] == [_edge('a', 'c', kind='from')]
    assert runtime['edges'] == [_edge('a', 'c', kind='from')]
    assert '3 type-only' in code_deps_map_text(facts, ['a'])
    assert 'type-only excluded' in code_deps_map_text(facts, ['a'], runtime_only=True)


def test_merge_keeps_the_type_marker_and_a_runtime_twin_supersedes_it():
    """The merge carries type:True through; a runtime edge over the same pair drops the type twin."""
    first = _facts(['a', 'b'], [dict(_edge('a', 'b', line=3), type=True)])
    second = _facts(['c', 'd'], [dict(_edge('c', 'd', line=1), type=True)])

    merged = code_deps_map_facts_merge([first, second])

    assert {'from': 'a', 'to': 'b', 'kind': 'import', 'line': 3, 'type': True} in merged['edges']
    assert {'from': 'c', 'to': 'd', 'kind': 'import', 'line': 1, 'type': True} in merged['edges']
    # A runtime twin over the same pair drops the type edge, keeping the runtime line:
    both = _facts(['a', 'b'], [dict(_edge('a', 'b', line=3), type=True), _edge('a', 'b', line=9)])
    collapsed = code_deps_map_facts_merge([both])
    assert collapsed['edges'] == [_edge('a', 'b', line=9)]


def _facts(modules, edges, external=None, errors=None):
    return {'files': len(modules), 'paths': sorted(modules), 'langs': ['python'],
            'modules': {name: {'name': name, 'package': '', 'file': name} for name in modules},
            'edges': edges, 'external': external or {}, 'errors': errors or []}


def _edge(source, target, kind='import', line=1):
    return {'from': source, 'to': target, 'kind': kind, 'line': line}