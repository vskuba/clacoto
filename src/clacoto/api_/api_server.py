"""The protected API server: one listener on 127.0.0.1, one route table, token checks, limits.

Search: API server, local HTTP server with token auth, host header check, body limit,
slow client read limit, API route dispatch, health endpoint.

Documentation: token_api

The server is standard-library only (`http.server.ThreadingHTTPServer`). It binds 127.0.0.1
only; the port comes from the `api.port` setting (explicit `--port` overrides it for tests and
the spare-port check). Every protected request runs the one token check before the route's
body: the table's right decides the answer (401 missing/unknown, 403 no right, 429 over the
limit). The Host header must be `127.0.0.1` or `localhost` with the listening port. Bodies
are limited to 16 KiB and the whole request read (headers and body) has a time limit. No
answer carries a CORS header. `GET /health` is the one unauthenticated answer for the
service record.
"""
import argparse
import json
import socket
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from clacoto.api_.api_outbox import api_outbox_start
from clacoto.api_.api_routes import API_ROUTES, api_routes_resolve, api_routes_validate
from clacoto.event_.event_store import event_store_add
from clacoto.job_.job_scheduler import JobScheduler
from clacoto.token_.token_filter import (token_filter_bearer, token_filter_check,
                                          token_filter_owner_may)

API_HOST = '127.0.0.1'
API_DEFAULT_PORT = 8765
API_SERVICE_NAME = 'clacoto-api'
API_COMMAND_NAME = 'cct-api'
API_BODY_MAX_BYTES = 16 * 1024
API_READ_TIME_LIMIT_S = 5.0
API_VERSION_FALLBACK = '0.0.0'


@dataclass
class ApiRequest:
    """One authenticated API request as a route function sees it."""
    method: str
    path: str
    params: dict
    headers: object
    json: object
    body: bytes
    owner: str
    rights: list
    client: str
    now: float
    journal_path: str = ''
    service: object = None


@dataclass
class ApiContext:
    """What the listener and its handlers share: port, table, journal, clock, jobs and outbox."""
    port: int = 0
    routes: tuple = field(default_factory=lambda: tuple(API_ROUTES))
    journal_path: str = ''
    now: object = None
    jobs: object = None
    host: str = API_HOST
    threads: list = field(default_factory=list)
    stop_event: object = None
    failed: dict = field(default_factory=dict)
    _trouble_lock: object = field(default_factory=threading.Lock, repr=False, compare=False)

    def __post_init__(self):
        api_routes_validate(self.routes)

    def clock(self) -> float:
        """The service clock: the injected clock for tests, else the wall clock."""
        return float(self.now()) if callable(self.now) else time.time()

    def start(self) -> None:
        """Start background work (outbox drain, job scheduler) and report failures."""
        if self.stop_event is None:
            self.stop_event = threading.Event()
        for start in (self._start_outbox, self._start_jobs):
            start()

    def part_failed(self, part: str, error) -> None:
        """Remember one failed service part; one stderr line and one bad event per trouble."""
        message = ' '.join(str(error or type(error).__name__).split()) or 'failed'
        with self._trouble_lock:
            if part in self.failed:
                self.failed[part] = message
                return
            self.failed[part] = message
            self._part_notice(part, message)

    def part_ok(self, part: str) -> None:
        """Clear a failed part after its loop answers again, so a new trouble reports once."""
        with self._trouble_lock:
            self.failed.pop(part, None)

    def stop(self) -> None:
        """Stop background work; the listener itself is closed by the server."""
        event = self.stop_event
        if event is not None:
            event.set()
        jobs_stop = getattr(self.jobs, 'stop', None)
        if callable(jobs_stop):
            try:
                jobs_stop()
            except Exception:                    # noqa: BLE001 — shutdown must not raise
                pass
        for thread in list(self.threads):
            if thread is not threading.current_thread():
                thread.join(timeout=2.0)
        self.threads.clear()

    def _start_outbox(self) -> None:
        """Start the outbox drain thread and report a failure to start it."""
        try:
            thread = api_outbox_start(self)
            if thread is None:
                raise RuntimeError('outbox thread did not start')
            self.threads.append(thread)
        except Exception as bad:                 # noqa: BLE001 — report, do not kill the API
            self.part_failed('outbox', bad)

    def _start_jobs(self) -> None:
        """Start the job scheduler and report a failure to start it."""
        start = getattr(self.jobs, 'start', None)
        if not callable(start):
            return
        set_trouble = getattr(self.jobs, 'set_trouble', None)
        if callable(set_trouble):
            set_trouble(self._jobs_trouble)
        try:
            start()
        except Exception as bad:                 # noqa: BLE001 — report, do not kill the API
            self.part_failed('jobs', bad)

    def _jobs_trouble(self, error) -> None:
        """Job scheduler loop report: an error starts trouble, None clears it."""
        if error is None:
            self.part_ok('jobs')
        else:
            self.part_failed('jobs', error)

    def _part_notice(self, part: str, message: str) -> None:
        """Write the one stderr line and the one bad event of a trouble start."""
        print(f'{API_SERVICE_NAME}: {part} failed: {message}', file=sys.stderr, flush=True)
        now = self.clock()
        event_store_add('Services', 'bad', f'API {part} failed', detail=message, project='',
                        t=now, source=API_SERVICE_NAME, now=now, journal_path=self.journal_path)


