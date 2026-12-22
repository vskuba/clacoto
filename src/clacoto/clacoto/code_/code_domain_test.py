"""Checks for `code_domain`: the declaration and the namespace/path classifiers.

The base declares no domain now (every incubated domain has graduated, `docs/guide/ecosystem.md`),
so the classifier machinery is exercised through a synthetic declaration patched into
`CODE_DOMAINS`, not against a real in-base domain. The empty real declaration is pinned once
so a domain left behind by a half-done graduation fails here.

Search: code_domain tests, domain classifier fixtures.
"""
from clacoto.clacoto.code_ import code_domain as cdom

# A synthetic declaration the classifiers judge: one whole package and one subpackage.
FAKE = {'demo': {'packages': ('demo_', 'code_/sub'), 'skills': ('demo-map',), 'hooks': ()}}



def test_declaration_is_empty_and_thresholds_positive():
    """The graduation guard: no domain incubates in the base; thresholds are real bounds."""
    assert cdom.CODE_DOMAINS == {}, 'a domain is still marked in the base after graduation'
    assert cdom.CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS > 0
    assert cdom.CODE_DOMAIN_GRADUATION_MIN_RUNS > 0


def test_keep_is_only_the_subpackages(monkeypatch):
    """A whole package is already a namespace; only `pkg/sub` paths need keeping unfolded."""
    _declare(monkeypatch)
    assert cdom.code_domain_keep() == ('code_/sub',)
    assert 'demo_' in cdom.code_domain_packages()


def test_of_namespace_folds_the_slash_to_a_dot(monkeypatch):
    """`code_.sub` (the kept form) and `demo_` map to the domain; base namespaces are empty."""
    _declare(monkeypatch)
    assert cdom.code_domain_of_namespace('code_.sub') == 'demo'
    assert cdom.code_domain_of_namespace('demo_') == 'demo'
    assert cdom.code_domain_of_namespace('tool_') == ''
    assert cdom.code_domain_of_namespace('image_') == ''
    assert cdom.code_domain_of_namespace('clacoto.code_') == ''


def test_of_namespace_is_base_when_the_declaration_is_empty():
    """With no declared domain every namespace is base (core/universal)."""
    assert cdom.code_domain_of_namespace('demo_') == ''
    assert cdom.code_domain_of_namespace('tool_') == ''


def test_of_where_folds_the_floor_and_matches_subpackages(monkeypatch):
    """Catalog paths classify by package under the floor; the nested core is never a domain."""
    _declare(monkeypatch)
    assert cdom.code_domain_of_where('src/clacoto/demo_/demo_tool.py') == 'demo'
    assert cdom.code_domain_of_where('src/clacoto/code_/sub/code_sub.py') == 'demo'
    assert cdom.code_domain_of_where('.clacoto/tools/demo_/demo_tool.py') == 'demo'
    assert cdom.code_domain_of_where('demo_/demo_tool.py') == 'demo'
    assert cdom.code_domain_of_where('src/clacoto/image_/image_film.py') == ''
    assert cdom.code_domain_of_where('src/clacoto/clacoto/code_/code_deps.py') == ''


def _declare(monkeypatch):
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', FAKE)
