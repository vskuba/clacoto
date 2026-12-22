"""Tests of the WebSocket client: the handshake, the frames, a message from fragments — offline, on a stand-in socket.

No sockets outward: `create_connection` is replaced, the answer bytes are put into
`FakeSock`, which gives them out by pieces on `recv`. The protocol mechanics is checked:
the handshake header, the masking and the length of the client frames, the assembly of the
message up to FIN, the answer to a ping, the close/mask/break errors.
"""
import base64
import struct

import pytest

import clacoto_tools.adb_.adb_ws as ws
from clacoto_tools.adb_.adb_ws import adb_ws_open, adb_ws_recv, adb_ws_send

# A correct server answer to the handshake; the accept line — from the RFC 6455 example.
H101 = (b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
        b'Connection: Upgrade\r\nSec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n')


class FakeSock:
    """The socket fake: `recv` picks bytes from the stream (`chunk` at a time), `sendall` records."""

    def __init__(self, stream=b'', chunk=99999):
        self.buf = bytearray(stream)
        self.chunk = chunk
        self.sent = bytearray()

    def recv(self, count):
        n = min(count, self.chunk, len(self.buf))
        data = bytes(self.buf[:n])
        del self.buf[:n]
        return data

    def sendall(self, data):
        self.sent += data


# ————— the handshake —————

def test_open_sends_rfc_handshake_and_returns_socket(monkeypatch):
    """The handshake request: the route, Host, the Upgrade headers, and a valid 16-byte key."""
    sock = _serve(monkeypatch, FakeSock(H101))
    assert adb_ws_open('ws://127.0.0.1:9222/devtools/page/ABC') is sock
    request = bytes(sock.sent).decode('ascii')
    first, _, rest = request.partition('\r\n')
    assert first == 'GET /devtools/page/ABC HTTP/1.1'
    assert 'Host: 127.0.0.1:9222' in rest
    assert 'Upgrade: websocket' in rest and 'Connection: Upgrade' in rest
    assert 'Sec-WebSocket-Version: 13' in rest
    key = [line.split(': ')[1] for line in rest.split('\r\n') if line.startswith('Sec-WebSocket-Key')][0]
    assert len(base64.b64decode(key)) == 16


def test_open_keeps_query_in_path(monkeypatch):
    """The query in the URL — part of the route, otherwise DevTools answers on an empty path."""
    sock = _serve(monkeypatch, FakeSock(H101))
    adb_ws_open('ws://h:1/devtools/page/X?trace=1')
    assert bytes(sock.sent).startswith(b'GET /devtools/page/X?trace=1 HTTP/1.1\r\n')


def test_open_defaults_to_port_80(monkeypatch):
    """The port in the URL is not given — the standard unprotected 80."""
    seen = []
    monkeypatch.setattr(ws.socket, 'create_connection',
                        lambda addr, timeout=None: seen.append(addr) or FakeSock(H101))
    adb_ws_open('ws://devtools.local/page')
    assert seen == [('devtools.local', 80)]


def test_open_rejects_non_101(monkeypatch):
    """The answer is not 101 — the handshake is rejected with the answer text, not a silent junk socket."""
    _serve(monkeypatch, FakeSock(b'HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n'))
    with pytest.raises(RuntimeError, match='rejected'):
        adb_ws_open('ws://h:1/devtools/page/gone')


def test_open_dropped_handshake_raises(monkeypatch):
    """The connection broke before the end of the headers — an error, not a hang."""
    _serve(monkeypatch, FakeSock(b'HTTP/1.1 101 Switching Protocols\r\n'))
    with pytest.raises(RuntimeError, match='broke'):
        adb_ws_open('ws://h:1/p')


# ————— sending the frames —————

def test_send_masks_text_frame():
    """A short message: FIN|0x1, MASK|len, a 4-byte mask; on the wire the text reads only after demask."""
    sock = FakeSock()
    adb_ws_send(sock, 'abc')
    opcode, payload = _client_decode(bytes(sock.sent))
    assert opcode == 0x1 and payload == b'abc'


@pytest.mark.parametrize('size', [125, 126, 65535, 65536])
def test_send_chooses_length_form_at_boundaries(size):
    """The boundaries of the length encoding: <126 short, then 2 and 8 bytes; the payload is not spoiled."""
    sock = FakeSock()
    adb_ws_send(sock, 'x' * size)
    opcode, payload = _client_decode(bytes(sock.sent))
    assert opcode == 0x1 and payload == b'x' * size


def test_send_counts_utf8_bytes_not_chars():
    """The length in the header — the utf-8 bytes, otherwise the server will cut a non-ASCII message."""
    sock = FakeSock()
    adb_ws_send(sock, 'café')
    opcode, payload = _client_decode(bytes(sock.sent))
    assert sock.sent[1] & 0x7F == len("café".encode("utf-8"))
    assert payload.decode('utf-8') == 'café'


