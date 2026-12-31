"""Checks for the ONE project rule of the stats report: which bucket an event, a folder or a label is.

Owner 19.12, the screenshot of the "All projects" selector: the list held `(host)`, `(sessions)`,
`(unknown)`, the plugin cache's version dirs (`0.1.10 … 0.1.8`), `bs2`, `bookstack` and several
legacy projects — every string a journal happened to carry. These tests pin the replacement: a cwd climbs to
its repository's MAIN checkout, the checkout is judged by what of the layer stands in it, and what
resolves to no project lands in one leftover bucket that the selector never offers.

Search: project bucket tests, layer plugin legacy bucket, selector offered projects, plugin version
dir is not a project, scratch folder is other.
"""
import os
import subprocess

from clacoto.clacoto.clacoto_git_test_helpers import _commit, _git, _real_repo
from clacoto.tool_.tool_stats_base import (TOOL_STATS_EXTERNAL_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                                          TOOL_STATS_LAYER_BUCKET, TOOL_STATS_OTHER_BUCKET,
                                          _tool_stats_bucket_for_label,
                                          _tool_stats_cwd_bucket, _tool_stats_event_project,
                                          _tool_stats_main_root, _tool_stats_not_a_project_name,
                                          _tool_stats_project_index, _tool_stats_projects_offered,
                                          _tool_stats_repo_name, _tool_stats_root,
                                          tool_stats_base_project_key)


def test_project_key_label_maps_buckets_and_slugifies_names():
    """The one function: shared buckets get fixed slugs, a concrete name slugifies, the label
    comes back untouched — a filter never guesses a key from a label by itself."""
    assert tool_stats_base_project_key('External / other') == ('external', 'External / other')
    assert tool_stats_base_project_key('Clacoto (layer & plugins)') == \
        ('layer', 'Clacoto (layer & plugins)')
    assert tool_stats_base_project_key('Legacy (old core)') == ('legacy', 'Legacy (old core)')
    assert tool_stats_base_project_key('Other') == ('other', 'Other')
    assert tool_stats_base_project_key('Shop Service AI') == \
        ('shop-service-ai', 'Shop Service AI')
    assert tool_stats_base_project_key('店') == ('店', '店')          # never the group `other`
    assert tool_stats_base_project_key('') == ('other', '')


def test_current_layer_checkout_is_a_project_worktree_and_subfolder_included(tmp_path, monkeypatch):
    """A checkout running the current layer is the project: its card folders and subfolders too."""
    work = _homes(tmp_path, monkeypatch)
    here = _checkout(tmp_path / 'acme', 'current')
    assert _tool_stats_cwd_bucket(here, work) == 'acme'
    (tmp_path / 'acme' / 'src').mkdir()                  # a subfolder of the checkout
    assert _tool_stats_cwd_bucket(os.path.join(here, 'src'), work) == 'acme'
    card = os.path.join(here, '.claude', 'worktrees', 'card-1')
    os.makedirs(card)
    assert _tool_stats_cwd_bucket(card, work) == 'acme'      # a card's folder is its project's work


def test_old_core_submodule_groups_into_one_legacy_bucket(tmp_path, monkeypatch):
    """A checkout carrying only the pinned old core is not first-class: it groups into one bucket."""
    work = _homes(tmp_path, monkeypatch)
    assert _tool_stats_cwd_bucket(_checkout(tmp_path / 'legacy-app', 'legacy'), work) \
        == TOOL_STATS_LEGACY_BUCKET
    assert _tool_stats_cwd_bucket(_checkout(tmp_path / 'work' / 'old-app', 'legacy'), work) \
        == TOOL_STATS_LEGACY_BUCKET
    # the move is what makes it a project again: `.clacoto/tools` beside the submodule answers itself
    moved = _checkout(tmp_path / 'shop-api', 'legacy')
    (tmp_path / 'shop-api' / '.clacoto' / 'tools').mkdir(parents=True)
    assert _tool_stats_cwd_bucket(moved, work) == 'shop-api'


