"""`config_root_test`: the single layer/project-root resolver — offline, tmp folders and local git only.

Everything the module answers without leaving the checkout: the root is computed
from the module's place, not from the working directory; the layout names come
from the shipped `layout.json` with a silent full-default fallback; an editable
install of this very checkout counts as pip. No network, docker, or reading
foreign `.env` files here: git is called only locally and only for reference
(`rev-parse`).
"""
import json
import re
import site
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.config_.config_root as cr
from clacoto_tools.git_.git_test_helpers import _git


# ————— root —————

def test_root_is_derived_from_module_place_not_from_cwd(tmp_path, monkeypatch):
    """The root comes from the module's place; a cwd without markers takes no part."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cr, 'config_root_in_pip', lambda: False)
    assert cr.config_root_project_root() == Path(cr.__file__).resolve().parents[2]


@pytest.mark.parametrize('common, expect', [
    ('', 'base'),                     # outside git — the same root
    ('.git', 'base'),                 # ordinary copy: a relative `.git`
    ('sub/.git', 'sub'),              # a relative common dir inside the checkout
], ids=['no-git', 'plain-git', 'nested-relative'])
def test_main_root_without_absolute_common_dir(tmp_path, monkeypatch, common, expect):
    """A relative or absent git common dir leaves the base root; only an absolute `.git` moves it."""
    _git_answer(monkeypatch, common)
    got = cr.config_root_main_root(root=tmp_path)
    assert got == (tmp_path / 'sub').resolve() if expect == 'sub' else tmp_path


def test_main_root_of_a_worktree_is_the_main_checkout(tmp_path, monkeypatch):
    """A worktree: `--git-common-dir` answers the main checkout's absolute `.git` — that is what we return."""
    main = tmp_path / 'main'
    _git_answer(monkeypatch, str(main / '.git'))
    assert cr.config_root_main_root(root=tmp_path / 'wt') == main


def test_main_root_ignores_common_dir_not_named_git(tmp_path, monkeypatch):
    """No `.git` at the tail — we do not guess a parent, we return base."""
    _git_answer(monkeypatch, str(tmp_path / 'gitdir'))
    assert cr.config_root_main_root(root=tmp_path) == tmp_path


def test_package_root_keeps_plugin_subfolder_and_empty_root(tmp_path, monkeypatch):
    """A plugin package in a multi-plugin repository is its own root; a root package is `''`."""
    repo = tmp_path / 'plugins'
    alpha = repo / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    _git_answer(monkeypatch, str(repo))
    place = cr.config_root_package(alpha / 'src')
    assert place['git_root'] == repo.resolve()
    assert place['package_root'] == alpha.resolve()
    assert place['subdir'] == 'alpha'
    (repo / 'pyproject.toml').write_text('[project]\nname = "plugins"\n', encoding='utf-8')
    assert cr.config_root_package(repo)['subdir'] == ''


def test_project_root_main_keeps_the_plugin_subfolder(tmp_path, monkeypatch):
    """A plugin worktree maps to the plugin package in the main checkout, not the repo root."""
    worktree = tmp_path / 'worktree'
    main = tmp_path / 'main'
    (worktree / 'alpha' / 'src').mkdir(parents=True)
    (worktree / 'alpha' / '.clacoto').mkdir()
    (worktree / '.clacoto').mkdir()
    (worktree / 'backend').mkdir()
    _git_answer(monkeypatch, str(worktree))
    monkeypatch.setattr(cr, 'config_root_main_root', lambda git_root: main)
    assert cr.config_root_project_main(worktree / 'alpha' / 'src') == (main / 'alpha').resolve()
    assert cr.config_root_project_main(worktree / 'backend') == main.resolve()


def test_package_root_keeps_clacoto_tools_as_member_but_it_is_not_a_project(tmp_path, monkeypatch):
    """Release placement keeps `clacoto-tools`; checking tools answer the core project root."""
    core = tmp_path / 'clacoto'
    (core / '.clacoto').mkdir(parents=True)
    (core / 'clacoto-tools' / 'clacoto_tools').mkdir(parents=True)
    (core / 'pyproject.toml').write_text('[project]\nname = "clacoto"\n', encoding='utf-8')
    (core / 'clacoto-tools' / 'pyproject.toml').write_text(
        '[project]\nname = "clacoto-tools"\n', encoding='utf-8')
    _git_answer(monkeypatch, str(core))
    member = cr.config_root_package(core / 'clacoto-tools' / 'clacoto_tools')
    assert member['package_root'] == (core / 'clacoto-tools').resolve()
    assert member['subdir'] == 'clacoto-tools'
    project = cr.config_root_project(core / 'clacoto-tools' / 'clacoto_tools')
    assert project['project_root'] == core.resolve()
    assert project['subdir'] == ''


