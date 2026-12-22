# socketio_chat — a socket.io 2 chat over text frames, without a browser

> A chat page keeps a Chromium tab alive for a handful of events. `socketio_chat` speaks the socket.io 2 / Engine.IO 3 protocol directly over a websocket.

Search: socket io 2 client without a browser, engine io 3 websocket handshake, chat of a site over websockets, socketio_v2_open

## 1. Purpose

`socketio_chat` is the socket.io second-generation client. `socketio_v2_open(url, query, headers)` opens the connection and joins the namespace; `SocketIoV2.emit(event, *args)` sends an event and `next(timeout)` returns the next `(name, args)`. The dependency is `websockets` (13 or newer), imported lazily.

Use it for a site whose chat is socket.io 2 and where only a few events are needed. It does not render the page and does not run the site's JavaScript.

## 2. Commands

```python
from socketio_.socketio_v2 import socketio_v2_open, SocketIoV2Error

async with socketio_v2_open('wss://example.com/chat/socket.io/',
                            query={'token': '...'}, headers={'Origin': 'https://example.com'}) as sock:
    await sock.emit('message', {'type': 'cl_ch_all', 'data': {'room': 'support'}})
    event, args = await sock.next(15)
```

`url` is the server address including the socket.io path; `query` carries the token in the handshake; `headers` carries the origin. `next` raises `asyncio.TimeoutError` on silence and `SocketIoV2Error` on a closed or refused namespace.

## 3. How it works

The module is `clacoto_tools/socketio_/socketio_v2.py`. The client appends `EIO=3` and the websocket transport, waits for the `0{...}` handshake and the `40` namespace join, and returns an open `SocketIoV2`. A message event is a `42["event", ...]` frame; the parser returns the event name and its arguments. In Engine.IO 3 the client sends the ping (`2`) and the server answers (`3`); `next` sends it by `pingInterval` while it waits, so the server does not close an idle socket after `pingInterval + pingTimeout`. Service packets and pings are swallowed; a `44` refusal raises `SocketIoV2Error`.

The request-answer scheme over events differs by site: one answer carries the same `key`, another has its own event. Matching is the caller's business — read `next` in a loop until the needed one arrives. Only the websocket transport is used. A server that advertises no upgrades still accepts the websocket at once; the page uses the same path. The frame limit is raised to 16 MB (`SOCKETIO_V2_FRAME_MAX`), above the `websockets` default of 1 MB, because a long message list tears the connection.

## 4. Known problems

- **Second generation only.** The sign is `socket.io.2.*.js` in the page markup; generation 3 and 4 have a different handshake, and there the server sends the ping, not the client. The module does not work with them.
- **Websocket only.** A server that requires long polling is not supported; the handshake is not polled.
- **The token usually travels in the handshake query.** A missing or wrong token is a refusal or a closed socket; the module does not discover it.
- **The origin is often checked.** Pass the site's `Origin` in `headers`.
- **A timeout is normal silence.** Catch `asyncio.TimeoutError` and continue or close; it is not a transport failure.
- **No reconnect.** A closed socket raises; the caller opens a new one.
- **A frame can be large.** The default `websockets` limit is 1 MB; the module raises it to `SOCKETIO_V2_FRAME_MAX` (16 MB), and a payload above that still raises a websocket error.
- **`http_mock` does not catch websockets.** The test HTTP watcher stands on the httpx transport; in the suite the socketio client is replaced with a stub entirely.
- **The dependency is lazy.** A machine without `websockets` fails when the connection opens, not at import.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          434c4095
socketio_v2   f6b9e6a3  unverified
-->
