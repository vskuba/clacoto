# Claude Code sessions as a table and switching by click

A table of Claude Code sessions running on the machine in the status line: a radio button, name, state,
tokens spent. A click on the radio button or the name brings the session on screen — it must live in tmux.

## 1. What it is built from

| Module | What it does |
|--------|-----------|
| `src/clacoto/claude_/session/claude_session_live.py` | live sessions from `~/.claude/sessions/<pid>.json`: name, status, view, tmux pane; the `tools` column comes from a registered counts provider (§3) |
| `src/clacoto/claude_/session/claude_session_tokens.py` | a session's summary by the transcript, with incremental reading: tokens and title |
| `src/clacoto/claude_/session/claude_session_switch.py` | a table with links and a `GET /switch/<sessionId>` server on `127.0.0.1:8797` |
| `src/clacoto/tool_/tool_usage_session_panel.py` | the core entry that starts the panel with the `tools` column wired (§1, §3) |
| `src/clacoto/claude_/session/claude_session_pin.py` | moving a session into the project of the window ("⚑", §28): stop, transcript move, raising with `--resume` |
| `src/clacoto/tmux/tmux_.py` | tmux panes and clients, the process pane, bringing a pane on screen, a new window |
| `src/clacoto/claude_/session/claude_session_host.py` | where a session is visible: PyCharm, PhpStorm, terminal — by process ancestors |

```bash
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_live                 # list
PYTHONPATH=. python3 -m clacoto.tool_.tool_usage_session --live                     # the live table with the tools column (§3)
PYTHONPATH=. python3 -m clacoto.tool_.tool_usage_session_panel table                # table with the tools column — the documented start
PYTHONPATH=. python3 -m clacoto.tool_.tool_usage_session_panel serve                # server with the tools column — the documented start
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_switch table          # table standalone (tools column empty)
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_switch to <sessionId> # switch
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_switch serve          # server standalone (tools column empty)
```

**The documented way to start the panel is the core entry** `tool_.tool_usage_session_panel`
(`src/clacoto/tool_/tool_usage_session_panel.py`): it registers `tool_usage_session_counts` as
the live table's counts provider and delegates to the switch's own main (`serve`, `table`, `to`).
The switch itself is a tool and must not import the core (`tool_`) — started standalone it works,
but the `tools` column stays empty (§3). The systemd unit `claude-session-switch.service` uses
this entry:

```ini
ExecStart=/usr/bin/python3 -m tool_.tool_usage_session_panel serve
```

(with `Environment=PYTHONPATH=<layer root>` as before; the short name resolves through the
transition alias finder). The status-line table builder calls the same entry with `table --rows 99`.

## 2. Statuses

The session itself writes them into its file: `busy` — the model answers ("working"), `shell` — the turn
is over but a background command runs ("background"), `idle` — waits for a human ("waiting"). The `bg` view —
a background session. ⚠ The file outlives a killed session: liveness is checked by `/proc/<pid>`.

On screen "working" — not with a word but with an **equalizer** — four orange (215, like motor 4's plate; the fourth is darker — 173) columns `▁▃▅▇▅▃` in a row, at neighbors the phase is shifted by a step — a wave rolls left to right: the status line (`~/.claude/statusline.sh`) substitutes, a frame — per second (the line is redrawn once a second).
"Background" — two squares `▖▘▝▗` in a row, the second lags by a corner (they run after one another), the first
in the project name's color (110), the second lighter (153); the substitution looks not for the word (a word
can occur in names: «теле**фон**а» — "фон" ("background") inside "telephone"), but for the whole cell — `\x1b[36m` plus the "background" word and 5 spaces.
The table in the file still writes the word — the substitution finds the place by it. Braille — one
cell in any terminal: the column width is topped up with spaces.

Only **visible** sessions (`visible`) enter the table: background (`bg`) ones have no terminal at
all, and a session in a tmux to which no client is connected is alive, but it is not on the
screen — there is nowhere to switch to it. And not a **nested run**: the Agent SDK
(`entrypoint: sdk-*`, the gate reviewer) or a process-child of another live session — its pane
is found by ancestors (the owner's pane), and the table showed a twin of the owner with its title.

## 3. Tokens

Before a session's tokens, right after the state — the **tools** column (9 cells of constant
width — the grid does not drift: the "⚒" icon takes one cell, the emoji 🔧 would take two — and "runs/finds"):
how many of the project's tools the session ran and how many times a search showed it, per the
`tool_usage` journal (`src/clacoto/tool_/tool_usage_session.py`). The core entry
`tool_usage_session_live` hands `tool_usage_session_counts` to `claude_session_live_list` as the
counts provider — the rows come with the column; the module's own CLI prints the table without it.
The panel (server and status-line table) is started through the core entry
`tool_.tool_usage_session_panel` (§1), which registers the same provider before the switch's main
runs — without it the column stays empty.
Runs — lilac (183), finds — muted
lilac (103); long numbers compress into "9k+" (runs from 10000, finds from 1000); neither runs
nor finds — a gray dash without the icon. The session number
into the journal is written by `tool_usage_log` itself from `CLAUDE_CODE_SESSION_ID` — Claude Code puts it in
the commands' environment. The tip above the number — this session only: runs, with an error, finds and
the tool lists **per project**: on top "Project <project-name>" (and other projects), below
"Universal — Clacoto", each — top-10 by runs. Overall statistics for 7 days exist
(`tool_usage_session_overall`), but they are not put into the tip — it was decided to keep it short.

The **recipes** column "℞" was removed 2026-12-07: each assembled recipe now shows itself by the hook
`claude_hook_recipe_show` (below), the counter became superfluous. The recipe count of a session stayed in the tip
above "⚒": "runs …, finds …, recipes …".

