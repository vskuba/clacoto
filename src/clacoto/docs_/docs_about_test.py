"""Tests for `docs_about`: the About page's five fact renderers — offline, on a fake tree.

The fake tree carries namespaces with docstrings, the two hook tables, a console script, a cct
dispatcher, a skill, a hooks.json and the extension discovery constants. Each renderer is
checked on real files; a bare tree is checked for graceful degradation, and the registered
blocks are checked to converge through the docs_blocks engine.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto.docs_.docs_about as da
import clacoto.docs_.docs_blocks as db

# The real discovery helper, captured before the autouse stub replaces the module attribute —
# the helper's own test calls this reference with its sources monkeypatched.
_REAL_INSTALLED_EXTENSIONS = da._about_installed_extensions


def test_glance_counts_namespaces_modules_tests_tables_skills(tmp_path):
    """The stat strip counts every lane of the fake tree."""
    out = da.docs_about_glance(_fake_tree(tmp_path))
    assert '<div class="stats">' in out
    assert '<b>6</b><span>namespaces</span>' in out
    assert '<b>2</b><span>tools namespaces</span>' in out
    assert '<b>10</b><span>modules</span>' in out
    assert '<b>1</b><span>tests</span>' in out
    assert '<b>2</b><span>hook checks</span>' in out
    assert '<b>3</b><span>event rows</span>' in out
    assert '<b>1</b><span>skills</span>' in out


def test_glance_without_src_is_a_note(tmp_path):
    """A tree without src/clacoto degrades to a note row, never a crash."""
    out = da.docs_about_glance(tmp_path)
    assert 'fact-note' in out and 'src/clacoto' in out


def test_namespaces_map_chips_carry_reliable_subjects_and_escape(tmp_path):
    """Chips group by family; subjects come from __init__/eponymous only, escaped for attributes."""
    out = da.docs_about_namespaces(_fake_tree(tmp_path))
    assert 'class="fammap"' in out and 'nschip' in out
    assert 'The demo namespace itself.' in out  # the eponymous module is a reliable source
    # the __init__.py subject wins and its quotes/HTML are escaped for the title attribute
    assert 'Another &quot;quoted&quot; &lt;b&gt;subject&lt;/b&gt; &amp; line.' in out
    # a namespace with no reliable source shows only its name — never a guessed subject
    assert '>weird_</button>' in out
    assert 'Another `subject` line.' not in out  # the arbitrary module is not read
    assert '6 namespaces' in out
    assert 'Show all 5 namespaces' in out


def test_namespaces_group_mapped_namespaces_into_families(tmp_path):
    """A namespace listed in the family map lands under its family heading, not under other."""
    root = _fake_tree(tmp_path)
    redis = root / 'src' / 'clacoto' / 'redis_'
    redis.mkdir(parents=True)
    (redis / 'redis_.py').write_text('"""Redis as a resource."""\n', encoding='utf-8')
    out = da.docs_about_namespaces(root)
    assert 'data &amp; storage' in out
    assert 'other' in out  # the unmapped fake namespaces still group under other
    assert '>redis_</button>' in out


def test_namespaces_without_src_is_a_note(tmp_path):
    """A bare tree catalogs nothing and says so."""
    assert 'fact-note' in da.docs_about_namespaces(tmp_path)


def test_tools_figures_come_from_the_manifest_not_the_interpreter(tmp_path, monkeypatch):
    """The tools figures are read from the committed manifest; the interpreter is never asked."""
    root = _fake_tree(tmp_path)
    _write_tools_manifest(root, namespaces=('adb_', 'mysql_', 'web_', 'x11'), version='9.9.9')

    def _never(name):
        raise AssertionError(f'find_spec({name!r}) must not be consulted')

    monkeypatch.setattr(importlib.util, 'find_spec', _never)
    glance = da.docs_about_glance(root)
    namespaces = da.docs_about_namespaces(root)
    assert '<b>4</b><span>tools namespaces</span>' in glance
    assert '4 universal namespaces' in namespaces
    assert '9.9.9' in namespaces


def test_tools_manifest_missing_fails_loudly_not_zero(tmp_path, monkeypatch):
    """Absent clacoto_tools/manifest is a loud error, never a rendered 0 tools namespaces card."""
    root = _fake_tree(tmp_path)
    (root / da.DOCS_ABOUT_TOOLS_MANIFEST).unlink()
    monkeypatch.setattr(importlib.util, 'find_spec', lambda name: None)
    with pytest.raises(RuntimeError, match='clacoto_tools.json'):
        da.docs_about_glance(root)
    with pytest.raises(RuntimeError, match='clacoto_tools.json'):
        da.docs_about_namespaces(root)


def test_tools_manifest_malformed_fails_loudly(tmp_path):
    """An unreadable or empty manifest is an error, never a silent 0."""
    root = _fake_tree(tmp_path)
    path = root / da.DOCS_ABOUT_TOOLS_MANIFEST
    path.write_text('{"version": "1.0.0", "namespaces": []}\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='namespaces'):
        da.docs_about_glance(root)
    path.write_text('not json\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='unreadable'):
        da.docs_about_glance(root)
    path.write_text('{"namespaces": ["demo_"]}\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='version'):
        da.docs_about_glance(root)


def test_two_interpreters_render_the_same_tools_figures(tmp_path):
    """One interpreter with clacoto_tools and one without render byte-identical blocks."""
    root = _fake_tree(tmp_path)
    _write_tools_manifest(root, namespaces=('adb_', 'mysql_', 'web_'), version='1.0.0')
    repo = Path(da.__file__).resolve().parents[3]
    code = ('import sys\n'
            'from clacoto.docs_.docs_about import docs_about_glance, docs_about_namespaces\n'
            'root = sys.argv[1]\n'
            'print(docs_about_glance(root))\n'
            'print(docs_about_namespaces(root))\n')
    env = {**os.environ, 'PYTHONPATH': str(repo / 'src'), 'PYTHONDONTWRITEBYTECODE': '1'}

    def _render(interpreter, extra):
        got = subprocess.run([interpreter, *extra, '-c', code, str(root)], cwd=str(repo),
                             env=env, capture_output=True, text=True, timeout=120)
        assert got.returncode == 0, got.stderr
        return got.stdout

    # The venv interpreter imports clacoto_tools; -S drops site-packages so it does not.
    with_tools = _render(sys.executable, [])
    without_tools = _render(sys.executable, ['-S'])
    assert with_tools == without_tools
    assert '<b>3</b><span>tools namespaces</span>' in with_tools
    assert '3 universal namespaces' in with_tools
    other = shutil.which('python3')
    if other and Path(other).resolve() != Path(sys.executable).resolve():
        assert _render(other, []) == with_tools


def test_committed_tools_manifest_tracks_the_pinned_distribution():
    """The committed manifest tracks where this tree carries the tools side: the pinned git+
    revision of the split layout, the workspace member's own manifest in a monorepo."""
    root = Path(da.__file__).resolve().parents[3]
    manifest = da.docs_about_tools_manifest(root)
    assert manifest['distribution'] == 'clacoto-tools'
    assert manifest['namespaces'] == sorted(set(manifest['namespaces']))
    assert len(manifest['namespaces']) > 0
    member = root / 'clacoto-tools'
    if member.is_dir():
        # the monorepo: the member beside the core is the distribution the manifest mirrors
        import tomllib
        declared = tomllib.loads((member / 'pyproject.toml').read_text(encoding='utf-8'))
        assert manifest['version'] == declared['project']['version']
        actual = sorted(d.name for d in (member / 'clacoto_tools').iterdir()
                        if d.is_dir() and not d.name.startswith('_') and any(d.glob('*.py')))
        assert manifest['namespaces'] == actual
    else:
        pinned = (root / 'requirements-pinned.txt').read_text(encoding='utf-8')
        assert (f'clacoto-tools @ git+https://github.com/vskuba/clacoto-tools'
                f'@{manifest["revision"]}') in pinned
    spec = importlib.util.find_spec('clacoto_tools')
    if spec and spec.origin:
        tools_root = Path(spec.origin).resolve().parent
        actual = sorted(d.name for d in tools_root.iterdir()
                        if d.is_dir() and not d.name.startswith('_') and any(d.glob('*.py')))
        assert manifest['namespaces'] == actual


