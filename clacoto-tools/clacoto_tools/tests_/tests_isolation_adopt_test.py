"""The adoption check read the way a person breaks adoption: conftests of every suspicious shape.

Search: conditional pytest_plugins finding, conftest without adoption, repo without a suite, vendored layer tests not own

The check is the only thing standing between a skipped isolation line and a green suite writing
into the real home, so every way to skip it is reproduced here as a conftest of its own: the
declaration inside a `try:` (the old "is the base installed?" probe), inside an `if:`, a
declaration naming a different plugin, a repo with tests and no conftest at all. And the shapes
that must stay silent: a plain module-level line, its tuple and augmented forms, and a repo that
is not a pytest suite — the layer's own tests vendored under the submodule dir are the layer's
suite, not this repo's adoption case.
"""
from pathlib import Path

import clacoto_tools.tests_.tests_isolation_adopt as adopt

# A repo that is a suite: one test file is enough for "the repo carries tests".
_TEST_FILE = 'def test_a_works():\n    assert 1\n'


def test_adopt_clean_on_module_level_declaration(tmp_path):
    """The canonical conftest — path plumbing plus a plain module-level line — stays silent."""
    _write_conftest(tmp_path, "import sys\n"
                              "sys.path.insert(0, 'src')\n"
                              "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n")
    assert adopt.tests_isolation_adopt_drift(tmp_path) == []


def test_adopt_clean_on_tuple_and_augmented_declaration(tmp_path):
    """`=` on a tuple and `+=` name the plugin at module level too — the form does not matter."""
    _write_conftest(tmp_path, "pytest_plugins = ()\n"
                              "pytest_plugins += ('clacoto_tools.tests_.tests_isolation',)\n")
    assert adopt.tests_isolation_adopt_drift(tmp_path) == []


def test_adopt_stop_on_declaration_inside_try(tmp_path):
    """The old probe style: inside `except` the line is skipped exactly where the base is absent."""
    _write_conftest(tmp_path, "try:\n"
                              "    from importlib.metadata import version\n"
                              "    version('clacoto')\n"
                              "except ModuleNotFoundError:\n"
                              "    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n")
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]
    assert found[0]['where'].startswith('conftest.py:')


def test_adopt_stop_on_declaration_inside_if(tmp_path):
    """A guarded `if ...: pytest_plugins = ...` is conditional adoption — the same silent hole."""
    _write_conftest(tmp_path, "from pathlib import Path\n"
                              "if Path('.clacoto/core').is_dir():\n"
                              "    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n")
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]


def test_adopt_stop_on_conftest_without_the_plugin(tmp_path):
    """A conftest that loads other plugins but never names the isolation — the suite runs on the real home."""
    _write_conftest(tmp_path, "pytest_plugins = ['some_project_fixtures']\n")
    _write_test(tmp_path)
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]
    assert found[0]['where'] == 'conftest.py'


def test_adopt_stop_on_tests_without_a_conftest(tmp_path):
    """Test files with no root conftest at all — nothing adopts the isolation."""
    _write_test(tmp_path)
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]


def test_adopt_stop_on_unreadable_conftest(tmp_path):
    """A conftest the AST cannot parse cannot be trusted to adopt anything either."""
    _write_conftest(tmp_path, "def broken(:\n")
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]


def test_adopt_note_on_repo_without_tests(tmp_path):
    """No conftest, no test files — there is no pytest suite here; the check says so, it does not stop."""
    (tmp_path / 'README.md').write_text('# Library without tests\n', encoding='utf-8')
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == ['']


def test_adopt_note_on_conftest_without_tests(tmp_path):
    """A conftest anchor with no test files anywhere — adoption is a note, not a stopped deploy."""
    _write_conftest(tmp_path, "# rootdir anchor\n")
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == ['']


def test_adopt_vendored_layer_tests_are_not_own_tests(tmp_path):
    """The layer checkout vendored into the project is the layer's own suite — it makes no repo a suite."""
    vendored = tmp_path / adopt.Path(adopt.CLACOTO_DIR).name / 'src'
    vendored.mkdir(parents=True)
    (vendored / 'x_test.py').write_text(_TEST_FILE, encoding='utf-8')
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == ['']


def test_adopt_findings_name_the_fix_line(tmp_path):
    """Every stop row carries the exact line that fixes it — the remedy is readable from the report."""
    _write_conftest(tmp_path, "pytest_plugins = ['other_plugin']\n")
    _write_test(tmp_path)
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert found and all(one['level'] and repr(adopt.TESTS_ISOLATION_ADOPT_PLUGIN) in one['what']
                         for one in found)
    assert found[0]['check'] == adopt.TESTS_ISOLATION_ADOPT_CHECK