def test_project_root_ignores_nested_pyproject_and_maps_a_worktree_to_main(tmp_path):
    """A real git project: nested `backend/pyproject.toml` does not steal ownership; a worktree answers main."""
    repo = _git_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _git_commit(repo)

    main = cr.config_root_project(repo / 'backend' / 'src')
    assert main['git_root'] == repo.resolve()
    assert main['project_root'] == repo.resolve()
    assert main['subdir'] == ''

    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    (worktree / 'backend' / 'src').mkdir(parents=True)
    from_worktree = cr.config_root_project(worktree / 'backend' / 'src')
    assert from_worktree['git_root'] == worktree.resolve()
    assert from_worktree['project_root'] == worktree.resolve()
    assert cr.config_root_project_main(worktree / 'backend') == repo.resolve()


def test_project_root_accepts_both_plugin_and_clacoto_markers(tmp_path):
    """Alpha and beta plugin packages are their own projects; the shared repository is only the git root."""
    plugins = _git_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.claude-plugin').mkdir()
    (alpha / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "alpha", "version": "0.1.0"}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.clacoto').mkdir()
    (beta / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _git_commit(plugins)

    assert cr.config_root_project(alpha / 'src')['project_root'] == alpha.resolve()
    assert cr.config_root_project(beta / 'src')['project_root'] == beta.resolve()
    assert cr.config_root_project(plugins / 'README.md')['project_root'] == plugins.resolve()
    assert cr.config_root_project_main(alpha / 'src') == alpha.resolve()


def test_project_root_never_counts_clacoto_above_the_git_root(tmp_path):
    """A home folder's `.clacoto/` above the repository never owns a folder inside the repository."""
    home = tmp_path / 'home'
    (home / '.clacoto').mkdir(parents=True)
    repo = home / 'repo'
    (repo / 'backend').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git_commit(repo)
    place = cr.config_root_project(repo / 'backend')
    assert place['git_root'] == repo.resolve()
    assert place['project_root'] == repo.resolve()


def test_project_root_is_none_outside_git(tmp_path, monkeypatch):
    """Outside git no project is claimed: callers restore their own git-less answer."""
    outside = tmp_path / 'outside'
    (outside / '.clacoto').mkdir(parents=True)
    monkeypatch.setattr(cr, 'config_root_git', lambda cwd, *args: '')
    place = cr.config_root_project(outside)
    assert place['git_root'] is None
    assert place['project_root'] is None
    assert cr.config_root_project_main(outside) is None


def test_root_clacoto_project_root_override_wins(tmp_path, monkeypatch):
    """An absolute `CLACOTO_PROJECT_ROOT` beats every other rule, whatever the cwd."""
    forced = tmp_path / 'forced'
    forced.mkdir()
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(forced))
    monkeypatch.chdir(tmp_path)
    assert cr.config_root_project_root() == forced


def test_root_clacoto_project_root_relative_is_ignored(tmp_path, monkeypatch):
    """A relative override is not an absolute path — the normal rule applies unchanged."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', 'relative/path')
    got = cr.config_root_project_root()
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT')
    assert got == cr.config_root_project_root()


def test_root_clacoto_root_is_not_the_project_override(tmp_path, monkeypatch):
    """`CLACOTO_ROOT` means the LAYER root (an extension plugin sets it) — it must not move the project."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    baseline = cr.config_root_project_root()
    monkeypatch.setenv('CLACOTO_ROOT', str(tmp_path / 'some-layer-checkout'))
    assert cr.config_root_project_root() == baseline


