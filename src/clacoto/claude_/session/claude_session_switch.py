"""Switching between Claude Code sessions by a click: a table of links and a loopback server.

Search: switch Claude Code sessions by a click, session links table loopback server, tmux pane JetBrains terminal tab.

The JetBrains terminal hands only `http://` links outward (it silently swallows its own scheme such
as `claude-session://` — checked), so a click goes like this: a link in the status line → the browser
(or the IDE plugin, without a browser) → `GET /switch/<sessionId>` of this server → the tmux pane of
the session, and if it is not in tmux — the JetBrains terminal tab by its title
(`jetbrains_tab_select`).

```bash
PYTHONPATH=. python3 -m claude_.session.claude_session_switch serve          # the server
PYTHONPATH=. python3 -m claude_.session.claude_session_switch table [--rows N]
```

⚠ The documented way to start the panel is the core entry `tool_.tool_usage_session_panel`
(the same commands): it registers the tool-counts provider, so the `tools` column carries
numbers. Started standalone as above, the panel works, but the column stays empty — a tool
must not import the core (`tool_`), the counts come through the provider only.

⚠ If neither a pane nor a tab is found — the click opens a page with the reason.
⚠ The answer to a click is `204 No Content`: some browsers then leave no empty tab.
If the switch failed — a page with the reason, otherwise the click "does nothing" in silence.
"""
import argparse
import http.server
import html
import json
import os
import sys
import time
import urllib.parse

from clacoto.claude_.session.claude_session_backend import claude_session_backend_request, \
    claude_session_backend_wrapper
from clacoto.claude_.session.claude_session_close import claude_session_close_armed, claude_session_close_click
from clacoto.claude_.session.claude_session_pin import claude_session_pin_armed, claude_session_pin_click
from clacoto.claude_.session.claude_session_ready import claude_session_ready_seen
from clacoto.claude_.session.claude_session_restore import claude_session_restore_snapshot
from clacoto.claude_.session.claude_session_goal_plan import claude_session_goal_plan_summary
from clacoto.claude_.session.claude_session_live import claude_session_live_find, claude_session_live_list, \
    claude_session_live_orphans
from clacoto.gnome.gnome_window import gnome_window_activate
from clacoto.jetbrains.jetbrains_tab import jetbrains_tab_attach, jetbrains_tab_new, jetbrains_tab_select
from clacoto.tmux.tmux import tmux_focus, tmux_pane_title, tmux_window_new
from clacoto.cli_.cli_argparse import ToolArgumentParser


# The harness extension module lives on the plugin's `scripts/` floor, which a wheel
# does not ship: there the name is None and a call fails at its site, never at import.
# (A module-level __getattr__ does not serve the module's own global lookups.)
try:
    from claude_plugin import claude_plugin_ext
except ImportError:
    claude_plugin_ext = None

# The address of the switch server: loopback only.
CLAUDE_SESSION_SWITCH_HOST = '127.0.0.1'
CLAUDE_SESSION_SWITCH_PORT = 8797

# How long to wait until the header of the tab with tmux changes to the title of the new pane.
CLAUDE_SESSION_SWITCH_TITLE_DELAY = 0.4

# What starts a new session: the wrapper (answers through Telegram) or, without one, a bare `claude`.

# The journal of clicks: what came in and how it ended — a "click did nothing" is sorted out through it.
CLAUDE_SESSION_SWITCH_LOG = '~/.cache/claude-session-switch.log'
# The full names of the table lines: `[{shown, full}]`. The IDE plugin Claude Tab Switch reads it —
# a hover hint over the name (`ClaudeTabHover`); the terminal has no `title`.
CLAUDE_SESSION_SWITCH_TITLES = '~/.cache/claude-session-titles.json'
# Hover hints in the IDE (the claude-tab plugin, `ClaudeTabHover`): "text on screen" -> "hint". The
# glyph "ℹ" stands in its own table line in place of ✖ (`statusline.sh`): your own session cannot be
# closed, the cell stood empty. ⚠ "ℹ" (U+2139) is narrow; "ⓘ" as wide as "A" would break the grid.
# The text is HTML: Swing wraps lines only at `<br>`. The hints on session names were removed.
# A pair with `from`/`to` is a zone not on the text itself but in the cells from its start: that way
# the hint hangs over the "bg" spinner (`_claude_session_switch_tip_bg`) — its frames change.
# The word in the goal column by its kind: endless loops (`/loop`) or a goal with an end.
CLAUDE_SESSION_SWITCH_GOAL_WORD = {'loop': 'Loop', 'goal': 'Goal'}
# The "question" plate — a subagent waits for a human answer: orange, read by eye down the column.
CLAUDE_SESSION_SWITCH_BADGE_ASK = '\x1b[1;38;5;16;48;5;208m?\x1b[0m'
# The neutral plate of a background worker while the harness extension is silent: gray, one cell.
CLAUDE_SESSION_SWITCH_BADGE_PLATE = '\x1b[1;38;5;16;48;5;245m{}\x1b[0m'
CLAUDE_SESSION_SWITCH_TIPS = [{'shown': 'ℹ', 'full': '<html>⚑ — Move the session to the project of this window (two clicks).<br>'
                                                      't &lt;text&gt; — Change the title text of the session.<br>'
                                                      'd &lt;task&gt; — The task will be carried out by a subagent.<br>'
                                                      'l &lt;task&gt; — Loop: work in rounds without end.<br>'
                                                      'g &lt;goal&gt; — Goal: work in rounds until the goal is reached.<br>'
                                                      'g+ / l+ — Resume the rounds (after a pause or a restart).<br>'
                                                      'g= / l= — Pause: the rounds stand still, the background work of the session is cancelled.<br>'
                                                      'l- / g- — Take off the Loop / Goal: the rounds stop.</html>'},
                              # "⚑" sits to the left of the name, and the plugin measures the `from`/`to` zones
                              # to the right of it — so the zone is the glyph itself, and one hint covers all lines.
                              {'shown': '⚑', 'full': '<html><b>Move the session to the project of this window</b><br>'
                                                      'The first click arms it (the glyph turns red), the second within '
                                                      '10 s moves it.<br>'
                                                      'The session restarts in the project folder of this window with the same '
                                                      'history; Loop/Goal resume on their own.<br>'
                                                      '<font color="#5fafff">Blue</font> — the move is allowed, <font color="#ff5f5f">red</font> — it is not: '
                                                      'the session is working or is already in the project of this window.</html>'}]

