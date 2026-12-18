"""Checks for `code_deps`: the namespace graph, its stats, and the layer boundary.

One tree answers the graph half — module, lazy, string, and const references live in
different fixtures of the same shape so an edge is proven by its `kind`. The stats half
pins fan-in/out, the cycle group, and the cut candidates. The boundary half builds a
throwaway git repository: a committed reference is existing debt (`look`), the same
reference written now stops, and the seam allowlist mutes exactly the line it names.

Search: code_deps tests, dependency graph fixtures, layer boundary stop look tests,
media floors guard tests.
"""
import subprocess
import textwrap
from pathlib import Path

from clacoto.clacoto.code_ import code_deps as cd
from clacoto.clacoto.code_ import code_domain as cdom

# A synthetic declaration for the outward-boundary checks: the base declares no domain
# now, so the guard and the graduation hook run against fixture names that match no
# real package.
DOMAIN_FAKE = {'demo': {'packages': ('demo_', 'code_/sub', 'code_/sub2'),
                        'skills': (), 'hooks': ()}}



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


def test_layers_a_committed_reach_is_look_a_fresh_one_stops(tmp_path):
    """The boundary in force against git: the old import is debt, the line written now
    — including the one inside a file that is itself new — blocks."""
    _git_init(tmp_path)
    _file(tmp_path, 'src/clacoto/toolx/toolx_mod.py',
          'from clacoto.project.project import project_root\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'src' / 'clacoto' / 'toolx' / 'toolx_mod.py'
    spot.write_text(spot.read_text(encoding='utf-8')
                    + 'from clacoto.code_.code_lint import code_lint\n', encoding='utf-8')
    _file(tmp_path, 'src/clacoto/newtool/new_mod.py',
          'from clacoto.deploy_.deploy_smoke import smoke\n')

    found = cd.code_deps_layers(tmp_path)

    levels = {(Path(one['file']).parts[-2], one['line']): one['level'] for one in found}
    assert levels == {('toolx', 1): cd.CODE_DEPS_LOOK,
                      ('toolx', 2): cd.CODE_DEPS_STOP,
                      ('newtool', 1): cd.CODE_DEPS_STOP}
    assert all(one['to'] in cd.CODE_DEPS_CORE for one in found)


def test_core_reading_core_is_not_a_finding(tmp_path):
    """The rule is about tools reaching in; the core reading itself is the graph,
    not the boundary. `tool_` stands in the core, a browser does not."""
    _file(tmp_path, 'src/clacoto/clacoto/code_/code_deps.py',
          'from clacoto.project.project import project_root\n')
    _file(tmp_path, 'src/clacoto/tool_/tool_mod.py',
          'from clacoto.clacoto.code_.code_deps import code_deps_graph\n')
    _file(tmp_path, 'src/clacoto/browser/browser_mod.py',
          'from clacoto.clacoto.code_.code_deps import code_deps_graph\n')

    found = cd.code_deps_layers(tmp_path)

    assert [(one['from'], one['to']) for one in found] == [('browser', 'clacoto.code_')]


def test_allowlist_mutes_exactly_the_line_it_names(tmp_path, monkeypatch):
    """A seam line the allowlist covers disappears; its neighbour does not."""
    _file(tmp_path, 'signal/signal_mod.py', '''
        import importlib
        importlib.import_module('clacoto.tool_.tool_journal')
        importlib.import_module('clacoto.code_.code_lint')
    ''')
    monkeypatch.setattr(cd, 'code_deps_allow',
                        lambda path=None: [('**/signal_mod.py', '3', 'the usage_signals seam')])

    found = cd.code_deps_layers(tmp_path)

    assert [one['line'] for one in found] == [2]
    assert found[0]['kind'] == cd.CODE_DEPS_STRING


def test_allow_file_parses_the_path_colon_line_contract(tmp_path):
    """`path:line: reason`, `#` comments — the `code_private_allow.txt` shape."""
    spot = tmp_path / 'code_deps_allow.txt'
    spot.write_text('# seam list\n**/usage_signals.py:*: the contract\n\nbroken line\n',
                    encoding='utf-8')

    assert cd.code_deps_allow(spot) == [('**/usage_signals.py', '*', 'the contract')]


def test_main_layers_exit_code_is_the_stop_count(tmp_path, capsys):
    """The CLI exit code is what a precheck line needs: zero stops, positive stops."""
    _file(tmp_path, 'toolx/toolx_mod.py', 'from clacoto.project.project import project_root\n')

    code = cd._main([str(tmp_path), '--layers'])

    assert code == 1                                   # no git here — everything is fresh
    assert 'stop 1' in capsys.readouterr().out


def test_project_adapter_reads_core_free_a_tool_reaching_core_or_adapter_is_a_finding(tmp_path):
    """In a consumer project the adapter `clacoto_` stands on the core side: it reads
    the core without a finding, but a tool reading the core — or reading the adapter
    itself — is a tool → core edge and is reported (`db_` → `clacoto_` included)."""
    _file(tmp_path, '.clacoto/tools/clacoto_/clacoto_find.py', '''
        from clacoto.project.project import clacoto_tool_dirs
        from clacoto.tool_.tool_find_project import ToolFindProject
    ''')
    _file(tmp_path, '.clacoto/tools/db_/db_query.py', '''
        from clacoto.project.project import project_root
        from clacoto_.clacoto_find import ClacotoFind
    ''')

    found = cd.code_deps_layers(tmp_path)

    assert {(one['from'], one['to']) for one in found} == {('db_', 'project'),
                                                           ('db_', 'clacoto_')}
    assert all(one['from'] != cd.CODE_DEPS_PROJECT_ADAPTER for one in found)


def test_project_adapter_name_carries_no_privilege_in_the_layer(tmp_path):
    """The adapter is core-side only in a project: under the layer's `src/clacoto/`
    a package named `clacoto_` is an ordinary tool, and its reach into the core is a
    finding — the layer rule is unchanged."""
    _file(tmp_path, 'src/clacoto/clacoto_/clacoto_find.py',
          'from clacoto.project.project import project_root\n')

    found = cd.code_deps_layers(tmp_path)

    assert [(one['from'], one['to']) for one in found] == [('clacoto_', 'project')]


def test_project_adapter_file_alone_is_clean_a_tool_file_alone_is_a_finding(tmp_path):
    """The edit gate judges per file: the owner namespace is read by place even for a
    single file, so the adapter's own core imports are not findings while a tool's
    core import is."""
    _file(tmp_path, '.clacoto/tools/clacoto_/clacoto_find.py',
          'from clacoto.project.project import clacoto_tool_dirs\n')
    _file(tmp_path, '.clacoto/tools/db_/db_query.py',
          'from clacoto.project.project import project_root\n')

    assert cd.code_deps_layers(tmp_path / '.clacoto/tools/clacoto_/clacoto_find.py') == []
    tool = cd.code_deps_layers(tmp_path / '.clacoto/tools/db_/db_query.py')
    assert [(one['from'], one['to']) for one in tool] == [('db_', 'project')]


def test_domains_base_reach_is_a_finding_domain_to_base_is_free(tmp_path, monkeypatch):
    """The outward rule: a base package reading a domain package is a finding; a domain
    reading the base is fine (an extension may read the base)."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')
    _file(tmp_path, 'src/clacoto/demo_/demo_page.py',
          'from clacoto.file_.file_walk import file_walk\n')
    _file(tmp_path, 'src/clacoto/file_/file_walk.py', 'def file_walk() -> None:\n    return None\n')

    found = cd.code_deps_domains(tmp_path)

    assert {(one['from'], one['to']) for one in found} == {('image_', 'demo_')}


def test_domains_keep_subpackage_unfolded_a_base_reach_is_seen(tmp_path, monkeypatch):
    """A domain subpackage folds into core `code_` by default; the domain rule keeps it
    unfolded so a base reach into the subpackage is a finding instead of invisible
    core-to-core."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/code_/sub/code_sub.py', 'def code_sub() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/tool_/tool_mod.py',
          'from clacoto.code_.sub.code_sub import code_sub\n')

    folded = cd.code_deps_graph(tmp_path)
    assert 'code_.sub' not in folded['namespaces']         # default folds into code_
    found = cd.code_deps_domains(tmp_path)
    assert {(one['from'], one['to']) for one in found} == {('tool_', 'code_.sub')}


