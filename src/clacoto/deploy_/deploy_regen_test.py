"""Tests for deploy_regen: a conflict wholly in generated docs is regenerated, anything else refuses.

The synthetic repos carry a tiny fake `src/clacoto` WITHOUT `__init__.py` files: the renderers
walk it as a tree, but it never shadows the real layer package the generator subprocess imports
(a namespace portion loses to the regular package on the fallback path). The about page is
rendered by the real `docs_blocks_regenerate`, so the conflict is the real one: both sides
changed the same glance line from their own code.
"""
import subprocess

from pathlib import Path

from clacoto.config_.config_env import config_env_page
from clacoto.deploy_.deploy_regen import deploy_regen_conflicts
from clacoto.docs_.docs_about import DOCS_ABOUT_PACKAGED, DOCS_ABOUT_PAGE
from clacoto.docs_.docs_blocks import docs_blocks_regenerate
from clacoto.git_ import git_pick as m


def test_about_glance_conflict_regenerates_and_the_pick_lands(tmp_path):
    """Both sides changed the glance counts from their own code: the pick lands with the
    merged counts, the regenerated files are named, the worktree is clean."""
    repo = _layer_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _rendered_commit(repo, 'src/clacoto/demo/extra.py', '"""Extra module."""\n', 'feature: a module')
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    _rendered_commit(repo, 'src/clacoto/demo/extra_test.py', '"""A test."""\n', 'master: a test')

    got = m.git_pick_apply(repo, sha, regen=lambda where: deploy_regen_conflicts(where))

    assert got['status'] == 'picked'
    assert got['regenerated'] == [DOCS_ABOUT_PAGE, DOCS_ABOUT_PACKAGED]
    page = (repo / DOCS_ABOUT_PAGE).read_text(encoding='utf-8')
    assert '<b>3</b><span>modules</span>' in page      # both sides' files are in the merged tree
    assert '<b>1</b><span>tests</span>' in page
    assert (repo / DOCS_ABOUT_PACKAGED).read_bytes() == (repo / DOCS_ABOUT_PAGE).read_bytes()
    assert _git(repo, 'status', '--porcelain') == ''
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''


def test_conflict_outside_a_registered_block_refuses(tmp_path):
    """A hand-written prose line of the about page conflicted: None, the markers stay."""
    repo = _layer_repo(tmp_path)
    _prose_commit(repo, 'base prose\n', 'base: prose')
    _git(repo, 'checkout', '-qb', 'feature')
    _prose_commit(repo, 'feature prose\n', 'feature: prose')
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    _prose_commit(repo, 'master prose\n', 'master: prose')
    _git(repo, 'cherry-pick', sha, check=False)

    assert deploy_regen_conflicts(repo) is None
    assert '<<<<<<<' in (repo / DOCS_ABOUT_PAGE).read_text(encoding='utf-8')
    m.git_pick_abort(repo)


def test_code_conflict_refuses(tmp_path):
    """A real code conflict is not a regeneration job: None, nothing written."""
    repo = _layer_repo(tmp_path)
    sha = _plain_branch(repo, 'src/clacoto/demo/mod.py', '"""Feature side."""\n', 'feature: edit')
    _commit(repo, 'src/clacoto/demo/mod.py', '"""Master side."""\n', 'master: edit')
    _git(repo, 'cherry-pick', sha, check=False)

    assert deploy_regen_conflicts(repo) is None
    assert '<<<<<<<' in (repo / 'src/clacoto/demo/mod.py').read_text(encoding='utf-8')
    m.git_pick_abort(repo)


def test_generated_and_code_conflict_together_refuse(tmp_path):
    """One generated conflict plus one code conflict in the same pick: the whole attempt refuses."""
    repo = _layer_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    (repo / 'src/clacoto/demo/mod.py').write_text('"""Feature side."""\n', encoding='utf-8')
    _rendered_commit(repo, 'src/clacoto/demo/extra.py', '"""Extra module."""\n', 'feature: both')
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    (repo / 'src/clacoto/demo/mod.py').write_text('"""Master side."""\n', encoding='utf-8')
    _rendered_commit(repo, 'src/clacoto/demo/extra_test.py', '"""A test."""\n', 'master: both')
    _git(repo, 'cherry-pick', sha, check=False)

    assert deploy_regen_conflicts(repo) is None
    assert '<<<<<<<' in (repo / DOCS_ABOUT_PAGE).read_text(encoding='utf-8')
    assert '<<<<<<<' in (repo / 'src/clacoto/demo/mod.py').read_text(encoding='utf-8')
    m.git_pick_abort(repo)


