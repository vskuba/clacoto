"""One shared semantic encoder for the whole machine: a lazy service over a unix socket plus a small client.

Search: shared encoder service, semantic encoder unix socket, one model for all projects, lazy encoder daemon, encode over a socket, semantic encoder service client.

The semantic top-up of `tool_find` and the recipe search used to load the bge-m3 model
in-process: every consumer project paid its own ~1.3 s model load and its own share of the
model's memory, and a consumer without `onnxruntime`/`tokenizers` silently lost the top-up
while the `--sem` hint still promised it. The owner's decision (18.12): the base clacoto
plugin owns the encoder — this module is its service side and its client side:

- the SERVICE is a detached daemon over a unix socket (owner-only, under `~/.cache`): it is
  spawned on the first need, loads the model once, serves `{"texts": [...]}` requests and
  exits after `TOOL_SEMANTIC_SERVICE_IDLE_MIN` minutes of silence; a lock file keeps one
  instance per machine, and a stale socket is replaced on the next spawn (crash-safe);
- the CLIENT (`tool_semantic_encoder_encode`) tries the service first, falls back to the
  in-process model when its deps are importable here, and returns `None` quietly when neither
  is there — consumers need no deps of their own;
- the `tool_find` hint prints `--sem` only while the encoder is actually reachable
  (`tool_semantic_encoder_available`), otherwise one honest line says how to enable it.

Under `CLACOTO_TESTS_NO_REAL_MODEL=1` the client never spawns the service: it talks to the
socket from `TOOL_SEMANTIC_SERVICE_SOCK` when a test points one there, and otherwise answers
with the guard's fake encoder — no real model is loaded in a test session.

    python -m clacoto.tool_.tool_semantic_encoder --serve     # the daemon itself
    python -m clacoto.tool_.tool_semantic_encoder --status    # ping the running service
    python -m clacoto.tool_.tool_semantic_encoder --stop      # ask it to exit
"""
import argparse
import fcntl
import importlib.util
import json
import os
import select
import socket
import subprocess
import sys
import time
from pathlib import Path


TOOL_SEMANTIC_SERVICE_ENV = 'TOOL_SEMANTIC_SERVICE'
TOOL_SEMANTIC_SERVICE_IDLE_ENV = 'TOOL_SEMANTIC_SERVICE_IDLE_MIN'
TOOL_SEMANTIC_SERVICE_SOCK_ENV = 'TOOL_SEMANTIC_SERVICE_SOCK'
TOOL_SEMANTIC_SERVICE_PY_ENV = 'TOOL_SEMANTIC_SERVICE_PY'
TOOL_SEMANTIC_SERVICE_WAIT_ENV = 'TOOL_SEMANTIC_SERVICE_WAIT'

TOOL_SEMANTIC_SERVICE_DIR = Path.home() / '.cache' / 'clacoto-semantic'
TOOL_SEMANTIC_MODEL_TAG = 'bge-m3-int8-onnx'
TOOL_SEMANTIC_PLUGIN_PY = Path.home() / '.claude/plugins/data/clacoto-clacoto/venv/bin/python'

TOOL_SEMANTIC_SERVICE_BATCH = 64
TOOL_SEMANTIC_SERVICE_IDLE_DEFAULT = 15.0
TOOL_SEMANTIC_SERVICE_WAIT_DEFAULT = 30.0
TOOL_SEMANTIC_SERVICE_PING_TIMEOUT = 2.0
TOOL_SEMANTIC_SERVICE_REQUEST_TIMEOUT = 120.0


def tool_semantic_encoder_encode(texts: list) -> list | None:
    """`encode(texts) -> vectors` for every consumer: the service first, the in-process model as the fallback.

    Search: encode texts to vectors, semantic encode client entry point, encode with a service fallback.

    The return is a list of vectors (one per text) or `None` when no encoder is reachable — a
    quiet miss, never an error: the caller's lexical branch stands on its own. Under the test
    guard the answer is the guard's fake encoder; otherwise the service is tried first (spawned
    lazily when off) and the in-process model only when this interpreter can import it.
    """
    texts = list(texts)
    if not texts:
        return []
    if _service_enabled():
        vectors = _encode_service(texts)
        if vectors is not None:
            return vectors
    from clacoto.clacoto.clacoto_model_guard import (clacoto_model_guard_active,
                                                     clacoto_model_guard_fake_encoder)
    if clacoto_model_guard_active():
        return [list(vector) for vector in clacoto_model_guard_fake_encoder(texts)]
    if _deps_importable():
        try:
            from clacoto.tool_.tool_find_semantic import _semantic_encoder
            return [list(vector) for vector in _semantic_encoder()(texts)]
        except Exception:
            return None
    return None


