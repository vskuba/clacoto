"""
Knobs of the local OpenAI-compatible server: env names and the wrapper binary.

Search: knobs of the local llm server, env names of the local openai compatible service, which binary talks to the local model
Documentation: ai_provider

The repository names no concrete machine — the settings live in the environment under
the `LLM_*` prefix (the model service word stays `local`: `local/qwen-large`). Configs
written for older deployments carry names of another shape — a word of letters with digits,
`GXNN_LARGE_API_URL`: this module recognizes the **shape**, not any concrete word, and
keeps answering from such variables while the new-named ones are absent. So an old host
keeps working untouched, and a new one never learns what the old machine was called.

The same rule covers the wrapper binary in the terminal: the environment first, then a
name of the same machine shape in the bin directory of the agent config — whichever is
newer wins. A public repo thus finds a private helper without ever spelling its name.

Three layers feed the answer, the real environment winning over all: the project's
machine file `<project root>/.clacoto/.env` (`config_.config_local`), and the legacy
config files an older deployment keeps — `~/.claude/<machine>.env` whose stem is of the
same machine shape. So a host whose variables live only in such a file (not exported
into the process) still answers, with no private name spelled here.
"""
import os
import re
from pathlib import Path

from dotenv import dotenv_values

from clacoto_tools.config_.config_local import (config_local_default, config_local_get,
                                          config_local_values)

# Environment name of the wrapper binary; an absolute path.
LLM_LOCAL_BIN = 'LLM_LOCAL_BIN'

# The old machine shape in env names and file names: letters, then digits (`XX9_LARGE_API_URL`).
AI_LOCAL_SHAPE = re.compile(r'\A[A-Za-z]+\d+(_|\Z)')

# Where an older deployment keeps its machine config: `~/.claude/<machine>.env`.
AI_LOCAL_LEGACY_DIR = '~/.claude'
AI_LOCAL_LEGACY_SUFFIX = '.env'


def ai_local_legacy_values() -> dict:
    """Keys of the legacy machine-shaped config files (`~/.claude/xx9.env`), merged.

    Search: keys from the legacy claude env files, old machine config merged, legacy llm config values

    Only stems of the machine shape are read — a letters-and-digits word — so an
    unrelated `.env` next to them (a dashboard, say) is never pulled in. No concrete
    machine name appears here; the shape is the whole rule.
    """
    box = Path(os.path.expanduser(AI_LOCAL_LEGACY_DIR))
    out: dict = {}
    if not box.is_dir():
        return out
    for spot in sorted(box.glob(f'*{AI_LOCAL_LEGACY_SUFFIX}')):
        if AI_LOCAL_SHAPE.match(spot.stem):
            out.update({key.upper(): value for key, value in dotenv_values(str(spot)).items()
                        if value is not None})
    return out


def ai_local_config() -> dict:
    """The merged settings: legacy file < machine `.clacoto/.env` < real environment (real wins).

    Search: merged llm server settings, legacy file versus machine env versus process env, effective config of the local server
    """
    return {**ai_local_legacy_values(), **config_local_values(),
            **{key.upper(): value for key, value in os.environ.items()}}


def ai_local_env(suffix: str, prefix: str = 'LLM') -> str:
    """
    Config of the local server by suffix: `ai_local_env('LARGE_API_URL')` -> `LLM_LARGE_API_URL`.

    Search: config of the local server by suffix, llm large api url from env, read one local server setting

    Fallback — a setting of the old machine shape with the same suffix (`XX9_LARGE_API_URL`),
    from the environment, the machine file or a legacy config file: while the new name is
    unset, a working deployment keeps answering from its own config. Sorted key order —
    the answer is deterministic. A value equal to the registry's generic default
    (`config_.config_local`) reads as unset too — the machine file states defaults as text,
    and stating the default is not choosing it; with nothing set the generic default answers.
    """
    name = f'{prefix.upper()}_{suffix}'
    generic = config_local_default(name)
    values = ai_local_config()
    value = values.get(name, '')
    if value and value != generic:
        return value
    for key in sorted(values):
        if key.endswith(f'_{suffix}') and AI_LOCAL_SHAPE.match(key):
            return values[key]
    return generic


def ai_local_bin() -> str:
    """
    Binary that talks to the local server: env first, then a machine-shaped wrapper in the bin dir.

    Search: binary that talks to the local server, which llama wrapper is used, path to the local inference binary

    Empty — no binary: the caller raises with a pointer to `LLM_LOCAL_BIN` rather
    than inventing a path. Newest mtime wins: after a rename the live wrapper is the
    one touched last.
    """
    env = os.environ.get(LLM_LOCAL_BIN) or config_local_get(LLM_LOCAL_BIN) or ai_local_env('BIN')
    if env:
        return os.path.expanduser(env)
    box = Path.home() / '.claude' / 'bin'
    hits = [path for path in box.glob('*')
            if path.is_file() and os.access(path, os.X_OK)
            and AI_LOCAL_SHAPE.match(path.name)] if box.is_dir() else []
    return str(max(hits, key=lambda path: path.stat().st_mtime)) if hits else ''
