"""The shared encoder service tests: the client protocol against a fake socket server, the no-spawn guard rule.

Search: encoder service client test, fake socket server protocol, semantic service no real model, encoder daemon loop test

The real model never loads in these tests: a fake thread server speaks the line-JSON protocol
with fixed vectors, and under `CLACOTO_TESTS_NO_REAL_MODEL=1` the client must answer with the
guard's fake encoder instead of spawning a daemon. The serve loop itself is exercised with a
monkeypatched encoder slot — same protocol, no model. Public definitions stand above the
private helpers below, as the pattern asks. The sockets bind at short paths under the temp
root, not in `tmp_path`: sun_path carries 107 bytes and the pytest per-test directory, under
the sandbox run root, overflows them with the longest test names.
"""
import json
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import clacoto.tool_.tool_semantic_encoder as svc
from clacoto_tools.tests_ import tests_model_guard as guard


@pytest.fixture
def server(request):
    """A fake daemon on a temporary socket; shut down after the test whatever happened."""
    fake = _FakeServer(_short_sock(request) / 'service.sock')
    fake.start()
    assert _wait_socket(fake.sock_path)
    yield fake
    fake.shutdown()


def test_encode_uses_the_service_socket(server, monkeypatch):
    """The client talks the protocol: `texts` in, `vectors` out — one request, every text answered."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_SOCK_ENV, str(server.sock_path))
    vectors = svc.tool_semantic_encoder_encode(['hello world', 'another text'])
    assert len(vectors) == 2
    assert all(len(vector) == 2 for vector in vectors)
    asked = [request['texts'] for request in server.requests if 'texts' in request]
    assert asked == [['hello world', 'another text']]


def test_encode_chunks_long_lists(server, monkeypatch):
    """A long list is served in batches of `TOOL_SEMANTIC_SERVICE_BATCH`; the vectors come back whole."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_SOCK_ENV, str(server.sock_path))
    texts = [f'text number {number}' for number in range(70)]
    vectors = svc.tool_semantic_encoder_encode(texts)
    assert len(vectors) == 70
    asked = [request['texts'] for request in server.requests if 'texts' in request]
    assert [len(chunk) for chunk in asked] == [svc.TOOL_SEMANTIC_SERVICE_BATCH, 70 - svc.TOOL_SEMANTIC_SERVICE_BATCH]


def test_guard_answers_without_spawning(monkeypatch, tmp_path):
    """Under the guard the service is never spawned: the client answers with the guard's fake encoder."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_SOCK_ENV, str(tmp_path / 'absent.sock'))
    assert svc.tool_semantic_encoder_service_start() is False  # the spawn was refused, not merely unused
    vectors = svc.tool_semantic_encoder_encode(['a query'])
    expected = guard.clacoto_model_guard_fake_encoder(['a query'])
    assert vectors == [list(vector) for vector in expected]


def test_encode_none_when_nothing_is_reachable(monkeypatch, tmp_path):
    """No socket, no spawn, no importable deps — the client answers `None` quietly, never raises."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_SOCK_ENV, str(tmp_path / 'absent.sock'))
    monkeypatch.setattr(guard, 'clacoto_model_guard_active', lambda: False)
    monkeypatch.setattr(svc, 'tool_semantic_encoder_service_start', lambda: False)
    monkeypatch.setattr(svc, '_deps_importable', lambda: False)
    assert svc.tool_semantic_encoder_encode(['a query']) is None


