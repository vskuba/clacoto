"""The panel's state at a point: an API handle → a field of the answer, without curl and json-parsing.

Search: ask the running panel one api field, panel answer field without curl, state of the app at a point
Documentation: web_state

Between "what is in the DOM" (`web_drive_page`) and "what is in the database" (`state_watch`)
— the middle: "what the handle answers". Earlier this was each time a one-liner
`curl -s -b /tmp/cj … | python3 -c "json.load…"` with a jar file of cookies, a quarrel about
the `result` and a field by path — four identical pieces for every question. Here is the
point: the address, the fields, the account from `.env` — the value outward.

The answer of this skeleton's panels is always an envelope `{'result': …}` — the envelope is
taken off silently, the person asks about the contents.
"""
import httpx


def web_state(url, *, params=None, method='GET', json_body=None,
              login=None, login_url='/auth/login', field='') -> object:
    """Ask a live panel and return a field of the answer (from under the `result` envelope).

    Search: field of the panel api answer, ask the live panel under the result envelope, current value from the panel endpoint

    Args:
        url: the full address of the handle (usually `http://localhost:<port>/api/...`).
        params: query parameters (`{'persona': 'vera'}`).
        method: 'GET' | 'POST' | 'PUT' | 'DELETE'.
        json_body: the JSON body for writing handles.
        login: {'username','password'} or None — then `ADMIN_USERNAME`/
            `ADMIN_PASSWORD` from `.env`; False — the handle without a login.
        login_url: the address of the panel's login handle.
        field: a dotted path inside the answer (`'plan.params.steps'`; numbers are
            list indices, `'*'` — walk the whole list); empty — everything.

    Returns:
        with `field` — the fragment of `result` cut along the path; without it — the whole
        `result` (or the whole answer, if there is no envelope).

    Raises:
        RuntimeError: the login did not pass or the handle answered not 2xx — in words, how
            it answered.
        KeyError: the field along the `field` path is not in the answer — with the segment's name.
    """
    if login is None:
        from clacoto_tools.config_.config_ import config_get
        login = {'username': config_get('ADMIN_USERNAME', ''),
                 'password': config_get('ADMIN_PASSWORD', '')}
    with httpx.Client(follow_redirects=True, timeout=30.0) as client:
        if login:
            r = client.post(_origin(url) + login_url,
                            headers={'Content-Type': 'application/json'},
                            content=_json(login))
            if r.status_code >= 400:
                raise RuntimeError(f'login did not go through: {r.status_code} {r.text}')
        r = client.request(method, url, params=params, content=_json(json_body)
                           if json_body is not None else None,
                           headers={'Content-Type': 'application/json'}
                           if json_body is not None else None)
        if r.status_code >= 400:
            raise RuntimeError(f'{method} {url} answered {r.status_code}: '
                              f'{r.text[:300]}')
        body = r.json()
    got = body.get('result', body) if isinstance(body, dict) else body
    return _cut(got, field.split('.')) if field else got


def _cut(v, segs: list):
    """Cuts a field out of a value along segments: a dict key, a number is a list index,
    '*' — walk the whole list; an error — in words about the path."""
    if not segs:
        return v
    s, rest = segs[0], segs[1:]
    if s == '*':
        return [_cut(x, rest) for x in v]
    if isinstance(v, list):
        try:
            nxt = v[int(s)]
        except IndexError:
            raise KeyError(f'the answer has no index {s!r}') from None
    elif isinstance(v, dict):
        if s not in v:
            raise KeyError(f'the answer has no field {s!r}')
        nxt = v[s]
    else:
        raise KeyError(f'the path stops at {s!r} (not an object there)')
    return _cut(nxt, rest)


def _json(value) -> bytes:
    import json
    return json.dumps(value, ensure_ascii=False).encode()


def _origin(url: str) -> str:
    from urllib.parse import urlsplit
    p = urlsplit(url)
    return f'{p.scheme}://{p.netloc}'


if __name__ == '__main__':
    import argparse
    import json as json_
    ap = argparse.ArgumentParser(
        description='Ask a live panel and return a field of the answer from under the '
                    'result envelope (the account — from the project .env).')
    ap.add_argument('url', help='the full address of the handle')
    ap.add_argument('--params', action='append', default=[],
                    metavar='NAME=value', help='a query parameter, repeat')
    ap.add_argument('--method', default='GET')
    ap.add_argument('--body', default='', help='the JSON body for writing handles')
    ap.add_argument('--field', default='',
                    help='a dotted path inside the answer, e.g. plan.params.steps')
    ns = ap.parse_args()
    if ns.body:
        try:
            body = json_.loads(ns.body)
        except ValueError as err:
            ap.error(f'--body is not valid JSON: {err}')
    else:
        body = None
    print(json_.dumps(web_state(
        ns.url, params=dict(p.split('=', 1) for p in ns.params) or None,
        method=ns.method, json_body=body, field=ns.field),
        ensure_ascii=False))