def test_root_submodule_layout_by_place(tmp_path, monkeypatch):
    """`<root>/.clacoto/core` — the root is two floors above the layer, cwd takes no part."""
    root = tmp_path / 'consumer'
    core = root / '.clacoto' / 'core'
    fake = core / 'tools' / 'dev' / 'project_' / 'project_.py'
    fake.parent.mkdir(parents=True)
    monkeypatch.setattr(cr, '__file__', str(fake))
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', core)
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(tmp_path)
    assert cr.config_root_project_root() == root


def test_root_standalone_checkout_by_place(tmp_path, monkeypatch):
    """A standalone checkout (not installed, not a submodule) — its own root, not its parent."""
    checkout = tmp_path / 'clacoto'
    fake = checkout / 'tools' / 'dev' / 'project_' / 'project_.py'
    fake.parent.mkdir(parents=True)
    fake.write_text('', encoding='utf-8')             # the marker file itself must be on disk
    monkeypatch.setattr(cr, '__file__', str(fake))
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    bare = tmp_path / 'nowhere'
    bare.mkdir()
    monkeypatch.chdir(bare)                            # a bare cwd: no marker anywhere
    assert cr.config_root_project_root() == checkout


def test_root_checkout_runs_its_own_code(tmp_path, monkeypatch):
    """The checkout runs its own code — the root is the checkout, not the folder above it."""
    checkout, fake = _fake_checkout(tmp_path)
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setattr(cr, '__file__', str(fake))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(checkout)
    assert cr.config_root_project_root() == checkout


def test_root_borrowed_layer_finds_consumer_by_cwd(tmp_path, monkeypatch):
    """`PYTHONPATH=<checkout>/src cct …` inside a project: the code is borrowed — the
    consumer found by the cwd wins, never the folder the borrowed checkout sits in."""
    checkout, fake = _fake_checkout(tmp_path)
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setattr(cr, '__file__', str(fake))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(proj)
    assert cr.config_root_project_root() == proj


def test_root_borrowed_layer_falls_back_to_the_checkout(tmp_path, monkeypatch):
    """Borrowed code, a cwd with no markers — the checkout itself, never the borrowed-from folder."""
    checkout, fake = _fake_checkout(tmp_path)
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setattr(cr, '__file__', str(fake))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    bare = tmp_path / 'nowhere'
    bare.mkdir()
    monkeypatch.chdir(bare)
    assert cr.config_root_project_root() == checkout


def test_root_pip_finds_clacoto_project_from_deep_cwd(tmp_path, monkeypatch):
    """Installed layer: the first cwd ancestor holding `.clacoto/` is the project."""
    _, _, _, proj = _fake_install(monkeypatch, tmp_path, '.clacoto')
    deep = proj / 'a' / 'b'
    deep.mkdir(parents=True)
    monkeypatch.chdir(deep)
    assert cr.config_root_project_root() == proj


def test_root_pip_falls_back_to_git(tmp_path, monkeypatch):
    """No `.clacoto/` anywhere — the first ancestor holding `.git`."""
    _, _, _, proj = _fake_install(monkeypatch, tmp_path, '.git')
    sub = proj / 'sub'
    sub.mkdir()
    monkeypatch.chdir(sub)
    assert cr.config_root_project_root() == proj


def test_root_pip_no_marker_returns_cwd(tmp_path, monkeypatch):
    """Neither marker above the cwd — the working directory itself."""
    _, _, _, proj = _fake_install(monkeypatch, tmp_path, None)
    monkeypatch.chdir(proj)
    assert cr.config_root_project_root() == proj


def test_root_pip_never_returns_a_directory_inside_site_packages(tmp_path, monkeypatch):
    """A decoy `.clacoto/` inside the distribution is skipped; an outer `.git` wins."""
    _, _, layer, _ = _fake_install(monkeypatch, tmp_path, '.clacoto')
    (layer / '.clacoto').mkdir()                       # decoy inside site-packages
    (tmp_path / '.git').mkdir()                        # real marker outside the install
    monkeypatch.chdir(layer / 'tools' / 'dev')         # cwd inside the distribution
    assert cr.config_root_project_root() == tmp_path


def test_path_in_install_detects_the_prefix(tmp_path, monkeypatch):
    """A path under the interpreter's site-packages counts as installed; a path elsewhere does not."""
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'site-packages'
    pkg = sp / 'clacoto'
    pkg.mkdir(parents=True)
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    assert cr.config_root_in_install(pkg) is True
    assert cr.config_root_in_install(tmp_path / 'elsewhere') is False