def test_layer_and_plugin_checkouts_group_into_the_machinery_bucket(tmp_path, monkeypatch):
    """A plugin's own checkout is machinery — and so is its version-named install dir."""
    work = _homes(tmp_path, monkeypatch)
    plugin = _checkout(tmp_path / 'demo-dashboard', 'plugin')
    assert _tool_stats_cwd_bucket(plugin, work) == TOOL_STATS_LAYER_BUCKET
    home = tmp_path / 'claude-home' / 'plugins'
    install = home / 'cache' / 'demo-dashboard' / 'demo-dashboard' / '0.1.14'
    install.mkdir(parents=True)
    import clacoto.tool_.tool_stats_base as base
    base._tool_stats_cwd_project_cache.clear()
    monkeypatch.setattr(base, '_tool_stats_plugin_dirs', lambda: (str(home),))
    try:
        assert _tool_stats_cwd_bucket(str(install), work) == TOOL_STATS_LAYER_BUCKET
        assert _tool_stats_cwd_bucket(str(home / 'marketplaces' / 'clacoto'), work) \
            == TOOL_STATS_LAYER_BUCKET
        # the version dir is never a project — not as a folder, not as a label
        assert _tool_stats_bucket_for_label('0.1.14', work) == TOOL_STATS_OTHER_BUCKET
    finally:
        base._tool_stats_cwd_project_cache.clear()


def test_scratch_folder_and_home_answer_the_leftover_bucket(tmp_path, monkeypatch):
    """A directory that is no repository and carries no project sign is 'Other', not a project."""
    work = _homes(tmp_path, monkeypatch)
    scratch = tmp_path / 'py-modules-trial' / 'bs2'
    scratch.mkdir(parents=True)
    assert _tool_stats_cwd_bucket(str(scratch), work) == TOOL_STATS_OTHER_BUCKET
    # …and a label of a folder that is no project's name names none either
    (tmp_path / 'just-dirs').mkdir()
    assert _tool_stats_bucket_for_label('just-dirs', work) == TOOL_STATS_OTHER_BUCKET


def test_label_resolves_only_when_the_disk_confirms_it(tmp_path, monkeypatch):
    """A legacy label is a project when its checkout stands; a card id is not a project at all."""
    work = _homes(tmp_path, monkeypatch)
    here = _checkout(tmp_path / 'acme', 'current')
    (tmp_path / 'acme' / 'src').mkdir()
    _checkout(tmp_path / 'legacy-app', 'legacy')
    index = _tool_stats_project_index(work)
    assert index['legacy-app'][1] == 'legacy' and index['acme'][1] == 'current'
    assert _tool_stats_bucket_for_label('legacy-app', work) == TOOL_STATS_LEGACY_BUCKET
    assert _tool_stats_bucket_for_label('acme', work) == 'acme'
    assert _tool_stats_bucket_for_label('old-label', work) == TOOL_STATS_OTHER_BUCKET
    assert _tool_stats_bucket_for_label('shop-new4', work) == TOOL_STATS_OTHER_BUCKET
    assert _tool_stats_bucket_for_label('(sessions)', work) == TOOL_STATS_OTHER_BUCKET
    assert _tool_stats_bucket_for_label('', work) == TOOL_STATS_OTHER_BUCKET
    # a path standing in for the project resolves by the folder rule
    assert _tool_stats_bucket_for_label(os.path.join(here, 'src'), work) == 'acme'


def test_a_checkout_answers_before_an_installed_package_of_its_name(tmp_path, monkeypatch):
    """The layer's own repository keeps its name on a machine where the package is installed."""
    work = _homes(tmp_path, monkeypatch)
    import clacoto.claude_.session.claude_session_transcript as transcript
    monkeypatch.setattr(transcript, 'CLAUDE_SESSION_TRANSCRIPT_HOMES',
                        (str(tmp_path / 'site-packages' / '*'), str(tmp_path / 'repos' / '*')))
    (tmp_path / 'site-packages' / 'acme').mkdir(parents=True)
    checkout = _checkout(tmp_path / 'repos' / 'acme', 'plugin')
    assert _tool_stats_project_index(work)['acme'] == (os.path.realpath(checkout), 'machinery')
    assert _tool_stats_repo_name(checkout, 'acme', work) == 'acme'