# The color of the pin "⚑": the move is allowed — blue, forbidden — red. ⚠ The status line looks for
# the blue together with the glyph (`statusline.sh`) to repaint the lines of its own project red.
CLAUDE_SESSION_SWITCH_PIN_OK = '\x1b[38;5;75m'
CLAUDE_SESSION_SWITCH_PIN_NO = '\x1b[38;5;203m'

# The hint over the tools column — the top of that many entries.
CLAUDE_SESSION_SWITCH_TOOLS_TOP = 10
# The glyph before the number of launched tools.
CLAUDE_SESSION_SWITCH_TOOLS_ICON = '⚒'
# The width of the tools column: the "⚒" glyph (1 cell) + up to 4 digits of runs + '/' + up to 3 digits of finds.
CLAUDE_SESSION_SWITCH_TOOLS_WIDTH = 9
# How many runs/finds fit into their cell without compression; longer — as today, "9k+".
CLAUDE_SESSION_SWITCH_TOOLS_RUNS_MAX = 10000
CLAUDE_SESSION_SWITCH_TOOLS_FINDS_MAX = 1000

# The hint over the background-work glyph — up to that many characters per task: brief, not a prompt.
CLAUDE_SESSION_SWITCH_AGENT_TIP = 160

# How many table lines the status line holds.
CLAUDE_SESSION_SWITCH_ROWS = 8

# The width of the name column.
CLAUDE_SESSION_SWITCH_NAME = 80

# How many characters of the project name go before the title.
CLAUDE_SESSION_SWITCH_PROJECT = 32

# The name of a fresh session until Claude Code gives it a title.
CLAUDE_SESSION_SWITCH_UNTITLED = 'New session'

# How many characters of the session question to show at the end of the line.
CLAUDE_SESSION_SWITCH_QUESTION = 60

# The glyph of the application where the session is open — like a JetBrains logo: two letters on a plate
# with a gradient of two brand colors (the 256-color palette; the status line shows no pictures). The
# width is 4 cells for all of them, so the column does not drift.
_CLAUDE_SESSION_SWITCH_BADGE = {
    'PyCharm': ('PC', 35, 220), 'PhpStorm': ('PS', 99, 205), 'GoLand': ('GO', 33, 135),
    'WebStorm': ('WS', 45, 33), 'IDEA': ('IJ', 205, 208), 'Rider': ('RD', 208, 161),
    'CLion': ('CL', 41, 33), 'RustRover': ('RR', 208, 45), 'VS Code': ('VS', 33, 39),
    'Cursor': ('CU', 245, 252), 'Terminal': ('>_', 240, 244), 'Konsole': ('>_', 240, 244),
    'kitty': ('>_', 240, 244), 'Alacritty': ('>_', 240, 244), 'WezTerm': ('>_', 240, 244),
}

# The radio button of the line: empty for everyone; the status line turns the one of its window full.
CLAUDE_SESSION_SWITCH_RADIO = '○'

# The look of the status in the table: the color and the word.
_CLAUDE_SESSION_SWITCH_LOOK = {'ready': ('\x1b[1;92m', 'Ready'),
                               'waiting': ('\x1b[38;5;208m', 'question'),
                               'busy': ('\x1b[33m', 'working'),
                               'shell': ('\x1b[36m', 'bg'),
                               'idle': ('\x1b[90m', 'waiting')}


def claude_session_switch_to(session_id: str, pid: int = 0, client: str = '') -> str:
    """Put the session `session_id` on screen: the tmux pane, or the JetBrains tab if it is not in tmux.

    The IDE tab is searched by the title of the session (it is also the tab header) by the Claude Tab
    Switch (`jetbrains_tab_select`).

    Args:
        pid: exactly this copy of the conversation (a hidden twin has the same `sessionId`).
        client: the tty of the tmux client where the click came from (`X-Tmux-Client` from the mouse
            binding in `~/.tmux.conf`): the session opens **in this same tab**. The previous session of
            the tab goes to "hidden" and comes back by a click. Empty (a click not from tmux) — the
            session own tab, and without it a new IDE tab.

    Returns:
        Empty — switched; otherwise the reason for the refusal in words.
    """
    # `pid` is exactly this copy of the conversation: a hidden twin has the same `sessionId` as the visible one.
    row = next((row for row in claude_session_live_list() if row['pid'] == pid), {}) if pid else {}
    row = row or claude_session_live_find(session_id)
    if not row:
        return f'the session {session_id} is not among the living ones'
    claude_session_ready_seen(row['sessionId'], row['pid'])  # moved onto it — the "Ready" is cleared
    # The tab header is the one standing now: for a session without a title Claude Code writes "Claude
    # Code"; among identical tabs the tab of the session project is taken.
    title = row['title'] or 'Claude Code'
    project = os.path.basename(row['cwd'].rstrip('/'))
    if row['pane'] and client:
        if not tmux_focus(row['pane'], client=client):
            return f"tmux did not switch the tab {client} to {row['pane']}"
        return ''
    if row['pane']:
        # No tab shows the tmux session — a new own IDE tab attached to it. A foreign tab must not be
        # moved: the session shown in it left the screen and stayed "hidden". A plugin without `attach`
        # (an old one) — still a foreign tab.
        if not tmux_focus(row['pane'], steal=False):
            session = row['pane'].split(':', 1)[0]
            if _claude_session_switch_raise(jetbrains_tab_attach(row['cwd'], session)):
                return ''
            if not tmux_focus(row['pane']):
                return f"tmux did not switch to {row['pane']}: is there no attached client?"
        # tmux inside a JetBrains tab: its header is the title of the current pane (`set-titles`),
        # and after the switch it already wears it. Not found — tmux is not in the IDE, this is not a refusal.
        time.sleep(CLAUDE_SESSION_SWITCH_TITLE_DELAY)
        _claude_session_switch_raise(jetbrains_tab_select(tmux_pane_title(row['pane']) or title, project))
        return ''
    if _claude_session_switch_raise(jetbrains_tab_select(title, project)):
        return ''
    return (f"the tab \"{title}\" is in no IDE with the Claude Tab Switch plugin "
            f"and the session \"{row['name']}\" is not in tmux")