# ————— one question to git —————

def test_git_answers_from_the_real_repo():
    """A local `rev-parse` in this repository — 40 hex chars, no network."""
    assert re.fullmatch(r'[0-9a-f]{40}', cr.config_root_git(Path(cr.__file__).resolve().parents[2],
                                                            'rev-parse', 'HEAD'))


def test_git_is_silent_outside_a_repository(tmp_path):
    """Outside a repository git answers nothing — an empty string, not an exception."""
    assert cr.config_root_git(tmp_path, 'rev-parse', 'HEAD') == ''


def test_git_is_silent_when_command_fails():
    """A failing git command (a missing ref) gives an empty string, not a raised error."""
    root = Path(cr.__file__).resolve().parents[3]
    assert cr.config_root_git(root, 'rev-parse', '--verify', 'definitely-missing-ref') == ''


def test_git_is_silent_on_missing_directory():
    """No such directory — `FileNotFoundError` from `subprocess` does not escape."""
    assert cr.config_root_git('/no/such/dir-at-all', 'rev-parse', 'HEAD') == ''


# ————— floors up and the checkout root —————

def test_layer_up_src_layout_is_three_floors(tmp_path):
    """In a src checkout the module file sits three floors below the root."""
    root, file = _checkout_tree(tmp_path)
    assert cr.config_root_layer_up(file) == 3
    assert file.resolve().parents[cr.config_root_layer_up(file)] == root


def test_layer_up_wheel_is_one_floor_to_the_package(tmp_path):
    """A wheel: one floor up is the package directory itself, never `lib/pythonX`."""
    pkg, file = _wheel_tree(tmp_path)
    assert cr.config_root_layer_up(file) == 1
    assert file.resolve().parents[cr.config_root_layer_up(file)] == pkg


def test_layer_checkout_src_layout_returns_the_repo_root(tmp_path):
    """The src-layout checkout root is recovered from the module file's place."""
    root, file = _checkout_tree(tmp_path)
    assert cr.config_root_layer_checkout(file) == root


def test_layer_checkout_wheel_returns_none(tmp_path):
    """A wheel install has no checkout root — None, not a guessed parent."""
    _, file = _wheel_tree(tmp_path)
    assert cr.config_root_layer_checkout(file) is None


def test_layer_checkout_flat_legacy_marker(tmp_path):
    """The former flat layout: the root `clacoto_tools/path.py` is the checkout marker."""
    root = tmp_path / 'layer'
    file = root / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    (root / 'clacoto_tools').mkdir()
    (root / 'clacoto_tools' / 'path.py').write_text('', encoding='utf-8')
    assert cr.config_root_layer_checkout(file) == root


def test_layer_checkout_tools_legacy_marker(tmp_path):
    """The former tools layout: `tools/dev/project_/project_.py` is the checkout marker."""
    root = tmp_path / 'repo'
    file = root / 'tools' / 'dev' / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    marker = root / 'tools' / 'dev' / 'project_' / 'project_.py'
    marker.parent.mkdir(parents=True)
    marker.write_text('', encoding='utf-8')
    assert cr.config_root_layer_checkout(file) == root


def test_layer_checkout_default_is_this_checkout():
    """Without an argument the checkout root is this very layer's module directory."""
    assert cr.config_root_layer_checkout() == cr.CLACOTO_MODULES_DIR


# ————— the layout reader: names from the file, any failure gives the full default set —————

def test_missing_file_gives_defaults(monkeypatch, tmp_path):
    """No layout file at all — the full default set, silently."""
    assert _read(monkeypatch, tmp_path, None) == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


def test_values_come_from_file(monkeypatch, tmp_path):
    """A well-formed file's names are taken as written."""
    want = {'dir': '.cct', 'core': 'core', 'tools': 'tools', 'report': 'out'}
    got = _read(monkeypatch, tmp_path, json.dumps(want))
    assert got == want


def test_unknown_keys_do_not_stick(monkeypatch, tmp_path):
    """Keys outside the known set are dropped, not carried into the result."""
    raw = dict(cr.CONFIG_ROOT_LAYOUT_DEFAULTS, extra='garbage')
    got = _read(monkeypatch, tmp_path, json.dumps(raw))
    assert got == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