Runs are written into the journal at two points: the project dispatcher (`cct`, with an exit code) and the
`PostToolUse` hook on Bash (`hooks/claude_hook/claude_hook_tool_usage.py` → `src/clacoto/tool_/tool_usage_bash.py`):
it parses the agent's command and writes `python3 -m package.module`, imports in scripts
(`from web_.web_shot import web_shot_capture` — the module and the function) and console scripts from the
venv (their project is taken by the script's owner). A module counts as a tool only with a file in
`clacoto` or in the project's `.clacoto/tools/` (in non-migrated ones — and in the former directories) — stdlib and
third-party packages are filtered out on their own. The service modules
of the search and diagnostics themselves (`TOOL_USAGE_SERVICE_PREFIXES`: `tool_.tool_usage*`, `tool_.tool_find*`,
`tool_.recipe.*`) are not counted as runs — diagnostics is not work by tools, and a find is already counted
in `finds`; they are skipped both when writing and when counting, so old journal records are cleaned by the same
rule. ⚠ The hook does not see the exit
code: such runs — "ran", not "passed". ⚠ Before 2026-12-02 there was no hook,
and universal tools did not get into the count at all. Records before a session number do not carry it.

### ℞ Showing an assembled recipe to the human

A human cannot always see the recipe itself: `cct find` and `tool_find_steps` work in Bash,
whose stdout does not reach the terminal. It is split into two points, so each answers for its own: **the search
itself writes the record, the hook shows the human what it has not shown yet** — no parsing of the
output by regexes at all, the hook reads the journal.

- **The search writes the record** (`src/clacoto/tool_/tool_find_journal.py`): every real search — a chain of steps
  (`tool_find_steps`, the project entry without `--flat`) or a flat output (`tool_find --flat`) —
  appends a JSON line to `~/.cache/claude_recipe_show/recipes.jsonl`. Fields: `t` (unix time),
  `session`, `cwd`, `kind` (`chain`|`flat`), `query`, `steps` — the step's `text`, `lexical`
  (the lexical peak), `reranker` and `reranker_score` (or `null`), `reranker_none` (the reranker did
  not believe any candidate), `affinity_moved`; `saved_recipe` — `title` + `similarity`, or
  `null`. The data is taken from what the search has already computed: the reranker is not called a second time.
  `TOOL_USAGE_OFF=1` does not write the journal, a record failure is silent, the file — 0600. To read:
  `tool_find_journal_load(path=None, session='', since=0.0)`.
- **The hook shows it** (`hooks/claude_hook/claude_hook_recipe_show.py`, `PostToolUse` on Bash): the records
  of its own session, fresher than the cursor `~/.cache/claude_recipe_show/cursor-<session>`, prints as one
  JSON field `systemMessage` (up to 8 recipes, beyond — `… plus N`; a recipe — up to 15 lines, the tail
  cut with "…") — the harness shows it in the terminal: the header `Recipe: "<query>"`, one line
  per step (`N. "<step>" → tool ✓`, `↺` — the step was moved by affinity), a flat output has one line
  `Search: "<query>" → tool ✓ (score)`, a 📒 line about a found saved recipe. The reranker
  changed the lexical peak — the peak and its `✓` are yellow, the `→` and the final choice green; it believed
  no one — `→ no fitting tool (score)`. The hook blocks nothing and changes nothing: the exit code
  is always `0`, its own error — a silent skip, parsing without the network and models. The showing
  is one-time: after the showing the cursor is at the time of the last shown one, the next call is silent.
  Registration in `~/.claude/settings.json` (the human edits the file itself):

  ```json
  "PostToolUse": [{"matcher": "Bash|bash", "hooks": [{
    "type": "command", "timeout": 5,
    "command": "/usr/bin/python3 .clacoto/core/hooks/claude_hook/claude_hook_recipe_show.py"}]}]
  ```

  ⚠ The journal and the cursor are foreign files: a broken journal line is skipped, not dropping the show; the cursor
  is written once per show, a record failure is silent. ⚠ Records are written only by the points that print the result
  to a human: the `tool_recipe_show` library and the `--map` branch — do not write the journal.

The coloring of lines — with a blue ANSI code (a reset at the end of each line), the arrow orange, `✓` yellow or
green; a terminal that prints codes as letters — `CLAUDE_RECIPE_SHOW_COLOR=0`. Color does not get
into the journal. For details on the search — `docs/tool_find.md`, §6.6.

Tokens — separately, in the table `in/out` (cyan/orange): **in** = input without cache + cache
write, **out** — what the model wrote. Reading from the cache is not included: it repeats
the context at every step and says nothing about the work.

- ⚠ One answer is written into the transcript by several lines with one `message.id` and
  identical `usage` — without selection by `id` the count comes out many times larger.
- ⚠ Transcripts — tens of MB, the line is drawn once a second: the file is read on from the past
  place (`~/.cache/claude-session-tokens.json`), the first pass is slower.

## 4. Why the click goes through the http server

- ⚠⚠ **The JetBrains terminal gives out only `http://` outward.** Your own scheme
  (`claude-session://`, registered through `xdg-mime`) does not open from it silently — checked by a click; `xdg-open` on
  the same link works. Therefore the click → browser → server on the loop → tmux.
- The answer to a successful click — `204 No Content`; a refusal — a page with the reason (the session is not in tmux,
  no tmux client), otherwise "the click did nothing" silently. The link is at every line —
  and at sessions not in tmux: by the `sessionId` in it the status line marks the radio button of its own window (`○` → `◉`)
  (the table is common for all windows, built once per machine).
- ⚠ The tmux pane knows only `pane_pid` (the shell), and Claude is its child: the pane
  is searched by climbing up through the parents in `/proc`.
- ⚠ Outside tmux `switch-client` is obliged to name the client (`-c`): an external process
  has no "current" one. The most recently active is taken.

## 5. A session not in tmux — a JetBrains tab

The session is not in tmux, but is opened by a separate JetBrains terminal tab — the switch
selects that tab. You need the **Claude Tab Switch** plugin (an IDE plugin from the harness wrapper's repository,
build and install — `./build.sh`, then an IDE restart):

| Module | What it does |
|--------|-----------|
| `src/clacoto/claude_/session/claude_session_transcript.py` | the path to the session's transcript |
| `src/clacoto/jetbrains/jetbrains_tab.py` | `GET /api/claude-tab?title=…` to all IDEs on ports 63342… — to select a tab |
| `src/clacoto/gnome/gnome_window.py` | bring a window forward by title — through the GNOME extension `claude-window@local` |

- The tab is searched **by the title**: Claude Code puts it into the tab header itself. The connection with
  the process is deliberately not searched — the terminal's internals change from IDE version to version,
  and tool-window tabs are a stable platform interface.
- ⚠ The title is compared without leading icons (`✳`, the spinner); a long one — by its beginning,
  if the tab stores it with `…`. Two sessions with one title — the first is chosen.
- The plugin additionally intercepts opening links `127.0.0.1:8797/switch/…`: if the terminal
  opens them through the IDE platform, the browser does not open at all.
- ⚠ Without the plugin the IDE answers to the address with 404 — that is "there is no tab", not an error.
- `python3 -m clacoto.jetbrains.jetbrains_tab list` — which tabs the plugin sees in each IDE.
- **The hover tip** (plugin 0.9, `ClaudeTabHover`). The terminal has no `title` attribute, and an OSC 8 link does not carry the tip text. Therefore the table builder writes
  `~/.cache/claude-session-titles.json` — `[{shown, full}]`, "text on screen → tip"
  (`CLAUDE_SESSION_SWITCH_TIPS`) — and the plugin puts a tip over this text (`full` —
  HTML: Swing lines wrap only by `<br>`). The "ℹ" icon in **your own** line in place of ✖
  (`statusline.sh`, blinks once per second, 75 ↔ 25) — the tip about the prefixes `t` and `d`.
  The "background" spinner — a tip "In the background:" with descriptions of the background commands
  running (`shells` from `claude_session_tokens`: `run_in_background` → `backgroundTaskId` → `<task-notification>`;
  ⚠ ones started before the process start are filtered out — after `/resume` numbers without a notification
  remain) and background subagents. The spinner frames change, so a pair carries a `from`/`to` zone
  — cells from the start of the line's name. The motor number in the subagent column — a tip with the number,
  the card's name and briefly its goal (up to 160 characters, not the prompt) and the question, if the subagent waits;
  over "+N" — tasks in the motors' queue. The goal column — the goal-type word between the name and the state:
  **Loop** (`l <text>`, without an end) or **Goal** (`g <text>`, with an end: works without stopping — the `Stop` hook
  `claude_hook_session_goal_stop` does not release the turn until there is `done` (the word greens),
  a question `ask` (the word yellows, a human answer removes it) or a pause the Goal took itself,
  assigning a round with `ScheduleWakeup`; technically — a Loop until full achievement). A long Goal goes
  **by a plan** (`claude_session_goal_plan`, `~/.cache/claude-goal/<sessionId>.plan.json`):
  a tree of directions and steps (`todo/doing/done/dead/ask`), `next` picks a step, a question
  holds only its node (`WAIT` — when all open ones wait), the `tried` registry does not allow
  repeating, an exhausted plan → `RETRO`: the retrospective archives the plan, cycle N+1 builds
  a new one from the retrospectives and dead ends. A step — active work with an end only: a node the
  round (`next --round`) gives more than three times without a state change — `STALE`, it is closed and
  the building goes on (⚠ this way "passive watching" held a goal in a circle for a day without a new
  search). An answer in the `AskUserQuestion` window also stops the blinking: the goals hook stands also on
  `PostToolUse` of this tool. Voluminous steps — to background subagents (`fanout` over
  independent nodes). The tip over "Goal" — the cycle, the node count, the criterion, progress, the current
  step, questions to a human; there are questions — the word is yellow. `l -`/`g -` removes, `l +`/`g +` raises
  the rounds, `l =`/`g =` — a pause: the goal stays, the rounds stand until `g +` (the word is gray, the state "waiting",
  the raise after a reboot does not wake it), and the cards of background subagents whose answer the session
  waits are unassigned from the motors by the point `board_cancel_session` of the harness adapter — otherwise the session
  stands, and the motors spin idle (`claude_hook_session_goal` → `claude_session_goal`,
  `~/.cache/claude-session-goals.json`; a record without a kind — Loop). The tip over the word —
  the text, the last round, "Next round in" and under it "Round frequency" (the last
  `ScheduleWakeup` from the transcript). The work — the built-in `/loop` without an interval:
  the hook gives the model the round's text (`claude_session_goal_loop`: check the goal stands →
  records of past rounds → a step, voluminous — to subagents, logs — `Monitor` → the `note` result → assign
  the next round itself). The course of work — in `~/.cache/claude-goal/<sessionId>.md`, not in
  the conversation. A goal event — `note --alert`: a notification, the word blinks orange, the tip
  "Event"; the rounds go on, the alarm goes out from any human message into the session.
  `g +` raises the rounds by the saved goal; the raise after a reboot
  (`claude_session_restore_run`) sends it itself. The fuse: a round starts with `round`
  (`GO` / `PAUSE <sec> <why>` / `STOP`) — the account's 5h window is 70%+ occupied (the week —
  90%+) by the freshest `rate_limits` snapshot of the same account — the round does not work, it sleeps
  until the reset; the word is gray, the tip says "Pause until …". ⚠ The tips on
  session names were removed at a human's request. ⚠ "ℹ" (U+2139) is narrow; "ⓘ" of an "A" width would break
  the grid. ⚠ A terminal outside the IDE (bare tmux) will not show the tips.
  - ⚠⚠ The session tabs are the **classic JediTerm terminal** (`JBTerminalPanel`), not the new
    editor-based one: text is in the pane's buffer, there is no document. The editors' mouse
    listener (`editorFactoryMouseMotionListener`) does not see them at all — four builds were spent on this.
    Therefore the listener is common for the whole application (`AWTEventListener`), the cell under the cursor
    is computed by the hidden `TerminalPanel.panelToCharCoords` (by reflection, accounts for scrolling),
    the tip is put on the component that received the mouse — Swing shows it only there.
  - The new terminal is also supported: an editor over `TerminalOutputVirtualFile` (⚠ it has a file,
    though not from the disk), a tmux window — an editor without a file.
