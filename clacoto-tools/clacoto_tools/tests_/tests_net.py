"""Network guard in a suite: do not go outside own installation.

Search: network guard in a suite, forbid outgoing connections in tests, no test leaves the installation
Documentation: tests_panel

A test that needs a live neighbour checks not us: it goes red from someone else's
restart, from a busy tab pool, from a renamed site — and stays silent about
what it was written for. A test walking to a live third-party site additionally **does**
something there: occupies a tab, logs in under an account, sends a message to a live person.

Forbidding this by promise is impossible: the stub is forgotten, and a forgotten stub is **not
visible** — the test goes green, just slower. So the guard stands on the socket and
falls on an attempt to go to a foreign address, naming the test and the address.

## ⚠⚠ This guard does not cancel `http_/http_mock.py`, and vice versa

They catch different things, and both are needed:

| | what it sees | what it does not see |
|---|---|---|
| socket (here) | **any** connection: database, Redis, foreign port | installed on the test and removed with it |
| `http_mock_guard` | only HTTP, but **the whole run** | non-HTTP connections |

The socket one is installed by `monkeypatch` on each test — but part of the work goes into
background tasks the test does not wait for. A task lives to the next test or to the
end of the run, when the guard is already gone, and calmly goes outside. In the request log
this is visible by name: four real logins to a live site in one suite run.

Hence the rule: the socket one catches "non-HTTP outside" on the test itself, `http_mock_guard`
— "HTTP outside" on the whole run. Remove one — the second half silently stops
being checked.
"""

import socket

# Own installation ports, always allowed. MySQL (in the container and
# published outside) and Redis: the database is real on purpose — a fake would check
# a fake.
TESTS_NET_PORTS = (3306, 6379)

# The loop: only with it are ports from `pairs` allowed. ⚠ The container name is not
# here — from the host it does not resolve anyway, and the suite is not run from a container.
TESTS_NET_LOOPBACK = ('127.0.0.1', 'localhost', '::1')


def tests_net_allowed(address, ports=(), pairs=()) -> bool:
    """Whether this is an own address. Everything not own is forbidden.

    Search: is this address our own installation, everything not own is forbidden, own host and port check

    Args:
        address: what came into `socket.connect`.
        ports: service ports allowed **on any host** — database and Redis.
            Their host is unpredictable: compose assigns container addresses itself.
        pairs: `(host, port)` pairs allowed exactly. The panel goes here.

    ⚠⚠ A port and a pair are different permissions and cannot be merged. "A port on any host"
    for the panel would mean a foreign machine on the same port number counts as
    own; "loop only" for the database would not work at all — its address is from the
    compose network. Checked the other way: a guard with one common list let a foreign
    host on the panel port through.

    ⚠ A non-tuple is let through: unix sockets and other non-network things — you cannot
    go outside by them, and falling on them means falling on internal python mechanics.
    """
    if not isinstance(address, tuple) or len(address) < 2:
        return True

    host, port = str(address[0]), int(address[1] or 0)

    if port in TESTS_NET_PORTS or port in tuple(ports):
        return True

    return (host, port) in tuple(pairs)


def tests_net_guard(monkeypatch, what: str = '', ports=(), pairs=(),
                     hint: str = '') -> None:
    """Forbid the test outgoing connections. Called from a fixture with `autouse=True`.

    Search: forbid outgoing connections in the test, autouse network fence for the suite, block the outside world in tests

    Args:
        monkeypatch: the pytest fixture — by it the substitution is removed with the test.
        what: test name for the refusal text (`request.node.name`).
        ports: service ports allowed on any host, beyond the default.
        pairs: `(host, port)` pairs — the panel goes here.
        hint: what to use instead of a live call — the project stub names.

    ⚠ The guard lives in `conftest`, not as a separate test, because a violation
    here is **invisible**: a forgotten stub does not paint the test red, it passes — only
    it goes to a foreign system and does work there.
    """
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def check(address) -> None:
        if tests_net_allowed(address, ports, pairs):
            return

        raise AssertionError(
            f'test "{what or "?"} went outside: {address}. '
            + (hint or 'External calls must go through a stub.'))

    def connect(self, address):
        check(address)

        return real_connect(self, address)

    def connect_ex(self, address):
        check(address)

        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, 'connect', connect)
    monkeypatch.setattr(socket.socket, 'connect_ex', connect_ex)
