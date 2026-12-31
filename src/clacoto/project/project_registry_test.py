"""Checks for the machine registry of installed projects.

Search: project registry tests, installed check, register list, cct projects.
"""
import json
import os
import subprocess

import pytest

from clacoto.project.project_files import PROJECT_TOOLS_SCAFFOLD
from clacoto.project import project_registry as reg


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    return tmp_path / 'projects.json'


def test_required_files_are_a_subset_of_what_init_creates():
    """One list: init's scaffold creates every file the installed check demands."""
    assert reg.PROJECT_REGISTRY_REQUIRED_FILES
    assert set(reg.PROJECT_REGISTRY_REQUIRED_FILES) <= set(PROJECT_TOOLS_SCAFFOLD)


def test_is_installed_needs_git_and_the_required_files(tmp_path):
    """A git checkout with the required files is installed; missing one file — not."""
    assert reg.project_registry_is_installed(_installed(tmp_path / 'acme')) == \
        str((tmp_path / 'acme').resolve())
    partial = _installed(tmp_path / 'partial',
                         required=reg.PROJECT_REGISTRY_REQUIRED_FILES[:-1])
    assert reg.project_registry_is_installed(partial) == ''
    plain = _git_checkout(tmp_path / 'plain')
    assert reg.project_registry_is_installed(plain) == ''


def test_a_project_without_the_optional_files_of_init_is_installed(tmp_path):
    """Installed long ago, or logs and a release dropped: the search and the environments are enough."""
    root = _installed(tmp_path / 'older', required=(
        '.clacoto/tools/clacoto_/__init__.py', '.clacoto/tools/clacoto_/clacoto_find.py',
        '.clacoto/tools/clacoto_/clacoto_env.py'))
    assert reg.project_registry_is_installed(root) == str(root.resolve())


def test_linked_worktree_answers_with_its_main_checkout(tmp_path):
    """A session in a linked worktree registers the main checkout, not the card folder."""
    main = _installed(tmp_path / 'acme')
    subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-q', '-b', 'card-1',
                    str(tmp_path / 'card-1')], check=True, capture_output=True)
    assert reg.project_registry_main_root(tmp_path / 'card-1') == str(main.resolve())
    assert reg.project_registry_is_installed(tmp_path / 'card-1') == str(main.resolve())


def test_old_core_plugin_and_home_are_not_projects(tmp_path):
    """`.clacoto/core` alone, a layer/plugin checkout, a home folder — not installed."""
    legacy = _git_checkout(tmp_path / 'legacy-app')
    (legacy / '.clacoto' / 'core').mkdir(parents=True)
    assert reg.project_registry_is_installed(legacy) == ''
    plugin = _git_checkout(tmp_path / 'demo-plugin')
    (plugin / '.claude-plugin').mkdir()
    (plugin / '.claude-plugin' / 'plugin.json').write_text('{}', encoding='utf-8')
    assert reg.project_registry_is_installed(plugin) == ''
    assert reg.project_registry_is_installed(tmp_path) == ''      # a plain folder, no git
    assert reg.project_registry_is_installed(str(os.path.expanduser('~'))) == ''


def test_register_and_list_sorted_by_name(tmp_path, registry):
    """Register upserts by root; list answers sorted, with name and root."""
    _installed(tmp_path / 'zeta')
    _installed(tmp_path / 'alpha')
    assert reg.project_registry_register(tmp_path / 'zeta', now=100) == \
        str((tmp_path / 'zeta').resolve())
    reg.project_registry_register(tmp_path / 'alpha', now=200)
    rows = reg.project_registry_list()
    assert [row['name'] for row in rows] == ['alpha', 'zeta']
    assert rows[0]['root'] == str((tmp_path / 'alpha').resolve())
    assert rows[0]['registered'] == 200
    # re-registering keeps the first stamp and does not duplicate the row
    reg.project_registry_register(tmp_path / 'alpha', now=300)
    assert len(reg.project_registry_list()) == 2
    assert [row['registered'] for row in reg.project_registry_list()
            if row['name'] == 'alpha'] == [200]


def test_register_skips_uninstalled_and_writes_json_shape(tmp_path, registry):
    """The file is `{version, projects: {root: {name, registered}}}`; uninstalled — no row."""
    _git_checkout(tmp_path / 'plain')
    assert reg.project_registry_register(tmp_path / 'plain') == ''
    assert reg.project_registry_list() == []
    assert not registry.exists()
    _installed(tmp_path / 'acme')
    reg.project_registry_register(tmp_path / 'acme', now=42)
    data = json.loads(registry.read_text(encoding='utf-8'))
    assert data['version'] == reg.PROJECT_REGISTRY_VERSION
    assert data['projects'] == {str((tmp_path / 'acme').resolve()):
                                {'name': 'acme', 'registered': 42.0}}