def claude_session_switch_new(cwd: str, tmux_session: str = '') -> str:
    """A new Claude Code session: a tmux window in the same tab or a new IDE tab.

    Args:
        cwd: the project folder — Claude starts there.
        tmux_session: the window where "+" was pressed is itself in tmux — the new session becomes a
            window of this tmux session and shows up right away in the same terminal tab; the radio
            button then switches between windows. Empty — a terminal tab in the IDE of this project.

    Returns:
        Empty — it is open; otherwise the reason for the refusal in words.
    """
    if tmux_session:
        # Through an interactive shell: a window takes the PATH of whoever creates it (a service without
        # nvm), and a bare `claude` was not found in it — the window closed in silence.
        shell = os.environ.get('SHELL') or '/bin/bash'
        # the wrapper, not bare claude, where one exists: it carries the answers to questions through Telegram.
        if tmux_window_new(tmux_session, cwd, [shell, '-ic', claude_session_backend_wrapper()],
                           os.path.basename(cwd.rstrip('/'))):
            return ''
        return f'tmux did not open a window in the session \"{tmux_session}\"'
    if jetbrains_tab_new(cwd):
        return ''
    return 'no IDE with the Claude Tab Switch plugin — there is nowhere to open a tab'


def claude_session_switch_table(rows: int = CLAUDE_SESSION_SWITCH_ROWS) -> str:
    """The table of sessions for the status line: the radio button and the name as switch links.

    Search: session table for the status line, build the session links table, session switch table rows.

    The table is shared by all windows: the status line of a window marks the radio button of its own
    line (`○` → `◉`) itself — by the `sessionId` that is in the link of every line.
    """
    # Only what can be switched to: background ones and ones detached from the screen are skipped.
    every = claude_session_live_list()
    # The snapshot of open sessions — for raising them after a reboot (`claude_session_restore`).
    # A failure of the snapshot does not drop the table: the table matters more.
    try:
        claude_session_restore_snapshot(every)
    except Exception:  # noqa: BLE001
        pass
    sessions = [row for row in every if row['visible']]
    # Alphabetically by "project: name"; the groups — own project, own IDE, foreign IDE — are laid out
    # by the status line of the window (by `proj=`/`host=` in the link), the order inside a group is this one.
    sessions.sort(key=lambda row: (os.path.basename(row['cwd'].rstrip('/')).lower(),
                                   (row['title'] or CLAUDE_SESSION_SWITCH_UNTITLED).lower()))
    armed = claude_session_close_armed()
    armed_pin = claude_session_pin_armed()
    lines, tips = [], list(CLAUDE_SESSION_SWITCH_TIPS)
    for row in sessions[:rows]:
        color, state = _CLAUDE_SESSION_SWITCH_LOOK.get(row['status'], _CLAUDE_SESSION_SWITCH_LOOK['idle'])
        # "Ready" — the turn is over and waits for a human; while background subagents work on the
        # session, the turn is not really over — that is "bg", not "Ready".
        if row.get('ready'):
            color, state = _CLAUDE_SESSION_SWITCH_LOOK['shell' if row['agents'] else 'ready']
        # Goal has three states and never "Ready": working, asked a question (at a plan step or the
        # whole goal — "?" and the question text at the end of the line), working in the background
        # (subagents, a due round, the subscription window — the "bg" spinner and the "In background:" hint).
        question = row['question']
        goal = row.get('goal') or {}
        if goal.get('held_at') and row['status'] != 'busy':
            # The pause of a human (`g =`): the rounds stand until `g +` — "waiting".
            color, state = _CLAUDE_SESSION_SWITCH_LOOK['idle']
        elif goal.get('kind') == 'goal' and not goal.get('done_at') and row['status'] != 'busy':
            asks = claude_session_goal_plan_summary(goal.get('sid') or '').get('asks') or []
            asked = goal.get('asking') or (asks[0].split(': ', 1)[-1] if asks else '')
            if asked:
                color, state = _CLAUDE_SESSION_SWITCH_LOOK['waiting']
                question = question or asked
            else:
                color, state = _CLAUDE_SESSION_SWITCH_LOOK['shell']
        # Loop also has three and no "Ready" — endless rounds: working, bg (its background commands or
        # subagents are running), waiting for the next round.
        elif goal and (goal.get('kind') or 'loop') == 'loop' and row['status'] not in ('busy', 'waiting'):
            color, state = _CLAUDE_SESSION_SWITCH_LOOK['shell' if row.get('shells') or row['agents'] else 'idle']
        # "Project: title" — the title is the one in the tab header; while there is none (a fresh
        # session) — "New session", not a service name like "myapp-61". The project is the folder name.
        # A long project name (acme-service-payment-gateway) would eat the title — shorter.
        project = claude_session_switch_short(os.path.basename(row['cwd'].rstrip('/')) or '—',
                                              CLAUDE_SESSION_SWITCH_PROJECT)
        name = claude_session_switch_short(f"{project}: {row['title'] or CLAUDE_SESSION_SWITCH_UNTITLED}",
                                           CLAUDE_SESSION_SWITCH_NAME)
        padded = name + ' ' * (CLAUDE_SESSION_SWITCH_NAME - len(name))
        if state == _CLAUDE_SESSION_SWITCH_LOOK['shell'][1]:
            _claude_session_switch_tip_bg(tips, name, row)
        if row.get('goal'):
            _claude_session_switch_tip_goal(tips, name, row['goal'], row.get('wakeup') or {})
        # The background column: after the name 60 cells (goal, state, tools, tokens, window, share)
        # and " bg". The recipes column "℞" was removed on 2026-12-07: the recipe is shown by the hook
        # `claude_hook_recipe_show` itself now, the counter became redundant.
        _claude_session_switch_tip_agents(tips, name, row['agents'],
                                          CLAUDE_SESSION_SWITCH_NAME + 60 + (3 if row['kind'] == 'bg' else 0))
        _claude_session_switch_tip_tools(tips, name, row.get('tools') or {})
        # Every line has a link: a session not in tmux answers a click with a page carrying the reason,
        # and `sessionId` in the line is needed by the status line to mark its own window.
        url = f"http://{CLAUDE_SESSION_SWITCH_HOST}:{CLAUDE_SESSION_SWITCH_PORT}/switch/{row['sessionId']}"
        padded = (_claude_session_switch_link(url, _claude_session_switch_project(name, project),
                                              row['host'], row['pid'], row['job'], row['cwd'], row['account'])
                  + padded[len(name):])
        # The name sits on a dark plate across the whole column, like the "+" button: it is visible
        # where to click; one space inside on each side — the padding (a terminal has none above and below).
        padded = f'\x1b[38;5;252;48;5;235m {padded} \x1b[0m'
        radio = _claude_session_switch_link(url, CLAUDE_SESSION_SWITCH_RADIO, row['host'], row['pid'], row['job'])
        close = _claude_session_switch_link(url.replace('/switch/', '/close/'),
                                            _claude_session_switch_cross(row['sessionId'] in armed),
                                            row['host'], row['pid'], row['job'])
        # "⚑" — move the session to the project of **this** window: the status line substitutes the
        # folder instead of `@PIN_TO@` (its own window context is available to it, not to the server). Three
        # cells between the cross and the radio; the plugin measures the hint zones from the start of the
        # name — the shift does not disturb them.
        pin = _claude_session_switch_link(url.replace('/switch/', '/pin/') + '?to=@PIN_TO@',
                                          _claude_session_switch_pin(row['sessionId'] in armed_pin,
                                                                     row['status'] == 'busy'),
                                          row['host'], row['pid'], row['job'])
        bg = ' bg' if row['kind'] == 'bg' else ''
        host = _claude_session_switch_badge(row['host'])
        # The line begins with an invisible color reset: Claude Code cuts the spaces at the start of the
        # status line, and without it the indent vanished on every line except the highlighted own one.
        # The IDE glyph goes before the name, the state right after it (the width is the same: 3 on the left + 2+8+4).
        lines.append(f"\x1b[0m {close}{pin}{radio} {host}\x1b[0m {padded}  {_claude_session_switch_goal(row.get('goal'))}  {_claude_session_switch_state(color, state, question)}\x1b[0m "
                     f"{_claude_session_switch_tools(row.get('tools') or {})} "
                     f"{_claude_session_switch_spent(row['tokens_in'], row['tokens_out'])} "
                     f"{_claude_session_switch_spent(row['window_in'], row['window_out'])} "
                     f"{_claude_session_switch_pct(row['window_pct'])}\x1b[90m{bg}\x1b[0m"
                     f"  {_claude_session_switch_agents(row['agents'])}"
                     f"{_claude_session_switch_question(question)}")
    # Background work whose owner is closed or hidden sits at the bottom, dim: otherwise the work would vanish from sight.
    for orphan in claude_session_live_orphans(every):
        # The same grid as for a session line: there is no cross, radio button, IDE glyph or tokens —
        # empty cells of their width; "closed"/"hidden" goes in the state column.
        name = claude_session_switch_short(
            f"{orphan['project'] or '—'}: {orphan['title'] or CLAUDE_SESSION_SWITCH_UNTITLED}",
            CLAUDE_SESSION_SWITCH_NAME)
        padded = f'{name:<{CLAUDE_SESSION_SWITCH_NAME}}'
        # A hidden one (alive but without a tab) is a link, like a session line: a click puts it on
        # screen with its own tab. For a closed one there is nothing to show.
        if orphan['state'] == 'hidden':
            url = f"http://{CLAUDE_SESSION_SWITCH_HOST}:{CLAUDE_SESSION_SWITCH_PORT}/switch/{orphan['owner']}"
            url += f"?pid={orphan['pid']}" if orphan['pid'] else ''
            padded = _claude_session_switch_link(url, name) + padded[len(name):]
        # "✖" on a hidden one that has a copy tab: close it entirely — all the hidden copies of the
        # conversation, leaving the visible one alone (`hidden=1`). Two clicks, as on a session line.
        close = '  '
        if orphan['state'] == 'hidden' and orphan['pid']:
            close = _claude_session_switch_link(
                f"http://{CLAUDE_SESSION_SWITCH_HOST}:{CLAUDE_SESSION_SWITCH_PORT}/close/{orphan['owner']}?hidden=1",
                _claude_session_switch_cross(f"hidden:{orphan['owner']}" in armed)) + ' '
        # There is no IDE glyph — empty cells of its width before the name.
        _claude_session_switch_tip_agents(tips, name, orphan['agents'], CLAUDE_SESSION_SWITCH_NAME + 60)
        lines.append(f"\x1b[0m {close}         \x1b[38;5;244m {padded} \x1b[0m"
                     f"{' ' * 2}\x1b[90m–     {_claude_session_switch_copies(orphan):<8}\x1b[0m "
                     f"{' ' * CLAUDE_SESSION_SWITCH_TOOLS_WIDTH} "
                     f"{' ' * 12} {' ' * 12} {' ' * 4}"
                     f"  {_claude_session_switch_agents(orphan['agents'])}")
    if len(sessions) > rows:
        lines.append(f'\x1b[0m  \x1b[90m… {len(sessions) - rows} more\x1b[0m')
    _claude_session_switch_titles_write(tips)
    return '\n'.join(lines)


