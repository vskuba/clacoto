"""Second-generation socket.io client (Engine.IO 3) over `websockets`, no browser.

Search: socket.io 2 client without a browser, engine.io 3 websocket handshake, chat of a site over websockets
Documentation: socketio_chat

The chat of many sites runs on socket.io, and the page keeps it for a few events:
the dialog list, messages, read receipts. A Chromium tab costs hundreds of
megabytes and tens of seconds for that, while the protocol itself is text frames
over a websocket. Mechanics and pitfalls — `clacoto-tools/docs/tool/socketio_chat.md`. The dependency is
`websockets` (≥ 13: the `additional_headers` argument), imported lazily.

    async with socketio_v2_open(url) as sock:
        await sock.emit('message', {'type': 'cl_ch_all', 'data': {...}})
        event, args = await sock.next(15)

⚠ Second-generation servers only (`EIO=3`, the page carries `socket.io 2.x`):
the third and fourth generations have a different handshake and a different ping
— which side sends the ping is the version's call. The mark of a second-
generation site is `socket.io.2.*.js` in the markup.

⚠ Websocket only, no polling (`transport=polling`): a server that offers no
upgrade (`"upgrades": []`) still accepts the websocket right away — that is
exactly what the page does.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl


# Engine.IO 3: packet types — the first digit of the frame.
SOCKETIO_V2_OPEN = '0'
SOCKETIO_V2_PING = '2'
SOCKETIO_V2_PONG = '3'
SOCKETIO_V2_MESSAGE = '4'

# Socket.IO 2 inside a `4` packet: `0` — joined a namespace, `2` — an event,
# `4` — namespace refusal (usually authorization).
SOCKETIO_V2_CONNECT = '0'
SOCKETIO_V2_EVENT = '2'
SOCKETIO_V2_ERROR = '4'

# How long we wait for the handshake. The server answers `0{…}` and `40` in
# fractions of a second; past ten — either the wrong address or we are not let in.
SOCKETIO_V2_OPEN_SEC = 10

# Cap for a single frame. The chat server sends the whole message list in one
# frame, and the `websockets` default of 1 MB is the wall a long transcript
# bursts on.
SOCKETIO_V2_FRAME_MAX = 2 ** 24


class SocketIoV2Error(Exception):
    """The socket did not open, the server refused the namespace, or closed the connection."""


class SocketIoV2:
    """An open connection: send events and read the next ones.

    ⚠ In Engine.IO 3 the ping is sent by the **client**, and the server answers
    `3`. While the connection is in use, `next` sends the ping itself by
    `pingInterval` — otherwise the server silently closes the socket after
    `pingInterval + pingTimeout`.
    """

    def __init__(self, ws, hello: dict):
        self.ws = ws
        self.hello = hello
        self.sid = str(hello.get('sid') or '')
        self._ping_every = max(1.0, float(hello.get('pingInterval') or 25000) / 1000)
        self._ping_at = asyncio.get_running_loop().time() + self._ping_every

    async def emit(self, event: str, *args) -> None:
        """Sends the `event` with arguments — a `42["event", …]` frame."""
        await self.ws.send(SOCKETIO_V2_MESSAGE + SOCKETIO_V2_EVENT
                           + json.dumps([event, *args], ensure_ascii=False))

    async def next(self, timeout: float) -> tuple[str, list]:
        """The server's next event: `(name, args)`.

        Raises:
            asyncio.TimeoutError: no events within `timeout` seconds.
            SocketIoV2Error: the server closed the connection or refused the namespace.

        Pings, pongs and service packets are swallowed here: the caller has no
        use for them, and if it missed a ping the server would close the socket.
        """
        loop = asyncio.get_running_loop()
        end = loop.time() + float(timeout)

        while True:
            now = loop.time()
            if now >= end:
                raise asyncio.TimeoutError()

            if now >= self._ping_at:
                await self.ws.send(SOCKETIO_V2_PING)
                self._ping_at = now + self._ping_every

            try:
                raw = await asyncio.wait_for(self.ws.recv(),
                                             min(end, self._ping_at) - now)
            except asyncio.TimeoutError:
                continue
            except _closed() as e:
                raise SocketIoV2Error(f'server closed the connection: {e}')

            event = _event(raw)
            if event is not None:
                return event

            if isinstance(raw, str) and raw.startswith(
                    SOCKETIO_V2_MESSAGE + SOCKETIO_V2_ERROR):
                # a namespace refusal mid-session — the same path as during the
                # handshake: it would say nothing, the server would just close
                raise SocketIoV2Error(f'server refused: {raw[2:][:200]}')

            if raw == SOCKETIO_V2_PING:
                await self.ws.send(SOCKETIO_V2_PONG)


@asynccontextmanager
async def socketio_v2_open(url: str, query: dict = None, headers: dict = None):
    """Opens a socket.io 2 connection and waits for joining the namespace.

    Search: open a socket.io connection and join the namespace, connect to a chat server socket.io handshake, token in the handshake query

    Args:
        url: the server address with the socket.io path —
            `wss://example.com/chat/socket.io/`. `EIO` and `transport` are appended.
        query: the handshake query string — that is how the token usually travels.
        headers: handshake headers (the chat server often checks `Origin`).

    Yields:
        SocketIoV2: an open connection; closed on exit.

    Raises:
        SocketIoV2Error: did not open, sent no handshake, or refused (`44`).
    """
    import websockets

    address = _address(url, query)

    try:
        ws = await websockets.connect(address, additional_headers=headers or None,
                                      max_size=SOCKETIO_V2_FRAME_MAX,
                                      open_timeout=SOCKETIO_V2_OPEN_SEC)
    except Exception as e:
        raise SocketIoV2Error(f'socket did not open: {type(e).__name__}: {e}')

    try:
        hello = await _handshake(ws)
        yield SocketIoV2(ws, hello)
    finally:
        await ws.close()


async def _handshake(ws) -> dict:
    """Waits for `0{…}` and `40`; returns the handshake parameters."""
    hello = None
    try:
        loop = asyncio.get_running_loop()
        end = loop.time() + SOCKETIO_V2_OPEN_SEC
        while True:
            raw = await asyncio.wait_for(ws.recv(), max(0.01, end - loop.time()))
            if raw.startswith(SOCKETIO_V2_MESSAGE + SOCKETIO_V2_CONNECT):
                return hello or {}
            if raw.startswith(SOCKETIO_V2_MESSAGE + SOCKETIO_V2_ERROR):
                raise SocketIoV2Error(f'server refused: {raw[2:][:200]}')
            if raw.startswith(SOCKETIO_V2_OPEN):
                hello = json.loads(raw[1:] or '{}')
    except asyncio.TimeoutError:
        raise SocketIoV2Error('server sent no handshake')
    except _closed() as e:
        raise SocketIoV2Error(f'server closed the connection during handshake: {e}')


def _closed():
    """The "connection closed" exception class — `websockets` imports lazily."""
    from websockets.exceptions import ConnectionClosed

    return ConnectionClosed


def _event(raw) -> tuple[str, list] | None:
    """A `42["name", …]` frame — into `(name, args)`; anything else — `None`."""
    head = SOCKETIO_V2_MESSAGE + SOCKETIO_V2_EVENT
    if not isinstance(raw, str) or not raw.startswith(head):
        return None

    # A frame with an acknowledgment carries a number between `42` and `[`: `421["…"]`.
    body = raw[len(head):].lstrip('0123456789')
    try:
        packet = json.loads(body)
    except ValueError:
        return None

    if not isinstance(packet, list) or not packet:
        return None

    return str(packet[0]), packet[1:]


def _address(url: str, query: dict | None) -> str:
    """The handshake address: own query plus `EIO=3&transport=websocket`."""
    parts = urlsplit(url)
    pairs = dict(parse_qsl(parts.query))
    pairs.update({k: str(v) for k, v in (query or {}).items() if v is not None})
    pairs.update({'EIO': '3', 'transport': 'websocket'})

    return urlunsplit((parts.scheme, parts.netloc, parts.path or '/',
                       urlencode(pairs), ''))
