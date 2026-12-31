# Creation hook — offer matured tools at a turn end

> A `Stop` hook that offers matured CREATE and IMPROVE candidates at a turn end, never
> mid-task. It asks the human or tells the agent to create the tool directly, depending on
> the project and universal mode settings.

Search: creation hook, matured tool candidate, Stop gate tool offer, universal create mode, loop throttle

## 1. Purpose

`src/clacoto/hook_/claude_hook/claude_hook_loop.py` is the thin Stop hook. The work is
`tool_loop_creation_nudge` in `src/clacoto/tool_/tool_loop_creation.py`. It reads a
per-project background verdict, picks the best matured candidate, and blocks the turn with
a question or a direct create/improve instruction. It only offers: the agent follows the
tool-new rules, and the human answers `yes`, `later` or `never`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_loop_test.py
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/tool_/tool_loop_creation_test.py tests/tool_loop_e2e_test.py -q
```

The hook card is `Stop`, empty matcher, budget 200 ms, valve `CLAUDE_HOOK_LOOP_PASS`.
The Stop row runs this check first, before its slower siblings.

## 3. How it works

### 3.1 What is offered

The hook offers matured CREATE and IMPROVE decisions, never mid-task. It reads a small
per-project JSON verdict from `~/.cache/clacoto/usage/loop-verdicts/`; the report is built
by a detached low-priority worker, not in the hook. The worker keeps evidence belonging to
this project: journal events by project label or cwd under the root, contributed signals
with this project label, and decisions whose marks name the project or carry no project
mark. A public user gets
project-scope candidates only. In maintainer mode (`loop.universal_checkout` names a valid
checkout) a matured universal candidate is also offered, naming that checkout and asking
for work on a new branch. A CREATE that names its nearest tool and clears the found
threshold is converted to IMPROVE of that tool, keeping its id.

### 3.2 Ask or auto

`loop.create_mode` controls a project candidate; default `auto`. `loop.universal_create_mode`
controls a universal candidate; default `ask`. In `auto`, the hook tells the agent to
create or improve directly with the tool-new skill (tool, test, lint, probe, commit) and
report. In `ask`, it asks `yes / later / never` and prints the
`cct-loop-answer <id> yes|later|never` runner. The two settings are independent. For universal tools, `auto` commits inside the maintainer checkout only; it does not push
or publish, and publishing remains a manual step. The human answer CLI journals `loop.answer`, and `later` snoozes for
`loop.answer_later_days` (default 7); the answer itself is remembered for
`loop.answer_keep_days` days (default 90).

### 3.3 Throttle and maturity

The hook is silent when `stop_hook_active` is true, `loop.enabled` is false, there is no
cwd, the session origin is synthetic, the configured quiet hours are active
(`loop.quiet_hours`, checked by `config_retro_quiet_now`), fewer than `loop.ask_every`
minutes (default 60) have passed,
or `loop.daily_max` prompts (default 3) have been used today. Project candidates need
`loop.min_weight` (default 1.0) and the create maturity thresholds:
`loop.create_min_occurrences` (default 3, floor 3), `loop.create_min_sessions` (default 2)
and `loop.create_min_days` (default 2). Universal candidates use their own thresholds when
set, otherwise the create thresholds. A stored threshold below 3 is clamped to 3 with a
warning in the hook reason and the settings row.

The state lives at `~/.cache/clacoto/usage/loop-asks.json`, keyed by session, with a lock,
the last prompt time, recent prompt stamps (50) and the offered decision ids. A failed
state write releases the turn instead of repeating the prompt.

### 3.4 The verdict worker and the human message

When the stored verdict is missing, failed, or older than six hours, the hook asks the
worker start guard, which spawns at most once per `loop.ask_every` minutes per project. A
missing or stale verdict releases with the `verdict-being-computed` reason; a fresh failed
verdict releases with `error`. A per-project lock allows one worker; a lock older than 30
minutes or naming a dead pid is taken over. The start stamp is written before the spawn.
The next Stop drops candidates settled or created since the computation and verdicts older
than six hours. Every evaluation journals one `loop.verdict` line with the counts,
thresholds, mode and suppression reason. The explicit synchronous path (`compute=True`)
serves the loop drill, so `tool_loop_drill_verdict` computes and journals its line directly;
the worker entry is `python -m clacoto.tool_.tool_loop_worker`. A hook background worker can
call `tool_loop_verdict_compute` directly.

The Stop answer has a coloured `systemMessage` for the human: one header
`Tool loop: create|improve <tool> ← "<need>"`, one line per distinct search text (newest
first when stamped, at most 10, then `+N more`), each with the best tool and percent when
known, then the answer line. Lines stay within 120 columns and carry no dates or bare
signal counts. The agent-facing `reason` keeps the full task, nearest tools, evidence and
layer rules.

## 4. Known problems

- The hook never computes the report itself. A cold verdict means a released turn and a
  background worker, not an immediate answer.
- A failed verdict or state write releases the turn; silence is the failure mode.
- The threshold floor is 3; the dashboard refuses lower values and the base clamps a
  hand-edited value.
- The shared valve and memory rules are in [`claude_hook_policy.md`](claude_hook_policy.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1b97f02f
claude_hook_loop e03d04b2
-->
