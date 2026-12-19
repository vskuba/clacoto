"""`clacoto_path_test`: the layer layout works from a clean shell in all three modes.

The layer in tests is a toy (copies of `clacoto_path.py` and `sitecustomize.py` + a couple
of packages on the floors and under `src/clacoto`): testing addresses, not the live
repository. Each scene is raised by a separate `python` with an empty environment — like a
human in a shell.

Three promises this file holds:
    (a) `PYTHONPATH=<layer>`       — one variable is enough, no code edits;
    (b) `sys.path.insert` + import — one import is enough in a hook file;
    (c) `pythonpath` in pytest-ini — one line (plus the import line in conftest).
The project's shadow is sacred: a project package overrides the layer, the floors sit right
after the layer root, stdlib — below all. The old flat layout must survive both import and
`expand` — projects keep a pinned submodule.

The transition promise: a short layer name (`pkg_b.mod`) imports the SAME module object as
`clacoto.pkg_b.mod` — the alias finder, `sys.modules` aliasing, no double import. A project
package of the same name wins; its missing submodules fall back to the layer's aliases; the
`pkgutil.extend_path` glue keeps working. Importing `clacoto` itself installs no finder.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]    # the repo root: this file lives in `tests/`

CLEAN = {'PATH': '/usr/bin:/bin', 'HOME': '/tmp'}


# ————— (a) PYTHONPATH —————


def test_pythonpath_mode_imports_both_floors(tmp_path):
    """PYTHONPATH=layer — the `hooks/`/`scripts/` floors and a `src/clacoto` package import without edits."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    done = _run('import pkg_a, pkg_s, pkg_b.mod; print(pkg_a.MARK, pkg_s.MARK, pkg_b.mod.MARK)', env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['a', 's', 'b']


