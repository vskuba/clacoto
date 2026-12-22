# Application log — JSON lines with rotation, a flat twin in stdout

> `logging_init` wires one root logger into two destinations: a rotating JSON file for
> searching and a flat line stream for `docker logs`; `logger_info` and `logger_exception`
> are the only two doors the rest of the layer writes through.

Search: turn on the application log, json log file with rotation and stdout copy, trace id per unit of work, mute httpx from logging tokens

## 1. Purpose

`logging_.py` decides where the program's words go. Every module writes through
`logger_info` / `logger_exception` instead of `print`, so one line lands both in the
searchable file and in the container output; the httpx hooks record an API call whole
when a call site asks for it.

## 2. How to run

```python
from clacoto_tools.logging_.logging_ import logging_init, logger_info, logger_exception

logging_init()                      # once, at startup
logger_info('telegram handled', chat_id=17)          # extra fields go to the file only
try:
    ...
except Exception as e:
    logger_exception('parse failed', e)              # with traceback
```

## 3. How it works

### 3.1 Two handlers, one stream

`logging_init` adds a `RotatingFileHandler` to
`<data_dir>/<log_dir>/app.log` — JSON lines, 10 MB each, seven backups — and a plain
stdout handler, the paths coming from the `data_dir` and `log_dir` config keys of
`.env`. The file keeps the whole JSON record with the `extra` fields; stdout gets a
flat line so `docker logs` stays readable. Third-party loggers are pinned to the same
level, and `httpx`/`httpcore` are pushed to WARNING: at INFO they print the full request
URL, and the Telegram Bot API carries the token in the path.

### 3.2 The write points and the trace id

`logger_info(msg, **kwargs)` cuts the message at 50 000 characters and stamps it with
the module-level `trace_id`; `logger_exception(msg, exc)` writes the traceback and
accepts an exception explicitly when the handler is not the current one — the
`asyncio.gather(..., return_exceptions=True)` case. `logger_reset_trace_id` starts a new
unit of work under a new label.

### 3.3 The httpx hooks

`log_request_body` / `log_response_body` are hung as `event_hooks` on a client: the
request hook logs method, URL, headers and body and stamps a `Datetime` header, the
response hook logs the answer with the duration counted from that header. For a
pydantic-ai request (its `user-agent`) the response hook also records the dialog by
roles with the `total_tokens` counter.

## 4. Known problems

1. **Handlers are added, not replaced** — a second `logging_init` doubles every line.
2. **`trace_id` is one module variable per process**: parallel tasks write under the
   shared label until something calls `logger_reset_trace_id`.
3. **The names carry no namespace prefix** — `logger_info`, not `logging_info`; the
   old names stay because neighbouring projects call them.
4. **`log_request_body` writes the body as is**, keys included — hang it only where
   that is consciously wanted.
5. **The `extra` fields never reach stdout** — search them in the file only.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4216ffe7
logging       b9f9dd68
-->
