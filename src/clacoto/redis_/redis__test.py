"""`redis__test`: the client address and string reading — offline, without a Redis server.

The server is not started: `Redis.from_url` is set up silently, the socket is not opened (that
is a separate safety-net test), and `redis_text` is a pure function over what `get` returned.
What is checked is what surfaces in a live Redis only as a foreign `401`: the value must
come as a string, not a Python `b'…'`, and there is one client per process.
"""
import socket
import sys
from pathlib import Path

# pytest slips this file's directory into sys.path, and `import redis_` trips
# over the neighbouring `redis_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.redis_.redis_ as mod
from clacoto.redis_.redis_ import redis_conn_get, redis_text


# ————— a string from what get returned —————


def test_redis_text_returns_decoded_bytes_not_their_repr():
    """The module's main trap: `str(b'token')` is `b'token'` with the letter `b`, not the value."""
    raw = b'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9'
    assert redis_text(raw) == 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9'
    assert redis_text(raw) != str(raw) and not redis_text(raw).startswith("b'")


def test_redis_text_keeps_non_ascii():
    """UTF-8 from Redis arrives as it is, without a `\\x…` ladder and without losses."""
    assert redis_text('токен-панель'.encode('utf-8')) == 'токен-панель'


def test_redis_text_broken_bytes_replace_instead_of_raising():
    """Broken encoding — a replacement character, not `UnicodeDecodeError`: reading the cache does not drop the request."""
    assert redis_text(b'caf\xe9') == 'caf\ufffd'


def test_redis_text_none_and_empty_become_default():
    """`None` (no such key) and an empty value — `default`; without it an empty string."""
    assert redis_text(None) == '' and redis_text(b'') == '' and redis_text('') == ''
    assert redis_text(None, default='<none>') == '<none>'
    assert redis_text(b'', default='<none>') == '<none>'


def test_redis_text_scalars_come_out_as_text():
    """A number — the value's text: `0` is `'0'`, not emptiness, `default` is not substituted here."""
    assert redis_text(42) == '42'
    assert redis_text(0) == '0'
    assert redis_text(b'0', default='<none>') == '0'


# ————— the client: address from the environment, one per process —————


def test_redis_conn_get_falls_back_to_default_address(monkeypatch):
    """Without `REDIS_URL` — the default address from the docstring: host `redis`, port 6379."""
    _fresh_client(monkeypatch)
    kw = redis_conn_get().connection_pool.connection_kwargs
    assert (kw['host'], kw['port']) == ('redis', 6379)


def test_redis_conn_get_reads_url_from_env(monkeypatch):
    """`REDIS_URL` is parsed whole: host, port and database number reach the pool."""
    _fresh_client(monkeypatch, 'redis://cache-host:6380/3')
    kw = redis_conn_get().connection_pool.connection_kwargs
    assert (kw['host'], kw['port'], kw.get('db', 0)) == ('cache-host', 6380, 3)


def test_redis_conn_get_makes_one_client_per_process(monkeypatch):
    """The client lies in a module variable: a second call returns the same object, even if the address changed."""
    _fresh_client(monkeypatch, 'redis://first-host:6379')
    first = redis_conn_get()
    monkeypatch.setenv('REDIS_URL', 'redis://second-host:6379')
    assert redis_conn_get() is first


def test_redis_conn_get_client_returns_bytes_by_design(monkeypatch):
    """The client is set up without `decode_responses` — therefore strings from it are read only through `redis_text`."""
    _fresh_client(monkeypatch)
    assert redis_conn_get().connection_pool.connection_kwargs.get('decode_responses', False) is False


def test_redis_conn_get_empty_url_fails_loud_and_is_not_remembered(monkeypatch):
    """An empty `REDIS_URL` is not silently replaced by a default: the address is not parsed — an explicit error."""
    _fresh_client(monkeypatch, '')
    with pytest.raises(ValueError, match='must specify one of the following schemes'):
        redis_conn_get()
    assert mod._conn is None  # the broken client did not stay in the module — fix the env, it will work


def test_redis_client_setup_opens_no_socket(monkeypatch):
    """The offline safety net: `from_url` does not open a socket — the address in env may be live too."""
    _fresh_client(monkeypatch, 'redis://127.0.0.1:6379')
    _no_sockets(monkeypatch)
    assert redis_conn_get() is not None


# ————— helpers —————


def _fresh_client(monkeypatch, url=None):
    """The client from scratch: the module cache is reset (it returns after the test), `REDIS_URL` is set or removed."""
    monkeypatch.setattr(mod, '_conn', None)
    if url is None:
        monkeypatch.delenv('REDIS_URL', raising=False)
    else:
        monkeypatch.setenv('REDIS_URL', url)


def _no_sockets(monkeypatch):
    """Any way out to the network in this test — an immediate error, not a quiet request to a live server."""
    def _boom(*_args, **_kwargs):
        raise AssertionError('test touched the network')

    monkeypatch.setattr(socket, 'socket', _boom)
    monkeypatch.setattr(socket, 'create_connection', _boom)