def test_not_a_project_name_reads_the_shape():
    """A version, a parenthesised sentinel, a module address: no project folder is named like that."""
    for junk in ('0.1.14', '0.1.8', '(host)', '(sessions)', '(unknown)', 'clacoto.tool_', ''):
        assert _tool_stats_not_a_project_name(junk), junk
    for ok in ('acme', 'shop-api', 'legacy-app', 'demo-host'):
        assert not _tool_stats_not_a_project_name(ok), ok


def test_offered_projects_come_from_the_registry_not_the_labels(tmp_path, monkeypatch):
    """The selector: every connected project (quiet window included), the two buckets, nothing else.

    Folder names carry a unique prefix: the registry reads one floor of SIBLINGS, and pytest keeps
    the other tests' trees next door, so a shared name would be confirmed by a foreign checkout.
    """
    work = _homes(tmp_path, monkeypatch)
    _checkout(tmp_path / 'sel-acme', 'current')
    _checkout(tmp_path / 'sel-acme-quiet', 'current')     # installed, no event in the window
    _checkout(tmp_path / 'sel-legacy', 'legacy')
    _checkout(tmp_path / 'sel-plugin', 'plugin')
    _checkout(tmp_path / 'sel-plain')                     # a repository, no layer at all
    seen = ['sel-acme', TOOL_STATS_LEGACY_BUCKET, TOOL_STATS_LAYER_BUCKET, 'sel-plain',
            TOOL_STATS_EXTERNAL_BUCKET, 'old-label', '(host)', 'scratch-tree',
            TOOL_STATS_OTHER_BUCKET]
    offered = _tool_stats_projects_offered(work, seen)
    # the connected projects (a quiet window included); a foreign checkout speaks as the bucket
    assert {'sel-acme', 'sel-acme-quiet'} <= set(offered), offered
    assert 'sel-plain' not in offered
    # the buckets stand beside the projects; nothing the registry denies is offered
    for junk in ('old-label', '(host)', 'scratch-tree', TOOL_STATS_OTHER_BUCKET,
                 'sel-legacy', 'sel-plugin', 'sel-plain'):
        assert junk not in offered, junk
    assert TOOL_STATS_EXTERNAL_BUCKET in offered
    # the projects come first, then the machinery entry, old core, external/other
    assert offered.index(TOOL_STATS_LAYER_BUCKET) > offered.index('sel-acme')
    assert offered[-1] == TOOL_STATS_EXTERNAL_BUCKET


def test_an_empty_registry_offers_the_buckets_alone(tmp_path, monkeypatch):
    """No project is installed: the registry answers so, the folders are not scanned again.

    Search: offered projects of an empty registry, dashboard without projects.
    """
    from clacoto.project import project_registry as reg
    work = _homes(tmp_path, monkeypatch)
    registry_file = tmp_path / 'projects.json'
    registry_file.write_text('{"version": 1, "projects": {}}', encoding='utf-8')
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(registry_file))
    _checkout(tmp_path / 'none-acme', 'current')
    assert _tool_stats_projects_offered(work, ['none-acme', TOOL_STATS_LAYER_BUCKET]) == [
        TOOL_STATS_LAYER_BUCKET]


def test_offered_takes_names_from_the_registry_and_fills_it_once(tmp_path, monkeypatch):
    """A missing registry is filled from the glob scan once; then names come from the file.

    Search: offered from projects registry, fill empty registry once, quiet project offered.
    """
    from clacoto.project import project_registry as reg
    work = _homes(tmp_path, monkeypatch)
    registry_file = tmp_path / 'projects.json'
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(registry_file))
    for name in ('reg-acme', 'reg-quiet'):
        _checkout(tmp_path / name, 'current')
        for rel in reg.PROJECT_REGISTRY_REQUIRED_FILES:
            file = tmp_path / name / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('', encoding='utf-8')
    _checkout(tmp_path / 'reg-plain')                     # a repository, no layer at all
    assert not registry_file.exists()
    offered = _tool_stats_projects_offered(work, ['reg-acme', TOOL_STATS_LAYER_BUCKET])
    assert {'reg-acme', 'reg-quiet'} <= set(offered), offered   # quiet one via the registry
    assert 'reg-plain' not in offered
    assert registry_file.exists()                          # the scan filled it once
    # a second call reads the file: delete a checkout, its row stays but it drops off
    import shutil
    shutil.rmtree(tmp_path / 'reg-quiet')
    offered = _tool_stats_projects_offered(work, ['reg-acme'])
    assert 'reg-quiet' not in offered and 'reg-acme' in offered
    assert reg.project_registry_read()['projects']         # the row is still in the file


