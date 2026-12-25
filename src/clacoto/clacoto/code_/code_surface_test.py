"""The frozen-surface guard tests: the tiered verdicts and the git stop/look split.

Search: code_surface tests, frozen surface guard fixtures, private phantom unfrozen tests.

The guard judges imports against the real tree of the base it ships in, so these fixtures
name real modules — `clacoto.clacoto.clacoto_api` for a frozen core name, `clacoto_tools.file_.file_walk`
for a universal tool — and write the files under `tmp_path`. No fake base layout is pinned here.
The stop/look split against git mirrors `code_eco_test`: a committed import is debt, one written
now stops.
"""
import subprocess
from pathlib import Path

from clacoto.clacoto.code_ import code_surface


def test_surface_frozen_core_names_pass(tmp_path):
    """Names on the frozen list are the surface itself — nothing is reported."""
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto.clacoto.clacoto_api import clacoto_api_check\n'
                  'from clacoto.tool_.tool_usage_session import tool_usage_session_counts\n')
    assert code_surface.code_surface_findings(tmp_path) == []


def test_surface_universal_public_name_passes(tmp_path):
    """A public name of a universal tool package is surface without a freeze."""
    _surface_file(tmp_path, 'src/app.py', 'from clacoto_tools.file_.file_walk import file_walk\n')
    assert code_surface.code_surface_findings(tmp_path) == []


def test_surface_module_level_import_passes_in_either_tier(tmp_path):
    """Reaching a module is reaching the face: `import a.b` and `from pkg import module` pass."""
    _surface_file(tmp_path, 'src/app.py',
                  'import clacoto.clacoto.clacoto_machine\n'
                  'from clacoto.claude_.session import claude_session_transcript\n'
                  'import clacoto_path\n')
    assert code_surface.code_surface_findings(tmp_path) == []


def test_surface_bare_package_root_is_a_module_import(tmp_path):
    """`import clacoto` alone is the package root: a pass, never a crash of the whole check."""
    _surface_file(tmp_path, 'src/app.py',
                  'import clacoto\nimport clacoto_tools\nfrom clacoto import tool_\n')
    assert code_surface.code_surface_findings(tmp_path) == []


def test_surface_suite_helpers_do_not_ship():
    """`conftest.py` and a `tests` folder are test code; a module beside them ships."""
    assert not code_surface._is_production(Path('src/conftest.py'))
    assert not code_surface._is_production(Path('tests/settings_fixture.py'))
    assert code_surface._is_production(Path('src/tests_/runner.py'))


def test_surface_private_name_is_flagged(tmp_path):
    """An underscore name behind the face is internals — a finding, fresh without git history."""
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto.clacoto.clacoto_machine import _machine_stamp_write\n')
    found = code_surface.code_surface_findings(tmp_path)
    assert [(one['kind'], one['level']) for one in found] == [('private', 'stop')]
    assert found[0]['name'] == 'clacoto.clacoto.clacoto_machine:_machine_stamp_write'


def test_surface_private_module_is_flagged_once(tmp_path):
    """A module with a private segment is internals itself; names inside it are not re-counted."""
    _surface_file(tmp_path, 'src/app.py', 'from clacoto.clacoto._hidden import thing\n')
    found = code_surface.code_surface_findings(tmp_path)
    assert [(one['kind'], one['name']) for one in found] == \
        [('private', 'clacoto.clacoto._hidden')]


def test_surface_phantom_module_is_flagged(tmp_path):
    """A module the base does not have is a phantom — a finding on the module."""
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto.clacoto.clacoto_no_such import anything\n'
                  'import clacoto.ghost_pkg.deep\n')
    found = code_surface.code_surface_findings(tmp_path)
    assert [(one['kind'], one['name']) for one in found] == \
        [('phantom', 'clacoto.clacoto.clacoto_no_such'), ('phantom', 'clacoto.ghost_pkg.deep')]


def test_surface_unfrozen_core_name_is_flagged(tmp_path):
    """A public name crossing into the core without a freeze line is the gap the guard shows."""
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto.clacoto.clacoto_hook import clacoto_hook_run\n')
    found = code_surface.code_surface_findings(tmp_path)
    assert [(one['kind'], one['level']) for one in found] == [('unfrozen', 'stop')]
    assert 'CLACOTO_API_NAMES' in found[0]['what']


