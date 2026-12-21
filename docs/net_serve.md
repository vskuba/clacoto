# Serve a directory in the background and clean up after yourself

> "Spin up a server for a quick check" ends the same way in every session: the
> process lingers in the background, the port stays taken, the next attempt
> fails with `EADDRINUSE`, and nobody remembers who took it. `net_serve` does
> it in one call and removes it in one call too: state on disk, the process —
> recognized as yours by the port.

## 1. Right now

```python
from net_.net_serve import net_serve_up, net_serve_down, net_serve_status

got = net_serve_up('data/uvicorn/public')      # {'url': 'http://127.0.0.1:41213/', …}
…                                              # curl, a browser, web_shot — anything
net_serve_down(port=got['port'])               # port free, state deleted
```

A port already taken by the same directory is not an error: a second
`net_serve_up` returns the same `url` with `reused: True`. The directory is
identified by its absolute path, the port is picked free automatically (or your
own `--port`), and the binding is 127.0.0.1 only.

```bash
PYTHONPATH=. python3 -m clacoto_tools.net_.net_serve up .claude/docs --port 8080
PYTHONPATH=. python3 -m clacoto_tools.net_.net_serve status
PYTHONPATH=. python3 -m clacoto_tools.net_.net_serve down --port 8080
```

## 2. How "your own" process is recognized

The state lands in `tmp/net_serve-<sha1 of the directory>.json`: pid, port,
url. It may be missing (killed with -9, survived a reboot) — then `down` goes
through `proc_ps_kill(port=…)`: the target is the process holding that port,
minus your own ancestors; it only strikes processes whose command line carries
the `net_.net_serve` marker. A foreign service on the same port is untouched —
it lacks the marker.

## Pitfalls

1. **`down` without a selector touches nothing**: neither the directory nor the
   port — it returns `error` instead of "kill everything in sight".
2. **State is a hint, not the truth**: a process survives the json being
   deleted, but the json does not survive `-9`; the source of truth is the port
   (`net_port_wait(up=False)`).
3. **`SimpleHTTPRequestHandler` is file serving, not an application**: no PHP,
   no templates, no CORS; for SSR pages there is `uvicorn_dev`, here the job is
   static files under `web_shot`/`curl`.
