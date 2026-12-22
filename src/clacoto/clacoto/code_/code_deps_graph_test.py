"""Checks for `code_deps_graph`: the walk, the four reference shapes, the stats.

The graph half of the `code_deps` family — one tree answers it: module, lazy, string
and const references live in different fixtures of the same shape so an edge is proven
by its `kind`. The stats pins fan-in/out, the cycle group and the cut candidates; the
queries pin `why`, `users` and the production view that drops test sources.

Search: code_deps graph tests, dependency graph fixtures, cycle group tests,
cut candidate single site tests.
"""
import textwrap
from pathlib import Path

from clacoto.clacoto.code_ import code_deps as cd


def test_module_lazy_string_and_const_all_become_edges(tmp_path):
    """The whole point of the tool: a reference is an edge whichever of the four shapes it wears."""
    _file(tmp_path, 'alpha/alpha_mod.py', '''
        import json
        from clacoto.beta.beta_mod import b_one, b_two

        TARGET = 'clacoto.beta.beta_mod'


        def alpha_go() -> None:
            from clacoto.beta.beta_mod import b_three
            import importlib
            importlib.import_module('clacoto.gamma.gamma_mod')
    ''')
    _file(tmp_path, 'beta/beta_mod.py', 'def b_one() -> None:\n    return None\n')
    _file(tmp_path, 'beta/beta_two.py', 'def b_two() -> None:\n    return None\n')
    _file(tmp_path, 'gamma/gamma_mod.py', 'def g_one() -> None:\n    return None\n')

    graph = cd.code_deps_graph(tmp_path)

    edges = {(one['from'], one['to']): one for one in graph['edges']}
    assert set(edges) == {('alpha', 'beta'), ('alpha', 'gamma')}
    kinds = {one['kind'] for one in edges[('alpha', 'beta')]['sites']}
    assert kinds == {cd.CODE_DEPS_MODULE, cd.CODE_DEPS_LAZY, cd.CODE_DEPS_CONST}
    assert any(one['kind'] == cd.CODE_DEPS_STRING
               for one in edges[('alpha', 'gamma')]['sites'])
    assert {'b_one', 'b_two', 'b_three'} <= set(edges[('alpha', 'beta')]['names'])


def test_stdlib_unknown_and_self_references_are_not_edges(tmp_path):
    """An edge needs both ends in the walked tree; `import json` and `alpha` reading
    `alpha` are not dependencies between namespaces."""
    _file(tmp_path, 'alpha/alpha_mod.py', '''
        import json
        import os.path
        from clacoto.alpha.alpha_mod import alpha_go
        from clacoto.unknown.unknown_mod import u_one
        from . import sibling
    ''')
    _file(tmp_path, 'alpha/sibling.py', 'def s_one() -> None:\n    return None\n')

    assert cd.code_deps_graph(tmp_path)['edges'] == []


def test_docstrings_do_not_count(tmp_path):
    """Prose is not a dependency: the codemod refuses to rewrite docstrings, and here
    they must not invent edges either."""
    _file(tmp_path, 'alpha/alpha_mod.py', '''
        """Alpha: reads `clacoto.beta.beta_mod` in its words only."""


        def alpha_go() -> None:
            """Says clacoto.beta.beta_mod in a docstring."""
            return None
    ''')
    _file(tmp_path, 'beta/beta_mod.py', 'def b_one() -> None:\n    return None\n')

    assert cd.code_deps_graph(tmp_path)['edges'] == []


def test_nested_core_fold_namespaces_the_nested_files(tmp_path):
    """`src/clacoto/clacoto/pkg/…` is namespace `clacoto.pkg`, and the address
    `clacoto.clacoto.pkg.mod` folds to the same namespace — the two spellings meet."""
    _file(tmp_path, 'src/clacoto/clacoto/code_/code_deps.py', '''
        from clacoto.project.project import project_root
        import importlib
        importlib.import_module('clacoto.clacoto.code_.other_mod')
    ''')
    _file(tmp_path, 'src/clacoto/clacoto/code_/other_mod.py', 'def o_one() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/tool_/tool_mod.py', '''
        from clacoto.clacoto.code_.code_deps import code_deps_graph
    ''')

    graph = cd.code_deps_graph(tmp_path)

    edges = {(one['from'], one['to']) for one in graph['edges']}
    assert edges == {('clacoto.code_', 'project'), ('tool_', 'clacoto.code_')}
    assert 'clacoto.code_' in graph['namespaces']


def test_stats_fan_in_fan_out_and_heaviest(tmp_path):
    """A name everybody stands on: fan-in counts the edges in, `heaviest` names it."""
    _file(tmp_path, 'a/a_mod.py', 'from clacoto.base.base_mod import base_one\n')
    _file(tmp_path, 'b/b_mod.py', 'from clacoto.base.base_mod import base_two\n')
    _file(tmp_path, 'base/base_mod.py', 'def base_one() -> None:\n    return None\n')

    stats = cd.code_deps_stats(cd.code_deps_graph(tmp_path))

    assert stats['per']['base']['fan_in'] == 2
    assert stats['per']['base']['sites_in'] == 2
    assert stats['per']['a']['fan_out'] == 1
    assert stats['heaviest'][0][0] == 'base'