def test_surface_tools_path_names_judged_as_tools(tmp_path):
    """The moved bootstrap lives on the tools root: its public name passes, a private one is internals."""
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto_tools.path import clacoto_path_bootstrap\n'
                  'from clacoto_tools.path import _bootstrap_internals\n')
    found = code_surface.code_surface_findings(tmp_path)
    assert [(one['kind'], one['name']) for one in found] == \
        [('private', 'clacoto_tools.path:_bootstrap_internals')]


def test_surface_sibling_extension_is_out_of_scope(tmp_path):
    """`clacoto_something` roots are sibling extensions, not the base contract — never judged."""
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto_gallery import server\n'
                  'import clacoto_carousel_tools\n')
    assert code_surface.code_surface_findings(tmp_path) == []


def test_surface_lazy_and_string_refs_are_judged(tmp_path):
    """An import inside a function and an `import_module` name are imports too."""
    _surface_file(tmp_path, 'src/app.py',
                  'import importlib\n'
                  'def go():\n'
                  '    from clacoto.clacoto.clacoto_hook import clacoto_hook_run\n'
                  '    return importlib.import_module("clacoto.ghost_pkg")\n')
    found = code_surface.code_surface_findings(tmp_path)
    assert sorted((one['kind'], one['name']) for one in found) == \
        [('phantom', 'clacoto.ghost_pkg'), ('unfrozen', 'clacoto.clacoto.clacoto_hook:clacoto_hook_run')]


def test_surface_constants_are_not_import_sites(tmp_path):
    """A dotted string that only names something — an entry-point group, a probe — is not judged."""
    _surface_file(tmp_path, 'src/app.py',
                  "GROUP = 'clacoto.extensions'\n"
                  "data = {'entry-points': {'clacoto.extensions': {'x': 'clacoto.ghost:thing'}}}\n"
                  "mod = pytest.importorskip('clacoto.ghost_optional')\n")
    assert code_surface.code_surface_findings(tmp_path) == []


def test_surface_committed_production_stops_committed_test_line_looks(tmp_path):
    """The levels: shipped code stops on its face debt, committed test debt is a survey."""
    _surface_git_init(tmp_path)
    _surface_file(tmp_path, 'src/app.py',
                  'from clacoto.clacoto.clacoto_hook import clacoto_hook_run\n')
    _surface_file(tmp_path, 'src/app_test.py',
                  'from clacoto.clacoto.clacoto_hook import clacoto_hook_run\n')
    _surface_git(tmp_path, 'add', '-A')
    _surface_git(tmp_path, 'commit', '-q', '-m', 'base')
    spot = tmp_path / 'src' / 'app_test.py'
    spot.write_text(spot.read_text(encoding='utf-8') +
                    'from clacoto_tools.file_.file_walk import _walk_junk_inside\n', encoding='utf-8')
    found = code_surface.code_surface_findings(tmp_path)
    by_place = {(one['file'].rsplit('/src/', 1)[-1], one['line'], one['level'])
                for one in found}
    assert by_place == {('app.py', 1, 'stop'),              # committed, but shipped — stops
                        ('app_test.py', 1, 'look'),          # committed test debt — a survey
                        ('app_test.py', 2, 'stop')}          # a test line written now — stops


def test_surface_top_level_core_imports_are_judged(tmp_path):
    """A core-in-place package reached top-level is judged too: frozen passes, the rest does not."""
    _surface_file(tmp_path, 'src/app.py',
                  'import clacoto.hook_.claude_hook.claude_hook\n'                                # module level
                  'from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli\n'           # frozen
                  'from clacoto.hook_.claude_hook.gate.claude_hook_gate import claude_hook_gate_off\n'   # frozen
                  'from clacoto.hook_.claude_hook.claude_hook import _hook_internals\n'           # private
                  'from clacoto.hook_.claude_hook.claude_hook import a_public_unfrozen_name\n'    # unfrozen
                  'from tool_.ghost_tool import thing\n')                           # phantom
    found = code_surface.code_surface_findings(tmp_path)
    assert [(one['kind'], one['name'], one['level']) for one in found] == [
        ('private', 'clacoto.hook_.claude_hook.claude_hook:_hook_internals', 'stop'),
        ('unfrozen', 'clacoto.hook_.claude_hook.claude_hook:a_public_unfrozen_name', 'stop'),
        ('phantom', 'tool_.ghost_tool', 'stop')]


def _surface_file(root: Path, rel: str, text: str) -> None:
    spot = root / rel
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')


def _surface_git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)


def _surface_git_init(root: Path) -> None:
    _surface_git(root, 'init', '-q')
    _surface_git(root, 'config', 'user.name', 'test')
    _surface_git(root, 'config', 'user.email', 'test@example.invalid')
