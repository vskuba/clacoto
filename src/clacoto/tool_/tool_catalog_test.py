"""Tests of `tool_catalog`: the `[CLI]` mark is counted per function, not per module, and
the «Ищут словами» lines in docstrings are typed without a typo.

The fixtures are temporary trees; the live repository is touched by two contract tests: they
hold the wording of the defects the mark was reworked for, and the search lines are checked
(06.12.2026 — «Ищут словами» with a typo in `acme-service-ai`: six such lines silently fell
out of the output).
"""
import ast
import importlib.util
import sys
import textwrap
from pathlib import Path

import pytest

from clacoto.tool_.tool_catalog import (TOOL_CATALOG_FLOOR, TOOL_CATALOG_SUBS_SHOWN, tool_catalog,
                                tool_catalog_cli_mark, tool_catalog_module_name,
                                tool_catalog_search_typos, tool_catalog_subcommand,
                                _cli_map, _import_present, _module_name_helper, _topics)

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def layer(tmp_path):
    """A fake shared layer: a module with a CLI, a module with an empty main block, a module without a CLI."""
    base = tmp_path / 'pym'
    _write(base / 'ns_/ns_cli.py', '''
        """A module with a CLI: the `work` command reaches the function, `dispatched` — by name only."""
        import argparse
        import sys

        def ns_cli_doing(x):
            """Does something — the `work` command reaches it."""
            return _ns_helper(x)

        def ns_cli_dispatched(x):
            """The command is named like the function — the dispatcher is built on the fly, the call bypass does not see it."""
            return x

        def ns_cli_skipped(x):
            """CLI commands do not call it at all."""
            return x

        def _ns_helper(x):
            return x

        def _ns_main(argv):
            commands = {'work': ns_cli_doing, 'dispatched': globals()['ns_cli_' + argv[0]]}
            return commands[argv[0]](1)

        if __name__ == '__main__':
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest='cmd')
            sub.add_parser('work')
            sub.add_parser('dispatched')
            args = parser.parse_args()
            print(_ns_main([args.cmd]))
    ''')
    _write(base / 'ns_/ns_plain.py', '''
        """A module with a main block that calls no functions."""

        def ns_plain_run():
            """Not called from the main block."""

        if __name__ == '__main__':
            print('hello')
    ''')
    _write(base / 'other_/other_doc.py', '''
        """A module where `__main__` appears only in the documentation text.

        The old mark reacted to the `__main__` substring in the source and marked
        everything in the file — here it must stay empty.
        """

        def other_doc_check():
            """A check."""
    ''')
    _write(base / 'odd_/odd_flipped.py', '''
        def odd_flipped_go():
            """Reached through a guard with reversed operand order."""

        if '__main__' == __name__:
            odd_flipped_go()
    ''')
    return base


def test_cli_mark_only_for_reachable_or_named(layer):
    """`__main__` in a module no longer marks all its functions: only the reachable and the named."""
    got = _by_name(layer)
    assert got['ns_cli_doing']['cli'] is True          # the call graph from the main block
    assert got['ns_cli_dispatched']['cli'] is True     # the name matched a subcommand
    assert got['ns_cli_skipped']['cli'] is False       # a function dead for the CLI
    assert got['ns_plain_run']['cli'] is False         # a main block exists, no calls
    assert got['other_doc_check']['cli'] is False      # `__main__` only in the docstring


def test_guard_recognised_in_either_operand_order(layer):
    """`if '__main__' == __name__:` — the same guard as the other way round."""
    assert _by_name(layer)['odd_flipped_go']['cli'] is True


def test_subs_are_declared_vocabulary(layer):
    """`subs` — the module's `add_parser` literals, sorted; foreign modules — empty."""
    got = _by_name(layer)
    assert got['ns_cli_doing']['subs'] == ('dispatched', 'work')
    assert got['ns_plain_run']['subs'] == ()


