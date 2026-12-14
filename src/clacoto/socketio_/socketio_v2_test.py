"""`socketio_v2` tests: handshake address, frame parsing, pings and socket states — offline.

No live server: `websockets.connect` is replaced, the socket is a fake `_FakeWs`
with a frame queue and a send log. What is checked is the real protocol design:
`EIO=3` in the address, numbered ack frames, a pong for each server ping, the
client ping on schedule, namespace refusal, and closing the socket on every exit.
"""
import asyncio
import json

import pytest
import websockets
from websockets.exceptions import ConnectionClosed

import clacoto.socketio_.socketio_v2 as mod
from clacoto.socketio_.socketio_v2 import (SOCKETIO_V2_FRAME_MAX, SOCKETIO_V2_OPEN_SEC,
                                   SocketIoV2, SocketIoV2Error, socketio_v2_open,
                                   _address, _closed, _event, _handshake)


# ————— handshake address —————

def _query_of(address):
    """The address query string as a dict — pair order does not matter."""
    from urllib.parse import parse_qsl, urlsplit

    return dict(parse_qsl(urlsplit(address).query))


def test_address_appends_eio3_and_websocket():
    """A bare address gets `EIO=3&transport=websocket` — second generation, websocket."""
    addr = _address('wss://chat.example.com/socket.io/', None)
    assert addr.startswith('wss://chat.example.com/socket.io/')
    assert _query_of(addr) == {'EIO': '3', 'transport': 'websocket'}


def test_address_keeps_own_query_and_overrides_generation():
    """One's own token arrives, and foreign `EIO`/`transport` from the link are overridden."""
    addr = _address('wss://h/socket.io/?token=abc&EIO=4&transport=polling',
                    {'token': 'xyz'})
    assert _query_of(addr) == {'token': 'xyz', 'EIO': '3', 'transport': 'websocket'}


def test_address_drops_none_and_stringifies_values():
    """A `None` in the query — the parameter is absent entirely, numbers travel as text."""
    assert _query_of(_address('wss://h/sio', {'token': None, 'room': 7})) == \
        {'room': '7', 'EIO': '3', 'transport': 'websocket'}


def test_address_empty_path_becomes_root_and_fragment_dropped():
    """An empty path becomes `/`, the page anchor never flies into the handshake."""
    addr = _address('wss://h#chat', None)
    assert addr.startswith('wss://h/?') and '#' not in addr


# ————— event frame parsing —————

def test_event_plain_frame_parsed():
    """A `42["name", args…]` — into the pair `(name, args)`."""
    assert _event('42["message",{"type":"cl_ch_all"}]') == \
        ('message', [{'type': 'cl_ch_all'}])


def test_event_ack_number_between_head_and_body_skipped():
    """An ack number between `42` and `[` (`427[…]`, `420[…]`) is not part of the name."""
    assert _event('427["e",1]') == ('e', [1])
    assert _event('420["e"]') == ('e', [])


def test_event_without_args_and_unicode_in_args_kept():
    """An event without args — empty list; Cyrillic in args is not escaped."""
    assert _event('42["ping"]') == ('ping', [])
    assert _event('42["m","привет"]') == ('m', ['привет'])


def test_event_first_element_always_stringified():
    """The server sent the name as a number — the name is still text, args intact."""
    assert _event('42[1,"x"]') == ('1', ['x'])


def test_event_service_and_malformed_frames_are_none():
    """Ping/pong/connect/refusal, a binary frame, broken JSON and an empty list — not an event."""
    for raw in ('2', '3', '40', '44nope', b'42["e"]', '42', '42123',
                '42[oops', '42{"a":1}', '42[]'):
        assert _event(raw) is None, raw


# ————— handshake parameters in the connection —————

def test_socket_sid_and_ping_defaults():
    """`sid` as text (and empty when absent); `pingInterval` from milliseconds to seconds."""
    async def check():
        bare = SocketIoV2(_FakeWs(), {})
        assert bare.sid == '' and bare._ping_every == 25.0

        fast = SocketIoV2(_FakeWs(), {'sid': 7, 'pingInterval': 45000})
        assert fast.sid == '7' and fast._ping_every == 45.0

        # zero as "no value" — the default 25 s; too frequent — no sooner than once a second
        zero = SocketIoV2(_FakeWs(), {'pingInterval': 0})
        assert zero._ping_every == 25.0
        assert SocketIoV2(_FakeWs(), {'pingInterval': 100})._ping_every == 1.0
    asyncio.run(check())


