# Plugin runtime — the hook entry, launcher, plugin hooks.json build and session start

> Five small modules run the plugin outside the core: `claude_plugin_hook.py` decides
> whether a hook should run, `claude_plugin_launcher.py` finds the project, the settings
> and an interpreter, `claude_plugin_hooks.py` generates `hooks/hooks.json`,
> `claude_plugin_release_lock.py` answers whether a release owns the data directory, and
> `claude_plugin_session.py` prints the SessionStart context.

Search: plugin runtime, plugin hook entry point, plugin launcher interpreter, plugin hooks.json build, session start context

## 1. Purpose

These modules are the host side of the Claude plugin. The hook entry reads stdin once and
routes `session`, a retired group, a whole event (`every:<Event>`), an event target or a hook file. The launcher answers
whether a directory is a Clacoto project, whether the same hook is already in settings,
and which interpreter can import the layer. The generator writes the event table into
`hooks/hooks.json`. The session module prints the layer hint, offers Clacoto once in a
repository without it, and starts a first venv build in the background.

## 2. Commands

```bash
PYTHONPATH=src:scripts:. python3 -m claude_plugin.claude_plugin_hooks
echo '{"cwd":"/project","source":"startup"}' | PYTHONPATH=src:scripts:. python3 scripts/claude_plugin/claude_plugin_hook.py session
echo '{"cwd":"/project","tool_name":"Bash","tool_input":{"command":"ls"}}' | PYTHONPATH=src:scripts:. python3 scripts/claude_plugin/claude_plugin_hook.py PreToolUse:Bash
PYTHONPATH=src:scripts:. python3 -m pytest scripts/claude_plugin/claude_plugin_hook_test.py
```

The hooks generator takes no arguments; it writes `hooks/hooks.json` and prints its path.

## 3. How it works

### 3.1 `claude_plugin_hook.py`

The entry reads the whole stdin payload, then routes. `session` goes to
`claude_plugin_session_run`. A retired group (`pre-write`, `pre-bash`, `post-bash`) returns
`0` silently. The JSON payload is parsed for `cwd`; `claude_plugin_launcher_project(cwd)`
must find a project root, otherwise the hook returns `0` unless
`claude_plugin_launcher_everywhere()` is true, in which case the cwd becomes the root.
If `claude_plugin_launcher_registered(root, arg)` says this hook is already in settings,
the entry returns `0`.

`every:<Event>` is what `hooks/hooks.json` carries: one process answers for the core and for
every switched-on add-on (`clacoto_hook_event_run`). When the entry already runs the right
interpreter, it asks in this very process; otherwise it starts one child and reads its JSON. At
`SessionStart` the hint of the session module stands before the answers, and it is said in a
foreign project too, where no check runs. The rows the project's settings run themselves are
left out.

An argument matching `^[A-Za-z]+(?::[^:]*)?$` (not `session`, not a retired group, not
ending in `.py`) is a core dispatcher target; the entry runs
`<python> -m clacoto.clacoto.clacoto_hook <target>`. Any other argument is a hook file
path under `CLAUDE_PLUGIN_ROOT` and runs `<python> <file>`. The interpreter comes from
`CLAUDE_PLUGIN_OPTION_PYTHON` or `CLACOTO_PLUGIN_PYTHON` when executable, otherwise
`claude_plugin_launcher_python(root, need_deps=bool(event))`. For an event target, no
interpreter means silent `0`; a hook-file target falls back to `sys.executable`.

Before the child runs, `claude_plugin_venv_ensure()` is consulted and its line, if any, is
printed to stderr. When the venv is broken and the chosen interpreter belongs to the plugin,
the hook returns `0`. The child gets `CLACOTO_PATH_ROOT=<CLAUDE_PLUGIN_ROOT>`. A child exit
`2` is passed as `2`; a child exit `0` passes its stderr through; any other exit is turned
into `0`, with a degradation line for an import error in `clacoto_tools` or `clacoto.text_`,
or the child's stderr plus `clacoto hook finished with an error (code N), the call skipped`.
An exception anywhere returns `0` with `clacoto plugin hook skipped due to its own breakage:
...`.

### 3.2 `claude_plugin_launcher.py`

A project root is the cwd itself, then the git repository root behind it, and the first
base that contains one of `.clacoto`, `project_ai`, `clacoto` or `py_modules` as a
directory. The settings files are `.claude/settings.local.json`,
`.claude/settings.json` and `~/.claude/settings.json`.
`claude_plugin_launcher_registered` searches their text: for an event target it looks for
`clacoto_hook.py` and that target; for a hook file it looks for the file's basename.
`session` and retired groups are never considered registered.

`claude_plugin_launcher_plugin_enabled` parses `enabledPlugins` and is true when a key starting
with `clacoto@` has a truthy value. `claude_plugin_launcher_everywhere` reads
`CLAUDE_PLUGIN_OPTION_EVERYWHERE` or `CLACOTO_PLUGIN_EVERYWHERE`; `1`, `true`, `yes` and
`on` (case-insensitive) are true. The data directory is `CLAUDE_PLUGIN_DATA`, else the
first sorted `clacoto` or `clacoto-*` directory under `~/.claude/plugins/data`, else
`~/.claude/plugins/data/clacoto-clacoto`.