def test_hooks_table_rows_come_from_both_tables(tmp_path):
    """Kind, budget, tools, wiring and valve render from CHECKS and EVENTS together."""
    out = da.docs_about_hooks(_fake_tree(tmp_path))
    assert '<code>demo_gate</code>' in out
    assert 'gate (cancel once)' in out
    assert '100 ms' in out and 'Write, Edit' in out
    assert 'PreToolUse:Write|Edit' in out
    # the valve is abbreviated for the cell, the full name kept on hover
    assert '<code class="valve" title="CLAUDE_GATE_DEMO_PASS">DEMO</code>' in out
    assert 'record · gate on PreToolUse' in out
    assert 'PostToolUse:Bash, UserPromptSubmit' in out
    assert '2 checks · 3 event rows' in out
    assert '&lt;em&gt;' not in out  # an empty cell is a dash, never an escaped <em> tag


def test_hooks_empty_tools_and_missing_valve_render_a_dash(tmp_path):
    """A check with no tools and no valve shows plain dashes, not a literal em tag."""
    hook = tmp_path / 'src' / 'clacoto' / 'clacoto'
    hook.mkdir(parents=True)
    (hook / 'clacoto_hook.py').write_text(
        "CLACOTO_HOOK_CHECKS = {'quiet': {'kind': 'gate', 'tools': (), 'budget_ms': 100}}\n"
        "CLACOTO_HOOK_EVENTS = {('Stop', ''): ('quiet',)}\n", encoding='utf-8')
    out = da.docs_about_hooks(tmp_path)
    assert '<td>—</td>' in out
    assert '&lt;em&gt;' not in out and '<em>—</em>' not in out


