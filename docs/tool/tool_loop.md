# Tool Loop — from a repeated need to a created tool

> The creation loop is the Stop hook that offers matured CREATE and IMPROVE decisions at a turn
> end. It reads a per-project verdict built in the background, honours throttle and maturity
> settings, asks or auto-creates, and records the human answer. The hook page is
> [claude_hook_loop.md](claude_hook_loop.md); the decisions engine is in
> [tool_usage.md](tool_usage.md) §4.

Search: creation loop, matured tool candidates, loop answer, loop verdict worker, loop drill, universal maintainer mode

## 1. What the loop does

A Stop hook runs at a turn end, never mid-task. It is throttled per project session by
`loop.ask_every` minutes and `loop.daily_max` prompts per local day, honours `loop.quiet_hours`
and `loop.enabled`, and offers matured CREATE and IMPROVE decisions whose evidence belongs to the
project. The hook never builds the decisions report itself: a detached worker computes it and
stores a small per-project verdict under `~/.cache/clacoto/usage/loop-verdicts/`. The hook reads
that file, checks its age and drops candidates settled or created since the computation.

Without maintainer mode, offers stay project-scoped. When `loop.universal_checkout` points at a
valid checkout, a mature universal candidate can also be offered; the task tells the agent to
switch to that checkout and use a fresh branch. Auto-creation of a universal tool records a commit
there but leaves pushing and publishing to a person.

## 2. Commands

```bash
cct tool_.tool_loop_answer <decision-id> yes
cct tool_.tool_loop_answer <decision-id> later
cct tool_.tool_loop_answer <decision-id> never
PYTHONPATH=. python3 -m clacoto.tool_.tool_loop_drill run --need "<phrase>" --sessions 3
PYTHONPATH=. python3 -m clacoto.tool_.tool_loop_drill run --need "<phrase>" --claude /path/to/fake-claude
PYTHONPATH=. python3 -m clacoto.tool_.tool_loop_drill split --need "<phrase>" --step "..." --agent "..."
PYTHONPATH=. python3 -m clacoto.tool_.tool_loop_worker --root <project> --project <label>
```

`tool_loop_answer` records the owner's answer: `yes` accepts and prints the ready task, `later`
snoozes for `loop.answer_later_days` (default 7), `never` rejects for `loop.answer_keep_days`
days (default 90) before the answer is forgotten. It writes one `loop.answer` event and one entry
in the machine-wide decision state. The hook prints the
plugin-root `cct-loop-answer` runner so a project's pinned `cct` cannot shadow it. The
human nudge is a widget (`tool_loop_creation_widget`) drawn by the common `widget_terminal`,
so the loop carries no escape sequences of its own.

`tool_loop_drill` proves the whole chain in a throwaway project: `run` makes a fresh git project
with the layer laid out, runs `--sessions` headless sessions of the same need and prints a step
table; `split` exercises a need with explicit atomic steps and agent-work steps. `--keep` leaves
the project (nobody sits there to press Yes, so its sessions get the search, file edits and `python`
allowed by name), `--json` prints the report, `--claude` uses a stub for a dry run. The drill marker is
`.clacoto/drill.json` and `CLACOTO_DRILL=1`; the drill project carries its own settings file, so
the machine's settings are not edited, and its own project registry, so no page ever lists it.

`tool_loop_worker` is the detached worker entry. It builds the project's verdict, stores it
atomically with its timestamp and releases the project lock; a build failure stores an error
record and exits non-zero.

## 3. Ask versus auto

| Setting | Scope | Default | `ask` | `auto` |
|---------|-------|---------|--------|--------|
| `loop.create_mode` | Project candidate | `auto` | asks yes/later/never and prints the answer runner | tells the agent to create or improve the project tool directly |
| `loop.universal_create_mode` | Universal candidate | `ask` | asks and names the checkout | tells the agent to create or improve it in the universal-tools checkout |

When a CREATE candidate already has a nearest existing tool and passes the found threshold, the
loop treats it as IMPROVE for that tool and preserves the id; the prompt warns against a second
module. The project and universal mode switches do not affect each other: choosing auto for one
scope never changes candidates in the other. A universal auto result is only committed locally,
never pushed or published.

