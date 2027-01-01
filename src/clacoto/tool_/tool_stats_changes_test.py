"""Tests for the tool-provenance collector: birth and change dates from git, the rename rule,
the no-git skip, and the one-log-pass-per-HEAD cache.

Search: tool changes collector tests, git provenance added commits, rename not a birth,
git log cache per head, run-first fallback meta.

The repos are real (temporary) git histories dated to the tests' fixed clock — the same discipline
the old Development section's tests kept. The module-address resolution is faked (a run key would
otherwise resolve through the machine's real checkout); the git seam itself runs for real except
in the cache test, which stands in `git_command_ask` to count calls."""
import json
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


def test_a_package_installed_inside_a_project_is_not_the_projects_file(tmp_path, monkeypatch):
    """The environment of a project stands inside its repository, and the packages in it belong to
    other repositories: the project is never named as the home of their tools."""
    repo = _repo(tmp_path)
    _commit(repo, 'seed', [('w', 'src/pkg/one.py', 'x\n')], NOW - 86400)
    installed = repo / '.venv/lib/python3.14/site-packages/other_package/scan.py'
    installed.parent.mkdir(parents=True)
    installed.write_text('def scan():\n    pass\n', encoding='utf-8')
    _fake_paths({'other_package.scan': installed}, monkeypatch)
    store = {'other_package.scan': {'origin': 'package', 'run_first': NOW - 3600}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert store['other_package.scan'].get('repo') != repo.name
    assert not store['other_package.scan'].get('git')


def test_git_is_read_once_per_head(tmp_path, monkeypatch):
    """The window log runs once per (repo, HEAD, window): a second collect re-reads
    only the cheap HEAD, never the log."""
    calls = []

    def fake_ask(cwd, *args):
        calls.append(tuple(args[:1]))
        if args[0] == 'rev-parse':
            if '--is-shallow-repository' in args:
                return 'false'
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
    assert calls == [('rev-parse',), ('rev-parse',), ('log',), ('ls-files',)]
    tool_stats_changes_collect(store, SINCE, NOW)
    # the cheap HEAD read runs again; the expensive log pass and the listing are cache hits
    assert calls == [('rev-parse',), ('rev-parse',), ('log',), ('ls-files',), ('rev-parse',)]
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


def test_created_and_improved_dates_and_ledger(tmp_path, monkeypatch):
    """History seeds the first meeting: born is the first commit, changed the last code commit."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 5 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _commit(repo, 'improve', [('w', path, 'def a():\n    return 1\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg.tool_a']['changed']['kind'] == 'improved' \
        and store['pkg.tool_a']['changed']['at'] == int(improved)
    assert [note['at'] for note in store['pkg.tool_a']['changed']['notes']] == \
        [int(improved)]
    import json
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.tool_a']
    assert row['born'] == int(born) and row['changed'] == int(improved)
    assert len(row['hash']) == 64


def test_a_new_tool_is_dated_by_its_birth_and_ends_with_the_creating_commit(tmp_path, monkeypatch):
    """Changes of the first day leave the tool `new`: its date is the birth, and however many changes
    followed, the last note is the creating commit."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 5 * 86400
    changed = born + 3600
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    for i in range(1, 8):
        _commit(repo, f'improve {i}', [('w', path, f'def a():\n    return {i}\n')], changed + i)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    meta = store['pkg.tool_a']['changed']
    assert meta['kind'] == 'new' and meta['at'] == int(born)
    assert [(note['subject'], note.get('created', False)) for note in meta['notes']] == [
        ('improve 7', False), ('improve 6', False), ('improve 5', False), ('improve 4', False), ('add', True)]


def test_created_only_is_new_at_birth(tmp_path, monkeypatch):
    """A file with one commit has no code change: new at its first commit, one note."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 3 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.tool_a']['changed']['kind'] == 'new' \
        and store['pkg.tool_a']['changed']['at'] == int(born)
    notes = store['pkg.tool_a']['changed']['notes']
    assert len(notes) == 1 and notes[0]['at'] == int(born) \
        and notes[0]['subject'] == 'add' and notes[0]['body'] == ''
    assert len(notes[0]['commit']) == 9


def test_docstring_or_comment_only_change_is_not_an_improvement(tmp_path, monkeypatch):
    """A commit touching only a docstring/comment leaves the code fingerprint unchanged."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _commit(repo, 'docs', [('w', path, '# a comment\ndef a():\n    """Doc."""\n    pass\n')],
            NOW - 5 * 86400)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.tool_a']['changed']['kind'] == 'new' \
        and store['pkg.tool_a']['changed']['at'] == int(born)
    # the docstring-only commit is not a code change: only the creating note remains
    notes = store['pkg.tool_a']['changed']['notes']
    assert [note['at'] for note in notes] == [int(born)] and notes[0]['subject'] == 'add'


def test_import_only_change_is_not_an_improvement(tmp_path, monkeypatch):
    """A pure import rewrite leaves the code fingerprint unchanged: no improvement."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    _commit(repo, 'add', [('w', path, 'import os\n\ndef a():\n    return 1\n')], born)
    _commit(repo, 'rewrite imports', [('w', path,
                                       'import sys\nimport os\n\ndef a():\n    return 1\n')],
            NOW - 5 * 86400)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.tool_a']['changed']['kind'] == 'new' \
        and store['pkg.tool_a']['changed']['at'] == int(born)
    assert [note['subject'] for note in store['pkg.tool_a']['changed']['notes']] == ['add']


def test_import_alias_with_changed_uses_is_a_real_change(tmp_path, monkeypatch):
    """Renaming a binding changes the Name uses, so the code fingerprint changes and counts."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 4 * 86400
    _commit(repo, 'add', [('w', path,
                           'import os as one\n\ndef a():\n    return one.getcwd()\n')], born)
    _commit(repo, 'rename binding', [
        ('w', path, 'import os as two\n\ndef a():\n    return two.getcwd()\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.tool_a']['changed']['kind'] == 'improved' \
        and store['pkg.tool_a']['changed']['at'] == int(improved)


def test_folder_namesake_module_is_judged_by_itself(tmp_path, monkeypatch):
    """release_/release_.py must not take the commits of its neighbour release_prod.py."""
    repo = _repo(tmp_path)
    folder = 'src/release_'
    born = NOW - 10 * 86400
    improved = NOW - 3 * 86400
    _commit(repo, 'add', [('w', f'{folder}/release_.py', 'def a():\n    pass\n'),
                          ('w', f'{folder}/release_prod.py', 'def prod():\n    pass\n')], born)
    _commit(repo, 'improve prod only', [
        ('w', f'{folder}/release_prod.py', 'def prod():\n    return 1\n')], improved)
    _fake_paths({'release_.release_': repo / folder / 'release_.py',
                 'release_.release_prod': repo / folder / 'release_prod.py',
                 'release_': repo / folder}, monkeypatch)
    store = {'release_.release_': {'origin': 'layer'},
             'release_.release_prod': {'origin': 'layer'},
             'release_': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    for key in ('release_.release_', 'release_'):
        assert store[key]['changed']['kind'] == 'new' \
            and store[key]['changed']['at'] == int(born)
        assert [note['subject'] for note in store[key]['changed']['notes']] == ['add']
    assert store['release_.release_prod']['changed']['kind'] == 'improved' \
        and store['release_.release_prod']['changed']['at'] == int(improved)


def test_mass_text_rewording_of_eleven_tools_is_not_an_improvement(tmp_path, monkeypatch):
    """A commit that changes text alone in more than ten tools is noise, not an improvement."""
    repo = _repo(tmp_path)
    born = NOW - 10 * 86400
    files = {f'src/pkg/t_{i}.py': f'def a():\n    return "old {i}"\n' for i in range(11)}
    _commit(repo, 'add tools', [('w', path, code) for path, code in files.items()], born)
    changed = {path: code.replace('old', 'new') for path, code in files.items()}
    _commit(repo, 'mass rewording', [('w', path, code) for path, code in changed.items()],
            NOW - 2 * 86400)
    _fake_paths({f'pkg.t_{i}': repo / f'src/pkg/t_{i}.py' for i in range(11)}, monkeypatch)
    store = {f'pkg.t_{i}': {'origin': 'layer'} for i in range(11)}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    for i in range(11):
        meta = store[f'pkg.t_{i}']
        assert meta['changed']['kind'] == 'new' and meta['changed']['at'] == int(born)
        assert [note['subject'] for note in meta['changed']['notes']] == ['add tools']


def test_small_text_change_counts_as_an_improvement(tmp_path, monkeypatch):
    """A text-only change in one tool is behaviour and counts."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 3 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    return "old"\n')], born)
    _commit(repo, 'rewording', [('w', path, 'def a():\n    return "new"\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.tool_a']['changed']['kind'] == 'improved' \
        and store['pkg.tool_a']['changed']['at'] == int(improved)
    assert [note['subject'] for note in store['pkg.tool_a']['changed']['notes']] == \
        ['rewording']


def test_code_and_text_change_together_counts(tmp_path, monkeypatch):
    """An improvement that changes code and a string together is a real change."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 3 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    return "old"\n')], born)
    _commit(repo, 'code and text', [
        ('w', path, 'def a():\n    return "new".upper()\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.tool_a']['changed']['kind'] == 'improved' \
        and store['pkg.tool_a']['changed']['at'] == int(improved)


def test_old_rule_row_recomputes_history_once(tmp_path, monkeypatch):
    """A ledger row of an older rule is recomputed once under the current rule, then reused."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 5 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _commit(repo, 'improve', [('w', path, 'def a():\n    return 1\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    data = json.loads(ledger.read_text(encoding='utf-8'))
    data['pkg.tool_a']['rule'] = 2
    data['pkg.tool_a']['hash'] = 'stale-old-rule'
    data['pkg.tool_a']['changed'] = int(born)
    data['pkg.tool_a']['notes'] = []
    ledger.write_text(json.dumps(data), encoding='utf-8')
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg.tool_a']['changed']['kind'] == 'improved' \
        and store['pkg.tool_a']['changed']['at'] == int(improved)
    assert [note['subject'] for note in store['pkg.tool_a']['changed']['notes']] == \
        ['improve']
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.tool_a']
    assert row['changed'] == int(improved) and row['rule'] > 2
    calls = []
    from clacoto_tools.git_.git_command import git_command_ask as real_ask

    def spy(cwd, *args, **kwargs):
        if args[:1] == ('log',) and any('COMMIT' in str(one) for one in args):
            calls.append(tuple(args))
        return real_ask(cwd, *args, **kwargs)

    monkeypatch.setattr('clacoto_tools.git_.git_command.git_command_ask', spy)
    tool_stats_changes_collect({'pkg.tool_a': {'origin': 'layer'}}, SINCE, NOW,
                               ledger_path=ledger)
    assert calls == []


def test_rule_recompute_keeps_earlier_born_and_drops_import_note(tmp_path, monkeypatch):
    """A later history start does not replace an older ledger born; the import commit is no note."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    old_born = NOW - 20 * 86400
    imported = NOW - 5 * 86400
    improved = imported + 7200
    _commit(repo, 'import the tools', [('w', path, 'def a():\n    pass\n')], imported)
    _commit(repo, 'improve the tool', [('w', path, 'def a():\n    return 1\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    ledger.write_text(json.dumps({'pkg.tool_a': {
        'hash': 'old-rule-hash', 'born': int(old_born), 'changed': int(old_born),
        'notes': [], 'rule': 2}}), encoding='utf-8')
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg.tool_a']['changed']['kind'] == 'improved' \
        and store['pkg.tool_a']['changed']['at'] == int(improved)
    assert [note['subject'] for note in store['pkg.tool_a']['changed']['notes']] == \
        ['improve the tool']
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.tool_a']
    assert row['born'] == int(old_born) and row['changed'] == int(improved)


def test_mass_count_includes_docstring_only_files(tmp_path, monkeypatch):
    """11 docstring-only files plus 1 string-only file make the string change mass noise."""
    repo = _repo(tmp_path)
    born = NOW - 10 * 86400
    docs = {f'src/pkg/d_{i}.py': f'def f_{i}():\n    return {i}\n' for i in range(11)}
    string_path = 'src/pkg/s.py'
    files = dict(docs)
    files[string_path] = 'def s():\n    return "old"\n'
    _commit(repo, 'add tools', [('w', path, code) for path, code in files.items()], born)
    changed = {}
    for path, code in docs.items():
        changed[path] = '# note\n"""Doc."""\n' + code
    changed[string_path] = 'def s():\n    return "new"\n'
    _commit(repo, 'mass docs and strings', [
        ('w', path, code) for path, code in changed.items()], NOW - 2 * 86400)
    _fake_paths({'pkg.s': repo / string_path}, monkeypatch)
    store = {'pkg.s': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pkg.s']['changed']['kind'] == 'new' \
        and store['pkg.s']['changed']['at'] == int(born)
    assert [note['subject'] for note in store['pkg.s']['changed']['notes']] == ['add tools']


def test_shallow_repo_never_claims_a_birth_or_seeds_history(tmp_path, monkeypatch):
    """A shallow clone's boundary commit is not `added`, and it never seeds the ledger."""
    repo = _repo(tmp_path)
    _commit(repo, 'seed', [('w', 'src/pkg/other.py', 'x = 1\n')], NOW - 10 * 86400)
    _commit(repo, 'add', [('w', 'src/pkg/tool_a.py', 'def a():\n    pass\n')], NOW - 2 * 86400)
    shallow = tmp_path / 'shallow'
    subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{repo}', str(shallow)],
                   check=True)
    _fake_paths({'pkg.tool_a': shallow / 'src/pkg/tool_a.py'}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    meta = store['pkg.tool_a']
    assert meta['git'] is True and 'added' not in meta
    assert 'changed' not in meta
    import json
    assert json.loads(ledger.read_text(encoding='utf-8'))['pkg.tool_a']['born'] is None


def test_no_git_first_run_unknown_and_second_run_writes_nothing(tmp_path, monkeypatch):
    """No history -> null dates, no `changed`; an unchanged second run does not rewrite."""
    file = tmp_path / 'plain' / 'pkg' / 'tool.py'
    file.parent.mkdir(parents=True)
    file.write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.plain': file}, monkeypatch)
    import clacoto.tool_.tool_stats_changes as changes_mod
    ledger = tmp_path / 'dates.json'
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert 'changed' not in store['pkg.plain']
    import json
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.plain']
    assert row['born'] is None and row['changed'] is None
    calls = []
    real = changes_mod.file_write_atomic

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(changes_mod, 'file_write_atomic', spy)
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert calls == []
    file.write_text('def a():\n    return 1\n', encoding='utf-8')
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg.plain']['changed'] == {'kind': 'improved', 'at': int(NOW), 'notes': [
        {'at': int(NOW), 'commit': '', 'subject': '', 'body': ''}]}
    assert len(calls) == 1


def test_folder_tool_hashes_code_only_and_ignores_tests(tmp_path, monkeypatch):
    """A real package without a namesake module hashes its non-test `.py` files; tests stay out."""
    repo = _repo(tmp_path)
    folder = 'src/pkg_'
    born = NOW - 10 * 86400
    changed = NOW - 2 * 86400
    _commit(repo, 'add', [('w', f'{folder}/tool.py', 'def tool():\n    pass\n'),
                          ('w', f'{folder}/helper.py', 'def helper():\n    pass\n'),
                          ('w', f'{folder}/helper_test.py', 'def test_x():\n    pass\n')], born)
    _commit(repo, 'docs', [('w', f'{folder}/helper.py',
                            '# note\ndef helper():\n    """Doc."""\n    pass\n')],
            NOW - 6 * 86400)
    _commit(repo, 'test only', [('w', f'{folder}/helper_test.py',
                                 'def test_x():\n    return 1\n')], NOW - 4 * 86400)
    _commit(repo, 'improve', [('w', f'{folder}/helper.py',
                               'def helper():\n    return 2\n')], changed)
    _fake_paths({'pkg_': repo / folder}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg_': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg_']['changed']['kind'] == 'improved' \
        and store['pkg_']['changed']['at'] == int(changed)
    assert [note['at'] for note in store['pkg_']['changed']['notes']] == \
        [int(changed)]
    import json
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg_']
    assert row['born'] == int(born) and row['changed'] == int(changed)


def test_renamed_history_file_keeps_its_birth(tmp_path, monkeypatch):
    """Following a git rename gives the original birth, not the new path's commit."""
    repo = _repo(tmp_path)
    born = NOW - 10 * 86400
    _commit(repo, 'add', [('w', 'src/pkg/old.py', 'def a():\n    pass\n')], born)
    _commit(repo, 'rename', [('mv', 'src/pkg/old.py', 'src/pkg/new.py')], NOW - 3 * 86400)
    _fake_paths({'pkg.new': repo / 'src/pkg/new.py'}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.new': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg.new']['changed']['kind'] == 'new' \
        and store['pkg.new']['changed']['at'] == int(born)
    import json
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.new']
    assert row['born'] == int(born) and row['changed'] is None


def test_moved_address_with_same_hash_inherits_the_vanished_row(tmp_path, monkeypatch):
    """A tool moved to another address is not new; the vanished row stays in the ledger."""
    repo = _repo(tmp_path)
    old_file = 'src/pkg/old.py'
    new_file = 'src/pkg/new.py'
    born = NOW - 10 * 86400
    changed = NOW - 5 * 86400
    code = 'def a():\n    pass\n'
    _commit(repo, 'add', [('w', old_file, code)], born)
    _commit(repo, 'improve', [('w', old_file, 'def a():\n    return 1\n')], changed)
    paths = {'pkg.old': repo / old_file}
    _fake_paths(paths, monkeypatch)
    ledger = tmp_path / 'dates.json'
    first = {'pkg.old': {'origin': 'layer'}}
    tool_stats_changes_collect(first, SINCE, NOW, ledger_path=ledger)
    _commit(repo, 'move', [('w', new_file, 'def a():\n    return 1\n')], NOW - 2 * 86400)
    paths.clear()
    paths['pkg.new'] = repo / new_file
    second = {'pkg.new': {'origin': 'layer'}}
    tool_stats_changes_collect(second, SINCE, NOW, ledger_path=ledger)
    assert second['pkg.new']['changed']['kind'] == 'improved' \
        and second['pkg.new']['changed']['at'] == int(changed)
    assert [note['at'] for note in second['pkg.new']['changed']['notes']] == \
        [int(changed)]
    import json
    data = json.loads(ledger.read_text(encoding='utf-8'))
    assert data['pkg.old']['born'] == int(born)
    assert data['pkg.new']['born'] == int(born) and data['pkg.new']['changed'] == int(changed)


def test_history_seeds_from_a_full_checkout_for_an_installed_copy(tmp_path, monkeypatch):
    """A plugin/package copy without git matches a full checkout by pyproject name and package path."""
    full = tmp_path / 'full'
    (full / 'src' / 'demo_tool').mkdir(parents=True)
    (full / 'pyproject.toml').write_text(
        '[project]\nname = "demo-tool"\nversion = "0.1.0"\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q'], cwd=str(full), check=True)
    path = 'src/demo_tool/tool.py'
    born = NOW - 10 * 86400
    improved = NOW - 4 * 86400
    _commit(full, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _commit(full, 'improve', [('w', path, 'def a():\n    return 1\n')], improved)
    installed = tmp_path / 'installed'
    (installed / 'src' / 'demo_tool').mkdir(parents=True)
    (installed / 'pyproject.toml').write_text(
        '[project]\nname = "demo-tool"\nversion = "0.1.0"\n', encoding='utf-8')
    (installed / path).write_text('def a():\n    return 1\n', encoding='utf-8')
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots',
                        lambda: [full])
    _fake_paths({'demo_tool.tool': installed / path}, monkeypatch)
    store = {'demo_tool.tool': {'origin': 'package'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['demo_tool.tool']['changed']['kind'] == 'improved' \
        and store['demo_tool.tool']['changed']['at'] == int(improved)


def test_ledger_path_can_be_overridden_from_the_environment(tmp_path, monkeypatch):
    """The state file is overridable for tests and previews without patching the module."""
    file = tmp_path / 'plain' / 'pkg' / 'tool.py'
    file.parent.mkdir(parents=True)
    file.write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.plain': file}, monkeypatch)
    ledger = tmp_path / 'custom-dates.json'
    monkeypatch.setenv('TOOL_STATS_CHANGES_LEDGER', str(ledger))
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW)
    assert ledger.is_file()


def test_history_seeds_from_a_sibling_checkout_by_pyproject_name(tmp_path, monkeypatch):
    """A sibling repo is found by its pyproject package name, never by its folder name."""
    core = _isolate_sibling_core(tmp_path, monkeypatch)
    del core
    sibling = tmp_path / 'unrelated-folder-name'
    (sibling / 'src' / 'sibling_tool').mkdir(parents=True)
    _write_pyproject(sibling, 'sibling-tool')
    subprocess.run(['git', 'init', '-q'], cwd=str(sibling), check=True)
    path = 'src/sibling_tool/tool.py'
    born = NOW - 10 * 86400
    improved = NOW - 4 * 86400
    _commit(sibling, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _commit(sibling, 'improve', [('w', path, 'def a():\n    return 1\n')], improved)
    installed = tmp_path / 'installed'
    (installed / 'src' / 'sibling_tool').mkdir(parents=True)
    _write_pyproject(installed, 'sibling-tool')
    (installed / path).write_text('def a():\n    return 1\n', encoding='utf-8')
    _fake_paths({'sibling_tool.tool': installed / path}, monkeypatch)
    store = {'sibling_tool.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['sibling_tool.tool']['changed']['kind'] == 'improved' \
        and store['sibling_tool.tool']['changed']['at'] == int(improved)


def test_history_seeds_from_a_sibling_container_child(tmp_path, monkeypatch):
    """One repository can hold package subfolders: its direct children are candidate roots."""
    _isolate_sibling_core(tmp_path, monkeypatch)
    container = tmp_path / 'plugins-repo'
    (container / 'pkg-folder' / 'src' / 'nested_tool').mkdir(parents=True)
    _write_pyproject(container / 'pkg-folder', 'nested-tool')
    subprocess.run(['git', 'init', '-q'], cwd=str(container), check=True)
    path = 'pkg-folder/src/nested_tool/tool.py'
    born = NOW - 9 * 86400
    improved = NOW - 3 * 86400
    _commit(container, 'add', [('w', 'pkg-folder/pyproject.toml',
                                '[project]\nname = "nested-tool"\nversion = "0.1.0"\n')], born)
    _commit(container, 'add tool', [('w', path, 'def a():\n    pass\n')], NOW - 8 * 86400)
    _commit(container, 'improve', [('w', path, 'def a():\n    return 1\n')], improved)
    installed = tmp_path / 'installed'
    (installed / 'src' / 'nested_tool').mkdir(parents=True)
    _write_pyproject(installed, 'nested-tool')
    installed_rel = 'src/nested_tool/tool.py'
    (installed / installed_rel).write_text('def a():\n    return 1\n', encoding='utf-8')
    _fake_paths({'nested_tool.tool': installed / installed_rel}, monkeypatch)
    store = {'nested_tool.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['nested_tool.tool']['changed']['kind'] == 'improved' \
        and store['nested_tool.tool']['changed']['at'] == int(improved)


def test_sibling_with_a_wrong_package_name_is_not_matched(tmp_path, monkeypatch):
    """The folder name alone is never enough: only pyproject's package name matches."""
    _isolate_sibling_core(tmp_path, monkeypatch)
    sibling = tmp_path / 'sibling_tool'
    (sibling / 'src' / 'sibling_tool').mkdir(parents=True)
    _write_pyproject(sibling, 'some-other-package')
    subprocess.run(['git', 'init', '-q'], cwd=str(sibling), check=True)
    path = 'src/sibling_tool/tool.py'
    _commit(sibling, 'add', [('w', path, 'def a():\n    pass\n')], NOW - 5 * 86400)
    installed = tmp_path / 'installed'
    (installed / 'src' / 'sibling_tool').mkdir(parents=True)
    _write_pyproject(installed, 'sibling-tool')
    (installed / path).write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'sibling_tool.tool': installed / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'sibling_tool.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert 'changed' not in store['sibling_tool.tool']
    row = json.loads(ledger.read_text(encoding='utf-8'))['sibling_tool.tool']
    assert row['born'] is None and row['changed'] is None


def test_shallow_sibling_is_ignored_for_history(tmp_path, monkeypatch):
    """A shallow sibling never seeds dates, even when its code matches installed."""
    _isolate_sibling_core(tmp_path, monkeypatch)
    origin = tmp_path / '.hidden-origin'
    origin.mkdir()
    path = 'src/shallow_tool/tool.py'
    (origin / 'src' / 'shallow_tool').mkdir(parents=True)
    _write_pyproject(origin, 'shallow-tool')
    subprocess.run(['git', 'init', '-q'], cwd=str(origin), check=True)
    _commit(origin, 'add', [('w', path, 'def a():\n    pass\n')], NOW - 10 * 86400)
    _commit(origin, 'improve', [('w', path, 'def a():\n    return 1\n')], NOW - 3 * 86400)
    shallow = tmp_path / 'shallow-sibling'
    subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{origin}', str(shallow)],
                   check=True)
    installed = tmp_path / 'installed'
    (installed / 'src' / 'shallow_tool').mkdir(parents=True)
    _write_pyproject(installed, 'shallow-tool')
    (installed / path).write_text('def a():\n    return 1\n', encoding='utf-8')
    _fake_paths({'shallow_tool.tool': installed / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'shallow_tool.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert 'changed' not in store['shallow_tool.tool']
    row = json.loads(ledger.read_text(encoding='utf-8'))['shallow_tool.tool']
    assert row['born'] is None and row['changed'] is None


def test_package_checkout_prefers_matching_hash_then_longer_history(tmp_path, monkeypatch):
    """Two checkouts for one package: matching code hash wins; ties go to longer history."""
    _isolate_sibling_core(tmp_path, monkeypatch)
    installed = tmp_path / 'installed'
    (installed / 'src' / 'pick_tool').mkdir(parents=True)
    _write_pyproject(installed, 'pick-tool')
    installed_file = installed / 'src/pick_tool/tool.py'
    installed_file.write_text('def a():\n    return 9\n', encoding='utf-8')
    wrong = tmp_path / 'old-history'
    (wrong / 'src' / 'pick_tool').mkdir(parents=True)
    _write_pyproject(wrong, 'pick-tool')
    subprocess.run(['git', 'init', '-q'], cwd=str(wrong), check=True)
    _commit(wrong, 'old add', [('w', 'src/pick_tool/tool.py', 'def a():\n    pass\n')],
            NOW - 20 * 86400)
    _commit(wrong, 'old code', [('w', 'src/pick_tool/tool.py', 'def a():\n    return 7\n')],
            NOW - 15 * 86400)
    matching = tmp_path / 'matching'
    (matching / 'src' / 'pick_tool').mkdir(parents=True)
    _write_pyproject(matching, 'pick-tool')
    subprocess.run(['git', 'init', '-q'], cwd=str(matching), check=True)
    _commit(matching, 'add', [('w', 'src/pick_tool/tool.py', 'def a():\n    pass\n')],
            NOW - 6 * 86400)
    _commit(matching, 'match', [('w', 'src/pick_tool/tool.py',
                                 'def a():\n    return 9\n')], NOW - 2 * 86400)
    _fake_paths({'pick_tool.tool': installed_file}, monkeypatch)
    store = {'pick_tool.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    assert store['pick_tool.tool']['changed']['kind'] == 'new' \
        and store['pick_tool.tool']['changed']['at'] == int(NOW - 6 * 86400)
    longer = tmp_path / 'longer'
    (longer / 'src' / 'pick_tool').mkdir(parents=True)
    _write_pyproject(longer, 'pick-tool')
    subprocess.run(['git', 'init', '-q'], cwd=str(longer), check=True)
    _commit(longer, 'add', [('w', 'src/pick_tool/tool.py', 'def a():\n    pass\n')],
            NOW - 12 * 86400)
    _commit(longer, 'first code', [('w', 'src/pick_tool/tool.py',
                                    'def a():\n    return 3\n')], NOW - 8 * 86400)
    _commit(longer, 'match', [('w', 'src/pick_tool/tool.py',
                               'def a():\n    return 9\n')], NOW - 4 * 86400)
    store = {'pick_tool.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates2.json')
    # both matching and longer have the installed hash; the older born (longer history) wins
    assert store['pick_tool.tool']['changed']['kind'] == 'improved' \
        and store['pick_tool.tool']['changed']['at'] == int(NOW - 4 * 86400)


def test_null_ledger_row_is_refilled_only_after_a_day(tmp_path, monkeypatch):
    """A null row is retried at most daily; once history appears, the same hash gets dates."""
    file = tmp_path / 'plain' / 'pkg' / 'tool.py'
    file.parent.mkdir(parents=True)
    file.write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.plain': file}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert 'changed' not in store['pkg.plain']
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.plain']
    assert row['born'] is None and row['changed'] is None
    plain = tmp_path / 'plain'
    subprocess.run(['git', 'init', '-q'], cwd=str(plain), check=True)
    born = NOW - 2 * 86400
    _commit(plain, 'add', [('w', 'pkg/tool.py', 'def a():\n    pass\n')], born)
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW + 3600, ledger_path=ledger)
    assert 'changed' not in store['pkg.plain']
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW + 86401, ledger_path=ledger)
    assert store['pkg.plain']['changed']['kind'] == 'new' \
        and store['pkg.plain']['changed']['at'] == int(born)
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.plain']
    assert row['born'] == int(born) and row['changed'] is None and 'looked' not in row


def test_installed_layout_finds_core_universal_and_plugin_from_full_checkouts(tmp_path, monkeypatch):
    """A wheel install without git (fake site-packages) matches the directory marketplace's
    sibling core checkout and its package subfolder by pyproject name; Repo and the window
    fields (added/commits/last/git/cids) come from those full checkouts, not the install copy."""
    root = tmp_path / 'layout'
    core = root / 'core-repo'
    (core / 'src' / 'clacoto' / 'tool_').mkdir(parents=True)
    _write_pyproject(core, 'clacoto')
    sub = core / 'clacoto-tools'
    (sub / 'clacoto_tools' / 'config_').mkdir(parents=True)
    _write_pyproject(sub, 'clacoto-tools')
    market = root / 'addon-repo'
    (market / 'src' / 'demo_dashboard').mkdir(parents=True)
    _write_pyproject(market, 'demo-dashboard')
    subprocess.run(['git', 'init', '-q'], cwd=str(core), check=True)
    _commit(core, 'add core', [('w', 'src/clacoto/tool_/tool_stats.py',
                                'def a():\n    pass\n')], NOW - 30 * 86400)
    _commit(core, 'add universal', [('w', 'clacoto-tools/clacoto_tools/config_/config_root.py',
                                     'def b():\n    pass\n')], NOW - 5 * 86400)
    _commit(core, 'improve core and universal', [
        ('w', 'src/clacoto/tool_/tool_stats.py', 'def a():\n    return 1\n'),
        ('w', 'clacoto-tools/clacoto_tools/config_/config_root.py',
         'def b():\n    return 1\n')], NOW - 2 * 86400)
    subprocess.run(['git', 'init', '-q'], cwd=str(market), check=True)
    _commit(market, 'add dashboard', [('w', 'src/demo_dashboard/dash.py',
                                        'def c():\n    pass\n')], NOW - 4 * 86400)
    _commit(market, 'improve dashboard', [('w', 'src/demo_dashboard/dash.py',
                                           'def c():\n    return 1\n')], NOW - 2 * 86400)
    site = root / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    core_installed = site / 'clacoto' / 'tool_' / 'tool_stats.py'
    universal_installed = site / 'clacoto_tools' / 'config_' / 'config_root.py'
    plugin_installed = site / 'demo_dashboard' / 'dash.py'
    for file in (core_installed, universal_installed, plugin_installed):
        file.parent.mkdir(parents=True, exist_ok=True)
    core_installed.write_text('def a():\n    return 1\n', encoding='utf-8')
    universal_installed.write_text('def b():\n    return 1\n', encoding='utf-8')
    plugin_installed.write_text('def c():\n    return 1\n', encoding='utf-8')
    claude = root / 'claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'plugins' / 'known_marketplaces.json').write_text(json.dumps({
        'addon': {'source': {'source': 'directory', 'path': str(market)},
                      'installLocation': str(market)}}), encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda *args, **kwargs: '')
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots', lambda: [])
    monkeypatch.setattr('clacoto.project.project_registry.project_registry_list', lambda: [])
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout',
                        lambda path=None: None)
    _fake_paths({'clacoto.tool_.tool_stats': core_installed,
                 'clacoto_tools.config_.config_root': universal_installed,
                 'demo_dashboard.dash': plugin_installed}, monkeypatch)
    store = {'clacoto.tool_.tool_stats': {'origin': 'layer'},
             'clacoto_tools.config_.config_root': {'origin': 'layer'},
             'demo_dashboard.dash': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    core_meta = store['clacoto.tool_.tool_stats']
    universal_meta = store['clacoto_tools.config_.config_root']
    plugin_meta = store['demo_dashboard.dash']
    assert core_meta['git'] is True and core_meta['repo'] == core.name
    assert 'added' not in core_meta and core_meta['commits'] == [int(NOW - 2 * 86400)]
    assert core_meta['last'] == int(NOW - 2 * 86400) and core_meta['cids']
    assert core_meta['changed']['kind'] == 'improved' \
        and core_meta['changed']['at'] == int(NOW - 2 * 86400)
    assert universal_meta['git'] is True and universal_meta['repo'] == core.name
    assert universal_meta['added'] == int(NOW - 5 * 86400)
    assert sorted(universal_meta['commits']) == [int(NOW - 5 * 86400), int(NOW - 2 * 86400)]
    assert universal_meta['last'] == int(NOW - 2 * 86400) and universal_meta['cids']
    assert universal_meta['changed']['kind'] == 'new' \
        and universal_meta['changed']['at'] == int(NOW - 5 * 86400)
    assert plugin_meta['git'] is True and plugin_meta['repo'] == market.name
    assert plugin_meta['added'] == int(NOW - 4 * 86400)
    assert sorted(plugin_meta['commits']) == [int(NOW - 4 * 86400), int(NOW - 2 * 86400)]
    assert plugin_meta['last'] == int(NOW - 2 * 86400) and plugin_meta['cids']
    assert plugin_meta['changed']['kind'] == 'new' \
        and plugin_meta['changed']['at'] == int(NOW - 4 * 86400)


def test_roster_only_installed_copy_needs_its_own_git_to_join_the_list(tmp_path, monkeypatch):
    """A never-run module in a git-less install copy does not join the item map just because a
    matched full checkout has window events for it: window fields enrich listed (run) rows only,
    a date never adds a row. The full checkout is still found by package name for run rows."""
    root = tmp_path / 'layout'
    core = root / 'core-repo'
    (core / 'src' / 'clacoto' / 'tool_').mkdir(parents=True)
    _write_pyproject(core, 'clacoto')
    subprocess.run(['git', 'init', '-q'], cwd=str(core), check=True)
    _commit(core, 'add unused', [('w', 'src/clacoto/tool_/unused.py',
                                  'def a():\n    pass\n')], NOW - 9 * 86400)
    market = root / 'addon-repo'
    market.mkdir()
    subprocess.run(['git', 'init', '-q'], cwd=str(market), check=True)
    (market / 'marker.txt').write_text('x\n', encoding='utf-8')
    _commit(market, 'init market', [('w', 'marker.txt', 'x\n')], NOW - 10 * 86400)
    site = root / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    installed = site / 'clacoto' / 'tool_' / 'unused.py'
    installed.parent.mkdir(parents=True)
    installed.write_text('def a():\n    pass\n', encoding='utf-8')
    claude = root / 'claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'plugins' / 'known_marketplaces.json').write_text(json.dumps({
        'addon': {'source': {'source': 'directory', 'path': str(market)}}}), encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda *args, **kwargs: '')
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots', lambda: [])
    monkeypatch.setattr('clacoto.project.project_registry.project_registry_list', lambda: [])
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout',
                        lambda path=None: None)
    store = {}
    tool_stats_changes_collect(store, SINCE, NOW,
                               roster=[('clacoto.tool_.unused', installed, 'layer')],
                               ledger_path=tmp_path / 'dates.json')
    assert 'clacoto.tool_.unused' not in store


