"""The import-root guard: a test run in a checkout imports THAT checkout's code, never a parent's.

A card worktree lives inside the main checkout (`.claude/worktrees/<card>`). pytest finds its
rootdir by walking up from the invocation directory for a `pyproject.toml` with
`[tool.pytest.ini_options]`; if this checkout does not carry one, the walk climbs into the parent
checkout, the parent's `conftest.py` is loaded first, and the parent's `clacoto_path` wins the
`sys.modules` race — so `import clacoto` resolves to the parent's `src/`, not this checkout's. The
two checkouts look identical until a worktree-only change makes the difference visible, which is
exactly when the shadow silently tests the wrong code.

The fix is the standard pytest mechanism: keep `[tool.pytest.ini_options]` in this checkout's
`pyproject.toml` so rootdir and confcutdir stay inside it and only this checkout's conftest loads.
These three promises hold the rule so the bug class cannot return in any checkout, worktree or not:

    (a) the `clacoto` package the suite runs against is imported from THIS checkout's `src/`;
    (b) the `clacoto_tools.path` layout module comes from this checkout's own `clacoto-tools/`
        member or from the installed tools distribution — never from floors a parent carries;
    (c) pytest's rootdir is pinned to THIS checkout, the cause of the shadow when it is not.

The anchor is this file's own location, not the imported code: the collected copy decides which
checkout is "this one", so a guard anchored only on the import would be self-referential and could
not notice the import coming from a parent.
"""
from pathlib import Path

import pytest

# This file lives in `tests/`, one floor under the checkout root. The collected copy decides the
# repo under test: in a worktree that is the worktree, in the main checkout it is the main checkout.
REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_SRC = REPO_ROOT / 'src'


def test_the_imported_clacoto_is_this_checkout_own():
    """The core package under test resolves to this checkout's `src/`, not a parent checkout's."""
    import clacoto.project.project

    clacoto_file = Path(clacoto.project.project.__file__).resolve()
    assert clacoto_file.is_relative_to(REPO_SRC), (
        f'the suite imported clacoto from {clacoto_file}, not from this checkout ({REPO_SRC}). '
        'A parent checkout pytest config won the rootdir discovery: keep '
        '[tool.pytest.ini_options] in this checkout pyproject.toml so rootdir and confcutdir '
        'stay inside it and only this checkout conftest loads.')


def test_the_imported_clacoto_path_comes_from_installed_tools():
    """The layout module comes from the tools distribution, not from floors a parent carries.

    A monorepo checkout owns the member: `REPO_ROOT/clacoto-tools/` is then the honest
    source — the conftest puts it in front so the suite tests the checkout's own tools.
    Anywhere else the module must come from outside the checkout's floors: the base
    carries no tools bootstrap after the split.
    """
    import clacoto_tools.path

    path_file = Path(clacoto_tools.path.__file__).resolve()
    assert path_file.name == 'path.py'
    member = REPO_ROOT / 'clacoto-tools'
    assert path_file.is_relative_to(member) or not path_file.is_relative_to(REPO_ROOT), (
        f'the suite imported clacoto_tools.path from {path_file}, from inside the checkout\'s '
        'own floors but not its workspace member. The base carries no tools bootstrap after '
        'the split: the source is the clacoto-tools distribution or clacoto-tools/ member.')


def test_pytest_rootdir_is_this_checkout(pytestconfig):
    """pytest's rootdir is this checkout: the cause of the shadow when the walk climbs out."""
    rootpath = Path(str(pytestconfig.rootpath)).resolve()
    assert rootpath == REPO_ROOT, (
        f'pytest rootdir is {rootpath}, not this checkout ({REPO_ROOT}): the rootdir walk climbed '
        'into a parent checkout. Keep [tool.pytest.ini_options] in this checkout pyproject.toml so '
        'rootdir and confcutdir stay inside it.')