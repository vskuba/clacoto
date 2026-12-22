"""Tests for the rabbitmq_ management API client: URL, basic-auth, body, answer parsing — offline.

`urllib.request.urlopen` is replaced by a stand-in: what is checked is visible from the
ready Request (address, headers, JSON body) and from the answer-parsing branches; a live broker
and the network are not needed at all.
"""
import base64
import io
import json
import urllib.error
import urllib.parse
import urllib.request

import clacoto_tools.rabbitmq_.rabbitmq_ as mod


# ————— request assembly —————


def test_request_url_method_and_timeout(monkeypatch):
    """The leading slash of the path is stripped, the method goes upper-case, timeout reaches urlopen."""
    seen = _urlopen(monkeypatch)

    parsed, err = mod.rabbitmq_mgmt_request('get', 'rb', '/queues')

    assert (parsed, err) == ({}, None)
    req, timeout, context = seen[0]
    assert req.full_url == 'http://rb:15672/api/queues'
    assert req.get_method() == 'GET'
    assert timeout == mod.RABBITMQ_MGMT_TIMEOUT and context is None


def test_https_scheme_disables_tls_check(monkeypatch):
    """Cloud console: scheme='https' — a context without certificate checking, otherwise an internal CA blocks."""
    seen = _urlopen(monkeypatch)

    mod.rabbitmq_mgmt_request('GET', 'rb.example.com', 'overview', port=443, scheme='https')

    req, _, context = seen[0]
    assert req.full_url == 'https://rb.example.com:443/api/overview'
    assert context is not None


def test_basic_auth_header_is_base64_pair(monkeypatch):
    """Basic-auth from the passed credentials — not from .env and not as guest, when credentials are named."""
    seen = _urlopen(monkeypatch)

    mod.rabbitmq_mgmt_request('GET', 'rb', 'overview', user='admin', password='p/c')

    assert _header(seen[0][0], 'Authorization') == 'Basic ' + \
        base64.b64encode(b'admin:p/c').decode('ascii')


def test_accept_wildcard_saves_delete_from_406(monkeypatch):
    """`Accept: */*` is required: with application/json the purge (DELETE 204) gave 406 on prod-DLQ."""
    seen = _urlopen(monkeypatch)

    mod.rabbitmq_mgmt_request('DELETE', 'rb', 'queues/%2F/dlq/contents')

    req = seen[0][0]
    assert _header(req, 'Accept') == '*/*'
    assert _header(req, 'User-Agent') == mod.RABBITMQ_MGMT_USER_AGENT


def test_body_json_utf8_and_content_type(monkeypatch):
    """The body is JSON in utf-8 without \\uXXXX (Cyrillic in the message stays alive), with Content-Type."""
    seen = _urlopen(monkeypatch)
    body = {'text': 'café', 'n': 1}

    mod.rabbitmq_mgmt_request('POST', 'rb', 'api-noop', body=body)

    req = seen[0][0]
    assert req.data == json.dumps(body, ensure_ascii=False).encode('utf-8')
    assert _header(req, 'Content-Type') == 'application/json;charset=utf-8'


def test_no_body_means_no_data_no_content_type(monkeypatch):
    seen = _urlopen(monkeypatch)

    mod.rabbitmq_mgmt_request('GET', 'rb', 'overview')

    req = seen[0][0]
    assert req.data is None and _header(req, 'Content-Type') is None


# ————— answer parsing —————


def test_json_answer_parsed_as_is(monkeypatch):
    """Dict and list from the API are returned as they are — the parsing does not "pack" the answer."""
    _urlopen(monkeypatch, payload=b'[{"name": "q1"}]')
    assert mod.rabbitmq_mgmt_get('rb', 'queues') == ([{'name': 'q1'}], None)


def test_empty_answer_is_none_without_error(monkeypatch):
    """204/empty body (purge, declare) — (None, None): success without text."""
    _urlopen(monkeypatch, payload=b'   ')
    assert mod.rabbitmq_mgmt_get('rb', 'x') == (None, None)


