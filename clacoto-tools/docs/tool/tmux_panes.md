# tmux_panes — tmux panes from the outside

> A process does not know its tmux pane, and tmux knows only the shell's pid. `tmux_panes` lists panes, maps a process to its pane, brings a pane on screen and opens windows.

Search: tmux from the outside, which panes exist and which holds a process, bring a pane on screen, list tmux clients

## 1. Purpose

`tmux_panes()` lists all panes with pid, target, session, window, name, title, attached and shown flags. `tmux_pane_of_pid(pid, panes)` maps a process to its pane by walking up `/proc` parents. `tmux_clients()` lists attached clients; `tmux_focus(target, steal, client)` brings a pane on screen; `tmux_window_new`, `tmux_session_new`, `tmux_pane_title`, `tmux_pane_label`, `tmux_pane_kill` and `tmux_session_enter` handle the rest. The CLI has `panes`, `pane-of`, `focus`, `window` and `enter`.

Use it from a service or a link handler that needs to show the pane where a process runs.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tmux.tmux panes
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tmux.tmux pane-of 12345
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tmux.tmux focus 'main:1.0'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tmux.tmux window main /tmp 'bash' '-l'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tmux.tmux enter /tmp /tmp 'bash' '-l'
```

`panes` lists every pane; `pane-of PID` prints its target; `focus TARGET` shows a `session:window.pane`; `window SESSION DIR COMMAND...` opens a new window; `enter BASE DIR COMMAND...` launches the program in tmux attached to the current terminal, with DIR as its working directory. Commands are bare positional words; `tmux_panes` declares no options.

## 3. How it works

`tmux_panes` runs `tmux list-panes -a` with a format string and parses pid, target, name, attached, title and active flags. `tmux_pane_of_pid` compares the process and its ancestors from `/proc` with the pane pids; a program in a pane is usually a descendant of the shell, not the pane process itself. `tmux_clients` runs `list-clients` and returns clients sorted by activity.

`tmux_focus` prefers a client already showing the target's session, else the most recently active client unless `steal=False`. From outside tmux, `switch-client` needs a client name: an external process has no current client. Without a client the window and pane are still selected, and the next attach sees them. `tmux_window_new` creates a window in a session; `tmux_session_new` creates a session; `tmux_session_enter` creates or reuses a session and execs the program.

## 4. Known problems

- **A process in a pane is not the pane process.** The pane pid is usually the shell; the mapping walks the parent chain.
- **`focus` from a service has no current client.** Name the client or accept `steal`; a switched client takes another session off screen.
- **`steal=False` may return false.** Without a client showing the target's session, the function does not steal a foreign one.
- **tmux not installed or no server gives an empty list.** That is not an exception; check whether tmux is running.
- **A pane title is set by the program inside.** A shell with a default title does not identify the task.
- **There is no option parser.** An unknown word falls through to the usage text and status 2.
- **`enter` execs the program.** It replaces the current process, so it is for a launcher, not a library call.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d32790a0
tmux          b94c3f45
-->
