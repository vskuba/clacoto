"""Checks for `deploy_version`: read the declarations, bump the patch, release locally.

Search: deploy_version tests, version bump on land, local release tag, version agreement.

Every repository is a throwaway one in `tmp_path`; git identity rides in the environment,
never in `git config`. No docs-block mark is planted, so the regeneration subprocess is not
spawned (a plain repo has nothing to regenerate).
"""
import json
import os
import subprocess

import pytest

from clacoto.deploy_ import deploy_version as dv
from clacoto_tools.config_.config_root import config_root_layer_checkout


def test_read_collects_the_three_declarations(tmp_path):
    """The reader returns the pyproject, manifest and checkout-constant versions together."""
    repo = _versioned_repo(tmp_path)
    assert dv.deploy_version_read(repo) == {'pyproject': '0.1.0', 'plugin': '0.1.0',
                                            'constant': '0.1.0'}


def test_read_missing_files_declare_nothing(tmp_path):
    """A bare repo declares no version anywhere — three empty strings, never a crash."""
    repo = tmp_path / 'bare'
    repo.mkdir()
    assert dv.deploy_version_read(repo) == {'pyproject': '', 'plugin': '', 'constant': ''}


def test_bump_raises_the_patch_in_every_place(tmp_path):
    """A bump lifts the patch in all three declared places and names the changed files."""
    repo = _versioned_repo(tmp_path)
    got = dv.deploy_version_bump(repo)
    assert got['ok'], got['error']
    assert got['old'] == '0.1.0' and got['new'] == '0.1.1'
    after = dv.deploy_version_read(repo)
    assert after == {'pyproject': '0.1.1', 'plugin': '0.1.1', 'constant': '0.1.1'}
    assert set(got['files']) == {'pyproject.toml', '.claude-plugin/plugin.json',
                                 dv.DEPLOY_VERSION_CONSTANT_FILE}


def test_bump_refuses_differing_declarations(tmp_path):
    """Differing pyproject and manifest versions refuse the bump and write nothing."""
    repo = _versioned_repo(tmp_path, py='0.1.0', plugin='0.2.0')
    got = dv.deploy_version_bump(repo)
    assert not got['ok'] and 'differ' in got['error']
    assert dv.deploy_version_read(repo)['pyproject'] == '0.1.0'   # nothing was written


def test_bump_refuses_a_non_semver_version(tmp_path):
    """A version that is not full semver is bumped by hand, never guessed."""
    repo = _versioned_repo(tmp_path, py='1.0', plugin=None, constant=None)
    got = dv.deploy_version_bump(repo)
    assert not got['ok'] and 'semver' in got['error']


def test_bump_without_a_declaration_reports_nothing_to_bump(tmp_path):
    """A repo that declares no version reports nothing to bump, not a failure of the tool."""
    repo = tmp_path / 'bare'
    repo.mkdir()
    got = dv.deploy_version_bump(repo)
    assert not got['ok'] and 'no version declared' in got['error']


def test_bump_leaves_a_manifest_without_a_version_field_alone(tmp_path):
    """Bump touches only declared places: a manifest with no version field declares nothing."""
    repo = _versioned_repo(tmp_path, plugin=None)
    manifest = repo / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({'name': 'demo'}, indent=2) + '\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'manifest without version')
    got = dv.deploy_version_bump(repo)
    assert got['ok'], got['error']
    data = json.loads(manifest.read_text(encoding='utf-8'))
    assert 'version' not in data                          # nothing was declared, nothing added
    assert dv.deploy_version_read(repo)['pyproject'] == '0.1.1'
    assert '.claude-plugin/plugin.json' not in got['files']


def test_release_commits_and_tags_locally(tmp_path):
    """A release bumps, commits the bump under the given identity and tags it locally."""
    repo = _versioned_repo(tmp_path)
    got = dv.deploy_version_release(repo, identity={'name': 'Rel', 'email': 'rel@example.com'})
    assert got['ok'], got['error']
    assert not got['skipped']
    assert got['new'] == '0.1.1' and got['tag'] == 'v0.1.1'
    assert _git(repo, 'log', '-1', '--format=%s') == 'release: v0.1.1'
    assert _git(repo, 'log', '-1', '--format=%ae') == 'rel@example.com'
    assert _git(repo, 'log', '-1', '--format=%ce') == 'rel@example.com'
    assert _git(repo, 'tag', '--list') == 'v0.1.1'
    assert _git(repo, 'status', '--porcelain') == ''        # the bump is committed, tree clean