def test_hooks_without_both_tables_is_a_note(tmp_path):
    """A missing module, or one without both tables, degrades to a note row."""
    assert 'fact-note' in da.docs_about_hooks(tmp_path)
    hook = tmp_path / 'src' / 'clacoto' / 'clacoto'
    hook.mkdir(parents=True)
    (hook / 'clacoto_hook.py').write_text("CLACOTO_HOOK_CHECKS = {'x': {}}\n", encoding='utf-8')
    assert 'fact-note' in da.docs_about_hooks(tmp_path)


def test_entry_points_roster_covers_all_four_doors(tmp_path):
    """Console scripts, cct commands, skills and hook targets each render their own table."""
    out = da.docs_about_entry_points(_fake_tree(tmp_path))
    assert '<code>cct</code>' in out and 'clacoto.cct:cct_main' in out
    assert '<span class="chip"><code>find</code></span>' in out
    assert '<span class="chip"><code>list</code></span>' in out
    assert 'help' not in out.split('cct commands')[1].split('Skills')[0]
    assert '/clacoto:skill-demo' in out and 'The demo skill: does the demo thing.' in out
    assert 'PreToolUse:Write|Edit' in out


def test_entry_points_without_sources_are_notes(tmp_path):
    """A bare tree skips each door with a note instead of crashing."""
    out = da.docs_about_entry_points(tmp_path)
    assert out.count('fact-note') == 4


def test_extensions_seams_come_from_the_discovery_constants(tmp_path):
    """The group, contract, version, API level and module families render from the modules."""
    out = da.docs_about_extensions(_fake_tree(tmp_path))
    assert '<code>clacoto.extensions</code>' in out
    assert '<code>1</code>' in out and '<code>0.1.0</code>' in out
    assert 'API level' in out and 'min_api_level' in out
    assert '<code>claude_session_ext_</code>' in out
    assert '<code>claude_hook_ext_</code>' in out
    assert 'None declared in this tree' in out


def test_extensions_declared_in_a_pyproject_are_listed(tmp_path):
    """A tree that declares an extension names it instead of the none-declared note."""
    root = _fake_tree(tmp_path)
    pyproject = root / 'pyproject.toml'
    pyproject.write_text(pyproject.read_text(encoding='utf-8')
                         + '\n[project.entry-points."clacoto.extensions"]\n'
                         + 'demo = "demo_ext:register"\n', encoding='utf-8')
    out = da.docs_about_extensions(root)
    assert 'Declared in this tree' in out and 'demo' in out
    assert 'None declared' not in out


