"""
A client of the running panel for live checks: logged in and working, without heredocs.

Search: panel http client, login to panel, panel base url, relogin on 401, check running panel.

An agent checks the panel with an HTTP request ten times a session, and each time writes
the same thing by hand: log in (`/auth/login` with a **JSON** body — to a form-encode it
answers 422), catch the cookies, do not mix up `localhost` and `127.0.0.1` (a cookie from
another host simply does not reach the request — a silent 401), re-login after a restart
(the cookies die along with the process). A mistake in any of these steps looks like "the
panel broke", not like "I forgot a cookie".

Here it is one call: `await uvicorn_panel_client()` — and in your hands a request-ready
client that will log in itself under the credentials from `.env` and re-login itself on 401.

`root` (and `--root` in the CLI) aims at the panel of a **neighboring** checkout: the
address is looked for in its compose, the credentials are taken from its `.env`. The
environment of this process is not asked about — it holds the address and credentials of
one's own panel, and quietly mixing them into a neighbor's would mean striking the wrong
place.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays hooks/, scripts/ and src/ onto the path itself

import httpx

from clacoto.config_.config_ import config_setting
from clacoto.http_.http_pool import http_pool_client, http_pool_transport


class UvicornPanelClient(httpx.AsyncClient):
    """A client of the running panel: a stale cookie it fixes itself, by logging back in."""

    _credentials: tuple[str, str] = ('', '')

    async def request(self, method, url, **kw):        # type: ignore[override]
        response = await super().request(method, url, **kw)
        if response.status_code == 401 and self._credentials[0]:
            self.cookies = await uvicorn_panel_login(str(self.base_url),
                                                     *self._credentials)
            response = await super().request(method, url, **kw)
        return response


async def uvicorn_panel_base(service: str = '', port: str = '', root: str = '') -> str:
    """The panel's address from outside: `BASE_URL`, and otherwise — compose's published port.

    Search: panel address, base url, published port, panel from outside.

    Args:
        service: the compose service's name; empty — the first raised one with a port.
        port: pick the external port by it; empty — the first published one.
        root: a neighbor project's checkout: compose is asked of it. Empty — this project.

    Returns:
        http://127.0.0.1:<port> — always an address from which the cookie is visible to the request.

    ⚠ With `root` one's own `BASE_URL` is deliberately not looked at: it holds one's own
    panel's address (or prod), and a neighbor is called by the published port of its own
    checkout — the cookie lives on the host you ask with, and an extra address here only
    muddles things.
    """
    from clacoto.config_.config_root import config_root_main_root
    import subprocess

    if not root:
        explicit = str(config_setting('BASE_URL'))
        if explicit:
            return explicit.rstrip('/')

    done = subprocess.run(['docker', 'compose', 'ps', '--format', 'json'],
                          cwd=str(config_root_main_root(root)), capture_output=True,
                          text=True, timeout=20)
    rows = []
    for line in (done.stdout or '').splitlines():          # JSONL: a line — a service
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    for row in rows:
        name = row.get('Service') or (row.get('Names') or [''])[0]
        if row.get('State') not in ('', 'running') or \
                (service in name if service else 'uvicorn' not in name):
            continue
        for pub in row.get('Publishers', []):
            host_port = str(pub.get('PublishedPort') or '')
            if not host_port or host_port == '0' or (port and host_port != port):
                continue
            return f'http://127.0.0.1:{host_port}'
    raise ValueError(f'the panel is not visible in compose ps (service {service!r}, '
                     f'port {port!r}, checkout {root or "this one"}'
                     f') — is the container raised?')


async def uvicorn_panel_client(base: str = '', user: str = '',
                               password: str = '', root: str = '') -> UvicornPanelClient:
    """A logged-in panel client: the cookies are right, 401 — a re-login by itself.

    Search: logged in panel client, cookies right and re-login on forty one, a client for the admin panel

    Args:
        base: the address; empty — `uvicorn_panel_base()`.
        user, password: credentials; empty — ADMIN_USERNAME/ADMIN_PASSWORD from `.env`.
        root: a neighbor project's checkout — the address and credentials are taken from there.

    Returns:
        `UvicornPanelClient` (httpx.AsyncClient): .get/.post/.put/.delete — request-ready,
        with an auto retry after logging back in.
    """
    base = (base or await uvicorn_panel_base(root=root)).rstrip('/')
    user = user or config_setting('ADMIN_USERNAME', 'admin', root)
    password = password or config_setting('ADMIN_PASSWORD', 'change-me', root)
    client = UvicornPanelClient(base_url=base, timeout=15,
                                transport=http_pool_transport())
    client.cookies = await uvicorn_panel_login(base, user, password)
    client._credentials = (user, password)
    return client


async def uvicorn_panel_login(base: str, user: str, password: str) -> httpx.Cookies:
    """Login by the panel's contract: **a JSON body, not a form** (to a form it answers 422).

    Search: login to the panel with a json body, form gives four twenty two, sign in under panel credentials

    A separate public function, because the panel has one login but it has two users: a
    one-off live check (here) and the suite's wrapper (`tests_/tests_panel.py`). Their
    policies differ — one re-logs in on 401, the other caches the session for a run and is
    obliged to show a 401 as is — but the **way to log in** is one, and it must not have a
    second copy.

    Raises:
        RuntimeError: the login did not work, with the code, the account and the answer's start.

    ⚠ The account in the refusal's text is not for looks. When the environment variables
    with the automation's credentials disappear (on a checkout the `.env` is rebuilt from
    the secret wholesale), the login quietly goes off to the `ADMIN_USERNAME`/`admin`
    default, and a 401 without a name reads as "the panel broke". On prod such a refusal
    sat in the nightly E2E for five days: there was no name in the text, and by it you
    could not see that the login was made with the wrong account. There is no password
    here and there cannot be one — only the name.
    """
    async with http_pool_client(timeout=15) as c:
        response = await c.post(f'{base}/auth/login',
                                json={'username': user, 'password': password})
    if response.status_code not in (200, 201, 204):
        raise RuntimeError(f'the login to {base} as "{user}" failed: '
                           f'{response.status_code} {response.text[:200]}')
    return response.cookies


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A request to the running panel under the credentials from .env: '
                    'method, path — the body as is. The client with the shared transport '
                    'is not closed (http_pool) — hence no async with.')
    ap.add_argument('method', nargs='?', default='GET',
                    choices=['GET', 'POST', 'PUT', 'DELETE'])
    ap.add_argument('path', default='/', help='a path from the panel root')
    ap.add_argument('--body', default='', help='the request JSON body')
    ap.add_argument('--base', default='', help="the panel's address; empty — by itself")
    ap.add_argument('--root', default='',
                    help="a neighbor project's checkout: address from its compose, credentials from its .env")
    ns = ap.parse_args()
    try:
        async def _go():
            client = await uvicorn_panel_client(base=ns.base, root=ns.root)
            r = await client.request(ns.method, ns.path,
                                     content=ns.body or None,
                                     headers={'Content-Type': 'application/json'}
                                     if ns.body else None)
            print(f'{r.status_code} {len(r.content)} bytes')
            print(r.text[:4000])
        asyncio.run(_go())
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')
