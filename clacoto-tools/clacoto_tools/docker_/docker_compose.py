"""Python code with this interpreter, the same as the stack service: one line from outside.

Search: run python code with the service interpreter, one-off call inside the compose stack, domain function from outside the container
Documentation: docker_compose

A one-off call of a domain function usually looks like this: `docker compose exec -T
<service> python - <<'PY'`, then the imports header, `asyncio.run(...)` by hand,
`print(...)`, and without `2>/dev/null` the output drowns in docker's warnings. On
each such occasion — five lines of scaffolding, and it too is each time a source of a typo.

`compose_x` knows how to give the container a CLI command with the account substituted from `.env`,
but not code: it has `argv`, not stdin. Here — the same thing for Python: a piece of code
goes to the service interpreter's stdin, the `asyncio.run` wrapper is added itself,
and a `return` value is printed as JSON — the result is read, not parsed out of a mix of prints.

Unlike `project_probe` (that one runs the code on the host, substituting the container's
addresses with the external ones), this tool runs the code INSIDE the container: with the same
paths, the same libraries of the image, and the same network circle. When the code touches
volume files or walks by service names — outward it is not carried.
"""
import argparse
import subprocess
import sys

# The wrapper over the user code. Its five lines are a constant numbering shift:
# in the traceback the line number = the piece's line + 5, and this is better than ragged
# blank lines that would drift with the insertion order (clear arithmetic instead of magic).
_WRAP_HEAD = ('import asyncio\nimport json as _json\n\n\n'
              'async def _docker_compose_code():\n')
_WRAP_TAIL = ('\n\n\n_got = asyncio.run(_docker_compose_code())\n'
              'if _got is not None:\n'
              '    print(_json.dumps(_got, ensure_ascii=False, default=str))\n')


def docker_compose_python(service: str, code: str, *, timeout: float = 120.0,
                          root: str = '') -> dict:
    """Run Python code with the interpreter of a compose-stack service.

    Search: run python inside a compose service, call a domain function in the container, execute async code with the app interpreter

    Args:
        service: the service name (`app_worker`, `app_uvicorn`, …).
        code: the program. It is written as if it were already inside a coroutine: `await`
            is allowed, and the returned value (`return {...}`) is printed
            as JSON; an ordinary `print` also gets through.
        timeout: the ceiling in seconds; used up — `code` = -1 and a word in `error`.
        root: the project root with the `docker-compose.yml`; empty — the current directory.

    Returns:
        {'code': rc, 'output': stdout, 'error': stderr}.

    ⚠ A timeout and «service not up» — are answers just like a nonzero process return code,
    not exceptions: `compose_x` keeps the same rule, and a call from a
    loop must not break on the first fallen container.

    ⚠ A traceback from inside the piece is offset by 5 lines (the size of the wrapper header), and
    this shift is constant.

    ⚠ Classes and `def` inside the piece work, but the piece's name — is local to the
    coroutine: the code on top from `__main__` will not reach it. This is the price of portable
    line numbers in the traceback; for one function the scope is not worth it.
    """
    body = '\n'.join('    ' + line for line in code.splitlines()) or '    pass'
    source = _WRAP_HEAD + body + _WRAP_TAIL
    try:
        r = subprocess.run(['docker', 'compose', 'exec', '-T', service,
                            'python', '-'],
                           input=source, capture_output=True, text=True,
                           timeout=timeout, cwd=root or None)
    except subprocess.TimeoutExpired:
        return {'code': -1, 'output': '',
                'error': f'did not answer in {timeout:g} s: the service «{service}» '
                         f'is not up or the code does not finish itself'}
    except FileNotFoundError:
        return {'code': -1, 'output': '', 'error': 'docker not found in PATH'}
    return {'code': r.returncode, 'output': r.stdout, 'error': r.stderr}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Python code inside the service container: without heredoc, '
                    'asyncio.run and imports headers.')
    ap.add_argument('service', help='the compose-stack service name')
    ap.add_argument('code', nargs='?', default='',
                    help='the program; «-» — read from stdin')
    ap.add_argument('--timeout', type=float, default=120.0)
    ap.add_argument('--root', default='', help='the project root with the compose file')
    ns = ap.parse_args()
    source = ns.code
    if source in ('-', ''):
        source = sys.stdin.read()
    got = docker_compose_python(ns.service, source, timeout=ns.timeout,
                                root=ns.root)
    sys.stdout.write(got['output'])
    if got['error']:
        sys.stderr.write(got['error'])
    sys.exit(got['code'] if got['code'] >= 0 else 1)