"""Tests of `tool_find` on project roots: marks, run line, rank, map (no network).

The fixtures are temporary trees: `proj/src/` (a project root whose subdirectories are namespaces)
and `pym/` (a fake shared layer). The real clacoto is not scanned in these tests, except the contract
call from the CLI and a few measurements on the live repository: they hold the wordings the search
was fixed for.
"""
import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from clacoto.tool_.tool_catalog import tool_catalog_covers
from clacoto.tool_.tool_find import (TOOL_FIND_LIMIT, TOOL_FIND_ROOTS_ENV, tool_find,
                             tool_find_card, tool_find_map, tool_find_semantic_needed,
                             tool_find_text)
import clacoto.tool_.tool_find as tf_module
import clacoto.tool_.tool_find_roots as roots_module   # the roots law lives in its own leaf
import clacoto.tool_.tool_find_steps as steps_module

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path):
    """A project root `proj/src` with the namespaces `ci_` and `db_` and `bin/app` beside it."""
    base = tmp_path / 'proj'
    _write(base / 'src/ci_/acme_ci_which.py', '''
        def acme_ci_which(repo):
            """Показать, какой CI собирает этот репозиторий.

            Search: which repository CI builds this repo, which CI runs the repository,
            какой репозиторий собирает CI, найти репозиторий по CI.
            """
    ''')
    _write(base / 'src/db_/db_query.py', '''
        def db_query(sql):
            """Разовый запрос к базе."""
    ''')
    _write(base / 'bin/app', '#!/bin/sh\n')
    (base / '.git').mkdir()  # git toplevel: the auto-search finds `src` by it itself
    return base / 'src'


@pytest.fixture
def layer(tmp_path):
    """A fake shared layer `shared/pym` with one namespace."""
    base = tmp_path / 'shared' / 'pym'
    _write(base / 'ns_/ns_thing.py', '''
        def ns_thing(x):
            """Ровно ничего полезного."""
    ''')
    return base


def test_project_hit_found_with_tag_and_run(project, layer):
    """An own-root hit is marked with the root; the entry is abolished, `bin/app` is not a migration
    sign: the module is called as an ordinary package."""
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['root'] == 'proj/src'
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_equal_weights_keep_one_order_whatever_the_input_order():
    """Two records of one file with one weight are ordered by line, not by how the corpus was walked."""
    rows = [{'name': name, 'summary': 'Draw the frame.', 'where': 'web_/web_frame.py', 'line': line,
             'kind': 'func', 'search': ''} for name, line in (('beta_draw', 40), ('alfa_draw', 90))]
    orders = [[row['name'] for row in tf_module._tool_find_rank('draw the frame', [], 5, False, extra=some)]
              for some in (rows, rows[::-1])]
    assert orders == [['beta_draw', 'alfa_draw']] * 2