def test_a_new_tool_is_listed_before_its_first_run_and_stays(tmp_path):
    """An installed copy has no git: the ledger's birth lists the tool, and it stays afterwards."""
    file = tmp_path / 'site' / 'pkg_' / 'tool_x.py'
    file.parent.mkdir(parents=True)
    file.write_text('def tool_x():\n    pass\n', encoding='utf-8')
    ledger = tmp_path / 'dates.json'
    ledger.write_text('{}', encoding='utf-8')
    roster = [('pkg_.tool_x', file, 'layer')]
    for now in (NOW, NOW + 30 * 86400):
        store = {}
        tool_stats_changes_collect(store, SINCE, now, roster=roster, ledger_path=ledger)
        row = store['pkg_.tool_x']
        assert row['never_run'] is True and row['origin'] == 'layer'
        assert (row['changed']['kind'], row['changed']['at']) == ('new', int(NOW))


def test_an_inner_module_of_the_core_is_not_listed_before_it_runs(tmp_path):
    """The parts of the core are not tools: a new one gets no row until the journal sees it run."""
    import clacoto.tool_.tool_stats_changes as changes_mod
    from pathlib import Path
    ledger = tmp_path / 'dates.json'
    ledger.write_text(json.dumps({'tool_.tool_stats_changes': {
        'hash': 'x', 'born': int(NOW), 'changed': None, 'notes': [], 'rule': 5}}), encoding='utf-8')
    rows = changes_mod._changes_ledger_read(ledger)
    file = Path(changes_mod.__file__)
    assert changes_mod._changes_mark_listed(rows, [('tool_.tool_stats_changes', file, 'layer')],
                                            int(NOW)) is False
    assert 'listed' not in rows['tool_.tool_stats_changes']


