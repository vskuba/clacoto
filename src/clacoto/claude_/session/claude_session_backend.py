"""Switch the backend of a Claude Code session by a click from the status line: a Claude subscription ↔ a foreign one.

The backend itself is the `ANTHROPIC_*` variables of the environment of `claude`, and Claude Code does not
reread them on the fly: it changes only by a restart with `--resume` of the same conversation. Restarting is
what the shell wrapper can do — it is the parent of `claude`. So a click changes nothing itself, it hands
the wrapper a request: a file with the backend name plus a `SIGUSR1` signal. Only the wrapper knows what a name
means (the address, the key, the models) — the backend catalogue lives with it.

The wrapper is not named here: `claude_session_backend_wrapper()` finds it — by the `CLAUDE_SESSION_WRAPPER`
variable (real env or the project file `.clacoto/.env`), else by the request folder `~/.cache/<wrapper>-backend`,
else there is no wrapper at all and sessions start as a bare `claude`.

⚠ A bare `claude` (not under a wrapper) has nothing to switch it: nobody is there to restart it.
"""
import glob
import os
import shlex
import signal

from clacoto.config_.config_local import config_local_get

# Where a wrapper keeps the backend requests; the folder is named after the wrapper: `<wrapper>-backend`.
CLAUDE_SESSION_BACKEND_CACHE = '~/.cache'
CLAUDE_SESSION_BACKEND_SUFFIX = '-backend'

# The variable that names the wrapper outright — when several live on the machine at once.
CLAUDE_SESSION_WRAPPER_ENV = 'CLAUDE_SESSION_WRAPPER'

# What starts a session when no wrapper was found.
CLAUDE_SESSION_BACKEND_PLAIN = 'claude'


def claude_session_backend_wrapper() -> str:
    """The shell wrapper over `claude`: the variable (env or `.clacoto/.env`) → the request folder → bare `claude`."""
    name = config_local_get(CLAUDE_SESSION_WRAPPER_ENV).strip()
    if name:
        return name
    # The wrapper that left a request folder most recently is the one in use.
    folders = glob.glob(os.path.expanduser(f'{CLAUDE_SESSION_BACKEND_CACHE}/*{CLAUDE_SESSION_BACKEND_SUFFIX}'))
    if folders:
        newest = max(folders, key=os.path.getmtime)
        return os.path.basename(newest)[:-len(CLAUDE_SESSION_BACKEND_SUFFIX)]
    return CLAUDE_SESSION_BACKEND_PLAIN


def claude_session_backend_dir() -> str:
    """The folder of backend requests, named after the wrapper."""
    return os.path.join(os.path.expanduser(CLAUDE_SESSION_BACKEND_CACHE),
                        f'{claude_session_backend_wrapper()}{CLAUDE_SESSION_BACKEND_SUFFIX}')


def claude_session_backend_mark() -> str:
    """The environment variable with which the wrapper says "I can change the backend"."""
    return f'{claude_session_backend_wrapper().upper().replace("-", "_").replace(".", "_")}_BACKEND'


def claude_session_backend_resume(session_id: str, first_message: str = '') -> list:
    """The `bash -ic exec …` command raising the session by `--resume`, through the wrapper or bare.

    Args:
        session_id: the conversation to continue.
        first_message: an extra argument to `claude`, already quoted (" 'g +'").

    ⚠ The flags of `claude` itself go after `--`: the wrapper parses its own and does not know `--resume`.
    """
    wrapper = claude_session_backend_wrapper()
    quoted = shlex.quote(session_id)
    if wrapper == CLAUDE_SESSION_BACKEND_PLAIN:
        return ['bash', '-ic', f'exec claude --resume {quoted}{first_message}']
    return ['bash', '-ic', f'exec {wrapper} -- --resume {quoted}{first_message}']


def claude_session_backend_request(claude_pid: int, backend: str) -> str:
    """Ask the wrapper of the process `claude_pid` to restart it on the backend `backend`.

    Args:
        claude_pid: the pid of the `claude` process whose status line was clicked.
        backend: a backend name from the wrapper's catalogue (`claude`, `qwen`).

    Returns:
        Empty means the request was handed over; otherwise the reason for the refusal in words.
    """
    if not backend.isidentifier():
        return f'an unknown backend name "{backend}"'
    shell_pid = _claude_session_backend_parent(claude_pid)
    if not shell_pid:
        return (f'claude {claude_pid} runs not under a wrapper or under an old one, '
                f'without a backend switcher — nobody is there to restart it')
    folder = claude_session_backend_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, str(shell_pid))
    with open(path + '.tmp', 'w', encoding='utf-8') as handle:
        handle.write(backend)
    os.replace(path + '.tmp', path)
    try:
        os.kill(shell_pid, signal.SIGUSR1)
    except OSError as error:
        return f'wrapper {shell_pid} did not take the signal: {error}'
    return ''


def claude_session_backend_take(shell_pid: int) -> str:
    """Take the request left for the wrapper `shell_pid`. Empty means there is no request."""
    path = os.path.join(claude_session_backend_dir(), str(shell_pid))
    try:
        with open(path, encoding='utf-8') as handle:
            backend = handle.read().strip()
        os.remove(path)
    except OSError:
        return ''
    return backend


def _claude_session_backend_parent(claude_pid: int) -> int:
    # Is the parent of `claude` a wrapper able to change the backend? Otherwise 0.
    # ⚠⚠ The ability shows in the mark `claude_session_backend_mark()` in the environment of `claude`: only a
    # wrapper with a `SIGUSR1` handler puts it there. For an older wrapper the default signal kills it
    # together with the session.
    mark = claude_session_backend_mark().encode()
    try:
        with open(f'/proc/{int(claude_pid)}/stat', encoding='utf-8') as handle:
            parent = int(handle.read().rsplit(')', 1)[1].split()[1])
        with open(f'/proc/{parent}/comm', encoding='utf-8') as handle:
            name = handle.read().strip()
        with open(f'/proc/{int(claude_pid)}/environ', 'rb') as handle:
            names = {line.split(b'=', 1)[0] for line in handle.read().split(b'\0')}
        marked = mark in names
    except (OSError, ValueError, IndexError):
        return 0
    return parent if name == claude_session_backend_wrapper() and marked else 0
