"""A JSON endpoint's watchdog: the field's current value and a ready probe for the watch.

Search: watch a field of a json endpoint, cron probe for an api value, how the json field changed over time
Documentation: http_probe

`state_watch` guards a database column, `web_watch` — a page; when the observed object
is a foreign API instead (an intent's status, the number of incoming deals), the cycle
"poll the URL — extract the path — show was→became" was assembled anew in every project.
Here it is one: the value is extracted by a path dot (`status`, `data.intent.status`),
the probe is given as a string the watchdog can execute as is.
"""

import json
import urllib.error
import urllib.request

# A ceiling on one trip to a foreign API. The watchdog is called in a cycle, and a hung
# request stops not one call but the whole cycle.
HTTP_WATCH_TIMEOUT = 15


def http_watch(url: str, field: str | None = None,
               headers: dict | None = None,
               timeout: float = HTTP_WATCH_TIMEOUT) -> dict:
    """The JSON answer's field value right now + a ready probe line for the clock watchdog.

    Search: value of a json field right now plus a probe line, watch an api endpoint by field, current json answer field

    Args:
        url: the JSON endpoint being guarded.
        field: a path dot (`status`, `data.intent.status`); a list index — as a number
            (`items.0.state`); empty — the whole answer.
        headers: headers (for example `{'x-api-key': …}`).
        timeout: seconds per request.

    Returns:
        {'value_of': the value (None — there is no field), 'probe': a command line for
        the watchdog: `python -m http_.http_watch <url> --field path`}; on a refusal
        'error' in words is added, and `value_of` stays None.

    ⚠ A refusal is part of the answer, not an exception: the watchdog is called in a
    cycle, and a cycle fallen over with a traceback is cut short. The network, a timeout,
    non-JSON in the body and a missing field look the same — `value_of: None` plus 'error'.
    """
    req = urllib.request.Request(url, headers={'accept': 'application/json',
                                               **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {'value_of': None, 'probe': _probe(url, field),
                'error': f'HTTP {e.code}'}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {'value_of': None, 'probe': _probe(url, field),
                'error': f'cannot get through: {e}'}
    except ValueError as e:
        return {'value_of': None, 'probe': _probe(url, field),
                'error': f'the answer is not JSON: {e}'}
    value = _dig(body, field)
    out = {'value_of': value, 'probe': _probe(url, field)}
    if field and value is None:
        # a missing field is a refusal on par with the network and non-JSON (docstring),
        # otherwise the watchdog would not tell a vanished field from a live answer
        out['error'] = f'no field {field}'

    return out


# ─── Private ────────────────────────────────────────────────────────────────

def _dig(body, field: str | None):
    """The value by a path dot; an integer joint — a list index (`items.0.state`)."""
    value = body
    for part in (field.split('.') if field else []):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.lstrip('-').isdigit():
            index = int(part)
            if not -len(value) <= index < len(value):
                return None
            value = value[index]
        else:
            return None
    return value


def _probe(url: str, field: str | None) -> str:
    return (f'python -m http_.http_watch {url}'
            + (f' --field {field}' if field else '') + ' --format value')


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='a JSON endpoint field value right now'
                                             ' + a probe for the watchdog')
    ap.add_argument('url')
    ap.add_argument('--field', help='a path dot in the JSON')
    ap.add_argument('--header', action='append', default=[], metavar='KEY=value')
    ap.add_argument('--timeout', type=float, default=HTTP_WATCH_TIMEOUT)
    ap.add_argument('--expect', default=None,
                    help='wait for this value; return code 0 — matched, 1 — did not')
    ap.add_argument('--format', default='json', choices=['json', 'value'])
    ns = ap.parse_args()
    out = http_watch(ns.url, ns.field, dict(h.split('=', 1) for h in ns.header),
                     timeout=ns.timeout)
    # `--format json` prints the whole JSON (with 'probe' and 'error'), `value` —
    # the single value: earlier both branches printed the same thing, and the probe for
    # the watchdog had to be assembled by hand.
    print(json.dumps(out, ensure_ascii=False, default=str) if ns.format == 'json'
          else out['value_of'])
    if ns.expect is not None:
        raise SystemExit(0 if str(out['value_of']) == ns.expect else 1)
    raise SystemExit(1 if out.get('error') else 0)