def test_cycles_report_the_strongly_connected_group(tmp_path):
    """`a -> b -> c -> a` is one cycle, all three names in it."""
    _file(tmp_path, 'a/a_mod.py', 'from clacoto.b.b_mod import b_one\n')
    _file(tmp_path, 'b/b_mod.py', 'from clacoto.c.c_mod import c_one\n')
    _file(tmp_path, 'c/c_mod.py', 'from clacoto.a.a_mod import a_one\n')

    graph = cd.code_deps_graph(tmp_path)

    assert cd.code_deps_stats(graph)['cycles'] == [['a', 'b', 'c']]


def test_prod_graph_drops_test_sources_the_full_view_keeps_them(tmp_path):
    """A test reaching another package's constants is test coupling, not a production edge:
    the production graph (include_tests=False) drops it and the cycle it held; the default
    full view keeps it as the separate test-inclusive graph."""
    _file(tmp_path, 'a/a_mod.py', 'from clacoto.b.b_mod import b_one\n')
    _file(tmp_path, 'b/b_mod.py', 'def b_one() -> None:\n    return None\n')
    # the only b -> a reference lives in a test file: it closes a cycle in the full view
    _file(tmp_path, 'b/b_mod_test.py', 'from clacoto.a.a_mod import a_one\n')

    full = cd.code_deps_graph(tmp_path)
    prod = cd.code_deps_graph(tmp_path, include_tests=False)

    assert cd.code_deps_stats(full)['cycles'] == [['a', 'b']]
    assert cd.code_deps_stats(prod)['cycles'] == []
    assert {(e['from'], e['to']) for e in prod['edges']} == {('a', 'b')}
    # the test's namespace is still a walked name; only its outgoing references are dropped
    assert 'b' in prod['namespaces']


def test_cut_wants_one_name_at_one_site(tmp_path):
    """A cut is one line of work: exactly one imported name at exactly one site.
    A second site or a second name disqualifies the edge; a nameless string edge too."""
    _file(tmp_path, 'one/one_mod.py', 'from clacoto.base.base_mod import base_one\n')
    _file(tmp_path, 'two/two_mod.py', 'from clacoto.base.base_mod import base_one\n'
                                      'from clacoto.base.base_mod import base_two\n')
    _file(tmp_path, 'three/three_mod.py', 'from clacoto.base.base_mod import base_one\n'
                                          'import importlib\n'
                                          'importlib.import_module("clacoto.base.base_mod")\n')
    _file(tmp_path, 'base/base_mod.py', 'def base_one() -> None:\n    return None\n')

    cuts = cd.code_deps_cut(cd.code_deps_graph(tmp_path))

    assert [(one['from'], one['to']) for one in cuts] == [('one', 'base')]


def test_why_lists_sites_users_lists_namespaces(tmp_path):
    """Both queries read the same graph: `why` the edge exists, `users` of a namespace."""
    _file(tmp_path, 'alpha/alpha_mod.py', '''
        from clacoto.base.base_mod import base_one


        def alpha_go() -> None:
            from clacoto.base.base_mod import base_two
    ''')
    _file(tmp_path, 'beta/beta_mod.py', 'from clacoto.base.base_mod import base_one\n')
    _file(tmp_path, 'base/base_mod.py', 'def base_one() -> None:\n    return None\n')

    graph = cd.code_deps_graph(tmp_path)

    assert len(cd.code_deps_why(graph, 'alpha', 'base')) == 2
    assert [one['from'] for one in cd.code_deps_users(graph, 'base')] == ['alpha', 'beta']


def test_is_test_predicate():
    """`*_test.py` / `test_*.py`, conftest and a `tests/` suite dir are tests; `tests_/` is not."""
    assert cd.code_deps_is_test('src/clacoto/code_/code_deps_test.py')
    assert cd.code_deps_is_test('tests/clacoto_ecosystem_test.py')
    assert cd.code_deps_is_test('test_thing.py')
    assert cd.code_deps_is_test('conftest.py')
    assert cd.code_deps_is_test('suite/tests/helper.py')
    assert not cd.code_deps_is_test('src/clacoto/image_/image_film.py')
    assert not cd.code_deps_is_test('src/clacoto/tests_/e2e/harness.py')


def test_the_monorepo_member_is_walked_and_named_by_its_address(tmp_path):
    """The member tree joins the walk; a `clacoto_tools.pkg` address names it, its root
    bootstrap names nothing, and the core file referencing the member earns the edge."""
    _file(tmp_path, 'src/clacoto/alpha/alpha_mod.py', '''
        from clacoto_tools.net_.net_mod import n_one
        import clacoto_tools.path
    ''')
    _file(tmp_path, 'clacoto-tools/clacoto_tools/net_/net_mod.py', '''
        import clacoto_tools.db_.db_mod
    ''')
    _file(tmp_path, 'clacoto-tools/clacoto_tools/db_/db_mod.py', 'def d_one() -> None:\n    return None\n')

    graph = cd.code_deps_graph(tmp_path)

    assert {'clacoto_tools.net_', 'clacoto_tools.db_'} <= set(graph['namespaces'])
    edges = {(one['from'], one['to']) for one in graph['edges']}
    assert ('alpha', 'clacoto_tools.net_') in edges
    assert ('clacoto_tools.net_', 'clacoto_tools.db_') in edges


def _file(root, name: str, code: str) -> None:
    """Write a fixture file under a tree. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3): every sibling test stands on its own."""
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')
