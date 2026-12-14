"""Switch the backend of a Claude Code session by a click from the status line: a Claude subscription ↔ a foreign one.

The backend itself is the `ANTHROPIC_*` variables of the environment of `claude`, and Claude Code does not
reread them on the fly: it changes only by a restart with `--resume` of the same conversation. Restarting is
what the claude-shell wrapper can do — it is the parent of `claude`. So a click changes nothing itself, it hands
the wrapper a request: a file with the backend name plus a `SIGUSR1` signal. Only the wrapper knows what a name
means (the address, the key, the models) — the backend catalogue lives with it.

⚠ A bare `claude` (not under claude-shell) has nothing to switch it: nobody is there to restart it.
"""
import os
import signal

# The requests to wrappers: a file named after the pid of the wrapper, inside — the backend name.
CLAUDE_SESSION_BACKEND_DIR = '~/.cache/claude-shell-backend'

# The process name of the wrapper in /proc/<pid>/comm.
CLAUDE_SESSION_BACKEND_SHELL = 'claude-shell'

# The environment variable of `claude` with which the wrapper says "I can change the backend"; it carries
# the name of the current one as well (the status line reads it).
CLAUDE_SESSION_BACKEND_MARK = 'CLAUDE_SHELL_BACKEND'


def claude_session_backend_request(claude_pid: int, backend: str) -> str:
    """Ask the wrapper of the process `claude_pid` to restart it on the backend `backend`.

    Args:
        claude_pid: the pid of the `claude` process whose status line was clicked.
        backend: a backend name from the claude-shell catalogue (`claude`, `qwen`).

    Returns:
        Empty means the request was handed over; otherwise the reason for the refusal in words.
    """
    if not backend.isidentifier():
        return f'an unknown backend name "{backend}"'
    shell_pid = _claude_session_backend_parent(claude_pid)
    if not shell_pid:
        return (f'claude {claude_pid} runs not under claude-shell or under an old one, '
                f'without a backend switcher — nobody is there to restart it')
    folder = os.path.expanduser(CLAUDE_SESSION_BACKEND_DIR)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, str(shell_pid))
    with open(path + '.tmp', 'w', encoding='utf-8') as handle:
        handle.write(backend)
    os.replace(path + '.tmp', path)
    try:
        os.kill(shell_pid, signal.SIGUSR1)
    except OSError as error:
        return f'claude-shell {shell_pid} did not take the signal: {error}'
    return ''


def claude_session_backend_take(shell_pid: int) -> str:
    """Take the request left for the wrapper `shell_pid`. Empty means there is no request."""
    path = os.path.join(os.path.expanduser(CLAUDE_SESSION_BACKEND_DIR), str(shell_pid))
    try:
        with open(path, encoding='utf-8') as handle:
            backend = handle.read().strip()
        os.remove(path)
    except OSError:
        return ''
    return backend


def _claude_session_backend_parent(claude_pid: int) -> int:
    # Is the parent of `claude` a claude-shell wrapper able to change the backend? Otherwise 0.
    # ⚠⚠ The ability shows in `CLAUDE_SESSION_BACKEND_MARK` in the environment of `claude`: only a
    # wrapper with a `SIGUSR1` handler puts it there. For an older wrapper the default signal kills it
    # together with the session.
    try:
        with open(f'/proc/{int(claude_pid)}/stat', encoding='utf-8') as handle:
            parent = int(handle.read().rsplit(')', 1)[1].split()[1])
        with open(f'/proc/{parent}/comm', encoding='utf-8') as handle:
            name = handle.read().strip()
        with open(f'/proc/{int(claude_pid)}/environ', 'rb') as handle:
            names = {line.split(b'=', 1)[0] for line in handle.read().split(b'\0')}
        marked = CLAUDE_SESSION_BACKEND_MARK.encode() in names
    except (OSError, ValueError, IndexError):
        return 0
    return parent if name == CLAUDE_SESSION_BACKEND_SHELL and marked else 0