def claude_session_switch_serve(port: int = CLAUDE_SESSION_SWITCH_PORT) -> None:
    """Raise the switch server on loopback: `GET /switch/<sessionId>`, `GET /new?cwd=…`,
    `GET /pin/<sessionId>?to=<cwd>` (moving the session to the project of the window, two clicks),
    `GET /backend?pid=<claude>&to=<backend>`."""
    http.server.ThreadingHTTPServer((CLAUDE_SESSION_SWITCH_HOST, port),
                                    _ClaudeSessionSwitchHandler).serve_forever()


def claude_session_switch_main(argv=None) -> int:
    """The panel command line: `serve`, `table [--rows N]`, `to <session>`; returns the exit code.

    Search: session panel command line, start the session switch server, session table command.

    Standalone the `tools` column stays empty (no counts provider — a tool must not import the
    core). The core entry `tool_.tool_usage_session_panel` registers the provider and calls this
    same main: that is the documented way to start the panel with the column filled.
    """
    parser = ToolArgumentParser(description='switching Claude Code sessions through tmux')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('serve').add_argument('--port', type=int, default=CLAUDE_SESSION_SWITCH_PORT)
    table = sub.add_parser('table')
    table.add_argument('--rows', type=int, default=CLAUDE_SESSION_SWITCH_ROWS)
    sub.add_parser('to').add_argument('session')
    args = parser.parse_args(argv)
    if args.command == 'serve':
        claude_session_switch_serve(args.port)
        return 0
    if args.command == 'table':
        print(claude_session_switch_table(args.rows))
        return 0
    reason = claude_session_switch_to(args.session)
    print(reason or 'switched')
    return 1 if reason else 0


