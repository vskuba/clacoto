# socket.io 2 without a browser: the site's chat by text frames

> The chat of many sites runs over socket.io, and a Chromium tab is kept alive for the sake of three events.
> The protocol is text frames over a websocket, and a client for it is a hundred and fifty lines.
> The module — `clacoto_tools/socketio_/socketio_v2.py`.

## 1. How to call

```python
from socketio_.socketio_v2 import socketio_v2_open, SocketIoV2Error

async with socketio_v2_open('wss://example.com/chat/socket.io/',
                            query={'token': token, 'type': 'model'},
                            headers={'Origin': 'https://example.com'}) as sock:
    await sock.emit('message', {'type': 'cl_ch_all', 'data': {...}, 'key': key})
    event, args = await sock.next(15)     # ('message', [{...}])
```

The request-answer scheme over events is different for each site (one's answer carries the same
`key`, another's — its own event), so the matching is the caller's business:
read `next` in a loop until the needed one arrives.

## 2. Pitfalls

* ⚠⚠ **The second generation only** (`EIO=3`). The sign — `socket.io.2.*.js` in the page markup.
  The third and fourth generations have a different handshake, and the **ping is sent by the
  server**, not the client: this module does not work with them.
* ⚠ In EIO 3 the **client sends the ping** (`2`), the server answers `3`. `next` sends it itself by the
  `pingInterval` from the handshake — a silent client the server closes after
  `pingInterval + pingTimeout` without a word.
* ⚠ A frame over 1 MB — the `websockets` default — and a long message list tears the
  connection. The limit is raised to 16 MB (`SOCKETIO_V2_FRAME_MAX`).
* ⚠ The live HTTP watcher in tests (`http_mock`) stands on the httpx transport and **does not catch
  websockets** — in the project's suite the client is substituted with a stub entirely.
* A namespace refusal (`44…`, usually authorization) — `SocketIoV2Error`, not silence.