class ApiHttpServer(ThreadingHTTPServer):
    """The loopback listener; carries the context and stops its background work on close."""
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, address, context: ApiContext):
        self.api_context = context
        super().__init__(address, ApiHandler)
        context.port = int(self.server_address[1])

    def server_close(self) -> None:
        try:
            self.api_context.stop()
        finally:
            super().server_close()


class ApiHandler(BaseHTTPRequestHandler):
    """One HTTP request/response cycle: Host, route, token, limits, body, handler, JSON answer."""
    protocol_version = 'HTTP/1.1'
    server_version = API_SERVICE_NAME
    sys_version = ''
    timeout = API_READ_TIME_LIMIT_S

    def setup(self) -> None:
        super().setup()
        self._api_sent = False
        self._api_timer_fired = False
        self._api_deadline = time.monotonic() + API_READ_TIME_LIMIT_S
        try:
            self.connection.settimeout(API_READ_TIME_LIMIT_S)
        except OSError:
            pass
        self._api_timer = threading.Timer(API_READ_TIME_LIMIT_S, self._api_expire)
        self._api_timer.daemon = True
        self._api_timer.start()

    def finish(self) -> None:
        if getattr(self, '_api_timer', None) is not None:
            self._api_timer.cancel()
        try:
            super().finish()
        except OSError:
            pass

    def do_GET(self) -> None:
        self._api_dispatch('GET')

    def do_POST(self) -> None:
        self._api_dispatch('POST')

    def do_PUT(self) -> None:
        self._api_dispatch('PUT')

    def do_DELETE(self) -> None:
        self._api_dispatch('DELETE')

    def do_PATCH(self) -> None:
        self._api_dispatch('PATCH')

    def do_HEAD(self) -> None:
        self._api_dispatch('HEAD')

    def do_OPTIONS(self) -> None:
        self._api_dispatch('OPTIONS')

    def log_message(self, format, *args) -> None:       # noqa: A002 — base signature
        """Stay quiet: the service has no request log and a line must never carry a token."""
        return

    def _api_expire(self) -> None:
        """Close a connection whose request read did not finish inside the time limit."""
        self._api_timer_fired = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.connection.close()
        except OSError:
            pass

    def _api_dispatch(self, method: str) -> None:
        """Run one request through the common path; never raises to the server."""
        self.close_connection = True
        try:
            if not self._api_timer_fired:
                self._api_dispatch_inner(method)
        except _ApiReadTimeout:
            self._api_respond(408, {'ok': False, 'error': 'request read timed out'})
        except _ApiShortBody:
            self._api_respond(400, {'ok': False, 'error': 'request body is incomplete'})
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        except Exception:                    # noqa: BLE001 — never leak a token or a traceback
            self._api_respond(500, {'ok': False, 'error': 'request failed'})

    def _api_dispatch_inner(self, method: str) -> None:
        """Parse the target, check Host, resolve the route, authenticate, read and call."""
        context = self.server.api_context
        port = context.port or int(self.server.server_address[1])
        host = str(self.headers.get('Host') or '').strip()
        if not api_server_host_valid(host, port):
            self._api_respond(400, {'ok': False,
                                    'error': 'Host must be 127.0.0.1 or localhost with the port'})
            return
        try:
            split = urllib.parse.urlsplit(self.path)
            path = split.path or '/'
        except ValueError:
            self._api_respond(400, {'ok': False, 'error': 'request target is not valid'})
            return
        if method == 'GET' and path == '/health':
            failed = dict(context.failed)
            answer = {'ok': not failed, 'service': API_SERVICE_NAME,
                      'version': api_server_version()}
            if failed:
                answer['failed'] = sorted(failed)
                answer['errors'] = failed
            self._api_respond(200, answer)
            return
        if path == '/health':
            self._api_respond(405, {'ok': False, 'error': 'method must be GET'})
            return
        found = api_routes_resolve(method, path, context.routes)
        query = urllib.parse.parse_qs(split.query)
        for key, values in query.items():
            found['params'].setdefault(key, values[0] if values else '')
        route = found['route']
        if route is None:
            if found['allowed']:
                self._api_respond(405, {'ok': False,
                                        'error': 'method must be ' + ', '.join(found['allowed'])})
            else:
                self._api_respond(404, {'ok': False, 'error': 'not found'})
            return
        token = token_filter_bearer(self.headers)
        checked = token_filter_check(token, route.get('right'), now=context.clock(),
                              client=self.client_address[0] if self.client_address else '',
                              journal_path=context.journal_path)
        if not checked['ok']:
            self._api_respond(int(checked['status']), {'ok': False,
                                                       'error': checked['error']})
            return
        try:
            length = _api_content_length(self.headers)
        except ValueError as bad:
            self._api_respond(400, {'ok': False, 'error': str(bad)})
            return
        if length > API_BODY_MAX_BYTES:
            self._api_respond(413, {'ok': False, 'error': 'body is too large'})
            return
        if str(self.headers.get('Transfer-Encoding') or '').strip() \
                and str(self.headers.get('Transfer-Encoding') or '').strip().lower() != 'identity':
            self._api_respond(400, {'ok': False, 'error': 'chunked bodies are not supported'})
            return
        body = self._api_read_body(length) if length else b''
        content_type = str(self.headers.get('Content-Type') or '')
        content_type = content_type.split(';', 1)[0].strip().lower()
        data = {}
        if body:
            if content_type != 'application/json':
                self._api_respond(415, {'ok': False,
                                        'error': 'Content-Type must be application/json'})
                return
            try:
                data = json.loads(body.decode('utf-8'))
            except (UnicodeDecodeError, ValueError):
                self._api_respond(400, {'ok': False, 'error': 'body must be valid JSON'})
                return
            if not isinstance(data, dict):
                self._api_respond(400, {'ok': False, 'error': 'body must be a JSON object'})
                return
        request = ApiRequest(
            method=method, path=path, params=found['params'], headers=self.headers,
            json=data, body=body, owner=checked['owner'], rights=checked['rights'],
            client=self.client_address[0] if self.client_address else '',
            now=context.clock(), journal_path=context.journal_path, service=context)
        try:
            answer = route['function'](request)
            status, payload = answer if isinstance(answer, tuple) and len(answer) == 2 \
                else (500, {'ok': False, 'error': 'route answered nothing'})
            if not isinstance(payload, dict):
                status, payload = 500, {'ok': False, 'error': 'route answered no object'}
        except Exception:                    # noqa: BLE001 — a route failure is a generic 500
            status, payload = 500, {'ok': False, 'error': 'request failed'}
        self._api_respond(int(status), payload)

    def _api_read_body(self, length: int) -> bytes:
        """Read exactly `length` bytes before the request deadline; a slow client times out."""
        if length <= 0:
            return b''
        chunks = []
        remaining = length
        while remaining > 0:
            if self._api_timer_fired:
                raise _ApiReadTimeout()
            left = self._api_deadline - time.monotonic()
            if left <= 0:
                raise _ApiReadTimeout()
            try:
                self.connection.settimeout(left)
            except OSError:
                pass
            try:
                chunk = self.rfile.read(min(remaining, 8192))
            except (TimeoutError, socket.timeout):
                raise _ApiReadTimeout() from None
            except OSError:
                if self._api_timer_fired:
                    raise _ApiReadTimeout() from None
                raise _ApiShortBody() from None
            if not chunk:
                raise _ApiShortBody()
            chunks.append(chunk)
            remaining -= len(chunk)
        return b''.join(chunks)

    def _api_respond(self, status: int, payload: dict) -> None:
        """Send one JSON answer with no CORS header; at most one answer per request."""
        if self._api_sent:
            return
        self._api_sent = True
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        try:
            self.send_response(int(status))
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Connection', 'close')
            self.end_headers()
            if not data:
                return
            self.wfile.write(data)
            self.wfile.flush()
        except OSError:
            pass