def test_broken_json_gives_full_defaults(monkeypatch, tmp_path):
    """Truncated JSON falls back to the whole default set, not a partial read."""
    got = _read(monkeypatch, tmp_path, '{"dir": ".cct",')     # a truncated file
    assert got == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


def test_one_bad_name_drops_whole_config(monkeypatch, tmp_path):
    """One doubtful name voids the whole file: the set comes from one version, not a mix."""
    # one doubtful name makes the whole file doubtful: the set must come from one version; valid
    # names from the same read lines must not outlive the broken ones
    raw = dict(cr.CONFIG_ROOT_LAYOUT_DEFAULTS, dir='../wretched')
    got = _read(monkeypatch, tmp_path, json.dumps(raw))
    assert got == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


def test_not_a_dict_gives_defaults(monkeypatch, tmp_path):
    """A JSON array instead of an object is not a layout — the defaults."""
    assert _read(monkeypatch, tmp_path, '[".clacoto"]') == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


def test_cache_survives_file_change(monkeypatch, tmp_path):
    """The layout is read once per process: a later file change does not alter the cached value."""
    first = _read(monkeypatch, tmp_path, json.dumps(dict(cr.CONFIG_ROOT_LAYOUT_DEFAULTS,
                                                         report='one')))
    other = tmp_path / 'other.json'
    other.write_text(json.dumps(dict(cr.CONFIG_ROOT_LAYOUT_DEFAULTS, report='two')),
                     encoding='utf-8')
    monkeypatch.setattr(cr, 'CONFIG_ROOT_LAYOUT_FILE', str(other))
    assert cr.config_root_layout() == first              # one value per process


def test_shipped_config_matches_defaults():
    """The shipped `layout.json` (next to the reader) must equal the default values:

    nothing configures the layout yet, and the whole layer lives on the reference; if the file
    drifts from the reference the test reminds that the defaults are due to change along with it.
    """
    file = Path(cr.CONFIG_ROOT_LAYOUT_FILE)
    assert json.loads(file.read_text(encoding='utf-8')) == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


@pytest.mark.parametrize('bad', ['.', '..', '', 'a/b', 'папка', 'a b', 7, None],  # cyrillic-key: a Cyrillic folder name tests the shape guard, not the alphabet
                         ids=['dot', 'double-dot', 'empty', 'separator', 'cyrillic', 'space',
                              'number', 'null'])
def test_name_guard_rejects_tricks(monkeypatch, tmp_path, bad):
    """A name of wrong shape (path tricks, empty, non-string) voids the config to defaults."""
    # a Cyrillic name is not a trick: the guard is by shape — the case is data, not code
    raw = dict(cr.CONFIG_ROOT_LAYOUT_DEFAULTS, dir=bad)
    assert _read(monkeypatch, tmp_path, json.dumps(raw)) == cr.CONFIG_ROOT_LAYOUT_DEFAULTS


@pytest.mark.parametrize('good', ['.clacoto', 'src', 'bin', 'my-dir_1', '.hidden'])
def test_name_guard_accepts_shapes(monkeypatch, tmp_path, good):
    """A plain folder name of right shape is kept as written."""
    raw = dict(cr.CONFIG_ROOT_LAYOUT_DEFAULTS, dir=good)
    got = _read(monkeypatch, tmp_path, json.dumps(raw))
    assert got['dir'] == good


# ————— an editable (PEP 660) install of this very checkout counts as pip —————

def test_editable_install_of_this_checkout_is_pip(monkeypatch):
    """An editable install pointing at this checkout counts as pip."""
    _patch_editable(monkeypatch, cr.CLACOTO_MODULES_DIR.as_uri())
    assert cr.config_root_in_pip() is True


def test_editable_install_of_another_checkout_is_not(monkeypatch, tmp_path):
    """An editable install of a different checkout is not this layer's pip install."""
    _patch_editable(monkeypatch, tmp_path.as_uri())
    assert cr.config_root_in_pip() is False


def test_no_direct_url_is_not_pip(monkeypatch):
    """No direct_url.json (a regular wheel) — not an editable install of this checkout."""
    _patch_editable(monkeypatch, None)
    assert cr.config_root_in_pip() is False


# ————— helpers —————