def test_repo_axis_names_the_repository_not_the_version(tmp_path, monkeypatch):
    """The Tests/Lint pages group by repository: a path inside the checkout still names it."""
    work = _homes(tmp_path, monkeypatch)
    here = _checkout(tmp_path / 'acme', 'current')
    assert _tool_stats_repo_name('', 'clacoto', work) == 'clacoto'
    assert _tool_stats_repo_name('', '0.1.14', work) == TOOL_STATS_OTHER_BUCKET
    # a folder that no longer stands names no repository: the axis is the repository, not the path
    assert _tool_stats_repo_name(os.path.join(here, 'gone', 'deeper'), '', work) == 'deeper' \
        or _tool_stats_repo_name(os.path.join(here, 'gone', 'deeper'), '', work) \
        == TOOL_STATS_OTHER_BUCKET


def test_event_project_is_the_single_entry_point(tmp_path, monkeypatch):
    """One event → one bucket: the cwd first, then the session alias, then the label, then 'Other'.

    A synthetic temp folder still answers None — the sections drop such a record, unchanged.
    """
    work = _homes(tmp_path, monkeypatch)
    here = _checkout(tmp_path / 'acme', 'current')
    _checkout(tmp_path / 'legacy-app', 'legacy')
    assert _tool_stats_event_project({'cwd': here, 'project': 'legacy-app'}, '', work) == 'acme'
    assert _tool_stats_event_project({'cwd': '', 'project': 'legacy-app'}, '', work) \
        == TOOL_STATS_LEGACY_BUCKET
    assert _tool_stats_event_project({'cwd': '', 'project': 'old-label'}, '', work) \
        == TOOL_STATS_OTHER_BUCKET
    assert _tool_stats_event_project({'cwd': '', 'session': 's1'}, '', work,
                                     {'s1': 'acme'}) == 'acme'
    assert _tool_stats_cwd_bucket('/tmp/clacoto-synthetic/x', work) is None   # dropped, as before
    aside = {'cwd': '/tmp', 'session': 's1', 'project': 'tmp'}
    assert _tool_stats_event_project(aside, '', work, {'s1': 'acme'}) == 'acme'   # a step aside
    assert _tool_stats_event_project(aside, '', work, {'s2': 'acme'}) is None

def test_gone_checkout_keeps_its_name_on_the_repository_axis_only(tmp_path, monkeypatch):
    """A record of a deleted checkout: the repository axis still names the folder it ran in.

    The PROJECT axis is stricter — a label the registry does not confirm is 'Other', never a project
    the selector offers — because the list the owner reads is a list of projects, not of paths.
    """
    work = _homes(tmp_path, monkeypatch)
    gone = os.path.join(work, 'sel-gone')                 # never created: an old record's folder
    assert _tool_stats_repo_name(gone, '', work) == 'sel-gone'
    assert _tool_stats_bucket_for_label('sel-gone', work) == TOOL_STATS_OTHER_BUCKET
    assert _tool_stats_cwd_bucket(gone, work) == ''       # no folder answer: the label decides