- A session in tmux, and tmux is open in a JetBrains tab: after switching the pane, the tab
  itself is also selected — its header by that time already carries the new pane's title
  (`set-titles-string "#T"` in `~/.tmux.conf`). No such tab — not a refusal.

## 6. The "+" button — a new session

Under the table — `+ new session`: a link `127.0.0.1:8797/new?cwd=<the window's project folder>`.
The folder is stitched in by each window's status line itself — the table is one per machine, but the projects of
the windows differ. The server calls `jetbrains_tab_new`, the plugin opens a terminal tab with
the command `bash -ic 'claude; exec bash -i'`: an interactive shell pulls in PATH
(claude under nvm), after leaving Claude the tab stays with the shell.

- The tab opens in the IDE where the project of this folder is open (all IDEs are asked strictly,
  `strict=1`); none recognized the folder — in the first live IDE, in the project last in focus.
- The window where "+" was pressed is itself in tmux (the status line adds `&tmux=<session>`, the name —
  `tmux display -p '#S'`): the new session is **a window of this tmux session** (`tmux_window_new`),
  it is immediately on screen in the same tab; the radio button returns the previous one. Thus one terminal
  tab changes content, rather than multiplying tabs.
- ⚠ A window into a **background** session (`claude --bg`) is also in tmux, but its status line is drawn
  by the background process outside tmux: `$TMUX` is empty there, and "+" opened a new IDE tab. Such a line
  sends `&sid=<session>`, and the server finds the tmux session by the window that looks at it
  (the line's `job`, visible on screen — the first).
- ⚠ An already started session cannot be moved within tmux: a process cannot be replanted to another terminal.
  The "one tab" scheme — for sessions started through `claude-tmux`.

## 7. The title in the table and an ordinary click

- In the name column — the **session's title**, the same as in the tab header (`custom-title`,
  otherwise `ai-title`); until the model gave it — a service name (`otherai-07`). The title
  is collected by the same incremental pass as the tokens: rereading transcripts entirely
  once per 2 s is expensive.