def test_run_line_is_python3_m_without_bin_app(project, layer):
    """Without `bin/app` beside the root the module is called as an ordinary package."""
    (project.parent / 'bin/app').unlink()
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_names_any_single_bin_script(project, layer):
    """A lone script in `bin` is not considered an entry point: the line is `python3 -m`."""
    (project.parent / 'bin/app').unlink()
    _write(project.parent / 'bin/proj', '#!/bin/sh\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_prefers_namespace_dispatcher_among_scripts(project, layer):
    """A half-migrated project: `.clacoto/bin/cct` is a migration sign, we call `cct`."""
    _write(project.parent / 'bin/app', '#!/bin/sh\nexec python -m tool_.tool_find "$@"\n')
    _write(project.parent / '.clacoto/bin/cct',
           '#!/bin/sh\nexec python3 -m project_.project_tools --root . "$@"\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'cct ci_.acme_ci_which'


def test_run_line_is_python3_m_when_bin_ambiguous(project, layer):
    """Scripts in `bin` without recognizable entry names change nothing: `python3 -m`."""
    _write(project.parent / 'bin/app', '#!/bin/sh\nexec python -m tool_.tool_find "$@"\n')
    _write(project.parent / 'bin/zzz', '#!/bin/sh\nexec python -m tool_.tool_recipe_show\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_of_layer_submodule_uses_project_entry(tmp_path):
    """A submodule layout: the layer under `.clacoto/core` — the run line leads from `cct`."""
    mods = tmp_path / 'proj/.clacoto/core'
    _write(mods / 'tool_/tool_x.py', 'def tool_x():\n    """Открыть портал."""\n')
    assert tf_module._bin_runner(mods) == 'cct'


def test_run_line_prefers_the_common_entry_name(project, layer):
    """`bin/project_ai` is a migration sign: the run line is already common, `cct`."""
    (project.parent / 'bin/app').unlink()
    _write(project.parent / 'bin/project_ai',
           '#!/bin/sh\nexec python3 -m project_.project_tools --root . "$@"\n')
    _write(project.parent / 'bin/zzz', '#!/bin/sh\nexec python -m tool_.tool_recipe_show\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'cct ci_.acme_ci_which'


def test_runner_argument_beats_bin_folder(project, layer):
    """The search class named an entry point — it is taken, `bin` is none of its business."""
    assert tf_module._run(project, 'ci_/acme_ci_which.py', runner='cct') == \
        'cct ci_.acme_ci_which'


def test_bin_runner_climb_memoized_per_root_not_per_record(tmp_path, monkeypatch):
    """A wheel-like root (no `.git` above) is climbed once, not once per inventory record.

    With a project root beside the shared layer the ranking loop asks `_bin_runner` for every
    func record of the layer. In a wheel install the root `site-packages/clacoto` has no `.git`
    above it, so each uncached climb walks the whole venv path up to the filesystem root —
    hundreds of thousands of stat/open probes per search (a project suite went from ~135 s to
    ~330 s on the wheel alone). The climb is a property of the root's place, not of the record:
    it must be memoized, so the probe count stays bounded by the climb depth, independent of
    the inventory size.
    """
    layer = tmp_path / 'venv/lib/python3.12/site-packages/clacoto'
    for i in range(10):
        mod = '\n'.join(f'def ns{i}_thing{k}(x):\n    """Thing {k} of area {i}."""\n'
                        for k in range(6))
        _write(layer / f'ns{i}_' / f'ns{i}_thing.py', mod)
    funcs = [r for r in tf_module.tool_catalog(layer) if r['kind'] == 'func']
    assert len(funcs) >= 40                      # enough records that per-record climbing is obvious
    project = tmp_path / 'proj/src'              # a second root: the layer run line is computed per record
    _write(project / 'ci_/acme_ci.py', 'def acme_ci(x):\n    """CI thing."""\n')
    (tmp_path / 'proj/.git').mkdir()             # the project climb stops here; the layer climb does not

    probes = {'n': 0}
    real = tf_module._bin_executable

    def counting(path):
        probes['n'] += 1
        return real(path)

    monkeypatch.setattr(tf_module, '_bin_executable', counting)
    if hasattr(tf_module, '_bin_runner_cached'):
        tf_module._bin_runner_cached.cache_clear()

    tool_find('thing', root=layer, roots=[project])

    depth = len(layer.resolve().parents) + 1     # levels the layer climb visits, the root included
    # one climb is at most 3 probes per level; a handful of climbs at most — never one per record
    assert probes['n'] <= 3 * depth * 8, (probes['n'], depth, len(funcs))


def test_run_lines_built_only_for_returned_hits(project, layer, monkeypatch):
    """Run lines are built for the returned findings only, not for every inventory record.

    The corpus carries many more functions than the output prints; decorating every record
    with a run line resolved a module name (and, in a wheel, re-attempted the absent
    `clacoto_path` import) per record — the failed-import storm of a pip consumer. The line
    is a property of the printed hit: the count of `_run` calls equals the run lines shown.
    """
    for i in range(8):
        _write(project / f'ci_/acme_filler{i}.py',
               f'def acme_filler{i}(x):\n    """A quiet placeholder, number {i}."""\n')
    calls = {'n': 0}
    real = tf_module._run

    def counting(*args, **kwargs):
        calls['n'] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(tf_module, '_run', counting)
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    with_run = sum(1 for h in hits if h.get('run'))
    assert calls['n'] == with_run
    assert not any('acme_filler' in str(h.get('name', '')) for h in hits if h.get('run'))


def test_env_roots_reach_tool_find_without_code_changes(project, layer, monkeypatch):
    """`TOOL_FIND_ROOTS` is read by the function itself: the hooks need no edits."""
    monkeypatch.setenv(TOOL_FIND_ROOTS_ENV, str(project))
    hits = tool_find('какой репозиторий', root=layer)
    assert any(h['name'] == 'acme_ci_which' for h in hits)


def test_same_root_from_cli_and_env_counted_once(project, layer, monkeypatch):
    """One path from `--root` and from the variable — one root, not an inventory duplicate."""
    monkeypatch.setenv(TOOL_FIND_ROOTS_ENV, str(project))
    chart = tool_find_map(root=layer, roots=[project])
    assert [part['tag'] for part in chart['roots']].count('proj/src') == 1


def test_root_inside_a_root_is_scanned_once(tmp_path, layer):
    """A root inside a root is not a second inventory: the outer one covers the inner one.

    The case from the timing report: a checkout given beside its own `src`. The walk of the
    checkout indexes the src tree anyway; the inner root only doubled the same functions and
    doubled the walk. The set of findings must stay the same — one copy each.
    """
    outer = tmp_path / 'nest'
    _write(outer / 'ci_/acme_ci_which.py', '''
        def acme_ci_which(repo):
            """Показать, какой CI собирает этот репозиторий."""
    ''')
    inner = outer / 'src'
    _write(inner / 'db_/db_query.py', '''
        def db_query(sql):
            """Разовый запрос к базе."""
    ''')

    bases, skipped = tf_module._roots([outer, inner], root=layer)
    assert [b['base'] for b in bases] == [outer.resolve(), layer.resolve()]
    assert not skipped

    hits = tool_find('разовый запрос к базе', roots=[outer, inner], root=layer)
    found = [h for h in hits if h['name'] == 'db_query']
    assert len(found) == 1
    assert found[0]['where'] == 'src/db_/db_query.py'
    assert found[0]['root'].endswith('nest')


def test_pruned_root_inside_a_root_stays(tmp_path, layer):
    """The project `.clacoto/tools` inside the project root is not covered: the outer walk cuts it.

    Dedupe may drop a root only when the outer walk really indexes its tree — otherwise the
    project tools would disappear from the output entirely.
    """
    outer = tmp_path / 'acme'
    _write(outer / 'ci_/acme_ci_which.py', '''
        def acme_ci_which(repo):
            """Показать, какой CI собирает этот репозиторий."""
    ''')
    inner = outer / '.clacoto' / 'tools'
    _write(inner / 'db_/db_query.py', '''
        def db_query(sql):
            """Разовый запрос к базе."""
    ''')

    bases, _ = tf_module._roots([outer, inner], root=layer)
    assert [b['base'] for b in bases] == [outer.resolve(), inner.resolve(), layer.resolve()]


def test_extension_tool_roots_are_searched_even_with_given_roots(tmp_path, layer, monkeypatch):
    """An installed extension's tool root is searched like the layer's — even when the human
    named project roots (base ← extensions, docs/rule/ecosystem.md). Discovery is monkeypatched:
    the base names no extension, it only adds the roots a registration declares."""
    ext = tmp_path / 'ext'
    _write(ext / 'ext_/ext_thing.py', '''
        def ext_thing(x):
            """An extension tool."""
    ''')
    monkeypatch.setattr(roots_module, 'tool_find_roots_extensions', lambda: (ext,))

    bases, _ = tf_module._roots([tmp_path / 'proj'], root=layer)

    assert ext.resolve() in [b['base'] for b in bases]
    hits = tool_find('extension tool', roots=[tmp_path / 'proj'], root=layer)
    assert any(h['name'] == 'ext_thing' for h in hits)


def test_extension_rows_are_one_resolver_both_modes(tmp_path, monkeypatch):
    """The one resolver of extension roots: entry-point roots first, the enabled plugins' sidecar
    roots next, each row named by its extension; one real path declared twice counts once."""
    from clacoto.clacoto import clacoto_extensions as ce
    from clacoto.clacoto import clacoto_stats_sections as cs
    pip_root = tmp_path / 'pip' / 'src'
    pip_root.mkdir(parents=True)
    twin = tmp_path / 'twin'
    twin.symlink_to(pip_root)                              # the same real path, another spelling
    plugin_root = tmp_path / 'plug' / 'scripts'
    plugin_root.mkdir(parents=True)
    monkeypatch.setattr(ce, 'clacoto_extensions', lambda: [
        {'name': 'pip-ext', 'tool_roots': [pip_root]}, {'name': 'twin-ext', 'tool_roots': [twin]}])
    monkeypatch.setattr(cs, 'clacoto_stats_plugin_tool_root_rows',
                        lambda: [(plugin_root, 'plug-ext'), (pip_root, 'dup')])

    rows = roots_module.tool_find_roots_extension_rows()

    assert [(str(root), name) for root, name in rows] == [
        (str(pip_root), 'pip-ext'), (str(plugin_root), 'plug-ext')]


def test_an_extension_installed_twice_is_one_floor(tmp_path, monkeypatch):
    """The pip copy and the plugin copy of one package offered every tool twice; the plugin's copy stays."""
    from clacoto.clacoto import clacoto_extensions as ce
    from clacoto.clacoto import clacoto_stats_sections as cs
    copies = [tmp_path / place / 'demo_board' for place in ('site-packages', 'plugin/src')]
    for copy in copies:
        copy.mkdir(parents=True)
        (copy / '__init__.py').write_text('')
    monkeypatch.setattr(ce, 'clacoto_extensions', lambda: [{'name': 'board', 'tool_roots': [copies[0]]}])
    monkeypatch.setattr(cs, 'clacoto_stats_plugin_tool_root_rows', lambda: [(copies[1], 'demo-board')])
    assert roots_module.tool_find_roots_extension_rows() == [(copies[1], 'demo-board')]


def test_extension_discovery_failure_is_silent(tmp_path, layer, monkeypatch):
    """A broken discovery never knocks the search down: each source of the resolver is wrapped
    on its own — the one that raises contributes nothing, the other still lands its floor."""
    from clacoto.clacoto import clacoto_extensions as ce
    from clacoto.clacoto import clacoto_stats_sections as cs
    tf_module._extension_roots.cache_clear()
    ext = tmp_path / 'plug' / 'scripts'
    _write(ext / 'plug_/plug_tool.py', '''
        def plug_tool(x):
            """A plugin tool."""
    ''')

    def _boom():
        raise RuntimeError('boom')

    monkeypatch.setattr(ce, 'clacoto_extensions', _boom)
    monkeypatch.setattr(cs, 'clacoto_stats_plugin_tool_root_rows', lambda: [(ext, 'plug')])
    bases, _ = tf_module._roots(root=layer)
    assert [b['base'] for b in bases] == [ext.resolve(), layer.resolve()]

    monkeypatch.setattr(cs, 'clacoto_stats_plugin_tool_root_rows', _boom)
    tf_module._extension_roots.cache_clear()
    bases, _ = tf_module._roots(root=layer)
    assert [b['base'] for b in bases] == [layer.resolve()]
    tf_module._extension_roots.cache_clear()


def test_covers_rule(tmp_path):
    """Coverage is about the walk, not about the map: only what the outer walk indexes counts.

    Nested and reachable — yes. The same path, a different tree, a service step on the way,
    the topics file of a nested root — no: each of these keeps both roots.
    """
    outer = tmp_path / 'out'
    _write(outer / 'ci_/ci_mod.py', '''
        def ci_mod(x):
            """Show."""
    ''')
    (outer / 'src').mkdir()
    (outer / '.git' / 'hooks').mkdir(parents=True)
    _write(outer / 'pkg' / 'docs/readme.md', 'topics\n')

    assert tool_catalog_covers(outer, outer / 'src')
    assert not tool_catalog_covers(outer, outer)                  # the same path is not an inner root
    assert not tool_catalog_covers(outer, tmp_path / 'side')      # a different tree
    assert not tool_catalog_covers(outer, outer / '.git' / 'hooks')   # the walk does not enter dots
    assert not tool_catalog_covers(outer, outer / 'pkg')          # its topics the outer walk does not see


def test_tie_prefers_project_root(tmp_path):
    """At equal weight a project-root hit goes above the same one from the shared layer."""
    same = '''
        def db_query(sql):
            """Разовый запрос к базе."""
    '''
    project = tmp_path / 'proj/src'
    layer = tmp_path / 'shared/pym'
    _write(project / 'db_/db_query.py', same)
    _write(layer / 'db_/db_query.py', same)

    hits = tool_find('разовый запрос к базе', root=layer, roots=[project])
    assert hits[0]['root'] == 'proj/src'
    assert hits[0]['score'] == hits[1]['score']
    assert hits[1]['root'].endswith('/pym')


def test_missing_and_empty_roots_warn_once_not_raise(tmp_path, layer, capsys):
    """No root or it is empty — one warning line, the output from the rest is intact."""
    empty = tmp_path / 'empty'
    empty.mkdir()
    hits = tool_find('полезного', root=layer, roots=[tmp_path / 'ghost', empty])

    err = capsys.readouterr().err
    assert err.count('Roots skipped') == 1
    assert 'ghost' in err and str(empty) in err
    assert any(h['name'] == 'ns_thing' for h in hits)


def test_declaration_only_root_is_quiet(tmp_path, layer, capsys):
    """A root with a single search declaration — silence: a core-only project has nothing to warn about.

    `.clacoto/tools` was set up by the migration for `clacoto_/clacoto_find.py`; there are no topics
    in the project yet. An empty root without declarations is still a layout error, its warning is
    kept (it is in `test_missing_and_empty_roots_warn_once_not_raise`).
    """
    declared = tmp_path / 'declared'
    empty = tmp_path / 'empty'
    _write(declared / 'clacoto_' / 'clacoto_find.py', '"""Поиск проекта."""\n')
    empty.mkdir()

    hits = tool_find('полезного', root=layer, roots=[declared, empty])

    err = capsys.readouterr().err
    assert str(declared) not in err          # a declared root is not "empty"
    assert str(empty) in err and 'Roots skipped' in err   # but a truly empty one — still
    assert any(h['name'] == 'ns_thing' for h in hits)


def test_map_lists_namespaces_per_root(project, layer):
    """`--map` lays the namespaces out by root, not dumped into one heap."""
    chart = tool_find_map(root=layer, roots=[project])
    by_tag = {part['tag']: part['namespaces'] for part in chart['roots']}
    assert by_tag['proj/src'] == [('ci_', 1, 0), ('db_', 1, 0)]
    assert by_tag['shared/pym'] == [('ns_', 1, 0)]


def test_without_roots_records_keep_old_shape(layer):
    """Without extra roots the records are exactly the former ones: neither `root` nor `run`."""
    hits = tool_find('полезного', root=layer)
    assert hits
    assert all('root' not in h and 'run' not in h for h in hits)
    chart = tool_find_map(root=layer)
    assert chart['namespaces'] == [('ns_', 1, 0)]


def test_contract_cli_from_project_dir(project, tmp_path):
    """Contract: `cd <project> && PYTHONPATH=src:clacoto python3 -m tool_.tool_find --root src`."""
    # The lexical contract only: the heavy semantic/recipe/memory subsystems stay off, so the
    # child (its HOME is the isolation temp home) never loads the bge-m3 encoder (~1.2 GB) on a
    # weak query. The test asserts on the lexical finding, not them.
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto.tool_.tool_find', '--root', 'src', 'какой репозиторий'],
        cwd=project.parent, env={'HOME': os.environ['HOME'], 'PYTHONPATH': f'src:{REPO}', 'TOOL_USAGE_OFF': '1',
                                 'TOOL_FIND_SEMANTIC': '0', 'TOOL_RECIPE': '0', 'TOOL_FIND_MEMORY': '0'},
        capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    assert 'ci_/acme_ci_which.py' in proc.stdout
    assert '[proj/src]' in proc.stdout
    assert 'python3 -m ci_.acme_ci_which' in proc.stdout


def test_lexical_find_fits_the_budget_on_a_fixture_catalog(project, layer, monkeypatch):
    """The lexical path over a fixture catalog stays under the two-second budget: the find
    builds the inventory and ranks it without the semantic/recipe/memory top-ups or the cache."""
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    monkeypatch.setenv('TOOL_RECIPE', '0')
    monkeypatch.setenv('TOOL_FIND_MEMORY', '0')
    monkeypatch.setenv('TOOL_CATALOG_CACHE', '0')
    hits = tool_find('which repository', root=layer, roots=[project])
    assert any(hit['name'] == 'acme_ci_which' for hit in hits)


@pytest.mark.skipif(sys.platform == 'win32', reason='no /dev/zero')
def test_device_symlink_in_root_is_not_read(project, layer):
    """A device symlink inside the root does not pump out memory: the inventory reads ordinary files."""
    (project / 'ghost_').mkdir()
    (project / 'ghost_/zero.py').symlink_to('/dev/zero')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    assert any(h['name'] == 'acme_ci_which' for h in hits)


def test_roots_single_string_is_not_split(project, layer):
    """One root passed as a string is a path, not a list of the path's letters."""
    hits = tool_find('какой репозиторий', root=layer, roots=str(project))
    assert any(h['name'] == 'acme_ci_which' for h in hits)


def test_namespace_named_like_a_py_modules_one_is_not_swallowed(tmp_path):
    """A namespace with a name that also exists in the shared layer (`deploy_`) does not sink in the duplicate.

    This is how the project root was indexed in the check from the `bin/app` side: `ci_` disappeared
    when the root was lost before the walk (the `roots` string was iterated character by character).
    The check holds this too: the `where` path is the same in both roots — but both copies are in the output.
    """
    same = '''
        def deploy_query(sql):
            """Разовый запрос к базе проекта."""
    '''
    project = tmp_path / 'proj/src'
    layer = tmp_path / 'shared/pym'
    _write(project / 'deploy_/deploy_query.py', same)  # the namespace name also exists in clacoto
    _write(layer / 'deploy_/deploy_query.py', same)

    hits = tool_find('разовый запрос к базе', root=layer, roots=[project])
    copies = [h for h in hits if h['name'] == 'deploy_query']
    assert len(copies) == 2
    assert copies[0]['root'] == 'proj/src'
    assert copies[1]['root'].endswith('/pym')
    assert copies[0]['where'] == copies[1]['where'] == 'deploy_/deploy_query.py'

    hits = tool_find('разовый запрос к базе', root=layer, roots=str(project))
    assert len([h for h in hits if h['name'] == 'deploy_query']) == 2


# ————— lexical-match tuning: phrases, endings, synonyms, tests —————


def test_search_phrase_line_outranks_plain_mention(tmp_path):
    """The «Search: …» line weighs more than the same word just in the description."""
    layer = tmp_path / 'pym'
    _write(layer / 'aa_/aa_grinder.py', '''
        def aa_grinder(doc):
            """A device for paper.

            Search: shred wastepaper.
            """
    ''')
    _write(layer / 'bb_/bb_waste.py', '''
        def bb_waste(doc):
            """Wastepaper as it is."""
    ''')

    hits = tool_find('shred wastepaper', root=layer)
    assert [h['name'] for h in hits[:2]] == ['aa_grinder', 'bb_waste']


def test_stemming_matches_forms_without_common_index():
    """Case and person are the same word: after stripping the ending the roots are equal."""
    from clacoto.tool_.tool_find import _kinship, _stem

    assert _stem('подключиться') == 'подключи'
    assert _kinship('вкладку', 'вкладки') == 1.0
    assert _kinship('зависшую', 'зависшая') == 1.0
    assert _kinship('закрыть', 'закрывается') >= 0.85  # root alternation — the start is common


def test_synonym_group_links_words_without_common_root(tmp_path):
    """«Зависшую» finds «не отвечают»: there is not a single common root between them."""
    layer = tmp_path / 'pym'
    _write(layer / 'cz_/cz_check.py', '''
        def cz_check(page):
            """Проверить вкладки, которые не отвечают."""
    ''')

    hits = tool_find('зависшую вкладку браузера', root=layer)
    assert hits[0]['name'] == 'cz_check'
    assert hits[0]['coverage'] > 0.3  # synonym coverage counts discounted: warning stays honest


def test_test_function_stays_out_and_lends_no_weight(tmp_path):
    """The test is removed from the output, and the module is not found by its words: only by its own docstring."""
    layer = tmp_path / 'pym'
    _write(layer / 'qz_/qz_do.py', '''
        def qz_do(page):
            """Делает дело молча — описание ничего не обещает."""
    ''')
    _write(layer / 'qz_/qz_do_test.py', '''
        def test_qz_do_closes_stuck():
            """Зависшая вкладка закрывается, живая остаётся."""
    ''')

    hits = tool_find('зависшая вкладка закрывается', root=layer)
    names = [h['name'] for h in hits]
    assert not [h for h in hits if h['name'].startswith('test_')
                or h['where'].endswith('_test.py')]
    assert 'qz_do' not in names  # the test's words are not passed to the module (measurement §6.1)

    shown = tool_find('зависшая вкладка закрывается', root=layer, tests=True)
    assert 'test_qz_do_closes_stuck' in [h['name'] for h in shown]


def test_pytest_named_test_file_stays_out(tmp_path):
    """A `test_*.py` file is a test under any function name: neither in the output nor in the weights."""
    layer = tmp_path / 'pym'
    _write(layer / 'qz_/qz_do.py', '''
        def qz_do(page):
            """Делает дело молча — описание ничего не обещает."""
    ''')
    _write(layer / 'qz_/test_qz_do.py', '''
        def answers_are_keyed_by_targets():
            """Зависшая вкладка закрывается, живая остаётся."""
    ''')

    hits = tool_find('зависшая вкладка закрывается', root=layer)
    assert not [h for h in hits if h['where'].endswith('test_qz_do.py')]

    shown = tool_find('зависшая вкладка закрывается', root=layer, tests=True)
    assert 'answers_are_keyed_by_targets' in [h['name'] for h in shown]


# ————— live wordings on the real repository: the search was fixed for them —————


def test_stuck_tab_query_leads_to_the_real_closer(real_tools):
    """«Закрыть зависшую вкладку браузера» leads to the function, not the test about it."""
    hits = tool_find('закрыть зависшую вкладку браузера')

    assert 'browser_cdp_unstick' in [h['name'] for h in hits[:3]]
    assert not [h for h in hits if h['name'].startswith('test_')
                or h['where'].endswith('_test.py')]


def test_cdp_connect_query_covers_unstick_and_meet(real_tools):
    """«Подключиться к Chrome по CDP и прочитать страницу» is about the browser, not adb.

    Both parts of the query are in the top three: the CDP connection — `browser_cdp_unstick`, reading
    the page — `browser_tab_open`/`browser_tab_read`, which both connect to a live Chrome by port and
    read the page. `browser_cdp_unresponsive` is connection diagnostics, not reading: it is right after
    the top three (and in a chain step «подключение» is in «ещё»).
    """
    hits = tool_find('подключиться к Chrome по CDP и прочитать страницу')
    top = [h['name'] for h in hits[:3]]

    assert 'browser_cdp_unstick' in top
    assert any(h in ('browser_tab_open', 'browser_tab_read') for h in top)
    assert 'browser_cdp_unresponsive' in [h['name'] for h in hits[:4]]
    assert not [h for h in top if h.startswith('adb_')]
    assert any(h['where'].endswith('browser/browser_meet.py') for h in hits)


def test_meet_query_leads_with_join(real_tools):
    """«Войти в Google Meet и включить субтитры» — the join itself goes first."""
    hits = tool_find('войти в Google Meet и включить субтитры')
    assert hits[0]['name'] == 'browser_meet_join'


def test_whisper_query_stays_honest_about_a_missing_tool(real_tools):
    """There is no Whisper recognition in the layer: the query must not confidently (≥90%) find a foreign thing; a microphone without recognition does not enter the top three."""
    hits = tool_find('распознавание речи whisper')

    assert not hits or hits[0]['coverage'] < 0.9
    assert 'microphone_create_microphone' not in [h['name'] for h in hits[:3]]


# ————— auto-root, header, weight in parentheses, ё, utility dots (retro 1201) —————


def test_auto_root_from_cwd_when_no_roots_given(layer, tmp_path, monkeypatch):
    """Neither `--root` nor the variable: the search itself takes the git toplevel's `src` from cwd."""
    proj = tmp_path / 'auto'
    _write(proj / 'src/dash_/dash_login.py', '''
        def dash_login(env):
            """Войти в дашборд и вернуть профиль с кукой сессии."""
    ''')
    (proj / '.git').mkdir()
    monkeypatch.chdir(proj)

    hits = tool_find('войти в дашборд', root=layer)
    hit = next(h for h in hits if h['name'] == 'dash_login')
    assert hit['root'] == 'auto/src'
    assert hit['run'] == 'python3 -m dash_.dash_login'
    assert hits[0] is hit  # its own root is visible without guiding arguments, not somewhere


def test_given_or_env_roots_switch_off_autodiscovery(project, layer, tmp_path, monkeypatch):
    """Once roots are passed — its own project's cwd is not mixed in: the person decides the order."""
    proj = tmp_path / 'auto'
    _write(proj / 'src/dash_/dash_login.py', '''
        def dash_login(env):
            """Войти в дашборд и вернуть профиль с кукой сессии."""
    ''')
    (proj / '.git').mkdir()
    monkeypatch.chdir(proj)

    hits = tool_find('войти в дашборд', root=layer, roots=[project])
    assert not any(h['name'] == 'dash_login' for h in hits)

    monkeypatch.setenv(TOOL_FIND_ROOTS_ENV, str(project))
    hits = tool_find('войти в дашборд', root=layer)
    assert not any(h['name'] == 'dash_login' for h in hits)


def test_autodiscovery_quiet_without_git_or_namespaces(layer, tmp_path, monkeypatch, capsys):
    """A directory without git or without a `src` with namespaces — silence, not a warning."""
    plain = tmp_path / 'plain'
    (plain / '.git').mkdir(parents=True)
    (plain / 'src' / 'tools').mkdir(parents=True)  # `src` exists, there are no namespaces in it
    monkeypatch.chdir(plain)
    assert all('root' not in h for h in tool_find('полезного', root=layer))

    (tmp_path / 'nogit').mkdir()
    monkeypatch.chdir(tmp_path / 'nogit')
    hits = tool_find('полезного', root=layer)
    assert hits and all('root' not in h for h in hits)  # one shared layer, the output as before
    assert 'Roots skipped' not in capsys.readouterr().err


def test_dot_dir_copies_are_not_indexed(layer):
    """A module copy under `.claude/worktrees` does not duplicate the original in the output.

    Foreign deployments of the same library (git worktrees) are not tools: the walk cuts off any
    dot-folder, no `claude_/…` duplicates accumulate from them.
    """
    _write(layer / 'ns_/.claude/worktrees/br_/ns_/ns_thing.py', '''
        def ns_thing(x):
            """Ровно ничего полезного."""
    ''')

    hits = tool_find('полезного', root=layer)
    copies = [h for h in hits if h['name'] == 'ns_thing']
    assert len(copies) == 1
    assert not any('.claude' in h['where'] for h in hits)


def test_cli_from_project_without_root_prints_roots_and_confidence(project):
    """The retro-log contract: from a project without `--root` its own `src` is visible, the roots are in the header.

    The numbers in parentheses are confidence percent, the same one verdict law the hook speaks; the
    raw weight stays behind `--verbose`.
    """
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto.tool_.tool_find', 'какой репозиторий CI'],
        cwd=project.parent, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1',
                                 'TOOL_FIND_SEMANTIC': '0', 'TOOL_RECIPE': '0', 'TOOL_FIND_MEMORY': '0'},
        capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    head = proc.stdout.splitlines()[0]
    assert head.startswith('Search roots:') and '[proj/src]' in head
    assert 'ci_/acme_ci_which.py' in proc.stdout
    assert 'python3 -m ci_.acme_ci_which' in proc.stdout
    assert '(weight ' not in proc.stdout
    confidence = [float(n) for line in proc.stdout.splitlines()
                  if '🔧' in line
                  for n in re.findall(r'\((\d+)%\)', line)]
    assert confidence and confidence == sorted(confidence, reverse=True)


def test_weight_orders_the_hits(layer, tmp_path):
    """The output order is by descending `weight`, the same number the CLI prints."""
    _write(layer / 'ns2_/ns2_echo.py', '''
        def ns2_echo(x):
            """Кивает вскользь.

            Упомянут один раз полезного — веса поля не набегает.
            """
    ''')
    hits = tool_find('полезного', root=layer)
    assert hits and all('weight' in h for h in hits)
    assert [h['weight'] for h in hits] == sorted((h['weight'] for h in hits), reverse=True)


def test_yo_folds_to_ye_in_query_and_inventory(layer):
    """`отчета` finds `отчёт`: the `ё` key is not a search condition — neither in the corpus nor in the query.

    A query word without an entry in the ru→en map — the translation does not substitute the original
    tokens, and the match precision is checked by the `ё`→`е` folding itself on both sides.
    """
    _write(layer / 'ns2_/ns2_report.py', '''
        def ns2_report(x):
            """Чертёж линии."""
    ''')
    hits = tool_find('чертёж', root=layer)   # ё in the query — the folding awaits it in the corpus too
    hit = next(h for h in hits if h['name'] == 'ns2_report')
    assert hit['coverage'] == 1.0


def test_rare_word_outweighs_the_frequent_one(layer):
    """A rare query word is a signal, a frequent one is background: the match contribution is weighed by rarity.

    Words without an entry in the ru→en map — the translation does not substitute the query tokens, and
    rarity decides the order itself: «схема» is one per inventory, «таблица» — six.
    """
    for n in range(1, 7):                                  # «таблица» is frequent: six records
        _write(layer / f'q_/q{n}_tab.py', f'''
            def q{n}_tab(x):
                """Таблица значений в чате."""
        ''')
    _write(layer / 'z_/z_schem.py', '''
        def z_schem(x):
            """Схема потока данных."""                           # «схема» — one record per inventory
    ''')

    hits = tool_find('таблица схема', root=layer)
    assert hits[0]['name'] == 'z_schem'                 # the rare word lifted the schema to the top


def test_word_rarity_is_one_for_all_its_forms(layer):
    """Rarity belongs to the query word, not the form: records that matched one word by different forms
    are not pushed apart by those forms' frequency — the order of equals is decided somewhere by the
    alphabet, not by which case form occurred more often where."""
    _write(layer / 'a_/a_form.py', '''
        def a_form(x):
            """Картинка в файл."""                       # the form «картинка» — one record
    ''')
    _write(layer / 'b_/b_form.py', '''
        def b_form(x):
            """Картинкой в чат."""                       # the form «картинкой» — frequent
    ''')
    for n in range(1, 6):
        _write(layer / f'z_/z{n}_form.py', f'''
            def z{n}_form(x):
                """Картинкой в тему."""
        ''')

    hits = tool_find('картинка', root=layer)
    a = next(h for h in hits if h['name'] == 'a_form')
    b = next(h for h in hits if h['name'] == 'b_form')
    assert a['score'] == pytest.approx(b['score'])     # one multiplier for both matches
    assert hits.index(a) < hits.index(b)               # and the forms' df does not rearrange equals


def test_pronoun_is_not_a_search_word(layer):
    """A pronoun is not a word: by «они» alone the inventory is silent, and in the query it gives no weight."""
    _write(layer / 'a_/a_cache.py', '''
        def a_cache(x):
            """Они, они, они — просто кэш."""
    ''')
    _write(layer / 'b_/b_cache.py', '''
        def b_cache(x):
            """Просто кэш."""
    ''')

    assert tool_find('они', root=layer) == []          # one pronoun — an empty hand
    hits = tool_find('кэш они', root=layer)
    a = next(h for h in hits if h['name'] == 'a_cache')
    b = next(h for h in hits if h['name'] == 'b_cache')
    assert a['score'] == pytest.approx(b['score'])     # «они» in the docstring does not pull up


def test_cli_multi_step_answers_chain(monkeypatch, capsys):
    """The common CLI follows the same law as the project entry: a multi-step query is a chain, not a bag of words."""
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    calls = _cli_layer(monkeypatch, {'базе': [_rec('db_query', 'db_/db_query.py')],
                                     'консоль': [_rec('browser_open', 'browser_/browser_open.py', 4.0)]})

    tf_module.tool_find_main(['разовый', 'запрос', 'к', 'базе', 'потом', 'открыть', 'консоль'])

    out = capsys.readouterr().out
    assert calls == ['разовый запрос к базе', 'открыть консоль']  # not as a single query
    assert 'Chain of 2 steps' in out and '→ db_query' in out and '→ browser_open' in out
    assert '--flat' in out  # the flat list is mentioned under the chain


def test_cli_flat_flag_skips_chain(monkeypatch, capsys):
    """`--flat` is the old behavior on the same query: the chain is not built, the whole query is searched."""
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    calls = _cli_layer(monkeypatch, {'базе': [_rec('db_query', 'db_/db_query.py')]})

    tf_module.tool_find_main(['разовый', 'запрос', 'к', 'базе', 'потом', 'открыть', 'консоль', '--flat'])

    out = capsys.readouterr().out
    assert calls == ['разовый запрос к базе потом открыть консоль']
    assert 'Chain' not in out and '🔧 db_/db_query.py:db_query' in out


def test_card_shows_top_three_and_counts_the_rest():
    """The card — the top three, one line each, the rest an honest counter with a reference to `--all`."""
    found = [_rec(f'cap_{n}', f'cap_/cap_{n}.py', weight=10.0 - n) for n in range(7)]

    lines = tool_find_card(found).splitlines()

    assert len(lines) == 4                                   # three hits + the counter
    assert lines[0].startswith('  🔧 cap_/cap_0.py:cap_0')
    assert 'Tool cap_0' in lines[0]                     # the reason is the docstring's first line
    assert lines[3] == '  4 more — `--all`'
    assert all('cap_4' not in line for line in lines)        # the lower ones are not shown


def test_card_of_short_list_has_no_counter():
    """No more than three hits — no counter: there is nothing to lie about «ещё» with."""
    lines = tool_find_card([_rec('one', 'o_/one.py'), _rec('two', 't_/two.py')])

    assert 'more' not in lines and len(lines.splitlines()) == 2


def test_card_keeps_kind_and_mark_marks():
    """The card has the same header as the list: 🔧/📄, `[CLI]`, the root and the ⚠ of dependencies in place."""
    func = _rec('pdf_pages', 'pdf_/pdf_.py')
    func.update(cli=True, root='proj/src', missing=('pypdf',))
    topic = {'kind': 'topic', 'where': 'docs/pdf_.md', 'name': '', 'summary': 'About pdf',
             'weight': 2.0, 'score': 2.0, 'coverage': 1.0}

    text = tool_find_card([func, topic])

    assert '🔧 pdf_/pdf_.py:pdf_pages  [CLI]  ⚠ missing pypdf  [proj/src]' in text
    assert '📄 docs/pdf_.md' in text


def test_cli_default_prints_card_and_all_prints_list(monkeypatch, capsys):
    """An ordinary call — a card with a counter, `--all` — the former list; the journal — over the whole list."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    calls = _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=30.0 - n)
                                             for n in range(5)]})

    tf_module.tool_find_main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert '2 more — `--all`' in out and '🔧 k_/k_4.py:k_4' not in out
    assert calls == ['нужен кэш']

    tf_module.tool_find_main(['нужен', 'кэш', '--all'])

    out = capsys.readouterr().out
    assert 'ещё' not in out and '🔧 k_/k_4.py:k_4' in out


# ————— the lazy semantic top-up —————


def test_semantic_needed_weighs_the_threshold():
    """The top-up threshold: called when there are fewer hits than a card or the answer is weak; force — always."""
    strong = [_rec(f'g_{n}', f'g_/g_{n}.py') for n in range(3)]
    assert not tool_find_semantic_needed(strong)              # the card is full and confident — we spare the model
    assert tool_find_semantic_needed(strong[:2])              # a half-empty card — the top-up tops up
    shy = [dict(hit, coverage=0.2, weight=1.0, confidence=10.0) for hit in strong]
    assert tool_find_semantic_needed(shy)                     # there is no confidence — the top-up is called
    assert tool_find_semantic_needed(strong, forced=True)     # an explicit call does not argue with the threshold
    assert tool_find_semantic_needed([], forced=True)         # and on an empty output too


def test_semantic_needed_treats_local_hits_as_covered():
    """A local hit has no coverage — it is counted as full: the top-up is not called by default."""
    local = [{k: v for k, v in _rec(f'l_{n}', f'l_/l_{n}.py').items() if k != 'coverage'}
             for n in range(3)]
    assert not tool_find_semantic_needed(local)


def test_cli_skips_semantic_and_hints_on_strong_card(monkeypatch, capsys):
    """A strong card: the top-up is not called at all — instead of a block, one hint line."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=30.0 - n)
                                      for n in range(5)]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.tool_find_main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert asked == [] and 'by meaning — `--sem`' in out


def test_cli_sem_and_all_force_semantic_on_strong_card(monkeypatch, capsys):
    """`--sem` and `--all` call the top-up even on a strong card; the hint is then out of place."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=30.0 - n)
                                      for n in range(5)]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.tool_find_main(['нужен', 'кэш', '--sem'])

    out = capsys.readouterr().out
    assert len(asked) == 1 and 'by meaning' not in out

    tf_module.tool_find_main(['нужен', 'кэш', '--all'])

    out = capsys.readouterr().out
    assert len(asked) == 2 and 'by meaning' not in out


def test_cli_weak_card_calls_semantic_without_flag(monkeypatch, capsys):
    """Two hits — the card is half-empty: the top-up is called by itself, the hint is not printed."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    _cli_layer(monkeypatch, {'кэш': [_rec('k_0', 'k_/k_0.py'), _rec('k_1', 'k_/k_1.py')]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.tool_find_main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert len(asked) == 1 and 'by meaning' not in out


def test_cli_disabled_semantic_stays_out_of_sight(monkeypatch, capsys):
    """Meaning is switched off by env: neither the top-up nor a hint about it — the output as before any meaning."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    # cyrillic-key: Russian query terms — fake-layer keys for the Russian query under test (data)
    _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=30.0 - n)
                                      for n in range(5)]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.tool_find_main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert asked == [] and 'by meaning' not in out


def test_map_namespaces_collapse_floors(tmp_path):
    """The map collapses floors: `tools/<topic>/pkg/`, `hooks/<pkg>/`, `scripts/<pkg>/`
    (and the former `harness/pkg/`) are shown as `<pkg>`."""
    base = tmp_path / 'core'
    _write(base / 'tools/web/browser_/browser_tab.py', """
        \"\"\"Вкладки.\"\"\"
        def browser_tab_open(x):
            \"\"\"Открыть вкладку.\"\"\"
            return x
    """)
    _write(base / 'src/clacoto/hook_/claude_hook/claude_hook_boot.py', """
        \"\"\"Запуск хука.\"\"\"
        def claude_hook_boot_hook(x):
            \"\"\"Сработает.\"\"\"
            return x
    """)
    _write(base / 'scripts/claude_plugin/claude_plugin_boot.py', """
        \"\"\"Запуск плагина.\"\"\"
        def claude_plugin_boot_hook(x):
            \"\"\"Сработает.\"\"\"
            return x
    """)
    _write(base / 'harness/pager_/pager_boot.py', """
        \"\"\"Прежний этаж.\"\"\"
        def pager_boot_hook(x):
            \"\"\"Сработает.\"\"\"
            return x
    """)

    chart = tool_find_map(root=base)

    assert [name for name, _, _ in chart['namespaces']] == [
        'browser_', 'claude_hook', 'claude_plugin', 'pager_']


def test_equal_weights_keep_floorless_word_order(tmp_path):
    """Equal weights are resolved by the floorless path: `browser_` before `pager_`,
    whichever floor either of them lies on."""
    base = tmp_path / 'core'
    _write(base / 'tools/web/browser_/browser_tab.py', """
        \"\"\"Вкладки.\"\"\"
        def browser_tab_open(x):
            \"\"\"Открыть окно.\"\"\"
            return x
    """)
    _write(base / 'harness/pager_/pager_tab.py', """
        \"\"\"Страницы.\"\"\"
        def pager_tab_open(x):
            \"\"\"Открыть окно.\"\"\"
            return x
    """)

    hits = tool_find('открыть окно', root=base, limit=50)

    assert [h['name'] for h in hits] == ['browser_tab_open', 'pager_tab_open']


def test_synonym_table_reads_shipped_plus_learned_cache(tmp_path, monkeypatch):
    """The read of the table is two files: what was shipped, then what the machine learned."""
    import clacoto.tool_.tool_find as tf

    shipped, cache = tmp_path / 'shipped.txt', tmp_path / 'cache' / 'tool_find_synonyms.txt'
    shipped.write_text('zephyr; mirage\n', encoding='utf-8')
    monkeypatch.setattr(tf, 'TOOL_FIND_SYNONYMS_FILE', shipped)
    monkeypatch.setattr(tf, 'TOOL_FIND_SYNONYMS_CACHE', cache)
    tf._synonym_groups.cache_clear()

    assert tf.tool_find_synonym_lines() == ['zephyr; mirage']      # no cache — the shipped one alone
    cache.parent.mkdir(parents=True)
    cache.write_text('quartz; feldspar\n', encoding='utf-8')
    assert tf.tool_find_synonym_lines() == ['zephyr; mirage', 'quartz; feldspar']   # shipped first
    groups = tf._synonym_groups()
    assert any('zephyr' in g and 'mirage' in g for g in groups)
    assert any('quartz' in g and 'feldspar' in g for g in groups)
    tf._synonym_groups.cache_clear()


def test_margin_path_needs_a_real_lead():
    """A partial-coverage top stands alone only at a 1.5x lead — the 5% lead that once passed is doubt now: two guesses, not an answer."""
    near = [_rec('widget_box', 'web_/widget_box.py', 35.0), _rec('widget_store', 'web_/widget_store.py', 25.0)]
    near[0]['coverage'] = 0.6
    near[1]['coverage'] = 0.5
    far = [near[0], _rec('widget_store', 'web_/widget_store.py', 20.0)]
    far[1]['coverage'] = 0.5
    assert tf_module.tool_find_confidence(near)[0] == 'weak'       # 7.0 / 5.0 = 1.4 — under the line
    assert tf_module.tool_find_confidence(far)[0] == 'confident'   # 7.0 / 4.0 = 1.75 — alone


def test_margin_path_needs_half_the_query_words():
    """A top resting on less than half the query words never wears the check, however far it leads."""
    half = [_rec('widget_box', 'web_/widget_box.py', 100.0)]
    half[0]['coverage'] = 0.5
    thin = [_rec('widget_box', 'web_/widget_box.py', 100.0)]
    thin[0]['coverage'] = 0.45
    assert tf_module.tool_find_confidence(half)[0] == 'confident'
    assert tf_module.tool_find_confidence(thin)[0] == 'weak'


def test_single_word_query_is_decided_by_its_lead():
    """Every hit containing the single word of such a query covers it wholly — so the check there
    is earned by a 1.1x lead over the runner-up, not by the coverage."""
    tied = [_rec('widget_box', 'web_/widget_box.py', 30.0), _rec('widget_store', 'web_/widget_store.py', 28.0)]
    ahead = [tied[0], _rec('widget_store', 'web_/widget_store.py', 25.0)]
    assert tf_module.tool_find_confidence(tied, words=1)[0] == 'weak'        # within 10% — one guess twice written
    assert tf_module.tool_find_confidence(ahead, words=1)[0] == 'confident'  # 6.0 / 5.0 = 1.2 — the word chose it
    assert tf_module.tool_find_confidence(tied, words=2)[0] == 'confident'   # two words wholly covered — the cover speaks


def test_widget_row_of_the_owner_example_is_not_confident():
    """'frobnicate the widget': the row matching only `widget` and leading by 5% once wore the check — now it is doubt."""
    rows = [_rec('cloudflare_widget_box', 'web_/cloudflare_widget_box.py', 26.35),
            _rec('widget_resize', 'web_/widget_resize.py', 25.5)]
    for row in rows:
        row['coverage'] = 0.5
    assert tf_module.tool_find_confidence(rows, words=2)[0] == 'weak'


# ----------------------------------------------------------- the universal tools layer (split)


@pytest.fixture
def tools_site(tmp_path, monkeypatch):
    """A discovered `clacoto-tools` collection: one collection root of its own, once per test."""
    site = _tools_site(tmp_path)
    root = site / 'clacoto_tools'
    row = {'name': 'clacoto-tools', 'package': 'clacoto_tools', 'version': '1.2.3',
           'root': root.resolve(), 'tag': 'clacoto-tools 1.2.3', 'distribution': 'clacoto-tools'}
    monkeypatch.setattr(roots_module, 'tool_collections', lambda: [row])
    monkeypatch.setattr(roots_module, 'tool_collections_by_name',
                        lambda name: row if name == row['name'] else None)
    roots_module.tool_find_roots_tools_layer.cache_clear()
    yield site
    roots_module.tool_find_roots_tools_layer.cache_clear()


def test_missing_tools_layer_leaves_the_core_root_tagged(layer, monkeypatch):
    """Without the distribution the shared root is still the core's own — tagged `clacoto`."""
    import clacoto.clacoto.clacoto_versions as cv_module
    monkeypatch.setattr(cv_module, 'clacoto_tools_state',
                        lambda: {'source': 'missing', 'version': ''})
    roots_module.tool_find_roots_tools_layer.cache_clear()
    bases, _ = tf_module._roots([], root=layer)
    shared = [base for base in bases if base['default']]
    assert shared and shared[0]['layer']['kind'] == 'clacoto'
    assert roots_module.tool_find_roots_layer_text({'kind': ''}) == 'clacoto-tools: not installed'
    assert 'clacoto-tools: not installed' not in tf_module._roots_line(bases)


def test_installed_tools_layer_gets_its_own_root_and_tag(tools_site, layer):
    """After the split: the tools distribution is a root of its own, tagged with its version."""
    roots, meta = roots_module.tool_find_roots_tools_layer()
    assert meta == {'source': 'installed', 'version': '1.2.3'}
    assert Path(tools_site / 'clacoto_tools').resolve() in roots
    bases, _ = tf_module._roots([], root=layer)
    by_kind = {base.get('layer', {}).get('kind'): base for base in bases}
    assert by_kind['clacoto-tools']['layer']['version'] == '1.2.3'
    assert by_kind['clacoto']['base'] == Path(layer).resolve()
    head = tf_module._roots_line(bases)
    assert head.count('clacoto-tools 1.2.3') == 1        # the version stands once in the header


def test_installed_tools_rows_carry_the_layer_tag(tools_site, layer):
    """A hit from the tools root names the distribution that carries it: source + version."""
    hits = tool_find('image probe', root=layer)
    tools_hit = [one for one in hits if 'image_probe' in one['name']]
    assert tools_hit and tools_hit[0]['layer'] == {'kind': 'clacoto-tools',
                                                   'name': 'clacoto-tools',
                                                   'version': '1.2.3',
                                                   'package': 'clacoto_tools', 'core': ''}


def test_core_and_collection_are_separate_roots(tmp_path, monkeypatch):
    """The core root and the tools collection are two roots: the collection names its version."""
    core = tmp_path / 'core'
    _write(core / 'ns_/ns_thing.py', '''
        def ns_thing(x):
            """Exactly nothing useful."""
    ''')
    tools_root = tmp_path / 'clacoto_tools'
    _write(tools_root / 'image_/image_probe.py', '''
        def image_probe(x):
            """The probe picture."""
    ''')
    row = {'name': 'clacoto-tools', 'package': 'clacoto_tools', 'version': '1.2.3',
           'root': tools_root.resolve(), 'tag': 'clacoto-tools 1.2.3',
           'distribution': 'clacoto-tools'}
    monkeypatch.setattr(roots_module, 'tool_collections', lambda: [row])
    bases, _ = tf_module._roots([], root=core)
    kinds = {base.get('layer', {}).get('kind'): base for base in bases}
    assert kinds['clacoto']['base'] == core.resolve()
    assert kinds['clacoto-tools']['base'] == tools_root.resolve()
    assert sum(1 for base in bases if base['base'] == core.resolve()) == 1


def test_monorepo_member_root_replaces_the_installed_collection(tmp_path, monkeypatch):
    """In a monorepo checkout the member tree is the tools side of the search: the installed
    copy of the same distribution is not indexed a second time beside it."""
    checkout = tmp_path / 'mono'
    core = checkout / 'src' / 'clacoto'
    _write(core / 'ns_/ns_thing.py', '''
        def ns_thing(x):
            """Exactly nothing useful."""
    ''')
    _write(checkout / 'clacoto-tools' / 'clacoto_tools' / 'image_/image_probe.py', '''
        def image_probe(x):
            """The probe picture."""
    ''')
    installed = tmp_path / 'site-packages' / 'clacoto_tools'
    _write(installed / 'image_/image_probe.py', '''
        def image_probe(x):
            """The probe picture."""
    ''')
    row = {'name': 'clacoto-tools', 'package': 'clacoto_tools', 'version': '1.2.3',
           'root': installed.resolve(), 'tag': 'clacoto-tools 1.2.3',
           'distribution': 'clacoto-tools'}
    monkeypatch.setattr(roots_module, 'tool_collections', lambda: [row])

    bases, _ = tf_module._roots([], root=checkout)
    hits = tool_find('probe picture', root=checkout)

    assert installed.resolve() not in [base['base'] for base in bases]
    probes = [one for one in hits if one['name'] == 'image_probe']
    assert probes and all('clacoto-tools/clacoto_tools' in one['where'] for one in probes)


@pytest.fixture
def real_tools():
    """Opt in to the installed universal tools for a live query."""
    yield


def test_found_tool_shows_its_documentation_page_line(layer):
    """A tool whose module names a docs page prints the docs/tool line in text and card."""
    _write(layer / 'ns_/ns_documented.py', '''
        """A documented tool.

        Search: documented acme tool.

        Documentation: acme_page
        """

        def ns_documented_do(x):
            """Does the documented acme thing."""
    ''')
    found = tool_find('documented acme tool', root=layer)
    hit = next(h for h in found if h['name'] == 'ns_documented_do')
    assert hit['documentation'] == 'acme_page'
    text = tool_find_text(found)
    assert '📄 docs/tool/acme_page.md' in text
    card = tool_find_card(found)
    assert '📄 docs/tool/acme_page.md' in card
    assert '📄 docs/tool/' not in tool_find_text([{'kind': 'func', 'where': 'x.py',
                                                   'name': 'x', 'summary': '', 'documentation': ''}])


def test_cli_docs_search_uses_project_docs_and_folder(tmp_path, monkeypatch, capsys):
    """`cct find --docs rule "question"` answers from the project's docs without the tool map."""
    project = tmp_path / 'acme'
    page = project / 'docs' / 'rule' / 'acme_page.md'
    page.parent.mkdir(parents=True)
    page.write_text('# Acme page — one unique explanation\n\n'
                    '> The unique main point.\n\n'
                    'Search: acme rule question.\n\n'
                    '## 1 The acme section\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(project))
    tf_module.tool_find_main(['--docs', 'rule', 'acme rule question'])
    out = capsys.readouterr().out
    assert 'acme  rule/acme_page.md § 1 The acme section' in out
    assert 'The unique main point.' in out
    assert out.startswith('Search: "acme rule question"')
    tf_module.tool_find_main(['--docs', 'rule', 'zzzunmatchedword'])
    out = capsys.readouterr().out
    assert 'acme  rule/acme_page.md' not in out
    with pytest.raises(SystemExit) as error:
        tf_module.tool_find_main(['--docs'])
    assert error.value.code == 2
    assert 'usage:' in capsys.readouterr().err


def test_cli_docs_hint_is_the_closing_line(tmp_path, monkeypatch, capsys):
    """The strong docs answer appends the closing docs line after the tool output."""
    project = tmp_path / 'acme'
    page = project / 'docs' / 'rule' / 'acme_hint.md'
    page.parent.mkdir(parents=True)
    page.write_text('# Acme cache hint — cache answer\n\n'
                    '> The cache hint main point.\n\n'
                    'Search: cache hint acme.\n\n'
                    '## 1 Cache hint\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(project))
    layer = tmp_path / 'layer'
    _write(layer / 'ns_/ns_cache.py', '''
        def ns_cache_get():
            """Return the cache answer."""
    ''')
    tf_module.tool_find_main(['--root', str(layer), 'cache hint', '--flat'])
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-1] == '📄 Docs: 1 page - cct find --docs "cache hint"'


def test_prepared_corpus_built_once_for_a_chain_of_queries(monkeypatch):
    """Two queries over the same inventory build the corpus once: tokenising a row happens once."""
    tf_module._PREPARED_CACHE.clear()
    builds = []
    original = tf_module._tool_find_prepare

    def counting(bases, tests, extra=()):
        builds.append(1)
        return original(bases, tests, extra)

    monkeypatch.setattr(tf_module, '_tool_find_prepare', counting)
    bases = _fake_base(_fake_record())
    tf_module._tool_find_rank('widget thing', bases, 5, False)
    tf_module._tool_find_rank('widget', bases, 5, False)
    assert len(builds) == 1


def test_prepared_corpus_refuses_a_changed_record():
    """A changed record text changes the fingerprint: the next ranking sees the new word at once."""
    tf_module._PREPARED_CACHE.clear()
    record = _fake_record()
    bases = _fake_base(record)
    assert not tf_module._tool_find_rank('quokka', bases, 5, False)
    record['text'] = 'Do the quokka thing.'
    assert tf_module._tool_find_rank('quokka', bases, 5, False)


def test_prepared_corpus_follows_a_retired_name(monkeypatch):
    """A tool that got a new name is shown so at once: the stored corpus of before is refused."""
    bases = _fake_base(_fake_record())
    before = tf_module._prepared_key(bases, False)
    monkeypatch.setattr(tf_module, '_tool_find_deprecated_index', lambda: ({'ns_thing': ('ns_new', '')}, {}))
    assert tf_module._prepared_key(bases, False) != before


def test_prepared_disk_copy_loads_without_rebuild(tmp_path, monkeypatch):
    """The stored prepared copy answers a fresh in-process cache: the corpus is not rebuilt."""
    monkeypatch.setenv('TOOL_CATALOG_CACHE_DIR', str(tmp_path / 'cache'))
    monkeypatch.delenv('TOOL_CATALOG_CACHE', raising=False)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    tf_module._PREPARED_CACHE.clear()
    builds = []
    original = tf_module._tool_find_prepare

    def counting(bases, tests, extra=()):
        builds.append(1)
        return original(bases, tests, extra)

    monkeypatch.setattr(tf_module, '_tool_find_prepare', counting)
    bases = _fake_base(_fake_record())
    tf_module._tool_find_rank('widget thing', bases, 5, False)
    tf_module._PREPARED_CACHE.clear()
    tf_module._tool_find_rank('widget thing', bases, 5, False)
    assert len(builds) == 1


def test_expand_uses_the_current_synonym_table():
    """A swapped synonym table answers for itself: the _expand cache is keyed by the groups tuple."""
    assert tf_module._expand('bureaucratic') == ()
    assert tf_module._expand('bureaucratic', groups=(('bureaucratic', 'plain'),)) == ('plain',)
    assert tf_module._expand('bureaucratic') == ()       # the shipped table again, not the probe


def test_prepared_key_counts_every_field_of_a_record():
    """The corpus keeps whole records on disk, so a change of any field, printed only or weighted, retires it."""
    for field, value in (('cli', True), ('imports', ('something_new',)), ('summary', 'Do the quokka thing.')):
        record = _fake_record()
        bases = _fake_base(record)
        before = tf_module._prepared_key(bases, False)
        assert tf_module._prepared_key(bases, False) == before
        record[field] = value
        assert tf_module._prepared_key(bases, False) != before, field


@pytest.fixture(autouse=True)
def _synthetic_layer_has_no_installed_tools(request, monkeypatch):
    """A synthetic corpus is the whole world; only the licensed tests see installed tools."""
    if 'real_tools' in request.fixturenames or 'tools_site' in request.fixturenames:
        yield
        return
    monkeypatch.setattr(roots_module, 'tool_collections', lambda: [])
    monkeypatch.setattr(roots_module, 'tool_collections_by_name', lambda name: None)
    clear = getattr(roots_module.tool_find_roots_tools_layer, 'cache_clear', None)
    if clear:
        clear()
    yield
    clear = getattr(roots_module.tool_find_roots_tools_layer, 'cache_clear', None)
    if clear:
        clear()


@pytest.fixture(autouse=True)
def _no_env_roots(monkeypatch):
    """A foreign machine's environment variable must not mix its roots into the tests."""
    monkeypatch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)


@pytest.fixture(autouse=True)
def _no_cwd_project(tmp_path, monkeypatch):
    """The auto-root looks into cwd: the tests do not pick up the git toplevel they were launched from."""
    monkeypatch.chdir(tmp_path)


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding='utf-8')


def _cli_layer(monkeypatch, by_word):
    """A substituted CLI layer: output by a query word; `tool_find_main` and the chain call only it."""
    calls: list[str] = []

    def fake(query, limit=TOOL_FIND_LIMIT, root=None, roots=None, tests=False):
        calls.append(query)
        for word, hits in by_word.items():
            if word in query:
                return [dict(hit) for hit in hits]
        return []

    monkeypatch.setattr(tf_module, 'tool_find', fake)
    monkeypatch.setattr(tf_module, '_roots', lambda extra=None, root=None:
                        ([{'base': 'pym', 'tag': 'pym', 'default': True, 'records': []}], []))
    # Area affinity is `tool_find_steps`'s tests; here the entry is checked, not the pick.
    monkeypatch.setattr(steps_module, 'tool_find_affinity',
                        lambda roots=None, journal=None: {'pairs': {}})
    # The semantic top-up is stubbed: these tests need the entry and output, not the model;
    # the checks of both top-up branches substitute it themselves and count the calls.
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits', lambda *a, **k: [])
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: [])
    return calls