def test_a_folder_met_for_the_first_time_gives_no_new_tools(tmp_path):
    """Many unknown tools at once are an update of the ledger; one more later is a new tool."""
    folder = tmp_path / 'site' / 'pkg_'
    folder.mkdir(parents=True)
    ledger = tmp_path / 'dates.json'
    ledger.write_text('{}', encoding='utf-8')
    roster = []
    for number in range(12):
        file = folder / f'tool_{number}.py'
        file.write_text(f'def tool_{number}():\n    return {number}\n', encoding='utf-8')
        roster.append((f'pkg_.tool_{number}', file, 'layer'))
    store = {}
    tool_stats_changes_collect(store, SINCE, NOW, roster=roster[:11], ledger_path=ledger)
    assert store == {}
    tool_stats_changes_collect(store, SINCE, NOW, roster=roster, ledger_path=ledger)
    assert list(store) == ['pkg_.tool_11']


def test_a_tool_is_new_for_seven_days_whatever_changed(tmp_path, monkeypatch):
    """A change on the third day keeps `new`; after the seven days it reads `improved`."""
    repo = _repo(tmp_path)
    _commit(repo, 'born', [('w', 'src/pkg/one.py', 'def one():\n    pass\n')], NOW - 5 * 86400)
    _commit(repo, 'better', [('w', 'src/pkg/one.py', 'def one():\n    return 1\n')],
            NOW - 2 * 86400)
    _fake_paths({'pkg.one': repo / 'src/pkg/one.py'}, monkeypatch)
    seen = {}
    for days in (0, 1, 2):
        store = {'pkg.one': {'origin': 'layer'}}
        tool_stats_changes_collect(store, SINCE, NOW + days * 86400,
                                   ledger_path=tmp_path / 'dates.json')
        changed = store['pkg.one']['changed']
        seen[days] = (changed['kind'], changed['at'], [n['subject'] for n in changed['notes']])
    assert seen[0] == seen[1] == ('new', int(NOW - 5 * 86400), ['better', 'born'])
    assert seen[2] == ('improved', int(NOW - 2 * 86400), ['better'])