def test_non_json_answer_passes_through_as_text(monkeypatch):
    """Non-json (aliveness 'OK') — out as a string, not a parsing error."""
    _urlopen(monkeypatch, payload=b'OK')
    assert mod.rabbitmq_mgmt_get('rb', 'aliveness-test') == ('OK', None)


def test_http_error_truncates_body_at_240(monkeypatch):
    """HTTP error: method, address, code and a body no longer than 240 bytes — the log dump is not flooded."""
    url = 'http://rb:15672/api/queues'
    _urlopen(monkeypatch, raises=urllib.error.HTTPError(
        url, 404, 'Not Found', {}, io.BytesIO(b'E' * 300)))

    parsed, err = mod.rabbitmq_mgmt_request('GET', 'rb', 'queues')

    assert parsed is None and 'GET ' + url + ' -> HTTP 404' in err
    assert 'E' * 240 in err and 'E' * 241 not in err


def test_unreachable_host_names_reason(monkeypatch):
    _urlopen(monkeypatch, raises=urllib.error.URLError('Connection refused'))

    parsed, err = mod.rabbitmq_mgmt_request('GET', 'rb', 'overview')

    assert parsed is None and 'unreachable' in err and 'Connection refused' in err


def test_connection_reset_reported_as_disconnect(monkeypatch):
    _urlopen(monkeypatch, raises=ConnectionResetError(104, 'reset by peer'))

    parsed, err = mod.rabbitmq_mgmt_request('GET', 'rb', 'overview')

    assert parsed is None and 'connection dropped' in err


# ————— rabbitmq_mgmt_get —————


def test_mgmt_get_maps_to_get_request(monkeypatch):
    """The wrapper is GET only: the path and scheme pass through unedited, the body is absent."""
    calls = _capture(monkeypatch)

    mod.rabbitmq_mgmt_get('h', 'aliveness/test/%2F/pay', user='u', password='p',
                          port=443, scheme='https')

    assert calls[0]['method'] == 'GET' and calls[0]['body'] is None
    assert calls[0]['path'] == 'aliveness/test/%2F/pay'
    assert calls[0]['scheme'] == 'https' and calls[0]['port'] == 443


# ————— publish —————


def test_publish_requires_routing_key(monkeypatch):
    """An empty routing_key — a refusal before any request: a publish to '' is a publish into nowhere."""
    calls = _capture(monkeypatch)

    parsed, err = mod.rabbitmq_queue_publish('rb', 'pg', '')

    assert parsed is None and 'routing_key' in err and calls == []


def test_publish_default_vhost_encoded_in_path(monkeypatch):
    """An empty vhost is '/'; in the URL it must arrive as %2F, otherwise the path doubles."""
    calls = _capture(monkeypatch)

    mod.rabbitmq_queue_publish('rb', '', 'orders')

    assert calls[0]['method'] == 'POST'
    assert calls[0]['path'] == 'queues/%2F/orders/publish'
    assert calls[0]['body']['vhost'] == '/'


def test_publish_routing_key_is_quoted(monkeypatch):
    """A key with '/' is part of the path, escaped, not split into segments."""
    calls = _capture(monkeypatch)

    mod.rabbitmq_queue_publish('rb', 'pg', 'a/b')

    assert calls[0]['path'] == 'queues/pg/a%2Fb/publish'


def test_publish_dict_body_serialized_str_body_as_is(monkeypatch):
    """A dict — as a JSON body (ensure_ascii=False), a string — as it is; the encoding is always string."""
    calls = _capture(monkeypatch)

    mod.rabbitmq_queue_publish('rb', 'pg', 'q', body={'text': 'café'})
    mod.rabbitmq_queue_publish('rb', 'pg', 'q', body='raw')

    assert calls[0]['body']['payload'] == json.dumps({'text': 'café'}, ensure_ascii=False)
    assert calls[1]['body']['payload'] == 'raw'
    assert all(c['body']['payload_encoding'] == 'string' for c in calls)


