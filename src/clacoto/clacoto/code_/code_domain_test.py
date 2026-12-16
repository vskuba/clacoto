"""Checks for `code_domain`: the declaration and the namespace/path classifiers.

Search: code_domain tests, domain classifier fixtures.
"""
from clacoto.clacoto.code_ import code_domain as cdom


def test_declaration_names_patterns_packages_skills():
    """The one declaration: the patterns domain, its five packages, the code-map skill."""
    assert cdom.CODE_DOMAINS['patterns']['packages'] == (
        'code_/map', 'code_/pattern', 'html_', 'css_', 'font_')
    assert cdom.CODE_DOMAINS['patterns']['skills'] == ('code-map',)
    assert cdom.CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS > 0
    assert cdom.CODE_DOMAIN_GRADUATION_MIN_RUNS > 0


def test_keep_is_only_the_subpackages():
    """A whole package is already a namespace; only `pkg/sub` paths need keeping unfolded."""
    assert cdom.code_domain_keep() == ('code_/map', 'code_/pattern')
    assert 'html_' in cdom.code_domain_packages()


def test_of_namespace_folds_the_slash_to_a_dot():
    """`code_.map` (the kept form) and `html_` are patterns; base namespaces are empty."""
    assert cdom.code_domain_of_namespace('code_.map') == 'patterns'
    assert cdom.code_domain_of_namespace('html_') == 'patterns'
    assert cdom.code_domain_of_namespace('font_') == 'patterns'
    assert cdom.code_domain_of_namespace('tool_') == ''
    assert cdom.code_domain_of_namespace('image_') == ''
    assert cdom.code_domain_of_namespace('clacoto.code_') == ''


def test_of_where_folds_the_floor_and_matches_subpackages():
    """Catalog paths classify by package under the floor; the nested core is never a domain."""
    assert cdom.code_domain_of_where('src/clacoto/html_/html_scan.py') == 'patterns'
    assert cdom.code_domain_of_where('src/clacoto/code_/map/code_map.py') == 'patterns'
    assert cdom.code_domain_of_where('src/clacoto/image_/image_film.py') == ''
    assert cdom.code_domain_of_where('src/clacoto/clacoto/code_/code_deps.py') == ''
    assert cdom.code_domain_of_where('.clacoto/tools/css_/css_check.py') == 'patterns'
    assert cdom.code_domain_of_where('font_/font_pick.py') == 'patterns'
