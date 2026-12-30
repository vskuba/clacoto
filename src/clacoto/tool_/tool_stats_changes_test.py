"""Tests for the tool-provenance collector: birth and change dates from git, the rename rule,
the no-git skip, and the one-log-pass-per-HEAD cache.

Search: tool changes collector tests, git provenance added commits, rename not a birth,
git log cache per head, run-first fallback meta.

The repos are real (temporary) git histories dated to the tests' fixed clock — the same discipline
the old Development section's tests kept. The module-address resolution is faked (a run key would
otherwise resolve through the machine's real checkout); the git seam itself runs for real except
in the cache test, which stands in `git_command_ask` to count calls."""
import os
import subprocess

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats_changes import tool_stats_changes_collect

NOW = tool_stable_test_clock_now()
_GIT_ID = ['-c', 'user.name=test', '-c', 'user.email=test@example.com']
SINCE = NOW - 7 * 86400


def test_added_and_updated_dates(tmp_path, monkeypatch):
    """A file born inside the window carries `added`; an older file gets `commits`/`last` only."""
    repo = _repo(tmp_path)
    old_file = 'src/pkg/tool_b.py'
    _commit(repo, 'add old', [('w', old_file, 'def tool_b():\n    pass\n')], NOW - 30 * 86400)
    new_file = 'src/pkg/tool_a.py'
    _commit(repo, 'add new', [('w', new_file, 'def tool_a():\n    pass\n')], NOW - 2 * 86400)
    _commit(repo, 'touch both', [('w', new_file, 'def tool_a():\n    return 1\n'),
                                 ('w', old_file, 'def tool_b():\n    return 2\n')], NOW - 86400)
    _fake_paths({'pkg.tool_a': repo / new_file, 'pkg.tool_b': repo / old_file}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer', 'run_first': NOW - 2 * 86400},
             'pkg.tool_b': {'origin': 'layer', 'run_first': NOW - 30 * 86400}}
    tool_stats_changes_collect(store, SINCE, NOW)
    a, b = store['pkg.tool_a'], store['pkg.tool_b']
    assert a['git'] is True and a['added'] == int(NOW - 2 * 86400)
    assert a['last'] == int(NOW - 86400) and sorted(a['commits']) == [int(NOW - 2 * 86400),
                                                                     int(NOW - 86400)]
    assert b['git'] is True and 'added' not in b       # born before the window — not news, a change
    assert b['commits'] == [int(NOW - 86400)]


def test_rename_is_change_not_a_birth(tmp_path, monkeypatch):
    """A file moved into its current name inside the window is UPDATED, not New: no `added`."""
    repo = _repo(tmp_path)
    _commit(repo, 'add', [('w', 'src/pkg/one.py', 'def one():\n    pass\n')], NOW - 10 * 86400)
    _commit(repo, 'rename', [('mv', 'src/pkg/one.py', 'src/pkg/two.py')], NOW - 3 * 86400)
    _fake_paths({'pkg.two': repo / 'src/pkg/two.py'}, monkeypatch)
    store = {'pkg.two': {'origin': 'project', 'run_first': NOW - 10 * 86400}}
    tool_stats_changes_collect(store, SINCE, NOW)
    meta = store['pkg.two']
    assert meta['git'] is True and 'added' not in meta     # the R row is a change, not an A
    assert meta['last'] == int(NOW - 3 * 86400)


