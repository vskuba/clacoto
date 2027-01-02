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
* the package added to the development dependencies, pinned to the version in use —
  never to the production dependencies, never committed, never pushed;
* the package installed into the project's own interpreter.

A project with uncommitted changes in a file the tool must edit is refused, with that
file's name, before anything is written.

`--check` proves the connection instead of promising it: it runs one throwaway test
through the project's own interpreter (plain `pytest`, no wrapper), with a stand-in
"real home" so nothing of the person's home is at stake, and prints one line per fact —
`ok` or `failed` with what to do. The facts are: plain `pytest` entered the sandbox, the
home inside is a temporary one, a write into the real home failed, and the run was
recorded for the statistics (a probe `clacoto.tests_seam` subscriber the check brings
with it writes the `tests.run` event, so the fact is proved with or without the core).
The exit code is 0 only when all four hold. The throwaway test and the scratch live in
temporary folders and are removed; nothing outside the project is written.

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

# The plugin module the marked block switches on, and the distribution that carries it.
TESTS_CONNECT_PLUGIN = 'clacoto_tools.tests_.tests_isolation'
TESTS_CONNECT_DIST = 'clacoto-tools'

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
TESTS_CONNECT_RECORD_ENV = 'CLACOTO_TESTS_CONNECT_RECORD'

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
     'no seam subscriber recorded a tests.run event — the plugin did not finish a session'),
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


def tests_connect(root='.', check=False, apply=False, python=None, installer=None) -> int:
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
        installer: callable(interpreter, spec) -> int|None doing the install; the default
            runs `[interpreter, -m, pip, install, spec]`. Tests pass a fake, so no network.

    Returns:
        int: 0 when the plan is printable / the apply landed / every check fact holds;
            1 otherwise (a dirty file refused the apply, a check fact failed).
    """
    base = Path(root).expanduser().resolve()
    if check and apply:
        print('tests-connect: --check and --apply are two different jobs — pick one')
        return 2
    plan = _tests_connect_discover(base, python)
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
    args = parser.parse_args(argv)
    return tests_connect(args.root, check=args.check, apply=args.apply,
                         python=args.python or None)


# ── discovery ───────────────────────────────────────────────────────────────


def _tests_connect_discover(base: Path, python_arg) -> dict:
    """Find interpreter, rootdir/conftest and development dependencies of one project."""
    rootdir = _tests_connect_rootdir(base)
    interpreter, interpreter_how = _tests_connect_python(base, python_arg)
    deps = _tests_connect_deps(rootdir, base)
    version = _tests_connect_version()
    return {
        'root': base, 'rootdir': rootdir,
        'interpreter': interpreter, 'interpreter_how': interpreter_how,
        'conftest': rootdir / 'conftest.py',
        'deps': deps, 'version': version,
        'spec': f'{TESTS_CONNECT_DIST}=={version}' if version else TESTS_CONNECT_DIST,
        'importable': _tests_connect_importable(interpreter),
    }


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
        tuple: ('requirements', path) | ('pyproject', path, group) |
               ('create', path) for the requirements-dev.txt that would be created.
    """
    for folder in dict.fromkeys((rootdir, base)):
        for name in TESTS_CONNECT_REQUIREMENTS_FILES:
            path = folder / name
            if path.is_file():
                return ('requirements', path)
    for folder in dict.fromkeys((rootdir, base)):
        path = folder / 'pyproject.toml'
        if path.is_file():
            group = _tests_connect_pyproject_group(path)
            if group:
                return ('pyproject', path, group)
    return ('create', rootdir / TESTS_CONNECT_NEW_REQUIREMENTS)


def _tests_connect_pyproject_group(path: Path):
    """The first `dev`/`test` group of `[project.optional-dependencies]`, else ''."""
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return ''
    try:
        import tomllib  # noqa: PLC0415 — stdlib from 3.11
        data = tomllib.loads(text)
        groups = data.get('project', {}).get('optional-dependencies', {})
        if isinstance(groups, dict):
            for name in TESTS_CONNECT_PYPROJECT_GROUPS:
                if isinstance(groups.get(name), list):
                    return name
        return ''
    except Exception:  # noqa: BLE001 — Python 3.10 / broken TOML: read the headers by text
        pass
    in_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('['):
            in_section = stripped == '[project.optional-dependencies]'
            continue
        if in_section and re.match(r'^(dev|test)\s*=', stripped):
            return re.match(r'^(\w+)\s*=', stripped).group(1)
    return ''