def test_extensions_installed_are_listed_from_discovery(tmp_path, monkeypatch):
    """A live view lists whatever discovery finds — the page names no extension by hand."""
    monkeypatch.setattr(da, '_about_installed_extensions', lambda: ['another-ext', 'demo-ext'])
    out = da.docs_about_extensions(_fake_tree(tmp_path), live=True)
    assert 'Installed: another-ext, demo-ext' in out      # listed from discovery, not hardcoded
    assert 'None declared' not in out


def test_extensions_committed_block_is_reproducible_without_live_plugins(tmp_path, monkeypatch):
    """The registered (committed/drift-checked) renderer ignores machine-local installed plugins,
    so the public page renders the same neutral line on every machine."""
    monkeypatch.setattr(da, '_about_installed_extensions', lambda: ['some-local-ext'])
    out = da.docs_about_extensions(_fake_tree(tmp_path))           # live defaults to False
    assert 'Installed:' not in out and 'some-local-ext' not in out
    assert 'None declared in this tree' in out


def test_extensions_neutral_line_when_none_declared_or_installed(tmp_path):
    """The public-repository state: a neutral generic line, and no watched extension name leaks
    into the rendered block (checked against the eco manifest, never a hardcoded name)."""
    from clacoto.clacoto.code_ import code_eco
    out = da.docs_about_extensions(_fake_tree(tmp_path), live=True)
    assert 'None declared in this tree' in out
    assert 'Installed:' not in out
    extensions, _allow = code_eco.code_eco_allow()
    pattern = code_eco.code_eco_names(extensions)
    assert pattern is None or not pattern.search(out)


def test_installed_extensions_helper_gathers_both_sources(monkeypatch):
    """The helper unions entry points and enabled clacoto-dependent plugins, deduped and sorted;
    a disabled plugin or one that does not depend on clacoto is left out."""
    import clacoto.clacoto.clacoto_extensions as ce
    monkeypatch.setattr(ce, 'clacoto_extensions',
                        lambda: [{'name': 'pip-ext'}, {'name': 'shared-ext'}])
    monkeypatch.setattr(ce, 'clacoto_plugin_registry_entries',
                        lambda home: [('plugin-ext', '/x'), ('shared-ext', '/y'),
                                      ('off-ext', '/z'), ('foreign-ext', '/w')])
    monkeypatch.setattr(ce, 'clacoto_plugin_depends_on', lambda install: install != '/w')
    monkeypatch.setattr(ce, 'clacoto_plugin_enabled', lambda name: name != 'off-ext')
    assert _REAL_INSTALLED_EXTENSIONS() == ['pip-ext', 'plugin-ext', 'shared-ext']


def test_installed_extensions_helper_is_failure_soft(monkeypatch):
    """A broken discovery source degrades to "none", never a crash."""
    import clacoto.clacoto.clacoto_extensions as ce

    def _boom(*args, **kwargs):
        raise RuntimeError('discovery is broken')

    monkeypatch.setattr(ce, 'clacoto_extensions', _boom)
    monkeypatch.setattr(ce, 'clacoto_plugin_registry_entries', _boom)
    assert _REAL_INSTALLED_EXTENSIONS() == []


def test_extensions_without_discovery_modules_is_a_note(tmp_path):
    """A bare tree has no seams to render and says so."""
    assert 'fact-note' in da.docs_about_extensions(tmp_path)


def test_renderers_are_deterministic(tmp_path):
    """The same tree renders the same bytes twice — no timestamps, no set order."""
    root = _fake_tree(tmp_path)
    for render in (da.docs_about_glance, da.docs_about_namespaces, da.docs_about_hooks,
                   da.docs_about_entry_points, da.docs_about_extensions):
        assert render(root) == render(root)


def test_about_blocks_registered_and_converge(tmp_path):
    """The five blocks are registered on the About page; a regenerate fills them and drift is clean."""
    root = _fake_tree(tmp_path)
    names = [name for rel, name, _ in db.DOCS_BLOCKS if rel == da.DOCS_ABOUT_PAGE]
    assert names == ['about-glance', 'about-namespaces', 'about-hooks',
                     'about-entry-points', 'about-extensions']
    page = root / da.DOCS_ABOUT_PAGE
    page.parent.mkdir(parents=True)
    markers = '\n'.join(f'<!-- generated:{n} -->\n<!-- /generated:{n} -->' for n in names)
    page.write_text(f'<html>\n{markers}\n</html>\n', encoding='utf-8')
    db.docs_blocks_regenerate(root)
    findings = [one for one in db.docs_blocks_drift(root) if one['where'] == da.DOCS_ABOUT_PAGE]
    assert findings == []
    text = page.read_text(encoding='utf-8')
    assert '<div class="stats">' in text and '<code>demo_gate</code>' in text
    again = [one for one in db.docs_blocks_regenerate(root) if one['where'] == da.DOCS_ABOUT_PAGE]
    assert all(one['what'] == 'already current' for one in again)