def test_release_without_a_declaration_skips(tmp_path):
    """A repo with no declared version skips the release cleanly — no commit, no tag."""
    repo = tmp_path / 'bare'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    (repo / 'a.txt').write_text('x\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    got = dv.deploy_version_release(repo)
    assert got['ok'] and got['skipped']
    assert _git(repo, 'tag', '--list') == ''


def test_tag_declared_tags_the_declared_version_on_head(tmp_path):
    """A declared version with no tag gets one on HEAD, bump or not; an existing
    tag is never moved, and a second call makes nothing new."""
    repo = _versioned_repo(tmp_path)
    got = dv.deploy_version_tag_declared(repo)
    assert got['ok'] and got['tags'] == ['v0.1.0']
    assert _git(repo, 'rev-parse', 'v0.1.0^{commit}') == _git(repo, 'rev-parse', 'HEAD')
    again = dv.deploy_version_tag_declared(repo)
    assert again['ok'] and again['tags'] == []


def test_tag_declared_tags_every_package_of_a_monorepo(tmp_path):
    """Both packages of the monorepo get their prefixed tag for the declared versions."""
    repo = _monorepo(tmp_path)
    got = dv.deploy_version_tag_declared(repo)
    assert got['ok'], got['error']
    assert sorted(got['tags']) == ['clacoto-tools-v1.0.0', 'clacoto-v0.1.0']
    for tag in got['tags']:
        assert _git(repo, 'rev-parse', f'{tag}^{{commit}}') == _git(repo, 'rev-parse', 'HEAD')


def test_release_does_not_move_an_existing_tag(tmp_path):
    """An existing tag is never moved: the commit lands, the tag step notes it."""
    repo = _versioned_repo(tmp_path)
    _git(repo, 'tag', '-a', 'v0.1.1', '-m', 'already here')
    before = _git(repo, 'rev-parse', 'v0.1.1')
    got = dv.deploy_version_release(repo)
    assert got['ok'] and got['tag'] == ''
    assert 'already exists' in got['error']
    assert _git(repo, 'rev-parse', 'v0.1.1') == before      # the tag was not moved


def test_release_twice_bumps_twice(tmp_path):
    """Two releases bump twice — each landing brings its own patch and tag."""
    repo = _versioned_repo(tmp_path)
    first = dv.deploy_version_release(repo)
    second = dv.deploy_version_release(repo)
    assert first['new'] == '0.1.1' and second['new'] == '0.1.2'
    assert set(_git(repo, 'tag', '--list').split()) == {'v0.1.1', 'v0.1.2'}


def test_cli_read_and_bump(tmp_path, capsys):
    """The CLI prints the declarations; `--bump` edits them and names the transition."""
    repo = _versioned_repo(tmp_path)
    assert dv._main([str(repo)]) == 0
    assert 'pyproject: 0.1.0' in capsys.readouterr().out
    assert dv._main([str(repo), '--bump']) == 0
    assert '0.1.0 -> 0.1.1' in capsys.readouterr().out


def test_bump_of_the_member_raises_only_its_own_patch(tmp_path):
    """A two-package repo bumps the member alone: the core keeps its version."""
    repo = _monorepo(tmp_path)
    got = dv.deploy_version_bump(repo, packages=('tools',))
    assert got['ok'], got['error']
    assert got['old'] == '1.0.0' and got['new'] == '1.0.1'
    assert got['files'] == ['clacoto-tools/pyproject.toml']
    assert dv.deploy_version_read(repo)['pyproject'] == '0.1.0'      # the core was left alone


def test_bump_of_the_member_raises_its_constant_and_the_floors_of_the_core(tmp_path):
    """The core asks for at least the member it was tested with; other lines stay as they are."""
    repo = _monorepo(tmp_path)
    new = dv.deploy_version_bump(repo, packages=('tools',))['new']
    init = repo / dv.DEPLOY_VERSION_TOOLS_INIT
    init.parent.mkdir(parents=True, exist_ok=True)
    init.write_text(f"__version__ = '{new}'\n", encoding='utf-8')
    (repo / 'requirements.txt').write_text('clacoto-tools>=1.0,<2\nhttpx>=0.28\n', encoding='utf-8')
    (repo / 'requirements-doc.txt').write_text('clacoto-tools[doc]>=1.0,<2\n', encoding='utf-8')
    manifest = repo / dv.DEPLOY_VERSION_TOOLS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({'distribution': 'clacoto-tools', 'version': new}, indent=2), encoding='utf-8')
    got = dv.deploy_version_bump(repo, packages=('tools',))
    assert got['ok'], got['error']
    assert json.loads(manifest.read_text(encoding='utf-8'))['version'] == got['new']
    assert init.read_text(encoding='utf-8') == f"__version__ = '{got['new']}'\n"
    assert (repo / 'requirements.txt').read_text(encoding='utf-8') == \
        f"clacoto-tools>={got['new']},<2\nhttpx>=0.28\n"
    assert (repo / 'requirements-doc.txt').read_text(encoding='utf-8') == \
        f"clacoto-tools[doc]>={got['new']},<2\n"


def test_this_repository_asks_for_the_member_it_carries():
    """Every floor of clacoto-tools and its `__version__` equal the member's declared version."""
    root = config_root_layer_checkout(__file__)
    if root is None or not (root / dv.DEPLOY_VERSION_TOOLS_PYPROJECT).is_file():
        pytest.skip('no monorepo checkout here')
    declared = dv._tools_declared(root)
    floors = {path.name: found[1] for path in sorted(root.glob('requirements*.txt'))
              for found in dv.DEPLOY_VERSION_TOOLS_FLOOR.findall(path.read_text(encoding='utf-8'))}
    assert floors and set(floors.values()) == {declared}, floors
    assert f"__version__ = '{declared}'" in (root / dv.DEPLOY_VERSION_TOOLS_INIT).read_text(encoding='utf-8')