def claude_session_switch_short(text: str, limit: int) -> str:
    """One line of at most `limit` characters: whitespace collapsed, the cut tail marked with an ellipsis.

    Search: shorten a text to a limit, truncate a session name with ellipsis, one-line cell text.

    The public helper behind every truncated cell of the table (names, questions, agent tips).
    A harness extension's `agent_tip` (`docs/claude_plugin_ext.md`) shortens its lines with it:
    the name is part of the frozen session surface (`docs/ecosystem.md` §4.1) and travels with
    the session machinery when it graduates into its plugin. The old private name
    `_claude_session_switch_short` stays as an alias for the callers that imported it before.
    """
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _claude_session_switch_tmux_of(session_id: str) -> str:
    # The tmux session where the session `session_id` is visible: its own pane or a window into a
    # background session (`job`). What is on screen comes first: there can be many windows into one background session.
    if not session_id:
        return ''
    rows = [row for row in claude_session_live_list()
            if row.get('pane') and (row['sessionId'] == session_id or row.get('job') == session_id)]
    rows.sort(key=lambda row: not row['visible'])
    return rows[0]['pane'].split(':')[0] if rows else ''


def _claude_session_switch_badge(host: str) -> str:
    badge = _CLAUDE_SESSION_SWITCH_BADGE.get(host)
    if not badge:
        return '\x1b[90m ·· \x1b[0m'
    letters, left, right = badge
    return (f'\x1b[1;38;5;16;48;5;{left}m {letters[0]}'
            f'\x1b[48;5;{right}m{letters[1]} \x1b[0m')


def _claude_session_switch_copies(orphan: dict) -> str:
    # "hidden x3" — the conversation has several hidden copies (`/resume` twins, windows into a background one).
    copies = orphan.get('copies') or 0
    return f"{orphan['state']} ×{copies}" if copies > 1 else orphan['state']


def _claude_session_switch_raise(ide_project: str) -> str:
    # The tab is chosen — the IDE window forward: on Wayland only the shell can do it, through the
    # claude-window@local extension (`gnome_window_activate`). The title of the IDE window contains the
    # project name. Without the extension the tab is still chosen, the window stays where it was.
    if ide_project:
        gnome_window_activate(ide_project, 'jetbrains')
    return ide_project


def _claude_session_switch_project(name: str, project: str) -> str:
    # The project at the start of the name is in its own color (bluish gray), then the plate color.
    prefix = f'{project}:'
    if not name.startswith(prefix):
        return name
    return f'\x1b[38;5;110m{prefix}\x1b[38;5;252m{name[len(prefix):]}'


def _claude_session_switch_state(color: str, state: str, question: str) -> str:
    # The state column, 8 cells. The session waits for an answer — a blinking "?" leads: the state is
    # read by eye down the column (the sign after the name was removed — it duplicated).
    if question:
        return f"{CLAUDE_SESSION_SWITCH_BADGE_ASK} {color}{state:<6}"
    if state == _CLAUDE_SESSION_SWITCH_LOOK['ready'][1]:
        # The terminal blinks the "R" itself (SGR 5): the status line redraws once a second,
        # it cannot blink faster than that.
        return f"{color}\x1b[5m{state[0]}\x1b[25m{state[1:]:<7}"
    return f"{color}{state:<8}"


def _claude_session_switch_question(question: str) -> str:
    # The question text — at the end of the line, in orange: its width is its own.
    if not question:
        return ''
    return f"  \x1b[38;5;208m{claude_session_switch_short(question, CLAUDE_SESSION_SWITCH_QUESTION)}\x1b[0m"


def _claude_session_switch_cross(armed: bool) -> str:
    # The closing "✖" (bold — larger than the thin ✕): dim at rest, white on red — armed, waiting for the second click.
    return '\x1b[1;97;41m✖\x1b[0m' if armed else '\x1b[1;38;5;242m✖\x1b[0m'


def _claude_session_switch_pin(armed: bool, busy: bool = False) -> str:
    # " ⚑ " — three cells between the cross and the radio: a space on each side, flush it merged with "○".
    # ⚠ Not the emoji 📌: the IDE terminal (JediTerm, Java2D) does not draw colored emoji — empty cells stand in their place.
    # The color says whether the move is allowed: blue — yes, red — no (the session is working). The table
    # does not know the own project of the window ("already here") — the status line of the window
    # repaints blue into red by `proj=`, so the code of the blue with "⚑" is a deal with it (CLAUDE_SESSION_SWITCH_PIN_OK).
    # An armed move — white on a red background, the same signal as the reddening cross.
    if armed:
        return ' \x1b[1;97;41m⚑\x1b[0m '
    return f' {CLAUDE_SESSION_SWITCH_PIN_NO if busy else CLAUDE_SESSION_SWITCH_PIN_OK}⚑\x1b[0m '


def _claude_session_switch_link(url: str, text: str, host: str = '', pid: int = 0, job: str = '',
                                cwd: str = '', account: str = '') -> str:
    # The parameters of the OSC 8 link do not reach the screen: by `host=` the window brings the sessions
    # of its own IDE forward; by `pid=` the window recognizes its own line. ⚠ Not by `sessionId`: after
    # `/resume` inside a session Claude Code hands the status line the id of the new conversation, while
    # the session file keeps the old one; the process stays the same. `job=` — the window looks into a
    # background session: the background one draws its status line and recognizes its line by this id.
    # `proj=` — the name of the project folder: the window brings the sessions of its own project forward.
    # `acc=` — the subscription account: the window paints the shares of foreign accounts gray (the windows differ).
    # The separators `;`, `:` are not allowed in the values.
    project = os.path.basename(cwd.rstrip('/')).replace(' ', '_').replace(':', '_').replace(';', '_')
    params = ':'.join(part for part in (f"host={host.replace(' ', '_')}" if host else '',
                                         f'pid={pid}' if pid else '', f'job={job}' if job else '',
                                         f'proj={project}' if project else '',
                                         f'acc={account}' if account else '') if part)
    return f'\x1b]8;{params};{url}\x1b\\{text}\x1b]8;;\x1b\\'


def _claude_session_switch_tip_bg(tips: list, name: str, row: dict) -> None:
    # The hint over the "bg" spinner: what is running in the background. The anchor is the name of the
    # line (there is one per line), the zone is the state column: after the name (CLAUDE_SESSION_SWITCH_NAME
    # cells) the right padding of the plate and two spaces, 4 goal cells and two spaces, then 8 state cells.
    items = [f'⏵ {html.escape(desc)}' for desc in row.get('shells') or []]
    label = _claude_session_switch_label()
    items += [f'{html.escape(label)}: {html.escape(agent.get("name") or "")}'
              + (' (queued)' if agent.get('queued') else '')
              for agent in row.get('agents') or []]
    if not items:
        return
    start = CLAUDE_SESSION_SWITCH_NAME + 9
    tips.append({'shown': name, 'full': '<html><b>In background:</b><br>' + '<br>'.join(items) + '</html>',
                 'from': start, 'to': start + 8})