def test_cli_map_source_fast_path_keeps_the_answer():
    """The substring fast path equals the full traversal: expression calls and spare imports stay right."""
    source = textwrap.dedent('''
        """A module with a guard, an expression call and spare imports."""
        import os

        try:
            import spare_mod
        except ImportError:
            import fallback_mod

        if TYPE_CHECKING:
            import typing_only

        def mod_work(x):
            """Work."""
            from pypdf import PdfReader
            return x

        def _sub(parser):
            return parser.add_parser('fold')

        if __name__ == '__main__':
            mod_work(1)
    ''')
    tree = ast.parse(source)
    full = _cli_map(tree)
    fast = _cli_map(tree, source)
    assert fast == full
    guard, subs, called, imports = fast
    assert guard is True
    assert subs == ('fold',)
    assert called == {'mod_work'}
    assert imports == ('fallback_mod', 'os', 'pypdf')


def test_repo_cli_marker_is_per_function():
    """The live repository, that very defect: `issue-create` is not in the CLI, `issue-text` — is."""
    spec = importlib.util.find_spec('clacoto_tools.jira_.jira_api')
    if not spec or not spec.origin:
        pytest.skip('clacoto-tools is not installed in this interpreter')
    root = Path(spec.origin).parents[1]
    got = {r['name']: r for r in tool_catalog(root)
           if r['kind'] == 'func' and r['where'].endswith('jira_/jira_api.py')}
    assert got['jira_api_issue_create']['cli'] is False
    assert got['jira_api_issue_describe']['cli'] is False
    assert got['jira_api_issue_text']['cli'] is True
    assert 'issue-text' in got['jira_api_issue_text']['subs']


def test_subcommand_maps_function_name_to_command():
    """Function name → command: with the module prefix, without it, with a hyphen and an underscore."""
    subs = ('issue', 'issue-text')
    assert tool_catalog_subcommand('jira_/jira_api.py', 'jira_api_issue_text', subs) == 'issue-text'
    assert tool_catalog_subcommand('jira_/jira_api.py', 'jira_api_issue_text', ('issue_text',)) == 'issue_text'
    assert tool_catalog_subcommand('code_/code_check.py', 'check', ('check',)) == 'check'
    assert tool_catalog_subcommand('pdf_/pdf_.py', 'pdf_info', ('fit', 'info')) == 'info'
    assert tool_catalog_subcommand('jira_/jira_api.py', 'jira_api_issue_branches', ('branches',)) == ''


def test_cli_mark_names_own_command_else_vocabulary():
    """Printing the mark: its own command name, just `[CLI]`, or the module vocabulary with truncation."""
    subs = ('comment', 'issue', 'issue-text', 'prod-pushed')
    off = {'cli': False, 'subs': subs, 'where': 'jira_/jira_api.py', 'name': 'jira_api_issue_move'}
    assert tool_catalog_cli_mark(off) == ''

    plain = {'cli': True, 'subs': (), 'where': 'x_/x_run.py', 'name': 'x_run'}
    assert tool_catalog_cli_mark(plain) == '  [CLI]'

    own = {'cli': True, 'subs': subs, 'where': 'jira_/jira_api.py', 'name': 'jira_api_issue_text'}
    assert tool_catalog_cli_mark(own) == '  [CLI: issue-text]'

    wide = tuple(f's{i}' for i in range(TOOL_CATALOG_SUBS_SHOWN + 2))
    helper = {'cli': True, 'subs': wide, 'where': 'p_/p_mod.py', 'name': 'p_mod_go'}
    assert tool_catalog_cli_mark(helper) == \
        '  [CLI: ' + ', '.join(wide[:TOOL_CATALOG_SUBS_SHOWN]) + f' +2]'


