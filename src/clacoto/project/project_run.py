"""
A one-off Python in the project environment — instead of `cd … && .venv/bin/python - <<'EOF'`.

Search: one-off python in the project environment, run code with the project interpreter, stop hand building venv command lines
Documentation: project_run

The agent writes the incantation from the title ten times a session and gets it wrong in three
ways: the wrong directory (the project import is not found), the system interpreter instead of
`.venv` (the dependencies are not found), an empty `PYTHONPATH` (`clacoto` is not found). All three
share one symptom — `ModuleNotFoundError` on the first line, and a whole model round goes into
reading it.

Here it is one call that takes the directory, the interpreter and the paths from `clacoto.project` — that
is, from where the module itself lies, not from where the agent happened to stand.

Separately about `--async`: half of the library is asynchronous, and the `asyncio.run(_main())`
wrapper in the snippet is one more line written by heart and forgotten. The flag adds it itself,
the body travels as it is.
"""
import argparse
import subprocess
import os
import sys
from pathlib import Path

# The file is run by path (`python3 .clacoto/core/src/clacoto/project/project_run.py`) — then the paths
# hold the directory of the file, not `clacoto`, and the neighbouring module is not visible. The own
# directory also gets in the way: a plain module in it beats the same-named package without
# `__init__.py` from `clacoto`. So it is removed, not merely appended to. An imported module (with
# `__package__` filled) needs no path edit and is hurt by one.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402  — the tools bootstrap; the floors are explicit

from clacoto_tools.config_.config_root import config_root_project_root
from clacoto.project.project import project_env, project_python

# The default ceiling for the CLI. Zero means no limit; it is set deliberately, because a hung
# one-off script (a forgotten `await`, an unreachable database) holds the round until the caller
# times out and says nothing about itself.
PROJECT_RUN_DEFAULT_TIMEOUT = 300.0


def project_run_python(source: str = '', path: str = '', module: str = '',
                       argv: list | None = None, is_async: bool = False,
                       timeout: float = 0, strip: tuple = ()) -> int:
    """
    Run code, a file or a module with the project interpreter from the project root.

    Search: run code with the project interpreter, one-off python from the project root, execute a file or module in the venv

    Exactly one of `source`, `path`, `module` says what to run. The output is not captured: it goes
    to the same streams as the caller's, so a long script is visible as it runs.

    Args:
        source: the text of the program (as `python -c`).
        path: the path to a file; a relative one counts from the project root.
        module: the module name (as `python -m`) — that is how pytest, alembic and the rest are run.
        argv: the arguments to the program, which are `sys.argv[1:]`.
        is_async: wrap `source` into `async def` and `asyncio.run` — the body is written as if it
            were already inside a coroutine.
        timeout: seconds; 0 — no limit.
        strip: the names of inherited environment variables (or `PREFIX*`) the child process does
            not get — so the noise of the agent environment does not push out the values from the
            `.env` of the project.

    Returns:
        The return code of the process; 124 — it did not fit into `timeout` (as in `timeout(1)`).

    Raises:
        ValueError: no source of code is named, or more than one.
    """
    named = [bool(source), bool(path), bool(module)]
    if sum(named) != 1:
        raise ValueError('exactly one source is needed: code, a file or a module')

    root = config_root_project_root()
    if source:
        command = ['-c', _async_wrap(source) if is_async else source]
    elif module:
        command = ['-m', module]
    else:
        target = Path(path)
        command = [str(target if target.is_absolute() else root / target)]

    done = ['-u', *command, *[str(item) for item in (argv or [])]]
    try:
        return subprocess.run([str(project_python()), *done], cwd=str(root),
                              env=project_env(strip=strip),
                              timeout=timeout or None).returncode
    except subprocess.TimeoutExpired:
        print(f"project_run: did not fit into {timeout:g} s — the process was killed", file=sys.stderr)
        return 124


def project_run_main(argv=None) -> int:
    """CLI: run one source with the project interpreter; conflicting sources exit 2.

    Search: run project python from the command line, one-off script cli, async body cli.
    """
    parser = argparse.ArgumentParser(
        description='A one-off Python in the project environment: its own directory, its own .venv, its own PYTHONPATH.',
        epilog="examples: -c 'import sys; print(sys.path)' | -a 'print(await f())' | "
               "-m pytest tests/ | script.py arg | - (code from stdin)")
    parser.add_argument('target', nargs='?', default='',
                        help="the script file or `-` to read the code from stdin")
    parser.add_argument('-c', '--code', default='', help='the text of the program')
    parser.add_argument('-a', '--async-code', default='',
                        help='the same, but a coroutine body: the asyncio.run wrapper is added itself')
    parser.add_argument('-m', '--module', default='', help='run a module, as `python -m`')
    parser.add_argument('-t', '--timeout', type=float, default=PROJECT_RUN_DEFAULT_TIMEOUT,
                        help=f'seconds, 0 — no limit ({PROJECT_RUN_DEFAULT_TIMEOUT:g} by default)')
    parser.add_argument('--strip', default='',
                        help='do not pass these inherited environment variables '
                             '(or PREFIXES with *) to the child process, comma separated')
    parser.add_argument('args', nargs=argparse.REMAINDER, help='the arguments to the program')
    args = parser.parse_args(argv)

    stdin_source = args.target == '-'
    file_source = args.target not in ('', '-') and not (
        args.code or args.async_code or args.module)
    sources = sum(bool(one) for one in (
        args.code, args.async_code, args.module, stdin_source, file_source))
    if sources > 1:
        parser.error('exactly one source is needed: -c, -a, -m, a file or -')

    code, is_async = args.code, False
    if args.async_code:
        code, is_async = args.async_code, True
    if stdin_source:
        code = sys.stdin.read()

    file_path = '' if args.target in ('', '-') else args.target
    # `-m pytest tests/` and `-c '...' arg`: argparse gives the first word after the source to the
    # positional target, not to REMAINDER — the target is declared earlier and takes its share
    # first. So with a named source the target is already an argument to the program, not a script
    # file.
    if file_path and (code or args.module):
        args.args = [file_path] + list(args.args)
        file_path = ''
    strip = tuple(part.strip() for part in args.strip.split(',') if part.strip())
    try:
        return project_run_python(source=code, path=file_path, module=args.module,
                                  argv=args.args, is_async=is_async,
                                  timeout=args.timeout, strip=strip)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1


# ── the implementation details ──

def _async_wrap(source: str) -> str:
    """A coroutine body -> a standalone program: `async def _main()` and `asyncio.run`."""
    body = '\n'.join('    ' + line for line in source.splitlines()) or '    pass'
    return 'import asyncio\n\n\nasync def _main():\n' + body + '\n\n\nasyncio.run(_main())\n'


if __name__ == '__main__':
    raise SystemExit(project_run_main())