def test_adopt_clean_on_tools_conftest_spelling(tmp_path):
    """The `clacoto_tools` spelling of the plugin module is the same adoption as the core one."""
    _write_conftest(tmp_path, "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n")
    assert adopt.tests_isolation_adopt_drift(tmp_path) == []


def test_adopt_clean_on_pyproject_pytest11_entry_point(tmp_path):
    """A `[project.entry-points.pytest11]` entry naming an isolation module adopts without conftest."""
    for spelling in ('clacoto.tests_.tests_isolation', 'clacoto_tools.tests_.tests_isolation'):
        repo = tmp_path / spelling.split('.', 1)[0]
        repo.mkdir()
        (repo / 'pyproject.toml').write_text(
            '[project]\nname = "notes-app"\n'
            '[project.entry-points.pytest11]\n'
            f'"{spelling}" = "{spelling}"\n', encoding='utf-8')
        _write_test(repo)
        assert adopt.tests_isolation_adopt_drift(repo) == [], spelling


def test_adopt_clean_on_pytest_ini_addopts(tmp_path):
    """`-p <isolation module>` in `pytest.ini` addopts loads the plugin through pytest itself."""
    (tmp_path / 'pytest.ini').write_text(
        '[pytest]\naddopts = -q -p clacoto_tools.tests_.tests_isolation\n', encoding='utf-8')
    _write_test(tmp_path)
    assert adopt.tests_isolation_adopt_drift(tmp_path) == []


def test_adopt_clean_on_pyproject_addopts(tmp_path):
    """The same `-p` adoption in `[tool.pytest.ini_options]` addopts is accepted too."""
    (tmp_path / 'pyproject.toml').write_text(
        '[tool.pytest.ini_options]\n'
        'addopts = "-p clacoto_tools.tests_.tests_isolation"\n', encoding='utf-8')
    _write_test(tmp_path)
    assert adopt.tests_isolation_adopt_drift(tmp_path) == []


def test_adopt_stop_on_pyproject_entry_point_for_another_module(tmp_path):
    """A pytest11 entry naming an unrelated plugin does not adopt the isolation."""
    (tmp_path / 'pyproject.toml').write_text(
        '[project]\nname = "notes-app"\n'
        '[project.entry-points.pytest11]\n'
        '"other" = "some_other_plugin"\n', encoding='utf-8')
    _write_test(tmp_path)
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]


def test_adopt_stop_on_addopts_for_another_plugin(tmp_path):
    """`-p another_plugin` in addopts is not the isolation; the suite still runs on the real home."""
    (tmp_path / 'pytest.ini').write_text(
        '[pytest]\naddopts = -p some_other_plugin\n', encoding='utf-8')
    _write_test(tmp_path)
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]


def _write_conftest(base: Path, text: str) -> None:
    (base / 'conftest.py').write_text(text, encoding='utf-8')


def _write_test(base: Path) -> Path:
    tests = base / 'tests_'
    tests.mkdir(exist_ok=True)
    target = tests / 'a_test.py'
    target.write_text(_TEST_FILE, encoding='utf-8')
    return target


def test_adopt_stop_on_an_installed_package_without_a_declaration(tmp_path):
    """Having the plugin importable is not adoption: only what the repo itself declares counts.

    Search: installed package is not adoption, dependency on clacoto-tools without the plugin line

    The package used to declare a `pytest11` entry point, so an install switched the isolation on in
    every project of the interpreter and a repo could be green while nobody had chosen it. The entry
    point is gone; the check must read a declaration, never an install — otherwise a project that
    merely depends on the layer passes the rule it never adopted.
    """
    import clacoto_tools.tests_.tests_isolation            # noqa: F401 — reachable in this interpreter
    (tmp_path / 'pyproject.toml').write_text(
        '[project]\nname = "notes-app"\ndependencies = ["clacoto-tools>=1.0"]\n', encoding='utf-8')
    _write_test(tmp_path)
    found = adopt.tests_isolation_adopt_drift(tmp_path)
    assert [one['level'] for one in found] == [adopt.TESTS_ISOLATION_ADOPT_STOP]
    assert adopt.TESTS_ISOLATION_ADOPT_PLUGIN in found[0]['what']
