"""Connect a Python project to the shared test sandbox in one command, out of the box.

A project that wants the sandbox only has to be told "there is a test sandbox, connect it
and use it" — this tool does the telling in code. The sandbox itself already exists, and
this module writes no second one: `tests_isolation` is the plugin (a temporary home per
test, the console environment dropped, the run recorded for the statistics), `tests_sandbox`
is the outer OS line (bubblewrap, the real home read-only, a plain `pytest` re-execs into
it), and `tests_budget` plans the cost of a run. What was missing was the one command that
switches all of it on for a project that never heard of Clacoto.

    python -m clacoto_tools.tests_.tests_connect [ROOT] [--check | --apply]

Without `--apply` the command changes nothing and prints the plan: where it found the
project's own interpreter (`.venv`, `venv`, `app/.venv`, or `--python PATH`), the root
conftest pytest would take as its rootdir, and the development-dependency file the project
already has (`requirements-dev.txt`, `requirements-test.txt`, or a `dev`/`test` group of
`pyproject.toml` — when there is none, the plan names the `requirements-dev.txt` it would
create). `--apply` makes the plan real, and only the plan:

* one marked block in the root conftest that switches the isolation plugin on **only when
  the package is importable** (`importlib.util.find_spec`), so a server or a CI without
  the package runs the tests exactly as before. An existing `pytest_plugins` is extended,
  never doubled; a conftest that already carries the block is left alone, so a second
  `--apply` changes nothing. A project with no conftest gets one, holding only the block.
* the two packages added to the development dependencies, pinned to a commit of the
  one repository that holds them — `clacoto` and `clacoto-tools[tools]`, both from
  `git+https://github.com/vskuba/clacoto@<commit>`. Neither package is on PyPI, so no
  PyPI name is ever written (a bare `clacoto-tools==X` could not install, and a stranger
  could register the name). The commit comes from the installed distribution's
  `direct_url.json`, or from `--rev` when the install does not name one;
* the two packages installed into the project's own interpreter, by `pip` or by `uv`.

All refusals (dirty files, Python version, unknown commit, no installer) come first,
then the install, and only after a successful install are the two files written, so a
failed install leaves no half-connected project. A project with uncommitted changes in
a file the tool must edit is refused, with that file's name, before anything is written.

`--check` proves the connection instead of promising it: it runs one throwaway test
through the project's own interpreter (plain `pytest`, no wrapper), with a stand-in
"real home" so nothing of the person's home is at stake, and prints one line per fact —
`ok` or `failed` with what to do. The facts are: plain `pytest` entered the sandbox, the
home inside is a temporary one, a write into the real home failed, and the run was
recorded for the statistics. The recorded fact is proved by the core itself: the check
points `CLACOTO_JOURNAL_FILE` at a journal inside its scratch folder and reads a
`tests.run` event from it, written by the `clacoto.tests_seam` subscriber the core
brings — a project without the core gets `failed` here, honestly. The exit code is 0
only when all four hold. The throwaway test and the scratch live in temporary folders
and are removed; nothing outside the project is written.

The first connection can break a test that secretly relied on the machine it ran on.
`tests_connect_break_table` says what you see, why, and what to do, row by row (a real
file of the home, the network, a real database, a real browser, a fixed port). Only
markers that exist are named — `clacoto_real_env`, `clacoto_bench`,
`clacoto_real_encoder`, `e2e` — and the missing ones (`clacoto_network`, `clacoto_db`,
`clacoto_browser`, `clacoto_port`) are named as missing, with the guard or setting that
does the job today. See also `clacoto-tools/docs/guide/connect_test_sandbox.md`.

What it does not cover: containers started through the Docker daemon, and languages other
than Python.

Search: connect the test sandbox to a project, run project tests isolated from the home folder,
test statistics of my project in the dashboard, one command test sandbox, connect pytest to
clacoto sandbox, install test isolation into a project, undo test sandbox connection
Documentation: tests_connect
tests_connect plan apply check, guarded pytest_plugins block, dev dependencies only,
project interpreter .venv venv app/.venv, rootdir conftest detection, dirty file refused,
throwaway check test, tests.run recorded check, what breaks first connection table
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The plugin module the marked block switches on, and the distributions that carry it.
TESTS_CONNECT_PLUGIN = 'clacoto_tools.tests_.tests_isolation'
TESTS_CONNECT_DIST = 'clacoto-tools'
TESTS_CONNECT_CORE_DIST = 'clacoto'
# The one repository that holds both packages; neither is on PyPI, so the pin is a
# commit of this repository, never a version on a registry.
TESTS_CONNECT_REPO = 'https://github.com/vskuba/clacoto'
TESTS_CONNECT_REQUIRES_PYTHON = '>=3.10'  # both packages, from their pyproject.toml

# The marked block: between these two lines the conftest carries the connection, and
# nothing else in the file is ever touched by the tool.
TESTS_CONNECT_BLOCK_BEGIN = '# BEGIN clacoto test sandbox'
TESTS_CONNECT_BLOCK_END = '# END clacoto test sandbox'

TESTS_CONNECT_BLOCK = f"""{TESTS_CONNECT_BLOCK_BEGIN}
# The test sandbox (clacoto-tools): the isolation plugin only when the package is
# importable, so a machine without it runs the tests exactly as before.
try:
    import importlib.util as _clacoto_connect_util
    if _clacoto_connect_util.find_spec({TESTS_CONNECT_PLUGIN!r}) is not None:
        _clacoto_connect_plugins = list(globals().get('pytest_plugins') or [])
        if {TESTS_CONNECT_PLUGIN!r} not in _clacoto_connect_plugins:
            pytest_plugins = _clacoto_connect_plugins + [{TESTS_CONNECT_PLUGIN!r}]
