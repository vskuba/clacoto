# Serve a directory in the background and clean up after yourself — raise a static server, find it by state, and remove it in one call

> Raise a static HTTP server for a directory in one call, find it by state and port, and remove it with one call.

Search: serve a directory in background, stop local http server, reuse running static server, local static file server, clean up background server

## 1. What it is for

A quick server started for a check lingers in the background, holds the port, and the next
attempt fails with `EADDRINUSE`. `net_serve` starts a server for a directory and records state
on disk. `net_serve_up` raises it, `net_serve_status` reports it, and `net_serve_down` removes it.
The process is recognized as yours by its marker and port.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_serve up .claude/docs --port 8080
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_serve status
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_serve down --port 8080
```

`up` takes a directory and an optional port; port 0 picks a free one. `down` without a selector
touches nothing and returns an error. `serve` is the foreground worker used internally.

## 3. Right now

```python
from clacoto_tools.net_.net_serve import net_serve_up, net_serve_down, net_serve_status

got = net_serve_up('data/uvicorn/public')   # {'url': 'http://127.0.0.1:41213', ...}
# curl, a browser, web_shot
net_serve_down(port=got['port'])            # port free; the state file stays without a directory
net_serve_down(directory='data/uvicorn/public')  # also removes the state file
```

A port already taken by the same directory is not an error: a second `net_serve_up` returns the
same `url` with `reused: True`. The directory is identified by its absolute path, and the
binding is `127.0.0.1` only.

## 4. How "your own" process is recognized

The state lands in `/tmp/net_serve-<first 12 hex of sha1(absolute directory)>.json`: pid, port
and directory. It can be missing after a `-9` or a reboot; then `down --port` uses
`proc_ps_kill(port=...)` and only strikes a process whose command line carries the
`net_.net_serve` marker, minus your own ancestors. A foreign service on the same port is
untouched.

## 5. Worked example

Serve a static page, take a screenshot, and stop the server:

```python
from clacoto_tools.net_.net_serve import net_serve_up, net_serve_down

got = net_serve_up('data/uvicorn/public')
try:
    print(got['url'])
finally:
    net_serve_down(port=got['port'])
```

The `finally` block is the point: the server does not outlive the check.

## 6. Pitfalls

- `down` without a selector touches nothing. It returns an error instead of killing everything
  in sight.
- State is a hint, not the truth. A process survives a deleted JSON; the JSON does not survive
  `-9`. The port is the source of truth.
- `SimpleHTTPRequestHandler` is file serving, not an application. It has no PHP, templates, or
  CORS. For SSR pages use `uvicorn_dev`; here the job is static files for a browser or `curl`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6bb14171
net_serve     d0b20082
-->