tool_semantic_encoder_encode.model_tag = TOOL_SEMANTIC_MODEL_TAG


def tool_semantic_encoder_available() -> bool:
    """The encoder is actually reachable — the honest precondition of the `--sem` hint.

    Search: is the semantic encoder reachable, encoder availability check for the hint line.

    A live service socket, an in-process fallback in this interpreter, or the base plugin venv
    that can host the service — any one is enough. Nothing is spawned and no model is loaded:
    a stat and a ping at most, so the hint stays cheap on every confident lexical search.
    """
    if _service_enabled() and _ping(_service_socket_path(), timeout=1.0):
        return True
    if _deps_importable():
        return True
    return TOOL_SEMANTIC_PLUGIN_PY.exists()


def tool_semantic_encoder_service_start(wait: float | None = None) -> bool:
    """Make the service reachable: ping it, spawn it when absent; `True` when the socket answers.

    Search: start the encoder service lazily, spawn the semantic daemon on first need, ensure the encoder service is up.

    The spawn is detached (its own session, the log next to the socket); the lock file on the
    service side keeps one instance per machine, so a racing spawn is harmless. Under the test
    guard the service is never spawned: `False` unless a test pointed a fake socket there —
    the client then falls back on its own.
    """
    from clacoto.clacoto.clacoto_model_guard import clacoto_model_guard_active
    if clacoto_model_guard_active():
        return False
    sock_path = _service_socket_path()
    if _ping(sock_path):
        return True
    py = _service_python()
    if py is None:
        return False
    try:
        _spawn(py)
    except OSError:
        return False
    deadline = time.monotonic() + (wait if wait is not None else _service_wait())
    while time.monotonic() < deadline:
        if _ping(sock_path, timeout=1.0):
            return True
        time.sleep(0.1)
    return False


def tool_semantic_encoder_serve(sock=None, idle_min: float | None = None) -> int:
    """Run the encoder daemon: bind the socket, serve requests, exit when idle.

    Search: run the encoder daemon, serve embeddings over a unix socket, semantic service main loop.

    The socket is owner-only (0600, its directory 0700); a lock file beside it keeps one daemon
    per machine — a second `--serve` finds the lock taken and exits. The model loads lazily on
    the first `texts` request; a `stop` request or an idle period ends the loop and removes the
    socket. The daemon serves the real model whatever the caller's environment says — a session
    under the test guard that spawns one gets a real service, its own session untouched.
    """
    idle = _service_idle() if idle_min is None else float(idle_min)
    sock_path = Path(sock) if sock else _service_socket_path()
    global _SERVICE_LOCK
    lock_path = sock_path.with_name(sock_path.stem + '.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(lock_path, 'a+')
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('semantic encoder service already running', file=sys.stderr)
        return 0
    _SERVICE_LOCK = lock_file  # held for the life of the daemon
    try:
        if sock_path.exists():
            sock_path.unlink()  # a stale socket from a daemon that crashed
    except OSError:
        pass
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_path))
    os.chmod(sock_path, 0o600)
    listener.listen(16)
    last = time.monotonic()
    try:
        while True:
            if time.monotonic() - last > idle * 60:
                break
            readable, _, _ = select.select([listener], [], [], min(5.0, max(0.05, idle * 60)))
            if not readable:
                continue
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(30.0)
                data = b''
                while not data.endswith(b'\n'):
                    chunk = conn.recv(1 << 16)
                    if not chunk:
                        break
                    data += chunk
                try:
                    payload = json.loads(data.decode('utf-8')) if data.strip() else {}
                    if not isinstance(payload, dict):
                        payload = {}
                except (ValueError, UnicodeDecodeError):
                    payload = {}
                try:
                    conn.sendall((json.dumps(_handle(payload)) + '\n').encode('utf-8'))
                except OSError:
                    pass
                if payload.get('stop'):
                    break  # a polite exit: the loop ends, the socket is removed in `finally`
            last = time.monotonic()
    finally:
        listener.close()
        try:
            if sock_path.exists():
                sock_path.unlink()
        except OSError:
            pass
        try:   # the lock goes with the daemon: the next spawn takes it right away
            if _SERVICE_LOCK is not None:
                fcntl.flock(_SERVICE_LOCK, fcntl.LOCK_UN)
                _SERVICE_LOCK.close()
                _SERVICE_LOCK = None
        except (OSError, ValueError):
            pass
    return 0


