# Hook pattern: the one shape of a Claude Code hook (`code_lint`, profile `hook`)

The canonical description of the shape every hook carries in **both** trees — the layer's
`hooks/claude_hook/**` and a plugin's `hooks/claude_dsh/**` (the `clacoto-dsh` plugin is one of
them). The protocol itself — stdin JSON, the exit codes, what `Stop` and `PostToolUse` mean —
stays on its own page (`claude/hook/claude_hook.md`); this page describes the **module** a hook
is written as, and it is what the validator encodes. The validator is
`src/clacoto/code_/code_lint.py` with the `hook` profile.

**What counts as a hook**: a module of a `hooks/` tree that the repo's `hooks/hooks.json`
references — the `${CLAUDE_PLUGIN_ROOT}`/args resolution of the `plugin` and `hooks` prechecks,
the dispatcher's targets expanded to their checks — or that carries a module-level `HOOK` card.
Every other module under
`hooks/` (the shared `__main__` shim, a helper, the plumbing) is an ordinary tool: the folder
word, the function prefix, the Search lines, the test file (`docs/rule/tool_pattern.md`). The profile
is picked up automatically for a hook file:

    cct code_.code_lint hooks [--json] [--full] [--profile layer|project|hook]

The registration is checked live, not statically — the `hooks` line of `deploy_precheck`
(`deploy_hooks`): `hooks.json` against the files both ways, the `HOOK` event against the
registered event, and every registered hook **run cold three times** on a sample event under a
temporary `HOME` — the median of the three against the card's `budget_ms`, and a `stop` only
for a reproducible overrun on a quiet machine (see "How to pick `budget_ms`").

## Why one shape

A turn of an agent with the hooks switched on costs about **30 interpreter starts** and ~2.4 s
(measured, `docs/reference/claude_hooks.md`). Every registered command is a fresh `python` that
imports the layer, parses its own copy of one JSON object, and dies. The answer is **one
dispatcher process per event**: `src/clacoto/clacoto/clacoto_hook.py` imports every hook of
its event and calls it. Since M3 that is the whole wiring — the three group arguments
(`pre-write`, `pre-bash`, `post-bash`) gave their checks to the dispatcher's tables, and an
event costs one process instead of two or three. A function is the only shape that survives
this — a module that reads stdin cannot be imported twice into one process. So the shape is
fixed, and the dispatcher is here.

## The module

```python
"""Bash commands of the session — into the `tool_usage` journal.

Search: journal a bash command, tool_usage run line, statistics of tool launches

A `PostToolUse` hook on `Bash`. Command parsing and recording — `tool_/tool_usage_bash.py`;
the hook never holds the turn: a recording failure stays silent, statistics are a hint, not a gate.

    echo '{"tool_name":"Bash","tool_input":{"command":"ls"}}' \
        | PYTHONPATH=. python3 hooks/claude_hook/claude_hook_tool_usage.py
"""
HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 400}


def claude_hook_tool_usage(event: dict) -> dict:
    """Record the launches the command line holds; the answer is always silent.

    Search: journal a bash command, record a tool run, tool_usage from a shell command
    """
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_log   # heavy: at call time, not at import
    tool_usage_bash_log(event)
    return {}


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    layer_root = str(Path(__file__).resolve().parents[2])
    sys.path.insert(0, layer_root)                                  # the layer root, when no launcher laid it
    sys.path.insert(0, layer_root + '/src')                         # the core package floor
    sys.path.insert(0, layer_root + '/hooks')                       # the hook package floor
    sys.path.insert(0, layer_root + '/scripts')                     # the plugin package floor
    import os                                                       # noqa: E402 — stdlib, and only for the shim
    os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)          # the base root around the installed tools
    import clacoto_tools.path                                       # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_tool_usage, HOOK))
```

* **The function is named as the file's stem** and takes the parsed event: `<stem>(event: dict) -> dict`.
  The dispatcher calls it by name, so the name is derived, not invented — the same rule as a tool's
  public function (`rule/code.md` §1.1), with the file's stem as the whole prefix.