def _claude_session_switch_tools(tools: dict) -> str:
    # The tools column, 9 cells between the state and the tokens: the "⚒" glyph and "runs/finds" — how
    # many project tools the session launched and how many times the search showed it (the `tool_usage`
    # journal). ⚠ "⚒" (U+2692) is one cell; 🔧 and 🛠 are two-cell emoji, they would break the grid.
    # Neither runs nor finds — a gray dash, without the glyph. The width is constant — the grid does not drift.
    runs = _claude_session_switch_tools_count(int(tools.get('runs') or 0), CLAUDE_SESSION_SWITCH_TOOLS_RUNS_MAX)
    finds = _claude_session_switch_tools_count(int(tools.get('finds') or 0), CLAUDE_SESSION_SWITCH_TOOLS_FINDS_MAX)
    if runs == finds == '0':
        return f'\x1b[90m{"–":>{CLAUDE_SESSION_SWITCH_TOOLS_WIDTH}}\x1b[0m'
    # The glyph is flush with the number, all of it to the right; runs are lilac (183), the slash is part
    # of the runs, finds are muted lilac (103). A long number is compressed ('9k+').
    text = f'{CLAUDE_SESSION_SWITCH_TOOLS_ICON}{runs}/{finds}'
    pad = ' ' * (CLAUDE_SESSION_SWITCH_TOOLS_WIDTH - len(text))
    return (f'\x1b[38;5;183m{pad}{CLAUDE_SESSION_SWITCH_TOOLS_ICON}{runs}/'
            f'\x1b[38;5;103m{finds}\x1b[0m')


def _claude_session_switch_tools_count(value: int, limit: int) -> str:
    # The number of the tools column: it fits its width — a plain number; longer — as today: "9k+".
    return str(value) if value < limit else '9k+'


def _claude_session_switch_tip_tools(tips: list, name: str, tools: dict) -> None:
    # The hint over the tools column is this session only: runs, with an error, finds, recipes and the top
    # of tools by runs (the shared one for 7 days was removed: a person has enough of their own). Nothing
    # to say — there is no hint. The zone is 9 cells of "⚒runs/finds" right after the state (the "℞"
    # column was removed on 2026-12-07).
    if not (tools.get('runs') or tools.get('finds') or tools.get('recipes')):
        return
    start = CLAUDE_SESSION_SWITCH_NAME + 18
    text = '<html>' + _claude_session_switch_tools_block('This session', tools) + '</html>'
    tips.append({'shown': name, 'full': text, 'from': start, 'to': start + CLAUDE_SESSION_SWITCH_TOOLS_WIDTH})


def _claude_session_switch_tools_block(title: str, tools: dict) -> str:
    # The count and the top of one part of the tools hint; no runs — that is what it says, without a top.
    text = f"<b>{title}</b>: runs {tools.get('runs') or 0}"
    if tools.get('failed'):
        text += f", failed {tools['failed']}"
    text += f", finds {tools.get('finds') or 0}, recipes {tools.get('recipes') or 0}"
    # Lists by project: the project tools on top, the universal ones (`clacoto`) below — the order is set
    # by `tool_usage_session`. An old count without `projects` is one list.
    groups = tools.get('projects') or {'': tools.get('tools') or {}}
    for project, counts in groups.items():
        if project:
            text += f'<br><b>{html.escape(_claude_session_switch_tools_title(project))}</b>'
        top = list(counts.items())
        for place, (module, count) in enumerate(top[:CLAUDE_SESSION_SWITCH_TOOLS_TOP], 1):
            text += f'<br>{place}. {html.escape(module)} — {count}'
        if len(top) > CLAUDE_SESSION_SWITCH_TOOLS_TOP:
            text += f'<br>… {len(top) - CLAUDE_SESSION_SWITCH_TOOLS_TOP} more'
    return text


def _claude_session_switch_tools_title(project: str) -> str:
    # The heading of the list: the shared layer — "universal", events without a project (old ones) — "other".
    if project in ('clacoto', 'py_modules'):           # the old journal entries are the same
        return 'Universal — Clacoto'
    return 'Other' if project == '?' else f'Project {project}'


def _claude_session_switch_tip_agents(tips: list, name: str, agents: list, start: int) -> None:
    # The hint over the background-work glyph: what the worker does — briefly (the goal of the task, not
    # a prompt), and its question if it waits for an answer. The zones are the glyph cells in the order
    # and width that `_claude_session_switch_agents` draws: the glyph (1), with a question " ?" (+2), a space between.
    working = sorted((agent for agent in agents or [] if not agent.get('queued')),
                     key=lambda agent: str(agent.get('motor') if agent.get('motor') is not None
                                           else agent.get('name') or ''))
    cell = start
    for agent in working:
        width = 3 if agent.get('question') else 1
        text = _claude_session_switch_agent_tip(agent)
        tips.append({'shown': name, 'full': text, 'from': cell, 'to': cell + width})
        cell += width + 1
    queued = [agent for agent in agents or [] if agent.get('queued')]
    if queued:
        items = [html.escape(claude_session_switch_short(agent.get('name') or agent.get('session') or '',
                                                         CLAUDE_SESSION_SWITCH_AGENT_TIP)) for agent in queued]
        tips.append({'shown': name, 'full': '<html><b>Queued:</b><br>' + '<br>'.join(items) + '</html>',
                     'from': cell, 'to': cell + len(f'+{len(queued)}')})


def _claude_session_switch_agent_tip(agent: dict) -> str:
    # The hint on the background-work glyph: the harness extension draws it (`agent_tip` — the subagent
    # plugin has a task card at the place of execution); without the extension — a neutral caption: a
    # number or the first letter.
    text = (claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'agent_tip', agent, default='')
            if claude_plugin_ext is not None else '')
    if text:
        return text
    caption = str(agent.get('motor')) if agent.get('motor') is not None else _claude_session_switch_label()
    text = f'<html><b>{html.escape(caption)}</b>'
    if agent.get('session'):
        text += f" · {html.escape(agent['session'])}"
    text += '<br>' + html.escape(claude_session_switch_short(agent.get('name') or '',
                                                             CLAUDE_SESSION_SWITCH_AGENT_TIP))
    if agent.get('question'):
        text += ('<br><b><font color="#ff8700">Waits for an answer</font></b>: '
                 + html.escape(claude_session_switch_short(agent['question'], CLAUDE_SESSION_SWITCH_AGENT_TIP)))
    return text + '</html>'