@pytest.fixture
def search_tree(tmp_path):
    """Two roots for the search-line check: `bad` — with typos in the marker, `clean` — without."""
    base = tmp_path / 'slt'
    _write(base / 'bad/ns_/ns_module.py', '''
        """Модуль с маркером в докстринге модуля.

        Ищут словом: собрать пачку
        """
    ''')
    _write(base / 'bad/ns_/ns_typo.py', '''
        def ns_typo_word(x):
            """Разложить пачку.

            Ищут словом: разложить пачку
            """
            return x

        def ns_typo_dash(x):
            """Положить в карман.

            Ищут словами - положить в карман
            """
            return x

        def ns_typo_lower(x):
            """Достать из кармана.

            ищут словами: достать из кармана
            """
            return x

        def ns_typo_upper(x):
            """Переложить карман.

            ИЩУТ СЛОВАМИ: переложить карман
            """
            return x
    ''')
    _write(base / 'clean/ns_/ns_ok.py', '''
        """Модуль с верным маркером — не находка.

        Ищут словами: собрать пачку; разложить пачку
        """

        def ns_ok_go(x):
            """Собрать пачку.

            Ищут словами: собрать пачку
            """
            return x
    ''')
    _write(base / 'clean/ns_/ns_prose.py', '''
        def ns_prose_scan(x):
            """Сканировать длинные заголовки.

            ищут дольше всего: только длинные заголовки.
            Ищутся поломки разбора — их чинят руками.
            # Ищут словами - так пишет маркер в комментарии, не в докстринге
            """
            return x
    ''')
    return base


def test_search_typos_flags_every_near_shape(search_tree):
    """Every typo shape is a finding with an exact address: «словом» and a hyphen instead of a colon.

    The lines «Ищут словами:» and "Search:" in any case are correct, not counted as a finding.
    """
    rows = tool_catalog_search_typos(search_tree / 'bad')
    assert len(rows) == 3
    assert {r['where'] for r in rows} == {'ns_/ns_module.py', 'ns_/ns_typo.py'}
    for row in rows:  # the address points exactly at the broken source line
        source = (search_tree / 'bad' / row['where']).read_text(encoding='utf-8')
        assert row['text'] in source.splitlines()[row['line'] - 1]
    assert any('Ищут словами -' in r['text'] for r in rows)


def test_search_typos_silent_on_clean_and_prose(search_tree):
    """A correct marker is not a finding; prose starting with «ищут», and a hash — neither."""
    assert tool_catalog_search_typos(search_tree / 'clean') == []


def test_search_typos_cli_exit_code(search_tree, monkeypatch, capsys):
    """`--typos ROOT`: 1 — when there are lines the search will not see, 0 — when clean."""
    import clacoto.tool_.tool_catalog as cat
    monkeypatch.setattr(sys, 'argv', ['tool_catalog', '--typos', str(search_tree / 'bad')])
    assert cat._main() == 1
    assert 'ns_/ns_typo.py' in capsys.readouterr().out
    monkeypatch.setattr(sys, 'argv', ['tool_catalog', '--typos', str(search_tree / 'clean')])
    assert cat._main() == 0


def test_repo_search_lines_are_clean():
    """The live repository: not a single «Ищут словами» line typed so the search will not see it.

    Holds the defect 06.12.2026: «Ищут словом:» and «Ищут словами -» in
    `acme-service-ai` the reranker read as prose — tools silently fell out of the
    output while the docstring looked described.
    """
    assert tool_catalog_search_typos(REPO) == []


