"""
Knobs of the local OpenAI-compatible server: env names and the wrapper binary.

The repository names no concrete machine — the settings live in the environment, and
their names follow the model prefix (`local/qwen-large` — `LOCAL_*`). Configs written
for older deployments carry names of another shape — a word of letters with digits,
`GXNN_LARGE_API_URL`: this module recognizes the **shape**, not any concrete word, and
keeps answering from such variables while the new-named ones are absent. So an old host
keeps working untouched, and a new one never learns what the old machine was called.

The same rule covers the wrapper binary in the terminal: the environment first, then a
name of the same machine shape in the bin directory of the agent config — whichever is
newer wins. A public repo thus finds a private helper without ever spelling its name.
"""
import os
import re
from pathlib import Path

# Environment name of the wrapper binary; an absolute path.
AI_LOCAL_BIN = 'AI_LOCAL_BIN'

# The old machine shape in env names and file names: letters, then digits (`XX9_LARGE_API_URL`).
AI_LOCAL_SHAPE = re.compile(r'\A[A-Za-z]+\d+(_|\Z)')


def ai_local_env(suffix: str, prefix: str = 'LOCAL') -> str:
    """
    Config of the local server by suffix: `ai_local_env('LARGE_API_URL')` -> `LOCAL_LARGE_API_URL`.

    Fallback — an env of the old machine shape with the same suffix (`XX9_LARGE_API_URL`):
    while the variable under the new name is unset, a working deployment keeps
    answering from its own config. Sorted key order — the answer is deterministic.
    """
    value = os.environ.get(f'{prefix.upper()}_{suffix}', '')
    if value:
        return value
    for key in sorted(os.environ):
        if key.upper().endswith(f'_{suffix}') and AI_LOCAL_SHAPE.match(key):
            return os.environ[key]
    return ''


def ai_local_bin() -> str:
    """
    Binary that talks to the local server: env first, then a machine-shaped wrapper in the bin dir.

    Empty — no binary: the caller raises with a pointer to `AI_LOCAL_BIN` rather
    than inventing a path. Newest mtime wins: after a rename the live wrapper is the
    one touched last.
    """
    env = os.environ.get(AI_LOCAL_BIN) or ai_local_env('BIN')
    if env:
        return os.path.expanduser(env)
    box = Path.home() / '.claude' / 'bin'
    hits = [path for path in box.glob('*')
            if path.is_file() and os.access(path, os.X_OK)
            and AI_LOCAL_SHAPE.match(path.name)] if box.is_dir() else []
    return str(max(hits, key=lambda path: path.stat().st_mtime)) if hits else ''