def _claude_session_switch_goal(goal: dict) -> str:
    # The goal column, 4 cells between the name and the state — the word of the goal kind: "Loop" (the
    # rounds of `/loop` by `g …`; entries without a kind are it too) or "Goal". The text goes as a hover
    # hint. No goal — a gray dash, like the empty columns.
    if not goal:
        return '\x1b[90m–   \x1b[0m'
    word = CLAUDE_SESSION_SWITCH_GOAL_WORD.get(goal.get('kind') or 'loop', 'Loop')
    # The Goal is reached — a green word: the rounds are over, the goal hangs until it is taken off.
    if goal.get('done_at'):
        return f'\x1b[1;38;5;35m{word}\x1b[0m'
    # A question to a human (the Goal waits for an answer — on the whole goal or on a plan step) — a yellow word.
    if goal.get('asking') or (claude_session_goal_plan_summary(goal.get('sid') or '').get('asks')):
        return f'\x1b[1;38;5;220m{word}\x1b[0m'
    # An alarm (an event happened, a human has not seen it yet) — a blinking orange word.
    if goal.get('alert'):
        return f'\x1b[1;5;38;5;208m{word}\x1b[0m'
    # The pause of a human (`g =`) or of the fuse (the subscription window is busy) — a gray word.
    if goal.get('held_at') or float(goal.get('paused_until') or 0) > time.time():
        return f'\x1b[1;38;5;244m{word}\x1b[0m'
    return f'\x1b[1;38;5;141m{word}\x1b[0m'


def _claude_session_switch_tip_goal(tips: list, name: str, goal: dict, wakeup: dict) -> None:
    # The hint over the goal word: after the name the padding of the plate and two spaces (3) — 4 goal cells.
    start = CLAUDE_SESSION_SWITCH_NAME + 3
    since = time.strftime('%d.%m %H:%M', time.localtime(goal.get('at') or 0))
    text = f'<html><b>{CLAUDE_SESSION_SWITCH_GOAL_WORD.get(goal.get("kind") or "loop", "Loop")}</b> (since {since}):<br>' + html.escape(goal.get('goal') or '').replace('\n', '<br>')
    if float(goal.get('paused_until') or 0) > time.time():
        until = time.strftime('%d.%m %H:%M', time.localtime(goal['paused_until']))
        text += f'<br><br><b>Pause until {until}</b>: ' + html.escape(goal.get('paused_why') or '')
    plan = claude_session_goal_plan_summary(goal.get('sid') or '')
    if plan:
        counts = plan['counts']
        text += (f"<br><br><b>Plan</b>, cycle {plan['cycle']}: done {counts['done']}, in progress "
                 f"{counts['doing']}, ahead {counts['todo']}, dead ends {counts['dead']}, questions {counts['ask']}")
        if plan['criterion']:
            text += f"<br>Criterion: {html.escape(plan['criterion'])}"
        if plan['progress']:
            text += f"<br>Progress: <b>{html.escape(plan['progress'])}</b>"
        if plan['doing']:
            text += '<br>Now: ' + html.escape('; '.join(plan['doing']))
        if plan['asks']:
            text += ('<br><b><font color="#ffd700">Questions to you</font></b>:<br>'
                     + '<br>'.join(html.escape(ask) for ask in plan['asks']))
    if goal.get('asking'):
        asked = time.strftime('%d.%m %H:%M', time.localtime(goal.get('asking_at') or 0))
        text += (f'<br><br><b><font color="#ffd700">Waits for an answer</font></b> ({asked}):<br>'
                 + html.escape(goal['asking']).replace('\n', '<br>'))
    if goal.get('alert'):
        moment = time.strftime('%d.%m %H:%M', time.localtime(goal.get('alert_at') or 0))
        text += (f'<br><br><b><font color="#ff8700">Event</font></b> ({moment}):<br>'
                 + html.escape(goal['alert']).replace('\n', '<br>'))
    if goal.get('last'):
        last = time.strftime('%d.%m %H:%M', time.localtime(goal.get('last_at') or 0))
        text += f'<br><br><b>The last round</b> ({last}):<br>' + html.escape(goal['last']).replace('\n', '<br>')
    # The next round and the frequency under it are the last ScheduleWakeup of the session (a call older
    # than the setting of the goal is not its one); the frequency is its delay, the rounds choose it themselves each time.
    fresh = wakeup.get('stop') is False and float(wakeup.get('at') or 0) > float(goal.get('at') or 0)
    if goal.get('held_at') and not goal.get('done_at'):
        held = time.strftime('%d.%m %H:%M', time.localtime(goal['held_at']))
        upcoming, fresh = f'<b>Pause</b> since {held} — to raise: <code>g +</code>', False
    elif goal.get('done_at'):
        done = time.strftime('%d.%m %H:%M', time.localtime(goal['done_at']))
        upcoming, fresh = f'<b><font color="#00af5f">Goal reached</font></b> ({done}) — to remove: <code>g -</code>', False
    elif fresh:
        left = float(wakeup['at']) - time.time()
        upcoming = (f'<b>Next round in</b>: {_claude_session_switch_span(left)}' if left > 0
                    else f'<b>The next round is late by</b>: {_claude_session_switch_span(-left)} '
                         '— the session is busy or the rounds are not running')
    elif wakeup.get('stop'):
        upcoming = '<b>The rounds are stopped</b> — to raise: <code>l +</code> / <code>g +</code>'
    else:
        upcoming = '<b>Next round in</b>: –'
    every = float(wakeup.get('delay') or 0) if fresh else 0
    text += (f'<br><br>{upcoming}<br>'
             f'<b>Round frequency</b>: {_claude_session_switch_span(every) if every else "–"}')
    tips.append({'shown': name, 'full': text + '</html>', 'from': start, 'to': start + 4})


def _claude_session_switch_span(seconds: float) -> str:
    # The span in words: "1 d 2 h 5 min 30 s"; the older zero parts are dropped. The table is built once
    # in ~2 s — the hint ticks at the same step.
    rest, parts = int(seconds), []
    for size, unit in ((86400, 'd'), (3600, 'h'), (60, 'min'), (1, 's')):
        value, rest = divmod(rest, size)
        if value or parts or unit == 's':
            parts.append(f'{value} {unit}')
    return ' '.join(parts)