def _main(argv=None) -> int:
    """The command line: `--serve` (the default), `--status` or `--stop` against a running daemon.

    Search: encoder service command line, serve status stop flags for the semantic daemon.
    """
    parser = argparse.ArgumentParser(
        description='The shared semantic encoder service: serve, ping or stop the daemon.')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--serve', action='store_true', help='run the daemon (the default)')
    group.add_argument('--status', action='store_true', help='ping the running service and print its reply')
    group.add_argument('--stop', action='store_true', help='ask the running service to exit')
    parser.add_argument('--sock', default=None, help='the socket path (default: the cache directory one)')
    parser.add_argument('--idle-min', type=float, default=None, help='idle minutes before the daemon exits')
    args = parser.parse_args(argv)
    sock_path = Path(args.sock) if args.sock else _service_socket_path()
    if args.status:
        reply = _request(sock_path, {'ping': True}, TOOL_SEMANTIC_SERVICE_PING_TIMEOUT)
        print(json.dumps(reply) if reply else 'no service running')
        return 0 if reply else 1
    if args.stop:
        reply = _request(sock_path, {'stop': True}, TOOL_SEMANTIC_SERVICE_REQUEST_TIMEOUT)
        print('stopped' if reply and reply.get('stopped') else 'no service running')
        return 0 if reply else 1
    return tool_semantic_encoder_serve(args.sock, args.idle_min)


# --- the service side ---

def _handle(payload: dict) -> dict:
    """One protocol request → its reply; pure apart from the lazy model load on the first `texts`."""
    global _SERVER_MODEL
    if payload.get('ping'):
        return {'pong': True, 'model': _model_tag()}
    if payload.get('stop'):
        return {'stopped': True}
    texts = payload.get('texts')
    if (not isinstance(texts, list) or not texts
            or not all(isinstance(text, str) for text in texts)):
        return {'error': 'texts must be a non-empty list of strings'}
    try:
        if _SERVER_MODEL is None:
            from clacoto.tool_.tool_find_semantic import _semantic_encoder
            _SERVER_MODEL = _semantic_encoder()
        vectors = _SERVER_MODEL(texts)
        return {'vectors': [[float(value) for value in vector] for vector in vectors],
                'model': _model_tag()}
    except Exception as exc:
        return {'error': f'{type(exc).__name__}: {exc}'}


def _model_tag() -> str:
    """The model tag the daemon reports: the loaded encoder's own, the constant until it loads."""
    return getattr(_SERVER_MODEL, 'model_tag', TOOL_SEMANTIC_MODEL_TAG)


# --- the client side ---

def _service_enabled() -> bool:
    """The service switch: `TOOL_SEMANTIC_SERVICE=0` (or `false`/`no`/`off`) — in-process only."""
    value = os.environ.get(TOOL_SEMANTIC_SERVICE_ENV, '1').strip().lower()
    return value not in ('0', 'false', 'no', 'off')


def _service_socket_path() -> Path:
    """The socket path: the env override when set, the shared cache directory one otherwise."""
    override = os.environ.get(TOOL_SEMANTIC_SERVICE_SOCK_ENV, '').strip()
    return Path(override) if override else TOOL_SEMANTIC_SERVICE_DIR / 'service.sock'


