"""The project's machine settings: one gitignored file `<project root>/.clacoto/.env`, the real environment on top.

`<project root>/.clacoto/.env` (KEY=VALUE, mode 0600) holds what is specific to this
machine and this project — the Chrome profile, the session wrapper, the local model's
addresses and key. It lies next to the layer's own folder `.clacoto/core/`, is excluded
from git (setup appends the line to the project's `.gitignore`) and may carry secrets:
a public repository never names any of its values. The layer checkout itself is a
project too, so a standalone clone keeps its settings at `<clone>/.clacoto/.env`.

This module is the one loader of that file for the whole layer: `config_local_get`
serves every reader (the project name of the journal, `ai_.ai_local`, the browser tab,
the session wrapper), and `config_.config_` merges the same dict into the environment
for generic `config_get` readers. Precedence everywhere: the real environment variable
first, this file second, the deprecated fallbacks last — the project's own
`.env`/`.env.local` (`CLACOTO_NAME` only, the app's file) and the legacy
`~/.claude/gx10.env` with `GX10_*` names, which `ai_.ai_local` reads by its own rule.

The file is created by `cct setup` (same under `init`) from `CONFIG_LOCAL_TEMPLATE`
when missing: empty values plus comments, mode 0600. An existing file is never touched.
Without the file every reader falls back to its own generic detection — the environment,
then a shape or a folder the machine already keeps — so an old deployment works untouched.
"""
import os
import stat
from pathlib import Path

from dotenv import dotenv_values

# Explicit path override; without it the file lies at `<project root>/.clacoto/.env`.
CONFIG_LOCAL_ENV = 'CLACOTO_LOCAL_ENV'
# Where the file sits inside the project: beside the layer folder `.clacoto/core/`.
CONFIG_LOCAL_DIR = '.clacoto'
CONFIG_LOCAL_FILE = '.env'
# The mode the file must keep: owner read/write, no access for anyone else.
CONFIG_LOCAL_MODE = 0o600

# The template `cct setup` writes when the file is missing: every key empty with a
# comment — an empty value is the same as unset, so a created file changes nothing.
CONFIG_LOCAL_TEMPLATE = '''# Clacoto machine settings for this project — kept out of git, mode 0600.
# Precedence: the real environment > this file > the app's .env/.env.local
# (CLACOTO_NAME only) > the legacy ~/.claude/gx10.env and GX10_* variables.
# Leave a value empty to keep the default; fill in only what differs on this machine.

# The project label for journals and tools; empty — the project folder name.
CLACOTO_NAME=

# The chrome profile folder the browser tabs open.
BROWSER_TAB_CHROME_PROFILE=

# The shell wrapper over `claude` for the session switch (docs/claude_session_switch.md).
CLAUDE_SESSION_WRAPPER=

# The local model binary — the wrapper over the server, an absolute path.
LLM_LOCAL_BIN=

# The served model name the local server knows.
LLM_MODEL=

# The address of the large local model, with the /v1 suffix.
# Per-role keys keep the role word: LLM_<SIZE>_API_URL, LLM_<SIZE>_API_KEY, LLM_<SIZE>_MODEL.
LLM_LARGE_API_URL=

# The vision server address, with the /v1 suffix (docs/vision_llm.md).
LLM_VISION_API_URL=

# The spare vision machine, asked when the first one goes silent mid-story.
LLM_VISION_API_URL_FALLBACK=

# The reranking reranker address for the word search, with the /v1 suffix.
LLM_RERANK_API_URL=

# The one key for the local server, shared by all roles.
LLM_API_KEY=
'''


def config_local_root() -> Path:
    """The project whose machine file we read: `project_root()` of the layer."""
    try:
        from clacoto.project.project import project_root
    except ImportError:      # a legacy bare floor: the project resolves by place
        here = Path(__file__).resolve()
        up = 3 if len(here.parts) >= 4 and here.parts[-4] in ('tools', 'src') else 1
        modules = here.parents[up]                       # the layer repository root
        if modules.name == 'core' and modules.parent.name == CONFIG_LOCAL_DIR:
            return modules.parent.parent                 # the submodule: the project is above it
        if (modules / '.git').is_dir():
            return modules                               # a standalone checkout is its own project
        return modules.parent
    return project_root()


def config_local_path() -> str:
    """Where the machine file lies: the override variable, else `<project root>/.clacoto/.env`."""
    return os.environ.get(CONFIG_LOCAL_ENV) or str(config_local_root() / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE)


def config_local_values(spot: str = '') -> dict:
    """KEY=VALUE of the machine file, keys uppercased; an absent file is an empty dict.

    The real environment is NOT merged here — `config_local_get` layers it on top, the
    `config_.config_` merge puts the file under the startup environment, and
    `ai_.ai_local` merges it with the legacy files in its own order.

    Args:
        spot: another file to read (the doctor over an explicit root); empty — `config_local_path()`.
    """
    path = Path(spot or config_local_path())
    if not path.is_file():
        return {}
    return {key.upper(): value for key, value in dotenv_values(str(path)).items()
            if value is not None}


def config_local_get(key: str, default: str = '') -> str:
    """One setting: the real environment first, then the machine file, then the default."""
    key = key.upper()
    return os.environ.get(key) or config_local_values().get(key) or default


def config_local_ensure(root='') -> str:
    """Create the project's machine file from the template when missing; never touch an existing one.

    Args:
        root: the project root; empty — `config_local_root()` (the override variable is ignored
            here: setup lays the file in the project, not where a diagnostic pointed it).

    Returns:
        str: '' — the file already existed; else the path of the freshly created file.
    """
    spot = Path(root or config_local_root()) / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    if spot.exists():
        return ''
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(CONFIG_LOCAL_TEMPLATE, encoding='utf-8')
    os.chmod(spot, CONFIG_LOCAL_MODE)
    return str(spot)


def config_local_mode_ok(spot: str) -> bool:
    """Whether the file is closed to group and others; an absent file has no mode problem."""
    try:
        return not stat.S_IMODE(os.stat(spot).st_mode) & 0o077
    except OSError:
        return True
