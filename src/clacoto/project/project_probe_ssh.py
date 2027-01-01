"""
Domain code **inside the container of prod**: with the same environment of the panel, on that machine.

Search: domain code inside the prod container, run on that machine with the panel environment, prod probe from the outside
Documentation: project_probe_ssh

The question "did the edit reach the live stack" was solved by an incantation: `ssh host 'cd
~/app && docker exec container python -c "from x import y; print(...)"'`. Its quotes get eaten
twice (the ssh shell, then the sh of the container), multiline code does not fit into `-c` at all,
and `project_probe` — the double of this trick — runs code on **its own** machine, outside the
container, with the addresses substituted; it has no way to a foreign host.

This is the opposite half of the trick: execution **inside** the raised container, with its own
environment — `PYTHONPATH`, `.env`, the service names of the internal network. Nothing is
substituted or guessed: the code sees the stack exactly as the panel sees it. That is how they
check the configuration registries, the set of imports and "does the function have the new
parameter" — not by eye over a diff, but with one expression.

The contract is the one of `project_probe`: a piece of code, stdout as the answer, a foreign return
code — `RuntimeError` with a stderr tail. A body with `await` wraps into a coroutine itself, by
the same rule as the double's.
"""
import argparse
import shlex
import os
import sys
from pathlib import Path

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

from clacoto_tools.ssh_.ssh_x import ssh_x


def project_probe_ssh(code: str, target: str, container: str = 'uvicorn') -> str:
    """Run a piece of domain code inside the container on that host.

    Search: run domain code in the container on the host, exec one-off code on production, ssh probe into the panel container, run a python probe inside a production container, python code in a prod container over ssh, run python inside the container on the remote host, execute a python snippet inside the container

    Args:
        code: the text of the program (usually an import + print); a body with `await` wraps into a
            coroutine itself.
        target: where to go — an ssh alias or `user@host`.
        container: the container whose environment to run with; an exact name or a substring among
            the raised ones (`uvicorn` finds `app_uvicorn`).

    Returns:
        The stdout of the process.

    Raises:
        RuntimeError: the container is not raised, or the code came back with an error — the tail of stderr goes into the text.
    """
    code = _wrap(code)
    script = [
        'TMP=$(mktemp)',
        'printf %s "$CLACOTO_CODE" > "$TMP"',
        f'NAME=$(docker inspect -f "{{{{.Name}}}}" {shlex.quote(container)} '
        '2>/dev/null | tr -d /)',
        f'[ -n "$NAME" ] || NAME=$(docker ps --format "{{{{.Names}}}}" | '
        f'grep -m1 -- {shlex.quote(container)})',
        '[ -n "$NAME" ] || { echo "the container is not raised" >&2; rm -f "$TMP"; '
        'exit 3; }',
        'docker exec -i "$NAME" sh -c \'command -v python >/dev/null 2>&1 '
        '&& exec python -u -; exec python3 -u -\' < "$TMP"',
        'rc=$?',
        'rm -f "$TMP"',
        'exit $rc',
    ]
    answer = ssh_x(target, script, args={'CLACOTO_CODE': _dollar(code)})
    if answer['code'] != 0:
        raise RuntimeError(f"prod answered {answer['code']}: "
                           f"{(answer['error'] or answer['output']).strip()[-500:]}")
    return answer['output']


def _dollar(text: str) -> str:
    """`ssh_x` would read code starting with `$` as a reference to the local environment; a leading newline is harmless for Python.
    """
    return '\n' + text if text.startswith('$') else text


def _wrap(code: str) -> str:
    """A coroutine body as a coroutine; the same rule as in `project_probe`
    (`rule/code_structure.md`, §3: two copies are not a pattern yet).
    """
    if 'await ' not in code:
        return code
    body = '\n'.join('    ' + line for line in code.splitlines()) or '    pass'
    return ('import asyncio\n\n\nasync def _main():\n' + body +
            '\n\n\nasyncio.run(_main())\n')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='a piece of domain code inside the container on that host')
    ap.add_argument('-a', '--async-code', required=True, metavar='CODE',
                    help='the code (a coroutine body is wrapped itself)')
    ap.add_argument('--target', required=True, help='where to go: an ssh alias')
    ap.add_argument('--container', default='uvicorn',
                    help='the container on that host (an exact name or a substring)')
    ns = ap.parse_args()
    try:
        print(project_probe_ssh(ns.async_code, ns.target, ns.container),
              end='')
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')