## 4. Throttle, maturity and verdicts

The creation floor is 3 (also the default). If `settings.json` stores less, the reader raises it
to 3 and warns. A project candidate must also pass `loop.min_weight` and the create-maturity
counters (`loop.create_min_occurrences`, `loop.create_min_sessions`, `loop.create_min_days`); a
universal candidate uses its own counters when supplied, else those same defaults.

A chain of tools that ran repeatedly but cannot be saved as a recipe — a step is a whole
command with no known function — becomes a `create` decision of its own once it ran on
`loop.create_chain_days` different days (default 5) over all time. The days are its
threshold: the weight, session and occurrence counters do not apply, and one session
repeating it is enough. Its id is stable from the chain id, and its task names the chain
that ran, so the agent joins it into one command. Answering the decision `done` or
`reject` also dismisses the chain in the recipe candidates, so it stands in one place only.

Throttle data sits at `~/.cache/clacoto/usage/loop-asks.json`, locked and scoped by session; it
records when the last prompt fired, recent prompt times and ids already offered. A verdict expires
after six hours. If it is absent or the build failed, one low-priority detached worker may start
per project in each `loop.ask_every` interval. A lock left over 30 minutes, or held by a dead pid,
may be replaced. The interval start is stamped before spawning, so a crash or empty build still
counts as an attempt.

`tool_loop_verdict` owns the cache, the lock and the atomic write; `tool_loop_creation` owns the
hook logic, the offer text and the settings. `tool_loop_universal` validates the maintainer
checkout: it must be a git checkout with `universal_tools.json` carrying a truthy `marker`. An
absent path reads as off with one warning per process; an invalid path warns and stays
project-only.

## 5. Known problems

1. **The hook only offers.** The agent follows the tool-new rules; the hook never edits a tool.
2. **A failed state write releases the turn.** It does not block, and the prompt may repeat.
3. **A stale verdict is not offered after six hours.** The next Stop recomputes it.
4. **Throttle data is scoped to the project session and kept outside the repo.** Pointing HOME at
   a temp folder moves it, and prompts write no project file.
5. **A project pinned `cct` can shadow the answer command.** Use the plugin-root runner printed by
   the hook.
6. **Universal auto never publishes.** Publishing the public repository stays a manual step.

## 6. Check

```bash
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_loop_creation_test.py tests/tool_loop_e2e_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_loop_answer_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_loop_universal_test.py src/clacoto/tool_/tool_loop_worker_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_loop_drill_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9cc6d7bb
tool_loop_answer 1e867fb0
tool_loop_creation 21c48856
tool_loop_drill e9c43b3b
tool_loop_universal fa1542a7
tool_loop_verdict 23b94bbf
tool_loop_worker bc595342
-->

## 7. What nobody used

`tool_unused` reads after how many days without use a thing is called unused: a saved recipe
`unused.recipe_days` (default 30), a tool of a project `unused.project_days` (45), a universal or a
plugin tool `unused.universal_days` (90), a search memory record `unused.memory_days` (60). The
report carries the numbers in `meta.unused_days`, and the dashboard draws the badge. Nothing is
removed by it: a rare tool is normal.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9f5f3293
tool_loop_answer 1e867fb0  unverified
tool_loop_creation 21c48856  unverified
tool_loop_drill e9c43b3b  unverified
tool_loop_universal fa1542a7  unverified
tool_loop_verdict 23b94bbf  unverified
tool_loop_worker bc595342  unverified
tool_unused   5115ca3c  unverified
-->

The badges `new` and `improved` have a setting each for a tool, `badges.new_days` and
`badges.improved_days` (7 calendar days, the first among them); a saved recipe counts its new
days by `badges.recipe_new_days` (7). The report carries the three in `meta.badge_days`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8a0a7e01
tool_loop_answer 1e867fb0  unverified
tool_loop_creation 21c48856  unverified
tool_loop_drill e9c43b3b  unverified
tool_loop_universal fa1542a7  unverified
tool_loop_verdict 23b94bbf  unverified
tool_loop_worker bc595342  unverified
tool_unused   5115ca3c  unverified
-->
