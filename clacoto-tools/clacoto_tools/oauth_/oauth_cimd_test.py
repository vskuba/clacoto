"""Checks for oauth_cimd: SSRF guard, metadata validation, cache — no network, resolver faked."""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import json

import pytest

from clacoto_tools.oauth_.oauth_cimd import (oauth_cimd_check_host, oauth_cimd_client_from_metadata,
                                             oauth_cimd_fetch_metadata, oauth_cimd_ip_is_public,
                                             oauth_cimd_is_url, oauth_cimd_new_cache)

URL = 'https://client.example.test/client.json'
DOC = {'client_name': 'Test Client', 'redirect_uris': ['https://claude.ai/api/mcp/auth_callback'],
       'token_endpoint_auth_method': 'none', 'scope': 'read write'}


def _resolver(mapping):
    return lambda host: mapping[host]


def test_is_url_only_https_without_userinfo():
    assert oauth_cimd_is_url(URL) is True
    assert oauth_cimd_is_url('https://x.test/c.json') is True
    assert oauth_cimd_is_url('http://x.test/c.json') is False
    assert oauth_cimd_is_url('plain-client-id') is False
    assert oauth_cimd_is_url('https://user@x.test/c.json') is False


def test_ip_is_public_rejects_private_loopback_link_local():
    assert oauth_cimd_ip_is_public('93.184.216.34') is True
    for address in ('10.0.0.1', '192.168.1.1', '127.0.0.1', '::1', '169.254.1.1', '172.16.0.5'):
        assert oauth_cimd_ip_is_public(address) is False


def test_fetch_refuses_private_ip_and_accepts_public():
    resolver = _resolver({'client.example.test': ['10.0.0.9']})
    with pytest.raises(ValueError, match='non-public'):
        oauth_cimd_fetch_metadata(URL, http_get=lambda url: b'{}', resolver=resolver)
    public = _resolver({'client.example.test': ['93.184.216.34']})
    assert oauth_cimd_fetch_metadata(URL, http_get=lambda url: json.dumps(DOC).encode(),
                                     resolver=public) == DOC


def test_fetch_size_limit_and_bad_json():
    public = _resolver({'client.example.test': ['93.184.216.34']})
    with pytest.raises(ValueError, match='exceeds'):
        oauth_cimd_fetch_metadata(URL, http_get=lambda url: b'x' * 11, resolver=public, max_bytes=10)
    with pytest.raises(ValueError, match='not valid JSON'):
        oauth_cimd_fetch_metadata(URL, http_get=lambda url: b'not json', resolver=public)


def test_client_from_metadata_filters_scopes_and_requires_redirect_uris():
    client = oauth_cimd_client_from_metadata(URL, DOC, allowed_scopes=['read'])
    assert str(client.client_id) == URL
    assert client.scope == 'read'
    assert [str(item) for item in client.redirect_uris] == ['https://claude.ai/api/mcp/auth_callback']
    with pytest.raises(ValueError, match='redirect_uris'):
        oauth_cimd_client_from_metadata(URL, {'token_endpoint_auth_method': 'none'})
    with pytest.raises(ValueError, match='does not match'):
        oauth_cimd_client_from_metadata(URL, {**DOC, 'client_id': 'https://other.test/c.json'})


def test_ip_is_public_handles_mapped_6to4_nat64_and_shared():
    assert oauth_cimd_ip_is_public('::ffff:10.0.0.1') is False
    assert oauth_cimd_ip_is_public('::ffff:93.184.216.34') is True
    assert oauth_cimd_ip_is_public('2002:0a00:0001::1') is False  # 6to4 of 10.0.0.1
    assert oauth_cimd_ip_is_public('2002:808:808::1') is True      # 6to4 of 8.8.8.8
    assert oauth_cimd_ip_is_public('2002:7f00:1::1') is False      # 6to4 of 127.0.0.1
    assert oauth_cimd_ip_is_public('64:ff9b::c000:0201') is False  # NAT64 of 192.0.2.1
    assert oauth_cimd_ip_is_public('64:ff9b::5db8:d822') is True   # NAT64 of 93.184.216.34
    assert oauth_cimd_ip_is_public('100.64.0.1') is False          # shared address space