def test_catalog_skips_nested_projects(tmp_path):
    """The layer inventory does not take nested projects.

    The defect 12.2026: a foreign project's demo stood No. 1 for the query «assemble pdf from
    markdown» — its docstring is written for a showcase, denser than the real one, and in the
    output it outweighed the real PDF assembly. The presentation (`presentation/`) left the
    layer with its move to its own slides repository — a separate pruning for it is not needed.
    """
    base = tmp_path / 'pym'
    _write(base / 'ns_/ns_own.py', '''
        def ns_own_do():
            """Does its own thing."""
    ''')
    _write(base / 'vendor/shop_tool/bin/project_ai', '#!/bin/sh\n')     # a nested project's entry
    _write(base / 'vendor/shop_tool/src/shop_ai_/shop_report.py', '''
        def shop_ai_report():
            """A foreign project's report."""
    ''')
    _write(base / 'tools/inner/src/clacoto_x/x_run.py', '''          # an entry without a bin — by namespace
        def x_run():
            """Also a foreign project."""
    ''')

    got = _by_name(base)

    assert 'ns_own_do' in got
    assert 'shop_ai_report' not in got and 'x_run' not in got
    assert not [r for r in tool_catalog(base)
                if 'shop_tool' in r['where'] or 'inner' in r['where']]


def test_catalog_root_with_own_project_mark_is_indexed(tmp_path):
    """An own `bin/project_ai` entry at a walked root does not cancel the inventory: a root is not a branch."""
    _write(tmp_path / 'bin/project_ai', '#!/bin/sh\n')
    _write(tmp_path / 'ns_/ns_top.py', '''
        def ns_top_do():
            """At the top."""
    ''')
    assert 'ns_top_do' in _by_name(tmp_path)


def test_catalog_prunes_nested_new_layout_and_artifacts(tmp_path):
    """A nested project with `.clacoto/` is not in the inventory; artifacts under it — neither.

    The layout 12.2026: the tools moved into `<project>/.clacoto/`, and next to them live
    artifacts (`report/`) — not code, they must not enter the inventory.
    """
    root = tmp_path / '.clacoto'
    _write(root / 'ns_/ns_own.py', '''
        def ns_own_do():
            """Does its own thing."""
    ''')
    _write(root / 'report/report_gen.py', '''                         # an artifact, not a tool
        def report_gen_run():
            """Assemble a pdf report."""
    ''')
    _write(root / 'vendor/shop/.clacoto/bin/cct', '#!/bin/sh\n')   # nested, not yet migrated
    _write(root / 'vendor/shop/.clacoto/shop_/shop_do.py', '''
        def shop_do():
            """A foreign project."""
    ''')

    got = _by_name(root)

    assert 'ns_own_do' in got
    assert 'report_gen_run' not in got and 'shop_do' not in got


def test_catalog_prunes_src_under_tools_dir(tmp_path):
    """The `src/` folder under `.clacoto/` is pruned: it is walked by its own root — no duplicates in the inventory.

    The ranking counts coverage over the whole inventory, and the same topic landing twice
    would shift the hit weights. Here is a slice of the mechanics: from the container `src` is not visible.
    """
    tools = tmp_path / '.clacoto'
    _write(tools / 'src' / 'shop_' / 'shop_do.py', '''
        def shop_do():
            """Does its own thing."""
    ''')
    _write(tools / 'db_' / 'db_tool.py', '''                         # a topic of the former layout — visible
        def db_tool():
            """Goes to the database."""
    ''')

    assert {r['name'] for r in tool_catalog(tools) if r['kind'] == 'func'} == {'db_tool'}
    assert {r['name'] for r in tool_catalog(tools / 'src') if r['kind'] == 'func'} == {'shop_do'}


def test_catalog_skips_layer_bootstrap_at_root(tmp_path):
    """The layer's root launch bootstrap does not enter the inventory: these are paths, not tools."""
    base = tmp_path / 'pym'
    _write(base / 'path.py', """
        \"\"\"The sys.path layout.\"\"\"
        def clacoto_tool_dirs(root):
            \"\"\"The layer roots under `root`.\"\"\"
            return []
    """)
    _write(base / 'path_test.py', """
        \"\"\"The harness tests.\"\"\"
        def test_dirs():
            \"\"\"The roots.\"\"\"
            assert clacoto_tool_dirs('.') == []
    """)
    _write(base / 'sitecustomize.py', """
        \"\"\"Launch: lay out the floors and do not disturb a foreign sitecustomize.\"\"\"
        import os
    """)
    _write(base / 'conftest.py', """
        \"\"\"Pytest sees the floors.\"\"\"
        import sys
    """)
    _write(base / 'pkg_/pkg_a.py', """
        \"\"\"The business.\"\"\"
        def pkg_a(x):
            \"\"\"Does.\"\"\"
            return x
    """)

    records = tool_catalog(base)

    assert [r['name'] for r in records if r['kind'] == 'func'] == ['pkg_a']