def test_shallow_clone_installed_copy_uses_the_matching_full_checkout(tmp_path, monkeypatch):
    """A tool file inside a shallow clone takes history and window fields from the full sibling."""
    root = tmp_path / 'layout'
    core = root / 'core-repo'
    (core / 'src' / 'clacoto' / 'tool_').mkdir(parents=True)
    _write_pyproject(core, 'clacoto')
    subprocess.run(['git', 'init', '-q'], cwd=str(core), check=True)
    path = 'src/clacoto/tool_/tool_stats.py'
    _commit(core, 'add', [('w', path, 'def a():\n    pass\n')], NOW - 30 * 86400)
    _commit(core, 'improve', [('w', path, 'def a():\n    return 1\n')], NOW - 2 * 86400)
    shallow = root / 'shallow-repo'
    subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{core}', str(shallow)],
                   check=True)
    market = root / 'addon-repo'
    market.mkdir()
    subprocess.run(['git', 'init', '-q'], cwd=str(market), check=True)
    (market / 'marker.txt').write_text('x\n', encoding='utf-8')
    _commit(market, 'init market', [('w', 'marker.txt', 'x\n')], NOW - 10 * 86400)
    claude = root / 'claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'plugins' / 'known_marketplaces.json').write_text(json.dumps({
        'addon': {'source': {'source': 'directory', 'path': str(market)}}}), encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda *args, **kwargs: '')
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots', lambda: [])
    monkeypatch.setattr('clacoto.project.project_registry.project_registry_list', lambda: [])
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout',
                        lambda path=None: None)
    _fake_paths({'clacoto.tool_.tool_stats': shallow / path}, monkeypatch)
    store = {'clacoto.tool_.tool_stats': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    meta = store['clacoto.tool_.tool_stats']
    assert meta['git'] is True and meta['repo'] == core.name
    assert 'added' not in meta
    assert meta['commits'] == [int(NOW - 2 * 86400)] and meta['last'] == int(NOW - 2 * 86400)
    assert meta['changed']['kind'] == 'improved' \
        and meta['changed']['at'] == int(NOW - 2 * 86400)


def test_null_ledger_row_retries_when_the_core_version_changes(tmp_path, monkeypatch):
    """A null row remembers the core release; a different release retries it immediately."""
    import clacoto.tool_.tool_stats_changes as changes_mod
    file = tmp_path / 'plain' / 'pkg' / 'tool.py'
    file.parent.mkdir(parents=True)
    file.write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.plain': file}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    monkeypatch.setattr(changes_mod, '_changes_core_version', lambda: '9.9.9')
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.plain']
    assert row['born'] is None and row['changed'] is None and row['core'] == '9.9.9'
    plain = tmp_path / 'plain'
    subprocess.run(['git', 'init', '-q'], cwd=str(plain), check=True)
    born = NOW - 2 * 86400
    _commit(plain, 'add', [('w', 'pkg/tool.py', 'def a():\n    pass\n')], born)
    monkeypatch.setattr(changes_mod, '_changes_core_version', lambda: '9.9.10')
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW + 3600, ledger_path=ledger)
    assert store['pkg.plain']['changed']['kind'] == 'new' \
        and store['pkg.plain']['changed']['at'] == int(born)
    row = json.loads(ledger.read_text(encoding='utf-8'))['pkg.plain']
    assert row['born'] == int(born) and row['changed'] is None and 'core' not in row