def test_a_pycache_only_leftover_directory_is_not_a_namespace(tmp_path):
    """A removed package leaves a __pycache__-only directory behind; it must not be counted."""
    live = tmp_path / 'src' / 'clacoto' / 'live_'
    live.mkdir(parents=True)
    (live / 'live_.py').write_text('', encoding='utf-8')
    (tmp_path / 'src' / 'clacoto' / 'gone_' / '__pycache__').mkdir(parents=True)
    assert [name for name, _ in da._about_namespaces(tmp_path)] == ['live_']


def test_packaged_sync_mirrors_the_page_and_is_idempotent(tmp_path):
    """The packaged copy mirrors the checkout page byte-for-byte; a second sync is a no-op."""
    root = tmp_path
    page = root / da.DOCS_ABOUT_PAGE
    page.parent.mkdir(parents=True)
    page.write_text('<html>about v1</html>', encoding='utf-8')
    assert da.docs_about_packaged_sync(root) is True
    packaged = root / da.DOCS_ABOUT_PACKAGED
    assert packaged.read_bytes() == page.read_bytes()
    assert da.docs_about_packaged_sync(root) is False        # already current — no write
    page.write_text('<html>about v2</html>', encoding='utf-8')
    assert da.docs_about_packaged_sync(root) is True         # drift healed
    assert packaged.read_bytes() == page.read_bytes()


def test_packaged_sync_without_source_is_graceful(tmp_path):
    """No checkout page — nothing to mirror, False, never a crash."""
    assert da.docs_about_packaged_sync(tmp_path) is False
    assert not (tmp_path / da.DOCS_ABOUT_PACKAGED).exists()


def test_regenerate_mirrors_the_about_page_into_the_package(tmp_path):
    """A --docs regenerate of the About page also lands the packaged copy (wheel == checkout)."""
    root = _fake_tree(tmp_path)
    names = [name for rel, name, _ in db.DOCS_BLOCKS if rel == da.DOCS_ABOUT_PAGE]
    page = root / da.DOCS_ABOUT_PAGE
    page.parent.mkdir(parents=True)
    markers = '\n'.join(f'<!-- generated:{n} -->\n<!-- /generated:{n} -->' for n in names)
    page.write_text(f'<html>\n{markers}\n</html>\n', encoding='utf-8')
    db.docs_blocks_regenerate(root)
    assert (root / da.DOCS_ABOUT_PACKAGED).read_bytes() == page.read_bytes()


def test_committed_packaged_copy_matches_the_checkout_page():
    """The committed wheel copy is byte-identical to the generated page — the drift guard."""
    from clacoto_tools.config_.config_root import config_root_layer_checkout
    root = config_root_layer_checkout(da.__file__)
    assert root is not None, 'this test runs in the checkout'
    assert (root / da.DOCS_ABOUT_PACKAGED).read_bytes() == (root / da.DOCS_ABOUT_PAGE).read_bytes()


def _write_tools_manifest(root: Path, *, namespaces=('demo_', 'mysql_'), version='1.0.0') -> Path:
    """Write the committed tools manifest into a fake tree."""
    path = root / da.DOCS_ABOUT_TOOLS_MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        'distribution': 'clacoto-tools', 'version': version, 'revision': 'test',
        'namespaces': list(namespaces),
    }, indent=2) + '\n', encoding='utf-8')
    return path


@pytest.fixture(autouse=True)
def _no_installed_extensions(monkeypatch):
    """The installed-extension discovery reads the live environment (entry points + the plugin
    registry under HOME); offline tests stub it to "none" so they never touch the real HOME and
    render deterministically. A test that exercises the installed list overrides this stub."""
    monkeypatch.setattr(da, '_about_installed_extensions', lambda: [])


