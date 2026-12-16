"""
The panel's dev cycle: restart, wait for health, do not guess blind.

Search: restart dev panel, wait for health, dev cycle up, compose restart service, panel health check.

An edit to a template or to Python lives in the container, not in the agent's head: the
panel is restarted (`docker compose restart <service>` from the root of the **main
checkout** — compose remembers the project by the directory it was raised from) and one
waits for it to answer again. `sleep 3` does not always guess: a start with migrations
takes longer — the agent decides the panel fell; shorter — and the first request bumps
into a not-yet-raised uvicorn with a vague connection refused.

Here is the cycle: `await uvicorn_dev_up()` — raised, health checked, base url in hand;
from there `uvicorn_panel_client` gets to work (it is also about re-login after a
restart). Readiness is not a timer but `/health`: until the panel answers, nothing is
checked.

⚠ Jinja templates are cached in the panel's process: the container will see an edit on
disk only after a restart — this module is that restart, not uvicorn's `--reload` (the
worker has its own shift, and reload would drop the shift's rounds on every letter).
"""
import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays hooks/, scripts/ and src/ onto the path itself

from clacoto.http_.http_pool import http_pool_client


async def uvicorn_dev_health(base: str = '', timeout: float = 30) -> str:
    """Wait for a raised panel's `/health`; return its base url.

    Search: wait for the dev panel health endpoint, base url of a freshly raised panel, is the local panel alive yet

    Returns:
        the base url — and the address too, if called without it (`uvicorn_panel_base`).

    Raises:
        TimeoutError: within `timeout` the panel did not answer 2xx — the start did not finish.
    """
    from clacoto.uvicorn_.uvicorn_panel import uvicorn_panel_base
    base = (base or await uvicorn_panel_base()).rstrip('/')
    deadline = asyncio.get_running_loop().time() + timeout
    last = ''
    while True:
        try:
            async with http_pool_client(timeout=3) as c:
                r = await c.get(f'{base}/health')
            if r.is_success:
                return base
            last = f'HTTP {r.status_code}'
        except Exception as err:
            last = str(err) or type(err).__name__
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(f'the panel {base} gave no signs of health within '
                               f'{timeout:g} s: {last}')
        await asyncio.sleep(0.5)


async def uvicorn_dev_up(service: str = 'uvicorn', restart: bool = True,
                         timeout: float = 30) -> str:
    """Raise the shift's service (restart, or up if it stands) and wait for health.

    Search: raise dev service, restart uvicorn compose, up and wait health, dev panel up.

    Args:
        service: a substring of the compose service's name (by default — the uvicorn service).
        restart: False — only up (not raised yet), True — restart a living one.

    Returns:
        the raised panel's base url — for `uvicorn_panel_client`.

    Raises:
        RuntimeError: compose did not find the service; TimeoutError — did not wait it out.
    """
    from clacoto.config_.config_root import config_root_main_root
    from clacoto.uvicorn_.uvicorn_panel import uvicorn_panel_base
    root = config_root_main_root()
    done = subprocess.run(['docker', 'compose', 'ps', '--format', 'json'],
                          cwd=str(root), capture_output=True, text=True,
                          timeout=20)
    name = ''
    for line in (done.stdout or '').splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        candidate = row.get('Service') or (row.get('Names') or [''])[0]
        if service in candidate:
            name = candidate
            break
    if not name:
        raise RuntimeError(f'in the compose project {root.name} there is no service with {service!r} '
                           f'in the name — is the container raised?')
    cmd = ['restart', name] if restart else ['up', '-d', name]
    subprocess.run(['docker', 'compose', *cmd], cwd=str(root), check=True,
                   capture_output=True, text=True, timeout=timeout)
    return await uvicorn_dev_health(timeout=timeout)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description="The panel's development cycle: wait for health, restart and "
                    'wait again.')
    ap.add_argument('command', choices=['health', 'up'],
                    help='health — just wait; up — restart and wait')
    ap.add_argument('--service', default='uvicorn', help='a substring of the service name')
    ap.add_argument('--base', default='', help="the panel's address; empty — by itself")
    ap.add_argument('--timeout', type=float, default=30, help='seconds')
    ns = ap.parse_args()
    try:
        if ns.command == 'health':
            print(asyncio.run(uvicorn_dev_health(ns.base, ns.timeout)))
        else:
            print(asyncio.run(uvicorn_dev_up(ns.service, timeout=ns.timeout)))
    except (RuntimeError, TimeoutError, ValueError) as err:
        raise SystemExit(f'error: {err}')