def api_server_port_resolve(port=None) -> int:
    """The listening port: an explicit number, else the `api.port` setting, else 8765.

    Search: API port, where the API listens, API port setting.

    Args:
        port: explicit port (0 asks the system for a free one, used by tests); None — setting.

    Returns:
        int: 0..65535.
    """
    if port is not None:
        value = int(port)
        if not 0 <= value <= 65535:
            raise ValueError('API port must be 0..65535')
        return value
    try:
        from clacoto_tools.config_.config_setting import config_setting_get
        raw = config_setting_get('api.port')
    except Exception:                        # noqa: BLE001 — a missing setting falls back
        raw = API_DEFAULT_PORT
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return API_DEFAULT_PORT
    return value if 1 <= value <= 65535 else API_DEFAULT_PORT


def api_server_open(port=None, routes=None, journal_path='', now=None, jobs=None,
                    host: str = API_HOST) -> ApiHttpServer:
    """Bind the API listener on `host` (127.0.0.1 only) and start its background work.

    Search: start the API server, open API listener, bind API port.

    Args:
        port: explicit port, 0 for a system-assigned free port; None — the setting.
        routes: route rows; None — `API_ROUTES`.
        journal_path: explicit journal path (tests); empty — the service journal target.
        now: callable clock for tests; None — the wall clock.
        jobs: optional job scheduler/manager.
        host: the listening address; only 127.0.0.1 is accepted.

    Returns:
        ApiHttpServer: bound and serving on its thread when the caller runs `serve_forever`.
    """
    if host != API_HOST:
        raise ValueError('the API listens on 127.0.0.1 only')
    if jobs is None:
        jobs = JobScheduler(journal_path=journal_path, now=now,
                            owner_may=lambda owner: token_filter_owner_may(owner, 'jobs'))
    chosen = api_server_port_resolve(port)
    context = ApiContext(port=chosen, routes=tuple(routes if routes is not None else API_ROUTES),
                         journal_path=journal_path, now=now, jobs=jobs, host=host)
    server = ApiHttpServer((host, chosen), context)
    context.start()
    return server