def test_untracked_and_unresolvable_stay_bare(tmp_path, monkeypatch):
    """A file git does not know gets `git: False` (the run-first fallback decides); a name that
    resolves to no file is left untouched."""
    repo = _repo(tmp_path)
    _commit(repo, 'seed', [('w', 'src/pkg/one.py', 'x\n')], NOW - 86400)
    loose = repo / 'src/pkg/loose.py'
    loose.write_text('def loose():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.loose': loose, 'pkg.gone': None}, monkeypatch)
    store = {'pkg.loose': {'origin': 'layer', 'run_first': NOW - 3600},
             'pkg.gone': {'origin': 'project', 'run_first': NOW - 3600}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert store['pkg.loose']['git'] is False and 'commits' not in store['pkg.loose']
    assert store['pkg.gone'] == {'origin': 'project', 'run_first': NOW - 3600}   # untouched


def test_git_is_read_once_per_head(tmp_path, monkeypatch):
    """The window log runs once per (repo, HEAD, window): a second collect re-reads
    only the cheap HEAD, never the log."""
    calls = []

    def fake_ask(cwd, *args):
        calls.append(tuple(args[:1]))
        if args[0] == 'rev-parse':
            return 'a' * 40
        if args[0] == 'log':
            return ('f' * 40 + '\t' + str(int(NOW - 2 * 86400)) + '\n'
                    + 'A\tsrc/pkg/tool_a.py\n')
        if args[0] == 'ls-files':
            return 'src/pkg/tool_a.py\x00'
        return ''
    monkeypatch.setattr('clacoto_tools.git_.git_command.git_command_ask', fake_ask)
    repo = tmp_path / 'repo'
    (repo / 'src/pkg').mkdir(parents=True)
    (repo / '.git').mkdir()
    _fake_paths({'pkg.tool_a': repo / 'src/pkg/tool_a.py'}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer', 'run_first': NOW - 2 * 86400}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert calls == [('rev-parse',), ('log',), ('ls-files',)]
    tool_stats_changes_collect(store, SINCE, NOW)
    # the cheap HEAD read runs again; the expensive log pass and the listing are cache hits
    assert calls == [('rev-parse',), ('log',), ('ls-files',), ('rev-parse',)]
    assert store['pkg.tool_a']['added'] == int(NOW - 2 * 86400)
    # a different window is a different slot — the log runs again
    tool_stats_changes_collect(store, SINCE - 86400, NOW - 86400)
    assert calls.count(('log',)) == 2 and calls.count(('ls-files',)) == 2


def test_roster_adds_born_tools_that_never_ran(tmp_path):
    """Data bug 3: a tool file the journal never saw running but git born inside the window
    joins the item map — with the floor it stands on, the window dates and `never_run`."""
    repo = _repo(tmp_path)
    _commit(repo, 'born', [('w', 'src/pkg_/tool_x.py', 'def tool_x():\n    pass\n')],
            NOW - 2 * 86400)
    store = {}
    tool_stats_changes_collect(store, SINCE, NOW,
                               roster=[('pkg_.tool_x', repo / 'src/pkg_/tool_x.py', 'layer')])
    row = store['pkg_.tool_x']
    assert row['never_run'] is True and row['git'] is True and row['origin'] == 'layer'
    assert row['added'] == int(NOW - 2 * 86400)
    assert row['commits'] == [int(NOW - 2 * 86400)] and row['last'] == int(NOW - 2 * 86400)


def test_roster_skips_run_tools_and_quiet_files(tmp_path, monkeypatch):
    """A tool that ran keeps its own row (birth run, recorded origin); a file the window never
    touched is not news — the roster lists only what git born or changed inside the window."""
    repo = _repo(tmp_path)
    _commit(repo, 'seed', [('w', 'src/pkg_/old.py', 'x\n')], NOW - 40 * 86400)
    _commit(repo, 'born', [('w', 'src/pkg_/new.py', 'y\n')], NOW - 2 * 86400)
    _fake_paths({'pkg_.new': repo / 'src/pkg_/new.py'}, monkeypatch)
    store = {'pkg_.new': {'origin': 'project', 'run_first': NOW - 3600}}
    tool_stats_changes_collect(store, SINCE, NOW,
                               roster=[('pkg_.new', repo / 'src/pkg_/new.py', 'layer'),
                                       ('pkg_.old', repo / 'src/pkg_/old.py', 'layer'),
                                       ('pkg_.gone', repo / 'src/pkg_/gone.py', 'layer')])
    one = store['pkg_.new']
    assert one['origin'] == 'project' and one['run_first'] == NOW - 3600   # the run row stays
    assert one['git'] is True and one['added'] == int(NOW - 2 * 86400)
    assert one['last'] == int(NOW - 2 * 86400) and one['commits'] == [int(NOW - 2 * 86400)]
    assert one['repo'] == repo.name and len(one['cids'][0]) == 8           # model 30 provenance
    assert 'pkg_.old' not in store and 'pkg_.gone' not in store


def test_bulk_commit_carries_one_cid(tmp_path):
    """Model 30 (owner 20.12): tools touched by the SAME commit share the short id — the roster
    folds a bulk change into one row instead of listing every tool of one commit."""
    repo = _repo(tmp_path)
    _commit(repo, 'bulk', [('w', 'src/pkg_/one.py', 'x\n'), ('w', 'src/pkg_/two.py', 'y\n'),
                           ('w', 'src/pkg_/three.py', 'z\n')], NOW - 2 * 86400)
    store = {}
    tool_stats_changes_collect(store, SINCE, NOW,
                               roster=[('pkg_.one', repo / 'src/pkg_/one.py', 'layer'),
                                       ('pkg_.two', repo / 'src/pkg_/two.py', 'layer'),
                                       ('pkg_.three', repo / 'src/pkg_/three.py', 'layer')])
    cids = {store['pkg_.' + name]['cids'][0] for name in ('one', 'two', 'three')}
    assert len(cids) == 1, 'one commit names all three files alike'


def test_roster_reads_the_marketplace_clone_of_a_cache_install(tmp_path):
    """A version dir of a plugin install is a copy, not a checkout: the roster falls to the
    marketplace clone beside it, which carries the same tree (the shape, no plugin named)."""
    version = tmp_path / 'plugins' / 'cache' / 'mkt' / 'plugin' / '0.1.0'
    floor = version / 'scripts' / 'pk_'
    floor.mkdir(parents=True)
    (floor / 'pk_tool.py').write_text('def pk_tool():\n    pass\n', encoding='utf-8')
    clone = tmp_path / 'plugins' / 'marketplaces' / 'mkt'
    twin = clone / 'scripts' / 'pk_'
    twin.mkdir(parents=True)
    (twin / 'pk_tool.py').write_text('def pk_tool():\n    pass\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q', str(clone)], check=True)
    env = {**os.environ, 'GIT_AUTHOR_DATE': f'@{int(NOW - 2 * 86400)}',
           'GIT_COMMITTER_DATE': f'@{int(NOW - 2 * 86400)}'}
    subprocess.run(['git', 'add', '.'], cwd=str(clone), env=env, check=True)
    subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                    'commit', '-qm', 'born'], cwd=str(clone), env=env, check=True)
    store = {}
    tool_stats_changes_collect(store, SINCE, NOW,
                               roster=[('pk_.pk_tool', floor / 'pk_tool.py', 'extension')])
    row = store['pk_.pk_tool']
    assert row['never_run'] is True and row['origin'] == 'extension'
    assert row['added'] == int(NOW - 2 * 86400)