def _tests_connect_version() -> str:
    """The clacoto-tools version in use: distribution metadata, else the package constant."""
    try:
        import importlib.metadata  # noqa: PLC0415
        return importlib.metadata.version(TESTS_CONNECT_DIST)
    except Exception:  # noqa: BLE001 — not installed as a distribution: the package constant
        pass
    try:
        import clacoto_tools  # noqa: PLC0415
        return str(getattr(clacoto_tools, '__version__', '') or '')
    except Exception:  # noqa: BLE001
        return ''


def _tests_connect_importable(interpreter) -> bool:
    """Whether the plugin module imports under the project's interpreter."""
    if not interpreter or not Path(interpreter).is_file():
        return False
    try:
        done = subprocess.run([str(interpreter), '-c',
                               f'import {TESTS_CONNECT_PLUGIN}'],
                              capture_output=True, timeout=60)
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
        deps_text = f"{deps[1]} group {deps[2]!r} (exists)"
    else:
        deps_text = f"{deps[1]} (would create)"
    print(f"tests-connect: {plan['root']}")
    print(f"  interpreter: {plan['interpreter']} ({plan['interpreter_how']})")
    print(f"  rootdir: {plan['rootdir']}")
    print(f"  root conftest: {plan['conftest']} "
          f"({'exists' if plan['conftest'].is_file() else 'would create'})")
    print(f"  development dependencies: {deps_text}")
    print(f"  package: {'importable' if plan['importable'] else 'not importable'} "
          f"({plan['spec']})")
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
        print(f"  - add {plan['spec']} to {deps[1]}")
    else:
        print(f"  - {deps[1]} already names {TESTS_CONNECT_DIST} — left alone")
    if not plan['importable'] or not _tests_connect_deps_has(plan) \
            or TESTS_CONNECT_BLOCK_BEGIN not in _tests_connect_read(plan['conftest']):
        print(f"  - install {plan['spec']} into {plan['interpreter']}")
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
    print(f"  remove the {plan['spec']} line from {deps[1]}")


def _tests_connect_apply(plan: dict, installer) -> int:
    """Make the plan real: block, development dependency, install. Nothing else."""
    dirty = _tests_connect_dirty(plan)
    if dirty:
        print(f"refused: uncommitted changes in {', '.join(dirty)} — commit or stash, then re-run")
        return 1
    changed = False
    if TESTS_CONNECT_BLOCK_BEGIN not in _tests_connect_read(plan['conftest']):
        _tests_connect_write_conftest(plan['conftest'])
        print(f"  added the marked block to {plan['conftest']}")
        changed = True
    else:
        print(f"  {plan['conftest']} already carries the block — left alone")
    if not _tests_connect_deps_has(plan):
        _tests_connect_write_deps(plan)
        print(f"  added {plan['spec']} to {plan['deps'][1]}")
        changed = True
    else:
        print(f"  {plan['deps'][1]} already names {TESTS_CONNECT_DIST} — left alone")
    if plan['importable'] and not changed:
        print('already connected — nothing to do')
        return 0
    run_installer = installer or _tests_connect_default_installer
    try:
        result = run_installer(plan['interpreter'], plan['spec'])
    except Exception as err:  # noqa: BLE001 — an installer may answer by raising
        print(f"  install failed: {err}")
        return 1
    if result not in (None, 0):
        print(f"  install failed: exit {result}")
        return 1
    print(f"  installed {plan['spec']} into {plan['interpreter']}")
    return 0


def _tests_connect_default_installer(interpreter, spec) -> int:
    """The default install: `[interpreter, -m, pip, install, spec]`, output shown."""
    done = subprocess.run([str(interpreter), '-m', 'pip', 'install', spec])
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
    """Whether the development-dependency home already names the package."""
    deps = plan['deps']
    if deps[0] == 'pyproject':
        return _tests_connect_pyproject_group_has(_tests_connect_read(deps[1]), deps[2])
    return bool(re.search(r'(?im)^\s*clacoto[-_]tools\b', _tests_connect_read(deps[1])))


def _tests_connect_pyproject_group_has(text: str, group: str) -> bool:
    """Whether the `group` array of `[project.optional-dependencies]` names the package."""
    try:
        import tomllib  # noqa: PLC0415
        groups = tomllib.loads(text).get('project', {}).get('optional-dependencies', {})
        values = groups.get(group) if isinstance(groups, dict) else None
        return isinstance(values, list) and any(
            isinstance(one, str) and re.match(r'(?i)clacoto[-_]tools\b', one.strip())
            for one in values)
    except Exception:  # noqa: BLE001 — text fallback
        section = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith('['):
                section = stripped == '[project.optional-dependencies]'
            elif section and re.match(rf'^{group}\s*=', stripped):
                return 'clacoto' in stripped
        return False


