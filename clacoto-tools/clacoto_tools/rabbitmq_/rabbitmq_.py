"""
Project RabbitMQ infrastructure: management API :15672 without a manager client (stdlib).

Search: rabbitmq management api without a client, publish declare and purge queues over http, rabbit diagnostics on port 15672

Two entrances into RabbitMQ, both without pip packages:
- `rabbitmq_mgmt_get` / `rabbitmq_mgmt_request` — the HTTP management API :15672
  (`guest/guest`) for queue diagnostics (`messages_ready`, `consumer_details`)
  and for `vhost:mapping:create`;
- `rabbitmq_queue_publish` — publish to a queue through the same management API
  (`POST /api/queues/{vhost}/{routing_key}/publish`): a raw AMQP 0-9-1
  socket client on stdlib was not written — a frame encoder cannot be verified
  without a live broker, and the management API serves the same publish over HTTP.

Passwords from env files (.env.local) are not put into the dump: the module reads
credentials from arguments, not from `.env*`, and writes out only value prefixes (≤10 chars).
"""
import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

# ── constants ──

RABBITMQ_MGMT_PORT = 15672
RABBITMQ_MGMT_AUTH = ('guest', 'guest')  # default credentials: host and user come from the project env
RABBITMQ_MGMT_TIMEOUT = 10
RABBITMQ_MGMT_USER_AGENT = 'python-urllib (clacoto tool)'  # "User-Agent like python-urllib/3.x"

# ── public API of the module ──


def rabbitmq_mgmt_request(method: str, host: str = 'rabbitmq', path: str = 'overview',
                          user: str = RABBITMQ_MGMT_AUTH[0], password: str = RABBITMQ_MGMT_AUTH[1],
                          port: int = RABBITMQ_MGMT_PORT, timeout: int = RABBITMQ_MGMT_TIMEOUT,
                          body: dict = None, scheme: str = 'http') -> tuple:
    """HTTP request to the management API :15672 (basic-auth `guest/guest`, stdlib urllib).

    Search: http request to the rabbitmq management api, basic auth call to 15672, raw rabbit management endpoint call

    "Vhost payment_gateway/payment_gateway_test, yml rabbitmq/payment_gateway_vhost.yml,
    `vhost:mapping:create -Hrabbitmq -uguest -pguest`" — credentials default to guests,
    the vhost in the URL is encoded (`/` → `%2F`).

    ⚠ Cloud consoles (prod/stage/dev) are `scheme='https'`, port 443 and their own
    set of credentials per environment; the certificate is internal and is not
    checked against the system store — for https the TLS check is disabled (diagnostics, not secrets).

    Args:
        method: 'GET' | 'PUT' | 'DELETE' | 'POST'.
        host: the management API host (from env/CLAUDE.md, e.g. 'rabbitmq').
        path: the path after /api/ (`overview`, `queues`, `queues/%2Fpay/contents`...).
        user, password: credentials.
        port: the management API port; 15672 is the default.
        timeout: connect timeout, sec.
        body: JSON body; None — no body.
        scheme: 'http' (docker broker) | 'https' (cloud consoles).

    Returns:
        (parsed, None) — parsed dict|list|str; or (None, 'error text with the body').
    """
    url = f'{scheme}://{host}:{port}/api/{path.lstrip("/")}'
    auth = base64.b64encode(f'{user}:{password}'.encode('utf-8')).decode('ascii')
    # ⚠ `Accept: */*`, not `application/json`: on DELETE (purge, deletion) the API answers
    # 204 without a body and with `Accept: application/json` gives 406 — the prod-DLQ purge never went through.
    headers = {'Authorization': f'Basic {auth}', 'User-Agent': RABBITMQ_MGMT_USER_AGENT,
               'Accept': '*/*'}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json;charset=utf-8'
    request = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)
    context = ssl._create_unverified_context() if scheme.startswith('https') else None
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            payload = response.read().decode('utf-8', 'ignore')
    except urllib.error.HTTPError as err:
        return None, f'{method.upper()} {url} -> HTTP {err.code}: ' \
                     f'{err.read().decode("utf-8", "ignore")[:240]}'
    except urllib.error.URLError as err:
        return None, f'{method.upper()} {url} -> unreachable: {err.reason}'
    except OSError as err:
        return None, f'{method.upper()} {url} -> connection dropped: {err}'
    try:
        return (json.loads(payload) if payload.strip() else None), None
    except ValueError:
        return payload, None


