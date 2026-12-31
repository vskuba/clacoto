"""Repository lints inside the test run: a lint is one more test, collected from `pyproject.toml`.

Search: run repository lint in the test suite, lint as a pytest item, declare test lints in pyproject,
docs lint fails the tests.
Documentation: tests_lint

A repository names its lints in `[tool.clacoto.tests] lints = ["docs"]`; the shared isolation plugin
collects each name as the test `pyproject.toml::docs`. What a lint does is not known here: the
functions come through the `lints` key of the `clacoto.tests_seam` subscribers.
"""
from pathlib import Path

import pytest

from clacoto_tools.tests_ import tests_seam

TESTS_LINT_FILE = 'pyproject.toml'
TESTS_LINT_TABLE = '[tool.clacoto.tests]'


class TestsLintError(Exception):
    """A lint that found something or could not run; the text is the whole report."""

    __test__ = False


def tests_lint_declared(root) -> list:
    """The lint names a repository switched on in its `pyproject.toml`; empty when it names none.

    Search: which lints does this repository declare, read test lints from pyproject.

    Raises:
        TestsLintError: the table is there and cannot be read — never a silent "no lints".
    """
    manifest = Path(root) / TESTS_LINT_FILE
    if not manifest.is_file():
        return []
    text = manifest.read_text(encoding='utf-8')
    if TESTS_LINT_TABLE not in text:
        return []
    try:
        import tomllib                       # noqa: PLC0415 — stdlib from 3.11
        names = tomllib.loads(text)['tool']['clacoto']['tests'].get('lints', [])
    except (ImportError, ValueError, KeyError) as err:
        raise TestsLintError(f'{manifest}: cannot read {TESTS_LINT_TABLE}: {err!r}') from err
    if not isinstance(names, list) or not all(isinstance(one, str) and one for one in names):
        raise TestsLintError(f'{manifest}: lints, expected a list of names, found {names!r}')
    return names


def tests_lint_run(root, name: str) -> None:
    """Run one declared lint over a repository; silence means it passed.

    Search: run one repository lint, fail the test on lint findings.

    Raises:
        TestsLintError: the findings one per line, or the reason the lint could not run.
    """
    lint = tests_seam.tests_seam_lints().get(name)
    if lint is None:
        raise TestsLintError(f'lint {name!r}: cannot run, no installed package provides it')
    found = [str(one) for one in lint(str(root))]
    if found:
        raise TestsLintError(f'lint {name!r}: expected 0 findings, found {len(found)}\n' + '\n'.join(found))


def tests_lint_add(config) -> None:
    """Add the repository's lints to a run's arguments, unless the run names single tests.

    Search: always run the lints with the selected tests, add pyproject to pytest arguments, run
    repository lint checks as pytest items in the shared test run.
    """
    manifest = str(Path(config.rootpath) / TESTS_LINT_FILE)
    if any('::' in one for one in config.args) or manifest in config.args:
        return
    if tests_lint_declared(config.rootpath):
        config.args.append(manifest)


def tests_lint_collect(file_path, parent):
    """The collector of `pyproject.toml` of the tested repository; None for every other file.

    Search: collect pyproject lints in pytest, pytest collect file hook for lints.
    """
    if Path(file_path) != Path(parent.config.rootpath) / TESTS_LINT_FILE:
        return None
    if not tests_lint_declared(parent.config.rootpath):
        return None
    return _TestsLintFile.from_parent(parent, path=file_path)


class _TestsLintFile(pytest.File):
    """`pyproject.toml` as a test file: one item per declared lint."""

    def collect(self):
        for name in tests_lint_declared(self.config.rootpath):
            yield _TestsLintItem.from_parent(self, name=name)


class _TestsLintItem(pytest.Item):
    """One lint as a test: its failure text is the report, without a Python traceback."""

    def runtest(self):
        tests_lint_run(self.config.rootpath, self.name)

    def repr_failure(self, excinfo, style=None):
        if isinstance(excinfo.value, TestsLintError):
            return str(excinfo.value)
        return super().repr_failure(excinfo, style)

    def reportinfo(self):
        return self.path, None, f'lint: {self.name}'
