"""Process state: a dict that survives calls but not a restart.

Search: in-process state dict, value that survives calls not restarts, scratch state of a single process
Documentation: state_watch

Not storage and not a setting: it lives in the memory of a single process, is
invisible from the outside and not guaranteed after a restart. For persistent
round state see `setting_/setting_state.py`; here only what may legitimately
live as long as the process does.
"""
from typing import Dict, Any

state: Dict[str, Any] = {}


def state_get(key: str, default: Any | None = None) -> Any | None:
    """Value by key from the process state; missing key returns default.

    Search: read a value from the process state, in-memory state by key with a default, scratch value that lives until restart
    """
    return state.get(key, default)


def state_set(key: str, value):
    """Stores a value by key in the state object.

    Search: remember a value in the process state, store something until the restart, write a key into the in-memory dict
    """
    state[key] = value
