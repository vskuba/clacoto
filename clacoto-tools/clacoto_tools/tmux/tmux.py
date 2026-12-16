"""tmux from the outside: which panes exist, which one holds a process, bring a pane on screen.

Search: tmux from the outside, which panes exist and which holds a process, bring a pane on screen

```bash
PYTHONPATH=. python -m tmux_.tmux_ panes            # all panes of all sessions
PYTHONPATH=. python -m tmux_.tmux_ pane-of PID      # the process's pane (or empty)
PYTHONPATH=. python -m tmux_.tmux_ focus TARGET     # show a pane: session:window.pane
PYTHONPATH=. python -m tmux_.tmux_ window SESSION DIR COMMAND…   # new window with a program
PYTHONPATH=. python -m tmux_.tmux_ enter BASE DIR COMMAND…    # launch in tmux right here
```

⚠ A process in a pane is not the pane itself: tmux only knows `pane_pid` (usually the shell),
and the program in it is a descendant. The process's pane is found by walking up parents in `/proc`.
⚠ `focus` from outside tmux (from a service, from a link handler) must name a client:
`switch-client` without `-c` takes the "current" one, and an external process has none.
"""
import os
import shutil
import subprocess
import sys

from clacoto.proc_.proc_ps import proc_ps_ancestors

# How many steps up the parents to look for the pane: further up it is no longer a pane descendant.
TMUX_PARENT_DEPTH = 12


def tmux_panes() -> list:
    """All tmux panes: `[{pane_pid, target, session, window, name, attached, title, shown}]`.

    Search: all tmux panes with ids and titles, list sessions windows and panes, where is my process in tmux

    `shown` — the pane is on screen right now: the active pane of the active window in a session with a client.

    `title` — the pane title: set by the program inside it (OSC 0/2), it is also the terminal
    tab header (`set-titles-string "#T"`).

    `attached` — at least one client is attached to the tmux session, i.e. the pane is on screen somewhere.

    `label` — a custom pane name (`tmux_pane_label`); none — empty.

    tmux not installed or the server not running — an empty list, not an exception.
    """
    if not shutil.which('tmux'):
        return []
    out = _tmux_run('list-panes', '-a', '-F',
                    '#{pane_pid}\t#{session_name}\t#{window_index}\t#{pane_index}\t'
                    '#{window_name}\t#{session_attached}\t#{pane_title}\t#{pane_active}#{window_active}\t'
                    '#{@claude_name}')
    rows = []
    for line in out.splitlines():
        parts = line.split('\t')
        if len(parts) != 9 or not parts[0].isdigit():
            continue
        pid, session, window, pane, name, attached, title, active, label = parts
        rows.append({'pane_pid': int(pid), 'target': f'{session}:{window}.{pane}',
                     'session': session, 'window': window, 'name': name,
                     'attached': attached not in ('', '0'), 'title': title,
                     'shown': active == '11' and attached not in ('', '0'), 'label': label})
    return rows


def tmux_pane_of_pid(pid: int, panes: list = None) -> str:
    """The pane where process `pid` runs (itself or an ancestor is the pane process).

    Search: the pane where a process runs, find the pane owning a pid, which tmux pane ate this process

    Returns:
        Target `session:window.pane` or an empty string if the process is not in tmux.
    """
    by_pid = {row['pane_pid']: row['target'] for row in (tmux_panes() if panes is None else panes)}
    for current in [int(pid), *proc_ps_ancestors(pid, TMUX_PARENT_DEPTH)]:
        if current in by_pid:
            return by_pid[current]
    return ''


def tmux_clients() -> list:
    """Attached tmux clients — terminal windows where tmux is on screen, freshest first.

    Search: attached tmux clients, terminal windows showing tmux, which terminal displays the session

    Returns:
        `[{pid, name, session, activity}]`: `pid` — the client process (its ancestors are the
        terminal or IDE where it is open), `session` — which tmux session it shows.
    """
    rows = []
    for line in _tmux_run('list-clients', '-F',
                          '#{client_pid}\t#{client_name}\t#{session_name}\t#{client_activity}').splitlines():
        parts = line.split('\t')
        if len(parts) == 4 and parts[0].isdigit():
            rows.append({'pid': int(parts[0]), 'name': parts[1], 'session': parts[2],
                         'activity': int(parts[3]) if parts[3].isdigit() else 0})
    return sorted(rows, key=lambda row: -row['activity'])