def test_closed_exposes_real_connection_closed():
    """`except _closed()` catches exactly `websockets.exceptions.ConnectionClosed`."""
    assert _closed() is ConnectionClosed


# ————— sending an event —————

def test_emit_frame_shape_and_unicode():
    """An event — exactly one frame `42[name, args…]`, Cyrillic without unicode escapes."""
    async def check():
        ws = _FakeWs()
        sock = SocketIoV2(ws, {})
        await sock.emit('message', {'text': 'привет'}, 'хвост')
        assert len(ws.sent) == 1
        frame = ws.sent[0]
        assert frame.startswith('42') and json.loads(frame[2:]) == \
            ['message', {'text': 'привет'}, 'хвост']
        assert 'привет' in frame and '\\u' not in frame
    asyncio.run(check())


# ————— reading the next event —————

def _sock(frames=(), hello=None, ping_at='far'):
    """A connection with a fake socket; `ping_at` — far (ping stays out of the way) / now."""
    sock = SocketIoV2(_FakeWs(frames), hello or {})
    if ping_at == 'far':
        sock._ping_at = float('inf')
    else:
        sock._ping_at = asyncio.get_running_loop().time() - 0.1
    return sock


def test_next_returns_event_skipping_service_frames():
    """A pong for the server ping, the service `40` swallowed, the event returned."""
    async def check():
        sock = _sock(['3', '40', '42["e",{"a":1}]'])
        assert await sock.next(1) == ('e', [{'a': 1}])
        assert sock.ws.sent == []
    asyncio.run(check())


def test_next_answers_every_server_ping_with_pong():
    """A missed pong — the server closes the socket: every `2` must get a `3`."""
    async def check():
        sock = _sock(['2', '2', '42["e"]'])
        assert await sock.next(1) == ('e', [])
        assert sock.ws.sent == ['3', '3']
    asyncio.run(check())


def test_next_sends_client_ping_when_due_and_reschedules():
    """In Engine.IO 3 the client sends the ping: due — `2` went out, the deadline moved."""
    async def check():
        sock = _sock(['42["e"]'], {'pingInterval': 25000}, ping_at='now')
        assert await sock.next(1) == ('e', [])
        assert sock.ws.sent == ['2']
        assert sock._ping_at > asyncio.get_running_loop().time()
    asyncio.run(check())


def test_next_timeout_raises_after_deadline():
    """A silent server — `asyncio.TimeoutError` at the deadline, with no extra sending."""
    async def check():
        sock = _sock([])
        with pytest.raises(asyncio.TimeoutError):
            await sock.next(0.05)
        assert sock.ws.sent == []
    asyncio.run(check())


def test_next_closed_raises_socketio_error():
    """A break mid-read — `SocketIoV2Error`, not a bare websockets exception."""
    async def check():
        sock = _sock([ConnectionClosed(None, None)])
        with pytest.raises(SocketIoV2Error, match='closed'):
            await sock.next(1)
    asyncio.run(check())


def test_next_namespace_error_raises_socketio_error():
    """`44` mid-session — refused by the namespace, the same path as during the handshake."""
    async def check():
        sock = _sock(['44unauthorized'])
        with pytest.raises(SocketIoV2Error):
            await sock.next(0.2)
    asyncio.run(check())


# ————— handshake —————

def test_handshake_returns_hello_after_open_and_connect():
    """`0{…}` is remembered, `40` is the end; stray frames before `40` do not interfere."""
    hello = '{"sid":"s1","pingInterval":25000}'
    for frames in ([f'0{hello}', '40'], ['2', f'0{hello}', '40']):
        assert asyncio.run(_handshake(_FakeWs(frames))) == \
            {'sid': 's1', 'pingInterval': 25000}


def test_handshake_connect_without_open_is_empty_hello():
    """The server never announced itself before `40` — the handshake still succeeded, hello is empty."""
    assert asyncio.run(_handshake(_FakeWs(['40']))) == {}


def test_handshake_namespace_rejection_named():
    """`44` — a refusal with a reason, the server text in the message."""
    with pytest.raises(SocketIoV2Error, match='NoAuth'):
        asyncio.run(_handshake(_FakeWs(['0{"sid":"s"}', '44{"message":"NoAuth"}'])))


def test_handshake_closed_raises():
    """A break during the handshake — also a `SocketIoV2Error`."""
    with pytest.raises(SocketIoV2Error, match='handshake'):
        asyncio.run(_handshake(_FakeWs([ConnectionClosed(None, None)])))


