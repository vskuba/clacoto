"""The Redis connection of a project, opened at call time.

Search: redis connection from project settings, lazy redis client, get redis connection.
Documentation: redis_queue
"""
import os

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# redis (~30 MB RSS) at call time, not at import: every pytest worker collects every test
# file, and a top-level import would land in all of them. The public name stays.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Redis': ('redis', 'Redis'),
})

_conn = None


def redis_conn_get():
    """Connect to Redis — one client per process, address from `REDIS_URL`.

    Search: connect to redis once per process, redis client from the url, shared redis connection

    Returns:
        Redis: the client created at the first call.

    ⚠ The client is created **without** `decode_responses`, so `get` returns `bytes`.
    Strings from it are read only through `redis_text`: `str()` on bytes gives the
    Python representation `b'…'`, and the eyes do not catch it.

    ⚠ The client lies in a module variable. A long-form import
    (`clacoto_tools.redis_.redis_`) loads the module a second time — and there will be two clients.
    """
    global _conn
    _lazy('Redis')
    if _conn is None:
        redis_url = os.getenv("REDIS_URL", "redis://redis:6379")
        _conn = Redis.from_url(redis_url)
    return _conn


def redis_text(value, default: str = '') -> str:
    """A string from Redis. ⚠ **It gives bytes, not a string.**

    Search: decode the value from redis, redis returned bytes not a string, string from redis with a default

    Args:
        value: what `get` returned.
        default: what to replace emptiness with.

    Returns:
        str: the value as a string. `None` and emptiness — `default`.

    ⚠⚠ **Why it was needed, and the price of the error.** The client is created without
    `decode_responses`, that is `get` returns `bytes`. An ordinary `str(raw)` on
    bytes gives the **Python representation**: `b'eyJhbGci…'` — together with the letter
    `b` and the quotes. The string looks almost right, and the eyes do not catch it.

    In ExampleAi the token cache to the site's API was spoiled this way: the token was
    put in correctly, but read as `b'eyJ…'`, the site answered `401 IDX12709: CanReadToken()
    returned false` — and the panel **logged in again on every request** instead of one
    login for 12 hours. The site took it for password brute-forcing and blocked our address
    for a week. The cause was searched in passwords and in circles, but it was in one reading line.

    ⚠ The suite did not catch this and could not: the fake Redis in tests gives
    `str`, as a fake should. Hence the rule: **read strings from Redis
    only through this function** — then both the fake and the live client give one.
    """
    if value is None:
        return default

    if isinstance(value, bytes):
        value = value.decode('utf-8', 'replace')

    return str(value) or default