def tmux_focus(target: str, steal: bool = True, client: str = '') -> bool:
    """Bring a pane on screen: its window is selected in the tmux session, a client is switched to it.

    Search: bring a pane on screen, select the window in the tmux session, switch the client to that pane

    The client is the one already showing the target's session (the tab where it is open);
    if there is none — the most recently active one: it gets switched to a foreign session.

    Args:
        steal: False — do not touch a foreign client. ⚠ A switched client takes the session it
            was showing off the screen: that session keeps living without a tab ("hidden").
            Without a client of its own the window and pane are still selected — whoever
            attaches later will see them.
        client: client name (tty) — the tab where the click happened; overrides the choice above.
            If the target is in another tmux session, its window **moves** into this tab's
            session instead of switching the whole tab (otherwise the tab's other windows
            would be left without a screen).

    Returns:
        True — switched; False — no client (or no own client with `steal=False`), no target.
    """
    session_window = target.rsplit('.', 1)[0]
    session = session_window.split(':', 1)[0]
    clients = tmux_clients()
    wanted = client
    client = (next((row for row in clients if row['name'] == wanted), None) if wanted
              else next((row for row in clients if row['session'] == session), None))
    if wanted and client and client['session'] != session:
        # The clicked tab shows its own tmux session with several windows: switching it whole
        # would leave all its windows without a tab ("hidden"). The target window moves to it
        # as a window, like with "+ new session". ⚠ Addressed by id (`@N`, `%N`): the window
        # number differs after the move, and the emptied source session disappears by itself.
        window = _tmux_run('display-message', '-p', '-t', target, '#{window_id}').strip()
        pane = _tmux_run('display-message', '-p', '-t', target, '#{pane_id}').strip()
        if window and pane and _tmux_ok('move-window', '-s', window, '-t', f"{client['session']}:"):
            ok = _tmux_ok('select-window', '-t', window)
            return _tmux_ok('select-pane', '-t', pane) and ok
    if not client and (not steal or not clients):
        _tmux_ok('select-window', '-t', session_window)
        _tmux_ok('select-pane', '-t', target)
        return False
    client = client or clients[0]
    ok = _tmux_ok('switch-client', '-c', client['name'], '-t', session_window)
    ok = _tmux_ok('select-window', '-t', session_window) and ok
    return _tmux_ok('select-pane', '-t', target) and ok


def tmux_window_new(session: str, cwd: str, command: list, name: str = '') -> bool:
    """A new window in a tmux session with a program — it is shown to the session's clients at once.

    Search: new tmux window with a program, open a window shown to clients at once, launch a tool in a fresh window

    ⚠ The program gets the PATH of the **caller** (the tmux client), not the server's: from a
    service without nvm a bare `claude` is not found, the window closes silently, and the call
    reports success. Programs from the human's PATH — via `bash -ic '…'`.
    """
    args = ['new-window', '-t', f'{session}:', '-c', cwd]
    if name:
        args += ['-n', name]
    return _tmux_ok(*args, *command)


def tmux_sessions() -> list:
    """Names of all tmux sessions; no server — an empty list.

    Search: names of all tmux sessions, list tmux servers sessions, what sessions are running
    """
    return _tmux_run('list-sessions', '-F', '#{session_name}').split()


def tmux_session_new(name: str, cwd: str, command: list) -> bool:
    """A new tmux session in the background (no terminal) with a program — it will be shown by a
    tab that attaches later (`tmux attach -t =NAME`), or by a click on "hidden" in the sessions table.

    Search: new tmux session in the background, detached session with a program, hidden session a tab attaches later

    ⚠ Name taken — refusal (False), a foreign session is not touched. ⚠ The program's PATH is the
    tmux server's or the caller's; programs from the human's PATH — via `bash -ic '…'` (as in `tmux_window_new`).
    """
    return _tmux_ok('new-session', '-d', '-s', name, '-c', cwd, *command)