def test_missing_service_gives_up_within_the_bounded_wait_and_says_so(monkeypatch, tmp_path):
    """No daemon answers: the client spends at most the bounded wait, returns None, and leaves
    the honest note for the find top-up to print next to its lexical answer."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_SOCK_ENV, str(tmp_path / 'absent.sock'))
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_WAIT_ENV, '0.2')
    monkeypatch.setattr(guard, 'clacoto_model_guard_active', lambda: False)
    monkeypatch.setattr(svc, '_service_python', lambda: '/bin/true')
    monkeypatch.setattr(svc, '_spawn', lambda py: None)
    monkeypatch.setattr(svc, '_deps_importable', lambda: False)
    clock = {'now': 0.0}
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock['now'] += seconds

    monkeypatch.setattr(svc, 'time', SimpleNamespace(
        monotonic=lambda: clock['now'], sleep=fake_sleep))
    assert svc.tool_semantic_encoder_encode(['a query']) is None
    assert sleeps == [0.1, 0.1]
    note = svc.tool_semantic_encoder_miss_note()
    assert 'did not answer' in note and 'lexical' in note


def test_missing_libraries_are_named_not_the_wait(monkeypatch, tmp_path):
    """No interpreter has the model libraries: the note names them, not a service that was slow."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_SOCK_ENV, str(tmp_path / 'absent.sock'))
    monkeypatch.setattr(guard, 'clacoto_model_guard_active', lambda: False)
    monkeypatch.setattr(svc, '_service_python', lambda: None)
    monkeypatch.setattr(svc, '_deps_importable', lambda: False)
    assert svc.tool_semantic_encoder_encode(['a query']) is None
    note = svc.tool_semantic_encoder_miss_note()
    assert 'onnxruntime' in note and 'did not answer' not in note and 'lexical' in note


def test_default_service_wait_is_short(monkeypatch):
    """The default wait stays a short bound: an absent service cannot stall a find for half a minute."""
    monkeypatch.delenv(svc.TOOL_SEMANTIC_SERVICE_WAIT_ENV, raising=False)
    assert svc._service_wait() == svc.TOOL_SEMANTIC_SERVICE_WAIT_DEFAULT <= 5.0


def test_available_needs_socket_or_deps(monkeypatch, tmp_path):
    """The hint's precondition: a live socket or importable deps or the plugin venv — anything else is off."""
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_ENV, '0')   # the service is switched off
    monkeypatch.setattr(svc, 'TOOL_SEMANTIC_OWN_PY', tmp_path / 'no-python')
    monkeypatch.setattr(svc, 'TOOL_SEMANTIC_PLUGIN_PY', tmp_path / 'no-python')
    monkeypatch.setattr(svc, '_deps_importable', lambda: False)
    assert svc.tool_semantic_encoder_available() is False
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_ENV, '1')
    monkeypatch.setattr(svc, '_service_socket_path', lambda: tmp_path / 'absent.sock')
    assert svc.tool_semantic_encoder_available() is False    # the switch is on but nothing answers yet
    monkeypatch.setattr(svc, '_deps_importable', lambda: True)
    assert svc.tool_semantic_encoder_available() is True     # the in-process fallback is enough


def test_serve_loop_serves_pings_texts_and_stop(request, monkeypatch):
    """The daemon loop: bind, ping, texts through the encoder slot, a polite stop, the socket removed."""
    monkeypatch.setattr(svc, '_SERVER_MODEL', lambda texts: [[0.5, 0.5] for _ in texts])
    sock_path = _short_sock(request) / 'service.sock'
    daemon = threading.Thread(target=svc.tool_semantic_encoder_serve, args=(str(sock_path), 5.0), daemon=True)
    daemon.start()
    assert _wait_socket(sock_path)
    reply = svc._request(sock_path, {'ping': True}, 5.0)
    assert reply and reply['pong'] is True and reply['model'] == svc.TOOL_SEMANTIC_MODEL_TAG
    reply = svc._request(sock_path, {'texts': ['a', 'b']}, 5.0)
    assert reply and reply['vectors'] == [[0.5, 0.5], [0.5, 0.5]]
    reply = svc._request(sock_path, {'stop': True}, 5.0)
    assert reply and reply['stopped'] is True
    daemon.join(timeout=5)
    assert not daemon.is_alive()          # the stop request ended the loop
    assert not sock_path.exists()         # and the socket went with it


def test_serve_loop_exits_when_idle(request, monkeypatch):
    """An idle daemon leaves on its own: the socket is gone shortly after the idle minutes pass."""
    sock_path = _short_sock(request) / 'idle.sock'
    daemon = threading.Thread(target=svc.tool_semantic_encoder_serve, args=(str(sock_path), 0.002), daemon=True)
    daemon.start()
    assert _wait_socket(sock_path)
    daemon.join(timeout=10)
    assert not daemon.is_alive()
    assert not sock_path.exists()


