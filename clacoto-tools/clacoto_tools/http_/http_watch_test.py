"""Tests of the `http_watch` watchdog: the path dot, the probe line, refusal as part of the answer — offline.

The network is substituted: `urllib.request.urlopen` is swapped for a stub, there are no
live requests. The CLI runs in-process through `runpy` with the same mock — argument
parsing, `--format` and the return codes are checked for real.
"""
import json
import runpy
import sys
import urllib.error
import urllib.request

import pytest

from clacoto_tools.http_.http_watch import HTTP_WATCH_TIMEOUT, _dig, _probe, http_watch


# ————— the path dot (_dig) —————

def test_dig_nested_dict_path():
    """`data.intent.status` — a descent through nested dictionaries down to the value."""
    body = {'data': {'intent': {'status': 'paid'}}}
    assert _dig(body, 'data.intent.status') == 'paid'


def test_dig_list_index_including_negative():
    """A list index as a number: `items.0.state` and `items.-1.state` (from the end)."""
    body = {'items': [{'state': 'new'}, {'state': 'done'}]}
    assert _dig(body, 'items.0.state') == 'new'
    assert _dig(body, 'items.-1.state') == 'done'


def test_dig_index_out_of_range_is_none_not_exception():
    """An index past the list's edge — None, not IndexError: a refusal must not fell the watchdog's cycle."""
    assert _dig({'items': [1, 2]}, 'items.5') is None
    assert _dig({'items': [1, 2]}, 'items.-5') is None
    assert _dig([], '0') is None


def test_dig_non_numeric_key_on_list_is_none():
    """A non-number where a list is — None instead of a ValueError from int()."""
    assert _dig({'items': [{'state': 'new'}]}, 'items.name') is None


def test_dig_missing_key_is_none():
    """No field — None; an empty string and None as field — the whole answer as a whole."""
    assert _dig({'a': 1}, 'b') is None
    assert _dig({'a': 1}, 'a.b') is None       # a descent through a scalar
    assert _dig({'a': 1}, '') == {'a': 1}
    assert _dig({'a': 1}, None) == {'a': 1}


def test_dig_numeric_key_of_dict_is_not_list_index():
    """A dictionary is not a list: the key `0` as a string is looked for as a string, an int key is not found."""
    assert _dig({'0': 'zero'}, '0') == 'zero'
    assert _dig({0: 'zero'}, '0') is None


# ————— the probe line (_probe) —————

def test_probe_without_field_is_plain_command():
    """Without field the probe is just the module with the URL and `--format value`."""
    assert _probe('https://x.example/api', None) == \
        'python -m http_.http_watch https://x.example/api --format value'


def test_probe_with_field_carries_the_flag():
    """With a field the probe repeats it verbatim — the watchdog executes the line as is."""
    assert _probe('https://x.example/api', 'data.intent.status') == (
        'python -m http_.http_watch https://x.example/api '
        '--field data.intent.status --format value')


# ————— the value probe (http_watch) —————

def test_watch_success_returns_value_and_probe(monkeypatch):
    """A successful answer: the value by the path, the probe, without the 'error' field; timeout — the default."""
    capture = []
    monkeypatch.setattr(urllib.request, 'urlopen', _fake_urlopen(
        json.dumps({'data': {'status': 'paid'}}).encode(), capture=capture))
    out = http_watch('https://x.example/api', 'data.status')
    assert out == {'value_of': 'paid',
                   'probe': 'python -m http_.http_watch https://x.example/api '
                            '--field data.status --format value'}
    [(req, timeout)] = capture
    assert req.full_url == 'https://x.example/api'
    assert timeout == HTTP_WATCH_TIMEOUT
    assert req.headers['Accept'] == 'application/json'


def test_watch_custom_headers_are_merged(monkeypatch):
    """One's own headers reach the request next to the default accept."""
    capture = []
    monkeypatch.setattr(urllib.request, 'urlopen', _fake_urlopen(b'{}', capture=capture))
    http_watch('https://x.example/api', headers={'x-api-key': 'k-777'})
    [(req, _)] = capture
    assert req.headers['X-api-key'] == 'k-777'
    assert req.headers['Accept'] == 'application/json'


def test_watch_http_error_reports_status_code(monkeypatch):
    """HTTP 4xx/5xx — a refusal 'HTTP <code>' in words, not "cannot get through": HTTPError is a URLError descendant."""
    exc = urllib.error.HTTPError('https://x.example/api', 404, 'Not Found', {}, None)
    monkeypatch.setattr(urllib.request, 'urlopen', _fake_urlopen(exc=exc))
    out = http_watch('https://x.example/api', 'status')
    assert out['value_of'] is None
    assert out['error'] == 'HTTP 404'
    assert 'probe' in out


def test_watch_url_error_says_unreachable(monkeypatch):
    """Network/DNS — "cannot get through", the value is None, the probe is in place."""
    monkeypatch.setattr(urllib.request, 'urlopen',
                        _fake_urlopen(exc=urllib.error.URLError('refused')))
    out = http_watch('https://x.example/api')
    assert out['value_of'] is None
    assert out['error'].startswith('cannot get through')
    assert out['probe'].endswith('--format value')