def test_publish_properties_defaults_and_merge_order(monkeypatch):
    """delivery_mode=2 by default; properties on top of the defaults, message_properties on top of properties."""
    calls = _capture(monkeypatch)

    mod.rabbitmq_queue_publish('rb', 'pg', 'q')
    mod.rabbitmq_queue_publish('rb', 'pg', 'q', properties={'delivery_mode': 1, 'priority': 5},
                               message_properties={'delivery_mode': 7})

    assert calls[0]['body']['properties']['delivery_mode'] == 2
    merged = calls[1]['body']['properties']
    assert merged['delivery_mode'] == 7 and merged['priority'] == 5


def test_publish_exchange_added_only_when_set(monkeypatch):
    calls = _capture(monkeypatch)

    mod.rabbitmq_queue_publish('rb', 'pg', 'q')
    mod.rabbitmq_queue_publish('rb', 'pg', 'q', exchange='events')

    assert 'exchange' not in calls[0]['body']
    assert calls[1]['body']['exchange'] == 'events'


def test_publish_result_passes_through(monkeypatch):
    """The answer and error of the management API are given to the caller without re-parsing."""
    calls = _capture(monkeypatch, results=[({'r': 1}, None), (None, 'boom')])

    assert mod.rabbitmq_queue_publish('rb', 'pg', 'q') == ({'r': 1}, None)
    assert mod.rabbitmq_queue_publish('rb', 'pg', 'q') == (None, 'boom')
    assert len(calls) == 2


# ————— declare —————


def test_declare_requires_queue(monkeypatch):
    calls = _capture(monkeypatch)

    assert mod.rabbitmq_queue_declare('rb', 'pg', '') == (None, 'need a queue (the queue name)')
    assert calls == []


def test_declare_path_carries_durable_args_autodelete(monkeypatch):
    """The arguments ride as a JSON path segment, durable as a query, auto-delete only when enabled."""
    calls = _capture(monkeypatch)
    args = {'x-delayed-type': 'delayed'}

    mod.rabbitmq_queue_declare('rb', 'pg', 'slow', arguments=args)
    mod.rabbitmq_queue_declare('rb', 'pg', 'tmp', durable=False, auto_delete=True)

    seg = urllib.parse.quote(json.dumps(args), safe='')
    assert calls[0]['path'] == f'queues/pg/slow/{seg}?durable=true'
    assert calls[1]['path'] == 'queues/pg/tmp?durable=false&auto-delete=true'
    assert calls[0]['method'] == 'PUT' and calls[0]['body'] == {}


def test_declare_result_is_flag(monkeypatch):
    calls = _capture(monkeypatch, results=[(None, None), (None, 'boom')])

    assert mod.rabbitmq_queue_declare('rb', '', 'q') == (True, None)
    assert mod.rabbitmq_queue_declare('rb', '', 'q') == (False, 'boom')


# ————— purge / depth —————


def test_purge_requires_queue(monkeypatch):
    calls = _capture(monkeypatch)

    assert mod.rabbitmq_queue_purge('rb', 'pg', '') == (False, 'need a queue (the queue name)')
    assert calls == []


def test_purge_deletes_contents_with_scheme(monkeypatch):
    """Purge is DELETE .../contents; the scheme (cloud — https) reaches the request."""
    calls = _capture(monkeypatch, results=[(None, None), (None, 'boom')])

    assert mod.rabbitmq_queue_purge('rb', '', 'dlq', scheme='https') == (True, None)
    assert mod.rabbitmq_queue_purge('rb', '', 'dlq') == (False, 'boom')

    assert calls[0]['method'] == 'DELETE' and calls[0]['scheme'] == 'https'
    assert calls[0]['path'] == 'queues/%2F/dlq/contents'