def test_second_serve_yields_to_the_running_one(server, monkeypatch):
    """One instance per machine: a second `--serve` on the same socket exits at once, the first keeps serving."""
    monkeypatch.setattr(svc, '_SERVER_MODEL', lambda texts: [[0.1] for _ in texts])
    sock_path = server.sock_path.with_name('second.sock')   # a fresh socket, the same lock family
    monkeypatch.setattr(svc, '_service_socket_path', lambda: sock_path)
    first = threading.Thread(target=svc.tool_semantic_encoder_serve, args=(str(sock_path), 5.0), daemon=True)
    first.start()
    assert _wait_socket(sock_path)
    assert svc.tool_semantic_encoder_serve(str(sock_path), 5.0) == 0   # the lock is taken — a quiet exit
    reply = svc._request(sock_path, {'ping': True}, 5.0)
    assert reply and reply['pong'] is True                            # the first daemon still serves
    svc._request(sock_path, {'stop': True}, 5.0)
    first.join(timeout=5)


def test_main_status_and_stop_without_a_service(tmp_path, capsys):
    """`--status` and `--stop` without a running daemon: an honest line, exit code 1."""
    missing = str(tmp_path / 'absent.sock')
    assert svc._main(['--status', '--sock', missing]) == 1
    assert 'no service running' in capsys.readouterr().out
    assert svc._main(['--stop', '--sock', missing]) == 1
    assert 'no service running' in capsys.readouterr().out


def test_service_python_takes_the_env_override(tmp_path, monkeypatch):
    """`TOOL_SEMANTIC_SERVICE_PY` wins over the candidates when its probe passes."""
    fake_py = tmp_path / 'fake-python'
    fake_py.write_text('#!/bin/sh\nexit 0\n')
    fake_py.chmod(0o755)
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_PY_ENV, str(fake_py))
    assert svc._service_python() == str(fake_py)


def test_service_python_prefers_the_encoders_own_environment(tmp_path, monkeypatch):
    """Without an override the encoder's own environment serves, before the plugin's one."""
    monkeypatch.delenv(svc.TOOL_SEMANTIC_SERVICE_PY_ENV, raising=False)
    for name in ('own', 'plugin'):
        (tmp_path / name).write_text('#!/bin/sh\nexit 0\n')
        (tmp_path / name).chmod(0o755)
    monkeypatch.setattr(svc, 'TOOL_SEMANTIC_OWN_PY', tmp_path / 'own')
    monkeypatch.setattr(svc, 'TOOL_SEMANTIC_PLUGIN_PY', tmp_path / 'plugin')
    assert svc._service_python() == str(tmp_path / 'own')


def test_model_snapshot_finds_only_a_complete_snapshot(tmp_path, monkeypatch):
    """The snapshot helper: a snapshot with both files wins; an incomplete one is not a model."""
    layout = tmp_path / '.cache' / 'huggingface' / 'hub' / svc.TOOL_FIND_SEMANTIC_MODEL / 'snapshots'
    incomplete = layout / 'aaa-incomplete'
    incomplete.mkdir(parents=True)
    (incomplete / 'model_quantized.onnx').write_text('', encoding='utf-8')  # no tokenizer.json
    complete = layout / 'zzz-complete'
    complete.mkdir(parents=True)
    (complete / 'model_quantized.onnx').write_text('', encoding='utf-8')
    (complete / 'tokenizer.json').write_text('', encoding='utf-8')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    assert svc.tool_semantic_encoder_model_snapshot() == complete


def test_model_snapshot_is_none_when_the_cache_is_empty(tmp_path, monkeypatch):
    """No snapshot directory at all: `None`, no error — the installer just says `missing`."""
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    assert svc.tool_semantic_encoder_model_snapshot() is None