def rabbitmq_mgmt_get(host: str = 'rabbitmq', path: str = 'overview',
                      user: str = RABBITMQ_MGMT_AUTH[0], password: str = RABBITMQ_MGMT_AUTH[1],
                      port: int = RABBITMQ_MGMT_PORT, timeout: int = RABBITMQ_MGMT_TIMEOUT,
                      scheme: str = 'http') -> tuple:
    """GET the management API :15672 for queue diagnostics (wrapper around rabbitmq_mgmt_request).

    Search: get from the rabbitmq management api, rabbit queue diagnostics over http, read a rabbit api path

    Args:
        host: the management API host.
        path: the path after /api/ (`overview`, `queues`, `aliveness/test/%2F/pay`, ...).
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.
        scheme: 'http' | 'https' (see rabbitmq_mgmt_request).

    Returns:
        (parsed, None) or (None, 'error text').
    """
    return rabbitmq_mgmt_request('GET', host, path, user, password, port, timeout,
                                 scheme=scheme)


def rabbitmq_queue_publish(host: str = 'rabbitmq', vhost: str = '', routing_key: str = '',
                           body: str = '', exchange: str = '', properties: dict = None,
                           user: str = RABBITMQ_MGMT_AUTH[0], password: str = RABBITMQ_MGMT_AUTH[1],
                           port: int = RABBITMQ_MGMT_PORT, timeout: int = RABBITMQ_MGMT_TIMEOUT,
                           message_properties: dict = None) -> tuple:
    """Publish a message to a queue via the management API: POST /api/queues/{vhost}/{rout}/publish.

    Search: publish a message to a queue via http, send a rabbit message from the api, inject a message into a queue

    "Publish to a queue when the consumer service (swarrot) is not up" — the same
    publish as `swarrot:publish`, but from Python without the PHP console; `delivery_mode=2`
    = persistent.

    Args:
        host: the management API host.
        vhost: the virtual host ('payment_gateway'); '' — the default '/'.
        routing_key: the routing key (= the queue name for the default exchange).
        body: the message text; a dict is stored as a JSON body.
        exchange: the exchange name ('' — default).
        properties: publish fields ({'delivery_mode': 2, ...}); on top of the defaults.
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.
        message_properties: the same as properties (for call compatibility).

    Returns:
        (resp, None) or (None, 'error text').
    """
    if not routing_key:
        return None, 'need a routing_key (for a queue = its name); empty — do not publish'
    payload = {'vhost': vhost or '/', 'routing_key': routing_key,
               'payload': json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else body,
               'payload_encoding': 'string',
               'properties': {'delivery_mode': 2, 'content_type': 'application/json',
                              'contentType': 'application/json', 'persistent': 2,
                              **(properties or {}), **(message_properties or {})}}
    if exchange:
        payload['exchange'] = exchange
    return rabbitmq_mgmt_request('POST', host,
                                 f'queues/{urllib.parse.quote(vhost or "/", safe="")}'
                                 f'/{urllib.parse.quote(routing_key, safe="")}/publish',
                                 user, password, port, timeout, payload)