def _git_repo(tmp_path, name: str) -> Path:
    """A fresh real git repository under `tmp_path`."""
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, 'init', '-q')
    return repo


def _git_commit(repo) -> None:
    """Track everything in `repo` and commit it."""
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')


def _git_answer(monkeypatch, answer: str):
    monkeypatch.setattr(cr, 'config_root_git', lambda cwd, *args: answer)


def _fake_install(monkeypatch, tmp_path, marker='.clacoto'):
    """A pip-like layout: the layer inside a fake `site-packages`, a project beside it.

    The interpreter's prefix and site dirs are pointed at the fake venv so the layer
    counts as installed; `cr.__file__` and `CLACOTO_MODULES_DIR` move into it too, so
    `config_root_project_root()` resolves the layer by the fake place, not the real checkout.
    """
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'python3.12' / 'site-packages'
    layer = sp / 'clacoto'
    (layer / 'tools' / 'dev' / 'project_').mkdir(parents=True)
    proj = tmp_path / 'proj'
    if marker == '.clacoto':
        (proj / '.clacoto' / 'tools').mkdir(parents=True)
    elif marker == '.git':
        (proj / '.git').mkdir(parents=True)
    else:
        proj.mkdir(parents=True)
    monkeypatch.setattr(cr, 'CLACOTO_MODULES_DIR', layer)
    monkeypatch.setattr(cr, '__file__', str(layer / 'tools' / 'dev' / 'project_' / 'project_.py'))
    monkeypatch.setattr(sys, 'prefix', str(venv))
    monkeypatch.setattr(site, 'getsitepackages', lambda: [str(sp)])
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    return venv, sp, layer, proj


def _fake_checkout(tmp_path):
    """A fake src-layout checkout standing aside of everything: the module file inside it."""
    checkout = tmp_path / 'elsewhere' / 'checkout'
    fake = checkout / 'src' / 'clacoto' / 'config_' / 'config_root.py'
    fake.parent.mkdir(parents=True)
    fake.write_text('', encoding='utf-8')
    return checkout, fake


def _checkout_tree(tmp_path):
    """A fake src-layout checkout: the module file and the `src/clacoto` marker under the root."""
    root = tmp_path / 'repo'
    file = root / 'src' / 'clacoto' / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    return root, file


def _wheel_tree(tmp_path):
    """A fake wheel install: the package inside site-packages, no repository around it."""
    pkg = tmp_path / 'venv' / 'lib' / 'python3.12' / 'site-packages' / 'clacoto'
    file = pkg / 'tool_' / 'tool_catalog.py'
    file.parent.mkdir(parents=True)
    file.write_text('', encoding='utf-8')
    return pkg, file


def _read(monkeypatch, tmp_path, content) -> dict:
    """A scene: the config `content` (text) in place of the file, the cache reset — what the reader returns."""
    file = tmp_path / 'layout.json'
    if content is not None:
        file.write_text(content, encoding='utf-8')
    monkeypatch.setattr(cr, 'CONFIG_ROOT_LAYOUT_FILE', str(file))
    monkeypatch.setattr(cr, '_LAYOUT_CACHE', None)
    return cr.config_root_layout()


class _Dist:
    def __init__(self, url):
        self._raw = json.dumps({'url': url, 'dir_info': {'editable': True}}) if url else None

    def read_text(self, name):
        return self._raw if name == 'direct_url.json' else None


def _patch_editable(monkeypatch, url):
    import importlib.metadata as metadata
    monkeypatch.setattr(cr, 'config_root_in_install', lambda path: False)
    monkeypatch.setattr(metadata, 'distribution', lambda name: _Dist(url))


@pytest.fixture(autouse=True)
def _root_env_isolated(monkeypatch):
    """No launcher root env leaks into a resolution: both overrides start absent.

    Search: config root env isolation, CLACOTO_PATH_ROOT leak, CLACOTO_PROJECT_ROOT leak.

    The root conftest sets `CLACOTO_PATH_ROOT` at session start whenever a `src/` file
    joins the run, so a test that assumes the by-place answer must drop both overrides
    itself — otherwise the same test answers by place alone and by env with a neighbour.
    A test that names an override sets it inside its own body, on top of this clean start.
    """
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.delenv('CLACOTO_PATH_ROOT', raising=False)