def test_plugin_floor_needs_enable_and_clacoto_dependency(tmp_path, monkeypatch):
    """A plugin floor — `<installPath>/hooks|scripts|harness` from the installations registry: only for an enabled plugin with a clacoto dependency.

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


def test_plugin_install_records_carry_the_newest_fields(tmp_path, monkeypatch):
    """The rich registry reader adds version + stamps so a caller can pick the newest record; the flat one keeps `(name, installPath)`.

    Search: plugin install records version stamps, newest registry record fields.

    A cache holds several versions of a plugin and the registry can list more than one record
    per name; only the record fields mark which install is newest. `_plugin_install_entries`
    stays the plain `(name, installPath)` projection the floors and sidecar already trust.
    """
    from clacoto_path import _plugin_install_entries, _plugin_install_records

    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    home = tmp_path / 'home'
    (home / '.claude' / 'plugins').mkdir(parents=True)
    (home / '.claude' / 'plugins' / 'installed_plugins.json').write_text(json.dumps({'plugins': {
        'two@mp': [{'scope': 'user', 'installPath': str(tmp_path / 'two' / '0.1.5'), 'version': '0.1.5',
                    'lastUpdated': '2026-01-01T00:00:00.000Z', 'installedAt': '2025-12-01T00:00:00.000Z'},
                   {'scope': 'user', 'installPath': str(tmp_path / 'two' / '0.1.9'), 'version': '0.1.9',
                    'lastUpdated': '2026-02-01T00:00:00.000Z', 'installedAt': '2026-01-05T00:00:00.000Z'}],
        'one@mp': {'scope': 'user', 'installPath': str(tmp_path / 'one'), 'version': '1.0'},
    }}), encoding='utf-8')

    records = _plugin_install_records(str(home))
    assert records == [
        ('two', str(tmp_path / 'two' / '0.1.5'), '0.1.5',
         '2026-01-01T00:00:00.000Z', '2025-12-01T00:00:00.000Z'),
        ('two', str(tmp_path / 'two' / '0.1.9'), '0.1.9',
         '2026-02-01T00:00:00.000Z', '2026-01-05T00:00:00.000Z'),
        ('one', str(tmp_path / 'one'), '1.0', '', ''),
    ]
    # the flat projection is unchanged: same name/install pairs, stamps dropped
    assert _plugin_install_entries(str(home)) == [(r[0], r[1]) for r in records]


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
    """A project package overrides the layer: order — project, layer root, layer floors."""
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    (proj / 'config').mkdir(parents=True)
    (proj / 'config' / '__init__.py').write_text('MARK = "own"\n', encoding='utf-8')
    _src_pkg(core, 'config', {'__init__.py': 'MARK = "layer"\n'})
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
    """Floors are inserted right after the layer root, not at the start: the project's shadow lives on the left."""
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
    """Old flat checkout: expand adds nothing, the alias finder installs nothing, packages are in the root."""
    flat = tmp_path / 'flat'
    (flat / 'pkg_f').mkdir(parents=True)
    (flat / 'pkg_f' / '__init__.py').write_text('MARK = "f"\n', encoding='utf-8')
    shutil.copyfile(REPO / 'clacoto_path.py', flat / 'clacoto_path.py')
    env = {**CLEAN, 'PYTHONPATH': str(flat)}
    done = _run('import pkg_f\n'
                f'flat_core = {str(flat)!r}\n'
                'import clacoto_path as cp\n'
                'print(pkg_f.MARK, cp.clacoto_path_topic_dirs(flat_core) == [],\n'
                '      cp.clacoto_path_expand(flat_core) == [],\n'
                '      cp.clacoto_path_alias_install(flat_core))\n', env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['f', 'True', 'True', 'False']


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
    ('src/clacoto/tool_/tool_find.py', 'clacoto.tool_.tool_find'),
    ('src/clacoto/ai_/ai_llm.py', 'clacoto.ai_.ai_llm'),
    ('src/clacoto/web_/__init__.py', 'clacoto.web_'),
    ('tools/dev/tool_/tool_find.py', 'tool_.tool_find'),       # old tools layout — short, old-year keys
    ('tools/data/mysql_/mysql_query.py', 'mysql_.mysql_query'),
    ('tools/dev/ai/ai_llm.py', 'ai.ai_llm'),
    ('browser_/browser_tab.py', 'browser_.browser_tab'),       # old flat layout
    ('hooks/claude_hook/claude_hook.py', 'claude_hook.claude_hook'),
    ('hooks/claude_hook/gate/claude_hook_gate.py', 'claude_hook.gate.claude_hook_gate'),
    ('plugin/claude_/hook/claude_hook.py', 'claude_hook.claude_hook'),   # former floor: old-year lines
    ('plugins/p1/harness/pkg/mod.py', 'pkg.mod'),                # former plugin floor — not the address
    ('plugins/p1/hooks/pkg/mod.py', 'pkg.mod'),                  # new-layout plugin floor
    ('scripts/claude_plugin/claude_plugin_ext.py', 'claude_plugin.claude_plugin_ext'),
    ('claude_/hook/claude_hook.py', 'claude_hook.claude_hook'),  # former flat — old-year lines
    ('claude_/claude_ext.py', 'claude_plugin.claude_plugin_ext'),
    ('hooks/hooks.py', 'hooks.hooks'),                           # project `hooks/` directory — not a floor
])
def test_module_name_both_layouts(where, want):
    """The name on paper: `clacoto.pkg.module` from the src layout, the old short name from the old floors."""
    from clacoto_path import clacoto_path_module_name
    assert clacoto_path_module_name(where) == want


