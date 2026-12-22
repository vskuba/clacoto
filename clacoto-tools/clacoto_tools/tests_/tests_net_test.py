"""Tests for tests_net: the "may it go outside" decision and the connect stub — without network.

Not a single real connection: where the guard must let an address through,
the real connect is substituted with an observer before installing the guard — only
the handover is checked, not the network.
"""
import socket

import pytest

import clacoto_tools.tests_.tests_net as net
from clacoto_tools.tests_.tests_net import TESTS_NET_PORTS


# ————— decision —————


def test_allowed_service_ports_on_any_host():
    """Service ports from the constant are allowed on any host: database and cache are own."""
    assert set(TESTS_NET_PORTS) == {3306, 6379}
    assert net.tests_net_allowed(('db.internal', 3306)) is True
    assert net.tests_net_allowed(('10.20.0.5', 6379)) is True
    assert net.tests_net_allowed(('db.internal', 3307)) is False  # the neighbouring port is already foreign


def test_allowed_extra_ports_from_caller():
    """A suite service port is passed by the ports argument — it is own on any host."""
    assert net.tests_net_allowed(('api.host', 8090), ports=(8090,)) is True
    assert net.tests_net_allowed(('api.host', 8091), ports=(8090,)) is False


def test_allowed_exact_pairs_only():
    """A pair from pairs is exact: the same port on a foreign host is already forbidden."""
    assert net.tests_net_allowed(('127.0.0.1', 8000), pairs=(('127.0.0.1', 8000),)) is True
    assert net.tests_net_allowed(('evil.example', 8000), pairs=(('127.0.0.1', 8000),)) is False


def test_allowed_foreign_port_denied_by_default():
    """A foreign port without reservations — forbidden: this is how doc pages do not leak to the internet."""
    assert net.tests_net_allowed(('example.com', 443)) is False


def test_allowed_passes_through_non_inet_addresses():
    """A unix socket — a string or a one-field tuple: not a network address, do not touch."""
    assert net.tests_net_allowed('/run/worker.sock') is True
    assert net.tests_net_allowed(('/tmp/s',)) is True


def test_allowed_coerces_string_port():
    """A port from env comes as a string — the comparison is still by number."""
    assert net.tests_net_allowed(('db.internal', '3306')) is True


# ————— connect stub —————


def test_guard_blocks_foreign_address(monkeypatch):
    """A foreign address raises AssertionError with the address — the suite will not go outside."""
    net.tests_net_guard(monkeypatch, what='some_test')

    with socket.socket() as sock:
        with pytest.raises(AssertionError) as err:
            sock.connect(('93.184.216.34', 443))

    assert 'some_test' in str(err.value)
    assert '93.184.216.34' in str(err.value)


def test_guard_names_hint_when_given(monkeypatch):
    """The hint from hint lands in the text — a red suite itself says what to do."""
    net.tests_net_guard(monkeypatch, what='chat_test', hint='wrap in http_mock')

    with socket.socket() as sock:
        with pytest.raises(AssertionError) as err:
            sock.connect_ex(('8.8.8.8', 53))

    assert 'wrap in http_mock' in str(err.value)


def test_guard_default_message_points_to_stub(monkeypatch):
    """Without hint the text refers to the stub — the suite does not guess, it goes to look at it."""
    net.tests_net_guard(monkeypatch, what='plain_test')

    with socket.socket() as sock:
        with pytest.raises(AssertionError) as err:
            sock.connect(('example.com', 443))

    assert 'stub' in str(err.value)


def test_guard_forwards_allowed_addresses(monkeypatch):
    """An allowed address reaches the real connect — the guard does not swallow it."""
    seen: list = []
    monkeypatch.setattr(socket.socket, 'connect', lambda self, address: seen.append(address))
    net.tests_net_guard(monkeypatch, ports=(7777,), pairs=(('127.0.0.1', 8000),))

    with socket.socket() as sock:
        sock.connect(('some.host', 7777))   # a port from ports — let through
        sock.connect(('127.0.0.1', 8000))   # an exact pair — let through

    assert seen == [('some.host', 7777), ('127.0.0.1', 8000)]


def test_guard_default_ports_pass_and_rest_raise(monkeypatch):
    """Without args: mysql/redis ports pass on any host, the rest — a wall."""
    seen: list = []
    monkeypatch.setattr(socket.socket, 'connect', lambda self, address: seen.append(address))
    net.tests_net_guard(monkeypatch, what='default_ports')

    with socket.socket() as sock:
        sock.connect(('db.container', 3306))
        with pytest.raises(AssertionError):
            sock.connect(('db.container', 3307))

    assert seen == [('db.container', 3306)]


def test_guard_forwards_allowed_to_connect_ex(monkeypatch):
    """connect_ex is also an exit point: an allowed address is returned to the stub."""
    seen: list = []
    monkeypatch.setattr(socket.socket, 'connect_ex',
                        lambda self, address: (seen.append(address), 0)[1])
    net.tests_net_guard(monkeypatch, ports=(6379,))

    with socket.socket() as sock:
        assert sock.connect_ex(('cache.internal', 6379)) == 0
        with pytest.raises(AssertionError):
            sock.connect_ex(('cache.internal', 6380))

    assert seen == [('cache.internal', 6379)]
