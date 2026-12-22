"""Named in-process queues: a registry of `queue.Queue` by name, made once or on demand.

Search: create in-process queues by names, queue registry at application start, named queue created on demand
Documentation: async_background

`queue_init` creates a batch at startup, `queue_get` creates a queue on first ask,
`queue_get_all` returns the live registry itself. These are threads-and-tasks queues of
one process, not a broker: a neighbouring container sees none of it.
"""
import queue

from typing import Dict

_queues_cache: Dict[str, queue.Queue] = {}


def queue_init(queues: list[str]):
    """Create queues by a list of names — at application start, all at once.

    Search: create in-process queues by names, queue registry at application start, several named queues at once

    Args:
        queues: queue names; existing ones are not recreated.

    Returns:
        The whole registry "name → queue", including previously created ones.

    ⚠ The registry lives in a module variable — one per process, and its queues outlive
    the call. These are in-process `queue.Queue`s, not a broker: a neighbouring
    container will not see them (for that — `redis_queue`).
    """
    for name in queues:
        if name not in _queues_cache:
            _queues_cache[name] = queue.Queue()

    return _queues_cache


def queue_get(name: str) -> queue.Queue:
    """Queue by name — created on first ask, `queue_init` is not required.

    Search: get a named queue created on demand, queue by name without init, fetch a process queue by its name
    """
    if name not in _queues_cache:
        _queues_cache[name] = queue.Queue()

    return _queues_cache[name]


def queue_get_all() -> dict[str, queue.Queue]:
    """The whole queue registry "name → queue" — for iteration and diagnostics.

    Search: all queues of the process, iterate the queue registry, queue names for diagnostics

    ⚠ **The dict itself** is returned, not a copy: editing the result changes the registry.
    """
    return _queues_cache