def test_home_folder_label_is_not_a_project(tmp_path, monkeypatch):
    """A home-directory label — the account's own name — names no
    project; the shelf goes to 'Other' on both axes, while a home that IS a checkout keeps its name.

    Search: home folder label other bucket, report stats per installation

    The journals write the folder a command stood in; a machine-wide read rooted in the home
    directory used to grow a project called after its owner. The rule denies the shelf its name on
    the project axis, on the repository axis (the suite run `repo: '<home>'`), and in the offered
    selector list — and lets a home answer for its own work once it holds a repository.
    """
    work = _homes(tmp_path, monkeypatch)
    home = tmp_path / 'devhome'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    import clacoto.tool_.tool_stats_base as base
    base._tool_stats_cwd_project_cache.clear()
    base._tool_stats_index_cache.clear()
    try:
        assert _tool_stats_bucket_for_label('devhome', work) == TOOL_STATS_OTHER_BUCKET
        assert _tool_stats_repo_name('', 'devhome', work) == TOOL_STATS_OTHER_BUCKET
        assert _tool_stats_repo_name(str(home), '', work) == TOOL_STATS_OTHER_BUCKET
        assert _tool_stats_cwd_bucket(str(home), str(home)) == TOOL_STATS_OTHER_BUCKET
        # the offered list of a read rooted in the home names no project after the home folder
        # (the machine's own connected checkouts may ride along — the home name must not)
        assert 'devhome' not in _tool_stats_projects_offered(str(home), ['devhome', 'Other'])
        # the home that IS a repository keeps answering for its work
        subprocess.run(['git', 'init', '-q', str(home)], check=True)
        base._tool_stats_cwd_project_cache.clear()
        base._tool_stats_index_cache.clear()
        assert _tool_stats_repo_name('', 'devhome', work) == 'devhome'
    finally:
        base._tool_stats_cwd_project_cache.clear()
        base._tool_stats_index_cache.clear()


def test_main_root_is_empty_outside_git(tmp_path, monkeypatch):
    """A standing folder git does not know has no main checkout: the contract stays `''`."""
    import clacoto_tools.config_.config_root as cr
    outside = tmp_path / 'outside'
    outside.mkdir()
    monkeypatch.setattr(cr, 'config_root_git', lambda cwd, *args: '')
    assert not (tmp_path / '.git').exists()
    assert _tool_stats_main_root(str(outside)) == ''


def test_main_root_and_root_follow_project_ownership_on_real_checkouts(tmp_path, monkeypatch):
    """Real git: nested pyproject never wins; project root and main checkout answer the project."""
    import clacoto.tool_.tool_stats_base as base
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    repo = _real_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _commit(repo)

    base._tool_stats_cwd_project_cache.clear()
    assert _tool_stats_main_root(str(repo / 'backend' / 'src')) == str(repo.resolve())
    monkeypatch.chdir(repo / 'backend' / 'src')
    assert _tool_stats_root() == str(repo.resolve())

    worktree = repo / '.claude' / 'worktrees' / 'card'
    (repo / '.claude' / 'worktrees').mkdir(parents=True)
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    (worktree / 'backend' / 'src').mkdir(parents=True)
    base._tool_stats_cwd_project_cache.clear()
    assert _tool_stats_main_root(str(worktree / 'backend' / 'src')) == str(repo.resolve())
    monkeypatch.chdir(worktree / 'backend' / 'src')
    assert _tool_stats_root() == str(repo.resolve())

    plain_worktree = tmp_path / 'plain-worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(plain_worktree))
    (plain_worktree / 'backend' / 'src').mkdir(parents=True)
    monkeypatch.chdir(plain_worktree / 'backend' / 'src')
    assert _tool_stats_root() == str(plain_worktree.resolve())

    plugins = _real_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.clacoto').mkdir()
    (alpha / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.claude-plugin').mkdir()
    (beta / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "beta", "version": "0.1.0"}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _commit(plugins)

    for plugin in (alpha, beta):
        base._tool_stats_cwd_project_cache.clear()
        assert _tool_stats_main_root(str(plugin / 'src')) == str(plugin.resolve())
        monkeypatch.chdir(plugin / 'src')
        assert _tool_stats_root() == str(plugin.resolve())


def test_configured_project_root_wins_over_the_working_directory(tmp_path, monkeypatch):
    """A configured project root pins the report scope; the cwd of a refresh trigger cannot move it."""
    configured = tmp_path / 'configured'
    scratch = tmp_path / 'scratch'
    configured.mkdir()
    scratch.mkdir()
    monkeypatch.chdir(scratch)
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(configured))
    assert _tool_stats_root() == os.path.realpath(configured)
    explicit = tmp_path / 'explicit'
    explicit.mkdir()
    assert _tool_stats_root(root=str(explicit)) == os.path.realpath(explicit)