def test_module_path_round_trip_on_real_repo():
    """Path → name → path: the module address returns to the same file, both spellings."""
    from clacoto_path import clacoto_path_module_name, clacoto_path_module_path
    found = clacoto_path_module_path('clacoto.tool_.tool_find', core=REPO)
    assert found == REPO / 'src' / 'clacoto' / 'tool_' / 'tool_find.py'
    assert clacoto_path_module_name(str(found.relative_to(REPO)), core=REPO) == 'clacoto.tool_.tool_find'
    # the short address finds the same file — the consumers have not migrated yet
    assert clacoto_path_module_path('tool_.tool_find', core=REPO) == found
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
    ('src/clacoto/tool_/tool_find.py', 'tool_'),
    ('src/clacoto/mysql_/mysql_query.py', 'mysql_'),
    ('tools/dev/tool_/tool_find.py', 'tool_'),                 # old tools layout
    ('tools/data/mysql_/mysql_query.py', 'mysql_'),
    ('hooks/claude_hook/claude_hook.py', 'claude_hook'),
    ('scripts/claude_plugin/claude_plugin_ext.py', 'claude_plugin'),
    ('src/clacoto/claude_/session/claude_session.py', 'claude_'),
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
    """The layer root is recognized in the src layout (by the file) and in the old one (by the pair of markers)."""
    from clacoto_path import clacoto_path_layer_root
    core = _layer(tmp_path)
    inside = core / 'src' / 'clacoto' / 'pkg_b' / 'mod.py'
    assert clacoto_path_layer_root(inside) == core
    flat = tmp_path / 'flat'
    (flat / 'project_').mkdir(parents=True)
    (flat / 'requirements.txt').write_text('', encoding='utf-8')
    (flat / 'project_' / 'project_.py').write_text('', encoding='utf-8')
    deep = flat / 'project_' / 'bin'
    deep.mkdir()
    assert clacoto_path_layer_root(deep / 'x.py') == flat
    # the package directory alone does not count as a root: the marker is above it
    assert clacoto_path_layer_root(core / 'src' / 'clacoto') == core


def test_layer_dirs_lists_packages_of_both_floors(tmp_path):
    """The layer package showcase: from all floors; the layout floors themselves are not in the list."""
    core = _layer(tmp_path)
    from clacoto_path import clacoto_path_layer_dirs
    names = [p.name for p in clacoto_path_layer_dirs(core)]
    assert 'pkg_a' in names and 'pkg_s' in names and 'pkg_b' in names
    for floor in ('tools', 'hooks', 'scripts', 'src', 'clacoto'):
        assert floor not in names


# ————— the short-name alias (transition) —————

GLUE = 'from pkgutil import extend_path\n__path__ = extend_path(__path__, __name__)\n'