def test_registered_project_tool_is_unchanged_and_its_siblings_are_not_scanned(tmp_path, monkeypatch):
    """A project tool keeps its own git provenance; a sibling of a registered project is not
    a working checkout and never supplies history for an installed package."""
    root = tmp_path / 'layout'
    project = root / 'project'
    (project / '.clacoto' / 'tool_').mkdir(parents=True)
    _write_pyproject(project, 'project-pkg')
    subprocess.run(['git', 'init', '-q'], cwd=str(project), check=True)
    project_file = '.clacoto/tool_/proj_tool.py'
    _commit(project, 'add project tool', [('w', project_file, 'def p():\n    pass\n')],
            NOW - 2 * 86400)
    neighbor = root / 'neighbor'
    (neighbor / 'src' / 'neighbor_pkg').mkdir(parents=True)
    _write_pyproject(neighbor, 'neighbor-pkg')
    subprocess.run(['git', 'init', '-q'], cwd=str(neighbor), check=True)
    _commit(neighbor, 'add neighbor tool', [('w', 'src/neighbor_pkg/tool.py',
                                             'def n():\n    pass\n')], NOW - 2 * 86400)
    site = root / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    installed = site / 'neighbor_pkg' / 'tool.py'
    installed.parent.mkdir(parents=True)
    installed.write_text('def n():\n    pass\n', encoding='utf-8')
    claude = root / 'claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'plugins' / 'known_marketplaces.json').write_text('{}', encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda *args, **kwargs: '')
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots', lambda: [])
    monkeypatch.setattr('clacoto.project.project_registry.project_registry_list',
                        lambda: [{'root': str(project)}])
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout',
                        lambda path=None: None)
    _fake_paths({'proj.proj_tool': project / project_file,
                 'neighbor_pkg.tool': installed}, monkeypatch)
    store = {'proj.proj_tool': {'origin': 'project'},
             'neighbor_pkg.tool': {'origin': 'extension'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    meta = store['proj.proj_tool']
    assert meta['git'] is True and meta['repo'] == project.name
    assert meta['added'] == int(NOW - 2 * 86400)
    assert meta['commits'] == [int(NOW - 2 * 86400)]
    assert meta['changed']['kind'] == 'new' \
        and meta['changed']['at'] == int(NOW - 2 * 86400)
    other = store['neighbor_pkg.tool']
    assert 'changed' not in other and 'git' not in other


def test_installed_core_resolves_a_legacy_run_key_to_its_package_file(tmp_path, monkeypatch):
    """A journal key with the package prefix stripped (and the nested core package) still
    resolves under an installed wheel's core package, so its dates and repo can be filled."""
    import sys as _sys
    import types as _types
    import clacoto.tool_.tool_stats_changes as changes_mod
    site = tmp_path / 'venv' / 'lib' / 'python3.14' / 'site-packages'
    package = site / 'clacoto'
    legacy = package / 'clacoto' / 'clacoto_journal.py'
    legacy.parent.mkdir(parents=True)
    legacy.write_text('def a():\n    pass\n', encoding='utf-8')
    package.joinpath('__init__.py').write_text('', encoding='utf-8')
    monkeypatch.setitem(_sys.modules, 'clacoto',
                        _types.SimpleNamespace(__file__=str(package / '__init__.py')))
    assert changes_mod._changes_module_file('clacoto.clacoto_journal', '') == legacy


def test_universal_setting_children_are_candidate_roots(tmp_path, monkeypatch):
    """The direct children of a known checkout itself are candidate roots for a subfolder package."""
    root = tmp_path / 'layout'
    core = root / 'core-repo'
    (core / 'child-pkg' / 'child_tools').mkdir(parents=True)
    _write_pyproject(core / 'child-pkg', 'child-tools')
    subprocess.run(['git', 'init', '-q'], cwd=str(core), check=True)
    path = 'child-pkg/child_tools/tool.py'
    _commit(core, 'add child tool', [('w', path, 'def c():\n    pass\n')], NOW - 3 * 86400)
    _commit(core, 'improve child tool', [('w', path, 'def c():\n    return 1\n')],
            NOW - 1 * 86400)
    site = root / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    installed = site / 'child_tools' / 'tool.py'
    installed.parent.mkdir(parents=True)
    installed.write_text('def c():\n    return 1\n', encoding='utf-8')
    claude = root / 'claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'plugins' / 'known_marketplaces.json').write_text('{}', encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda *args, **kwargs: str(core))
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots', lambda: [])
    monkeypatch.setattr('clacoto.project.project_registry.project_registry_list', lambda: [])
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout',
                        lambda path=None: None)
    _fake_paths({'child_tools.tool': installed}, monkeypatch)
    store = {'child_tools.tool': {'origin': 'package'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    meta = store['child_tools.tool']
    assert meta['git'] is True and meta['repo'] == core.name
    assert meta['added'] == int(NOW - 3 * 86400)
    assert sorted(meta['commits']) == [int(NOW - 3 * 86400), int(NOW - 1 * 86400)]
    assert meta['last'] == int(NOW - 1 * 86400)
    assert meta['changed']['kind'] == 'new' \
        and meta['changed']['at'] == int(NOW - 3 * 86400)


def test_notes_name_the_code_changes_newest_first(tmp_path, monkeypatch):
    """An improved tool keeps only its code-change note, newest first; the birth and docs stay out."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 5 * 86400
    _commit(repo, 'add the tool\n\nFirst body line.', [('w', path, 'def a():\n    pass\n')],
            born)
    _commit(repo, 'improve the tool\n\nSecond body line.', [
        ('w', path, 'def a():\n    return 1\n')], improved)
    _commit(repo, 'docs only', [('w', path, '# a comment\ndef a():\n    """Doc."""\n    return 1\n')],
            NOW - 2 * 86400)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    notes = store['pkg.tool_a']['changed']['notes']
    assert len(notes) == 1
    assert notes[0]['at'] == int(improved) and notes[0]['subject'] == 'improve the tool' \
        and notes[0]['body'] == 'Second body line.'
    assert all(len(note['commit']) == 9 for note in notes)


def test_notes_drop_trailers_and_cap_the_text(tmp_path, monkeypatch):
    """Trailer lines leave the body, blank edges strip, and subject/body cap at 200/1000."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 5 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    long_subject = 'x' * 250
    long_body = 'y' * 1500
    _commit(repo, f'{long_subject}\n\n{long_body}\n\nCo-Authored-By: Someone <s@example.com>\n'
                  'Signed-off-by: Other <o@example.com>\nRemoves test: test_old', [
                  ('w', path, 'def a():\n    return 1\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    note = store['pkg.tool_a']['changed']['notes'][0]
    assert note['subject'] == 'x' * 200 and note['body'] == 'y' * 1000
    assert 'Co-Authored-By' not in note['body'] and 'Signed-off-by' not in note['body'] \
        and 'Removes test' not in note['body']


def test_notes_without_a_checkout_are_the_date_alone(tmp_path, monkeypatch):
    """An installed copy without git knows when its code changed, not the text of the commit."""
    file = tmp_path / 'plain' / 'pkg' / 'tool.py'
    file.parent.mkdir(parents=True)
    file.write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.plain': file}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.plain': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert 'changed' not in store['pkg.plain']
    assert json.loads(ledger.read_text(encoding='utf-8'))['pkg.plain']['notes'] == []
    file.write_text('def a():\n    return 1\n', encoding='utf-8')
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert store['pkg.plain']['changed'] == {'kind': 'improved', 'at': int(NOW), 'notes': [
        {'at': int(NOW), 'commit': '', 'subject': '', 'body': ''}]}


def test_old_ledger_row_gains_notes_once_then_reuses_without_git(tmp_path, monkeypatch):
    """A row of the old format (no `notes`) is computed again once; then the same hash reuses
    the notes with no history git call at all."""
    import clacoto.tool_.tool_stats_changes as changes_mod
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    born = NOW - 10 * 86400
    improved = NOW - 5 * 86400
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], born)
    _commit(repo, 'improve', [('w', path, 'def a():\n    return 1\n')], improved)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    data = json.loads(ledger.read_text(encoding='utf-8'))
    assert [note['subject'] for note in data['pkg.tool_a']['notes']] == ['improve']
    del data['pkg.tool_a']['notes']
    ledger.write_text(json.dumps(data), encoding='utf-8')
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert [note['subject'] for note in store['pkg.tool_a']['changed']['notes']] == \
        ['improve']
    assert [note['at'] for note in store['pkg.tool_a']['changed']['notes']] == \
        [int(improved)]
    history_calls = []
    from clacoto_tools.git_.git_command import git_command_ask as real_ask

    def spy(cwd, *args, **kwargs):
        if args[:1] == ('log',) and any('COMMIT' in str(one) for one in args):
            history_calls.append(tuple(args))
        return real_ask(cwd, *args, **kwargs)

    monkeypatch.setattr('clacoto_tools.git_.git_command.git_command_ask', spy)
    calls = []
    real_write = changes_mod.file_write_atomic

    def write_spy(*args, **kwargs):
        calls.append(args)
        return real_write(*args, **kwargs)

    monkeypatch.setattr(changes_mod, 'file_write_atomic', write_spy)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    assert history_calls == [] and calls == []     # notes reused: no history, no rewrite
    assert store['pkg.tool_a']['changed']['notes'][0]['subject'] == 'improve'


def test_changed_code_without_history_keeps_its_notes_until_history_is_seen(tmp_path, monkeypatch):
    """No checkout with the history: the date alone stands above the known notes, and the first
    run that sees the history replaces it with the text of the commit."""
    import clacoto.tool_.tool_stats_changes as changes_mod
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], NOW - 10 * 86400)
    _commit(repo, 'improve', [('w', path, 'def a():\n    return 1\n')], NOW - 5 * 86400)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    ledger = tmp_path / 'dates.json'

    def notes(now):
        store = {'pkg.tool_a': {'origin': 'layer'}}
        tool_stats_changes_collect(store, SINCE, now, ledger_path=ledger)
        return [(one['at'], one['subject']) for one in store['pkg.tool_a']['changed']['notes']]

    old = (int(NOW - 5 * 86400), 'improve')
    assert notes(NOW) == [old]
    _commit(repo, 'improve again', [('w', path, 'def a():\n    return 2\n')], NOW + 60)
    with monkeypatch.context() as patch:
        patch.setattr(changes_mod, '_changes_history_dates', lambda *args: {})
        assert notes(NOW + 100) == [(int(NOW + 100), ''), old]
        assert notes(NOW + 200) == [(int(NOW + 100), ''), old]     # the same code: no second date
    assert notes(NOW + 300) == [(int(NOW + 60), 'improve again'), old]


def test_a_new_tool_without_history_still_ends_with_its_creation(tmp_path, monkeypatch):
    """The birth is known, the creating commit is not: the last note is the date alone."""
    import clacoto.tool_.tool_stats_changes as changes_mod
    file = tmp_path / 'tool_a.py'
    file.write_text('def a():\n    pass\n', encoding='utf-8')
    _fake_paths({'pkg.tool_a': file}, monkeypatch)
    monkeypatch.setattr(changes_mod, '_changes_history_dates', lambda *args: {})
    ledger = tmp_path / 'dates.json'
    ledger.write_text('{}', encoding='utf-8')
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=ledger)
    changed = store['pkg.tool_a']['changed']
    assert changed['kind'] == 'new'
    assert changed['notes'] == [{'at': int(NOW), 'commit': '', 'subject': '', 'body': '',
                                 'created': True}]


def test_the_checkout_a_release_ran_from_is_a_history_root(tmp_path, monkeypatch):
    """The journal remembers where releases ran: that checkout and its neighbours are searched."""
    import clacoto.tool_.tool_stats_changes as changes_mod
    released, neighbour = tmp_path / 'work' / 'core', tmp_path / 'work' / 'plugins'
    for one in (released, neighbour):
        (one / '.git').mkdir(parents=True)
    monkeypatch.setattr('clacoto.clacoto.clacoto_journal.clacoto_journal_load',
                        lambda **kw: [{'cwd': str(released)}, {'cwd': ''}]
                        if kw.get('kind') == 'deploy.release' else [])
    roots = changes_mod._changes_candidate_roots(tmp_path / 'x.py', changes_mod._changes_context())
    assert released in roots and neighbour in roots


def test_notes_cap_at_five_newest_code_changes(tmp_path, monkeypatch):
    """Six code changes give five notes, the newest first; the creating commit stays out."""
    repo = _repo(tmp_path)
    path = 'src/pkg/tool_a.py'
    _commit(repo, 'add', [('w', path, 'def a():\n    pass\n')], NOW - 30 * 86400)
    for i in range(1, 7):
        _commit(repo, f'improve {i}', [('w', path, f'def a():\n    return {i}\n')],
                NOW - (30 - i) * 86400)
    _fake_paths({'pkg.tool_a': repo / path}, monkeypatch)
    store = {'pkg.tool_a': {'origin': 'layer'}}
    tool_stats_changes_collect(store, SINCE, NOW, ledger_path=tmp_path / 'dates.json')
    notes = store['pkg.tool_a']['changed']['notes']
    assert [note['subject'] for note in notes] == \
        ['improve 6', 'improve 5', 'improve 4', 'improve 3', 'improve 2']
    assert notes[0]['at'] == int(NOW - 24 * 86400)
    assert store['pkg.tool_a']['changed']['at'] == int(NOW - 24 * 86400)


def _isolate_sibling_core(tmp_path, monkeypatch):
    core = tmp_path / 'core'
    core.mkdir()
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_main_root',
                        lambda root=None: core)
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda *args, **kwargs: '')
    monkeypatch.setattr('clacoto.deploy_.deploy_dependent.deploy_dependent_roots',
                        lambda: [])
    monkeypatch.setattr('clacoto.project.project_registry.project_registry_list',
                        lambda: [])
    return core


def _write_pyproject(folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'pyproject.toml').write_text(
        f'[project]\nname = "{name}"\nversion = "0.1.0"\n', encoding='utf-8')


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