except Exception:  # noqa: BLE001 - no package, no sandbox, the tests run as before
    pass
{TESTS_CONNECT_BLOCK_END}"""

# The development-dependency files, in the order the plan looks for them.
TESTS_CONNECT_REQUIREMENTS_FILES = ('requirements-dev.txt', 'requirements-test.txt')
# The pyproject groups that count as development dependencies, in preference order.
TESTS_CONNECT_PYPROJECT_GROUPS = ('dev', 'test')
# The file created when the project has no development-dependency home of its own.
TESTS_CONNECT_NEW_REQUIREMENTS = 'requirements-dev.txt'

# The venv folders searched for the project's own interpreter, in order.
TESTS_CONNECT_VENV_DIRS = ('.venv', 'venv', 'app/.venv', 'app/venv')
_TESTS_CONNECT_VENV_FILES = ('bin/python', 'bin/python3', 'Scripts/python.exe')

# The env names the sandbox child carries (owned by tests_sandbox / config_env; the
# literals stand here so the throwaway test file is self-contained).
TESTS_CONNECT_SANDBOX_ENV = 'CLACOTO_TESTS_SANDBOX'
TESTS_CONNECT_REAL_HOME_ENV = 'CLACOTO_TESTS_SANDBOX_REAL_HOME'

# The throwaway test names, one per fact, so a verbose pytest run answers each separately.
TESTS_CONNECT_CHECK_TESTS = (
    'test_plain_pytest_entered_the_sandbox',
    'test_home_is_temporary',
    'test_real_home_write_failed',
)

# The facts a --check run must prove, with the fix each failure names.
TESTS_CONNECT_CHECK_FACTS = (
    ('entered', 'plain pytest entered the sandbox',
     'add the marked block to the root conftest and install clacoto-tools into the '
     'project interpreter (bubblewrap must be available)'),
    ('home', 'the home is a temporary one',
     'the isolation plugin is not loaded — check the marked block in the root conftest'),
    ('real_home', 'a write into the real home failed',
     'the sandbox did not hold — bubblewrap must be available and '
     'CLACOTO_TESTS_SANDBOX_OFF must not be set'),
    ('recorded', 'the run was recorded for the statistics',
     'the core is not installed in the project interpreter — install clacoto from git '
     '(see the plan); the core carries the subscriber that records tests.run'),
)

# What breaks at the first connection. `marker` is the name that allows the case, or
# None when no marker exists yet — the missing names are reported, not invented.
TESTS_CONNECT_BREAK_TABLE = (
    {'see': 'a test reads a real file of the home and finds nothing',
     'why': 'every test gets a temporary HOME, so ~/.config, ~/.claude and friends are empty',
     'do': 'mark the test clacoto_real_env (exists) to keep the real environment, or seed the '
           'file the test reads into its temporary home',
     'marker': 'clacoto_real_env'},
    {'see': 'a test needs the network and goes to a live site',
     'why': 'the sandbox keeps the network, but a tests_net_guard fixture blocks every address '
            'that is not own — and a live site makes the test check someone else\'s state',
     'do': 'no marker yet — allow the address in tests_net_guard (ports= / pairs=) in the '
           'conftest fixture, or stub the call; the missing marker is clacoto_network',
     'marker': 'clacoto_network'},
    {'see': 'a test needs a real database and cannot reach it',
     'why': 'the database is a service, not the home — the network guard blocks its port, or '
            'the database was never raised for the test run',
     'do': 'no marker yet — allow the database in tests_net_guard (ports=(3306,)) and raise '
           'it with tests_db_reachable; the missing marker is clacoto_db',
     'marker': 'clacoto_db'},
    {'see': 'a test drives a real browser and the browser will not start',
     'why': 'Chrome\'s own sandbox cannot live inside the bubblewrap shape, and the browser '
            'profile is a file of the home',
     'do': 'no marker yet — run that test with CLACOTO_TESTS_SANDBOX_OFF=1 or through '
           'tests_sandbox --no-sandbox; the missing marker is clacoto_browser',
     'marker': 'clacoto_browser'},
    {'see': 'a test binds a fixed port and the port is taken',
     'why': 'the sandbox shares the network namespace, so a fixed port is still one port — '
            'a second run, or a live server, holds it',
     'do': 'no marker yet — take a free port from the OS instead of fixing one, or run the '
           'test serially; the missing marker is clacoto_port',
     'marker': 'clacoto_port'},
)


def tests_connect_break_table() -> list:
    """The "what you see -> why -> what to do" table of the first connection.

    Search: what breaks first connection test sandbox, what you see why what to do table

    Returns:
        list[dict]: rows with `see`, `why`, `do` and `marker` — the marker that allows
            the case, or the missing marker's name when none exists yet.
    """
    return [dict(one) for one in TESTS_CONNECT_BREAK_TABLE]


def tests_connect_missing_markers() -> list:
    """The markers the break table needs but the plugin does not register yet.

    Search: missing markers test sandbox, markers not registered yet

    Returns:
        list[str]: the missing marker names, in table order.
    """
    existing = {'clacoto_real_env', 'clacoto_bench', 'clacoto_real_encoder', 'e2e'}
    return [one['marker'] for one in TESTS_CONNECT_BREAK_TABLE
            if one['marker'] and one['marker'] not in existing]


def tests_connect(root='.', check=False, apply=False, python=None, installer=None,
                  rev=None) -> int:
    """Connect the project at `root` to the test sandbox, or check the connection.

    The one command that runs project tests isolated from the home folder: a temporary
    home per test, the real home read-only, and every run recorded for the statistics
    in the dashboard.

    Search: connect the test sandbox to a project, run project tests isolated from the
    home folder, test statistics of my project in the dashboard, tests_connect plan
    apply check

    Args:
        root: the project root (`.venv`, `app/` and the rootdir are looked up from here).
        check: prove the connection with one throwaway test instead of changing anything.
        apply: make the plan real: marked block, development dependency, install.
        python: the project's interpreter explicitly (overrides the venv search).
        installer: callable(interpreter, specs) -> int|None doing the install of both
            git lines; the default runs `[interpreter, -m, pip, install, *specs]` or
            `[uv, pip, install, --python, interpreter, *specs]`. Tests pass a fake.
        rev: the commit both packages pin to, when the installed distribution does
            not name one (`--rev`); a 40-hex commit of the repository.

    Returns:
        int: 0 when the plan is printable / the apply landed / every check fact holds;
            1 otherwise (a dirty file refused the apply, a check fact failed).
    """
    base = Path(root).expanduser().resolve()
    if check and apply:
        print('tests-connect: --check and --apply are two different jobs — pick one')
        return 2
    plan = _tests_connect_discover(base, python, rev=rev)
    _tests_connect_print_plan(plan, apply=apply, check=check)
    if check:
        code = _tests_connect_check(plan)
    elif apply:
        code = _tests_connect_apply(plan, installer)
    else:
        code = 1 if _tests_connect_dirty(plan) else 0
    _tests_connect_print_undo(plan)
    return code


def main(argv=None) -> int:
    """CLI: `python -m clacoto_tools.tests_.tests_connect [ROOT] [--check | --apply] [--python PATH]`.

    Search: tests_connect command line, python -m tests_connect

    Args:
        argv: the arguments after the module name; default `sys.argv[1:]`.

    Returns:
        int: the exit code of `tests_connect`.
    """
    parser = argparse.ArgumentParser(
        description='Connect a Python project to the shared test sandbox '
                    '(plan by default, --apply to connect, --check to prove it).')
    parser.add_argument('root', nargs='?', default='.', help='project root (default: cwd)')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true', help='prove the connection with a throwaway test')
    modes.add_argument('--apply', action='store_true', help='make the plan real')
    parser.add_argument('--python', default='', help='the project interpreter explicitly')
    parser.add_argument('--rev', default='', help='the commit both packages pin to (40 hex)')
    args = parser.parse_args(argv)
    return tests_connect(args.root, check=args.check, apply=args.apply,
                         python=args.python or None, rev=args.rev or None)


# ── discovery ───────────────────────────────────────────────────────────────


def _tests_connect_discover(base: Path, python_arg, rev=None) -> dict:
    """Find interpreter, rootdir/conftest, dependencies and the pin of one project."""
    rootdir = _tests_connect_rootdir(base)
    interpreter, interpreter_how = _tests_connect_python(base, python_arg)
    deps = _tests_connect_deps(rootdir, base)
    pin = _tests_connect_rev(interpreter, rev)
    python_version = _tests_connect_interpreter_version(interpreter)
    return {
        'root': base, 'rootdir': rootdir,
        'interpreter': interpreter, 'interpreter_how': interpreter_how,
        'conftest': rootdir / 'conftest.py',
        'deps': deps,
        'rev': pin['rev'], 'rev_error': pin['error'],
        'specs': _tests_connect_specs(pin['rev']),
        'python_version': python_version,
        'installer_kind': _tests_connect_installer_kind(interpreter),
        'importable': _tests_connect_importable(interpreter),
    }


def _tests_connect_specs(rev):
    """The two dependency lines pinning both packages to one commit of the repository."""
    if not rev:
        return []
    return [f'{TESTS_CONNECT_CORE_DIST} @ git+{TESTS_CONNECT_REPO}@{rev}',
            f'{TESTS_CONNECT_DIST}[tools] @ git+{TESTS_CONNECT_REPO}@{rev}'
            '#subdirectory=clacoto-tools']


def _tests_connect_rev(interpreter, rev_arg) -> dict:
    """The commit to pin, or the error naming `--rev` when the install does not name one.

    An explicit `--rev` wins (a 40-hex commit). Otherwise the installed `clacoto-tools`
    distribution's `direct_url.json` answers: `vcs_info.commit_id` when present; for an
    editable/`file://` install, `git rev-parse HEAD` of that directory, accepted only
    when the commit is contained in its `origin/master`.
    """
    if rev_arg:
        if re.fullmatch(r'[0-9a-fA-F]{40}', rev_arg.strip()):
            return {'rev': rev_arg.strip().lower(), 'error': ''}
        return {'rev': '', 'error': f'--rev {rev_arg!r} is not a 40-hex commit'}
    dist_dir = _tests_connect_dist_info_dir(interpreter, TESTS_CONNECT_DIST)
    if dist_dir:
        found = _tests_connect_rev_from_dist_info(dist_dir)
        if found:
            return {'rev': found, 'error': ''}
    return {'rev': '', 'error': 'the installed clacoto-tools does not name a commit '
                                '— pass --rev <commit>'}


def _tests_connect_dist_info_dir(interpreter, dist) -> Path:
    """The dist-info folder of `dist` under `interpreter`, or '' when not installed there."""
    if not interpreter or not Path(interpreter).is_file():
        return Path('')
    try:
        done = subprocess.run([str(interpreter), '-I', '-c',
                               'import sys, json; print(json.dumps(sys.path))'],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return Path('')
    if done.returncode != 0:
        return Path('')
    try:
        entries = json.loads(done.stdout)
    except ValueError:
        return Path('')
    wanted = re.compile(rf'^{re.escape(dist.replace("-", "_"))}-\d.*\.dist-info$',
                        re.IGNORECASE)
    for entry in entries:
        for candidate in sorted(Path(entry).glob('*.dist-info')):
            if wanted.match(candidate.name) and (candidate / 'direct_url.json').is_file():
                return candidate
    return Path('')


def _tests_connect_rev_from_dist_info(dist_dir: Path):
    """The commit from one dist-info's `direct_url.json` (PEP 610), or ''."""
    try:
        data = json.loads((dist_dir / 'direct_url.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    vcs_info = data.get('vcs_info') or {}
    commit_id = vcs_info.get('commit_id')
    if isinstance(commit_id, str) and re.fullmatch(r'[0-9a-fA-F]{40}', commit_id):
        return commit_id.lower()
    url = data.get('url') or ''
    if url.startswith('file://'):
        from urllib.parse import unquote  # noqa: PLC0415
        folder = Path(unquote(url[len('file://'):]))
        head = _tests_connect_git(folder, 'rev-parse', 'HEAD')
        if head and re.fullmatch(r'[0-9a-fA-F]{40}', head):
            if _tests_connect_git_ok(folder, 'merge-base', '--is-ancestor', head,
                                     'origin/master'):
                return head.lower()
    return ''


def _tests_connect_git(folder: Path, *args) -> str:
    """`git -C folder args…` stdout stripped, '' on any failure."""
    try:
        done = subprocess.run(['git', '-C', str(folder), *args],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def _tests_connect_git_ok(folder: Path, *args) -> bool:
    """Whether `git -C folder args…` exits 0 (a quiet yes, e.g. `--is-ancestor`)."""
    try:
        return subprocess.run(['git', '-C', str(folder), *args],
                              capture_output=True, text=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _tests_connect_interpreter_version(interpreter):
    """The interpreter's `(major, minor)` version tuple, or None when it cannot answer."""
    if not interpreter or not Path(interpreter).is_file():
        return None
    try:
        done = subprocess.run([str(interpreter), '-I', '-c',
                               'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")'],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.fullmatch(r'(\d+)\.(\d+)', done.stdout.strip()) if done.returncode == 0 else None
    return (int(match.group(1)), int(match.group(2))) if match else None


def _tests_connect_requires_python_ok(version, requires: str) -> bool:
    """Whether `version` (major, minor) satisfies a `>=X.Y` / `>X.Y` requires-python."""
    if version is None:
        return True  # unknown interpreter: let the install answer
    match = re.search(r'(>=?)\s*(\d+)\.(\d+)', requires or '')
    if not match:
        return True
    need = (int(match.group(2)), int(match.group(3)))
    return version >= need if match.group(1) == '>=' else version > need


def _tests_connect_has_pip(interpreter) -> bool:
    """Whether `[interpreter, -m, pip]` answers (uv-made venvs may have no pip)."""
    if not interpreter or not Path(interpreter).is_file():
        return False
    try:
        return subprocess.run([str(interpreter), '-m', 'pip', '--version'],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _tests_connect_uv():
    """The `uv` binary: on PATH, else `~/.local/bin/uv`, else None."""
    found = shutil.which('uv')
    if found:
        return found
    candidate = Path.home() / '.local' / 'bin' / 'uv'
    return str(candidate) if candidate.is_file() else None


def _tests_connect_installer_kind(interpreter) -> str:
    """'pip' when the interpreter has pip, else 'uv' when uv is found, else ''."""
    if _tests_connect_has_pip(interpreter):
        return 'pip'
    return 'uv' if _tests_connect_uv() else ''


def _tests_connect_python(base: Path, explicit):
    """The project's own interpreter, or `(sys.executable, 'fallback')` when none stands."""
    if explicit:
        return Path(explicit).expanduser(), '--python'
    for folder in TESTS_CONNECT_VENV_DIRS:
        for name in _TESTS_CONNECT_VENV_FILES:
            candidate = base / folder / name
            if candidate.is_file():
                return candidate, f'{folder}/'
    return Path(sys.executable), 'fallback (sys.executable)'


def _tests_connect_rootdir(base: Path) -> Path:
    """The folder pytest takes as rootdir: an ini there, else a test-bearing subfolder.

    Pytest's rootdir is the first ancestor (from the test files) holding a pytest ini
    file; without one it is the common ancestor of the arguments. From the project root
    that is: an ini in the root, else an ini in `app/` (then any other subfolder), else
    a subfolder that carries the tests (`app/` first), else the root itself.
    """
    if _tests_connect_has_pytest_ini(base) or _tests_connect_root_has_signal(base):
        return base
    subdirs = _tests_connect_subdirs(base)
    for sub in subdirs:
        if _tests_connect_has_pytest_ini(sub):
            return sub
    for sub in subdirs:
        if _tests_connect_has_tests(sub):
            return sub
    return base


def _tests_connect_root_has_signal(base: Path) -> bool:
    """Whether `base` is itself a project: a manifest or its own tests stand here.

    A root with a `pyproject.toml` (pytest's rootdir from the invocation directory
    is the root, ini or not) or a tests/ directory is the rootdir; only a root that
    holds nothing but a subproject (`app/`) yields to that subfolder.
    """
    if any((base / name).is_file()
           for name in ('pyproject.toml', 'setup.cfg', 'tox.ini', 'pytest.ini')):
        return True
    return (base / 'tests').is_dir() or _tests_connect_has_tests_shallow(base)


def _tests_connect_has_tests_shallow(folder: Path) -> bool:
    """Test files at the folder's own level or one directory down, not a deep walk."""
    for path in list(folder.glob('test_*.py')) + list(folder.glob('*_test.py')):
        if path.is_file():
            return True
    tests_dir = folder / 'tests'
    if tests_dir.is_dir():
        return any(path.is_file() and (path.name.startswith('test_')
                                       or path.name.endswith('_test.py'))
                   for path in tests_dir.glob('*.py'))
    return False


def _tests_connect_subdirs(base: Path) -> list:
    """Immediate subfolders worth a rootdir look, `app/` first, hidden/venv folders out."""
    try:
        entries = [one for one in base.iterdir() if one.is_dir()]
    except OSError:
        return []
    skip = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.tox', '.pytest_cache'}
    entries = [one for one in entries if one.name not in skip and not one.name.startswith('.')]
    entries.sort(key=lambda one: (one.name != 'app', one.name))
    return entries


def _tests_connect_has_pytest_ini(folder: Path) -> bool:
    """Whether `folder` holds a pytest ini file pytest would take as its rootdir anchor."""
    if (folder / 'pytest.ini').is_file():
        return True
    for name, needle in (('pyproject.toml', '[tool.pytest.ini_options]'),
                         ('setup.cfg', '[tool:pytest]'), ('tox.ini', '[pytest]')):
        path = folder / name
        if path.is_file():
            try:
                if needle in path.read_text(encoding='utf-8', errors='ignore'):
                    return True
            except OSError:
                continue
    return False


def _tests_connect_has_tests(folder: Path) -> bool:
    """Whether `folder` carries pytest test files (a tests/ dir or test_*/ *_test.py)."""
    if (folder / 'tests').is_dir():
        return True
    for path in folder.rglob('*'):
        if path.is_file() and (path.name.startswith('test_') and path.suffix == '.py'
                               or path.name.endswith('_test.py')):
            # rglob can walk a nested venv; a test under one is not this folder's suite.
            if any(part in ('.venv', 'venv', '__pycache__', '.git') for part in path.parts):
                continue
            return True
    return False


def _tests_connect_deps(rootdir: Path, base: Path):
    """The development-dependency home: requirements file, pyproject group, or to create.

    Returns:
        tuple: ('requirements', path) | ('pyproject', path, kind, group) |
               ('create', path) for the requirements-dev.txt that would be created.
        `kind` is 'optional-dependencies' (`[project.optional-dependencies]`) or
        'dependency-groups' (PEP 735 `[dependency-groups]`, what `uv add --dev` writes).
    """
    for folder in dict.fromkeys((rootdir, base)):
        for name in TESTS_CONNECT_REQUIREMENTS_FILES:
            path = folder / name
            if path.is_file():
                return ('requirements', path)
    for folder in dict.fromkeys((rootdir, base)):
        path = folder / 'pyproject.toml'
        if path.is_file():
            found = _tests_connect_pyproject_group(path)
            if found:
                return ('pyproject', path, found[0], found[1])
    return ('create', rootdir / TESTS_CONNECT_NEW_REQUIREMENTS)


def _tests_connect_pyproject_group(path: Path):
    """The first `dev`/`test` group, as (kind, group), else None.

    `[project.optional-dependencies]` wins over `[dependency-groups]`; inside a kind,
    `dev` wins over `test`.
    """
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return None
    try:
        import tomllib  # noqa: PLC0415 — stdlib from 3.11
        data = tomllib.loads(text)
        for kind in ('optional-dependencies', 'dependency-groups'):
            groups = data.get('project', {}).get(kind, {}) if kind == 'optional-dependencies' \
                else data.get(kind, {})
            if isinstance(groups, dict):
                for name in TESTS_CONNECT_PYPROJECT_GROUPS:
                    if isinstance(groups.get(name), list):
                        return (kind, name)
        return None
    except Exception:  # noqa: BLE001 — Python 3.10 / broken TOML: read the headers by text
        pass
    in_section = ''
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('['):
            in_section = stripped.strip('[]')
            continue
        match = re.match(r'^(\w+)\s*=', stripped)
        if in_section in ('project.optional-dependencies', 'dependency-groups') and match \
                and match.group(1) in TESTS_CONNECT_PYPROJECT_GROUPS:
            return ('optional-dependencies' if in_section == 'project.optional-dependencies'
                    else 'dependency-groups', match.group(1))
    return None


def _tests_connect_importable(interpreter) -> bool:
    """Whether BOTH packages import under the project's interpreter, PYTHONPATH-free.

    `-I` ignores the caller's `PYTHONPATH` and the user site, so "importable" means
    installed into that interpreter itself, not merely reachable from the caller.
    """
    if not interpreter or not Path(interpreter).is_file():
        return False
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    try:
        done = subprocess.run([str(interpreter), '-I', '-c',
                               f'import {TESTS_CONNECT_CORE_DIST}, '
                               f'{TESTS_CONNECT_DIST.replace("-", "_")}'],
                              capture_output=True, env=env, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _tests_connect_dirty(plan: dict) -> list:
    """The files the plan must edit that carry uncommitted changes (git), by name."""
    rootdir = plan['rootdir']
    if not (rootdir / '.git').exists() and not _tests_connect_in_git(rootdir):
        return []
    targets = [plan['conftest']]
    deps = plan['deps']
    if deps[0] in ('requirements', 'pyproject'):
        targets.append(deps[1])
    dirty = []
    for target in targets:
        if not target.is_file():
            continue
        try:
            done = subprocess.run(['git', '-C', str(rootdir), 'status', '--porcelain', '--',
                                   str(target)], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0 and done.stdout.strip():
            dirty.append(target.name)
    return dirty


def _tests_connect_in_git(folder: Path) -> bool:
    """Whether `folder` stands inside a git work tree (the .git may live above it)."""
    try:
        done = subprocess.run(['git', '-C', str(folder), 'rev-parse', '--is-inside-work-tree'],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and done.stdout.strip() == 'true'


# ── plan / apply ────────────────────────────────────────────────────────────


def _tests_connect_print_plan(plan: dict, apply: bool, check: bool) -> None:
    """The plan (or, under --check, the facts the check will prove) before any work."""
    deps = plan['deps']
    if deps[0] == 'requirements':
        deps_text = f"{deps[1]} (exists)"
    elif deps[0] == 'pyproject':
        deps_text = f"{deps[1]} group {deps[3]!r} (exists)"
    else:
        deps_text = f"{deps[1]} (would create)"
    print(f"tests-connect: {plan['root']}")
    print(f"  interpreter: {plan['interpreter']} ({plan['interpreter_how']})")
    print(f"  rootdir: {plan['rootdir']}")
    print(f"  root conftest: {plan['conftest']} "
          f"({'exists' if plan['conftest'].is_file() else 'would create'})")
    print(f"  development dependencies: {deps_text}")
    if plan['rev']:
        pin_text = f"pin: {plan['rev']} (both packages from git, not PyPI)"
    else:
        pin_text = f"pin: unknown — {plan['rev_error']}"
    print(f"  packages: {'importable' if plan['importable'] else 'not importable'} "
          f"({TESTS_CONNECT_CORE_DIST} + {TESTS_CONNECT_DIST}); {pin_text}")
    print(f"  installer: {plan['installer_kind'] or 'none found (pip or uv)'}")
    dirty = _tests_connect_dirty(plan)
    for name in dirty:
        print(f"  dirty: {name} has uncommitted changes — refused")
    if check:
        print('check: one throwaway test through the project interpreter, plain pytest')
        return
    print('plan:')
    if TESTS_CONNECT_BLOCK_BEGIN not in _tests_connect_read(plan['conftest']):
        print(f"  - add the marked block to {plan['conftest']}")
    else:
        print(f"  - {plan['conftest']} already carries the block — left alone")
    if not _tests_connect_deps_has(plan):
        for spec in plan['specs']:
            print(f"  - add {spec} to {deps[1]}")
    else:
        print(f"  - {deps[1]} already names both packages — left alone")
    if not plan['importable'] or not _tests_connect_deps_has(plan) \
            or TESTS_CONNECT_BLOCK_BEGIN not in _tests_connect_read(plan['conftest']):
        for spec in plan['specs']:
            print(f"  - install {spec} into {plan['interpreter']}")
    print('what may break at the first connection:')
    for row in TESTS_CONNECT_BREAK_TABLE:
        print(f"  - {row['see']} -> {row['why']} -> {row['do']}")
    missing = tests_connect_missing_markers()
    if missing:
        print(f"  missing markers: {', '.join(missing)} (not registered yet — the guard or "
              'setting in the table is the way in)')


def _tests_connect_print_undo(plan: dict) -> None:
    """How to undo the connection, printed at the end of every mode."""
    deps = plan['deps']
    print('undo:')
    print(f"  remove the marked block (between {TESTS_CONNECT_BLOCK_BEGIN} and "
          f"{TESTS_CONNECT_BLOCK_END}) from {plan['conftest']}")
    for spec in plan['specs']:
        print(f"  remove the {spec} line from {deps[1]}")


def _tests_connect_apply(plan: dict, installer) -> int:
    """Make the plan real: refusals, then install, then the two files. Nothing else."""
    dirty = _tests_connect_dirty(plan)
    if dirty:
        print(f"refused: uncommitted changes in {', '.join(dirty)} — commit or stash, then re-run")
        return 1
    if not plan['rev']:
        print(f"refused: {plan['rev_error']}")
        return 1
    if not _tests_connect_requires_python_ok(plan['python_version'],
                                             TESTS_CONNECT_REQUIRES_PYTHON):
        print(f"refused: the project interpreter is Python {plan['python_version'][0]}."
              f"{plan['python_version'][1]}; {TESTS_CONNECT_CORE_DIST} and "
              f"{TESTS_CONNECT_DIST} need {TESTS_CONNECT_REQUIRES_PYTHON}")
        return 1
    need_work = (TESTS_CONNECT_BLOCK_BEGIN not in _tests_connect_read(plan['conftest'])
                 or not _tests_connect_deps_has(plan) or not plan['importable'])
    if not need_work:
        print('already connected — nothing to do')
        return 0
    if installer is None and not plan['installer_kind']:
        print('refused: no installer — pip is missing in the project interpreter '
              'and uv was not found — install pip or uv, then re-run')
        return 1
    run_installer = installer or _tests_connect_default_installer
    try:
        result = run_installer(plan['interpreter'], plan['specs'])
    except Exception as err:  # noqa: BLE001 — an installer may answer by raising
        print(f"  install failed: {err}")
        return 1
    if result not in (None, 0):
        print(f"  install failed: exit {result}")
        return 1
    for spec in plan['specs']:
        print(f"  installed {spec} into {plan['interpreter']}")
    if TESTS_CONNECT_BLOCK_BEGIN not in _tests_connect_read(plan['conftest']):
        _tests_connect_write_conftest(plan['conftest'])
        print(f"  added the marked block to {plan['conftest']}")
    if not _tests_connect_deps_has(plan):
        if not _tests_connect_write_deps(plan):
            print(f"  failed: {plan['deps'][1]} could not be edited safely and was left as it was — "
                  'add these lines to its development dependencies by hand:')
            for spec in plan['specs']:
                print(f'    {spec}')
            return 1
        for spec in plan['specs']:
            print(f"  added {spec} to {plan['deps'][1]}")
    return 0


def _tests_connect_default_installer(interpreter, specs) -> int:
    """The default install: pip when the interpreter has it, else `uv pip --python`."""
    if _tests_connect_has_pip(interpreter):
        done = subprocess.run([str(interpreter), '-m', 'pip', 'install', *specs])
    else:
        uv = _tests_connect_uv()
        if not uv:
            print('  no installer: pip is missing in the project interpreter '
                  'and uv was not found')
            return 1
        done = subprocess.run([uv, 'pip', 'install', '--python', str(interpreter), *specs])
    return done.returncode


def _tests_connect_read(path: Path) -> str:
    """The file's text, '' when it does not exist or cannot be read."""
    try:
        return path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return ''


def _tests_connect_write_conftest(path: Path) -> None:
    """Append the marked block to the conftest, or create the file holding only the block."""
    text = _tests_connect_read(path)
    if path.is_file():
        if text and not text.endswith('\n'):
            text += '\n'
        path.write_text(text + '\n' + TESTS_CONNECT_BLOCK + '\n', encoding='utf-8')
    else:
        path.write_text(f'"""Root conftest: the test sandbox connection (see tests_connect)."""\n\n'
                        + TESTS_CONNECT_BLOCK + '\n', encoding='utf-8')


def _tests_connect_deps_has(plan: dict) -> bool:
    """Whether the development-dependency home already names both packages."""
    deps = plan['deps']
    if deps[0] == 'pyproject':
        return _tests_connect_pyproject_group_has(_tests_connect_read(deps[1]),
                                                  deps[2], deps[3])
    if deps[0] == 'create':
        return False
    text = _tests_connect_read(deps[1])
    return bool(re.search(r'(?im)^\s*clacoto\s*@\s*git\+', text)
                and re.search(r'(?im)^\s*clacoto-tools(\[tools\])?\s*@\s*git\+', text))


def _tests_connect_pyproject_group_has(text: str, kind: str, group: str) -> bool:
    """Whether the `group` array of the `kind` table names both packages, in either form."""
    try:
        import tomllib  # noqa: PLC0415
        data = tomllib.loads(text)
        groups = data.get('project', {}).get(kind, {}) if kind == 'optional-dependencies' \
            else data.get(kind, {})
        values = groups.get(group) if isinstance(groups, dict) else None
        if isinstance(values, list):
            joined = '\n'.join(one for one in values if isinstance(one, str))
            return bool(re.search(r'(?i)clacoto\s*@\s*git\+', joined)
                        and re.search(r'(?i)clacoto-tools(\[tools\])?\s*@\s*git\+', joined))
        return False
    except Exception:  # noqa: BLE001 — text fallback
        section = ''
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith('['):
                section = stripped.strip('[]')
            elif section in ('project.optional-dependencies', 'dependency-groups') \
                    and re.match(rf'^{group}\s*=', stripped):
                return 'clacoto' in stripped and 'clacoto-tools' in stripped
        return False


def _tests_connect_write_deps(plan: dict) -> bool:
    """Add both git lines to the development-dependency home; False when it was left as it was."""
    deps = plan['deps']
    if deps[0] == 'requirements':
        text = _tests_connect_read(deps[1])
        if text and not text.endswith('\n'):
            text += '\n'
        deps[1].write_text(text + '\n'.join(plan['specs']) + '\n', encoding='utf-8')
    elif deps[0] == 'pyproject':
        text = _tests_connect_read(deps[1])
        updated = _tests_connect_pyproject_add(text, deps[2], deps[3], plan['specs'])
        if updated is None:
            return False
        deps[1].write_text(updated, encoding='utf-8')
    else:  # 'create': the file the plan named
        deps[1].write_text('\n'.join(plan['specs']) + '\n', encoding='utf-8')
    return True


def _tests_connect_pyproject_add(text: str, kind: str, group: str, specs: list):
    """Insert the `specs` into the group's array, rest of the file byte for byte.

    The closing `]` of a one-line array is found past quoted strings, so an extras
    name like `"pkg[extra]"` does not cut the line early. The result is parsed back
    with tomllib and written only when it parses and no other key changed.
    """
    header = '[project.optional-dependencies]' if kind == 'optional-dependencies' \
        else '[dependency-groups]'
    lines = text.splitlines(keepends=True)
    in_section = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('['):
            in_section = stripped == header
            continue
        if not in_section or not re.match(rf'^{group}\s*=', stripped):
            continue
        closing = _tests_connect_array_close(line)
        if closing is not None:  # one-line array: group = ["pytest", ...]
            head = line[:closing].rstrip()
            added = ', '.join(f'"{spec}"' for spec in specs)
            if head.endswith('['):
                head += added
            else:
                head += (' ' if head.endswith(',') else ', ') + added
            lines[index] = head + line[closing:]
        else:  # multi-line array: the entries go right after the opening bracket line
            for offset, spec in enumerate(specs, start=1):
                lines.insert(index + offset, f'    "{spec}",\n')
        updated = ''.join(lines)
        if _tests_connect_pyproject_edit_ok(text, updated, kind, group, specs):
            return updated
        return None
    return None


def _tests_connect_array_close(line: str):
    """Index of the array's closing `]` in one line, past quoted strings, or None."""
    quote = ''
    escaped = False
    for index, char in enumerate(line):
        if quote:
            if escaped:
                escaped = False
            elif char == '\\' and quote == '"':
                escaped = True
            elif char == quote:
                quote = ''
        elif char in '"\'':
            quote = char
        elif char == ']':
            return index
    return None


def _tests_connect_pyproject_edit_ok(before: str, after: str, kind: str, group: str,
                                     specs: list) -> bool:
    """Whether `after` parses and differs from `before` only by the group's new entries."""
    try:
        import tomllib  # noqa: PLC0415
        old, new = tomllib.loads(before), tomllib.loads(after)
    except Exception:  # noqa: BLE001
        return False
    old_groups = old.get('project', {}).get(kind, {}) if kind == 'optional-dependencies' \
        else old.get(kind, {})
    new_groups = new.get('project', {}).get(kind, {}) if kind == 'optional-dependencies' \
        else new.get(kind, {})
    if not isinstance(old_groups, dict) or not isinstance(new_groups, dict):
        return False
    expected = list(old_groups.get(group) or []) + [spec for spec in specs
                                                    if spec not in old_groups.get(group, [])]
    if sorted(new_groups.get(group) or []) != sorted(expected):
        return False
    old_groups.pop(group, None)
    new_groups.pop(group, None)
    return old == new


# ── --check ─────────────────────────────────────────────────────────────────


def _tests_connect_check(plan: dict) -> int:
    """Run one throwaway test through the project's interpreter and report four facts."""
    rootdir = plan['rootdir']
    scratch = Path(tempfile.mkdtemp(prefix='tests-connect-check-'))
    throwaway = None
    try:
        # Already inside a sandbox (a suite run under the wrapper): the launch home is
        # read-only-bound there, so it stands in as the real home and the marker stays —
        # a nested re-exec would only nest bubblewrap on bubblewrap.
        already = (os.environ.get(TESTS_CONNECT_SANDBOX_ENV) == 'bwrap'
                   and TESTS_CONNECT_REAL_HOME_ENV in os.environ)
        if already:
            real_home = Path(os.environ[TESTS_CONNECT_REAL_HOME_ENV])
        else:
            real_home = scratch / 'real-home'
            real_home.mkdir()
        journal = scratch / 'events.jsonl'
        throwaway = Path(tempfile.mkdtemp(prefix='.tests-connect-check-', dir=str(rootdir)))
        test_file = throwaway / 'test_tests_connect_check.py'
        test_file.write_text(_tests_connect_check_test_source(), encoding='utf-8')
        env = _tests_connect_check_env(scratch, real_home, journal, already=already)
        try:
            done = subprocess.run([str(plan['interpreter']), '-m', 'pytest', '-v',
                                   '--tb=short', '-p', 'no:cacheprovider',
                                   str(test_file)],
                                  cwd=str(rootdir), env=env, capture_output=True,
                                  text=True, timeout=300)
            output = done.stdout + done.stderr
            passed = _tests_connect_check_passed(output)
        except (OSError, subprocess.TimeoutExpired) as err:
            passed, output = {}, f'pytest could not run: {err}'
        facts = {
            'entered': passed.get('test_plain_pytest_entered_the_sandbox', False),
            'home': passed.get('test_home_is_temporary', False),
            'real_home': passed.get('test_real_home_write_failed', False),
            'recorded': _tests_connect_check_recorded(journal),
        }
        for key, label, hint in TESTS_CONNECT_CHECK_FACTS:
            if facts[key]:
                print(f'ok - {label}')
            else:
                print(f'failed - {label}: {hint}')
        if not facts['entered'] and 'pytest could not run' in output:
            print(output.strip())
        return 0 if all(facts.values()) else 1
    finally:
        if throwaway is not None:
            shutil.rmtree(throwaway, ignore_errors=True)
        shutil.rmtree(scratch, ignore_errors=True)


def _tests_connect_check_env(scratch: Path, real_home: Path, journal: Path,
                             already: bool = False) -> dict:
    """The child env: stand-in real home, journal in scratch, no inherited marker.

    `already` (inside a sandbox already) keeps the marker and the inherited HOME — the
    launch home stands in as the read-only real home; the per-test home takes over HOME.
    `CLACOTO_JOURNAL_FILE` points the core's own subscriber at the scratch journal, so
    the recorded fact is written by the project interpreter's core, not by this check.
    """
    env = dict(os.environ)
    # The packages must come from the project's interpreter, not from the caller's path.
    env.pop('PYTHONPATH', None)
    if not already:
        env['HOME'] = str(real_home)
        env.pop(TESTS_CONNECT_SANDBOX_ENV, None)
    for name in ('CLACOTO_TESTS_SANDBOX_OFF', 'CLACOTO_TESTS_BUDGET_OFF'):
        env.pop(name, None)
    env['CLACOTO_TESTS_BUDGET_OFF'] = '1'
    env['CLACOTO_JOURNAL_FILE'] = str(journal)
    return env


def _tests_connect_check_test_source() -> str:
    """The throwaway test file: one test per inner fact, self-contained."""
    return f'''"""Throwaway proof file of tests_connect --check; deleted after the run."""
import os
import tempfile
from pathlib import Path


def test_plain_pytest_entered_the_sandbox():
    assert os.environ.get({TESTS_CONNECT_SANDBOX_ENV!r}), (
        'the sandbox marker is absent - plain pytest did not re-exec into the sandbox')


def test_home_is_temporary():
    real = Path(os.environ.get({TESTS_CONNECT_REAL_HOME_ENV!r}) or '')
    home = Path(os.environ.get('HOME') or '')
    assert real and home and home != real, 'HOME is the real home, not a temporary one'
    assert str(home).startswith(tempfile.gettempdir() + os.sep) \\
        or 'clacoto-home' in home.parts or 'pytest-of-' in str(home), \\
        'HOME is not under a temporary tree'


def test_real_home_write_failed():
    real = Path(os.environ[{TESTS_CONNECT_REAL_HOME_ENV!r}])
    try:
        (real / 'tests-connect-check-probe').write_text('probe', encoding='utf-8')
    except OSError:
        return
    raise AssertionError('the write into the real home succeeded - it is not read-only')
'''


def _tests_connect_check_passed(output: str) -> dict:
    """Map check test names to PASSED/FAILED from a verbose pytest run."""
    passed = {}
    for name in TESTS_CONNECT_CHECK_TESTS:
        passed[name] = bool(re.search(rf'{re.escape(name)}.*\bPASSED\b', output))
    return passed


def _tests_connect_check_recorded(journal: Path) -> bool:
    """Whether the core's journal in the scratch folder holds a `tests.run` event."""
    try:
        text = journal.read_text(encoding='utf-8')
    except OSError:
        return False
    for line in text.splitlines():
        try:
            if json.loads(line).get('kind') == 'tests.run':
                return True
        except ValueError:
            continue
    return False


if __name__ == '__main__':
    raise SystemExit(main())