- **A click without Ctrl** — only inside tmux: `~/.tmux.conf` hangs on `MouseDown1Pane`
  the check `#{mouse_hyperlink}`; the sessions server's link — tmux calls it with `curl` itself, past
  the browser; any other click — as by default. ⚠ Outside tmux Ctrl+click requires the JetBrains
  terminal itself, and the link goes through the browser.

## 8. The "where open" column

PyCharm, PhpStorm, … — `src/clacoto/claude_/session/claude_session_host.py`: the ancestors of the session's process
(`proc_ps_ancestors`), the application — by the ancestor's executable path
(`/snap/phpstorm/733/bin/phpstorm` → PhpStorm). ⚠ A session in tmux is a descendant of the tmux server,
not the IDE: the ancestors of tmux's **client** of its session are looked at (`tmux_clients`).

In the table the application is an **icon** under the JetBrains logo: two letters on a plate with a gradient of
two brand colors (PyCharm — `PC` green→yellow, PhpStorm — `PS` purple→pink);
the status line does not show pictures. Not recognized — a gray `··`.

## 9. Order: first your own IDE

The table is one per machine, but the order is the window's own: sessions of the same IDE as the window — on top,
from other IDEs — at the bottom; inside a group — as it was (working, background, waiting).

- The line's application is hidden in its link by OSC 8 parameters `host=PyCharm:pid=123` — they do not reach
  the screen. The window's status line finds its line by `sessionId` **or by the process** (`pid=` — the status line's own nearest `claude` ancestor), takes its `host=`
  and rearranges the lines with `awk`.
- ⚠⚠ One `sessionId` is not enough: after `/resume` inside a session Claude Code gives the status line the id of the **new**
  conversation, and the session file `~/.claude/sessions/<pid>.json` stores
  the former one. The own line was not found — there was neither `◉` nor rearranging. But the process is the same.
- ⚠ The cut to 50 lines — **after** the rearranging, in the status line (the table is built
  in full, `--rows 99`): otherwise your IDE's sessions would go into "… plus".
- The zebra — there too, on output: the background of all lines 235 (like the name plate), every second after
  your own — 236. ⚠ The color — from 256 colors, not RGB: tmux substituted `48;2;…` with the nearest from the palette,
  and the "barely visible" background came out bright gray.

## 10. The subscription window's share — in yellow