def test_list_drops_a_deleted_folder_but_the_row_stays(tmp_path, registry):
    """Reading re-runs the installed check: gone folder — not listed, row kept."""
    _installed(tmp_path / 'gone')
    reg.project_registry_register(tmp_path / 'gone')
    (tmp_path / 'gone' / '.clacoto' / 'tools').rename(tmp_path / 'gone' / '.clacoto' / 'tools-moved')
    assert reg.project_registry_list() == []
    assert reg.project_registry_read()['projects']      # the row is still in the file


def test_two_roots_with_one_name_stay_distinguishable(tmp_path, registry):
    """Same folder name under different parents: `name (parent)` in the list."""
    _installed(tmp_path / 'work-a' / 'shop')
    _installed(tmp_path / 'work-b' / 'shop')
    reg.project_registry_register(tmp_path / 'work-a' / 'shop')
    reg.project_registry_register(tmp_path / 'work-b' / 'shop')
    rows = reg.project_registry_list()
    assert {row['name'] for row in rows} == {'shop (work-a)', 'shop (work-b)'}
    assert {row['root'] for row in rows} == {
        str((tmp_path / 'work-a' / 'shop').resolve()),
        str((tmp_path / 'work-b' / 'shop').resolve())}


def test_prepare_names_a_checkout_without_clacoto(tmp_path):
    """Prepare: a plain git checkout answers, an installed one or a folder does not."""
    assert reg.project_registry_prepare(_git_checkout(tmp_path / 'fresh')) == \
        str((tmp_path / 'fresh').resolve())
    assert reg.project_registry_prepare(_installed(tmp_path / 'acme')) == ''
    assert reg.project_registry_prepare(tmp_path) == ''


def test_cct_projects_prints_the_registry(tmp_path, registry, capsys):
    """`cct projects` prints name + root lines, sorted; empty — a hint line."""
    from clacoto.project.project_tools import project_tools_main
    _installed(tmp_path / 'beta')
    _installed(tmp_path / 'alpha')
    reg.project_registry_register(tmp_path / 'beta')
    reg.project_registry_register(tmp_path / 'alpha')
    assert project_tools_main(['--root', str(tmp_path), 'projects']) == 0
    out = capsys.readouterr().out
    assert out.index('alpha') < out.index('beta')
    assert str((tmp_path / 'alpha').resolve()) in out


def test_cct_init_registers_at_its_end(tmp_path, registry, capsys):
    """`cct init` lays the scaffold and registers the project in the machine file."""
    from clacoto.project.project_tools import project_tools_main
    root = _git_checkout(tmp_path / 'fresh-app')
    assert project_tools_main(['--root', str(root), 'init']) == 0
    rows = reg.project_registry_list()
    assert [row['name'] for row in rows] == ['fresh-app']
    assert rows[0]['root'] == str(root.resolve())


def test_cct_projects_decline_prints_one_line_and_remembers(tmp_path, registry, capsys):
    """`cct projects decline` remembers the no and prints one line."""
    from clacoto.project.project_tools import project_tools_main
    root = _git_checkout(tmp_path / 'plain')
    assert project_tools_main(['--root', str(root), 'projects', 'decline']) == 0
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1
    assert str(root.resolve()) in out
    assert reg.project_registry_is_declined(root) is True


def test_cct_projects_decline_defaults_to_the_current_folder(tmp_path, registry,
                                                              monkeypatch, capsys):
    """No folder argument means the current folder."""
    from clacoto.project.project_tools import project_tools_main
    root = _git_checkout(tmp_path / 'plain')
    monkeypatch.chdir(root)
    assert project_tools_main(['projects', 'decline']) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 1
    assert reg.project_registry_is_declined(root) is True


def test_decline_records_the_main_root_and_old_files_read(tmp_path, registry):
    """Decline stamps `asked` on the main root; a file without `declined` reads as empty."""
    root = _git_checkout(tmp_path / 'plain')
    assert reg.project_registry_decline(root, now=123) == str(root.resolve())
    data = json.loads(registry.read_text(encoding='utf-8'))
    assert data['declined'] == {str(root.resolve()): {'asked': 123.0}}
    assert reg.project_registry_is_declined(root) is True
    registry.write_text(json.dumps({'version': 1, 'projects': {}}), encoding='utf-8')
    assert reg.project_registry_read()['declined'] == {}
    assert reg.project_registry_is_declined(root) is False