def _tests_connect_write_deps(plan: dict) -> None:
    """Add the package line to the development-dependency home found by the plan."""
    deps, spec = plan['deps'], plan['spec']
    if deps[0] == 'requirements':
        text = _tests_connect_read(deps[1])
        if text and not text.endswith('\n'):
            text += '\n'
        deps[1].write_text(text + spec + '\n', encoding='utf-8')
    elif deps[0] == 'pyproject':
        text = _tests_connect_read(deps[1])
        updated = _tests_connect_pyproject_add(text, deps[2], spec)
        if updated is not None and updated != text:
            deps[1].write_text(updated, encoding='utf-8')
    else:  # 'create': the file the plan named
        deps[1].write_text(spec + '\n', encoding='utf-8')


def _tests_connect_pyproject_add(text: str, group: str, spec: str):
    """Insert `"spec",` into the group's array of `[project.optional-dependencies]`."""
    lines = text.splitlines(keepends=True)
    in_section = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('['):
            in_section = stripped == '[project.optional-dependencies]'
            continue
        if not in_section or not re.match(rf'^{group}\s*=', stripped):
            continue
        if ']' in line:  # one-line array: group = ["pytest", ...]
            updated = line[:line.index(']')].rstrip()
            if updated.endswith('[') or updated.endswith(','):
                updated += f' "{spec}"'
            else:
                updated += f', "{spec}"'
            lines[index] = updated + line[line.index(']'):]
            return ''.join(lines)
        # multi-line array: the entry goes right after the opening bracket line
        lines.insert(index + 1, f'    "{spec}",\n')
        return ''.join(lines)
    return None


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
        record = scratch / 'record.jsonl'
        _tests_connect_write_probe(scratch, record)
        throwaway = Path(tempfile.mkdtemp(prefix='.tests-connect-check-', dir=str(rootdir)))
        test_file = throwaway / 'test_tests_connect_check.py'
        test_file.write_text(_tests_connect_check_test_source(), encoding='utf-8')
        env = _tests_connect_check_env(scratch, real_home, record, already=already)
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
            'recorded': _tests_connect_check_recorded(record),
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


def _tests_connect_check_env(scratch: Path, real_home: Path, record: Path,
                             already: bool = False) -> dict:
    """The child env: stand-in real home, no inherited sandbox marker, probe on PYTHONPATH.

    `already` (inside a sandbox already) keeps the marker and the inherited HOME — the
    launch home stands in as the read-only real home; the per-test home takes over HOME.
    """
    env = dict(os.environ)
    if not already:
        env['HOME'] = str(real_home)
        env.pop(TESTS_CONNECT_SANDBOX_ENV, None)
    for name in ('CLACOTO_TESTS_SANDBOX_OFF', 'CLACOTO_TESTS_BUDGET_OFF'):
        env.pop(name, None)
    env['CLACOTO_TESTS_BUDGET_OFF'] = '1'
    # The probe subscriber records the fact; the real journal stays out of the check,
    # so a parallel check run never moves a watched file of the launch home.
    env['TOOL_USAGE_OFF'] = '1'  # CLACOTO_JOURNAL_OFF_ENV in clacoto_journal
    env[TESTS_CONNECT_RECORD_ENV] = str(record)
    env['PYTHONPATH'] = str(scratch) + (os.pathsep + env['PYTHONPATH']
                                        if env.get('PYTHONPATH') else '')
    return env


def _tests_connect_write_probe(scratch: Path, record: Path) -> None:
    """A `clacoto.tests_seam` subscriber the check brings: record lands in `record`."""
    (scratch / 'tests_connect_probe.py').write_text(
        'import json, os\n'
        '\n'
        'def _record(kind, payload, context):\n'
        f'    path = os.environ.get({TESTS_CONNECT_RECORD_ENV!r})\n'
        "    if path and kind in ('tests.run', 'tests.memory'):\n"
        "        with open(path, 'a', encoding='utf-8') as handle:\n"
        "            handle.write(json.dumps({'kind': kind}) + '\\n')\n"
        '\n'
        "SUBSCRIPTION = {'record': _record, 'configure': lambda context: None}\n",
        encoding='utf-8')
    dist_info = scratch / 'tests-connect-probe-1.0.dist-info'
    dist_info.mkdir()
    (dist_info / 'METADATA').write_text('Metadata-Version: 2.1\nName: tests-connect-probe\n'
                                        'Version: 1.0\n', encoding='utf-8')
    (dist_info / 'entry_points.txt').write_text(
        '[clacoto.tests_seam]\ntests_connect_probe = tests_connect_probe:SUBSCRIPTION\n',
        encoding='utf-8')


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


def _tests_connect_check_recorded(record: Path) -> bool:
    """Whether the probe subscriber recorded a `tests.run` event for the check run."""
    try:
        text = record.read_text(encoding='utf-8')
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