def test_depth_requires_queue(monkeypatch):
    calls = _capture(monkeypatch)

    assert mod.rabbitmq_queue_depth('rb', 'pg', '') == (None, 'need a queue (the queue name)')
    assert calls == []


def test_depth_picks_counter_fields(monkeypatch):
    """Only the counters are taken from the queue answer — the extra fat (node, policy) does not ride out."""
    calls = _capture(monkeypatch, results=[({'name': 'q', 'policy': 'ha', 'messages': 3,
                                            'messages_ready': 2,
                                            'messages_unacknowledged': 1, 'consumers': 0,
                                            'consumer_details': [], 'state': 'running',
                                            'message_stats': {}}, None)])

    got, err = mod.rabbitmq_queue_depth('rb', 'pg', 'q')

    assert err is None and got == {'messages': 3, 'messages_ready': 2,
                                   'messages_unacknowledged': 1, 'consumers': 0,
                                   'consumer_details': [], 'state': 'running'}
    assert calls[0]['path'] == 'queues/pg/q'


def test_depth_rejects_non_queue_answer(monkeypatch):
    """An answer without message_stats is not a queue (a 404 could have returned html), the caller must see the swap."""
    _capture(monkeypatch, results=[('<html>404</html>', None)])

    got, err = mod.rabbitmq_queue_depth('rb', 'pg', 'q')

    assert got is None and 'did not answer with a queue' in err


def test_depth_passes_error(monkeypatch):
    _capture(monkeypatch, results=[(None, 'boom')])

    assert mod.rabbitmq_queue_depth('rb', 'pg', 'q') == (None, 'boom')


# ————— vhost_create —————


def test_vhost_create_requires_vhost(monkeypatch):
    calls = _capture(monkeypatch)

    assert mod.rabbitmq_vhost_create('rb', '') == (False, 'need a vhost (the name of the vhost being created)')
    assert calls == []


def test_vhost_create_grants_full_permissions(monkeypatch):
    """Two PUTs: the vhost itself, then permissions with .* — without the second the vhost is useless."""
    calls = _capture(monkeypatch)

    assert mod.rabbitmq_vhost_create('rb', 'payment_gateway') == (True, None)

    assert [c['path'] for c in calls] == ['vhosts/payment_gateway',
                                          'permissions/payment_gateway/guest']
    assert calls[1]['body']['permissions'] == {'configure': '.*', 'write': '.*', 'read': '.*'}
    assert calls[1]['body']['vhost'] == 'payment_gateway'


def test_vhost_create_stops_when_vhost_put_fails(monkeypatch):
    calls = _capture(monkeypatch, results=[(None, 'boom'), ({}, None)])

    assert mod.rabbitmq_vhost_create('rb', 'v') == (False, 'boom')
    assert len(calls) == 1  # permissions for a failed vhost is not sent


def _header(req, name):
    """A Request header without case dependence: urllib edits it its own way."""
    return {k.lower(): v for k, v in req.headers.items()}.get(name.lower())


# ————— stand-ins —————


class _Resp:
    def __init__(self, raw):
        self._raw = raw

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _urlopen(monkeypatch, payload=b'{}', raises=None):
    """urlopen replacement: collects (request, timeout, context); payload/raises are the "server" answer."""
    seen = []

    def fake(request, timeout=None, context=None):
        seen.append((request, timeout, context))
        if raises is not None:
            raise raises
        return _Resp(payload)

    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    return seen


def _capture(monkeypatch, results=((None, None),)):
    """rabbitmq_mgmt_request replacement: collects calls, answers come from the results list (the last repeats)."""
    calls = []

    def fake(method, host, path, user, password, port, timeout, body=None, scheme='http'):
        calls.append({'method': method, 'host': host, 'path': path, 'user': user,
                      'password': password, 'port': port, 'body': body, 'scheme': scheme})
        return results[min(len(calls) - 1, len(results) - 1)]

    monkeypatch.setattr(mod, 'rabbitmq_mgmt_request', fake)
    return calls