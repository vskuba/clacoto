"""One heartbeat config step: assemble the request, send it, read the answer.

Search: one heartbeat config step, assemble send and read one beat, step executor of the heartbeat engine
Documentation: http_heartbeat

Separate from `http_heartbeat.py`, because the responsibility is different: there —
what "the session is alive" means, here — how to talk per the config's description. A
step is described by a dictionary:

    {"path": "/services/beat", "method": "POST", "body": "mode=online",
     "headers": {...}, "no_redirect": true, "base": "https://chat.site.example",
     "auth_field": "auth" | "ok_mark": "//OK"}

Only `path` is required; the rest — defaults and signs of a live login. A step's `base`
is a host other than the root one: on some sites the chat server lives on its own
subdomain, and presence is counted exactly there.

## Marks in the address and the body

`path` and `body` may carry a `{mark}` — the engine substitutes it by the session:

  `{cookie:NAME}` — the value of cookie `NAME`;
  `{NAME}`        — a value from the caller's `values`, by which it tells its sessions
                    apart (the account's number on the site, a login — the engine does
                    not interpret them).

Marks are needed where the site expects the user in the address, not in the cookies.
A mark that has nothing to substitute with, the engine **does not turn into a request
with curly braces inside**: the site would read them as a broken address and answer in
silence, and hunting such trouble down by an empty `False` costs more than an explicit
refusal.
"""

import httpx
import re

# `{mark}`: the name — latin, digits, `_`, `.`; the `cookie:` prefix — cookie parsing.
HTTP_HEARTBEAT_TOKEN = re.compile(r'\{([A-Za-z0-9_.]+(?::[A-Za-z0-9_.]+)?)\}')


async def http_heartbeat_step_call(client: httpx.AsyncClient, config: dict, step,
                                   cookies: dict, values: dict = None):
    """A config step: assemble the address, send, return the answer. `None` — no step.

    Search: call one heartbeat step, build the url send and answer, execute a config step

    ⚠ **Cookies and headers go as request parameters, not as client state.** The client
    is shared across all sessions (see `http_heartbeat.py`), and writing into it would
    mean a neighbouring session leaving under someone else's login.

    We do not swallow the error: deciding what to do with an unavailable site is the
    caller's business. To the beat it costs one skipped cycle, to a check — an `error`
    verdict, and these two decisions must not be mixed here.
    """
    if not step:
        return None

    # A host per step: a site has one root, and the chat server of presence lives on a subdomain.
    base = str(step.get('base') or (config or {}).get('base') or '').rstrip('/')
    url = base + '/' + _fill(str(step.get('path') or ''), cookies, values).lstrip('/')
    headers = {**((config or {}).get('headers') or {}), **(step.get('headers') or {})}
    body = (_fill(str(step['body']), cookies, values) if step.get('body') is not None
            else None)

    # The method is derived from the body: there is something to send — `POST`. This way
    # the config is a line shorter in the most common case, and saying it explicitly is
    # always possible.
    method = str(step.get('method')
                 or ('GET' if step.get('body') is None else 'POST')).upper()

    # ⚠ **`no_redirect` is the only way to tell a guest apart on many sites.**
    # A site does not answer a kicked-out session with `401`, but silently leads it to the
    # login form, and a client following redirects gets the same `200` as a live session.
    # With this key a guest gives `302`, and a logged-in one — `200`, and the difference is
    # visible right away.
    kwargs = {'cookies': cookies, 'headers': headers}
    if step.get('no_redirect'):
        kwargs['follow_redirects'] = False

    if method == 'GET':
        return await client.get(url, **kwargs)

    return await client.request(method, url, content=body, **kwargs)


def http_heartbeat_step_ok(step: dict, response) -> bool:
    """Whether the site acknowledged the login in this answer.

    Search: did the site acknowledge the beat, login alive in this answer, heartbeat step verdict

    Three signs, because there are three kinds of answers:

      `auth_field` — a field in the JSON: the site says straight who came;
      `ok_mark`    — a mark in the text, when the answer is not JSON at all;
      neither — "it answered, so it is alive": fits where a site refuses a guest by code.

    ⚠ The default fits only together with `no_redirect`. Without it a site leading a
    guest to the login form answers `200` to them too — and looks alive always. That is
    exactly why `2xx` counts as fit, not "under 400": a redirect is `3xx`, and counting it
    would mean accepting "go authorize yourself" as "you are authorized".
    """
    if response is None:
        return False

    field = str((step or {}).get('auth_field') or '')
    if field:
        return bool(http_heartbeat_step_json(response).get(field))

    mark = str((step or {}).get('ok_mark') or '')
    if mark:
        return mark in (response.text or '')

    return 200 <= response.status_code < 300


def http_heartbeat_step_json(response) -> dict:
    """The answer's body as a dictionary. Not JSON or not an object — an empty dictionary.

    Search: body as a dict or empty, parse the heartbeat answer json, safe body parse of a step

    Empty, not `None`: the caller then has one parse for all cases, and `.get()` does not
    have to be wrapped in a check.
    """
    if response is None:
        return {}

    try:
        data = response.json()
    except Exception:
        return {}

    return data if isinstance(data, dict) else {}


# ── Private ──────────────────────────────────────────────────────────────────

def _fill(text: str, cookies: dict, values: dict) -> str:
    """Substitute the `{marks}` from cookies and from the caller's values.

    An unfulfilled mark — a refusal in words, not a request with `{...}` inside the
    address: the site would read them as a broken path and answer in silence, and hunting
    such trouble down by an empty `False` costs more than an explicit string.
    """
    if not text or '{' not in text:
        return text

    def one(match):
        token = match.group(1)
        cookie = token.startswith('cookie:')
        name = token.split(':', 1)[1] if cookie else token
        found = (cookies or {}) if cookie else (values or {})
        if name in found:
            return str(found[name])

        raise ValueError(f'the heartbeat step has nothing to substitute the mark {{{token}}} with')

    return HTTP_HEARTBEAT_TOKEN.sub(one, text)
