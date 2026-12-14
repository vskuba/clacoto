"""Where a Claude Code session is open: which IDE or terminal shows it — PyCharm, PhpStorm, …

The answer comes from the chain of process ancestors (`proc_ps_ancestors`): the session is a
descendant of the shell in a terminal tab, and that one is a descendant of the IDE. It is recognized
by the executable path of an ancestor (`/snap/phpstorm/733/bin/phpstorm` → PhpStorm).

⚠ A session in tmux is a descendant of the tmux server, not of the IDE: the ancestors of the tmux
**client** that shows its session are examined (`tmux_clients`) — the tab where tmux is open.
"""
import os

from clacoto.proc_.proc_ps import proc_ps_ancestors
from clacoto.tmux_.tmux_ import tmux_clients

# Application marks in the executable path of an ancestor: the first match is the answer.
CLAUDE_SESSION_HOST_APPS = (
    ('phpstorm', 'PhpStorm'), ('pycharm', 'PyCharm'), ('goland', 'GoLand'),
    ('webstorm', 'WebStorm'), ('rider', 'Rider'), ('clion', 'CLion'),
    ('rustrover', 'RustRover'), ('intellij', 'IDEA'), ('/idea', 'IDEA'),
    ('/code', 'VS Code'), ('cursor', 'Cursor'), ('gnome-terminal', 'Terminal'),
    ('ptyxis', 'Terminal'), ('konsole', 'Konsole'), ('kitty', 'kitty'),
    ('alacritty', 'Alacritty'), ('wezterm', 'WezTerm'),
)


def claude_session_host(pid: int, tmux_session: str = '', clients: list = None) -> str:
    """The application where the session is visible: "PyCharm", "PhpStorm", "Terminal"…; unknown — empty.

    Args:
        pid: the process of the Claude Code session.
        tmux_session: the tmux session, if Claude lives in it — then its client is examined.
        clients: a ready `tmux_clients()`, so as not to ask tmux for every line.
    """
    start = int(pid)
    if tmux_session:
        clients = tmux_clients() if clients is None else clients
        client = next((row for row in clients if row['session'] == tmux_session), None)
        if not client:
            return ''
        start = client['pid']
    for ancestor in [start, *proc_ps_ancestors(start)]:
        try:
            exe = os.readlink(f'/proc/{ancestor}/exe').lower()
        except OSError:
            continue
        for mark, app in CLAUDE_SESSION_HOST_APPS:
            if mark in exe:
                return app
    return ''