def test_repo_column_uses_the_plugin_package_name(tmp_path, monkeypatch):
    """A file in a plugin package is labelled by the package, not by the parent repository."""
    repo = _repo(tmp_path)
    plugin = repo / 'alpha'
    file = plugin / 'src/pkg/tool.py'
    file.parent.mkdir(parents=True)
    (plugin / '.clacoto').mkdir()
    (plugin / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (plugin / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    _commit(repo, 'add plugin tool', [('w', 'alpha/src/pkg/tool.py', 'def tool():\n    pass\n')],
            NOW - 2 * 86400)
    _fake_paths({'alpha.tool': file}, monkeypatch)
    store = {'alpha.tool': {'origin': 'plugin', 'run_first': NOW - 2 * 86400}}

    tool_stats_changes_collect(store, SINCE, NOW)

    assert store['alpha.tool']['repo'] == 'alpha'


def test_repo_column_ignores_nested_pyproject_and_names_plugins(tmp_path, monkeypatch):
    """Nested pyproject never wins; the ordinary project and both plugin marker shapes get their names."""
    repo = _repo(tmp_path)
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    file = repo / 'backend/src/pkg/tool.py'
    _commit(repo, 'add backend tool',
            [('w', 'backend/src/pkg/tool.py', 'def tool():\n    pass\n')], NOW - 2 * 86400)
    _fake_paths({'backend.tool': file}, monkeypatch)
    store = {'backend.tool': {'origin': 'plugin', 'run_first': NOW - 2 * 86400}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert store['backend.tool']['repo'] == 'repo'

    worktree = tmp_path / 'worktree'
    subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-q', '--detach', str(worktree)],
                   check=True)
    worktree_file = worktree / 'backend/src/pkg/tool.py'
    _fake_paths({'backend_wt.tool': worktree_file}, monkeypatch)
    store = {'backend_wt.tool': {'origin': 'plugin', 'run_first': NOW - 2 * 86400}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert store['backend_wt.tool']['repo'] == worktree.name

    plugins = tmp_path / 'plugins'
    (plugins / 'alpha/src/pkg').mkdir(parents=True)
    (plugins / 'alpha/.clacoto').mkdir()
    (plugins / 'alpha/.clacoto/env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (plugins / 'beta/src/pkg').mkdir(parents=True)
    (plugins / 'beta/.claude-plugin').mkdir()
    (plugins / 'beta/.claude-plugin/plugin.json').write_text(
        '{"name": "beta", "version": "0.1.0"}\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q'], cwd=str(plugins), check=True)
    _commit(plugins, 'add plugins', [
        ('w', 'alpha/src/pkg/tool.py', 'def tool():\n    pass\n'),
        ('w', 'beta/src/pkg/tool.py', 'def tool():\n    pass\n'),
    ], NOW - 2 * 86400)
    _fake_paths({'alpha.tool': plugins / 'alpha/src/pkg/tool.py',
                 'beta.tool': plugins / 'beta/src/pkg/tool.py'}, monkeypatch)
    store = {'alpha.tool': {'origin': 'plugin', 'run_first': NOW - 2 * 86400},
             'beta.tool': {'origin': 'plugin', 'run_first': NOW - 2 * 86400}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert store['alpha.tool']['repo'] == 'alpha'
    assert store['beta.tool']['repo'] == 'beta'


def _repo(tmp_path):
    repo = tmp_path / 'repo'
    (repo / 'src').mkdir(parents=True)
    subprocess.run(['git', 'init', '-q'], cwd=str(repo), check=True)
    return repo


def _commit(repo, message, changes, when):
    """Write/rename files and commit with BOTH dates set to `when` (epoch seconds)."""
    env = {**os.environ, 'GIT_AUTHOR_DATE': f'@{int(when)}', 'GIT_COMMITTER_DATE': f'@{int(when)}'}
    for action in changes:
        if action[0] == 'w':
            target = repo / action[1]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(action[2], encoding='utf-8')
            subprocess.run(['git', 'add', action[1]], cwd=str(repo), env=env, check=True)
        else:                                   # ('mv', old, new)
            subprocess.run(['git', 'mv', action[1], action[2]], cwd=str(repo), env=env, check=True)
    subprocess.run(['git', *_GIT_ID, 'commit', '-q', '-m', message], cwd=str(repo), env=env,
                   check=True)


def _fake_paths(mapping, monkeypatch):
    """A module resolver that answers from a fixed {address: file} map (nothing real is imported)."""
    def fake(module, core=None):
        return mapping.get(module)
    monkeypatch.setattr('clacoto_tools.path.clacoto_path_module_path', fake)
