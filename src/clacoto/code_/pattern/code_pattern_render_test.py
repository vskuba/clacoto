"""Tests for `code_pattern_render`: the pattern instance composition flowchart (Mermaid text).

Here — pure schema text from an instance and facts (no parsing): node roles, edges and their labels
per map kind. Page rendering and the JS hook — in `code_pattern_test`.
"""
from clacoto.code_.pattern.code_pattern_render import code_pattern_render_diagram

STRATEGY = {'id': 'strategy', 'name_ru': 'Strategy', 'name_en': 'Strategy', 'confidence': 'high',
            'classes': ['ApiAuthenticator', 'UserProviderInterface'],
            'evidence': [{'text': 'context holds strategy UserProviderInterface (≥2 interchangeable implementations)'},
                         {'text': 'strategy injected via constructor — the algorithm changes at the input'}]}
IMPLS = {'classes': {'ApiAuthenticator': [], 'UserProviderInterface': [],
                     'AdminUserProvider': ['UserProviderInterface'],
                     'BackOfficeUserProvider': ['UserProviderInterface']}}


def test_strategy_diagram_composition():
    """Strategy: context --holds(from evidence)--> contract, dashed "implementations" to contract descendants."""
    diagram = code_pattern_render_diagram(STRATEGY, IMPLS)
    assert diagram.startswith('%%{init:') and 'flowchart LR' in diagram
    for name in ('ApiAuthenticator', 'UserProviderInterface', 'AdminUserProvider', 'BackOfficeUserProvider'):
        assert name in diagram, f'class {name} missing from the schema'
    assert 'role: context' in diagram and 'role: contract' in diagram and 'role: implementations' in diagram
    assert '-- "injected via constructor" -->' in diagram, 'no edge label from evidence'
    assert '-.implementations.->' in diagram, 'no dashed implementation edges'
    assert 'classDef pctx' in diagram and 'class n1 pcontract' in diagram


def test_singleton_chain_repository_roles():
    """Singleton — class and instance; chain — handlers "next"; repository — entity by suffix."""
    single = code_pattern_render_diagram({'id': 'singleton', 'name_ru': 'Singleton', 'classes': ['Logger'],
                                          'evidence': []}, None)
    assert 'role: class' in single and 'role: instance' in single and '-- "single instance" -->' in single
    chain = code_pattern_render_diagram({'id': 'chain_of_responsibility', 'name_ru': 'Chain',
                                         'classes': ['A', 'B', 'C'], 'evidence': []}, None)
    assert chain.count('role: handler') == 3 and chain.count('-- "next" -->') == 2
    repo = code_pattern_render_diagram({'id': 'repository', 'name_ru': 'Repository',
                                        'classes': ['PaymentDataRepository'], 'evidence': []}, None)
    assert 'PaymentData<br/>role: entity' in repo and '-- "reads/writes" -->' in repo


def test_labels_are_syntax_safe_and_empty_gives_nothing():
    """A class name with breaking characters does not tear Mermaid; an empty instance — an empty schema."""
    tricky = code_pattern_render_diagram({'id': 'member', 'name_ru': 'Member',
                                          'classes': ['A"B|C'], 'evidence': []}, None)
    assert 'A B C<br/>role: member' in tricky
    assert code_pattern_render_diagram({'id': 'strategy', 'classes': [], 'evidence': []}) == ''


def test_without_facts_diagram_loses_impls_only():
    """Without facts (lineage not passed) the schema stays: carrier and contract in place, no implementation nodes."""
    diagram = code_pattern_render_diagram(STRATEGY, None)
    assert 'ApiAuthenticator' in diagram and 'UserProviderInterface' in diagram
    assert 'AdminUserProvider' not in diagram and 'class n1 pcontract' in diagram
