"""
The project suite in one line: the same interpreter as the panel has, and the whole output.

Search: run project tests, pytest with project interpreter, test scope for changed modules, suite in one line
Documentation: project_test

Running the suite by hand (`cd`, `pytest -k`, the wrong `.venv`, the wrong interpreter) means
catching "ran it in the wrong place" failures: pytest without the PYTHONPATH of the shared layer
breaks on its first import, the system python does not know about the project venv. Meanwhile the
suite run is exactly `project_run_python(module='pytest', ...)`: the same interpreter that raises
the panel, the project root, PYTHONPATH carrying the shared layer.

Only what the run lacks lives here: choosing the target, the `-k`/`-m` filters, honoring the return
code. `project_run` does everything else.
"""
import argparse
import re
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_tools.path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

from clacoto_tools.config_.config_root import config_root_git, config_root_project_root
from clacoto.project.project_run import project_run_python

# The sign of a marker in a suite file: it is taken both from `pytest.mark.<name>` and from the
# module-level `pytestmark = pytest.mark.<name>` — one form. `parametrize` is not a run marker but
# a way of laying a test out: in the report about run groups it is only noise.
PROJECT_TEST_MARK = re.compile(r'pytest\.mark\.(\w+)')
PROJECT_TEST_NOT_MARK = ('parametrize',)


def project_test(target: str = 'tests/', k: str = '', marker: str = '',
                 extra: list | None = None, timeout: float = 300) -> int:
    """Run the suite (or a piece of it) and return the return code.

    Search: run the project suite, run tests with the project python, pytest target with filter.

    Args:
        target: a path or a pytest node (`tests/test_photo_search.py::test_x`).
        k: the `-k` filter (a substring of test names).
        marker: the `-m` filter (`slow`, for instance).
        extra: the other pytest arguments (`['-x', '-v']`).
        timeout: seconds; 0 — no limit.

    Returns:
        The return code of pytest (0 — everything green, 124 — a timeout).
    """
    argv = [target]
    if k:
        argv += ['-k', k]
    if marker:
        argv += ['-m', marker]
    argv += list(extra or [])
    return project_run_python(module='pytest', argv=argv, timeout=timeout)


def _project_test_scope(modules: tuple = (), root: str = '',
                       test_dirs: tuple = ()) -> list[dict]:
    """Which suites go with the changed modules: the tests that name them.

    Choosing the target was the only part of the loop that lived in docs and in memory: "touched a
    module — run its groups" was re-read every time. Here the same choice becomes a line of code:
    for a module we look for the tests that import it or substitute its names; the markers (`llm`,
    `chat`) are pulled out of the files themselves, and the role decides which of them to run by hand.

    Args:
        modules: the changed paths; empty — `git diff HEAD` is taken whole.
        root: the project root; empty — from where the module lies.
        test_dirs: where to look for tests; empty — every top directory with a test prefix
            (`tests/`, `tests_llm/`, ...) — pytest knows those, not us.

    Returns:
        list[dict]: `{module, tests, markers}` — the module, the found suite files (paths from the
        root) and the markers of those files. Empty — the edit has no tests for it.

    ⚠ A test counts as touched by the word of the name in the file — the same textual loop as in
    `code_dead`: a string substitution (`monkeypatch.setattr`) is a live test here, not noise; the
    decisions about running `llm`/`llm_live` stay with a person.
    """
    base = Path(root or config_root_project_root()).resolve()
    if not modules:
        modules = tuple(filter(None, config_root_git(base, 'diff', '--name-only',
                                                 'HEAD').splitlines()))
    if not test_dirs:
        test_dirs = tuple(sorted(p.name for p in base.iterdir()
                                 if p.is_dir() and p.name.startswith('test')))

    out = []
    for one in modules:
        # The module name is the last word of the path: `src/app/answer.py` is called in tests by
        # the word `answer` (import, setattr), and by that same word we look for them.
        token = Path(one).stem if Path(one).suffix else Path(one).name
        if token.startswith('test_'):         # the test itself changed — it is the target
            out.append({'module': one, 'tests': [one],
                        'markers': _markers(base / one)})
            continue

        word = re.compile(rf'(?<!\w){re.escape(token)}(?!\w)')
        hit = []
        for d in test_dirs:
            for p in (base / d).rglob('*.py'):
                if word.search(p.read_text(encoding='utf-8', errors='replace')):
                    hit.append(str(p.relative_to(base)).replace('\\', '/'))
        if hit:
            markers = sorted(set().union(*(_markers(base / p) for p in hit)))
            out.append({'module': one, 'tests': hit, 'markers': markers})

    return out


# ── the implementation details ──

def _markers(path: Path) -> set:
    """The run markers of a suite file: `pytest.mark.<name>` and `pytestmark`."""
    try:
        return {one for one in PROJECT_TEST_MARK.findall(
            path.read_text(encoding='utf-8', errors='replace'))
            if one not in PROJECT_TEST_NOT_MARK}
    except OSError:
        return set()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The project suite: the same interpreter as the panel has.')
    ap.add_argument('target', nargs='?', default='',
                    help='a path or a pytest node')
    ap.add_argument('--k', default='', help='the -k filter')
    ap.add_argument('--m', default='', help='the -m filter (a marker)')
    ap.add_argument('--scope', action='store_true',
                    help='do not run: show the suites for the changed modules '
                         '(empty — the whole HEAD diff)')
    ap.add_argument('extra', nargs='*', default=[], help='the other pytest arguments')
    ns = ap.parse_args()
    if ns.scope:
        found = _project_test_scope((ns.target,) + tuple(ns.extra)
                                   if ns.target else ())
        for entry in found:
            print(f"── {entry['module']}")
            for t in entry['tests']:
                print(f'   {t}')
            if entry['markers']:
                print(f"   markers: {', '.join(entry['markers'])}")
        raise SystemExit(0)
    raise SystemExit(project_test(ns.target or 'tests/', ns.k, ns.m, ns.extra))