def test_alias_short_name_is_the_same_module(tmp_path):
    """The transition promise: `pkg_b.mod` IS `clacoto.pkg_b.mod` — one module object, no double import."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import pkg_b, pkg_b.mod, clacoto.pkg_b, clacoto.pkg_b.mod, sys\n'
            'print(pkg_b is clacoto.pkg_b,\n'
            '      pkg_b.mod is clacoto.pkg_b.mod,\n'
            '      sys.modules["pkg_b.mod"] is sys.modules["clacoto.pkg_b.mod"],\n'
            '      pkg_b.mod.MARK)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'True', 'True', 'b']


def test_alias_glue_package_merges_layer_submodule(tmp_path):
    """Project's `__init__.py` + glue, the layer's directory without one: both modules import, one object each.

    The glue scans `sys.path` and finds the layer's package directory (it stands on the path);
    the finder aliases the layer-located submodule to `clacoto.<pkg>.<sub>` — no duplicate.
    """
    core = _layer(tmp_path)
    _src_pkg(core, 'pkg_t', {'sub.py': 'MARK = "layer"\n'})
    proj = tmp_path / 'proj'
    _pkg(proj, 'pkg_t', {'__init__.py': GLUE, 'own.py': 'MARK = "proj"\n'})
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code(f'sys.path.insert(0, {str(proj)!r})\n',
                    'import pkg_t.own, pkg_t.sub, clacoto.pkg_t.sub\n'
                    'print(pkg_t.own.MARK, pkg_t.sub.MARK,\n'
                    '      pkg_t.sub is clacoto.pkg_t.sub,\n'
                    '      len(set(pkg_t.__path__)) == len(list(pkg_t.__path__)))\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj', 'layer', 'True', 'True']


def test_alias_project_package_wins_and_submodule_falls_back(tmp_path):
    """The project's own package wins; a submodule it lacks falls back to the layer's alias (no glue needed)."""
    core = _layer(tmp_path)
    _src_pkg(core, 'pkg_u', {'sub.py': 'MARK = "layer"\n'})
    proj = tmp_path / 'proj'
    _pkg(proj, 'pkg_u', {'__init__.py': 'MARK = "proj-init"\n', 'own.py': 'MARK = "proj"\n'})
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code(f'sys.path.insert(0, {str(proj)!r})\n',
                    'import pkg_u, pkg_u.own, pkg_u.sub, clacoto.pkg_u.sub\n'
                    'print(pkg_u.MARK, pkg_u.own.MARK, pkg_u.sub.MARK,\n'
                    '      pkg_u.sub is clacoto.pkg_u.sub)\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj-init', 'proj', 'layer', 'True']


def test_alias_namespace_stays_namespace(tmp_path):
    """Two directories without `__init__.py` — the namespace machinery does its job; the finder must not replace it."""
    core = _layer(tmp_path)
    _src_pkg(core, 'pkg_v', {'sub.py': 'MARK = "layer"\n'})
    proj = tmp_path / 'proj'
    _pkg(proj, 'pkg_v', {'own.py': 'MARK = "proj"\n'})
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code(f'sys.path.insert(0, {str(proj)!r})\n',
                    'import pkg_v.own, pkg_v.sub\n'
                    'print(pkg_v.own.MARK, pkg_v.sub.MARK, type(pkg_v.__path__).__name__)\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj', 'layer', '_NamespacePath']


def test_alias_plain_module_project_wins(tmp_path):
    """The same-named module (not package) of project and layer: the project's wins, the finder passes through."""
    core = _layer(tmp_path)
    (core / 'src' / 'clacoto' / 'modx.py').write_text('MARK = "layer"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    proj.mkdir()
    (proj / 'modx.py').write_text('MARK = "proj"\n', encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code(f'sys.path.insert(0, {str(proj)!r})\n',
                    'import modx, os\nprint(modx.MARK, os.path.dirname(modx.__file__) == {0!r})\n'
                    .format(str(proj)))
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['proj', 'True']


def test_alias_install_is_idempotent(tmp_path):
    """Installing the finder twice more changes nothing: the marker counts one finder per process."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import sys, clacoto_path\n'
            'count = lambda: sum(1 for f in sys.meta_path '
            "if getattr(f, '_clacoto_alias_finder', False))\n"
            'print(count(), clacoto_path.clacoto_path_alias_install(), count())\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['1', 'False', '1']


def test_import_clacoto_installs_no_finder(tmp_path):
    """A wheel-like scene (only `src` on the path, no bootstrap): importing `clacoto` lays no path magic."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core / 'src')}
    code = ('import sys, clacoto, clacoto.pkg_b.mod\n'
            'print(any(getattr(f, "_clacoto_alias_finder", False) for f in sys.meta_path),\n'
            '      clacoto.pkg_b.mod.MARK)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['False', 'b']


def test_alias_dash_m_runs(tmp_path):
    """`python -m <short.name>` runs through the alias: runpy gets the real code, the module runs once."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    done = subprocess.run([sys.executable, '-m', 'pkg_r'], env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'ran-r'


def test_alias_dash_m_module_runs(tmp_path):
    """`python -m <short.pkg.mod>` (a module, not a package): runpy's get_code compiles through
    the real loader, not the alias spec — the regression for the infinite recursion."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    done = subprocess.run([sys.executable, '-m', 'pkg_m.mod'], env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'ran-m'


def test_alias_runpy_after_short_import(tmp_path):
    """A short module already imported, then `runpy.run_module` on the short name: the cached
    alias spec serves get_code — no recursion, and no "loader cannot handle" name refusal."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import runpy, sys\n'
            'import pkg_b.mod\n'
            'got = runpy.run_module("pkg_b.mod", run_name="__main__")\n'
            'print(got["MARK"], pkg_b.mod is sys.modules["clacoto.pkg_b.mod"])\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['b', 'True']


def test_floors_land_after_the_project_root(tmp_path):
    """Append semantics, verified (the promise of the module docstring): project root, then the layer, then the floors."""
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    proj.mkdir()
    env = {**CLEAN, 'PYTHONPATH': os.pathsep.join([str(proj), str(core)])}
    code = ('import os, sys\n'
            'proj, core = os.environ["PYTHONPATH"].split(os.pathsep)\n'
            'floors = [os.path.join(core, *part) for part in '
            "[('hooks',), ('scripts',), ('src',)]]\n"
            'print(sys.path.index(proj) < sys.path.index(core) '
            '< min(sys.path.index(one) for one in floors))\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'True'


def test_package_dir_never_on_path(tmp_path):
    """`src/clacoto` itself stays off `sys.path` (only `src`): a bare layer name must not shadow a
    library. The guard also strips the package dir if something put it there."""
    core = _layer(tmp_path)
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import os, sys, clacoto_path\n'
            'pkg = os.path.realpath(os.path.join(str(clacoto_path.CLACOTO_PATH_CORE), "src", "clacoto"))\n'
            'bad = [p for p in sys.path if os.path.realpath(p) == pkg\n'
            '       or os.path.realpath(p).startswith(pkg + os.sep)]\n'
            'print(bad)\n'
            'sys.path.insert(0, os.path.join(str(clacoto_path.CLACOTO_PATH_CORE), "src", "clacoto"))\n'
            'removed = clacoto_path.clacoto_path_package_guard()\n'
            'print(len(removed) >= 1 and not any(os.path.realpath(p) == pkg for p in sys.path))\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.strip().splitlines()
    assert lines[0] == '[]'
    assert lines[1] == 'True'


def test_no_bootstrap_code_adds_the_package_dir():
    """No shim/hook/bin/conftest/compat code puts `src/clacoto` (or a subdir) on the path.

    A path-addition line (`sys.path.insert/append`, a `PYTHONPATH` export or assignment, a
    pytest `pythonpath`) must not carry the package dir — only `src`. Mere detection of the
    directory (`[ -d …/src/clacoto ]`) is not a path addition and passes.
    """
    import re
    files = [REPO / 'clacoto_path.py', REPO / 'sitecustomize.py', REPO / 'conftest.py',
             REPO / 'bin' / 'cct', REPO / 'hooks' / 'hook.sh',
             REPO / 'scripts' / 'claude_plugin' / 'claude_plugin_launcher.py']
    files += sorted((REPO / 'hooks').glob('*.py'))
    pat = re.compile(r'(sys\.path\.(?:insert|append)|export PYTHONPATH|PYTHONPATH[\'"]?\s*[:=]|pythonpath)'
                     r'[^\n]*src/clacoto')
    offenders = []
    for f in files:
        if not f.is_file():
            continue
        for number, line in enumerate(f.read_text(encoding='utf-8').splitlines(), 1):
            if pat.search(line):
                offenders.append(f'{f.name}:{number}')
    assert offenders == []


def test_alias_old_short_name_of_a_renamed_package(tmp_path):
    """A package that dropped its underscore still answers to the old short name: `project_` and
    `project_.project_` alias `clacoto.project` and `clacoto.project.project` — the same objects."""
    core = _layer(tmp_path)
    _src_pkg(core, 'project', {'__init__.py': '', 'project.py': 'MARK = "ns"\n',
                               'project_tools.py': 'MARK = "tools"\n'})
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import project_, clacoto.project\n'
            'import project_.project_, clacoto.project.project\n'
            'import project_.project_tools, clacoto.project.project_tools\n'
            'import project.project_tools\n'
            'print(project_ is clacoto.project,\n'
            '      project_.project_ is clacoto.project.project,\n'
            '      project_.project_tools is clacoto.project.project_tools,\n'
            '      project.project_tools is clacoto.project.project_tools)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'True', 'True', 'True']


def test_alias_old_names_of_a_moved_subpackage(tmp_path):
    """A package that moved under another one answers to both old names: the short
    `tests_e2e.tests_e2e_run` and the old full `clacoto.tests_e2e.tests_e2e_run` alias
    `clacoto.tests_.e2e.tests_e2e_run` — the same module objects."""
    core = _layer(tmp_path)
    pack = core / 'src' / 'clacoto' / 'tests_' / 'e2e'
    pack.mkdir(parents=True)
    (pack.parent / '__init__.py').write_text('', encoding='utf-8')
    (pack / '__init__.py').write_text('', encoding='utf-8')
    (pack / 'tests_e2e_run.py').write_text('MARK = "e2e"\n', encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import tests_e2e.tests_e2e_run as short, clacoto.tests_.e2e.tests_e2e_run as real\n'
            'import clacoto.tests_e2e.tests_e2e_run as old_full\n'
            'import tests_e2e as short_pkg, clacoto.tests_.e2e as real_pkg\n'
            'print(short is real, old_full is real, short_pkg is real_pkg)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'True', 'True']


def test_alias_old_name_of_a_moved_module(tmp_path):
    """A module that moved inside its namespace answers to the old address: the short
    `ai_.ai_thread` and the old full `clacoto.ai_.ai_thread` alias
    `clacoto.ai_.framework.ai_framework_dispatch` — the same module object."""
    core = _layer(tmp_path)
    pack = core / 'src' / 'clacoto' / 'ai_' / 'framework'
    pack.mkdir(parents=True)
    (pack.parent / '__init__.py').write_text('', encoding='utf-8')
    (pack / '__init__.py').write_text('', encoding='utf-8')
    (pack / 'ai_framework_dispatch.py').write_text('MARK = "dispatch"\n', encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import ai_.ai_thread as short, clacoto.ai_.framework.ai_framework_dispatch as real\n'
            'import clacoto.ai_.ai_thread as old_full\n'
            'from ai_.ai_thread import MARK\n'
            'print(short is real, old_full is real, MARK)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'True', 'dispatch']


def test_alias_moved_module_falls_through_a_project_repository_package(tmp_path):
    """A consumer's own `mysql_/repository/` package wins, but its missing
    `abstract_repository` falls back to the layer's moved `mysql_.mysql_repository` —
    the consumer-project shape: their repositories subclass the layer base."""
    core = _layer(tmp_path)
    pack = core / 'src' / 'clacoto' / 'mysql_'
    (pack / 'repository').mkdir(parents=True)
    (pack / '__init__.py').write_text('', encoding='utf-8')
    (pack / 'repository' / '__init__.py').write_text('', encoding='utf-8')
    (pack / 'mysql_repository.py').write_text('MARK = "repo"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    own = proj / 'mysql_' / 'repository'
    own.mkdir(parents=True)
    (proj / 'mysql_' / '__init__.py').write_text('', encoding='utf-8')
    (own / '__init__.py').write_text('', encoding='utf-8')
    (own / 'profile_repository.py').write_text(
        'from mysql_.repository.abstract_repository import MARK\n', encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': str(proj) + os.pathsep + str(core)}
    code = ('from mysql_.repository.profile_repository import MARK\n'
            'import clacoto.mysql_.mysql_repository as real\n'
            'import mysql_.repository.abstract_repository as old\n'
            'print(MARK, old is real)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['repo', 'True']


def test_fold_renamed_longest_prefix_and_saturation():
    """The one fold: a module's own move outranks its namespace fold, and a chained rename
    saturates in one call. Reads the live table, so it pins the real registered renames."""
    import clacoto_path
    fold = clacoto_path.clacoto_path_fold_renamed
    # a moved module folds to its new home, not into a namespace fold of its head
    assert fold('ai_.ai_thread') == 'ai_.framework.ai_framework_dispatch'
    # the old bare package head chains through the underscore add, then the module move
    assert fold('ai.ai_thread') == 'ai_.framework.ai_framework_dispatch'
    # a namesake module still folds with its package
    assert fold('project_.project_') == 'project.project'
    assert fold('project_.project_tools') == 'project.project_tools'
    # an unregistered address passes through unchanged
    assert fold('mysql_.mysql_query') == 'mysql_.mysql_query'
    # a consolidated namespace chains: bare head, underscore add, then the engine move
    assert fold('translator') == 'translate_'
    assert fold('translator.translator') == 'translate_.translate_engine'
    assert fold('translator_.translator_') == 'translate_.translate_engine'
    # the composers moved out of the media floors into media_ (rule 7: floors, no upward edges)
    assert fold('http_.http_card') == 'media_.http_.http_card'
    assert fold('image_.image_sbi') == 'media_.image_.image_sbi'
    assert fold('web_.web_rpc') == 'media_.web_.web_rpc'


def test_alias_chained_bare_head_still_intercepted(tmp_path):
    """A chained package rename keeps the bare old head intercepted: `translator` →
    `translator_` → `translate_`, so `translator.translator` reaches the engine even
    though `translator_` no longer exists as a package — the install claims a head by
    its saturated fold, not by its immediate target."""
    core = _layer(tmp_path)
    _src_pkg(core, 'translate_', {'__init__.py': '', 'translate_engine.py': 'MARK = "engine"\n'})
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = ('import translator.translator as bare, translator_.translator_ as short\n'
            'import clacoto.translate_.translate_engine as real\n'
            'from translator.translator import MARK\n'
            'print(bare is real, short is real, MARK)\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'True', 'engine']


def test_alias_moved_package_falls_through_a_data_folder_of_the_same_name(tmp_path):
    """The project's yaml case folder named `tests_e2e` does not stop the harness: the folder
    stays a namespace portion, while `tests_e2e.tests_e2e_run` falls through to `tests_/e2e/`."""
    core = _layer(tmp_path)
    pack = core / 'src' / 'clacoto' / 'tests_' / 'e2e'
    pack.mkdir(parents=True)
    (pack.parent / '__init__.py').write_text('', encoding='utf-8')
    (pack / '__init__.py').write_text('', encoding='utf-8')
    (pack / 'tests_e2e_run.py').write_text('MARK = "e2e"\n', encoding='utf-8')
    proj = tmp_path / 'proj'
    (proj / 'tests_e2e').mkdir(parents=True)
    (proj / 'tests_e2e' / 'case.yaml').write_text('name: one\n', encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code(f'sys.path.insert(0, {str(proj)!r})\n',
                    'import tests_e2e, tests_e2e.tests_e2e_run as m\n'
                    'print(m.MARK, tests_e2e.__name__.startswith("tests_e2e"))\n')
    done = _run(code, env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['e2e', 'True']


def test_alias_relative_entry_glue_adds_no_duplicates(tmp_path):
    """A floor written relatively (as a consumer's `pythonpath` writes it): the glue must add no second copy."""
    core = _layer(tmp_path)
    tools = tmp_path / 'proj' / '.clacoto' / 'tools'
    _pkg(tools, 'pkg_w', {'__init__.py': GLUE, 'own.py': 'MARK = "proj"\n'})
    _src_pkg(core, 'pkg_w', {'sub.py': 'MARK = "layer"\n'})
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code("sys.path.insert(0, '.clacoto/tools')\n",
                    'import pkg_w.own, pkg_w.sub\n'
                    'print(len(pkg_w.__path__) == len(set(pkg_w.__path__)), '
                    'pkg_w.own.MARK, pkg_w.sub.MARK)\n')
    done = _run(code, env, cwd=tools.parent.parent)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'proj', 'layer']


def test_alias_never_shadows_an_installed_library(tmp_path):
    """A plain project `email/` first on the path: `email.utils` still resolves to the stdlib.

    `email` is not a layer name, so the finder passes it through; the stdlib regular package
    wins over the project's namespace portion, and the project directory is not glued into
    its `__path__` — otherwise `email/utils.py` in the project would shadow `email.utils`.
    """
    core = _layer(tmp_path)
    proj = tmp_path / 'proj'
    (proj / 'email').mkdir(parents=True)
    (proj / 'email' / 'utils.py').write_text('MARK = "proj-shadow"\n', encoding='utf-8')
    env = {**CLEAN, 'PYTHONPATH': str(core)}
    code = _py_code(f'sys.path.insert(0, {str(proj)!r})\n',
                    'import os, email, email.utils\n'
                    f'proj = {str(proj)!r}\n'
                    'print(hasattr(email.utils, "formataddr"), '
                    'email.utils.__file__.startswith(proj), '
                    'any(os.path.realpath(p).startswith(os.path.realpath(proj)) '
                    'for p in email.__path__))\n')
    done = _run(code, env, cwd=proj)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ['True', 'False', 'False']


def test_conflicts_names_module_and_init_losses(tmp_path):
    """The report sees exactly the two silent losses and nothing else."""
    from clacoto_path import clacoto_path_conflicts

    proj, lay = tmp_path / 'proj', tmp_path / 'lay'
    _pkg(proj, 'jira_', {'__init__.py': GLUE, 'jira_branches.py': 'A = 1\n'})
    _pkg(lay, 'jira_', {'__init__.py': GLUE, 'jira_branches.py': 'A = 2\n', 'jira_api.py': 'A = 1\n'})
    _pkg(proj, 'panel_', {'__init__.py': GLUE})
    _pkg(lay, 'panel_', {'__init__.py': '"""Panel."""\nPANEL = True\n'})
    _pkg(proj, 'db_', {'db_.py': 'A = 1\n'})
    _pkg(lay, 'db_', {'__init__.py': 'MARK = True\n', 'side.py': 'B = 2\n'})   # earlier dir without init
    _pkg(proj, 'clean_', {'a.py': 'A = 1\n'})
    _pkg(lay, 'clean_', {'b.py': 'B = 2\n'})

    got = {(one['kind'], one['package'], Path(one['hidden']).relative_to(lay).as_posix())
           for one in clacoto_path_conflicts([proj, lay])}
    assert ('module', 'jira_', 'jira_/jira_branches.py') in got
    assert ('init', 'panel_', 'panel_/__init__.py') in got
    assert not [one for one in got if one[1] in ('db_', 'clean_')
                or one == ('module', 'jira_', 'jira_/jira_api.py')]


def test_conflicts_quiet_on_a_data_directory_named_like_a_package(tmp_path):
    """A data directory sharing a package's name (here `config` holding a `layout.json`) is no
    shadow: it has no `__init__.py`, so the package's code is never hidden. The layer's own layout
    config now ships inside `project_/`, but the report stays quiet for any such data directory."""
    from clacoto_path import clacoto_path_conflicts

    lay = tmp_path / 'lay'
    (lay / 'config').mkdir(parents=True)
    (lay / 'config' / 'layout.json').write_text('{}', encoding='utf-8')
    _pkg(lay / 'src' / 'clacoto', 'config', {'__init__.py': 'MARK = True\n'})

    assert clacoto_path_conflicts([lay, lay / 'src' / 'clacoto']) == []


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


# ^ «like in a shell» environment: without PYTHONPATH and machine variables.


def _layer(base: Path) -> Path:
    """Toy layer of the src layout: the wrapper + a package on each floor and under src/clacoto."""
    core = base / 'layer'
    (core / 'hooks' / 'pkg_a').mkdir(parents=True)
    (core / 'hooks' / 'pkg_a' / '__init__.py').write_text('MARK = "a"\n', encoding='utf-8')
    (core / 'scripts' / 'pkg_s').mkdir(parents=True)
    (core / 'scripts' / 'pkg_s' / '__init__.py').write_text('MARK = "s"\n', encoding='utf-8')
    pkg = core / 'src' / 'clacoto'
    (pkg / 'pkg_b').mkdir(parents=True)
    (pkg / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'pkg_b' / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'pkg_b' / 'mod.py').write_text('MARK = "b"\n', encoding='utf-8')
    (pkg / 'pkg_r').mkdir(parents=True)
    (pkg / 'pkg_r' / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'pkg_r' / '__main__.py').write_text('print("ran-r")\n', encoding='utf-8')
    (pkg / 'pkg_m').mkdir(parents=True)
    (pkg / 'pkg_m' / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'pkg_m' / 'mod.py').write_text('print("ran-m")\n', encoding='utf-8')
    shutil.copyfile(REPO / 'clacoto_path.py', core / 'clacoto_path.py')
    shutil.copyfile(REPO / 'sitecustomize.py', core / 'sitecustomize.py')
    return core


def _src_pkg(core: Path, name: str, files: dict) -> Path:
    """A package under the toy layer's `src/clacoto/` with the given files."""
    where = core / 'src' / 'clacoto' / name
    where.mkdir(parents=True)
    for one, text in files.items():
        (where / one).write_text(text, encoding='utf-8')
    return where


def _run(code: str, env: dict, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-c', code], env=env, cwd=cwd,
                          capture_output=True, text=True, timeout=60)


def _py_code(snippet: str, code: str) -> str:
    return 'import sys\n' + snippet + code


# ————— the conflict report —————


def _pkg(base: Path, name: str, files: dict) -> Path:
    where = base / name
    where.mkdir(parents=True)
    for one, text in files.items():
        (where / one).write_text(text, encoding='utf-8')
    return where
