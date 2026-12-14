import queue

from typing import Dict

_queues_cache: Dict[str, queue.Queue] = {}


def queue_init(queues: list[str]):
    """Create queues by a list of names — at application start, all at once.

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
    """Queue by name — created on first ask, `queue_init` is not required."""
    if name not in _queues_cache:
        _queues_cache[name] = queue.Queue()

    return _queues_cache[name]


def queue_get_all() -> dict[str, queue.Queue]:
    """The whole queue registry "name → queue" — for iteration and diagnostics.

    ⚠ **The dict itself** is returned, not a copy: editing the result changes the registry.
    """
    return _queues_cache
