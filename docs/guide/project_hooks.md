# Project hooks — the search gate in Claude Code

> `cct setup --claude-hooks` registers the gate dispatcher in the project's
> `.claude/settings.local.json` (or the user's settings with `=user`). The gate refuses a write or
> an edit until the session has searched, and refuses a deploy when the checks fail. It lets a call
> through when the input is broken or the gate itself errors.

Search: turn on Claude Code hooks, search-first gate, register hooks without duplicates, gate refuses an edit, plugin brings the hooks

## 1. What it is for

The hooks enforce two habits that are easy to skip: search before writing, and do not deploy on a
red check. They are optional; setup writes them only with `--claude-hooks`. The gate table, the
return-code contract, and the stdin JSON shape are in
[`../reference/claude_hooks.md`](../reference/claude_hooks.md) and
[`../tool/claude_hook_protocol.md`](../tool/claude_hook_protocol.md). This page is only how a project turns them on
and checks them.

## 2. Steps

1. Register the hooks for this project:
   ```bash
   cct setup --claude-hooks            # project: .claude/settings.local.json
   ```
2. Or register them for the whole user:
   ```bash
   cct setup --claude-hooks=user       # user: ~/.claude/settings.json
   ```
3. Read the machine-readable checklist:
   ```bash
   cct setup --claude-hooks --json     # machine-readable checklist
   ```

The merge is idempotent: an existing hook is not duplicated, foreign keys and foreign hooks stay
as they were, and a backup (`<file>.bak-clacoto-<timestamp>`) is written next to the file before the edit.
The commands use the project interpreter and the absolute path of the dispatcher in the layer.
The same file also gets read-only `permissions.allow` entries for `cct find` and `cct list`
(`Bash(cct find:*)`, `Bash(cct list:*)`) so the agent can search and list without asking every
turn; running a tool is granted nothing because it may touch data.

## 3. How it works

The dispatcher runs `clacoto_hook.py <Event[:matcher]>`. A gate reads the hook JSON from stdin,
returns `2` with a remark on stderr to cancel a call, and returns `0` to let it through. On
`PostToolUse` the tool has already run, so `2` is a remark, not a cancellation.

The search gate looks for a recorded search in the session. Run a plain `cct find "<words>"`; the
search is recorded by the search itself, not by a wrapper. A deploy gate asks for a checked commit before
the command. If the plugin is enabled, it already brings the same hooks; setup writes no second
copy and the checklist marks them registered.

## 4. Worked example

```bash
cct setup --claude-hooks --json
cct find "where is the order status computed"
# now the edit is allowed; the gate has seen the search
```

To stop using project hooks, remove the entries whose commands name `clacoto_hook.py` from
`.claude/settings.local.json`, or restore the backup setup left. The plugin's hooks are separate:
disable the plugin to remove those.

## 5. Check

Run `cct setup --claude-hooks --json` and read `ok` and the `checks` list: the hook entries must
be present and no check may be `❌`. Open `.claude/settings.local.json` and confirm the commands
name the dispatcher and the project `.venv/bin/python`. Then run a search and make an edit; the
gate must allow the edit after the search. The plugin path reports hooks as already supplied.

## 6. If it fails

| Symptom | Cause and fix |
|---------|---------------|
| Hooks were skipped | The clacoto plugin is enabled and already supplies them. Nothing is missing; disable the plugin if you want project-local hooks. |
| An edit is refused with a remark about search | The session has not recorded a search. Run `cct find "<what you need>"` and retry; this is the gate working, not an error. |
| `settings.json` is not valid JSON | Setup refuses to edit a broken file and leaves it alone. Fix the JSON and rerun. |
| The hook command cannot find Python | The project `.venv` moved or was recreated. Rerun `cct setup --claude-hooks`; the command uses the project interpreter. |
| A gate is silent | Check the path in `settings.json` — it fixes the checkout the gate runs from — and the Python in the command; project hooks use the project `.venv/bin/python`, user hooks a Python with the layer's dependencies. |
| A gate seems silent | Check the event and matcher in the settings file and the gate table in the reference. A broken hook is designed to let through rather than block everything. |
| Hooks run twice | A plugin hook and a settings entry coexist. Disable one of the two sources. |