def test_handshake_timeout_raises(monkeypatch):
    """Silence past the deadline — "sent no handshake", the deadline comes from the constant."""
    monkeypatch.setattr(mod, 'SOCKETIO_V2_OPEN_SEC', 0.05)
    with pytest.raises(SocketIoV2Error, match='handshake'):
        asyncio.run(_handshake(_FakeWs([])))


# ————— opening the connection —————

def _stub_connect(ws=None, error=None):
    """Replace `websockets.connect`: the address and arguments land in `seen`, the socket too."""
    seen = {}

    async def connect(address, **kwargs):
        seen['address'], seen['kwargs'] = address, kwargs
        if error:
            raise error
        return ws

    return connect, seen


def test_open_success_yields_socket_and_closes_on_exit(monkeypatch):
    """The whole scenario: handshake, `sid`, frame cap, guaranteed close."""
    ws = _FakeWs(['0{"sid":"s1","pingInterval":25000}', '40'])
    connect, seen = _stub_connect(ws)
    monkeypatch.setattr(websockets, 'connect', connect)

    async def check():
        async with socketio_v2_open('wss://h/socket.io/', {'token': 't1'}) as sock:
            assert sock.sid == 's1' and sock._ping_every == 25.0
            assert not ws.closed
        assert ws.closed

    asyncio.run(check())
    assert _query_of(seen['address']) == {'token': 't1', 'EIO': '3',
                                          'transport': 'websocket'}
    assert seen['kwargs'] == {'additional_headers': None,
                              'max_size': SOCKETIO_V2_FRAME_MAX,
                              'open_timeout': SOCKETIO_V2_OPEN_SEC}
    # the frame cap is above the 1 MB `websockets` default — otherwise a long transcript bursts
    assert SOCKETIO_V2_FRAME_MAX == 2 ** 24


def test_open_passes_headers_and_none_for_empty(monkeypatch):
    """Headers go into `additional_headers`; empty — `None`, so as not to send junk."""
    for headers, expected in (({'Origin': 'https://h'}, {'Origin': 'https://h'}), ({}, None)):
        ws = _FakeWs(['0{}', '40'])
        connect, seen = _stub_connect(ws)
        monkeypatch.setattr(websockets, 'connect', connect)

        async def check(headers=headers):
            async with socketio_v2_open('wss://h/sio', headers=headers):
                pass

        asyncio.run(check())
        assert seen['kwargs']['additional_headers'] == expected


def test_open_connect_failure_wrapped(monkeypatch):
    """The socket did not open — the reason and type are visible in `SocketIoV2Error`."""
    connect, _ = _stub_connect(error=OSError('refused'))
    monkeypatch.setattr(websockets, 'connect', connect)

    async def check():
        async with socketio_v2_open('wss://h/sio'):
            pytest.fail('must not connect')

    with pytest.raises(SocketIoV2Error, match='OSError.*refused'):
        asyncio.run(check())


def test_open_refused_namespace_closes_socket(monkeypatch):
    """A namespace refusal after the handshake — an error and a closed socket."""
    ws = _FakeWs(['0{"sid":"s"}', '44no room'])
    connect, _ = _stub_connect(ws)
    monkeypatch.setattr(websockets, 'connect', connect)

    async def check():
        async with socketio_v2_open('wss://h/sio'):
            pytest.fail('a refused namespace yields no socket')

    with pytest.raises(SocketIoV2Error, match='no room'):
        asyncio.run(check())
    assert ws.closed


def test_open_closes_socket_even_when_body_raises(monkeypatch):
    """The `async with` body blew up — the socket is still closed."""
    ws = _FakeWs(['0{}', '40'])
    connect, _ = _stub_connect(ws)
    monkeypatch.setattr(websockets, 'connect', connect)

    async def check():
        async with socketio_v2_open('wss://h/sio'):
            raise RuntimeError('chat body')

    with pytest.raises(RuntimeError, match='chat'):
        asyncio.run(check())
    assert ws.closed


# ————— fake socket —————

class _FakeWs:
    """A `websockets` socket: a queue of incoming frames, a send log, a closed flag.

    A queue item is a frame or an exception; on an empty queue `recv` blocks like
    a live socket with nothing incoming (the caller's `wait_for` trims the wait).
    """

    def __init__(self, frames=()):
        self.frames = list(frames)
        self.sent = []
        self.closed = False

    async def send(self, data):
        self.sent.append(data)

    async def recv(self):
        if not self.frames:
            await asyncio.sleep(3600)
        item = self.frames.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    async def close(self):
        self.closed = True