def api_server_version() -> str:
    """The installed core version for the health answer (a fallback when metadata is absent).

    Search: API version, service health version.
    """
    try:
        import importlib.metadata
        return str(importlib.metadata.version('clacoto'))
    except Exception:                        # noqa: BLE001 — a source checkout may have no metadata
        return API_VERSION_FALLBACK


def api_server_host_valid(host: str, port: int) -> bool:
    """Whether a Host header names 127.0.0.1 or localhost with the listening port.

    Search: Host header check, DNS rebinding protection local API.
    """
    value = str(host or '').strip().lower()
    return value in (f'127.0.0.1:{int(port)}', f'localhost:{int(port)}')


def api_server_main(argv=None) -> int:
    """Console entry `cct-api`: parse `--port`, bind 127.0.0.1 and serve until stopped.

    Search: start API service, run API daemon, cct-api command.
    """
    ap = argparse.ArgumentParser(prog=API_COMMAND_NAME, description=__doc__)
    ap.add_argument('--port', type=int, default=None,
                    help='listening port (0 asks the system; default from the api.port setting)')
    ns = ap.parse_args(argv)
    server = api_server_open(port=ns.port)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


class _ApiReadTimeout(Exception):
    """The request read ran past its time limit."""


class _ApiShortBody(Exception):
    """The client closed before the declared body length arrived."""


def _api_content_length(headers) -> int:
    """The body length from Content-Length (0 when absent); a bad value raises ValueError."""
    raw = headers.get('Content-Length') if headers is not None else None
    if raw is None or str(raw).strip() == '':
        return 0
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValueError('Content-Length must be a number') from None
    if value < 0:
        raise ValueError('Content-Length must not be negative')
    return value


if __name__ == '__main__':
    raise SystemExit(api_server_main())