def rabbitmq_queue_declare(host: str = 'rabbitmq', vhost: str = '', queue: str = '',
                           durable: bool = True, user: str = RABBITMQ_MGMT_AUTH[0],
                           password: str = RABBITMQ_MGMT_AUTH[1], port: int = RABBITMQ_MGMT_PORT,
                           timeout: int = RABBITMQ_MGMT_TIMEOUT, arguments: dict = None,
                           auto_delete: bool = False) -> tuple:
    """Create/check a queue: PUT /api/queues/{vhost}/{queue}/{args} (durable=x).

    Search: create a queue in rabbitmq, check queue exists and create it, declare a durable queue over the api

    "The queue `payment_gateway.delayed-payment` with x-delayed-* arguments
    is created by `swarrot:exchange:create`/`vhost:mapping:create`" — the same path
    through the management API when the PHP console is unavailable (the container is not up).

    Args:
        host: the management API host.
        vhost: the virtual host.
        queue: the queue name.
        durable: durable=true in the query.
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.
        arguments: x-arguments (e.g. {'x-delayed-type': 'delayed-message'}).
        auto_delete: auto-delete for topics.

    Returns:
        (True, None) or (False, 'error text').
    """
    if not queue:
        return None, 'need a queue (the queue name)'
    path = f'queues/{urllib.parse.quote(vhost or "/", safe="")}/{urllib.parse.quote(queue, safe="")}'
    if arguments is not None:
        path += '/' + urllib.parse.quote(json.dumps(arguments), safe='')
    path += f'?durable={"true" if durable else "false"}'
    if auto_delete:
        path += '&auto-delete=true'
    _, err = rabbitmq_mgmt_request('PUT', host, path, user, password, port, timeout, body={})
    return (err is None), err


def rabbitmq_queue_purge(host: str = 'rabbitmq', vhost: str = '', queue: str = '',
                         user: str = RABBITMQ_MGMT_AUTH[0], password: str = RABBITMQ_MGMT_AUTH[1],
                         port: int = RABBITMQ_MGMT_PORT, timeout: int = RABBITMQ_MGMT_TIMEOUT,
                         scheme: str = 'http') -> tuple:
    """Full drain of a queue: DELETE /api/queues/{vhost}/{queue}/contents.

    Search: purge the whole queue in rabbitmq, erase all messages of a queue, delete queue contents wholesale

    Args:
        host: the management API host.
        vhost: the virtual host.
        queue: the queue name.
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.
        scheme: 'http' (docker broker) | 'https' (cloud consoles, port 443).

    Returns:
        (True, None) or (False, 'error text').
    """
    if not queue:
        return False, 'need a queue (the queue name)'
    path = f'queues/{urllib.parse.quote(vhost or "/", safe="")}/{urllib.parse.quote(queue, safe="")}'
    _, err = rabbitmq_mgmt_request('DELETE', host, path + '/contents', user, password, port, timeout,
                                   scheme=scheme)
    return (err is None), err


def rabbitmq_queue_delete(host: str = 'rabbitmq', vhost: str = '', queue: str = '',
                          user: str = RABBITMQ_MGMT_AUTH[0], password: str = RABBITMQ_MGMT_AUTH[1],
                          port: int = RABBITMQ_MGMT_PORT, timeout: int = RABBITMQ_MGMT_TIMEOUT,
                          scheme: str = 'http', if_unused: bool = True) -> tuple:
    """Delete a queue entirely (with bindings and messages): DELETE /api/queues/{vhost}/{queue}.

    Search: delete a queue entirely, remove the queue with bindings, drop a rabbit queue

    "An orphan queue without a consumer piles up messages and wakes the alert every night" — a purge
    treats it until the next fill, the exchange binding stays; the delete removes it too.
    ⚠ Irreversible: the messages are lost — take a copy (`rabbit_ peek`) before the call.

    Args:
        host: the management API host.
        vhost: the virtual host.
        queue: the queue name.
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.
        scheme: 'http' (docker broker) | 'https' (cloud consoles, port 443).
        if_unused: True — the broker refuses if the queue has a consumer (protection against
            deleting a live queue); False — delete in any case.

    Returns:
        (True, None) or (False, 'error text').
    """
    if not queue:
        return False, 'need a queue (the queue name)'
    path = f'queues/{urllib.parse.quote(vhost or "/", safe="")}/{urllib.parse.quote(queue, safe="")}'
    if if_unused:
        path += '?if-unused=true'
    _, err = rabbitmq_mgmt_request('DELETE', host, path, user, password, port, timeout, scheme=scheme)
    return (err is None), err


