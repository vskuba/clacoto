"""Banning live HTTP in tests: one guard for all projects.

Search: ban live http in tests, one network mock guard for projects, tests must not call the outside
Documentation: http_pool

## Why

A suite must not go outside — neither to a neighbouring project nor to a foreign site.
There are three reasons, and each was proven by practice:

* **a test against a foreign system checks not us.** It reddens from their restart, from
  a busy pool, from a renamed record — and stays silent about what it was written for;
* **it writes into a foreign system.** A run occupies a tab in the shared pool; logging
  into a foreign site's API is an action under a live account, and frequent visits there
  count as suspicion and answer with a block;
* **the important things cannot be checked with it.** A busy browser, a rotted token, a
  cut connection — you cannot wait for these at the needed second, and with a stub it is
  a line in the test.

A promise does not work here: the stub gets forgotten, and **a forgotten stub is
invisible** — the test greens, it simply goes to the foreign system and does work there.

## ⚠⚠ Why on HTTP, not on the socket

A socket guard is the first thing that comes to mind, and it **does not catch**. Verified
live in ExampleAi: the suite logged into the live site under live accounts four times
per run, and a guard on `socket.connect` did not see it. Two reasons, and both are
accounted for here:

**The socket is too low.** Different paths lead there (httpx, websockets, own clients),
and each new one must be remembered. The httpx transport is one door for all the
clients of a process.

**The guard must stand for the whole run, not for a test.** Part of the work goes into
background tasks the test does not await (an endpoint that answers at once and fetches
data later). Such a task lives on until the next test or until the end of the run — when
a guard removed together with its test no longer stands.

## How to use it

In the project's `conftest.py`, **once per run**:

    from http_.http_mock import http_mock_guard

    @pytest.fixture(scope='session', autouse=True)
    def no_outside_http():
        with http_mock_guard(allow=[('localhost', 8021), ('127.0.0.1', 8021)]):
            yield

In `allow` — only your own setup: the address of your own panel, if the suite goes to it
over HTTP. Everything else must go through a stub.

⚠ **The stubs do not go anywhere because of this.** The guard says "not allowed here",
and what to answer instead of the live system is the project's business:
`httpx.MockTransport` inside the door's module. The guard only keeps you from forgetting.
"""

import httpx

# What is allowed if the project named nothing. Empty: "nothing outside" is the correct
# default, and the project knows its own address itself.
HTTP_MOCK_ALLOW_DEFAULT = ()


class HttpMockError(AssertionError):
    """A test went outside. ⚠ The `AssertionError` inheritance is deliberate.

    This way the refusal reads as a failed check, not as a broken environment: in the
    pytest report it stands next to ordinary `assert`s, and the person looks at the test
    first, not at the network.
    """


def http_mock_allowed(host: str, port: int, allow) -> bool:
    """Whether this is our own address.

    Search: is this our own address allowed, own host check for the guard, which targets may bypass the ban

    Args:
        host: where we knock.
        port: and into which port.
        allow: the allowed pairs `(host, port)`. Port `0` — "any on this host".

    Returns:
        bool: `True` — allowed.
    """
    host = str(host or '')
    port = int(port or 0)

    for one_host, one_port in allow or ():
        if str(one_host) == host and int(one_port or 0) in (0, port):
            return True

    return False


def http_mock_guard_start(allow=HTTP_MOCK_ALLOW_DEFAULT):
    """Puts the ban on live HTTP. Returns a function that will lift it.

    Search: start the live http ban, patch requests to forbid the outside, returns an unban function

    The **transport** is substituted, not the client: a project can have half a dozen
    clients (one per door), and a stub on each would mean the forgotten sixth goes
    outside in silence.

    ⚠ httpx does not see websockets at all — they have their own stack, and without a
    separate substitution a "ban on HTTP" would leave open the door through which a live
    message leaves to a live person. We substitute it if the library is in the project.
    """
    real_async = httpx.AsyncHTTPTransport.handle_async_request
    real_sync = httpx.HTTPTransport.handle_request

    def _check(url, who: str):
        port = getattr(url, 'port', None) or (443 if str(getattr(url, 'scheme', '')) in
                                              ('https', 'wss') else 80)
        if http_mock_allowed(getattr(url, 'host', ''), port, allow):
            return

        raise HttpMockError(
            f'the test went outside over HTTP ({who}): {url}. Tests never have live '
            f'requests — the external door must be substituted with a stub '
            f'(`httpx.MockTransport` inside the door\'s module).\n'
            f'⚠ If this is a background task the test does not await — it must either '
            f'be awaited and substituted, or not started in the test at all.')

    async def _async(self, request):
        _check(request.url, 'httpx')

        return await real_async(self, request)

    def _sync(self, request):
        _check(request.url, 'httpx')

        return real_sync(self, request)

    httpx.AsyncHTTPTransport.handle_async_request = _async
    httpx.HTTPTransport.handle_request = _sync

    websockets, real_ws = _websockets()
    if websockets is not None:
        def _ws(uri, *args, **kwargs):
            _check(httpx.URL(str(uri)), 'websockets')

            return real_ws(uri, *args, **kwargs)

        websockets.connect = _ws

    def stop():
        httpx.AsyncHTTPTransport.handle_async_request = real_async
        httpx.HTTPTransport.handle_request = real_sync
        if websockets is not None:
            websockets.connect = real_ws

    return stop


class http_mock_guard:  # noqa: N801 — a context manager, named per namespace
    """The same ban as a context manager — this is how it goes into a fixture.

        with http_mock_guard(allow=[('localhost', 8021)]):
            yield
    """

    def __init__(self, allow=HTTP_MOCK_ALLOW_DEFAULT):
        self._allow = allow
        self._stop = None

    def __enter__(self):
        self._stop = http_mock_guard_start(self._allow)

        return self

    def __exit__(self, *args):
        if self._stop:
            self._stop()

        return False


# ── Private ──────────────────────────────────────────────────────────────────

def _websockets():
    """The websockets library and its real `connect`. Absent — `(None, None)`.

    Lazily and in silence: `websockets` is not needed by every project, and demanding it
    for the guard's sake would mean dragging a dependency where there are no websockets
    at all.
    """
    try:
        import websockets
    except ImportError:
        return None, None

    return websockets, websockets.connect