def test_decline_answers_a_linked_worktree_and_ignores_non_git(tmp_path, registry):
    """A worktree of a declined repository is declined; a folder outside git writes nothing."""
    main = _git_checkout(tmp_path / 'acme')
    subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-q', '-b', 'card-1',
                    str(tmp_path / 'card-1')], check=True, capture_output=True)
    assert reg.project_registry_decline(main, now=1) == str(main.resolve())
    assert reg.project_registry_is_declined(tmp_path / 'card-1') is True
    outside = tmp_path / 'outside'
    outside.mkdir()
    assert reg.project_registry_decline(outside) == ''
    assert reg.project_registry_is_declined(outside) is False


def test_cct_init_removes_a_declined_row(tmp_path, registry):
    """`cct init` in a declined repository registers it and drops the no answer."""
    from clacoto.project.project_tools import project_tools_main
    root = _git_checkout(tmp_path / 'fresh-app')
    reg.project_registry_decline(root, now=10)
    assert reg.project_registry_is_declined(root) is True
    assert project_tools_main(['--root', str(root), 'init']) == 0
    assert reg.project_registry_is_declined(root) is False
    assert [row['name'] for row in reg.project_registry_list()] == ['fresh-app']


def test_session_start_registers_once_without_git_on_repeat(tmp_path, registry,
                                                             monkeypatch):
    """Common case: already registered — one file read, no git call, no output."""
    _installed(tmp_path / 'acme')
    reg.project_registry_register(tmp_path / 'acme')
    original = reg.project_registry_main_root
    calls = []
    monkeypatch.setattr(reg, 'project_registry_main_root',
                        lambda p: calls.append(p) or '')
    assert reg.project_registry_session_start(str(tmp_path / 'acme')) == ''
    assert calls == []                                    # no git call in the common case
    # a fresh installed project registers on first session
    _installed(tmp_path / 'beta')
    monkeypatch.setattr(reg, 'project_registry_main_root', original)
    assert reg.project_registry_session_start(str(tmp_path / 'beta')) != ''
    assert 'beta' in [row['name'] for row in reg.project_registry_list()]


def test_a_repository_the_plugin_works_in_is_shown_without_own_tools(tmp_path, registry, monkeypatch):
    """No `.clacoto/` is needed on the stats page; the list of installed projects stays as it was."""
    monkeypatch.setattr(reg, 'PROJECT_REGISTRY_SCRATCH_FOLDERS', (str(tmp_path / 'scratch'),))
    plain = _git_checkout(tmp_path / 'plain')
    _installed(tmp_path / 'acme')
    plugin = _git_checkout(tmp_path / 'demo-plugin')
    (plugin / '.claude-plugin').mkdir()
    (plugin / '.claude-plugin' / 'plugin.json').write_text('{}', encoding='utf-8')
    no = _git_checkout(tmp_path / 'no')
    reg.project_registry_decline(no)
    for one in (plain, tmp_path / 'acme', plugin, no, _git_checkout(tmp_path / 'scratch' / 'copy'), tmp_path):
        reg.project_registry_session_start(str(one))
    assert [row['name'] for row in reg.project_registry_shown()] == ['acme', 'plain']
    assert [row['name'] for row in reg.project_registry_list()] == ['acme']
    assert reg.project_registry_offer(str(plain)) == str(plain.resolve())     # still asked once
    calls = []
    monkeypatch.setattr(reg, 'project_registry_main_root', lambda p: calls.append(p) or '')
    assert reg.project_registry_session_start(str(plain)) == '' and calls == []


def test_a_used_repository_becomes_installed_after_init(tmp_path, registry, monkeypatch):
    """One row per checkout: `cct init` moves it to the installed projects."""
    monkeypatch.setattr(reg, 'PROJECT_REGISTRY_SCRATCH_FOLDERS', ())
    root = _git_checkout(tmp_path / 'fresh')
    assert reg.project_registry_use(root) == str(root.resolve())
    _installed(root)
    assert reg.project_registry_session_start(str(root)) == str(root.resolve())
    data = reg.project_registry_read()
    assert list(data['projects']) == [str(root.resolve())] and data['used'] == {}


def _git_checkout(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(path)], check=True)
    return path


def _installed(path, *, required=reg.PROJECT_REGISTRY_REQUIRED_FILES):
    """A git checkout with the files init lays out — an installed project."""
    _git_checkout(path)
    for rel in required:
        file = path / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('', encoding='utf-8')
    return path
