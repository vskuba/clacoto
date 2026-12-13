# Hand out a directory in the background and clean up after

> "Raise a server for checking" in every session ends the same: a process
> hangs in the background, the port is taken, the next attempt falls with `EADDRINUSE`, and who
> took it — nobody remembers anymore. `net_serve` does this in one call and removes
> it with one call too: state on disk, the process — not someone else's, but yours by the port.

## 1. Now

```python
from net_.net_serve import net_serve_up, net_serve_down, net_serve_status

got = net_serve_up('data/uvicorn/public')      # {'url': 'http://127.0.0.1:41213/', …}
…                                              # curl, browser, web_shot — anything
net_serve_down(port=got['port'])               # the port is free, the state deleted
```

A port taken by the same directory is not an error: a second `net_serve_up` will return the same
`url` with `reused: True`. The directory is recognized by the absolute path, the port is taken
free by itself (or your own `--port`), the binding — 127.0.0.1 only.

```bash
PYTHONPATH=. python3 -m net_.net_serve up .claude/docs --port 8080
PYTHONPATH=. python3 -m net_.net_serve status
PYTHONPATH=. python3 -m net_.net_serve down --port 8080
```

## 2. How a "own" process is recognized

The state lies in `tmp/net_serve-<sha1 of the directory>.json`: pid, port, url. It
may be missing (killed -9, outlived a reboot) — then `down` goes through
`proc_ps_kill(port=…)`: the target is the process holding this port, from which
your own ancestors are subtracted; it strikes only at those whose command line shows
the `net_.net_serve` mark. Someone else's service on the same port will not suffer — it has no
mark.

## Rakes

1. **`down` without a selector touches nothing**: neither a directory nor a port — it will return
   an `error`, not "let's kill everything in a row".
2. **the state is a hint, not the truth**: a process outlives deleting the json, and
   the json does not outlive `-9`; the reconciliation path — the port (`net_port_wait(up=False)`).
3. **`SimpleHTTPRequestHandler` is distribution, not an application**: neither PHP, nor
   templates, nor CORS; for SSR pages there is `uvicorn_dev`, here the task is statics
   under `web_shot`/`curl`.