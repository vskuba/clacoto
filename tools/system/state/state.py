"""Process state: a dict that survives calls but not a restart.

Not storage and not a setting: it lives in the memory of a single process, is
invisible from the outside and not guaranteed after a restart. For persistent
round state see `setting_/setting_state.py`; here only what may legitimately
live as long as the process does.
"""
from typing import Dict, Any

state: Dict[str, Any] = {}


def state_get(key: str, default: Any | None = None) -> Any | None:
    """Value by key from the process state; missing key returns default."""
    return state.get(key, default)


def state_set(key: str, value):
    """Stores a value by key in the state object."""
    state[key] = value