def _fake_tree(root: Path) -> Path:
    """A minimal layer tree: five namespaces, hook tables, a dispatcher, a skill, seams."""
    demo = root / 'src' / 'clacoto' / 'demo_'
    demo.mkdir(parents=True)
    (demo / 'demo_.py').write_text('"""The demo namespace itself."""\n', encoding='utf-8')
    (demo / 'demo_demo.py').write_text('"""The demo tool: does one thing well."""\n', encoding='utf-8')
    (demo / 'demo_demo_test.py').write_text('"""Tests for the demo tool."""\n', encoding='utf-8')
    other = root / 'src' / 'clacoto' / 'other_'
    other.mkdir(parents=True)
    (other / '__init__.py').write_text('"""Another "quoted" <b>subject</b> & line."""\n',
                                     encoding='utf-8')
    (other / 'other_mod.py').write_text('"""Another `subject` line."""\n', encoding='utf-8')
    weird = root / 'src' / 'clacoto' / 'weird_'
    weird.mkdir(parents=True)
    (weird / 'weird_mod.py').write_text('"""A <b>bold</b> & subject."""\n', encoding='utf-8')
    core = root / 'src' / 'clacoto' / 'clacoto'
    core.mkdir(parents=True)
    (core / 'clacoto_hook.py').write_text(
        "CLACOTO_HOOK_CHECKS = {\n"
        "    'demo_gate': {'kind': 'gate', 'tools': ('Write', 'Edit'), 'budget_ms': 100,\n"
        "                  'valve': 'CLAUDE_GATE_DEMO_PASS', 'cancel_once': True},\n"
        "    'demo_record': {'kind': 'record', 'kind_by_event': {'PreToolUse': 'gate'},\n"
        "                    'tools': ('Bash',), 'budget_ms': 400},\n"
        "}\n"
        "CLACOTO_HOOK_EVENTS = {\n"
        "    ('PreToolUse', 'Write|Edit'): ('demo_gate',),\n"
        "    ('PostToolUse', 'Bash'): ('demo_record',),\n"
        "    ('UserPromptSubmit', ''): ('demo_record',),\n"
        "}\n", encoding='utf-8')
    (core / 'clacoto_extensions.py').write_text(
        "CLACOTO_EXTENSIONS_GROUP = 'clacoto.extensions'\n"
        "CLACOTO_EXTENSIONS_CONTRACT = 1\n"
        "CLACOTO_BASE_VERSION = '0.1.0'\n", encoding='utf-8')
    (core / 'clacoto_api.py').write_text(
        "CLACOTO_API_LEVEL = 1\n"
        "CLACOTO_API_NAMES = ('clacoto.clacoto.clacoto_api:CLACOTO_API_LEVEL',)\n",
        encoding='utf-8')
    project = root / 'src' / 'clacoto' / 'project'
    project.mkdir(parents=True)
    (project / 'project_tools.py').write_text(
        "def project_tools_main(argv=None):\n"
        "    if command in ('-h', '--help', 'help'):\n"
        "        return 0\n"
        "    if command == 'find':\n"
        "        return 0\n"
        "    if command == 'list':\n"
        "        return 0\n", encoding='utf-8')
    plugin = root / 'src' / 'clacoto' / 'claude_'
    plugin.mkdir(parents=True, exist_ok=True)
    (plugin / 'claude_plugin_ext.py').write_text(
        "CLAUDE_PLUGIN_EXT_SESSION = 'claude_session_ext_'\n"
        "CLAUDE_PLUGIN_EXT_HOOK = 'claude_hook_ext_'\n", encoding='utf-8')
    (root / 'pyproject.toml').write_text(
        '[project]\nname = "demo"\n\n[project.scripts]\ncct = "clacoto.cct:cct_main"\n',
        encoding='utf-8')
    skill = root / 'skills' / 'skill_demo'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text(
        '---\nname: skill-demo\ndescription: The demo skill: does the demo thing.\n---\n\n# Demo\n',
        encoding='utf-8')
    hooks = root / 'hooks'
    hooks.mkdir(parents=True)
    (hooks / 'hooks.json').write_text(
        '{"hooks": {"PreToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command",'
        ' "command": "hook.sh", "args": ["PreToolUse:Write|Edit"]}]}]}}\n', encoding='utf-8')
    _write_tools_manifest(root)
    return root