# ————— receiving the messages —————

def test_recv_returns_simple_text_message():
    """One frame with FIN — a ready message."""
    assert adb_ws_recv(FakeSock(_srv(0x1, b'{"id":1}'))) == '{"id":1}'


def test_recv_assembles_fragments_until_fin():
    """The answer is cut into frames: the continuation frames are glued into one message."""
    sock = FakeSock(_srv(0x1, b'pri', fin=False) + _srv(0x0, b'v', fin=False) + _srv(0x0, b'et', fin=True))
    assert adb_ws_recv(sock) == 'privet'


@pytest.mark.parametrize('size', [126, 300, 70000])
def test_recv_reads_extended_lengths(size):
    """The lengths of the 126 and 127 forms: 2 and 8 bytes of extension — as much as promised, as much is read."""
    assert adb_ws_recv(FakeSock(_srv(0x1, b'y' * size))) == 'y' * size


def test_recv_survives_byte_at_a_time_delivery():
    """The answer comes one byte per recv — `_recv_exact` completes the frame to the end."""
    assert adb_ws_recv(FakeSock(_srv(0x1, b'ok'), chunk=1)) == 'ok'


def test_recv_answers_ping_with_masked_pong():
    """A server ping must get a pong with the same payload — otherwise DevTools breaks the connection."""
    sock = FakeSock(_srv(0x9, b'piu') + _srv(0x1, b'ok'))
    assert adb_ws_recv(sock) == 'ok'
    opcode, payload = _client_decode(bytes(sock.sent))
    assert opcode == 0xA and payload == b'piu'


def test_recv_close_raises():
    """A close from the server — an error, not an empty string as a real message."""
    with pytest.raises(RuntimeError, match='closed by the server'):
        adb_ws_recv(FakeSock(_srv(0x8)))


def test_recv_rejects_masked_server_frame():
    """A masked frame from the server — an RFC violation; it cannot be decoded silently."""
    with pytest.raises(RuntimeError, match='masked'):
        adb_ws_recv(FakeSock(_srv(0x1, b'hi', masked=True)))


def test_recv_raises_on_cut_midframe():
    """The connection broke in the middle of a message — an error, not a shortened text."""
    with pytest.raises(RuntimeError, match='broke'):
        adb_ws_recv(FakeSock(_srv(0x1, b'abcdef')[:-2]))


# ————— known defects (not fixed, marked) —————

def test_open_keeps_frame_that_came_with_headers(monkeypatch):
    """The first frame in the same packet as the 101 answer must live to reach the first `adb_ws_recv`."""
    _serve(monkeypatch, FakeSock(H101 + _srv(0x1, b'event')))
    sock = adb_ws_open('ws://h:1/devtools/page/ABC')
    assert adb_ws_recv(sock) == 'event'


def test_open_empty_path_defaults_to_root(monkeypatch):
    """A URL without a path — the route must fold into `/`, otherwise the HTTP request is invalid."""
    sock = _serve(monkeypatch, FakeSock(H101))
    adb_ws_open('ws://h')
    assert bytes(sock.sent).startswith(b'GET / HTTP/1.1\r\n')


def _srv(opcode, payload=b'', fin=True, masked=False):
    """A server frame as on the wire: FIN|opcode, the length (short/126/127), optionally the mask flag."""
    head = bytearray([(0x80 if fin else 0) | opcode])
    if len(payload) < 126:
        head.append(len(payload) | (0x80 if masked else 0))
    elif len(payload) < 65536:
        head.append(126 | (0x80 if masked else 0))
        head += struct.pack('!H', len(payload))
    else:
        head.append(127 | (0x80 if masked else 0))
        head += struct.pack('!Q', len(payload))
    return bytes(head) + payload + (b'\x00' * 4 if masked else b'')


def _client_decode(frame):
    """A client frame from the wire: (opcode, payload) + a check that nothing extra is there and the mask is set."""
    assert frame[0] & 0x80, 'the frame must have FIN'
    assert frame[1] & 0x80, 'the client frame must be masked'
    n = frame[1] & 0x7F
    off = 2
    if n == 126:
        n = struct.unpack('!H', frame[2:4])[0]
        off = 4
    elif n == 127:
        n = struct.unpack('!Q', frame[2:10])[0]
        off = 10
    mask = frame[off:off + 4]
    body = frame[off + 4:off + 4 + n]
    assert len(frame) == off + 4 + n, 'nothing extra is left in the frame'
    return frame[0] & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(body))


def _serve(monkeypatch, sock):
    """`create_connection` — onto the stand-in socket; returns the socket itself for the byte check."""
    monkeypatch.setattr(ws.socket, 'create_connection', lambda addr, timeout=None: sock)
    return sock