What percent of the **5-hour window** of the subscription a session cost — the same calculation as for
the subagents' savings: the session's price-weighted tokens (**with cache reading** ×0.1) / the price
of 1% of the window (calibration — by the `calibrate` point of the harness adapter).

- Calibration — by the session's own account (its `rate_limits` snapshot): the price of a percent differs
  between accounts.
- ⚠ An estimate, not an Anthropic bill — all the caveats of the subagent estimate stand. A session longer than the window
  can gather over 100%: that is its price in windows, not the occupancy of the current one.
- There is no calibration yet (the window occupied less than 10%) — a gray dash.
- ⚠⚠ A snapshot with an **expired** window (`five_hour.resets_at` in the past) is not counted — neither for
  calibration nor for the window's start. A session that has not gone to Claude for long holds the limits of its
  last request; the count "from that window's start until now" gave the price of 1% ×11 (84 million units
  per 48%), and right after the window's reset all shares showed "<1%".

## 11. The session's subagents

The last column — background subagents working **now** on this session's tasks:
**the icons of their motors** (a digit on a plate, each motor has its own color). The line is given
by the harness adapter: clacoto itself keeps a null adapter — the column is empty, the table does not break; a live
adapter is brought by an add-on plugin depending on clacoto (an example — `clacoto-dsh`: by the board of its own cards). The same icons
stand in the line with the number of occupied motors before the work's caption — the digit and color connect
the work with the owner session; several motors — several icons; none — a dash.

- **The queue**: this session's tasks waiting for a free motor — `+N` behind the icons, in the color of
  motor 4 (215). Whose — by the card, as for the working ones; in the `agents` list they are marked
  `queued` and without a motor.
- The card's owner is the one who is waiting for its answer now (the mark is rewritten by every new
  task into the card), otherwise — the one who started it (the mark is put once).
- ⚠ A task given to a subagent past the adapter (by hand into a harness window, a direct host call)
  leaves no trace — the table counts the previous one as owner.
- ⚠⚠ The harness host lingers — the poll is waited no longer than 3 s (`CLAUDE_SESSION_LIVE_AGENTS_WAIT`,
  a background thread), then — the past successful answer from `~/.cache/claude-session-agents.json`
  (up to 2 min). Without a ceiling the requests to the host (10 s each) did not fit into the status line's
  `timeout 8`: the **whole** table froze — and a new name `t …` did not appear in it.
- ⚠ The host fell — the column empties for everyone, the table does not break. A card without an owner comes out
  as a gray line "nobody's"; who started it — the adapter's own owners registry.
- The add-on plugin's specifics (motor icons, board routes, the owners registry) —
  in the plugin's own documentation (an example — `clacoto-dsh` in its own repository).

## 12. One command — the harness wrapper

A new session is started by **the harness wrapper**, not a bare `claude`: in it the answers to
questions reach the human, rather than being lost in the terminal. A wrapper started by a human
from an ordinary terminal leaves into tmux itself (`tmux_session_enter`): the `cc` session is free —
a window in it; occupied by another terminal — its own `cc-2`, `cc-3`, … (otherwise a mirror). It does not leave:
already in tmux, `-p`, pipe roles, without a terminal. The concrete wrapper and its commands — at
their harness (an example — `clacoto-dsh` in its own repository).

- ⚠ There can now be several tmux sessions (a tab per session): `tmux_focus` takes the client
  who is **already showing** the target session. ⚠⚠ Without such a client, someone else's is no longer
  reassigned (`steal=False`): a reassigned tab carried its own session off the screen — that lived
  on without a tab, "hidden", and seemed closed. Instead, the IDE plugin opens a
  **new tab**, attached to the target session (`jetbrains_tab_attach`, the address
  `/api/claude-tab/attach`, in it `tmux attach -t =<session>`). There is no plugin with this address
  (the old one answers 404) — the former behavior, someone else's tab.
- A click **inside tmux** knows its tab: the mouse binding sends the header
  `X-Tmux-Client: #{client_name}`, and the session opens **in the same tab**: its tmux
  window **moves** into the tab's tmux session (`move-window`), like a window from "+". ⚠⚠ Not
  `switch-client` of the whole tab: it can have several window-sessions, and all of them stayed
  off screen ("hidden"). A new IDE tab — only for a click not from tmux.

## 13. "✕" — close the session

Before the radio button — a dim bold `✖` (`src/clacoto/claude_/session/claude_session_close.py`, the address
`/close/<sessionId>`). **Two clicks:** the first arms (the cross is white on red), the second within
10 s closes; no second one — the arming goes out. The cross is tight to the radio button —
one slip should not be enough. **Your own line has no cross:** your session cannot be closed from here,
it is in the table always — the status line cuts the `/close/` link out of its own line.

- To close — to finish the process, **not to erase**: the transcript stays, `claude --resume`
  returns the session. In tmux — `tmux_pane_kill` of its pane; in an IDE tab — SIGTERM
  to the `claude` process, the wrapper leaves after it, the tab stays with the shell.
- The arming is visible in a second or two — the table is rebuilt by the status line's background.
- A **hidden** line (§21) has its own "✕" (`/close/<id>?hidden=1`, arming `hidden:<id>`): **all hidden**
  copies of the conversation close, the visible copy of the same conversation is untouched. ⚠ By one
  `sessionId` the twin is indistinguishable from the visible one — without the sign it would be the one that closed.

## 14. The questions of sessions

A session stands and waits for input — in the state column a blinking orange `?` and "question",
at the line's end the reason; such sessions — first. The sign is — **the status in the session file**:
`status: waiting`, the reason in `waitingFor` ("input needed"). Claude Code rewrites it
instantly, like "working"/"waiting"; judging by `input needed` — both for a question and for a resolution.