def test_domains_within_one_domain_is_not_a_finding(tmp_path, monkeypatch):
    """Two subpackages of one domain read each other freely — they graduate together."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/code_/sub/code_sub.py', 'def code_sub() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/code_/sub2/code_sub2.py',
          'from clacoto.code_.sub.code_sub import code_sub\n')

    assert cd.code_deps_domains(tmp_path) == []


def test_domains_cross_domain_is_look_even_when_fresh(tmp_path, monkeypatch):
    """A reach from one domain into another is cross-domain debt: always `look`, never blocks."""
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', {
        'demo': {'packages': ('demos_',), 'skills': (), 'hooks': ()},
        'style': {'packages': ('styles_',), 'skills': (), 'hooks': ()}})
    _file(tmp_path, 'src/clacoto/demos_/demo_scan.py',
          'from clacoto.styles_.style_check import style_check\n')
    _file(tmp_path, 'src/clacoto/styles_/style_check.py',
          'def style_check() -> None:\n    return None\n')

    found = cd.code_deps_domains(tmp_path)

    assert [(one['from'], one['to'], one['level']) for one in found] == [
        ('demos_', 'styles_', cd.CODE_DEPS_LOOK)]


def test_domains_committed_reach_is_look_a_fresh_one_stops(tmp_path, monkeypatch):
    """The stop/look split against git, the same as the core boundary: old debt looks,
    a line written now stops."""
    _declare(monkeypatch)
    _git(tmp_path, 'init', '-q')
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
         'commit', '-q', '-m', 'base')
    spot = tmp_path / 'src' / 'clacoto' / 'image_' / 'image_film.py'
    spot.write_text(spot.read_text(encoding='utf-8')
                    + 'from clacoto.demo_.demo_tool import demo_tool as more\n', encoding='utf-8')

    found = cd.code_deps_domains(tmp_path)

    assert {one['line']: one['level'] for one in found} == {1: cd.CODE_DEPS_LOOK,
                                                           2: cd.CODE_DEPS_STOP}


def test_main_domains_exit_code_is_the_stop_count(tmp_path, capsys, monkeypatch):
    """`--domains` prints the graduation report and the boundary; the code is the stop count."""
    import clacoto.clacoto.code_.code_graduation as cg_mod
    _declare(monkeypatch)
    monkeypatch.setattr(cg_mod, 'CODE_DOMAINS', DOMAIN_FAKE)
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')

    code = cd._main([str(tmp_path), '--domains'])

    out = capsys.readouterr().out
    assert code == 1                                   # no git — the reach is fresh, stops
    assert 'demo' in out and 'base -> domain' in out


def test_main_domains_without_declaration_reports_no_domains(tmp_path, capsys):
    """The base now declares no domain: `--domains` names none and finds no boundary debt."""
    code = cd._main([str(tmp_path), '--domains'])

    out = capsys.readouterr().out
    assert code == 0
    assert 'patterns' not in out
    assert 'No base references into a domain package' in out


def test_floors_upward_edge_is_a_finding_downward_is_free(tmp_path):
    """Rule 7 in force: a floor reading a floor above it is a finding; a floor reading one
    below it is free, and a package that is not a floor is not judged at all."""
    _file(tmp_path, 'http_/http_a.py', 'from clacoto.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'web_/web_b.py', 'from clacoto.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'data_/data_b.py', 'def data_b_thing() -> None:\n    return None\n')
    _file(tmp_path, 'browser/browser_d.py', 'from clacoto.media_.media_c import media_c_thing\n')
    _file(tmp_path, 'media_/media_c.py', 'from clacoto.pdf_.pdf_d import pdf_d_thing\n')
    _file(tmp_path, 'pdf_/pdf_d.py', 'def pdf_d_thing() -> None:\n    return None\n')
    _file(tmp_path, 'file_/file_e.py', 'from clacoto.media_.media_c import media_c_thing\n')

    found = cd.code_deps_floors(tmp_path)

    assert {(one['from'], one['to']) for one in found} == {('http_', 'data_'),
                                                           ('browser', 'media_')}


def test_floors_committed_reach_is_look_a_fresh_one_stops(tmp_path):
    """The stop/look split against git, the same as the other boundaries: the old upward
    edge is debt, the line written now stops."""
    _git_init(tmp_path)
    _file(tmp_path, 'http_/http_a.py', 'from clacoto.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'data_/data_b.py', 'def data_b_thing() -> None:\n    return None\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')
    spot = tmp_path / 'http_' / 'http_a.py'
    spot.write_text(spot.read_text(encoding='utf-8')
                    + 'from clacoto.browser.browser_d import browser_d_thing\n', encoding='utf-8')
    _file(tmp_path, 'browser/browser_d.py', 'def browser_d_thing() -> None:\n    return None\n')

    found = cd.code_deps_floors(tmp_path)

    assert {one['line']: one['level'] for one in found} == {1: cd.CODE_DEPS_LOOK,
                                                            2: cd.CODE_DEPS_STOP}


def test_floors_real_tree_is_clean():
    """The layer itself holds the rule: no upward edges between the universal packages —
    the six-package SCC is broken (http_ < data_ < web_ < image_ < pdf_ < browser < tiktok
    < media_)."""
    root = Path(__file__).resolve().parents[2]

    assert cd.code_deps_floors(root) == []


def test_main_floors_exit_code_is_the_stop_count(tmp_path, capsys):
    """`--floors` prints the floors report; the code is the stop count."""
    _file(tmp_path, 'http_/http_a.py', 'from clacoto.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'data_/data_b.py', 'def data_b_thing() -> None:\n    return None\n')

    code = cd._main([str(tmp_path), '--floors'])

    out = capsys.readouterr().out
    assert code == 1                                   # no git here — the reach is fresh
    assert 'stop 1' in out


def test_is_test_predicate():
    """`*_test.py` / `test_*.py`, conftest and a `tests/` suite dir are tests; `tests_/` is not."""
    assert cd.code_deps_is_test('src/clacoto/code_/code_deps_test.py')
    assert cd.code_deps_is_test('tests/clacoto_ecosystem_test.py')
    assert cd.code_deps_is_test('test_thing.py')
    assert cd.code_deps_is_test('conftest.py')
    assert cd.code_deps_is_test('suite/tests/helper.py')
    assert not cd.code_deps_is_test('src/clacoto/image_/image_film.py')
    assert not cd.code_deps_is_test('src/clacoto/tests_/e2e/harness.py')


def test_domains_exclude_test_file_sources(tmp_path, monkeypatch):
    """A test naming a domain to exercise the guard is not debt; the production reach is."""
    _declare(monkeypatch)
    _file(tmp_path, 'src/clacoto/demo_/demo_tool.py', 'def demo_tool() -> None:\n    return None\n')
    _file(tmp_path, 'src/clacoto/image_/image_film.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')
    _file(tmp_path, 'src/clacoto/image_/image_film_test.py',
          'from clacoto.demo_.demo_tool import demo_tool\n')

    found = cd.code_deps_domains(tmp_path)

    assert [Path(one['file']).name for one in found] == ['image_film.py']


def _file(root, name: str, code: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _git_init(root: Path) -> None:
    """A throwaway repository: the stop/look split has no other home."""
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 'test')
    _git(root, 'config', 'user.email', 'test@example.invalid')


def _git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)


def _declare(monkeypatch):
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', DOMAIN_FAKE)