def test_catalog_order_ignores_floors(tmp_path):
    """The record order is by path without floors: a package move does not change the order."""
    base = tmp_path / 'pym'
    _write(base / 'harness/browser_/browser_a.py', """
        \"\"\"The browser.\"\"\"
        def browser_a():
            \"\"\"The browser business.\"\"\"
            return 1
    """)
    _write(base / 'tools/web/pager_/pager_a.py', """
        \"\"\"The pages.\"\"\"
        def pager_a():
            \"\"\"The pages business.\"\"\"
            return 1
    """)

    wheres = [r['where'] for r in tool_catalog(base) if r['kind'] == 'func']

    assert wheres == sorted(wheres, key=lambda w: TOOL_CATALOG_FLOOR.sub('', w))


def test_module_name_folds_src_and_delegates_to_the_layer():
    """The address of a file: `clacoto.pkg.mod` from the src floor, the short name from the old tools floor."""
    assert tool_catalog_module_name('src/clacoto/tool_/tool_find.py') == 'clacoto.tool_.tool_find'
    assert tool_catalog_module_name('clacoto_tools/web_/__init__.py') == 'clacoto_tools.web_'
    assert tool_catalog_module_name('web_/web_shot.py') == 'web_.web_shot'
    assert tool_catalog_module_name('web_/web_shot.py', 'clacoto_tools') == 'clacoto_tools.web_.web_shot'


def test_module_name_falls_back_without_the_layout_file(monkeypatch):
    """A plain wheel ships no clacoto_path: the src floor folds locally to the same address."""
    monkeypatch.setitem(sys.modules, 'clacoto_tools.path', None)
    _module_name_helper.cache_clear()           # the helper is resolved once per process — re-resolve for the wheel
    assert tool_catalog_module_name('src/clacoto/tool_/tool_find.py') == 'clacoto.tool_.tool_find'
    assert tool_catalog_module_name('clacoto_tools/web_/__init__.py') == 'clacoto_tools.web_'
    assert tool_catalog_module_name('clacoto_tools/mysql_/mysql_query.py') == 'clacoto_tools.mysql_.mysql_query'


def test_module_name_import_attempted_once_not_per_call(monkeypatch):
    """The absent bootstrap is probed once per process, not on every module-name call.

    Python never caches a failed import: the old per-call `try: from clacoto_path …` re-walked
    every path finder on every record — tens of thousands of failed imports per search in a wheel.
    The resolution is a property of the install: one attempt, then the cached answer.
    """
    import builtins
    monkeypatch.setitem(sys.modules, 'clacoto_tools.path', None)
    _module_name_helper.cache_clear()
    attempts = {'n': 0}
    real = builtins.__import__

    def counting(name, *args, **kwargs):
        if name == 'clacoto_tools.path':
            attempts['n'] += 1
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', counting)
    for _ in range(5):
        assert tool_catalog_module_name('src/clacoto/tool_/tool_find.py') == 'clacoto.tool_.tool_find'
    assert attempts['n'] == 1


def test_import_present_treats_the_path_bootstrap_as_present(tmp_path, monkeypatch):
    """clacoto_path is the guarded checkout bootstrap, not a dependency a wheel must ship."""
    import importlib.util
    monkeypatch.setattr(importlib.util, 'find_spec', lambda name: None)
    assert _import_present('clacoto_path', tmp_path) is True
    assert _import_present('clacoto', tmp_path) is True
    assert _import_present('some_missing_lib', tmp_path) is False   # a real absence still flags


