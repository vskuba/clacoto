"""Tests for `logging_/logging_.py`: the trace_id label, truncation, file initialization, httpx hooks.

Offline and sealed: the config is replaced, the log file lives only in `tmp_path`, no network
is needed — the hooks are checked on live `httpx.Request`/`httpx.Response` objects without
a transport. The root logger is returned to its original state after each test.
"""
import asyncio
import json
import logging
import sys
import time
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

# pytest slips this file's directory into sys.path, and `import logging_` trips
# over the neighbouring `logging_.py`; we unfold the paths the way the layer's own modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path by itself

import httpx
import pytest

import clacoto.logging_.logging_ as lg


@pytest.fixture()
def root_logger_restored():
    """Return the root logger to its previous look: init adds handlers and changes the level."""
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    yield root
    for handler in root.handlers[:]:
        if handler not in saved_handlers:
            handler.close()
            root.removeHandler(handler)
    root.setLevel(saved_level)


@pytest.fixture()
def tmp_log_dir(tmp_path, monkeypatch):
    """`config_get` is replaced: `logging_init` must write only into tmp_path."""
    monkeypatch.setattr(lg, 'config_get', lambda key, default='': {
        'data_dir': str(tmp_path / 'data'),
        'log_dir': 'log',
    }.get(key, default))
    return tmp_path


@pytest.fixture()
def fixed_trace_id(monkeypatch):
    """The label is fixed: its generator is a separate test, here we check the carry into the record."""
    monkeypatch.setattr(lg, 'trace_id', 'trace-fixed')


# ————— logger_info / trace_id —————

def test_logger_info_truncates_long_message_and_tags_trace_id(caplog, fixed_trace_id):
    """A message longer than 50 000 characters is cut, the label lies in the same record."""
    caplog.set_level(logging.INFO)
    lg.logger_info('a' * 60000)
    [record] = caplog.records
    assert len(record.getMessage()) == 50000
    assert record.trace_id == 'trace-fixed'


def test_logger_info_extra_fields_land_on_record(caplog, fixed_trace_id):
    """`**kwargs` go into the record as whole values, the message text is not touched."""
    caplog.set_level(logging.INFO)
    lg.logger_info('request', status=200, body={'ok': True})
    [record] = caplog.records
    assert record.getMessage() == 'request'
    assert record.status == 200
    assert record.body == {'ok': True}


def test_logger_reset_trace_id_makes_new_uuid4(monkeypatch, caplog):
    """The reset puts a new uuid4, and `logger_info` immediately writes under it."""
    monkeypatch.setattr(lg, 'trace_id', 'trace-old')
    caplog.set_level(logging.INFO)
    lg.logger_reset_trace_id()
    assert lg.trace_id != 'trace-old'
    assert uuid.UUID(lg.trace_id).version == 4
    lg.logger_info('after reset')
    assert caplog.records[-1].trace_id == lg.trace_id


# ————— logger_exception —————

def test_logger_exception_uses_current_exception(caplog, fixed_trace_id):
    """Call from under except: an ERROR record with that very exception and an extra field."""
    caplog.set_level(logging.INFO)
    err = ValueError('exact reason')
    try:
        raise err
    except ValueError:
        lg.logger_exception('failed', where='here')
    [record] = caplog.records
    assert record.levelname == 'ERROR'
    assert record.exc_info[1] is err
    assert record.where == 'here'


def test_logger_exception_uses_explicit_exc_from_gather(caplog, fixed_trace_id):
    """The exception can be passed explicitly — e.g. one arrived from `asyncio.gather`."""
    caplog.set_level(logging.INFO)
    err = RuntimeError('from gather')
    lg.logger_exception('task failed', exc=err)
    [record] = caplog.records
    assert record.exc_info[1] is err


def test_logger_exception_outside_except_has_no_traceback(caplog, fixed_trace_id):
    """Outside except the call is legal and writes without a traceback: no stack in the output."""
    caplog.set_level(logging.INFO)
    lg.logger_exception('just a line')
    [record] = caplog.records
    assert record.levelname == 'ERROR'
    assert not record.exc_info or record.exc_info[0] is None
    assert 'Traceback' not in caplog.text


