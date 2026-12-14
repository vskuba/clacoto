"""`clacoto_path_test`: the layer layout works from a clean shell in all three modes.

The layer in tests is a toy (copies of `clacoto_path.py` and `sitecustomize.py` + a couple
of packages on both floors): testing addresses, not the live repository. Each scene is
raised by a separate `python` with an empty environment — like a human in a shell.

Three promises this file holds:
    (a) `PYTHONPATH=<layer>`       — one variable is enough, no code edits;
    (b) `sys.path.insert` + import — one import is enough in a hook file;
    (c) `pythonpath` in pytest-ini — one line (plus the import line in conftest).
The project's shadow is sacred: a project package overrides the layer, topics sit right after the
layer root, stdlib — below all. The old flat layout must survive both import
and `expand` — projects keep a pinned submodule.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent

CLEAN = {'PATH': '/usr/bin:/bin', 'HOME': '/tmp'}
# ^ «like in a shell» environment: without PYTHONPATH and machine variables.


def _layer(base: Path) -> Path:
    """Toy layer of the new layout: copies of the wrapper + a package on each floor."""
    core = base / 'layer'
    (core / 'hooks' / 'pkg_a').mkdir(parents=True)
    (core / 'hooks' / 'pkg_a' / '__init__.py').write_text('MARK = "a"\n', encoding='utf-8')
    (core / 'scripts' / 'pkg_s').mkdir(parents=True)
    (core / 'scripts' / 'pkg_s' / '__init__.py').write_text('MARK = "s"\n', encoding='utf-8')
    (core / 'tools' / 't1' / 'pkg_b').mkdir(parents=True)
    (core / 'tools' / 't1' / 'pkg_b' / '__init__.py').write_text('', encoding='utf-8')
    (core / 'tools' / 't1' / 'pkg_b' / 'mod.py').write_text('MARK = "b"\n', encoding='utf-8')
    shutil.copyfile(REPO / 'clacoto_path.py', core / 'clacoto_path.py')
    shutil.copyfile(REPO / 'sitecustomize.py', core / 'sitecustomize.py')
    return core


def _run(code: str, env: dict, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-c', code], env=env, cwd=cwd,
                          capture_output=True, text=True, timeout=60)


def _py_code(snippet: str, code: str) -> str:
    return 'import sys\n' + snippet + code


# ————— (a) PYTHONPATH —————


def test_pythonpath_mode_imports_both_floors(tmp_path):
    """PYTHONPATH=layer — both the `hooks/`/`scripts/` floors and a topic from `tools/` import without edits."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    done = _run('import pkg_a, pkg_s, pkg_b.mod; print(pkg_a.MARK, pkg_s.MARK, pkg_b.mod.MARK)', env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['a', 's', 'b']