* **The answer is the hook output object**: `{}` — silent pass; `{'systemMessage': '…'}` — say it,
  let it through; `{'permissionDecision': 'deny', 'permissionDecisionReason': '…'}` or
  `{'decision': 'block', 'reason': '…'}` — stop it. Nothing is printed inside the function, and
  no exit code is touched there: the `__main__` shim (and later the dispatcher) turns the object
  into stdout + a code.
* **`__main__` is the shim, and the shim is not a contract**: the floors (`clacoto_tools.path`, because
  a hook file is still run by path), one call, the answer. `claude_hook_cli(run, HOOK)` reads the
  pipe, hands over a dict (never a scalar), calls, prints the answer as JSON, chooses the code —
  `0`, or `2` when the answer says stop — and turns the hook's own breakage into a pass with a
  line in `stderr`. It is also the one place the card's `valve` is honored. A hook file repeats
  none of that, and holds no `argparse`: a hook has no flags.
* `HOOK` — the module's registration card; the validator and the live check read it without
  importing the module.

## The `HOOK` card

| Key | Required | Value |
|-----|----------|-------|
| `event` | yes | `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `SessionStart`, `SessionEnd`, `SubagentStop`, `PreCompact`, `Notification` |
| `matcher` | yes | a tool-name pattern as in `hooks.json` — `'Bash'`, `'Write\|Edit'`; `''` — an event with no tool |
| `kind` | yes | `gate` — may stop the call; `show` — speaks, never stops |
| `valve` | for a gate | the name of the env variable that mutes this one gate: `'CLAUDE_GATE_<WHAT>_PASS'` |
| `budget_ms` | yes | what the hook may take, milliseconds — the ruler of the live check (`deploy_hooks`); measured cold, from a temp `HOME`, not from a warm shell (see "How to pick `budget_ms`") |
| `budget_why` | for a budget over 1 s | one sentence justifying it: why this hook may take over a second on a call it shares with every other hook |

The card must agree with `hooks.json`: the same event, the same matcher. Where the two disagree,
the hook runs at an event its author did not write — the `hooks` line of `deploy_precheck` says
so, and the `hook_registry` rule says so statically.

## The dispatcher (`src/clacoto/clacoto/clacoto_hook.py`)

One process per event, addressed by a target argument: `Event`, or `Event:matcher` for a tool
event (`python -m clacoto.clacoto.clacoto_hook 'PostToolUse:Write|Edit|MultiEdit'`). Two tables
decide everything, and they are the **one** registration of the migrated events — `hooks.json`,
the setup's `PROJECT_SETUP_HOOKS` and the live check all derive from them:

* `CLACOTO_HOOK_CHECKS` — the checks: file, module, function (the stem), the tools, a `kind`,
  a `budget_ms`, a `valve`. The kind there adds one to the card's two: `record` — a journaling
  show that is **never** skipped, so the journals stay complete even on a stopped or overspent
  event.
* `CLACOTO_HOOK_EVENTS` — the wiring: `(event, matcher)` → the checks, in order. A row here is
  a migrated event; the matcher lives in this table only, the checks keep their own tool tuples.

The loop: records and gates go first in the table's order, shows last. The **first deny wins** —
the gates and shows after it are skipped, the records still run. A check whose `valve` is open
is skipped **before its module is imported**; a check that falls over prints one line to
`stderr` and the event goes on. The timings of the run land in the event journal as one
`hook.timing` event **by default** (`CLACOTO_HOOK_TIMING=0` — off, except a dropped record
answer still leaves its `hook.timing` record); `CLACOTO_HOOK_TIMING=1` also adds the
dispatcher's own `stderr` line.
Whatever the checks said, the process prints **one merged JSON** — contexts and messages
joined, `PreToolUse` carrying its deny inside `hookSpecificOutput`, the rest top-level — and
exits 0; the dispatcher's own breakage is silence and 0 too.

## For extensions: own tables, the same engine

The tables are parameters, not constants: `clacoto_hook_run(event, matcher, data, checks=…,
events=…)` and the one public entry `clacoto_hook_main(argv, checks=…, events=…)` run **the
caller's** tables through the very loop above — order, kinds, valves before import, crash
isolation, one merged JSON, always exit 0. Called without tables, the base's globals stand;
the base's own behaviour is byte-identical either way.

An extension's dispatcher is a module of its own (~10 lines) with its own
`CLACOTO_<NAME>_HOOK_CHECKS`/`CLACOTO_<NAME>_HOOK_EVENTS` tables — its HOOK cards
transcribed, the naming rule per subject (`claude_foo_` for `clacoto-foo`) — and a
`__main__` that hands the pair to the entry:

```python
if __name__ == '__main__':
    from clacoto.clacoto.clacoto_hook import clacoto_hook_main   # the base engine
    raise SystemExit(clacoto_hook_main(sys.argv[1:],
                                       checks=CLACOTO_FOO_HOOK_CHECKS,
                                       events=CLACOTO_FOO_HOOK_EVENTS))