def test_memory_project_roots_keep_only_checkouts_with_a_memory_store(tmp_path, monkeypatch):
    """The memory scope: a `.clacoto/memory` folder (the store's own address) is the only keep."""
    import clacoto.tool_.tool_stats_base as base

    monkeypatch.setattr(base, '_tool_stats_project_index', lambda root='': {})
    with_memory = tmp_path / 'with-memory'
    (with_memory / '.clacoto' / 'memory').mkdir(parents=True)
    clacoto_only = tmp_path / 'clacoto-only'
    (clacoto_only / '.clacoto').mkdir(parents=True)             # .clacoto/ but no memory folder
    bare = tmp_path / 'bare'
    bare.mkdir()
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(with_memory))
    roots = base._tool_stats_memory_project_roots(root=str(clacoto_only))
    assert roots == [with_memory.resolve()]
    assert base._tool_stats_memory_project_roots(root=str(bare)) == [with_memory.resolve()]


def test_a_repository_of_the_registry_speaks_under_its_own_name(tmp_path, monkeypatch):
    """A repository without `.clacoto/` is a project of the page once the plugin works in it."""
    import clacoto.tool_.tool_stats_base as base
    from clacoto.project import project_registry
    monkeypatch.setenv('CLACOTO_PROJECTS_FILE', str(tmp_path / 'projects.json'))
    monkeypatch.setattr(project_registry, 'PROJECT_REGISTRY_SCRATCH_FOLDERS', ())
    monkeypatch.setattr(base, '_tool_stats_cwd_synthetic', lambda cwd: False)
    repo = _real_repo(tmp_path, 'plainapp')
    base._tool_stats_cwd_project_cache.clear()
    assert _tool_stats_cwd_bucket(str(repo)) == TOOL_STATS_EXTERNAL_BUCKET
    project_registry.project_registry_use(repo)
    base._tool_stats_cwd_project_cache.clear()
    assert _tool_stats_cwd_bucket(str(repo)) == 'plainapp'
    assert 'plainapp' in _tool_stats_projects_offered(str(tmp_path), ['plainapp'])


def _homes(tmp_path, monkeypatch):
    """Read the registry from THIS temp tree only: the rule is machine-wide, the test is not.

    Search: isolate the project registry scan, transcript homes override for tests.

    `_tool_stats_project_index` anchors its bounded scan on the roots the stats knows and on the
    project homes the transcript reader globs; pointing the variable at the temp tree makes the
    registry exactly the folders the fixture built.
    """
    import clacoto.claude_.session.claude_session_transcript as transcript
    import clacoto.tool_.tool_stats_base as base
    base._tool_stats_index_cache.clear()
    monkeypatch.setattr(transcript, 'CLAUDE_SESSION_TRANSCRIPT_HOMES', (str(tmp_path / '*'),))
    return str(tmp_path)


def _checkout(path, layer=''):
    """A MAIN checkout on disk with the layout `layer` names: 'current' | 'legacy' | 'plugin' | ''.

    'current' is `.clacoto/tools` (the project-tools floor the layer ships today), 'legacy' is the
    pinned submodule home without it, 'plugin' adds the Claude Code manifest of an extension. A bare
    call is a repository the layer never entered.
    """
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(path)], check=True)
    if layer == 'current':
        (path / '.clacoto' / 'tools').mkdir(parents=True)
    elif layer in ('legacy', 'plugin'):
        core = path / '.clacoto' / 'core'
        core.mkdir(parents=True)
        (core / 'clacoto_path.py').write_text('# the layer\n', encoding='utf-8')
    if layer == 'plugin':
        (path / '.claude-plugin').mkdir()
        (path / '.claude-plugin' / 'plugin.json').write_text('{"name": "demo"}', encoding='utf-8')
    return str(path)