def test_plugin_floor_needs_enable_and_clacoto_dependency(tmp_path, monkeypatch):
    """A plugin floor — `<installPath>/harness` from the installations registry: only for an enabled plugin with a clacoto dependency.

    Plugins live outside the layer (each in its own marketplace): the registry
    `~/.claude/plugins/installed_plugins.json` stores `installPath` (a list of records by
    scopes or a single record), and a directory counts as a floor only if the `.claude-plugin/plugin.json` manifest
    lists a dependency on clacoto. A disabled plugin puts no floor on the path, but its package's address
    is composed anyway; a plugin without the dependency gives no floor at all.
    """
    import clacoto_path
    from clacoto_path import (clacoto_path_module_name, clacoto_path_module_path,
                              clacoto_path_plugin_floors, clacoto_path_topic_dirs)

    core = _layer(tmp_path)
    home = tmp_path / 'home'
    plug = tmp_path / 'plugins-cache'
    # p1: list of records by scopes, clacoto dependency — floors exist
    for one in ('hooks', 'scripts'):
        (plug / 'p1' / one).mkdir(parents=True)
    (plug / 'p1' / 'hooks' / 'pkg_c.py').write_text('MARK = "c"\n', encoding='utf-8')
    (plug / 'p1' / 'scripts' / 'pkg_k.py').write_text('MARK = "k"\n', encoding='utf-8')
    (plug / 'p1' / 'harness').mkdir(parents=True)        # former floor: fallback for one more release
    (plug / 'p1' / 'harness' / 'pkg_e.py').write_text('MARK = "e"\n', encoding='utf-8')
    (plug / 'p1' / '.claude-plugin').mkdir(parents=True)
    (plug / 'p1' / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'p1', 'dependencies': ['clacoto']}), encoding='utf-8')
    # p2: single dict record, no clacoto dependency — no floor
    (plug / 'p2' / 'harness').mkdir(parents=True)
    (plug / 'p2' / 'harness' / 'pkg_d.py').write_text('MARK = "d"\n', encoding='utf-8')
    (plug / 'p2' / '.claude-plugin').mkdir(parents=True)
    (plug / 'p2' / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'p2', 'dependencies': [{'name': 'other'}]}), encoding='utf-8')
    # p3: enabled, but without floor directories — no floor
    (plug / 'p3').mkdir(parents=True)
    (home / '.claude' / 'plugins').mkdir(parents=True)
    (home / '.claude' / 'plugins' / 'installed_plugins.json').write_text(json.dumps({
        'version': 2,
        'plugins': {
            'p1@mp': [{'scope': 'user', 'installPath': str(plug / 'p1')}],   # list of records
            'p2@mp': {'scope': 'user', 'installPath': str(plug / 'p2')},     # single record
            'p3@mp': [{'scope': 'user', 'installPath': str(plug / 'p3')}],
        }}), encoding='utf-8')
    (home / '.claude' / 'settings.json').write_text(json.dumps({'enabledPlugins': {
        'p1@mp': True, 'p2@mp': True, 'p3@mp': False}}), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    clacoto_path._PLUGIN_FLOORS.clear()

    floors = {(name, floor) for name, floor in clacoto_path_plugin_floors()}
    assert floors == {(name, str(plug / 'p1' / one)) for name in ('p1',)
                      for one in ('hooks', 'scripts', 'harness')}   # each directory — a pair
    # no dependency and no floor — empty
    assert not any(name in ('p2', 'p3') for name, _ in floors)
    # enabled p1: floors on the path; the address with a floor is composed regardless of whether it is enabled
    path_dirs = clacoto_path_topic_dirs(str(core))
    assert str(plug / 'p1' / 'hooks') in path_dirs and str(plug / 'p1' / 'scripts') in path_dirs
    assert str(plug / 'p1' / 'harness') in path_dirs    # fallback former floor — one more release
    assert clacoto_path_module_name(str(plug / 'p1' / 'hooks' / 'pkg_c.py')) == 'pkg_c'
    assert clacoto_path_module_path('pkg_c', core=str(core)) == plug / 'p1' / 'hooks' / 'pkg_c.py'

    env = {**CLEAN, 'HOME': str(home), 'PYTHONPATH': str(core)}
    done = _run('import pkg_c, pkg_k, pkg_e; print(pkg_c.MARK, pkg_k.MARK, pkg_e.MARK)', env)
    assert done.returncode == 0, done.stderr                    # enabled — packages are visible
    assert done.stdout.split() == ['c', 'k', 'e']
    done = _run('import importlib.util; print(importlib.util.find_spec("pkg_d") is None)', env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'True'                      # p2 without dependency — no floor

    off = tmp_path / 'home-off'                               # disabled — no floor on the path
    shutil.copytree(home, off)
    (off / '.claude' / 'settings.json').write_text(
        json.dumps({'enabledPlugins': {'p1@mp': False, 'p2@mp': True}}), encoding='utf-8')
    done = _run('import importlib.util\n'
                'print(all(importlib.util.find_spec(one) is None\n'
                '          for one in ("pkg_c", "pkg_k", "pkg_e")))',
                {**CLEAN, 'HOME': str(off), 'PYTHONPATH': str(core)})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'True'

    flat = tmp_path / 'home-flat'                             # a flat registry is also accepted
    (flat / '.claude' / 'plugins').mkdir(parents=True)
    (flat / '.claude' / 'plugins' / 'installed_plugins.json').write_text(
        json.dumps({'p1@mp': {'installPath': str(plug / 'p1')}}), encoding='utf-8')
    monkeypatch.setenv('HOME', str(flat))
    assert {f for n, f in clacoto_path_plugin_floors() if n == 'p1'} == {
        str(plug / 'p1' / one) for one in ('hooks', 'scripts', 'harness')}

    bad = tmp_path / 'home-bad'                               # broken registry — empty, but no crash
    (bad / '.claude' / 'plugins').mkdir(parents=True)
    (bad / '.claude' / 'plugins' / 'installed_plugins.json').write_text('{broken', encoding='utf-8')
    monkeypatch.setenv('HOME', str(bad))
    assert clacoto_path_plugin_floors() == []
    done = _run('import pkg_a; print(pkg_a.MARK)', {**CLEAN, 'HOME': str(bad), 'PYTHONPATH': str(core)})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'a'                         # the layer lives without the registry too


def test_plugin_enabled_settings_rule(tmp_path):
    """Enablement rule: user, project on top, `local` on top of the project, explicit false — false."""
    from clacoto_path import clacoto_path_plugin_enabled

    home = tmp_path / 'home'
    (home / '.claude').mkdir(parents=True)
    (home / '.claude' / 'settings.json').write_text(json.dumps({'enabledPlugins': {
        'p1@mp': True, 'p2@mp': True, 'p3@mp': True, 'p4@mp': True}}), encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / '.claude').mkdir(parents=True)
    (proj / '.claude' / 'settings.json').write_text(json.dumps({'enabledPlugins': {
        'p2@mp': False, 'p3@mp': True, 'p4@mp': True, 'p5@mp': 'true', 'p7@mp': 'false',
        'p6@mp': 'false'}}), encoding='utf-8')
    (proj / '.claude' / 'settings.local.json').write_text(json.dumps({'enabledPlugins': {
        'p3@mp': False, 'p6@mp': True}}), encoding='utf-8')
    enabled = lambda name: clacoto_path_plugin_enabled(name, cwd=proj, home=home)
    assert enabled('p1')                              # the user's truth lives there
    assert not enabled('p2')                          # the project turns off its user
    assert not enabled('p3')                          # local overrides the project
    assert enabled('p4')                              # simply enabled
    assert enabled('p5') and not enabled('p7')        # string values — as strings
    assert enabled('p6')                              # local overrides the project's false
    assert not enabled('p8')                          # the key is nowhere — disabled
    # the project directory is gone — the decision stays home
    assert clacoto_path_plugin_enabled('p1', cwd=tmp_path / 'void', home=home)
    assert not clacoto_path_plugin_enabled('nope', cwd=proj, home=tmp_path / 'nohome')


def test_plugin_enabled_survives_broken_settings(tmp_path):
    """A broken or foreign `settings.json` — not enabled, but no crash: the hook lives without settings."""
    from clacoto_path import clacoto_path_plugin_enabled

    home = tmp_path / 'home'
    (home / '.claude').mkdir(parents=True)
    (home / '.claude' / 'settings.json').write_text('{broken', encoding='utf-8')
    assert not clacoto_path_plugin_enabled('p1', cwd=tmp_path, home=home)
    (home / '.claude' / 'settings.json').write_text('{"enabledPlugins": "not a dict"}',
                                                    encoding='utf-8')
    assert not clacoto_path_plugin_enabled('p1', cwd=tmp_path, home=home)
    assert not clacoto_path_plugin_enabled('p1', cwd=tmp_path, home=tmp_path / 'no-home')


def test_pythonpath_mode_project_shadows_layer(tmp_path):
    """A project package overrides the layer: order — project, layer root, layer topics."""
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    (proj / 'config').mkdir(parents=True)
    (proj / 'config' / '__init__.py').write_text('MARK = "own"\n', encoding='utf-8')
    (core / 'tools' / 't1' / 'config').mkdir(parents=True)
    (core / 'tools' / 't1' / 'config' / '__init__.py').write_text('MARK = "layer"\n',
                                                                  encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': f'{proj}{os.pathsep}{core}'}
    code = ('import sys\n'
            'from pathlib import Path\n'
            'import config\n'
            'import clacoto_path as cp\n'
            'print(config.MARK,\n'
            '      sys.path.index(str(Path(config.__file__).parent.parent))'
            ' < sys.path.index(str(cp.CLACOTO_PATH_CORE)))\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['own', 'True']


def test_pythonpath_mode_topics_stay_after_core(tmp_path):
    """Topics are inserted right after the layer root, not at the start: the project's shadow lives on the left."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    done = _run(_py_code(
        'import clacoto_path as cp, sys\n'
        'i = sys.path.index(str(cp.CLACOTO_PATH_CORE))\n'
        't = sys.path.index(cp.clacoto_path_topic_dirs()[1])\n'
        'p = sys.path.index(cp.clacoto_path_topic_dirs()[0])\n'
        'print(i < p, i < t, cp.clacoto_path_expand() == [])\n', ''), env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'True', 'True']


def test_sitecustomize_does_not_break_startup_without_layer(tmp_path):
    """A layer without `clacoto_path.py` but with `sitecustomize.py`: the interpreter starts cleanly."""
    core = _layer(tmp_path)
    (core / 'clacoto_path.py').unlink()
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    done = _run('print("alive")', env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'alive'


def test_sitecustomize_chains_to_shadowed_one(tmp_path):
    """A foreign `sitecustomize` behind ours does not disappear: the next one on the path is called."""
    core = _layer(tmp_path)
    other = tmp_path / 'system'
    other.mkdir()
    (other / 'sitecustomize.py').write_text("open(r'{}', 'w').close()\n"
                                            .format(tmp_path / 'chained'),
                                            encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': f'{core}{os.pathsep}{other}'}
    done = _run('print("ok")', env)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / 'chained').is_file()


# ————— (b) sys.path.insert —————


def test_bootstrap_mode_imports_layer(tmp_path):
    """Hook file: `sys.path.insert` of the layer root + `import clacoto_path` — the floors are expanded."""
    core = _layer(tmp_path)
    hook = tmp_path / 'hook.py'
    hook.write_text('import sys\n'
                    'from pathlib import Path\n'
                    f'sys.path.insert(0, {str(core)!r})\n'
                    'import clacoto_path  # noqa: F401\n'
                    'import pkg_b.mod\n'
                    'print(pkg_b.mod.MARK)\n', encoding='utf-8')
    done = subprocess.run([sys.executable, str(hook)], env=dict(CLEAN),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'b'


def test_bootstrap_is_noop_for_old_flat_layer(tmp_path):
    """Old flat checkout: expand adds nothing, packages are in the root anyway."""
    flat = tmp_path / 'flat'
    (flat / 'pkg_f').mkdir(parents=True)
    (flat / 'pkg_f' / '__init__.py').write_text('MARK = "f"\n', encoding='utf-8')
    shutil.copyfile(REPO / 'clacoto_path.py', flat / 'clacoto_path.py')
    env = {**CLEAN, 'PYTHONPATH': str(flat)}
    done = _run('import pkg_f\n'
                f'flat_core = {str(flat)!r}\n'
                'import clacoto_path as cp\n'
                'print(pkg_f.MARK, cp.clacoto_path_topic_dirs(flat_core) == [],\n'
                '      cp.clacoto_path_expand(flat_core) == [])\n', env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['f', 'True', 'True']


# ————— (c) pytest-ini pythonpath —————


def test_pytest_ini_mode(tmp_path):
    """Mode (c): `pythonpath = .core` in ini + an import line in conftest — the test sees the layer."""
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    proj.mkdir()
    (proj / '.core').symlink_to(core)
    (proj / 'pytest.ini').write_text('[pytest]\npythonpath = .core\n', encoding='utf-8')
    (proj / 'conftest.py').write_text('import clacoto_path  # noqa: F401\n', encoding='utf-8')
    (proj / 'test_use.py').write_text('import pkg_b.mod\n\n\ndef test_layer_visible():\n'
                                      '    assert pkg_b.mod.MARK == "b"\n', encoding='utf-8')
    env = dict(CLEAN)
    env.pop('PYTHONPATH', None)
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           'test_use.py'],
                          env=env, cwd=proj, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


# ————— pure helpers —————


@pytest.mark.parametrize('where, want', [
    ('tools/dev/tool_/tool_find.py', 'tool_.tool_find'),
    ('hooks/claude_hook/claude_hook.py', 'claude_hook.claude_hook'),
    ('hooks/claude_hook/gate/claude_hook_gate.py', 'claude_hook.gate.claude_hook_gate'),
    ('plugin/claude_/hook/claude_hook.py', 'claude_hook.claude_hook'),   # former floor: old-year statistics lines
    ('tools/data/mysql_/mysql_query.py', 'mysql_.mysql_query'),
    ('browser_/browser_tab.py', 'browser_.browser_tab'),      # old flat layout
    ('tools/dev/ai/ai_llm.py', 'ai.ai_llm'),
    ('tools/web/web_/__init__.py', 'web_'),
    ('plugins/p1/harness/pkg/mod.py', 'pkg.mod'),                # former plugin floor — not the address
    ('plugins/p1/hooks/pkg/mod.py', 'pkg.mod'),                  # new-layout plugin floor
    ('scripts/claude_plugin/claude_plugin_ext.py', 'claude_plugin.claude_plugin_ext'),
    ('claude_/hook/claude_hook.py', 'claude_hook.claude_hook'),  # former flat — old-year lines
    ('claude_/claude_ext.py', 'claude_plugin.claude_plugin_ext'),
    ('hooks/hooks.py', 'hooks.hooks'),                           # project `hooks/` directory — not a floor
])
def test_module_name_both_layouts(where, want):
    """The name on paper — always `pkg.module`, from any floor and in the old layout too."""
    from clacoto_path import clacoto_path_module_name
    assert clacoto_path_module_name(where) == want


def test_module_path_round_trip_on_real_repo():
    """Path → name → path: the module address returns to the same layout."""
    from clacoto_path import clacoto_path_module_name, clacoto_path_module_path
    found = clacoto_path_module_path('tool_.tool_find', core=REPO)
    assert found == REPO / 'tools' / 'dev' / 'tool_' / 'tool_find.py'
    assert clacoto_path_module_name(str(found.relative_to(REPO)), core=REPO) == 'tool_.tool_find'
    # a package from the `hooks/` floor is found the same way (external plugin floors — see the separate test)
    found = clacoto_path_module_path('claude_hook.claude_hook', core=REPO)
    assert found == REPO / 'hooks' / 'claude_hook' / 'claude_hook.py'
    # a former name from statistics lines returns to the new address the same way
    assert clacoto_path_module_path('claude_.hook.claude_hook', core=REPO) == found
    # the gate moved once: statistics lines with the former name fold to the new address
    gate = clacoto_path_module_path('claude_hook.gate.claude_hook_gate_deploy', core=REPO)
    assert gate == REPO / 'hooks' / 'claude_hook' / 'gate' / 'claude_hook_gate_deploy.py'
    assert clacoto_path_module_path('claude_hook.gate.claude_gate_deploy', core=REPO) == gate
    assert clacoto_path_module_path('claude_.hook.gate.claude_gate_deploy', core=REPO) == gate


@pytest.mark.parametrize('rel, want', [
    ('tools/dev/tool_/tool_find.py', 'tool_'),
    ('tools/data/mysql_/mysql_query.py', 'mysql_'),
    ('hooks/claude_hook/claude_hook.py', 'claude_hook'),
    ('scripts/claude_plugin/claude_plugin_ext.py', 'claude_plugin'),
    ('tools/dev/claude_/session/claude_session.py', 'claude_'),
    ('docs/tool_typo.md', 'docs'),
    ('browser_/browser_tab.py', 'browser_'),                  # old flat layout
    ('plugins/p1/harness/pkg/mod.py', 'pkg'),                 # plugin floor — not an area
    ('plugins/p1/hooks/pkg/mod.py', 'pkg'),                   # new-layout plugin floor
])
def test_owner_by_relative_path(rel, want):
    """The owner area — by the path segment; the floor does not enter it."""
    from clacoto_path import clacoto_path_owner
    assert clacoto_path_owner(REPO, REPO / rel) == want


def test_layer_root_finds_new_and_old(tmp_path):
    """The layer root is recognized in the new layout (by the file) and in the old one (by the pair of markers)."""
    from clacoto_path import clacoto_path_layer_root
    core = _layer(tmp_path)
    inside = core / 'tools' / 't1' / 'pkg_b' / 'mod.py'
    assert clacoto_path_layer_root(inside) == core
    flat = tmp_path / 'flat'
    (flat / 'project_').mkdir(parents=True)
    (flat / 'requirements.txt').write_text('', encoding='utf-8')
    (flat / 'project_' / 'project_.py').write_text('', encoding='utf-8')
    deep = flat / 'project_' / 'bin'
    deep.mkdir()
    assert clacoto_path_layer_root(deep / 'x.py') == flat
    # a topic directory alone does not count as a root: no markers
    assert clacoto_path_layer_root(core / 'tools' / 't1') != core / 'tools' / 't1'


def test_layer_dirs_lists_packages_of_both_floors(tmp_path):
    """The layer package showcase: from all floors; the layout floors themselves are not in the list."""
    core = _layer(tmp_path)
    from clacoto_path import clacoto_path_layer_dirs
    names = [p.name for p in clacoto_path_layer_dirs(core)]
    assert 'pkg_a' in names and 'pkg_s' in names and 'pkg_b' in names
    assert 'tools' not in names and 'hooks' not in names and 'scripts' not in names