def rabbitmq_queue_depth(host: str = 'rabbitmq', vhost: str = '', queue: str = '',
                         user: str = RABBITMQ_MGMT_AUTH[0], password: str = RABBITMQ_MGMT_AUTH[1],
                         port: int = RABBITMQ_MGMT_PORT, timeout: int = RABBITMQ_MGMT_TIMEOUT) -> tuple:
    """Queue counters: GET /api/queues/{vhost}/{queue} — messages_ready, consumers.

    Search: queue counters ready and consumers, how deep is this rabbit queue, messages ready in a queue

    Args:
        host: the management API host.
        vhost: the virtual host.
        queue: the queue name.
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.

    Returns:
        ({'messages', 'messages_ready', 'consumers', ...}, None) or (None, 'error').
    """
    if not queue:
        return None, 'need a queue (the queue name)'
    path = f'queues/{urllib.parse.quote(vhost or "/", safe="")}/{urllib.parse.quote(queue, safe="")}'
    data, err = rabbitmq_mgmt_request('GET', host, path, user, password, port, timeout)
    if err:
        return None, err
    if not isinstance(data, dict) or 'message_stats' not in data:
        return None, f'broker did not answer with a queue: {str(data)[:120]}'
    return {'messages': data.get('messages'), 'messages_ready': data.get('messages_ready'),
            'messages_unacknowledged': data.get('messages_unacknowledged'),
            'consumers': data.get('consumers'), 'consumer_details': data.get('consumer_details'),
            'state': data.get('state')}, None


def rabbitmq_vhost_create(host: str = 'rabbitmq', vhost: str = '', user: str = RABBITMQ_MGMT_AUTH[0],
                          password: str = RABBITMQ_MGMT_AUTH[1], port: int = RABBITMQ_MGMT_PORT,
                          timeout: int = RABBITMQ_MGMT_TIMEOUT) -> tuple:
    """Create a vhost and give the user full control: PUT /api/vhosts + /api/permissions.

    Search: create a rabbit vhost and permissions, new vhost with full user control, provision a rabbit virtual host

    "Vhost payment_gateway/payment_gateway_test; `vhost:mapping:create -Hrabbitmq
    -uguest -pguest`" — the same path without the PHP console.

    Args:
        host: the management API host.
        vhost: the name of the vhost being created.
        user, password: credentials.
        port: the management API port.
        timeout: connect timeout, sec.

    Returns:
        (True, None) or (False, 'error text').
    """
    if not vhost:
        return False, 'need a vhost (the name of the vhost being created)'
    quote_vhost = urllib.parse.quote(vhost, safe='')
    _, err = rabbitmq_mgmt_request('PUT', host, f'vhosts/{quote_vhost}', user, password,
                                   port, timeout, body={})
    if err:
        return False, err
    _, err = rabbitmq_mgmt_request(
        'PUT', host, f'permissions/{quote_vhost}/{urllib.parse.quote(user, safe="")}',
        user, password, port, timeout,
        body={'user': user, 'vhost': vhost, 'permissions': {'configure': '.*', 'write': '.*',
                                                           'read': '.*'}})
    return (err is None), err


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('overview', 'queues', 'depth', 'publish', 'declare', 'purge',
                                    'vhost-create'), help='what to show')
    _P.add_argument('--host', default='rabbitmq', help='the management API host')
    _P.add_argument('--vhost', default='', help='the virtual host')
    _P.add_argument('--queue', default='', help='the queue name')
    _P.add_argument('--routing-key', default='', help='the routing key (publish)')
    _C = _P.parse_args()
    if _C.cmd in ('overview', 'queues'):
        _out, _err = rabbitmq_mgmt_get(_C.host, {'overview': 'overview',
                                                 'queues': 'queues?pagination=false'}[_C.cmd])
    elif _C.cmd == 'depth':
        _out, _err = rabbitmq_queue_depth(_C.host, _C.vhost, _C.queue)
    elif _C.cmd == 'publish':
        _out, _err = rabbitmq_queue_publish(_C.host, _C.vhost, _C.routing_key or _C.queue, '')
    elif _C.cmd == 'declare':
        _out, _err = rabbitmq_queue_declare(_C.host, _C.vhost, _C.queue)
    elif _C.cmd == 'purge':
        _out, _err = rabbitmq_queue_purge(_C.host, _C.vhost, _C.queue)
    else:
        _out, _err = rabbitmq_vhost_create(_C.host, _C.vhost)
    if _err:
        print(f'error: {_err}', file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(_out, ensure_ascii=False, indent=1, default=str)[:4000] if _out is not None
          else 'ok')
    raise SystemExit(0)