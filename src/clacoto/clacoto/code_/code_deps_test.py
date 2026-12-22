"""Checks for `code_deps`: the CLI of the facade and the names it re-exports.

The facade is the public contract of the family: every module-level entry point stays
addressable through `code_deps`, the same object the sibling module defines, and the CLI
of `python -m clacoto.clacoto.code_.code_deps` answers with the boundary exit codes a
precheck line needs. The machinery itself is tested beside its own module:
`code_deps_graph_test.py`, `code_deps_layers_test.py`, `code_deps_domains_test.py`,
`code_deps_floors_test.py`.

Search: code_deps tests, code_deps CLI exit codes, facade re-export pin.
"""
import textwrap

from clacoto.clacoto.code_ import code_deps as cd
from clacoto.clacoto.code_ import code_deps_domains as cd_domains
from clacoto.clacoto.code_ import code_deps_floors as cd_floors
from clacoto.clacoto.code_ import code_deps_graph as cd_graph
from clacoto.clacoto.code_ import code_deps_layers as cd_layers
from clacoto.clacoto.code_ import code_domain as cdom

# A synthetic declaration for the graduation hook of `--domains`: the base declares no
# domain now, so the report and the boundary run against fixture names that match no
# real package.
DOMAIN_FAKE = {'demo': {'packages': ('demo_', 'code_/sub', 'code_/sub2'),
                        'skills': (), 'hooks': ()}}


def test_main_layers_exit_code_is_the_stop_count(tmp_path, capsys):
    """The CLI exit code is what a precheck line needs: zero stops, positive stops."""
    _file(tmp_path, 'toolx/toolx_mod.py', 'from clacoto.project.project import project_root\n')

    code = cd._main([str(tmp_path), '--layers'])

    assert code == 1                                   # no git here — everything is fresh
    assert 'stop 1' in capsys.readouterr().out


def test_main_domains_exit_code_is_the_stop_count(tmp_path, capsys, monkeypatch):
    """`--domains` prints the graduation report and the boundary; the code is the stop count."""
    import clacoto.clacoto.code_.code_graduation as cg_mod
    monkeypatch.setattr(cdom, 'CODE_DOMAINS', DOMAIN_FAKE)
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


def test_main_floors_exit_code_is_the_stop_count(tmp_path, capsys):
    """`--floors` prints the floors report; the code is the stop count."""
    _file(tmp_path, 'http_/http_a.py', 'from clacoto_tools.data_.data_b import data_b_thing\n')
    _file(tmp_path, 'data_/data_b.py', 'def data_b_thing() -> None:\n    return None\n')

    code = cd._main([str(tmp_path), '--floors'])

    out = capsys.readouterr().out
    assert code == 1                                   # no git here — the reach is fresh
    assert 'stop 1' in out


def test_facade_reexports_the_sibling_names():
    """The split moved the machinery into the sibling modules; the facade must hand out
    the same objects under the same names — every old import of `code_deps` keeps working."""
    assert cd.code_deps_graph is cd_graph.code_deps_graph
    assert cd.code_deps_layers is cd_layers.code_deps_layers
    assert cd.code_deps_layers_format is cd_layers.code_deps_layers_format
    assert cd.code_deps_domains is cd_domains.code_deps_domains
    assert cd.code_deps_domains_format is cd_domains.code_deps_domains_format
    assert cd.code_deps_floors is cd_floors.code_deps_floors
    assert cd.code_deps_floors_format is cd_floors.code_deps_floors_format
    assert cd.CODE_DEPS_CORE is cd_graph.CODE_DEPS_CORE
    assert cd.CODE_DEPS_SKIP is cd_graph.CODE_DEPS_SKIP
    assert cd.CODE_DEPS_MEDIA_FLOORS is cd_floors.CODE_DEPS_MEDIA_FLOORS
    assert cd.CODE_DEPS_STOP == cd_layers.CODE_DEPS_STOP
    assert cd._file_refs is cd_graph._file_refs
    assert cd._level_of is cd_layers._level_of
    assert cd._shown is cd_graph._shown


def _file(root, name: str, code: str) -> None:
    """Write a fixture file under a tree. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3): every sibling test stands on its own."""
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')