def test_env_registry_page_conflict_regenerates(tmp_path):
    """Both sides edited the generated env page: it is rendered over from the registry."""
    repo = _repo(tmp_path)
    page = repo / 'docs' / 'env_registry.md'
    page.parent.mkdir(parents=True)
    page.write_text(config_env_page(), encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base: the env page')
    sha = _plain_branch(repo, 'docs/env_registry.md',
                        config_env_page().replace('The layer declares', 'Feature declares', 1),
                        'feature: hand edit')
    _commit(repo, 'docs/env_registry.md',
            config_env_page().replace('The layer declares', 'Master declares', 1),
            'master: hand edit')
    _git(repo, 'cherry-pick', sha, check=False)

    got = deploy_regen_conflicts(repo)

    assert got == ['docs/env_registry.md']
    assert page.read_text(encoding='utf-8') == config_env_page()
    m.git_pick_abort(repo)


def test_packaged_mirror_conflict_alone_is_synced(tmp_path):
    """Only the packaged About copy conflicted: the checkout page is the source, it is synced."""
    repo = _layer_repo(tmp_path)
    page = (repo / DOCS_ABOUT_PAGE).read_text(encoding='utf-8')
    sha = _plain_branch(repo, DOCS_ABOUT_PACKAGED, page.replace('<b>1</b>', '<b>9</b>', 1),
                        'feature: mirror edit')
    _commit(repo, DOCS_ABOUT_PACKAGED, page.replace('<b>1</b>', '<b>8</b>', 1),
            'master: mirror edit')
    _git(repo, 'cherry-pick', sha, check=False)

    got = deploy_regen_conflicts(repo)

    assert got == [DOCS_ABOUT_PACKAGED]
    assert (repo / DOCS_ABOUT_PACKAGED).read_bytes() == (repo / DOCS_ABOUT_PAGE).read_bytes()
    m.git_pick_abort(repo)


def test_no_unmerged_files_is_none(tmp_path):
    """A clean repo has nothing to regenerate."""
    repo = _layer_repo(tmp_path)
    assert deploy_regen_conflicts(repo) is None


def test_a_failed_generator_refuses(tmp_path):
    """A generator interpreter that cannot run: None, the pick keeps its conflict report."""
    repo = _layer_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _rendered_commit(repo, 'src/clacoto/demo/extra.py', '"""Extra module."""\n', 'feature: a module')
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    _rendered_commit(repo, 'src/clacoto/demo/extra_test.py', '"""A test."""\n', 'master: a test')
    _git(repo, 'cherry-pick', sha, check=False)

    assert deploy_regen_conflicts(repo, python='/nonexistent/python') is None
    m.git_pick_abort(repo)


# ————— helpers —————

def _repo(tmp_path) -> Path:
    """A bare synthetic repo on master with one base commit."""
    repo = tmp_path / 'demo'
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'file.txt', 'base\n', 'base')
    return repo


def _layer_repo(tmp_path) -> Path:
    """A synthetic repo with a fake src/clacoto tree and the real rendered docs blocks.

    No `__init__.py` under the fake package: it is a namespace portion, so the generator
    subprocess still imports the real layer from the fallback path.
    """
    repo = _repo(tmp_path)
    mod = repo / 'src' / 'clacoto' / 'demo' / 'mod.py'
    mod.parent.mkdir(parents=True)
    mod.write_text('"""A demo module."""\n', encoding='utf-8')
    docs_blocks_regenerate(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'the rendered docs')
    return repo


def _commit(repo, file, text, message) -> None:
    """Write one file and commit everything under the test identity."""
    (repo / file).write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _rendered_commit(repo, file, text, message) -> None:
    """Write one code file, regenerate the docs blocks from the new tree, commit it all."""
    (repo / file).write_text(text, encoding='utf-8')
    docs_blocks_regenerate(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _plain_branch(repo, file, text, message) -> str:
    """A commit on a side branch off master; returns its sha, the checkout back on master."""
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, file, text, message)
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    return sha


def _prose_commit(repo, line, message) -> None:
    """Replace the about page's last line with a hand-written prose line and commit."""
    page = repo / DOCS_ABOUT_PAGE
    lines = page.read_text(encoding='utf-8').splitlines(keepends=True)
    if lines and not lines[-1].startswith('<!--'):
        lines[-1] = line
    else:
        lines.append(line)
    page.write_text(''.join(lines), encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _git(cwd, *args, check=True) -> str:
    got = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                          '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                          '-C', str(cwd), *args], capture_output=True, text=True, timeout=60)
    if check:
        assert got.returncode == 0, (args, got.stderr)
    return got.stdout.strip()
