"""
A minimal WebSocket client on sockets: the handshake, the frames, the messages.

Search: minimal websocket client on sockets, handshake frames and messages, talk websocket without a library

The transport layer that knows nothing about the protocol above it (`adb_cdp`
calls it and talks with JSON calls). Written on the stdlib deliberately: the core
of the package is lean (`clacoto/requirements.txt`), and a WebSocket library is not
worth it for one handshake-frames piece of the protocol.

What is taken into account, because it is exactly what broke in practice:

- client frames must be masked, server frames are not;
- answers come in fragments — a message is assembled from frames up to FIN;
- a ping from the server requires a reply pong, otherwise a smart server (DevTools)
  closes the connection as spoiled.
"""
import base64
import os
import socket
import struct
import weakref

# The WebSocket handshake magic (RFC 6455), a protocol constant.
ADB_WS_GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

# The bytes that arrived in the same packet as the 101 answer: socket does not take
# arbitrary attributes, so the handshake tail lies here and `adb_ws_recv`
# reads it. Weak keys — the dict cleans dead sockets itself.
_WS_BACKLOG: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def adb_ws_open(url: str, timeout: float = 5.0) -> socket.socket:
    """
    Open a WebSocket connection (`ws://host:port/path`).

    Search: open a websocket connection, ws handshake to host port path, connect a websocket

    Args:
        url: the target address — for DevTools targets it is given by `adb_cdp_pages`.
        timeout: seconds for the handshake and for the socket operations.

    Returns:
        The active socket; further — `adb_ws_send` / `adb_ws_recv`.

    Raises:
        RuntimeError: the handshake was rejected or broken.
        OSError: the connection does not establish.
    """
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    # A URL without a path (`ws://host`) — the route folds to `/`: otherwise the request
    # goes out as `GET  HTTP/1.1` with two spaces and the server answers 400.
    path = (parts.path or '/') + ('?' + parts.query if parts.query else '')
    sock = socket.create_connection((parts.hostname, parts.port or 80), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode('ascii')
    handshake = (f'GET {path} HTTP/1.1\r\nHost: {parts.netloc}\r\n'
                 f'Upgrade: websocket\r\nConnection: Upgrade\r\n'
                 f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n')
    sock.sendall(handshake.encode('ascii'))
    head = b''
    while b'\r\n\r\n' not in head:
        chunk = sock.recv(4096)
        if not chunk:
            raise RuntimeError(f'the WebSocket handshake broke: {url}')
        head += chunk
    head, _, tail = head.partition(b'\r\n\r\n')
    status = head.split(b'\r\n', 1)[0]
    if b' 101 ' not in status:
        raise RuntimeError(f'the WebSocket handshake was rejected: {status.decode(errors="replace")}')
    if tail:
        # The first frame could have come in the same reading as the headers, — without
        # the saved tail this server event is lost forever.
        _WS_BACKLOG[sock] = tail
    return sock


def adb_ws_send(sock: socket.socket, payload: str) -> None:
    """
    Send a text message in one frame.

    Search: send a text message in one frame, websocket send text, write a ws message

    Args:
        sock: the socket from `adb_ws_open`.
        payload: the message text; the masking is the function's care.
    """
    _ws_frame(sock, 0x1, payload.encode('utf-8'))


def adb_ws_recv(sock: socket.socket) -> str:
    """
    Read one text message, assembling the fragments up to FIN.

    Search: read one text message assembling fragments, websocket receive until fin, read a ws message

    The service frames are handled on the spot: ping — a reply pong, close —
    an error. The binary fragments are put together silently: the DevTools server answers
    with text, and mixing frames into one message is allowed by the protocol anyway.

    Args:
        sock: the socket from `adb_ws_open`.

    Returns:
        The message text.

    Raises:
        RuntimeError: the server closed the connection, masked the frame, or the connection
            broke in the middle of a message.
    """
    message = b''
    while True:
        head = _recv_exact(sock, 2)
        fin, opcode = head[0] & 0x80, head[0] & 0x0F
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack('!H', _recv_exact(sock, 2))[0]
        elif length == 127:
            length = struct.unpack('!Q', _recv_exact(sock, 8))[0]
        if head[1] & 0x80:
            raise RuntimeError('the server masked the frame — an RFC 6455 violation')
        payload = _recv_exact(sock, length) if length else b''
        if opcode == 0x8:
            raise RuntimeError('the WebSocket was closed by the server')
        if opcode == 0x9:
            _ws_frame(sock, 0xA, payload)  # a pong for the ping
            continue
        if opcode in (0x0, 0x1, 0x2):
            message += payload
        if fin:
            return message.decode('utf-8')


def _ws_frame(sock: socket.socket, opcode: int, payload: bytes) -> None:
    """Assemble and send a frame: the header with the length, the mask, the masked payload."""
    header = bytearray([0x80 | opcode])
    if len(payload) < 126:
        header.append(len(payload) | 0x80)
    elif len(payload) < 65536:
        header.append(126 | 0x80)
        header += struct.pack('!H', len(payload))
    else:
        header.append(127 | 0x80)
        header += struct.pack('!Q', len(payload))
    mask = os.urandom(4)
    header += mask
    sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    """Read exactly count bytes; a break of the connection is an error, not an incomplete frame.

    ⚠ First of all the handshake tail is spent (see `_WS_BACKLOG`): the bytes that
    arrived in the same packet as the 101 answer, otherwise the first frame is lost.
    """
    backlog = _WS_BACKLOG.pop(sock, b'')
    data, left = backlog[:count], backlog[count:]
    if left:
        _WS_BACKLOG[sock] = left
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise RuntimeError('the connection broke in the middle of a frame')
        data += chunk
    return data