def _claude_session_switch_titles_write(titles: list) -> None:
    # The table is built once in ~2 s — the file is rewritten only if the hints changed.
    # A failure of the write does not drop the table: a hint is a convenience.
    path = os.path.expanduser(CLAUDE_SESSION_SWITCH_TITLES)
    text = json.dumps(titles, ensure_ascii=False)
    try:
        with open(path, encoding='utf-8') as handle:
            if handle.read() == text:
                return
    except OSError:
        pass
    try:
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as handle:
            handle.write(text)
        os.replace(tmp, path)
    except OSError:
        pass


# The old private name — an alias of the public helper above, kept for the callers that imported
# it before the surface was frozen (the harness extension's `agent_tip`, docs/claude_plugin_ext.md).
_claude_session_switch_short = claude_session_switch_short


def _claude_session_switch_spent(tokens_in: int, tokens_out: int) -> str:
    # "in/out": the input in blue, the output in orange; the widths are constant — the column does not drift.
    return (f"\x1b[38;5;117m{_claude_session_switch_tokens(tokens_in):>6}\x1b[90m/"
            f"\x1b[38;5;215m{_claude_session_switch_tokens(tokens_out):<5}\x1b[0m")


def _claude_session_switch_agents(agents: list) -> str:
    # The background work of this session — by worker glyphs, the same as in the summary line over the
    # table: the captions are there, here only "whose". The last column has its own width. None — a dash.
    if not agents:
        return '\x1b[90m–\x1b[0m'
    # A space between the worker glyph and the "?": flush, two plates merge into one.
    working = [agent for agent in agents if not agent.get('queued')]
    badges = [_claude_session_switch_agent_badge(agent)
              for agent in sorted(working, key=lambda agent: str(agent.get('motor') if agent.get('motor') is not None
                                                                  else agent.get('name') or ''))]
    # The tasks in the queue — "+N" in orange (215), like "+N" in the summary line over the table.
    queued = len(agents) - len(working)
    if queued:
        badges.append(f'\x1b[38;5;215m+{queued}\x1b[0m')
    return ' '.join(badges)


def _claude_session_switch_agent_badge(agent: dict) -> str:
    # The background-work glyph belongs to the harness extension (`agent_badge`, docs/claude_plugin_ext.md):
    # for example a colored plate of the place of execution. Without the extension — a gray plate: the
    # worker number or the first letter of the name; a human question — an orange "?" as an extra plate.
    badge = (claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'agent_badge', agent, default='')
             if claude_plugin_ext is not None else '')
    if badge:
        return badge
    mark = (str(agent.get('motor'))[:1] if agent.get('motor') is not None
            else (str(agent.get('name') or '?').strip()[:1].upper() or '?'))
    badge = CLAUDE_SESSION_SWITCH_BADGE_PLATE.format(mark)
    if agent.get('question'):
        badge += ' ' + CLAUDE_SESSION_SWITCH_BADGE_ASK
    return badge


def _claude_session_switch_label() -> str:
    # The name of the harness whose subagents the extension shows (`harness_label`); without it — just "bg".
    if claude_plugin_ext is None:
        return 'bg'
    return claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'harness_label', default='bg')


def _claude_session_switch_pct(pct) -> str:
    # The share of the 5-hour subscription window — in yellow; no calibration — a gray dash.
    if pct is None:
        return '\x1b[90m   –\x1b[0m'
    text = f'{pct:.0f}%' if pct >= 1 else ('<1%' if pct > 0 else '0%')
    return f'\x1b[38;5;220m{text:>4}\x1b[0m'


def _claude_session_switch_tokens(value: int) -> str:
    if value >= 1_000_000:
        return f'{value / 1_000_000:.1f}M'
    return f'{value / 1000:.0f}k' if value >= 1000 else str(value)


def _claude_session_switch_log(line: str) -> None:
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_SWITCH_LOG), 'a', encoding='utf-8') as handle:
            handle.write(f"{time.strftime('%F %T')} {line}\n")
    except OSError:
        pass


class _ClaudeSessionSwitchHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path.startswith('/switch/'):
            target = url.path[len('/switch/'):].strip('/')
            pid = (urllib.parse.parse_qs(url.query).get('pid') or ['0'])[0]
            client = self.headers.get('X-Tmux-Client', '')
            error = claude_session_switch_to(target, int(pid) if pid.isdigit() else 0,
                                             client if client.startswith('/dev/') else '')
        elif url.path.startswith('/close/'):
            target = 'close ' + url.path[len('/close/'):].strip('/')
            hidden = 'hidden=1' in url.query
            answer = claude_session_close_click(target[6:], hidden)
            error = '' if answer in ('armed', 'closed') else answer
            target += f' {answer}' if not error else ''
        elif url.path.startswith('/pin/'):
            target = 'pin ' + url.path[len('/pin/'):].strip('/')
            to = (urllib.parse.parse_qs(url.query).get('to') or [''])[0]
            if not to or to == '@PIN_TO@':
                error = 'the status line did not substitute the project folder'
            else:
                answer = claude_session_pin_click(target[4:], to)
                error = '' if answer in ('armed', 'pinned') else answer
                target += f' {answer}' if not error else ''
        elif url.path == '/backend':
            # The backend switch to the right of "+": `pid` is the `claude` process of the pressed window.
            query = urllib.parse.parse_qs(url.query)
            pid, backend = (query.get('pid') or ['0'])[0], (query.get('to') or [''])[0]
            target = f'backend {pid} {backend}'
            error = (claude_session_backend_request(int(pid), backend) if pid.isdigit()
                     else f'there is no pid of a claude process: \"{pid}\"')
        elif url.path == '/new':
            query = urllib.parse.parse_qs(url.query)
            cwd, tmux_session = (query.get('cwd') or [''])[0], (query.get('tmux') or [''])[0]
            # A window into a background session: a background process outside tmux draws the line, it
            # cannot know `tmux=` — the tmux session is found by the window that looks into it.
            tmux_session = tmux_session or _claude_session_switch_tmux_of((query.get('sid') or [''])[0])
            target = f'new {cwd}' + (f' tmux={tmux_session}' if tmux_session else '')
            error = claude_session_switch_new(cwd, tmux_session)
        else:
            self.send_response(404)
            self.end_headers()
            return
        _claude_session_switch_log(f"{target} {self.headers.get('User-Agent', '-')[:60]} "
                                   f"→ {error or 'done'}")
        if not error:
            self.send_response(204)
            self.end_headers()
            return
        body = f'<meta charset="utf-8"><p>{html.escape(error)}</p>'.encode()
        self.send_response(409)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    sys.exit(claude_session_switch_main())