def tmux_pane_title(target: str) -> str:
    """The pane title right now — as set by the program inside it; no pane — empty.

    Search: pane title as the program set it, current title of a tmux pane, what does this pane show
    """
    return _tmux_run('display-message', '-p', '-t', target, '#{pane_title}').strip()


def tmux_pane_label(target: str, label: str) -> bool:
    """Give a pane a custom name — the terminal tab header will show it instead of the program's title.

    Search: name a tmux pane for the tab header, custom pane label over the program title, mark the pane in the terminal tab

    Written to the pane option `@claude_name`; the header is assembled by `set-titles-string` in `~/.tmux.conf`:
    `#{?@claude_name,#{?#{m/r:^[^[:alnum:]] ,#{pane_title}},#{=1:pane_title} ,}#{@claude_name},#T}` —
    the Claude Code work icon (✳/⠂ before a space) from the program's title stays, the rest is
    the custom name. Empty — remove it.

    ⚠ Without that line in `~/.tmux.conf` the option is set but the header does not see it.
    """
    if label:
        return _tmux_ok('set-option', '-p', '-t', target, '@claude_name', label)
    return _tmux_ok('set-option', '-p', '-u', '-t', target, '@claude_name')


def tmux_pane_kill(target: str) -> bool:
    """Close a tmux pane together with its program (SIGHUP to everything in it); a window without
    panes closes by itself.

    Search: close a tmux pane with its program, kill the pane and everything inside, dismiss a pane and its process

    """
    return _tmux_ok('kill-pane', '-t', target)


def tmux_session_enter(base: str, cwd: str, command: list, name: str = '') -> list:
    """Launch a program in tmux right in this terminal — a command to `exec`.

    Search: run a program in tmux in this terminal, exec command into a tmux session, enter the session from the current shell

    Session `base` is free (no client shows it) — the program becomes its new window and the
    terminal attaches to it; no session — it is created. Busy with another terminal — a private
    `base-2`, `base-3`, … is created: otherwise the second terminal would mirror the first.

    Returns:
        argv for `os.execvp` (`tmux attach …` / `tmux new-session …`).
    """
    names = set(_tmux_run('list-sessions', '-F', '#{session_name}').split())
    shown = {row['session'] for row in tmux_clients()}
    window = ['-n', name] if name else []
    if base in names and base not in shown:
        _tmux_ok('new-window', '-t', f'{base}:', '-c', cwd, *window, *command)
        return ['tmux', 'attach', '-t', base]
    session = base
    number = 2
    while session in names:
        session, number = f'{base}-{number}', number + 1
    return ['tmux', 'new-session', '-s', session, '-c', cwd, *window, *command]


def _tmux_run(*args) -> str:
    try:
        return subprocess.run(['tmux', *args], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def _tmux_ok(*args) -> bool:
    try:
        return subprocess.run(['tmux', *args], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else 'panes'
    if command == 'panes':
        for row in tmux_panes():
            print(f"{row['target']:<20} pid {row['pane_pid']:<8} {row['name']}")
    elif command == 'pane-of' and len(sys.argv) > 2:
        print(tmux_pane_of_pid(int(sys.argv[2])))
    elif command == 'window' and len(sys.argv) > 4:
        sys.exit(0 if tmux_window_new(sys.argv[2], sys.argv[3], sys.argv[4:]) else 1)
    elif command == 'enter' and len(sys.argv) > 4:
        argv = tmux_session_enter(sys.argv[2], sys.argv[3], sys.argv[4:])
        os.execvp(argv[0], argv)
    elif command == 'focus' and len(sys.argv) > 2:
        sys.exit(0 if tmux_focus(sys.argv[2]) else 1)
    else:
        print(__doc__)
        sys.exit(2)