# ————— _logging_filename_get / logging_init —————

def test_logging_filename_get_joins_config_and_creates_dir(tmp_log_dir):
    """The file is assembled from data_dir/log_dir, the directory is created upfront."""
    filename = lg._logging_filename_get()
    assert filename == str(tmp_log_dir / 'data' / 'log' / 'app.log')
    assert (tmp_log_dir / 'data' / 'log').is_dir()


def test_logging_init_writes_json_with_severity_trace_and_extra(tmp_log_dir, root_logger_restored,
                                                                fixed_trace_id):
    """The file duplicate is JSON lines: severity instead of levelname, the label and extra fields inside."""
    lg.logging_init()
    lg.logger_info('hello', field='café')
    for handler in logging.getLogger().handlers:
        handler.flush()
    lines = (tmp_log_dir / 'data' / 'log' / 'app.log').read_text(encoding='utf-8').splitlines()
    record = json.loads(lines[-1])
    assert record['message'] == 'hello'
    assert record['severity'] == 'INFO'
    assert record['field'] == 'café'
    assert record['trace_id'] == 'trace-fixed'
    assert 'timestamp' in record
    assert 'café' in lines[-1]  # json_ensure_ascii=False: non-ASCII goes into the file as is


def test_logging_init_keeps_flat_copy_in_stdout_without_extra(tmp_log_dir, root_logger_restored,
                                                             capsys):
    """The flat duplicate in stdout: the message is visible, extra fields — only in the file."""
    lg.logging_init()
    lg.logger_info('flat visible', hidden='only in the file')
    out = capsys.readouterr().out
    assert 'flat visible' in out
    assert 'only in the file' not in out


def test_logging_init_mutes_httpx_and_sets_library_levels(tmp_log_dir, root_logger_restored):
    """httpx/httpcore — WARNING: at INFO their line carries the address, and for Telegram the token is in the path."""
    lg.logging_init()
    assert logging.getLogger('httpx').level == logging.WARNING
    assert logging.getLogger('httpcore').level == logging.WARNING
    assert logging.getLogger('urllib3').level == logging.INFO
    assert logging.getLogger().level == logging.INFO


def test_logging_init_adds_handlers_on_second_call(tmp_log_dir, root_logger_restored):
    """Documented behaviour: handlers are added, not replaced."""
    lg.logging_init()
    lg.logging_init()
    assert sum(isinstance(h, RotatingFileHandler)
               for h in logging.getLogger().handlers) == 2


def test_logging_init_rotates_file_at_10mb_with_seven_backups(tmp_log_dir, root_logger_restored):
    """File rotation: 10 MB per piece, seven spare — as promised in the docstring."""
    lg.logging_init()
    handler = [h for h in logging.getLogger().handlers if isinstance(h, RotatingFileHandler)][-1]
    assert handler.maxBytes == 10 * 1024 * 1024
    assert handler.backupCount == 7
    assert handler.baseFilename == str(tmp_log_dir / 'data' / 'log' / 'app.log')


# ————— httpx hooks (no network, on live httpx objects) —————

def test_log_request_body_stamps_datetime_and_logs_request(caplog, fixed_trace_id):
    """The hook stamps the request with the current time and writes the method, address, body and headers."""
    caplog.set_level(logging.INFO)
    request = httpx.Request('POST', 'https://example.com/bot123/send', json={'k': 'v'})
    asyncio.run(lg.log_request_body(request))
    assert abs(int(request.headers['Datetime']) - time.time()) < 5
    [record] = caplog.records
    assert 'POST https://example.com/bot123/send' in record.getMessage()
    assert '"k"' in record.body and '"v"' in record.body
    assert 'datetime' in {k.lower() for k in record.headers}