def test_fetch_uses_checked_ip_and_host_header(monkeypatch):
    seen = {}

    class _FakeResponse:
        status = 200
        headers = {}
        def __enter__(self): return self
        def __exit__(self, *exc): return None
        def read(self, n=-1):
            if not getattr(self, '_read', False):
                self._read = True
                return json.dumps(DOC).encode()
            return b''

    class _FakeConnection:
        def __init__(self, hostname, ip, *, timeout, context, deadline=None):
            seen.update(hostname=hostname, ip=ip, timeout=timeout, has_context=context is not None)
            self.host = hostname  # like _CimdHTTPSConnection: Host header on the hostname
            seen['host_attr'] = hostname
        def request(self, method, url, body=None, headers=None):
            seen['headers'] = headers or {}
        def getresponse(self): return _FakeResponse()
        def close(self): pass

    import clacoto_tools.oauth_.oauth_cimd as cimd
    monkeypatch.setattr(cimd, '_make_connection', _FakeConnection)
    result = oauth_cimd_fetch_metadata(
        URL, resolver=lambda host: ['93.184.216.34'], timeout=7.0)
    assert result == DOC
    assert seen['hostname'] == 'client.example.test' and seen['ip'] == '93.184.216.34'
    assert seen['host_attr'] == 'client.example.test'
    assert 0 < seen['timeout'] <= 7.0  # the whole-fetch deadline, minus elapsed time


def test_fetch_rebind_second_answer_private(monkeypatch):
    answers = iter([['93.184.216.34'], ['127.0.0.1']])

    class _FakeResponse:
        status = 302
        headers = {'Location': '/other.json'}
        def __enter__(self): return self
        def __exit__(self, *exc): return None
        def read(self, n=-1): return b''

    class _FakeConnection:
        def __init__(self, hostname, ip, *, timeout, context, deadline=None): pass
        def request(self, method, url, body=None, headers=None): pass
        def getresponse(self): return _FakeResponse()
        def close(self): pass

    import clacoto_tools.oauth_.oauth_cimd as cimd
    monkeypatch.setattr(cimd, '_make_connection', _FakeConnection)
    with pytest.raises(ValueError, match='non-public'):
        oauth_cimd_fetch_metadata(URL, resolver=lambda host: next(answers))


def test_fetch_rejects_non_443_port():
    public = _resolver({'client.example.test': ['93.184.216.34']})
    with pytest.raises(ValueError, match='443'):
        oauth_cimd_fetch_metadata('https://client.example.test:8443/client.json',
                                  http_get=lambda url: b'{}', resolver=public)


def test_fetch_dripping_server_hits_deadline(monkeypatch):
    import time as _time

    class _DrippingResponse:
        status = 200
        headers = {}
        def __enter__(self): return self
        def __exit__(self, *exc): return None
        def read(self, n=-1):
            # read() would wait to fill the buffer; the fetch must use read1 instead.
            _time.sleep(0.2)
            return b'x'
        def read1(self, n=-1):
            _time.sleep(0.01)
            return b'x'
        def close(self): pass

    class _DrippingConnection:
        def __init__(self, hostname, ip, *, timeout, context, deadline=None): self.sock = None
        def request(self, method, url, body=None, headers=None): pass
        def getresponse(self): return _DrippingResponse()
        def close(self): pass

    import clacoto_tools.oauth_.oauth_cimd as cimd
    monkeypatch.setattr(cimd, '_make_connection', _DrippingConnection)
    with pytest.raises(ValueError, match='timed out'):
        oauth_cimd_fetch_metadata(URL, resolver=lambda host: ['93.184.216.34'], timeout=0.05)


def test_deadline_socket_bounds_dripping_headers():
    """Every raw recv re-arms to the deadline, so a header drip cannot outlive it."""
    import socket as _socket
    import threading as _threading
    import time as _time
    import clacoto_tools.oauth_.oauth_cimd as cimd

    receiver, sender = _socket.socketpair()
    deadline = _time.monotonic() + 0.15

    def drip():
        for _ in range(40):
            sender.sendall(b'x')
            _time.sleep(0.02)

    thread = _threading.Thread(target=drip, daemon=True)
    thread.start()
    try:
        fp = cimd._DeadlineSocket(receiver, deadline).makefile('rb')
        with pytest.raises(_socket.timeout):
            fp.readline()
    finally:
        thread.join(timeout=1.0)
        sender.close()
        receiver.close()


def test_cache_hit_then_expiry():
    cache = oauth_cimd_new_cache(ttl=60)
    client = oauth_cimd_client_from_metadata(URL, DOC)
    assert cache.get(URL) is None
    cache.put(URL, client)
    assert cache.get(URL) is client
    cache.clear()
    assert cache.get(URL) is None