def test_catalog_does_not_flag_the_guarded_bootstrap_import(tmp_path, monkeypatch):
    """A pip consumer: the bootstrap import under `if __package__` raises no `missing` mark.

    The wheel excludes clacoto_path on purpose and the import never runs on module import,
    so the bootstrap-carrying tools must not wear the `⚠ missing clacoto_path` warning.
    """
    import importlib.util
    base = tmp_path / 'pym'
    _write(base / 'ns_/ns_boot.py', '''
        """A module with the checkout bootstrap."""
        import sys
        from pathlib import Path

        if __package__ in (None, ''):
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            import clacoto_tools.path  # noqa: F401

        def ns_boot_do(x):
            """Does the thing."""
            return x
    ''')
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, 'find_spec',
                        lambda name: None if name == 'clacoto_path' else real(name))
    records = tool_catalog(base)
    rec = next(r for r in records if r['name'] == 'ns_boot_do')
    assert rec['missing'] == ()


def test_catalog_root_is_the_layer_root_not_the_floors_above():
    """The inventory root: the checkout root in a checkout, the package directory in a wheel —
    never `lib/pythonX` (that swept all site-packages into the inventory)."""
    from clacoto_tools.config_.config_root import config_root_layer_up
    from clacoto.tool_ import tool_catalog as tc
    root = tc.TOOL_CATALOG_ROOT
    assert root == Path(tc.__file__).resolve().parents[config_root_layer_up(tc.__file__)]
    assert (root / 'src' / 'clacoto' / 'tool_' / 'tool_catalog.py').is_file() \
        or (root / 'tool_' / 'tool_catalog.py').is_file()


def test_catalog_root_expression_in_a_fake_wheel(tmp_path):
    """Both layouts by the helper: a wheel file resolves to the package directory itself."""
    from clacoto_tools.config_.config_root import config_root_layer_up
    pkg = tmp_path / 'venv' / 'lib' / 'python3.12' / 'site-packages' / 'clacoto'
    file = pkg / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    assert file.resolve().parents[config_root_layer_up(file)] == pkg


def test_exit_contract_parser_reads_the_machine_lines():
    """One project-neutral parser reads crash/usage/no-result/refusal declarations from a docstring."""
    from clacoto.tool_.tool_catalog import tool_catalog_exit_contract
    doc = """A tool.

Exit contract:
Crash codes: 70, 42
Usage codes: 1,2
No-result codes: 3
Refusal codes: 4, 5
"""
    assert tool_catalog_exit_contract(doc) == {
        'crash': (42, 70), 'usage': (1, 2), 'no_result': (3,), 'refusal': (4, 5)}
    assert tool_catalog_exit_contract('A tool with prose only.') == {}
    assert tool_catalog_exit_contract('Crash codes: 70\nNo answer codes: 3') == {
        'crash': (70,), 'no_result': (3,)}


def test_exit_contract_is_a_catalog_record_field(tmp_path):
    """The record carries the module's contract; the cache version bumped with the field."""
    base = tmp_path / 'layer'
    _write(base / 'demo_/demo_tool.py', '''
        """Demo tool.

        Crash codes: 70, 42
        Usage codes: 2
        """

        def demo_tool_run():
            """Run the demo."""
    ''')
    rows = tool_catalog(base)
    func = next(r for r in rows if r['name'] == 'demo_tool_run')
    assert func['exit'] == {'crash': (42, 70), 'usage': (2,)}


