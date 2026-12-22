"""A batch that does not love the limit: run everything and not catch a ban midway.

Search: run a batch without hitting rate limits, retry with checkpoint resume, throttle a loop over items, back off on 429
Documentation: function_pace

Hand a seemingly unlimited API a hundred items — every time the same story:
on the thirtieth a 429, the process dies or silently passes half, the rest
is recovered from the logs. Here — a runner: calls the function on each
item, recognizes the rate-limit both in the answer and in the exception, waits out
Retry-After or exponentially, and writes the progress into a checkpoint — and after
any break it continues from the same item, not from the start. What exactly to
pay with the items (fetch, browser, post) — the caller decides.

## What is here

* `function_pace_run` — the batch: a pause + jitter between items, waiting out
  a 429 on the same item, a checkpoint (json with a counter) and resuming;
* `function_pace_rate` — recognize a rate-limit: a dict with the code 429/`RATE_LIMITED`
  or an exception with a status/text; returns (yes/no, retry_after).

⚠ A runner with retry is not an alibi: a 429 often means «you are too pushy», not
«wait a few seconds»; overdoing `every` downwards — a polite way to get
an account ban.
⚠ `fn` must be idempotent or stoic to a repeat: the retry sends the same
item again, and before that only the tail of the request may have landed (created — 429 —
created again).
"""
import json
import os
import random
import time

FUNCTION_PACE_MARKS = ('429', 'rate limit', 'rate_limit', 'ratelimited',
                       'too many', 'лимит')


def function_pace_rate(result=None, exc=None) -> tuple:
    """A rate-limit in the answer or the exception: yes/no and how long to wait.

    Search: is this answer a rate limit, detect 429 in a result or exception, retry after seconds from a response

    Args:
        result: what the function returned (a dict with a code/error — the usual form
            of the Clacoto tools);
        exc: the exception, if it happened instead of an answer.

    Returns:
        (bool, retry_after|None) — the seconds to wait, if the API named them itself.
    """
    def hit(text):
        low = str(text).lower()
        return any(m in low for m in FUNCTION_PACE_MARKS)

    if exc is not None:
        status = getattr(exc, 'status_code', None) or getattr(exc, 'status', None)
        headers = getattr(exc, 'response', None)
        after = None
        if headers is not None:
            after = (getattr(headers, 'headers', {}) or {}).get('Retry-After')
        try:
            wait = float(after) if after else None
        except ValueError:  # HTTP-date (RFC 7231) is legal: we do not know the seconds, the exponent decides
            wait = None
        return (str(status) == '429' or hit(exc)), wait
    if isinstance(result, dict):
        for key in ('code', 'status', 'status_code'):
            if str(result.get(key, '')) == '429':
                return True, result.get('retry_after')
        err = f"{result.get('error', '')} {result.get('code', '')} {result.get('message', '')}"
        if (result.get('ok') is False or result.get('success') is False) and hit(err):
            return True, result.get('retry_after')
    return False, None


def function_pace_run(items, fn, *, every: float = 2.0, jitter: float = 0.4,
                      retry_base: float = 60.0, retry_cap: float = 1800.0,
                      retries: int = 8, checkpoint: str = '',
                      rate_when=None) -> dict:
    """Run fn over the items, waiting out the rate-limit and saving the progress.

    Search: run a function over items with pauses, batch runner resuming from a checkpoint, exponential backoff over a list

    Args:
        items: the items (strings, dicts — whatever fn understands).
        fn: the callable `fn(item)`; the answer and the exception are classified
            by `rate_when` (by default `function_pace_rate`).
        every: seconds between items (not downwards for speed!).
        jitter: a plus-minus random addition to the pause and to the waits.
        retry_base: the first pause after a rate-limit, seconds.
        retry_cap: the ceiling of the exponent.
        retries: attempts of one item, after — the item is marked failed.
        checkpoint: the path to a json {'done': N}; present — continue from N, absent —
            from zero; written after every item.
        rate_when: a custom classification `(result, exc) -> (bool, wait)`.

    Returns:
        {'ok', 'done': how many are counted done in total (including the resume),
         'resumed': from which index we started,
         'rows': [{'index', 'item', 'tries', 'result'|'error'}] — only for
         this run.
    """
    rate_when = rate_when or function_pace_rate
    start = 0
    if checkpoint and os.path.exists(checkpoint):
        try:
            start = int(json.load(open(checkpoint)).get('done', 0))
        except (ValueError, OSError):
            start = 0
    rows = []
    done = start

    def save(n):
        if checkpoint:
            try:
                json.dump({'done': n}, open(checkpoint, 'w'))
            except OSError:
                pass

    for i in range(start, len(items)):
        tries, result = 0, None
        while True:
            tries += 1
            exc = None
            try:
                result = fn(items[i])
            except Exception as raised:  # contract: the rate-limit is recognized, the rest — into the row
                exc, result = raised, None  # the previous attempt's result has nothing to do with the current one
            limited, wait = rate_when(result, exc)
            if not limited:
                break
            if tries > retries:
                result, exc = {'ok': False, 'error': f'rate-limit after {retries} waits'}, None
                break
            pause = min(retry_base * 2 ** (tries - 1), retry_cap)
            if wait:
                pause = max(float(wait), 5.0)
            time.sleep(pause + random.uniform(0, jitter))
        row = {'index': i, 'item': items[i], 'tries': tries}
        if exc is not None:  # a non-limit exception: by contract it is in the row as an error
            row['error'] = f'{type(exc).__name__}: {exc}'
        elif isinstance(result, dict) and result.get('ok') is False and 'error' in result:
            row['error'] = result['error'] if len(result) == 1 else result
        else:
            row['result'] = result
        rows.append(row)
        done = i + 1
        save(done)
        if i < len(items) - 1:
            time.sleep(every + random.uniform(0, jitter))
    return {'ok': all('result' in r for r in rows), 'done': done,
            'resumed': start, 'rows': rows}


if __name__ == '__main__':
    import argparse
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0] + ' — a demo on fetch')
    _P.add_argument('urls', nargs='*', help='the URLs; each is fetched by GET with waiting out 429')
    _P.add_argument('--every', type=float, default=2.0)
    _P.add_argument('--checkpoint', default='', help='a json with the progress counter')
    _a = _P.parse_args()
    import httpx

    def _fetch(u):
        r = httpx.get(u, follow_redirects=True, timeout=15)
        return {'ok': r.status_code < 400, 'code': r.status_code,
                'retry_after': (r.headers.get('Retry-After') or None)}

    got = function_pace_run(_a.urls, _fetch, every=_a.every, checkpoint=_a.checkpoint)
    for row in got['rows']:
        print(f"{row['index']}\t{row['item']}\ttries={row['tries']}"
              f"\t{row.get('result', row.get('error'))}")