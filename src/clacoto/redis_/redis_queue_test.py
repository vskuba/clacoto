"""`redis_queue_test`: the RQ queue cache — one name one object, created on demand (without Redis).

Redis is not started: `Queue` from rq is a wrapper over a name and a connection, the constructor
opens no socket (the last test checks that with a safety net). We look at what in a live worker
shows up only as doubled tasks and a drifting connection: a repeated `init` does not recreate the
queue, and `get` for an already created name does not ask for the connection again.
"""
import socket
import sys
from pathlib import Path

import pytest

# pytest slips this file's directory into sys.path, and `import redis_` trips
# over the neighbouring `redis_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import clacoto.redis_.redis_queue as mod
from clacoto.redis_.redis_queue import redis_queue_get, redis_queue_init


# ————— creation by a list —————


def test_redis_queue_init_creates_queue_per_name(monkeypatch):
    """`init` creates a wrapper for every name; the connection — one for all queues."""
    conns = _wire(monkeypatch)
    cache = redis_queue_init(['emails', 'sms'])

    assert sorted(cache) == ['emails', 'sms']
    assert [cache['emails'].name, cache['sms'].name] == ['emails', 'sms']
    assert cache['emails'].connection is cache['sms'].connection is conns[0]


def test_redis_queue_init_keeps_queue_created_earlier(monkeypatch):
    """The app start ran twice: an existing queue is not recreated, the object is the same."""
    _wire(monkeypatch)
    first = redis_queue_init(['emails'])['emails']
    assert redis_queue_init(['emails'])['emails'] is first


def test_redis_queue_init_returns_whole_cache_not_a_copy(monkeypatch):
    """`init` returns the whole process cache — the very same dictionary every time."""
    _wire(monkeypatch)
    cache = redis_queue_init(['a'])
    assert redis_queue_init(['b']) is cache
    assert sorted(cache) == ['a', 'b']


# ————— lazy creation by a single name —————


def test_redis_queue_get_creates_queue_on_first_demand_only(monkeypatch):
    """`queue_init` is not required: `get` creates the queue itself, exactly once per name."""
    conns = _wire(monkeypatch)
    queue = redis_queue_get('emails')

    assert isinstance(queue, Queue) and queue.name == 'emails'
    assert queue.connection is conns[0]
    assert redis_queue_get('emails') is queue
    assert len(conns) == 1  # a ready queue does not go for the connection

    redis_queue_get('sms')
    assert len(conns) == 2  # a new name — one new request for the connection


def test_redis_queue_init_empty_list_keeps_cache(monkeypatch):
    """An empty queue list is not an error: the cache stays as it was."""
    _wire(monkeypatch)
    redis_queue_init(['a'])

    assert sorted(redis_queue_init([])) == ['a']


def test_redis_queue_setup_opens_no_socket(monkeypatch):
    """The offline safety net: the `Queue` wrapper opens no socket — the queue name can be anything safely."""
    _wire(monkeypatch)
    _no_sockets(monkeypatch)

    assert redis_queue_init(['emails'])['emails'] is not None


@pytest.fixture(autouse=True, scope='module')
def _rq_modules():
    """rq (~33 MB RSS, redis behind it) at run time, not at collection: every xdist worker
    collects every file, so a collection-time import lands in all workers at once. With
    `--dist loadfile` only the worker that owns this file pays."""
    global Queue
    from rq import Queue
    yield


# ————— helpers —————


def _wire(monkeypatch):
    """The queue cache from scratch and a connection stand-in; returns the list of requests for it."""
    monkeypatch.setattr(mod, '_redis_queues_cache', {})
    conn = _Conn()
    conns = []

    def fake_conn_get():
        conns.append(conn)
        return conn

    monkeypatch.setattr(mod, 'redis_conn_get', fake_conn_get)

    return conns


def _no_sockets(monkeypatch):
    """Any way out to the network in this test — an immediate error, not a quiet request to a live server."""
    def _boom(*_args, **_kwargs):
        raise AssertionError('test touched the network')

    monkeypatch.setattr(socket, 'socket', _boom)
    monkeypatch.setattr(socket, 'create_connection', _boom)


class _Conn:
    """A stand-in for the connection: the queues must have the very thing `redis_conn_get` gave."""