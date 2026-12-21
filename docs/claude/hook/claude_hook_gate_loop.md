# Creation hook — offer matured tools and create project tools directly

> The Stop gate that offers matured CREATE decisions at a turn end, at most hourly.
> `loop.create_mode` chooses whether a project candidate asks the user or tells the agent to
> create it directly; universal (layer) candidates always ask the user first.

## 1. What the gate offers

The gate reads matured CREATE decisions from the tool-decisions report at a turn end, never
mid-task. For a public user only project-scope candidates are offered. In maintainer mode
(`loop.universal_checkout` names a valid checkout) a matured universal candidate is offered too,
and its prompt names that checkout and asks the agent to work there on a new branch.

The ready task comes from `tool_usage_decisions_task`; the hook only offers it, the agent follows
its own tool-new rules. A missing event, a broken report or a failed state write releases the turn
rather than blocking it.

## 2. Ask versus auto

| `loop.create_mode` | Project candidate | Universal (layer) candidate |
|--------------------|-------------------|-----------------------------|
| `ask` (default) | asks `yes / later / never` and hands the tool-new task | asks `yes / later / never` and names the checkout |
| `auto` | tells the agent to create the project tool directly with the tool-new skill (tool + test + lint + probe), then report after | still asks the user first and waits for yes |

Universal tools are never auto-created: `auto` is a project-scope permission only, and the hook
text says so in both branches. Project creation still follows the same tool pattern, test, lint
and probe checks; a commit still needs the user's consent.

## 3. Throttle and maturity

The gate is silent unless `loop.enabled` is true, the session is not synthetic, the current local
time is outside `loop.quiet_hours`, `loop.ask_every` minutes have passed since the last prompt,
and fewer than `loop.daily_max` prompts have been used that local day. Project candidates also
need `loop.min_weight` and the create maturity thresholds (`loop.create_min_occurrences`,
`loop.create_min_sessions`, `loop.create_min_days`); universal candidates use their own thresholds
when set, otherwise they follow the create thresholds.

The state lives at `~/.cache/clacoto/usage/loop-asks.json` under a lock, keyed by session; it
keeps the last prompt time, recent prompt stamps and the decision ids already offered.

## Rakes

1. **A hook that cannot compute must not hold the turn** — every failure path answers `{}`
2. **Auto must not leak to universal scope** — a universal candidate in auto mode still asks
3. **The throttle state is per project session and outside the repository** — a temporary HOME
   redirects it, and no project file changes on a prompt
4. **A failed state write releases the turn** — a shout without memory would repeat forever
5. **The hook only offers** — the agent follows the tool-new rules, including commit consent

## How to check

```bash
python3 -m pytest src/clacoto/tool_/tool_loop_creation_test.py -q
```

Set `loop.create_mode=auto` for a project candidate and expect a direct create instruction; point
the same session at a universal candidate and expect the `yes / later / never` question.