def test_bump_of_an_unknown_package_refuses(tmp_path):
    """A package the repo does not know refuses the bump with its name."""
    repo = _monorepo(tmp_path)
    got = dv.deploy_version_bump(repo, packages=('side',))
    assert not got['ok'] and 'unknown package' in got['error']


def test_release_of_both_packages_tags_each_package(tmp_path):
    """A two-package landing commits one bump and tags it twice, each tag naming its package."""
    repo = _monorepo(tmp_path)
    got = dv.deploy_version_release(repo, packages=('core', 'tools'))
    assert got['ok'], got['error']
    assert set(_git(repo, 'tag', '--list').split()) == {'clacoto-v0.1.1', 'clacoto-tools-v1.0.1'}
    assert _git(repo, 'log', '-1', '--format=%s') == \
        'release: clacoto-v0.1.1, clacoto-tools-v1.0.1'
    assert got['old'] == 'core 0.1.0, tools 1.0.0'
    assert got['new'] == 'core 0.1.1, tools 1.0.1'
    assert {one['package'] for one in got['releases']} == {'core', 'tools'}


def test_release_of_the_core_of_a_monorepo_tags_with_its_prefix(tmp_path):
    """A core-only landing of a monorepo spends only the core version, prefixed like the rest."""
    repo = _monorepo(tmp_path)
    got = dv.deploy_version_release(repo, packages=('core',))
    assert got['ok'], got['error']
    assert _git(repo, 'tag', '--list') == 'clacoto-v0.1.1'
    assert dv.deploy_version_read(repo)['pyproject'] == '0.1.1'


_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


def test_places_includes_the_package_init_version(tmp_path):
    """A package `__init__.py` `__version__` is a declaration of the core package."""
    repo = _versioned_repo(tmp_path)
    spot = repo / 'src' / 'demo' / '__init__.py'
    spot.parent.mkdir(parents=True)
    spot.write_text('__version__ = "0.1.0"\n', encoding='utf-8')
    rows = [one for one in dv.deploy_version_places(repo)
            if one['file'] == 'src/demo/__init__.py']
    assert rows == [{'package': 'core', 'file': 'src/demo/__init__.py',
                     'version': '0.1.0'}]


def test_bump_raises_the_package_init_version(tmp_path):
    """A bump lifts the patch in the package `__init__.py` too."""
    repo = _versioned_repo(tmp_path)
    spot = repo / 'src' / 'demo' / '__init__.py'
    spot.parent.mkdir(parents=True)
    spot.write_text('__version__ = "0.1.0"\n', encoding='utf-8')
    got = dv.deploy_version_bump(repo)
    assert got['ok'], got['error']
    assert spot.read_text(encoding='utf-8') == '__version__ = "0.1.1"\n'
    assert 'src/demo/__init__.py' in got['files']


def test_bump_refuses_a_differing_init_version(tmp_path):
    """`__init__.py` 0.1.2 beside pyproject 0.1.0 refuses the bump, naming both."""
    repo = _versioned_repo(tmp_path)
    spot = repo / 'src' / 'demo' / '__init__.py'
    spot.parent.mkdir(parents=True)
    spot.write_text('__version__ = "0.1.2"\n', encoding='utf-8')
    got = dv.deploy_version_bump(repo)
    assert not got['ok']
    assert '0.1.2' in got['error'] and '0.1.0' in got['error']


@pytest.fixture(autouse=True)
def _identity(monkeypatch):
    """Every commit of a test carries the test identity from the environment."""
    for key, value in _IDENTITY.items():
        monkeypatch.setenv(key, value)


def _git(repo, *args):
    """A git call that must succeed — a deliberate duplicate of the deploy_ family's `_git`
    (each test file stays self-contained, `rule/code_structure.md` §3); the identity rides in the env."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _versioned_repo(tmp_path, py='0.1.0', plugin='0.1.0', constant='0.1.0'):
    """A repo declaring its version in the three places; None drops a declaration."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'master')
    if py is not None:
        (repo / 'pyproject.toml').write_text(
            f'[project]\nname = "demo"\nversion = "{py}"\n', encoding='utf-8')
    if plugin is not None:
        manifest = repo / '.claude-plugin' / 'plugin.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({'name': 'demo', 'version': plugin}, indent=2) + '\n',
                            encoding='utf-8')
    if constant is not None:
        spot = repo / dv.DEPLOY_VERSION_CONSTANT_FILE
        spot.parent.mkdir(parents=True)
        spot.write_text(f'"""Demo."""\nCLACOTO_BASE_VERSION = "{constant}"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    return repo


def _monorepo(tmp_path):
    """A two-package repo: the core declares its version, the workspace member — its own."""
    repo = _versioned_repo(tmp_path, plugin=None, constant=None)
    member = repo / 'clacoto-tools'
    member.mkdir()
    (member / 'pyproject.toml').write_text(
        '[project]\nname = "clacoto-tools"\nversion = "1.0.0"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'the member joins')
    return repo
