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


# ————— same-name merge of packages —————

GLUE = 'from pkgutil import extend_path\n__path__ = extend_path(__path__, __name__)\n'


def _merge_code(extra: str, tail: str) -> str:
    return 'import sys\n' + extra + tail


def test_merge_glue_package_sees_the_plain_dir(tmp_path):
    """Project's `__init__.py` + glue, the layer's directory without one: after the merge both modules import.

    Without the finder the first `__init__.py` in the path swallows the same-named
    directory: the layer's `sub` is not even looked at. With it — the union of directories.
    """
    core = _layer(tmp_path)
    twin = core / 'tools' / 't1' / 'pkg_t'
    twin.mkdir(parents=True)
    (twin / 'sub.py').write_text('MARK = "layer"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / 'pkg_t').mkdir(parents=True)
    (proj / 'pkg_t' / '__init__.py').write_text(GLUE, encoding='utf-8')
    (proj / 'pkg_t' / 'own.py').write_text('MARK = "proj"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code(f'sys.path.insert(0, {str(proj)!r})\n',
                       'import pkg_t.own, pkg_t.sub\n'
                       'print(pkg_t.own.MARK, pkg_t.sub.MARK, '
                       'len(set(pkg_t.__path__)) == len(list(pkg_t.__path__)))\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj', 'layer', 'True']


def test_merge_layer_init_package_gains_the_project_dir(tmp_path):
    """The project's directory without `__init__.py` beside the layer's living package: the project's modules are visible.

    This is the silent swallowing, now undone: before, `pkg_u` settled on the layer's
    `__init__.py` and the project's `own.py` was simply not there for the import.
    """
    core = _layer(tmp_path)
    twin = core / 'tools' / 't1' / 'pkg_u'
    twin.mkdir(parents=True)
    (twin / '__init__.py').write_text('MARK = "layer-init"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / 'pkg_u').mkdir(parents=True)
    (proj / 'pkg_u' / 'own.py').write_text('MARK = "proj"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code(f'sys.path.insert(0, {str(proj)!r})\n',
                       'import pkg_u, pkg_u.own\nprint(pkg_u.MARK, pkg_u.own.MARK)\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['layer-init', 'proj']


def test_merge_leaves_the_namespace_package_namespace(tmp_path):
    """Two directories without `__init__.py` — the namespace machinery does its job; the finder must not replace it."""
    core = _layer(tmp_path)
    twin = core / 'tools' / 't1' / 'pkg_v'
    twin.mkdir(parents=True)
    (twin / 'sub.py').write_text('MARK = "layer"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / 'pkg_v').mkdir(parents=True)
    (proj / 'pkg_v' / 'own.py').write_text('MARK = "proj"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code(f'sys.path.insert(0, {str(proj)!r})\n',
                       'import pkg_v.own, pkg_v.sub\nprint(type(pkg_v.__path__).__name__)\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == '_NamespacePath'


def test_merge_does_not_touch_plain_modules(tmp_path):
    """The same-named module (not package) of two floors: the earlier wins as before, the finder passes through."""
    core = _layer(tmp_path)
    (core / 'tools' / 't1' / 'modx.py').write_text('MARK = "layer"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    proj.mkdir()
    (proj / 'modx.py').write_text('MARK = "proj"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code(f'sys.path.insert(0, {str(proj)!r})\n',
                       'import modx, os\nprint(modx.MARK, os.path.dirname(modx.__file__) == {0!r})\n'
                       .format(str(proj)))
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj', 'True']


def test_merge_install_is_idempotent(tmp_path):
    """Installing the finder twice more changes nothing: the marker counts one finder per process."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import sys, clacoto_path\n'
            'count = lambda: sum(1 for f in sys.meta_path '
            "if getattr(f, '_clacoto_merge_finder', False))\n"
            'print(count(), clacoto_path.clacoto_path_merge_install(), count())\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['1', 'False', '1']


def test_floors_land_after_the_project_root(tmp_path):
    """Append semantics, verified (the promise of the module docstring): project root, then the layer, then the floors."""
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    proj.mkdir()
    env = {**CLEAN, 'PYTHONPATH': os.pathsep.join([str(proj), str(core)])}
    code = ('import os, sys\n'
            'proj, core = os.environ["PYTHONPATH"].split(os.pathsep)\n'
            'floors = [os.path.join(core, *part) for part in '
            "[('hooks',), ('scripts',), ('tools', 't1')]]\n"
            'print(sys.path.index(proj) < sys.path.index(core) '
            '< min(sys.path.index(one) for one in floors))\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'True'


def test_merge_relative_entry_glue_adds_no_duplicates(tmp_path):
    """A floor written relatively (as a consumer's `pythonpath` writes it): the glue must add no second copy.

    The finder spells locations exactly as `extend_path` does — `os.path.join(raw entry, name)`
    — otherwise the hand-written glue would compare strings and duplicate the directory.
    """
    core = _layer(tmp_path)
    tools = tmp_path / 'proj' / '.clacoto' / 'tools'
    pkg = tools / 'pkg_w'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text(GLUE, encoding='utf-8')
    (pkg / 'own.py').write_text('MARK = "proj"\n', encoding='utf-8')
    twin = core / 'tools' / 't1' / 'pkg_w'
    twin.mkdir(parents=True)
    (twin / 'sub.py').write_text('MARK = "layer"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code("sys.path.insert(0, '.clacoto/tools')\n",
                       'import pkg_w.own, pkg_w.sub\n'
                       'print(len(pkg_w.__path__) == len(set(pkg_w.__path__)), '
                       'pkg_w.own.MARK, pkg_w.sub.MARK)\n')
    done = _run(code, env, cwd=tools.parent.parent)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'proj', 'layer']


def test_merge_never_shadows_an_installed_library(tmp_path):
    """A plain project `email/` first on the path: `email.utils` still resolves to the stdlib.

    Before the finder a regular package won over a namespace portion, so the project's plain
    `email/` was ignored. The merge keeps that: an installed library is never a merge target and
    the project directory is not glued into its `__path__` — otherwise `email/utils.py` in the
    project would shadow `email.utils`.
    """
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    (proj / 'email').mkdir(parents=True)
    (proj / 'email' / 'utils.py').write_text('MARK = "proj-shadow"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code(f'sys.path.insert(0, {str(proj)!r})\n',
                       'import os, email, email.utils\n'
                       f'proj = {str(proj)!r}\n'
                       'print(hasattr(email.utils, "formataddr"), '
                       'email.utils.__file__.startswith(proj), '
                       'any(os.path.realpath(p).startswith(os.path.realpath(proj)) '
                       'for p in email.__path__))\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'False', 'False']


def test_merge_skips_install_dir_but_merges_a_floor_below_it(tmp_path):
    """A fake installation directory is skipped as a merge floor; a floor nested under it still merges.

    The pip layout puts layer floors below site-packages: the installation directory itself must
    not contribute its same-named package, but a floor nested under it is an ordinary directory.
    The cached install-dir set is pointed at the fake installation, as a test may.
    """
    core = _layer(tmp_path)
    inst = tmp_path / 'inst'                        # the fake purelib
    (inst / 'pkg_m').mkdir(parents=True)
    (inst / 'pkg_m' / 'rootmod.py').write_text('MARK = "install-root"\n', encoding='utf-8')
    nested = inst / 'clacoto' / 'tools' / 'service'   # a floor BELOW the installation directory
    (nested / 'pkg_m').mkdir(parents=True)
    (nested / 'pkg_m' / '__init__.py').write_text('MARK = "nested-init"\n', encoding='utf-8')
    (nested / 'pkg_m' / 'nestedmod.py').write_text('MARK = "nested"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / 'pkg_m').mkdir(parents=True)
    (proj / 'pkg_m' / 'projmod.py').write_text('MARK = "proj"\n', encoding='utf-8')

    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _merge_code(
        f'sys.path.insert(0, {str(nested)!r})\n'
        f'sys.path.insert(0, {str(inst)!r})\n'
        f'sys.path.insert(0, {str(proj)!r})\n'
        'import os, clacoto_path\n'
        f'clacoto_path._INSTALL_DIRS = {{os.path.normcase(os.path.realpath({str(inst)!r}))}}\n',
        'import pkg_m, pkg_m.projmod, pkg_m.nestedmod\n'
        'print(pkg_m.projmod.MARK, pkg_m.nestedmod.MARK, pkg_m.MARK)\n'
        f'inst_pkg = {str(inst / "pkg_m")!r}\n'
        'print(any(os.path.realpath(p) == os.path.realpath(inst_pkg) for p in pkg_m.__path__))\n'
        'try:\n'
        '    import pkg_m.rootmod\n'
        '    print("root-visible")\n'
        'except ModuleNotFoundError:\n'
        '    print("root-hidden")\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj', 'nested', 'nested-init', 'False', 'root-hidden']


# ————— the conflict report —————


def _pkg(base: Path, name: str, files: dict) -> Path:
    where = base / name
    where.mkdir(parents=True)
    for one, text in files.items():
        (where / one).write_text(text, encoding='utf-8')
    return where


def test_conflicts_names_module_and_init_losses(tmp_path):
    """The report sees exactly the two silent losses and nothing else."""
    from clacoto_path import clacoto_path_conflicts

    proj, lay = tmp_path / 'proj', tmp_path / 'lay'
    _pkg(proj, 'jira_', {'__init__.py': GLUE, 'jira_branches.py': 'A = 1\n'})
    _pkg(lay, 'jira_', {'__init__.py': GLUE, 'jira_branches.py': 'A = 2\n', 'jira_api.py': 'A = 1\n'})
    _pkg(proj, 'panel_', {'__init__.py': GLUE})
    _pkg(lay, 'panel_', {'__init__.py': '"""Panel."""\nPANEL = True\n'})
    _pkg(proj, 'db_', {'db_.py': 'A = 1\n'})
    _pkg(lay, 'db_', {'__init__.py': 'MARK = True\n', 'side.py': 'B = 2\n'})   # earlier dir without init — the merge copes
    _pkg(proj, 'clean_', {'a.py': 'A = 1\n'})
    _pkg(lay, 'clean_', {'b.py': 'B = 2\n'})

    got = {(one['kind'], one['package'], Path(one['hidden']).relative_to(lay).as_posix())
           for one in clacoto_path_conflicts([proj, lay])}
    assert ('module', 'jira_', 'jira_/jira_branches.py') in got
    assert ('init', 'panel_', 'panel_/__init__.py') in got
    assert not [one for one in got if one[1] in ('db_', 'clean_')
                or one == ('module', 'jira_', 'jira_/jira_api.py')]


def test_conflicts_quiet_on_the_layer_config_showcase(tmp_path):
    """`config` in the layer itself (a data directory + a package) — the merge is harmless, the report silent."""
    from clacoto_path import clacoto_path_conflicts

    lay = tmp_path / 'lay'
    (lay / 'config').mkdir(parents=True)
    (lay / 'config' / 'layout.json').write_text('{}', encoding='utf-8')
    _pkg(lay / 'tools' / 'system', 'config', {'__init__.py': 'MARK = True\n'})

    assert clacoto_path_conflicts([lay, lay / 'tools' / 'system']) == []


def test_conflicts_same_directory_under_two_spellings_is_not_a_conflict(tmp_path):
    """A symlinked root: the same directory entered twice is the same directory, no rows."""
    from clacoto_path import clacoto_path_conflicts

    lay = tmp_path / 'lay'
    _pkg(lay, 'pk_', {'a.py': 'A = 1\n'})
    alias = tmp_path / 'alias'
    alias.symlink_to(lay)
    assert clacoto_path_conflicts([lay, alias]) == []


def test_shadowing_answers_about_a_file_being_created(tmp_path):
    """The gate's question: this very file — what does it hide or what hides it."""
    from clacoto_path import clacoto_path_shadowing

    proj, lay = tmp_path / 'proj', tmp_path / 'lay'
    _pkg(proj, 'jira_', {'jira_branches.py': 'A = 1\n'})
    _pkg(lay, 'jira_', {'jira_branches.py': 'A = 2\n'})
    _pkg(lay, 'panel_', {'__init__.py': 'PANEL = True\n'})
    _pkg(proj, 'clean_', {'a.py': 'A = 1\n'})

    rows = clacoto_path_shadowing(proj / 'jira_' / 'jira_branches.py', [proj, lay])
    assert [(one['kind'], one['package']) for one in rows] == [('module', 'jira_')]
    assert Path(rows[0]['winner']) == proj / 'jira_' / 'jira_branches.py'

    creating = proj / 'panel_' / '__init__.py'                  # not on the disk yet
    rows = clacoto_path_shadowing(creating, [proj, lay])
    assert [(one['kind'], one['package']) for one in rows] == [('init', 'panel_')]

    assert clacoto_path_shadowing(proj / 'clean_' / 'new.py', [proj, lay]) == []
    assert clacoto_path_shadowing(proj / 'clean_' / 'notes.md', [proj, lay]) == []