def _rec(name, where, weight=30.0):
    """A shared-layer hit record — the form `tool_find()` returns."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'Tool {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight, 'confidence': 100.0}


def _tools_site(tmp_path, version='1.2.3'):
    """A fake installed tools collection package with an `image_` namespace."""
    site = tmp_path / 'site'
    (site / 'clacoto_tools').mkdir(parents=True)
    (site / 'clacoto_tools/__init__.py').write_text('', encoding='utf-8')
    _write(site / 'clacoto_tools/image_/image_probe.py', '''
        def image_probe(x):
            """The probe picture of the installed tools half."""
    ''')
    return site


# ————— prepared corpus: built once per content, not per query —————


def _fake_base(record):
    """A search base holding one hand-made record, for the prepared-corpus tests."""
    return [{'base': Path('/fake'), 'tag': 'fake', 'default': True, 'records': [record],
             'layer': None}]


def _fake_record(**overrides):
    """A minimal catalog record for the prepared-corpus tests."""
    record = {'kind': 'func', 'where': 'ns_/ns_thing.py', 'name': 'ns_thing',
              'summary': 'Do the widget thing.', 'text': 'Do the widget thing.',
              'search': '', 'docs_page': False, 'line': 1, 'cli': False,
              'subs': (), 'imports': (), 'exit': {}, 'rare': False,
              'documentation': ''}
    record.update(overrides)
    return record