- ⚠⚠ **Not by the transcript.** The line with `AskUserQuestion` Claude Code appends to the
  transcript **together with the answer**, and its timestamp — the time of the question. A run in hindsight
  therefore "finds" the question, but live its line is not in the file yet: measurement — 30 polls
  in a row `waiting` in the session file and not a single question in the transcript.

## 15. A subagent waits for an answer — a blinking "?"

A background subagent asked the human (`ask_user_question`) and stands — behind the digit of its motor
a `?` on an orange plate: both in the line with the number of occupied motors, and in the subagents column.
The sign waits through the harness adapter; the add-on plugin (an example — `clacoto-dsh`) keeps it — in the tail of the working
card's journal: a `tool/call`
`ask_user_question` without a `tool/result` with the same `callId`.

- The status line does the blinking: on odd seconds plate 208 dims to 238 (the terminal does not know SGR 5).
  The Claude session in `waiting` is marked with the same sign — it blinks too.
- ⚠⚠ Not by the `userQuestions.active` projection: the cards' list — a cache up to 60 s, and on a live
  card waiting for an answer, the question was not in it. The journal of one card — tenths of a second,
  only the working ones are looked at (no more than the number of motors).
- Subagents have no permission requests: the cards' access mode — `danger-full-access`.

## 16. A window into a background session

A background session's `/resume` (`kind: bg`) from inside an ordinary one: Claude Code keeps its own
empty session in the window (its `sessionId` — in the process file), and a background one leads the work; **the status
line for the window is drawn by the background process** (`claude.exe`, not `claude`) and passes it the background's id.

- The window's line takes the background's name, state, tokens, window share and subagents, and carries in the
  link `job=<background id>` — by it the window's status line recognizes itself.
- ⚠ The window's connection with the background — **by the title** (the window pane's header = the background's title, both
  are set by Claude Code): the window is connected to the background sessions' managing process
  (`/tmp/cc-daemon-*/control.sock`), and which exact one it looks at is not visible by the socket.
- ⚠ The status line finds its own process by the name `claude*`: the background one is named `claude.exe`.

## 17. The name: "Project: title"

Before the title — the session's project (its folder's name) in its own color: "MyApp: …",
"OtherAi: …". A fresh session without a title — "New session", not a service name
(`myapp-61`). The name column — 80 characters, the project — up to 32.

## 18. Order: your project, your IDE, a foreign IDE

