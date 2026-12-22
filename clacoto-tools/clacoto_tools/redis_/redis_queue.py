"""RQ task queues in Redis: create them by name at app start, get one on demand.

Search: rq task queue init get, redis queue by name, python-rq queue cache
Documentation: redis_queue

The `rq` stack stays out of module import — Queue answers as an attribute and is ensured
inside the functions that build a queue, so collecting this module's tests loads no heavy
library into every worker.
"""
from __future__ import annotations

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# rq (~33 MB RSS, redis behind it) at call time, not at import: every pytest worker
# collects every test file, and a top-level import would land in all of them.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Queue': ('rq', 'Queue'),
})

from clacoto_tools.redis_.redis_ import redis_conn_get

_redis_queues_cache = {}


def redis_queue_init(queues: list[str]):
    """Create RQ task queues by a list of names — at the app start, all at once.

    Search: create rq task queues by names, worker queues at application start, python-rq queues in redis

    Args:
        queues: queue names; existing ones are not recreated.

    Returns:
        The whole "name → queue" cache of this process.

    ⚠ The cache is local to the process, while the queues themselves live in Redis: a worker
    in a neighbouring container sees them without this call. Only wrapper objects are created here.
    """
    _lazy('Queue')
    conn = redis_conn_get()

    # Cache the queue objects inside the process
    for name in queues:
        if name not in _redis_queues_cache:
            _redis_queues_cache[name] = Queue(name, connection=conn)

    return _redis_queues_cache


def redis_queue_get(name: str) -> Queue:
    """
    Returns the queue object. If the queue is not in the cache, initializes it.

    Search: get an rq queue by name created on demand, task queue by its name, rq queue object for pushing jobs

    """
    _lazy('Queue')
    if name not in _redis_queues_cache:
        # If someone forgot to call queue_init, or it is another process
        conn = redis_conn_get()
        _redis_queues_cache[name] = Queue(name, connection=conn)

    return _redis_queues_cache[name]