def test_encoder_python_probe_ignores_the_cached_choice(tmp_path, monkeypatch):
    """The fresh probe re-asks the candidates even when the cached `_service_python` already answered."""
    fake_py = tmp_path / 'fake-python'
    fake_py.write_text('#!/bin/sh\nexit 0\n')
    fake_py.chmod(0o755)
    monkeypatch.setenv(svc.TOOL_SEMANTIC_SERVICE_PY_ENV, str(fake_py))
    monkeypatch.setattr(svc, '_SERVICE_PY', '')  # the cached answer: none found earlier
    assert svc.tool_semantic_encoder_python() == str(fake_py)
    assert svc._SERVICE_PY == ''  # the probe does not write the cache


@pytest.fixture(autouse=True)
def _guard_on(monkeypatch):
    """The no-real-model guard is on for this module; the service module state starts clean."""
    monkeypatch.setenv(guard.CLACOTO_TESTS_NO_REAL_MODEL_ENV, '1')
    monkeypatch.setattr(svc, '_SERVICE_PY', None)
    monkeypatch.setattr(svc, '_SERVER_MODEL', None)


def _short_sock(request) -> Path:
    """A holder directory for a bound socket, inside the AF_UNIX budget: `sun_path` carries
    107 bytes, and the pytest per-test directory — the sandbox run root, a basetemp segment, a
    pid, the 30-char test name — overflows them at the longest names. A short directory
    straight under the temp root keeps the length following TMPDIR, not the test depth."""
    holder = Path(tempfile.mkdtemp(prefix='sock-'))
    if len(str(holder / 'service.sock')) > 100:
        # A long TMPDIR eats the budget on its own: fall back to the short /tmp root.
        shutil.rmtree(holder, ignore_errors=True)
        holder = Path(tempfile.mkdtemp(prefix='sock-', dir='/tmp'))
    request.addfinalizer(lambda: shutil.rmtree(holder, ignore_errors=True))
    return holder


def _wait_socket(sock_path: Path, timeout: float = 5.0) -> bool:
    """Wait until a client can connect — the socket file appears at bind, before listen."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if Path(sock_path).exists():
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.settimeout(0.2)
            try:
                probe.connect(str(sock_path))
            except OSError:
                pass
            else:
                return True
            finally:
                probe.close()
        time.sleep(0.01)
    return False


class _FakeServer(threading.Thread):
    """A one-socket fake daemon: the same line-JSON protocol, fixed vectors, records every request."""

    def __init__(self, sock_path: Path):
        super().__init__(daemon=True)
        self.sock_path = Path(sock_path)
        self.requests: list[dict] = []
        self._stop = threading.Event()

    def run(self):
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.sock_path))
        listener.listen(8)
        try:
            while not self._stop.is_set():
                listener.settimeout(0.2)
                try:
                    conn, _ = listener.accept()
                except socket.timeout:
                    continue
                with conn:
                    data = b''
                    while not data.endswith(b'\n'):
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    try:
                        payload = json.loads(data.decode('utf-8')) if data.strip() else {}
                    except (ValueError, UnicodeDecodeError):
                        payload = {}
                    if not isinstance(payload, dict):
                        payload = {}
                    self.requests.append(payload)
                    reply = self._reply(payload)
                    if reply is not None:
                        try:
                            conn.sendall((json.dumps(reply) + '\n').encode('utf-8'))
                        except OSError:
                            pass
                    if payload.get('stop'):
                        break
        finally:
            listener.close()
            try:
                self.sock_path.unlink()
            except OSError:
                pass

    def shutdown(self):
        self._stop.set()
        self.join(timeout=5)

    def _reply(self, payload: dict) -> dict | None:
        if payload.get('ping'):
            return {'pong': True, 'model': 'fake-encoder'}
        if payload.get('stop'):
            return {'stopped': True}
        texts = payload.get('texts')
        if not isinstance(texts, list) or not texts:
            return {'error': 'texts must be a non-empty list of strings'}
        return {'vectors': [[round(len(str(text)) % 7 / 10, 2), 0.5] for text in texts],
                'model': 'fake-encoder'}