"""A REST call, errors swallowed: the authorization is guessed, the schema read out of the validation.

Search: foreign rest api call with guessed auth, api key header trial and validation errors, talk to an agent api without docs
Documentation: http_probe

Foreign agent-APIs meet you with a foreign key header (not everyone guesses `x-api-key`),
with 400s carrying zod-like `path[]/expected/received` from which a body skeleton could be
assembled, and with openapi on an unknown subfolder. Every time this is the same cycle:
poke with an empty body — read the error — repeat. Here the cycle became a function: the
call tries reasonable headers itself, and a validation error comes back as missing fields,
not as a raw body.
"""

import json as _json
import urllib.request, urllib.error

_HTTP_REST_SCHEMA_CANDIDATES = ('/api/openapi.json', '/openapi.json',
                                '/api/docs-json', '/swagger.json',
                                '/v1/openapi.json')
_HTTP_REST_AUTH_TRIES = ('x-api-key', 'Authorization: Bearer')
# host → the header by which the key was accepted; so as not to guess on every call
_http_rest_tried: dict = {}


def http_rest_call(url: str, method: str = 'GET', body=None, auth=None,
                   headers: dict | None = None) -> dict:
    """One call to a foreign REST: the key's header guessed, a validation error — via the 'missing' field.

    Search: call a foreign rest endpoint, guessed auth header and validation error read, one rest probe with the missing field

    Args:
        url: the handle's full address.
        method: GET/POST/PATCH.
        body: dict — will leave as JSON as a whole.
        auth: a key/token; the header will be picked (x-api-key, then Bearer) and remembered
            for the host.
        headers: extra headers as is.

    Returns:
        {'ok': True, 'status', 'body'} on success; {'ok': False, 'status',
        'message', 'missing': {path.to.field: expectation}} on a validation 400
        (zod-like issues are translated into a body skeleton).
    """
    h = {'content-type': 'application/json', 'accept': 'application/json'}
    h.update(headers or {})
    if '://' not in url:
        return {'ok': False, 'status': 0,
                'message': f'no scheme in the address {url!r}: expected https://host/...',
                'missing': {}}
    host = url.split('/')[2]
    order = [_http_rest_tried.get(host)] + [t for t in _HTTP_REST_AUTH_TRIES
                                           if t != _http_rest_tried.get(host)]
    last: dict = {}
    for hname in [o for o in order if o]:
        hh = dict(h)
        if auth:
            if hname.startswith('Authorization'):
                hh['Authorization'] = f'Bearer {auth}'
            else:
                hh[hname] = auth
        try:
            req = urllib.request.Request(url, data=_json.dumps(body).encode() if body is not None else None,
                                         headers=hh, method=method)
            with urllib.request.urlopen(req, timeout=20) as r:
                _http_rest_tried[host] = hname if auth else None
                return {'ok': True, 'status': r.status, 'body': _try(r.read())}
        except urllib.error.HTTPError as e:
            raw = e.read()[:64_000].decode(errors='replace')
            if e.code == 401:
                last = {'ok': False, 'status': 401,
                        'message': f'the key was not accepted by header {hname!r}: {str(_try(raw))[:120]}',
                        'missing': {}}
                continue                     # the header is the wrong one — try the next
            msg, miss = _shape(_try(raw))
            return {'ok': False, 'status': e.code, 'message': msg,
                    'missing': miss, 'raw': raw[:400]}
        except Exception as e:
            return {'ok': False, 'status': 0, 'message': str(e), 'missing': {}}
    return last or {'ok': False, 'status': 0, 'message': 'not a single header was tried through',
                    'missing': {}}


def http_rest_schema(url: str) -> dict:
    """An API schema: openapi found or the candidates probed + a list of handles.

    Search: find the openapi schema of an api, api endpoints and handles list, what does this api accept

    Returns:
        {'found': '/api/openapi.json' or None, 'routes': ['GET /api/…', …]}.
    """
    root = url.split('/')[0] + '//' + url.split('/')[2] if '://' in url else url
    out = {'found': None, 'routes': []}
    for c in _HTTP_REST_SCHEMA_CANDIDATES:
        r = http_rest_call(root + c)
        if r['ok'] and isinstance(r['body'], dict) and r['body'].get('paths'):
            out['found'] = root + c
            out['routes'] = [f'{m.upper()} {p}' for p, ms in r['body']['paths'].items()
                             for m in ms]
            return out
    return out


# ─── Private ────────────────────────────────────────────────────────────────

def _try(raw):
    try:
        return _json.loads(raw)
    except (ValueError, TypeError):
        return raw


def _shape(j):
    err = j.get('error', j) if isinstance(j, dict) else {}
    if isinstance(err, dict) and isinstance(err.get('issues'), list):
        return err.get('message', ''), {str(i.get('path')): i.get('expected')
                                        for i in err['issues']}
    return (err.get('message', '') if isinstance(err, dict) else str(j)[:200]), {}


if __name__ == '__main__':
    import argparse
    import os

    ap = argparse.ArgumentParser(
        description='Reconnaissance of a foreign REST: a call with a guessed key header '
                    'and a body schema from the validation error. The module is exactly '
                    'about manual probing — and one is to call it by hand.',
        epilog="call https://api/x --auth $KEY --body '{}' | schema https://api")
    ap.add_argument('command', choices=['call', 'schema'])
    ap.add_argument('url')
    ap.add_argument('--method', default='GET', help='GET/POST/PATCH (call)')
    ap.add_argument('--body', default='', help='the body as JSON (call)')
    ap.add_argument('--auth', default='',
                    help='a key; the header will be picked (x-api-key, then Bearer). '
                         '"$NAME" is taken from the environment — so the key does not show in ps')
    ap.add_argument('--header', action='append', default=[], metavar='KEY=value')
    ns = ap.parse_args()

    # The key from the environment, not from an argument: the process list is visible to the whole machine.
    auth = (os.environ.get(ns.auth[1:], '') if ns.auth.startswith('$') else ns.auth)
    try:
        if ns.command == 'schema':
            out = http_rest_schema(ns.url)
            print(_json.dumps(out, ensure_ascii=False, indent=1))
            raise SystemExit(0 if out['found'] else 1)
        out = http_rest_call(ns.url, ns.method,
                             _json.loads(ns.body) if ns.body else None,
                             auth=auth or None,
                             headers=dict(h.split('=', 1) for h in ns.header) or None)
    except ValueError as err:
        raise SystemExit(f'error: the body was not parsed as JSON: {err}')
    print(_json.dumps(out, ensure_ascii=False, indent=1, default=str))
    raise SystemExit(0 if out['ok'] else 1)