The interpreter search tries `CLAUDE_PLUGIN_OPTION_PYTHON`, `CLACOTO_PLUGIN_PYTHON`,
`CLACOTO_PYTHON` and `PROJECT_AI_PYTHON` (existing executable files), then `.venv/bin/python`
or `python3` in the project root and its git repository root, then
`venvs/current/bin/python` or `python3` and `venv/bin/python` or `python3` in the data
directory. `python_ready` runs the interpreter
with `PYTHONPATH` covering the plugin's `src`, `hooks`, `scripts` and root, and probes
`import clacoto.project.project_tools, clacoto_tools.path, dotenv` with a 3-second timeout.

### 3.3 `claude_plugin_hooks.py`

`claude_plugin_hooks_build()` emits `{'hooks': {event: [...]}}`: one exec-form entry per event
of `PROJECT_SETUP_HOOKS` plus SessionStart, `command: ${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh`,
`args: ["every:<Event>"]`, no matcher and a timeout of 30 seconds.
`claude_plugin_hooks_build_from(events, command, timeouts)` lays out an extension's own table,
one entry per row; rows of one event and matcher share one matcher group; `claude_plugin_hooks_text_from` renders the stable JSON and
`claude_plugin_hooks_write_from` writes `root/hooks/hooks.json`.
`claude_plugin_hooks_text()` and `claude_plugin_hooks_write(root)` render and write the base
file. The module command writes the base file and prints its path.

### 3.4 `claude_plugin_session.py`

`claude_plugin_session_run(payload)` parses `cwd` and optional `agent_id`/`agent_type`,
calls `claude_plugin_session_say(cwd, payload)` and prints `{'hookSpecificOutput':
{'hookEventName': 'SessionStart', 'additionalContext': text}}` when the text is non-empty.
It always returns `0`; its own failure is silent.

For a git checkout without Clacoto that is not declined and is not the layer, a plugin or
an old `.clacoto/core` checkout, the text is the once-only offer: it says the repository
has no Clacoto, asks "Connect Clacoto to this project?", gives the yes command (`cct init`
in the main checkout and say which files were made), the no command (`cct projects
decline`), and says not to run `cct init` without the person's yes. Not offered are a
declined root, an installed project, a linked worktree of a declined repository, a
checkout outside git, the layer or a plugin checkout, and a payload with
`agent_id`/`agent_type`. The SessionStart payload has no headless field, so headless is
not filtered. The hook reads the registry once and shares
the read between registration and the offer check: a registered or declined main checkout
needs no git call at all.

For a project, the text is the four-line `CLAUDE_PLUGIN_SESSION_CONTEXT` (a header and three
numbered items) unless `CLAUDE.md` already contains `clacoto:begin`, plus the venv line. For
a foreign directory it is `CLAUDE_PLUGIN_SESSION_REMINDER`, with the "checkpoints are silent
here" sentence changed when `everywhere` is on. The venv line comes from `_ensure_venv`: it
reads the stamp `<manifest version>@<digest>` and calls `claude_plugin_venv_ensure`. The stamp
is the manifest version plus a digest of the pinned export, folded with the tools member
digest when that member exists. A working venv is used immediately; when its stamp differs, an
update line is returned in a writable data directory — unless a working active release
environment names the same plugin version, when it is used silently as current. Only an `absent` venv starts a background build through
`claude_plugin_venv_refresh_start`, reporting the data-dir log. A checkout
that is not the installed plugin and has no explicit `CLAUDE_PLUGIN_DATA` never writes the
data directory; with no working venv it names the update command instead.

### 3.5 `claude_plugin_release_lock.py`

The release takes its flock on the data directory itself; `ship.lock` only carries the holder
description. `claude_plugin_release_lock_held(data)` probes that lock with a nonblocking try,
`claude_plugin_release_lock_acquire(data_dir, holder=None)` returns `(handle, path_or_reason)`,
`claude_plugin_release_lock_still(handle, path)` returns `''` while this release still holds
it and the reason otherwise, and `claude_plugin_release_lock_release(handle)` clears the holder
and closes the flock. The release, deploy lint and the SessionStart hook all ask this one
helper, so a stale holder file never looks like a live release and deleting `ship.lock` never
frees a second release.

## 4. Known problems

- A failed stdin parse, a missing interpreter and a broken venv all look like a silent pass
  to the host; any diagnostic is a stderr line, and a missing event interpreter prints none.
- The registration check is a text search, not a JSON walk; a command mentioning the module
  and target in a comment is enough.
- `claude_plugin_launcher_project` asks whether the layer is reachable, not whether the
  repository owes the layer's conventions; it must not import the core.
- The launcher chooses an interpreter by file existence; the dependency probe is a separate
  call and a hook that needs dependencies uses `need_deps=True`.
- The venv sync policy and its failure lines are on
  [`claude_plugin_venv.md`](claude_plugin_venv.md).
- A headless session is not distinguished: the SessionStart payload has no headless field,
  so the offer cannot be skipped for `claude -p` without guessing; `agent_id` and
  `agent_type` mark a subagent or teammate instead.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          fb6f3e71
claude_plugin_hook 338a7cd6
claude_plugin_hooks 4c0d5fa9
claude_plugin_launcher 29f1990b
claude_plugin_release_lock cde513f0
claude_plugin_session df6780d8
-->