```

One dispatcher process per event of the extension's own; the extension's `hooks.json` lists
its own targets (`Event[:matcher]`) and the base never lists an extension hook
(`docs/guide/ecosystem.md` §3.2). The generator is reusable the same way — the extension's own
regenerate script calls

```python
from claude_plugin.claude_plugin_hooks import claude_plugin_hooks_write_from
claude_plugin_hooks_write_from(CLCOTO_FOO_HOOK_EVENTS,
                               '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', ROOT, timeouts)
```

(one entry per `(event, matcher)` row, `timeouts` an optional `{(event, matcher): seconds}`)
and keeps a regenerate-and-compare test next door, the way `claude_plugin_hooks_test` holds
the base's file.

## How to pick `budget_ms`

A hook is paid on **every tool call**, so its budget is not a safety cushion — it is the ruler
the live check measures against. The honest number is **about twice the measured median, minimum
100 ms**:

* measure it the way the check measures: `PYTHONPATH=src:. python -m clacoto.deploy_.deploy_hooks .`
  starts the checked hook **three times cold** — a fresh process, a temp `HOME` — and names the
  measured **median** next to the budget in every timing finding; run the hook a few times by
  hand from a cold start if you want the spread;
* twice, because the median of a process start wobbles with the weather of the machine; the floor
  of 100 ms, because below it the budget would measure the interpreter, not the hook;
* a budget past twice the measurement goes blind: a hook that slows down 2-3x — the classic
  regression, an import of the layer at module top, a journal scan that grew with the journal —
  stays under it and passes. The live check says so: **a budget over 5x the measured median is a
  `look`** (`budget too loose to detect regressions`), the measured median named next to it;
* the `stop` asks more than the number, since 2026-12-18 (two test suites beside a push, load
  ~11, a healthy hook held the deploy at `2.0 of its budget`): past twice the median the check
  asks the **machine** first — load average per CPU over `DEPLOY_HOOKS_LOAD_PER_CPU` (0.75: a
  quiet desk sits at 0.1-0.3, test suites push past 0.5) and the finding becomes a `look` naming
  the load; on a quiet machine it comes back for **two more cold runs**, and only the **fastest
  of the five** past twice the budget makes a `stop` — a slow moment the fastest run denies stays
  a `look` ("not reproducible"). A verdict containing such a timing stop is never cached, so the
  next push measures again rather than re-reading the line that held it;
* a budget over **1 s** needs a word of excuse in the card — a `budget_why` string saying why
  this hook may take over a second (`hook_budget` rule). Without it the validator reports; with
  it, the number stands on what the sentence argues, and the live check still measures it.

## The rules

| Rule | Shape |
|------|-------|
| never raises | own breakage — a line in `stderr` and a silent pass; it is the shim's and the dispatcher's `try`, so the function holds none |
| no path finding of its own | no `Path(__file__).parents[...]`, no `sys.path` line in the module body; the layer root — `clacoto_tools.config_.config_root`; the floors — the launcher's `PYTHONPATH`. Inside the `__main__` shim the bootstrap stays: a hook file is still run by path |
| no writes to the real `HOME` | only its own directory under `~/.cache`, and the check runs it under a temporary `HOME` to prove it |
| probe and session flags | read through the core's helpers (`tool_usage_is_probe`, `tool_usage_session_id`), never re-derived from the event |
| heavy imports inside the function | at module top — `json` and the standard library only; the layer's modules and anything slow — at call time |
| a test next door | `<stem>_test.py`: a minimal event, and a broken/empty one — both answers with no exception |
| the name says the kind | a gate is `claude_hook_gate_*` / `claude_dsh_gate_*`, a show is `claude_hook_*` / `claude_dsh_hook_*`; `kind` in the card must match the prefix. An extension names its hooks after itself: the plugin manifest's `name` (`clacoto-foo`) allows its own subject `claude_foo_` — the same gate/show grammar, and `claude_foo/` is a subject folder |
| the budget says the measurement | `budget_ms` — about twice the measured median, minimum 100 ms; over 1 s — only with a `budget_why` in the card (see "How to pick `budget_ms`") |

## The migration checklist

Old hooks are debt, not a wall — 22 files still stand outside the shape (11 in this tree, 11 in the clacoto-dsh plugin), and every finding over them is `look`. A hook is moved when someone opens it:

1. Rename the entry function to the file's stem, make it take `event: dict` and answer a dict
   (`''` becomes `{}`, a remark becomes `{'systemMessage': …}`, a refusal — the block object).
2. Add the `HOOK` card; make `event`/`matcher` say what `hooks.json` says.
3. Move the layer imports from the module top into the function.
4. Move the `sys.path` / `clacoto_tools.path` bootstrap out of the module top into the `__main__` shim —
   a hook file is still run by path, the floors must be laid before the plumbing is imported — and
   replace the `claude_hook_run` wrapper with `claude_hook_cli(<stem>, HOOK)`.
5. A gate: a `valve` in the card (the old `CLAUDE_GATE_…_PASS` name it already reads).
6. The test: call the function with a minimal event and with `{}` / a broken one — no exception,
   a silent answer; patch the core's function (`monkeypatch.setattr(tool_usage_bash, …)`), not a
   name in the hook module — the hook holds no core name any more.
7. `PYTHONPATH=src:. python -m clacoto.deploy_.deploy_hooks .` — the live check is green.

A migrated hook keeps its file untouched: the same function, the same answer object. What moves
is the registration: the event's row lands in `CLACOTO_HOOK_EVENTS`, and `hooks.json` — a
generated file — is regenerated to the dispatcher's target for that event, one command instead
of several. The table has no unwired events left: an old group argument in a settings file runs
nothing but a line in `stderr` saying so, and `cct setup --claude-hooks` rewrites the entry.

## What the validator reports

| kind | means |
|------|-------|
| `hook_registry` | no `HOOK` card, or a card with an unknown/missing key, a bad event, a bad `budget_ms` |
| `hook_budget` | `budget_ms` over 1 s with no `budget_why` string to justify it |
| `hook_valve` | a gate with no `valve` — nothing to mute it by |
| `hook_name` | the name prefix does not match `kind` (the subject is `claude_hook_`, `claude_dsh_`, or the plugin manifest's own `claude_<name>_`) |
| `hook_func` | no `<stem>(event)` function of one parameter — the dispatcher has nothing to call |
| `hook_io` | `print`, `sys.stdout`, `sys.stdin` or `sys.exit` outside the `__main__` shim |
| `hook_import` | a heavy import at module top — the dispatcher pays it in every process |
| `hook_root` | the hook finds the layer or the project itself (`__file__` walking, `sys.path`) |

The general tool rules keep their force over a hook file too — a docstring with `Search:`, the
file stem as the function prefix, privates below publics. `cli_help` stands down: a hook has no
flags, its contract is the card. A `*_test.py` under `hooks/` is judged by the test profile, as
everywhere (`docs/rule/tool_pattern.md`, "The test file"), and a helper module under `hooks/` — one
the wiring does not reference and that carries no card — is judged by the tool profile whole.

**Stop and look** — the same as everywhere: a rule over a definition your change touched **stops**,
the same rule over the 22 files you did not touch is **look** debt, listed with `--full`.

## Where the pieces live

| page | piece |
|------|-------|
| `claude/hook/claude_hook.md` | the protocol: stdin JSON, the exit codes, the transcript tail |
| `claude/hook/claude_hook_gate.md` | the interruption policy a gate's `valve` belongs to |
| `claude/hook/readme.md` | the gates: what stands in the agent's path |
| `rule/tool_pattern.md` | the sibling page: the shape of a module **tool**, which a hook is not |
| `tool/deploy_integrate.md` § 14.5 | the `hooks` line that runs the registration live |
