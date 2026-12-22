"""Checks for `code_deps_layers`: the inward boundary against git and the seam allowlist.

The boundary half of the `code_deps` family builds a throwaway git repository: a
committed reference is existing debt (`look`), the same reference written now stops,
and the seam allowlist mutes exactly the line it names. The consumer-project tests
pin the adapter rule: `clacoto_` reads the core free, everything else that reaches in
is a finding — per tree and per single file alike. The face tests pin the exception of
rules 3-4: a consumer crossing only frozen `module:name` pairs of `clacoto_api.CLACOTO_API_NAMES`
stands on the public face and is silent, while that same name inside the base's own floor,
a bare module import and a mixed line stay findings.

Search: code_deps layers tests, layer boundary stop look tests, seam allowlist tests,
project adapter boundary tests, frozen public face tests.
"""
import subprocess
import textwrap
from pathlib import Path

from clacoto.clacoto.code_ import code_deps as cd
from clacoto.clacoto.code_ import code_deps_layers as clayers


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
    monkeypatch.setattr(clayers, '_allow_list',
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


def test_consumer_at_a_frozen_name_is_on_the_face_unfrozen_still_stops(tmp_path):
    """Rules 3 and 4 of the split: a project tool importing frozen core names crosses the
    public face, not the inside — no finding, which is what lets a consumer repo use the
    layer's seam. The same tool reaching a core name the list does not hold stays a boundary
    finding (`project_root` has no line in `CLACOTO_API_NAMES`)."""
    _file(tmp_path, '.clacoto/tools/release_/release_.py',
          'from clacoto.commit_.commit_pr import commit_pr_gh, commit_pr_retry\n')
    _file(tmp_path, '.clacoto/tools/db_/db_query.py',
          'from clacoto.project.project import project_root\n')

    found = cd.code_deps_layers(tmp_path)

    assert [(one['from'], one['to']) for one in found] == [('db_', 'project')]


def test_the_face_does_not_open_the_core_inside_the_base(tmp_path):
    """Inside the base the exception does not run: rule 2 forbids a universal tool to reach
    into the core at all, frozen name included — the floor the site stands in decides who
    speaks, not the name it imports."""
    _file(tmp_path, 'src/clacoto/browser/browser_mod.py',
          'from clacoto.commit_.commit_pr import commit_pr_retry\n')

    found = cd.code_deps_layers(tmp_path)

    assert [(one['from'], one['to'], one['level']) for one in found] == [
        ('browser', 'commit_', cd.CODE_DEPS_STOP)]


def test_a_module_import_and_a_mixed_line_are_not_the_face(tmp_path):
    """The face is the exact pair list: importing a core module names no frozen member, and
    one line that takes a frozen name beside an unfrozen one crosses the inside too. A line
    of a frozen pair passes — the nested core included."""
    _file(tmp_path, '.clacoto/tools/ship_/ship_mod.py', '''
        import clacoto.commit_.commit_pr
        from clacoto.commit_.commit_pr import commit_pr_retry, commit_pr_view
        from clacoto.clacoto.clacoto_api import clacoto_api_check
    ''')

    found = cd.code_deps_layers(tmp_path)

    assert [one['line'] for one in found] == [1, 2]


def _file(root, name: str, code: str) -> None:
    """Write a fixture file under a tree. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3): every sibling test stands on its own."""
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _git_init(root: Path) -> None:
    """A throwaway repository: the stop/look split has no other home. Deliberate
    duplicate of the family's test helper (docs/rule/code_structure.md §3)."""
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 'test')
    _git(root, 'config', 'user.email', 'test@example.invalid')


def _git(root: Path, *args: str) -> None:
    """One git call with signing off. Deliberate duplicate of the family's test
    helper (docs/rule/code_structure.md §3)."""
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)