In every window on top — the sessions of **its project**, then the other sessions of **the same IDE**,
then — of **another IDE**; inside a group — alphabetically by "project: name". The alphabet is set
by the table, the groups are laid out by the window's status line by the link parameters of its own line
(`proj=` — the project folder's name, `host=` — the IDE), not touching the order inside a group. The cut to
50 lines — after the layout (it was 13 — it hid sessions when there were 15+).

## 19. Which IDE tab to choose

- The tab is searched by the **actual header**: for a session in tmux — by the title of its pane now
  (`tmux_pane_title`), otherwise — by the session's title; a session without a title has the header "Claude
  Code", and among identical tabs the tab of the **session's project** is taken.
- ⚠ A tab's header is shortened and **in the middle** too ("IT…projects platform…"). The matching
  is on the `jetbrains_tab_select` side (by the plugin's tab list, comparison by the beginning and the
  end around the "…"), the exact name of the found one goes to the plugin: an edit without a rebuild and
  an IDE restart.

## 20. A window of another IDE — forward (Wayland)

On Wayland a program cannot raise neither its own window nor a foreign one: the plugin's `ProjectUtil.focusProjectWindow`
selects the tab, but the other IDE's window stays behind; the IDE windows are native Wayland,
`xdotool` does not see them. The shell raises it: the GNOME Shell extension `claude-window@local`
(lies in the harness wrapper's repository, D-Bus `Activate(title, class)`), the call —
`src/clacoto/gnome/gnome_window.py`. After the tab choice the server raises the window with the class `jetbrains`
and the project name in the title.

- ⚠ A new extension the shell on Wayland sees only after logging out of the session and in
  anew: `install.sh` of this extension, then `gnome-extensions enable claude-window@local`.
- No extension — the tab is selected, the window stays in place; there is no refusal.

## 21. Hidden sessions and motors without a visible owner

A session is alive in tmux, but no tab shows it (the tab was closed, the IDE
restarted) — at the bottom a line "hidden" (`hidden` in `claude_session_live_list`). A click
brings it out with its tab (`/switch/<id>?pid=<process>` — exactly this copy). Not a line:
a hidden twin of a conversation opened in another tab, and an empty session without a title; several
hidden copies of one conversation — one line "hidden ×N". ⚠ Without these lines after an IDE restart
sessions were not found and reopened with `/resume` — that is how twins bred.


A subagent works, but its owner is not in the table: the session is **closed** (no process — its
subagents finish up) or **hidden** (background, in a disconnected tmux). Such motors — at the bottom of
the table as a dim line "project: owner title (closed|hidden)" with the icons
(`claude_session_live_orphans`). The line of a **hidden** one — a link `/switch/<owner>`: a click brings
the session on screen with its tab (§12); a closed one has no link. The name — the same as the owner's
line had (its own `t …` is stronger than the transcript's title), otherwise the session at the bottom came out under
a different name and seemed new. The project and title — the owner's: a closed session's project —
by the catalog of its transcript (`claude_session_transcript_cwd`: the slug is compared with the slugs of
real folders). ⚠ Not the subagent card's folder — that is its working one (`scratchpad/…/t4`,
a repo copy).

## 22. Your own name: `t …`

The message `t Links in the status line` in a session — its name (the `UserPromptSubmit` hook
`hooks/claude_hook/claude_hook_session_name.py`, the storage `claude_session_name`). The hook **does not
let the message to the model** (`decision: block`) — shows "Session name: \"…\"".
The name is stronger than Claude Code's title. Lowercase `t` and a space: an uppercase "T" — an ordinary
sentence start. The keys — the `session_id` from the hook's input and the `claude` process (after `/resume`
the ids diverge).

- Your own name is visible in the **terminal tab header** too. The header is built by tmux
  (`set-titles-string` in `~/.tmux.conf`) from the pane option `@claude_name`, which the table
  builder sets (`tmux_pane_label`). The Claude Code work icon (✳/⠂) from its title
  stays ahead. ⚠ Claude Code itself does not learn the name: the pane title (`#T`) stays
  its own, and windows into a background session still converge with it by it.

## 23. "Ready" — worked without a glance

The session worked (`busy`, `shell`, `waiting`), finished, and nobody looked at it — in
the state column a green "Ready" with a blinking "R" (`claude_session_ready`; the JetBrains terminal does not show the blinking sign SGR 5, so the status line itself
repaints the "R" once a second: bright green ↔ dark green (28), the line is not redrawn more often). A glance — a click on it in
the table, a human prompt in it (the same hook), its tmux pane on screen (`shown`: the active
pane of the active window in a session with a client). Its own window "Ready" does not write — the status line
changes it to "waiting".
- ⚠ An IDE tab not in tmux cannot be recognized as "on screen": such a session stays "Ready" until
  someone clicks it or writes into it.

- The share — the spend in the **current** 5-hour window only (baskets by 10 minutes, `buckets`).

## 24. Tokens: per session and in the current window

Two columns `in/out`: the first — for the whole life of the session (the terminal), the second — in the **current**
5-hour subscription window (the baskets `buckets_in`/`buckets_out` from `resets_at` − 5 h). Behind them —
the window's share. Nobody worked in the session's window — `0/0`.

## 25. Shares of different accounts

A machine can have sessions of **different accounts** (`/login`), each with its own 5-hour window:
summing their shares is like the charges of two batteries, a sum over 100% — not a counting error. Inside
an account the shares converge with its occupancy (measurement: 29.4% + 4.8% at a 36% window).

The account of the line — a label by the weekly window's reset (`account`, a drift allowance 4 h), in
the link — `acc=`. ⚠ Not a day: a daily allowance glued two accounts with resets 9 h
apart (windows 48% and 96%). The calibration held its allowance
longer — the account took the neighbor's price of 1% (×15), and the shares in the table fell to "<1%". The window's status line colors the share of a
**foreign** account gray, of its own — yellow.

## 26. Shift+Enter in tmux — a newline

The JetBrains terminal (the libghostty engine) sends Shift+Enter as a separate key
(`ESC[27;2;13~`), tmux recognizes it (`S-Enter`), but **gives the application in the pane a plain
`\r`**, until it itself asks for extended keys. Claude Code does not ask — and
Shift+Enter in tmux sent the message instead of a newline. In `~/.tmux.conf`:

```tmux
set -s extended-keys always          # do not wait for the application's request
set -s extended-keys-format csi-u    # ESC[13;2u — this form Claude Code understands
```

- ⚠ `always` acts only on **new** panes: the keyboard mode — a pane's state,
  set at its creation. Already open ones get it on by the application's request, and it can be
  submitted from outside — write into the pane's tty, tmux reads it as a program's output:
  `for t in $(tmux list-panes -a -F '#{pane_tty}'); do printf '\033[>4;1m' > $t; done`.
- What actually comes from the terminal and what goes into the pane — the tmux server's journal:
  `kill -USR2 <server pid>` turns it on and off (`tmux-server-<pid>.log` in the server's working
  folder); the lines `complete key` and `input_key_vt10x`.
- A side effect: in bare bash inside tmux Shift+Enter prints `[13;2u`.
- Did not work — Ctrl+J: a newline that passes through tmux without settings.

## 10. The backend switcher to the right of "＋"

`○ Claude ● Qwen4` on the button's line — this window's backend; a click — `GET /backend?pid=<claude>&to=<name>`.
The server passes the request to the harness wrapper (`src/clacoto/claude_/session/claude_session_backend.py`:
a label file under `~/.cache/` by the wrapper's pid + `SIGUSR1`), and it restarts `claude`
on the new backend with `--resume` of the same conversation. What the backend names mean — only
the wrapper knows; the add-on plugin (an example — `clacoto-dsh`) has it in its `src/backend/backend_switch.py`.

- It is drawn only if there is a backend label in the line's environment — the manual
  session's wrapper sets it; a bare `claude` and pipe roles have no switcher.
- ⚠⚠ The signal — only to a wrapper whose `claude` has this label in the environment: a wrapper without
  a `SIGUSR1` handler by default is killed together with the session.
- The width for right alignment — `stty size` of the `claude` process's terminal: the status line's stdout
  is not a terminal.


## 27. Returning sessions after a reboot and closing the IDE

A reboot puts out all sessions at once; closing the IDE does not put them out (they live in tmux), but the tabs
disappear. `src/clacoto/claude_/session/claude_session_restore.py` returns them:

- **The snapshot** — every table build (`claude_session_switch_table`) marks the sessions open
  **in tabs** (`visible`), in `~/.cache/claude-session-snapshot.json`: the conversation's id, folder, name, IDE (`host`), when last seen. Hidden copies are not marked:
  they are not returned into tabs.
- **The set "was in tabs"** — marks no earlier than 2 min before the freshest among
  the sessions that are not in tabs right now. On a break or closing the IDE all disappear
  at once and land in the window; one closed by hand drops out — its mark ages. ⚠ The freshest — among the
  **not visible** ones: a new tab opened after the IDE start would otherwise shift the window, and
  the old set would drop out.
- **A reboot** — the harness wrapper at start (in background): no other live sessions
  exist — the set's sessions are raised, each as a tmux session `cc-restore-N` with
  `claude --resume <id>` in its own folder. Once per break: a mark
  `~/.cache/claude-session-restore.stamp` (5 min). ⚠ The `claude`'s own flags — after `--`:
  without the separator the wrapper takes `--resume` for itself, answers "unrecognized arguments",
  and the tmux session closes silently.
- **The tabs** — at every wrapper start the set's live sessions without a tab open as
  tabs in the IDE where their project is open (`jetbrains_tab_attach`, `strict_only`) — one
  tab per tmux session (it can have several window-sessions). Closed and opened the IDE,
  opened a terminal — the tabs returned; two IDEs — each takes its own, when a terminal was opened
  in it. There is no IDE with the project — the session waits "hidden" (a click brings it out).
- The journal — `~/.cache/claude-session-restore.log`. The switch — in the wrapper's environment.

```bash
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_restore list          # what we would raise
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_restore run --force   # raise by hand
PYTHONPATH=. python3 -m clacoto.claude_.session.claude_session_restore attach        # return tabs to the living
```

**A motor without an owner** — a card was started without an owner record (happens with adapter checks):
it does not disappear, but goes at the bottom as a gray line "nobody's" with the task's caption.
Otherwise — the line with the number of occupied motors above the table, and in the subagents column two icons.

## 28. "⚑" — move a session into this window's project

Between the "✖" and the radio button — `⚑` (`src/clacoto/claude_/session/claude_session_pin.py`, the address
`/pin/<sessionId>?to=<cwd>`). The move — where **the window looks**, where the icon stands: the table
is one for all windows, it does not know the folder — in the link a label `@PIN_TO@`, and each window's status line substitutes its own (url-encoded)
instead of it. **Two clicks, like the ✖:** the first arms (the icon whitens on red), the second within `CLAUDE_SESSION_PIN_WINDOW`
seconds moves; no second one — the arming goes out on its own. The icon — three cells between the cross and the radio, a
space on each side (tight it merged with the "○"); the tip zones are measured from the name's start and do not depend on the shift. ⚠ Not the emoji `📌`: the IDE terminal (JediTerm) does not draw colored emoji —
in tmux the pin was there, in the IDE two empty cells stood in its place.

- We move **with history**: the session's process is finished properly by the ✖ (`claude_session_close_stop`)
  and we wait until the pid really disappears (`CLAUDE_SESSION_PIN_WAIT`) — a live one would append
  the transcript into the old folder after the move. Then `~/.claude/projects/<slug(old)>/<sessionId>.jsonl`
  and the neighboring folder `<sessionId>/` (the subagents' journals) move into `<slug(new)>/`, and the session
  is raised there with `--resume <sessionId>` — by the order of §27, with the first line `g +`, if the goal
  was live (a moved one is not woken by the move).
- Refusals: no session among the live ones; no destination folder; the session is **already in this project** (paths
  matched after normalization); the session is **busy** — the move after the turn's end; the destination project
  already has files of this id — **we never overwrite**; the process did not die within the wait — the files are not
  touched. All — before the first irreversible step; the files' move — the last rung, it has no
  reverse paths.
- Failed to raise (tmux did not open) — the reason with the link `claude --resume <sessionId>`:
  the files are already in the new project, the human will raise them themselves. There are no half-transcripts.
- A raised session — a new line of the table: its pid and its id (`--resume` gives a new one). The
  old line disappears together with the old process — §27 by the same order.

## Goals' memory

The common memory of this machine's agents — all goals, projects and background subagents: facts about entities
("bounty.example — fake, no payouts") and lessons, so a second agent does not step on the first one's rakes.
The module — `claude_session_goal_memory`, the data — one SQLite file
`~/.local/share/claude-goal/memory.sqlite` (not `~/.cache`: memory is not one-time).

- **Search** is mixed: exactly by the entity key (`check bounty.example`; an address is normalized to a
  domain), by meaning (multilingual MiniLM vectors in the same base, cosine by brute force — records are
  hundreds, no Qdrant server needed) and by words (FTS5, by the word's start). The threshold is low (0.27):
  MiniLM distinguishes weakly, missing a rake is dearer than a spare line; the score is visible to the agent.
  ⚠⚠ English only and lowercase: the text, tags, key, goal and queries are lowercased, Cyrillic is rejected. ⚠ Rephrasings are not always found — the reliance is on
  the entity key and tags.
- **Duplicates** do not breed: the same key and meaning above 0.85 — the record is updated, the tags
  are merged, the source goal is kept, the counter grows.
- **Who writes and reads** — the rules in the Goal's text (`claude_session_goal_loop_goal`): the plan
  is built with a search by the goal, a step about a site — `check <domain>`, a question to a human — first
  `search --kind answer`; facts, dead ends, what worked, human answers, lessons
  of retrospectives get written. Into background subagents' tasks Goal inserts a line about `check`/`add`.
- **The environment.** In the system Python there is no model — the command restarts itself in its own
  one (`~/.local/share/claude-goal/venv`). To start on a new machine:

```bash
D=~/.local/share/claude-goal; mkdir -p $D/models
docker cp uvicorn:/root/.cache/fastembed/. $D/models/      # weights from the OtherAi container, without the network
uv venv $D/venv --python 3.12 && uv pip install --python $D/venv/bin/python fastembed==0.8.0 numpy
```