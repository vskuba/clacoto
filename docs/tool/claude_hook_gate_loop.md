# Creation hook — offer matured tools and create them directly

> The Stop gate that offers matured CREATE and IMPROVE decisions at a turn end, at most hourly.
> `loop.create_mode` chooses whether a project candidate asks the user or tells the agent to
> create/improve it directly (the default is `auto`); `loop.universal_create_mode` does the same
> for a universal (layer) candidate in maintainer mode (default `ask`).

Search: creation hook, offer matured tools, ask or auto create, loop gate settings, loop throttling

## 1. What the gate offers

The gate offers matured CREATE and IMPROVE decisions at a turn end, never mid-task. It reads
them from the per-project background verdict, not from the full tool-decisions report: a detached
worker computes the report outside the hook (see §4). The worker keeps only evidence that belongs
to this project: journal events whose label
is one of the project's labels or whose cwd is under the root, contributed signals whose project
label is one of those labels, and decisions whose marks name this project (memory rows without a
project mark stay). For a public user only project-scope candidates are offered. In maintainer
mode (`loop.universal_checkout` names a valid checkout) a matured universal candidate is offered
too, and its prompt names that checkout and asks the agent to work there on a new branch.

The ready task comes from `tool_usage_decisions_task`; the hook only offers it, the agent follows
its own tool-new rules. The Stop answer carries a short coloured `systemMessage` for the human:
one header line (`Tool loop: improve <tool> ← "<need>"`), one line per distinct search text
behind the signal (newest first; at most ten, then a dim `+N more`), each quoted like the search
line with its best tool and percent (`  "base branch flag"  → deploy_precheck 82%`), then the
answer line. It carries no dates, session counts or bare signal counts, and keeps every line
within 120 columns. The agent-facing `reason` keeps the full task, nearest tools, evidence
(including dates and sessions) and layer rules.
The human lines reuse the search-show roles: label/query/number blue, action/tool/yes green,
arrow orange, later yellow, never red, separators and field labels dim; a best-hit score is
shown as a percent.
A missing event, a broken report or a failed state write releases the turn rather than blocking it.

## 2. Ask versus auto

| Setting | Scope | Default | `ask` | `auto` |
|---------|-------|---------|--------|--------|
| `loop.create_mode` | Project candidate | `auto` | asks `yes / later / never`, prints the plugin-root `cct-loop-answer <id> yes\|later\|never` runner, and hands the task | tells the agent to create/improve the project tool directly (tool + test + lint + probe, commit in the project checkout), then report after |
| `loop.universal_create_mode` | Universal (layer) candidate | `ask` | asks `yes / later / never`, prints the answer command, and names the checkout | tells the agent to create/improve the universal tool directly in the universal-tools checkout with the tool-new skill (tool + test + lint + probe, commit in that checkout), then report after |

A CREATE decision that names its nearest existing tool and clears the found threshold is
converted to IMPROVE of that tool, keeping its id; the prompt names the existing module and says
not to create a separate tool. A generic query that merely matches some tool by tokens stays
CREATE. The human answer CLI records `yes` (accept and print the task), `later` (snooze
`loop.answer_later_days`, default 7) or `never` (suppress for good) and journals `loop.answer`.

The two settings are independent: project auto never turns universal candidates into auto
creation, and universal auto never changes project candidates. Both switches live in **Settings →
Tools**; the universal switch is visible only in maintainer mode (`loop.universal_checkout` set).

Universal auto never pushes or publishes. It commits to the maintainer checkout; publishing the
public repository stays a manual step. Project creation follows the same tool pattern, test, lint
and probe checks. The hook only offers, and the agent follows the tool-new rules.

## 3. Throttle and maturity

The gate is silent unless `loop.enabled` is true, the session is not synthetic, the current local
time is outside `loop.quiet_hours`, `loop.ask_every` minutes have passed since the last prompt,
and fewer than `loop.daily_max` prompts have been used that local day. Project candidates also
need `loop.min_weight` and the create maturity thresholds (`loop.create_min_occurrences`,
`loop.create_min_sessions`, `loop.create_min_days`); universal candidates use their own thresholds
when set, otherwise they follow the create thresholds.

The creation threshold is a whole number with a minimum of 3 and a default of 3. The dashboard
rejects values below 3 and renders a number input with `min=3`. A value below 3 found in
`settings.json` (for example after a manual edit) is clamped to 3 by the base when read, with a
warning shown in the hook reason and in the settings row state.

The state lives at `~/.cache/clacoto/usage/loop-asks.json` under a lock, keyed by session; it
keeps the last prompt time, recent prompt stamps and the decision ids already offered.

## 4. Background verdict and cache

The Stop hook never builds the tool-decisions report. It answers from a small per-project JSON
verdict under `~/.cache/clacoto/usage/loop-verdicts/`, so the hook stays inside its 200 ms budget
even when the catalog and the report are cold. When the current verdict is missing, failed, or
older than six hours, the hook starts a detached low-priority worker at most once per
`loop.ask_every` minutes per project and releases the turn with the `verdict-being-computed`
reason. A per-project lock lets only one worker run at a time; a lock older than 30 minutes, or
one naming a dead pid, is taken over. The start stamp is written before the spawn, so an empty
result or a crashed worker still waits out the interval before the next attempt.

The worker stores matured candidates atomically with their computation timestamp, project,
thresholds and mode metadata in `verdict-<root hash>.json`. The next Stop filters that list
before offering: a candidate settled in `loop-asks.json` at or after the computation timestamp is
dropped, and a CREATE candidate whose target file already exists is dropped. The stored verdict is
not offered after six hours. The explicit synchronous path (`compute=True`) remains for the loop
drill, so `tool_loop_drill_verdict` still computes and journals its line directly. The worker entry
`python -m clacoto.tool_.tool_loop_worker` is self-contained; a common hook background worker
can call the same verdict computation.

## 5. Rakes

1. **A hook that cannot compute must not hold the turn** — every failure path answers `{}`
2. **The two modes are independent** — project auto does not auto-create/improve universal tools,
   and universal auto does not auto-create/improve project tools
3. **Universal auto never pushes or publishes** — it commits in the maintainer checkout; the
   public repository is published by a human
4. **The throttle state is per project session and outside the repository** — a temporary HOME
   redirects it, and no project file changes on a prompt
5. **A failed state write releases the turn** — a shout without memory would repeat forever
6. **The hook only offers** — the agent follows the tool-new rules
7. **The threshold floor is 3** — the dashboard refuses lower values; a lower stored value is
   clamped to 3 with a warning
8. **The Stop hook never computes the report** — it reads the ready verdict or starts one worker
   per project interval and answers immediately
9. **A stored verdict is re-checked before offering** — candidates decided or created since the
   computation, and verdicts older than six hours, are never offered

## 6. How to check

```bash
python -m pytest src/clacoto/tool_/tool_loop_creation_test.py tests/tool_loop_e2e_test.py -q
```

Expect a direct project create instruction by default (`loop.create_mode=auto`); set
`loop.create_mode=ask` to get the `yes / later / never` question. At a universal candidate expect
the question unless `loop.universal_create_mode=auto`, which produces the direct universal
instruction naming the checkout and saying it never pushes or publishes. Set
`loop.create_min_occurrences=7` and verify six misses produce no hook while the seventh does.