def test_watch_timeout_and_oserror_reported_not_raised(monkeypatch):
    """A timeout is part of the answer: the watchdog's cycle is not cut short by a traceback."""
    monkeypatch.setattr(urllib.request, 'urlopen', _fake_urlopen(exc=TimeoutError()))
    out = http_watch('https://x.example/api')
    assert out['value_of'] is None and 'error' in out


def test_watch_non_json_body_says_not_json(monkeypatch):
    """HTML instead of JSON — "the answer is not JSON", not a traceback from json.loads."""
    monkeypatch.setattr(urllib.request, 'urlopen', _fake_urlopen(b'<html>oops</html>'))
    out = http_watch('https://x.example/api', 'status')
    assert out['value_of'] is None
    assert out['error'].startswith('the answer is not JSON')


def test_watch_missing_field_is_error_as_docstring_promises(monkeypatch):
    """The docstring: "the network, a timeout, non-JSON in the body and a missing field look the same"."""
    monkeypatch.setattr(urllib.request, 'urlopen',
                        _fake_urlopen(json.dumps({'status': 'paid'}).encode()))
    out = http_watch('https://x.example/api', 'gone.away')
    assert out['value_of'] is None
    assert 'error' in out


# ————— CLI —————

def test_cli_json_format_prints_whole_result(monkeypatch, capsys):
    """`--format json` (the default) — the whole answer with the value and the probe, code 0."""
    code, out, _ = _run_cli(monkeypatch, capsys,
                            ['https://x.example/api', '--field', 'status'],
                            payload=json.dumps({'status': 'paid'}).encode())
    assert code == 0
    printed = json.loads(out)
    assert printed['value_of'] == 'paid'
    assert printed['probe'].startswith('python -m http_.http_watch ')


def test_cli_value_format_prints_only_value(monkeypatch, capsys):
    """`--format value` — the single value as a string, without the JSON wrapper: this is how the watchdog probes."""
    code, out, _ = _run_cli(monkeypatch, capsys,
                            ['https://x.example/api', '--field', 'status',
                             '--format', 'value'],
                            payload=json.dumps({'status': 'paid'}).encode())
    assert code == 0
    assert out.strip() == 'paid'


def test_cli_expect_zero_on_match_one_on_mismatch(monkeypatch, capsys):
    """`--expect`: code 0 — the value matched, 1 — did not; the comparison is by str() of the value."""
    payload = json.dumps({'status': 'paid'}).encode()
    code_ok, _, _ = _run_cli(monkeypatch, capsys,
                             ['https://x.example/api', '--field', 'status',
                              '--expect', 'paid'], payload=payload)
    assert code_ok == 0
    code_bad, _, _ = _run_cli(monkeypatch, capsys,
                              ['https://x.example/api', '--field', 'status',
                               '--expect', 'pending'], payload=payload)
    assert code_bad == 1


def test_cli_exits_one_when_probe_errors(monkeypatch, capsys):
    """Without --expect a network refusal — code 1: the watchdog sees that the probe failed."""
    code, out, _ = _run_cli(monkeypatch, capsys, ['https://x.example/api'],
                            exc=urllib.error.URLError('refused'))
    assert code == 1
    assert json.loads(out)['value_of'] is None


def test_cli_header_flag_reaches_request(monkeypatch, capsys):
    """`--header KEY=value` reaches the request; `--timeout` — reaches urlopen."""
    code, _, capture = _run_cli(monkeypatch, capsys,
                                ['https://x.example/api', '--header', 'x-api-key=k-1',
                                 '--timeout', '3'],
                                payload=b'{}')
    assert code == 0
    [(req, timeout)] = capture
    assert req.headers['X-api-key'] == 'k-1'
    assert timeout == 3.0


# ————— network stub —————

class _Resp:
    """A faked answer: content as bytes, a context manager like urlopen's."""

    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen(payload=b'{}', exc=None, capture=None):
    """An urlopen stub: gives `payload` or raises `exc`; into `capture` it puts (req, timeout)."""
    def fake(req, timeout=None):
        if capture is not None:
            capture.append((req, timeout))
        if exc is not None:
            raise exc
        return _Resp(payload)
    return fake


def _run_cli(monkeypatch, capsys, argv, payload=b'{}', exc=None):
    """The module's CLI in this process: argv, a mock network; returns (exit code, stdout)."""
    capture = []
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.http_.http_watch', *argv])
    # the module is already imported in the file header — remove it from sys.modules,
    # otherwise runpy warns
    monkeypatch.delitem(sys.modules, 'clacoto_tools.http_.http_watch', raising=False)
    monkeypatch.setattr(urllib.request, 'urlopen', _fake_urlopen(payload, exc, capture))
    with pytest.raises(SystemExit) as ei:
        runpy.run_module('clacoto_tools.http_.http_watch', run_name='__main__')
    return ei.value.code, capsys.readouterr().out, capture
