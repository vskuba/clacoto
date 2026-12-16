"""Client to a running panel: login once per run, each test has its own client.

Search: client to the running panel for tests, login once per run per role, session client for the acceptance

The panel suite walks over HTTP into a **running** application, it does not raise it
in memory: half of what is worth checking lives not in code — the session in a cookie, the
proxy prefix slice, page permissions. A test against the `app` object will not see them.

Hence the rigging: log in, remember cookies, hand clients to tests.

## ⚠⚠ Each test has its own client, but the session is shared per run

Own client is needed: it has its own connection pool, and one for all tests would keep it
open between them.

But logging in again is pointless, and this is not saving on matches. **Measured:**
`/auth/login` takes 309 ms versus 10 ms for an ordinary request — the password is checked
by a deliberately slow hash. For prod that is right, here it is ruinous: a thousand and a half
tests taking a session each anew give **~470 seconds of logins alone**
against 426 seconds of the actual run (some tests do not log in under all
roles). The session is a signed cookie, lives an hour, and the run takes minutes.

## ⚠ Cookie aliveness is checked, not assumed

The cookie lives an hour or two, and a long run outlives it. Stale — log in again;
without this check the suite falls with 401s **on the last files**, and the cause is sought in
changes that have nothing to do with it.

The probe is a cheap handle every panel has: "who am I". A project where
it is called differently passes its own.

## ⚠⚠ The login itself is taken from `uvicorn_/uvicorn_panel.py`, not written here

There it lived: a JSON body, not a form — the panel answers a form with 422. This knowledge
is one, and it must not have a second copy.

Their **policy** differs, not the method. `uvicorn_panel_client` logs in anew on
each call and re-logins itself on 401 — that is right for a one-off live check
and unfit for a suite: login costs 309 ms (see above), and auto-relogin
would turn 401 into 200 even for a test that checks exactly 401.
"""

import os

import httpx
from clacoto.uvicorn_.uvicorn_panel import uvicorn_panel_login

# Where to knock. ⚠ From the environment: in prod the panel has its own name, locally a port.
TESTS_PANEL_URL = os.getenv('BASE_URL', 'http://localhost:8000').rstrip('/')

# How long we wait for an answer. Handles that drive a browser or model are not here —
# the suite does not touch them: they take a minute and need a live neighbour.
TESTS_PANEL_TIMEOUT = 30.0

# What we check that the cookie is still alive with. ⚠ A cheap handle of the common panel skeleton: it
# exists in all and does not touch domain tables.
TESTS_PANEL_PROBE = '/auth/me'


def tests_panel_client(cookies=None, base_url: str = '',
                        timeout: float = 0) -> httpx.AsyncClient:
    """Client to the panel. Without cookies — by it we check that closed is closed.

    Search: panel client without cookies, anonymous client to the running panel, check that closed stays closed

    Returned **unclosed**: the caller holds it `async with`, as befits
    a fixture.

    ```python
    @pytest.fixture
    async def client():
        async with tests_panel_client() as http:
            yield http
    ```

    ⚠ `follow_redirects=False` on purpose: the panel answers refusal with a redirect to
    login, and a client following it turns 401 into 200 with the login page —
    the test goes green having checked nothing.
    """
    return httpx.AsyncClient(base_url=base_url or TESTS_PANEL_URL,
                             timeout=timeout or TESTS_PANEL_TIMEOUT,
                             follow_redirects=False,
                             cookies=cookies)


async def tests_panel_login(username: str, password: str, base_url: str = '',
                             probe: str = '') -> httpx.Cookies:
    """Role cookies: take ready ones, if none — log in once for the whole run.

    Search: role cookies from login once per run, take or mint session cookies, log in to the panel for tests

    Args:
        username: login.
        password: password.
        base_url: panel address; empty — `BASE_URL` from the environment.
        probe: what to check cookie aliveness with; empty — "who am I".

    Returns:
        Session cookies.

    Raises:
        RuntimeError: login failed, with the code and the answer start. ⚠ We fall
            **here**, not in the middle of a check: "the operator cannot open
            backups" looks the same both when permissions work and when the account
            simply does not exist.
    """
    url = base_url or TESTS_PANEL_URL
    probe = probe or TESTS_PANEL_PROBE

    cookies = _sessions.get((url, username))
    if cookies is not None:
        async with tests_panel_client(cookies=cookies, base_url=url) as http:
            if (await http.get(probe)).status_code == 200:
                return cookies

    cookies = await uvicorn_panel_login(url, username, password)
    _sessions[(url, username)] = cookies

    return cookies


async def tests_panel_as(username: str, password: str, base_url: str = '',
                          probe: str = '') -> httpx.AsyncClient:
    """Client **with a session** of the named account. Login — once per run.

    Search: client with the session of a named account, act as a user in tests, per role panel client

    ```python
    @pytest.fixture
    async def auth_client():
        async with await tests_panel_as(ADMIN_USERNAME, ADMIN_PASSWORD) as http:
            yield http
    ```
    """
    cookies = await tests_panel_login(username, password, base_url, probe)

    return tests_panel_client(cookies=cookies, base_url=base_url)


def tests_panel_port(base_url: str = '') -> int:
    """Panel port from its address — the network guard needs it not to forbid the panel.

    Search: panel port from its address, tell the network guard the panel port, which port does the panel answer on
    """
    # the address is cleaned of the scheme and the path whole: `rsplit(':')` cut also by
    # the scheme colon — an address without a port instead of the fallback 80 gave ValueError
    host = (base_url or TESTS_PANEL_URL).split('://', 1)[-1].split('/', 1)[0]
    _, sep, tail = host.rpartition(':')

    return int(tail) if sep and tail.isdigit() else 80


def tests_panel_forget() -> None:
    """Forget remembered sessions. Needed by one-off scripts, not the suite.

    Search: forget remembered panel sessions, drop cached logins for one off scripts, reset panel client sessions
    """
    _sessions.clear()


# ── Private ────────────────────────────────────────────────────────────────

# Cookies per run, key — the pair "panel address, login". ⚠ The address is in the key because
# one run may walk into two installations, and a cookie from one will not fit the other.
_sessions: dict = {}
