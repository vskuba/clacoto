"""Tests of `net_port`: free — a connection attempt, wait — a decision by the sign. Sockets are stand-ins."""
import socket

import clacoto_tools.net_.net_port as net_port
from clacoto_tools.net_.net_port import net_port_free, net_port_wait


# ————— free: whether the port is taken —————

def test_free_says_busy_when_someone_accepted(monkeypatch):
    """The connection was accepted — the port is taken: the answer is False, and the attempt window went to create_connection."""
    seen = {}

    def create(addr, timeout=None):
        seen['addr'], seen['timeout'] = addr, timeout
        return _Conn()

    monkeypatch.setattr(net_port.socket, 'create_connection', create)
    assert net_port_free(8123, host='0.0.0.0', timeout=0.5) is False
    assert seen == {'addr': ('0.0.0.0', 8123), 'timeout': 0.5}


def test_free_says_free_when_refused(monkeypatch):
    """Connection refused — free: True (the main household case — ConnectionRefused)."""
    def create(addr, timeout=None):
        raise ConnectionRefusedError(111, 'Connection refused')

    monkeypatch.setattr(net_port.socket, 'create_connection', create)
    assert net_port_free(8123) is True


def test_free_timeout_counts_as_free(monkeypatch):
    """An attempt timeout is an OSError too: the port counts as free, not "I don't know"."""
    def create(addr, timeout=None):
        raise socket.timeout('timed out')

    monkeypatch.setattr(net_port.socket, 'create_connection', create)
    assert net_port_free(8123) is True


# ————— wait: waiting out the needed sign —————

def test_wait_up_returns_when_port_became_busy(monkeypatch):
    """up=True: the port got taken on the third attempt — waited it out, slept step between attempts."""
    clock = _Clock()
    monkeypatch.setattr(net_port, 'net_port_free', _free_seq([True, True, False]))
    _patch_clock(monkeypatch, clock)

    assert net_port_wait(8123, up=True, timeout=10, step=0.25) is True
    assert clock.slept == [0.25, 0.25]


def test_wait_up_already_busy_returns_without_sleep(monkeypatch):
    """The port was taken from the start — no extra pauses: the first poll decides."""
    clock = _Clock()
    monkeypatch.setattr(net_port, 'net_port_free', _free_seq([False]))
    _patch_clock(monkeypatch, clock)

    assert net_port_wait(8123, up=True, timeout=10, step=0.25) is True
    assert clock.slept == []


def test_wait_down_returns_when_port_released(monkeypatch):
    """up=False: waiting for release — taken, then free — waited it out."""
    clock = _Clock()
    monkeypatch.setattr(net_port, 'net_port_free', _free_seq([False, True]))
    _patch_clock(monkeypatch, clock)

    assert net_port_wait(8123, up=False, timeout=10, step=0.5) is True
    assert clock.slept == [0.5]


def test_wait_gives_up_flag_not_exception(monkeypatch):
    """Not waiting it out is a False, not an exception; the loop runs exactly to the deadline."""
    clock = _Clock()
    monkeypatch.setattr(net_port, 'net_port_free', _free_seq([True]))
    _patch_clock(monkeypatch, clock)

    assert net_port_wait(8123, up=True, timeout=1.0, step=0.25) is False
    assert clock.slept == [0.25] * 4        # 0, .25, .5, .75 — the deadline is at t=1.0


def test_wait_clamps_last_sleep_to_deadline(monkeypatch):
    """A step larger than the remaining time — sleep exactly to the deadline, without overstaying the term."""
    clock = _Clock()
    monkeypatch.setattr(net_port, 'net_port_free', _free_seq([True]))
    _patch_clock(monkeypatch, clock)

    assert net_port_wait(8123, up=True, timeout=0.3, step=5.0) is False
    assert clock.slept == [0.3]


def test_wait_passes_port_and_host_to_probe(monkeypatch):
    """The poll goes to the very port and host that were asked for — for subnets we look from there."""
    clock = _Clock()
    calls = []

    def free(port, host='127.0.0.1'):
        calls.append((port, host))
        return False

    monkeypatch.setattr(net_port, 'net_port_free', free)
    _patch_clock(monkeypatch, clock)

    assert net_port_wait(9999, up=True, host='10.0.0.1', timeout=1, step=0.1) is True
    assert calls == [(9999, '10.0.0.1')]


# ————— stand-ins —————

class _Conn:
    """An accepted connection: a context manager without contents."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Clock:
    """Fake time: sleep moves the hand, the pause records are visible to the test."""

    def __init__(self):
        self.now = 0.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def _patch_clock(monkeypatch, clock):
    monkeypatch.setattr(net_port.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(net_port.time, 'sleep', clock.sleep)


def _free_seq(seq):
    """net_port_free looping over seq: the last entry repeats forever."""
    state = {'i': 0}

    def free(port, host='127.0.0.1'):
        value = seq[min(state['i'], len(seq) - 1)]
        state['i'] += 1
        return value

    return free