def test_documentation_line_is_a_catalog_field(tmp_path):
    """The module docstring names its docs page; the page stem lands on every function record."""
    from clacoto.tool_.tool_catalog import (tool_catalog_doc_line, tool_catalog_documentation,
                                            tool_catalog_file_documentation,
                                            tool_catalog_module_documentation)
    base = tmp_path / 'layer'
    _write(base / 'demo_/demo_tool.py', '''"""Demo tool.

Search: demo tool.

Documentation: docs_lint
"""

def demo_tool_run():
    """Run the demo."""
''')
    func = next(r for r in tool_catalog(base) if r['name'] == 'demo_tool_run')
    assert func['documentation'] == 'docs_lint'
    doc = tool_catalog_documentation('Demo.\n\nDocumentation: `docs/tool/demo_page.md`\n')
    assert doc == 'demo_page'
    assert tool_catalog_documentation('A tool without a page.') == ''
    assert tool_catalog_doc_line('docs_lint').endswith('docs/tool/docs_lint.md')
    assert tool_catalog_doc_line('docs/tool/acme_page.md') == '📄 docs/tool/acme_page.md'
    assert tool_catalog_doc_line('') == ''
    path = base / 'demo_' / 'demo_tool.py'
    assert tool_catalog_file_documentation(path) == 'docs_lint'
    assert tool_catalog_module_documentation('no_such_module_acme') == ''


def test_search_does_not_build_topics_from_readme(tmp_path):
    """The readme table is still parsed by the old reader, but the inventory no longer takes it."""
    core = tmp_path / 'docs'
    core.mkdir()
    (core / 'readme.md').write_text(
        '| File | Contents |\n|---|---|\n| `core_page.md` | Core page |\n', encoding='utf-8')
    assert _topics(tmp_path)
    assert tool_catalog(tmp_path) == []


def test_topics_read_both_docs_indexes(tmp_path):
    """The catalog takes topics from the core index and the tools index alike."""
    core = tmp_path / 'docs'
    tools = tmp_path / 'clacoto-tools' / 'docs'
    core.mkdir()
    tools.mkdir(parents=True)
    (core / 'readme.md').write_text('| File | Contents |\n|---|---|\n| `core_page.md` | Core page |\n', encoding='utf-8')
    (tools / 'readme.md').write_text('| File | Contents |\n|---|---|\n| `tool_page.md` | Tool page |\n', encoding='utf-8')
    got = {one['name']: one['where'] for one in _topics(tmp_path)}
    assert got == {'core_page': 'docs/core_page.md', 'tool_page': 'clacoto-tools/docs/tool_page.md'}


def test_doc_line_resolves_a_page_in_the_tools_checkout(tmp_path, monkeypatch):
    """The page line names the existing tools member page, not a nonexistent root page."""
    from clacoto.tool_.tool_catalog import tool_catalog_doc_line
    page = tmp_path / 'clacoto-tools' / 'docs' / 'tool' / 'acme_page.md'
    _write(page, '# Acme page — fixture\n')
    monkeypatch.chdir(tmp_path)

    assert tool_catalog_doc_line('acme_page') == '📄 clacoto-tools/docs/tool/acme_page.md'


def test_doc_line_resolves_a_page_inside_an_installed_package(tmp_path, monkeypatch):
    """The page line is absolute when the page lives inside an installed package."""
    import clacoto.tool_.tool_catalog as catalog
    import clacoto_tools.config_.config_root as config_root
    from clacoto.tool_.tool_catalog import tool_catalog_doc_line
    package = tmp_path / 'site-packages' / 'clacoto'
    page = package / 'docs' / 'tool' / 'acme_page.md'
    _write(page, '# Acme page — fixture\n')
    work = tmp_path / 'work'
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setattr(catalog, '__file__', str(package / 'tool_' / 'tool_catalog.py'))
    monkeypatch.setattr(config_root, 'config_root_project_root', lambda: work)

    assert tool_catalog_doc_line('acme_page') == f'📄 {page.resolve().as_posix()}'


def _by_name(root):
    return {r['name']: r for r in tool_catalog(root) if r['kind'] == 'func'}


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body).lstrip(), encoding='utf-8')