def _service_python() -> str | None:
    """The interpreter that runs the daemon: the env override, the base plugin venv, then this one — the first with the deps."""
    global _SERVICE_PY
    if _SERVICE_PY is not None:
        return _SERVICE_PY or None
    candidates = []
    override = os.environ.get(TOOL_SEMANTIC_SERVICE_PY_ENV, '').strip()
    if override:
        candidates.append(override)
    candidates += [str(TOOL_SEMANTIC_PLUGIN_PY), sys.executable]
    for candidate in candidates:
        if not candidate or not Path(candidate).exists():
            continue
        try:
            probe = subprocess.run([candidate, '-c', 'import onnxruntime, tokenizers'],
                                   capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            _SERVICE_PY = candidate
            return candidate
    _SERVICE_PY = ''  # checked, none found — this process does not try again
    return None


def _service_wait() -> float:
    """Seconds a spawned daemon gets to answer before the client gives up on it."""
    try:
        value = float(os.environ.get(TOOL_SEMANTIC_SERVICE_WAIT_ENV, '') or '')
        return value if value > 0 else TOOL_SEMANTIC_SERVICE_WAIT_DEFAULT
    except ValueError:
        return TOOL_SEMANTIC_SERVICE_WAIT_DEFAULT


def _service_idle() -> float:
    """Idle minutes before the daemon exits; a broken value falls back to the default."""
    try:
        value = float(os.environ.get(TOOL_SEMANTIC_SERVICE_IDLE_ENV, '') or '')
        return value if value > 0 else TOOL_SEMANTIC_SERVICE_IDLE_DEFAULT
    except ValueError:
        return TOOL_SEMANTIC_SERVICE_IDLE_DEFAULT


def _deps_importable() -> bool:
    """Whether this interpreter could run the encoder in-process (the in-process fallback's precondition)."""
    try:
        return (importlib.util.find_spec('onnxruntime') is not None
                and importlib.util.find_spec('tokenizers') is not None)
    except (ImportError, ValueError):
        return False


def _encode_service(texts: list) -> list | None:
    """The vectors from the service, or `None` when it is not reachable and may not be spawned."""
    from clacoto.clacoto.clacoto_model_guard import clacoto_model_guard_active
    sock_path = _service_socket_path()
    if not _ping(sock_path, timeout=1.0):
        if clacoto_model_guard_active():
            return None  # a test never spawns the service — the fake socket or the fallback answers
        if not tool_semantic_encoder_service_start():
            return None
    vectors = []
    for start in range(0, len(texts), TOOL_SEMANTIC_SERVICE_BATCH):
        chunk = texts[start:start + TOOL_SEMANTIC_SERVICE_BATCH]
        reply = _request(sock_path, {'texts': chunk}, TOOL_SEMANTIC_SERVICE_REQUEST_TIMEOUT)
        if not reply or 'vectors' not in reply:
            return None  # the service fell over mid-way — the caller falls back in-process
        vectors += reply['vectors']
    return vectors


def _ping(sock_path: Path, timeout: float = TOOL_SEMANTIC_SERVICE_PING_TIMEOUT) -> bool:
    """Whether a daemon answers a ping on the socket; a missing or dead socket is simply `False`."""
    reply = _request(sock_path, {'ping': True}, timeout)
    return bool(reply) and reply.get('pong') is True


def _request(sock_path: Path, payload: dict, timeout: float) -> dict | None:
    """One line-JSON request over the unix socket; `None` on any failure — the caller decides the fallback."""
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(timeout)
    try:
        conn.connect(str(sock_path))
        conn.sendall((json.dumps(payload) + '\n').encode('utf-8'))
        data = b''
        while not data.endswith(b'\n'):
            chunk = conn.recv(1 << 16)
            if not chunk:
                break
            data += chunk
        return json.loads(data.decode('utf-8')) if data.strip() else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    finally:
        conn.close()


def _spawn(py: str) -> None:
    """Spawn the daemon detached: its own session, the log beside the socket, this checkout on `PYTHONPATH`."""
    here = os.path.realpath(__file__)
    src = os.path.dirname(os.path.dirname(os.path.dirname(here)))  # the dir holding `clacoto`
    env = dict(os.environ)
    env.pop('CLACOTO_TESTS_NO_REAL_MODEL', None)  # the daemon serves the real model, guard or no guard
    env['PYTHONPATH'] = src
    env[TOOL_SEMANTIC_SERVICE_SOCK_ENV] = str(_service_socket_path())
    log = TOOL_SEMANTIC_SERVICE_DIR / 'service.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'a') as out:
        subprocess.Popen([py, '-m', 'clacoto.tool_.tool_semantic_encoder', '--serve'],
                         stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=str(src))


_SERVER_MODEL = None  # the daemon's encoder, loaded lazily on the first texts request
_SERVICE_LOCK = None  # the flock holder of a running daemon, kept for its life
_SERVICE_PY = None  # the chosen daemon interpreter: None unchecked, '' none found, str chosen

if __name__ == '__main__':
    _main()