def test_log_response_body_logs_status_body_and_duration(caplog, fixed_trace_id):
    """Response 200: checkmark, status, body and duration from the request's Datetime header."""
    caplog.set_level(logging.INFO)
    request = httpx.Request('GET', 'https://example.com/x')
    started = time.time()
    request.headers['Datetime'] = str(int(started) - 2)
    response = httpx.Response(200, request=request, content=b'ok')
    asyncio.run(lg.log_response_body(response))
    [record] = caplog.records
    assert '✅ HTTP Response: 200' in record.getMessage()
    assert 'request time' in record.getMessage()
    # The stamp is truncated to a whole second: duration = 2 + the stamp's fractional
    # part + the time spent since it was set. The upper bound moves with that spent
    # time — a fixed `< 3` fails whenever the fraction plus the gap reaches a second.
    assert 1.5 < record.duration < 3 + (time.time() - started)
    assert record.body == 'ok'


def test_log_response_body_without_datetime_hook_has_no_duration(caplog, fixed_trace_id):
    """Without the paired `log_request_body` there is no duration; status ≠ 200 — the warning icon."""
    caplog.set_level(logging.INFO)
    request = httpx.Request('GET', 'https://example.com/x')
    response = httpx.Response(500, request=request, content=b'boom')
    asyncio.run(lg.log_response_body(response))
    [record] = caplog.records
    assert '⚠️' in record.getMessage()
    assert 'request time' not in record.getMessage()
    assert record.duration is None


def test_log_response_body_pydantic_ai_logs_dialog_and_tokens(caplog, fixed_trace_id):
    """A pydantic-ai request: the correspondence by roles and the total_tokens counter are laid into the log."""
    caplog.set_level(logging.INFO)
    request = _pydantic_request([
        {'role': 'user', 'content': 'hello'},
        {'role': 'tool', 'content': '42'},
        {'role': 'assistant', 'content': '', 'tool_calls': [
            {'function': {'name': 'get_x', 'arguments': '{"q": 1}'}}]},
    ])
    response = httpx.Response(200, request=request, content=json.dumps({
        'choices': [{'message': {'role': 'assistant', 'content': 'done'}}],
        'usage': {'total_tokens': 17}}).encode())
    asyncio.run(lg.log_response_body(response))
    # Records: first the line about the response, then the record with the dialog.
    assert len(caplog.records) == 2
    text = caplog.records[1].getMessage()
    assert 'total_tokens: 17' in text
    assert '👤: hello' in text
    assert '🔧: 42' in text
    assert '🔧 get_x -> ({"q": 1})' in text
    assert '🧠: done' in text


def test_pydantic_dialog_message_opens_with_history_title(caplog, fixed_trace_id):
    """The dialog must begin with the title; right now it drowns between the lines (see reason)."""
    caplog.set_level(logging.INFO)
    request = _pydantic_request([{'role': 'user', 'content': 'one'},
                                 {'role': 'assistant', 'content': 'two'}])
    response = httpx.Response(200, request=request, content=b'{}')
    asyncio.run(lg.log_response_body(response))
    text = caplog.records[-1].getMessage()
    assert text.startswith('👤-🧠')
    assert '👤: one' in text and '🧠: two' in text


def test_log_response_body_pydantic_ai_non_json_response_keeps_dialog(caplog, fixed_trace_id):
    """Response not JSON (gateway/network): without a crash, the dialog stays the lines from the request."""
    caplog.set_level(logging.INFO)
    request = _pydantic_request([{'role': 'user', 'content': 'one'}])
    response = httpx.Response(502, request=request, content=b'<html>bad gateway</html>')
    asyncio.run(lg.log_response_body(response))
    assert len(caplog.records) == 2
    assert '👤: one' in caplog.records[1].getMessage()


def test_log_response_body_plain_user_agent_no_dialog(caplog, fixed_trace_id):
    """An ordinary client (not an LLM): one record about the response, no dialog in the log."""
    caplog.set_level(logging.INFO)
    request = httpx.Request('GET', 'https://example.com/x', headers={'user-agent': 'curl/8'})
    response = httpx.Response(200, request=request, content=b'ok')
    asyncio.run(lg.log_response_body(response))
    assert len(caplog.records) == 1
    assert 'HTTP Response: 200' in caplog.records[0].getMessage()


def _pydantic_request(messages):
    return httpx.Request('POST', 'https://api.example/v1',
                         headers={'user-agent': 'pydantic-ai/0.4'},
                         content=json.dumps({'messages': messages}).encode())