# Gates — what stands in the agent's path

> A gate does not ask to remember a rule, it stands in the path: a write, an edit, a deploy, the end
> of a turn — and is silent while there is nothing to nitpick. Here are the contract, the policy and the gates
> in full; the checks they call (`tool_instead`, `deploy_precheck`,
> `frontend_check`) are described at their own modules.

Search: list of hook gates, which gates hold a write or a deploy, where hooks are wired, gates under another harness

## 1. The gates

Two contract pages stand above the gates themselves: [`rule/pattern_hook.md`](../rule/pattern_hook.md) —
the shape of the hook **module**, one function `<stem>(event) -> dict` plus the `HOOK` card, checked
by `code_lint` (profile `hook`) and run live by the `hooks` line of `deploy_precheck`; read it before
moving a hook to that shape — and [`tool/claude_hook_protocol.md`](../tool/claude_hook_protocol.md) — the hook contract: stdin JSON,
the decision by return code, input parsing and the transcript tail.

The gate table below is generated from `src/clacoto/hook_/claude_hook/gate/` and the hook registry —
regenerate it with `python -m clacoto.docs_.docs_blocks --docs` (see [`docs_blocks.md`](../tool/docs_blocks.md)):

<!-- generated:hook-gates -->
| Gate | Answers for | About |
|------|-------------|-------|
| [`claude_hook_gate.py`](../tool/claude_hook_gate.md) | — | When to let the checkpoint stay quiet: the memory of nits and the release valve — one place for all checkpoints. |
| `claude_hook_gate_answer.py` | — | The hook answer of one look: the event, the three-line widget, the text for the agent. |
| [`claude_hook_gate_code_review.py`](../tool/claude_hook_gate_code_review.md) | `Write`, `Edit`, `MultiEdit` | Checkpoint for review after an edit: the code is cut into three files — compare it with the rules. |
| [`claude_hook_gate_deploy.py`](../tool/claude_hook_gate_deploy.md) | `Bash` | The gate before a deploy: recognize the deploy command and not let an unchecked commit through. |
| [`claude_hook_gate_find_first.py`](../tool/claude_hook_gate_find_first.md) | `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `Bash` | The "search first" gate: code is not written and prod is not visited until the session asked the search. |
| [`claude_hook_gate_loop.py`](../tool/claude_hook_gate_loop.md) | — | Stop hook: offer matured tool candidates at a turn end, at most hourly. |
| [`claude_hook_gate_outcome.py`](../tool/claude_hook_gate_outcome.md) | — | The search-memory confirmation gate on Stop: an unconfirmed outcome draft holds the turn once, |
| [`claude_hook_gate_retro_out.py`](../tool/claude_hook_gate_retro_out.md) | — | PreToolUse OUT hook: append the one retro contract to a configured subagent channel. |
| [`claude_hook_gate_shared_tmp.py`](../tool/claude_hook_gate_shared_tmp.md) | `Bash` | The gate before deleting from the shared temp roots: `rm -rf /tmp/...` that sweeps other sessions' live roots is refused, and the session's own scratch is shown. |
| [`claude_hook_gate_stray_file.py`](../tool/claude_hook_gate_stray_file.md) | `Bash` | The stray-file gate: temp output belongs in /tmp, not in the project root. |
| [`claude_hook_gate_test_sandbox.py`](../tool/claude_hook_gate_test_sandbox.md) | `Bash` | The gate before a test run: a pytest command that does not go through the sandbox is held, and the right command is shown. |
| [`claude_hook_gate_tool_exists_check.py`](../tool/claude_hook_gate_tool_exists_check.md) | `Write`, `Edit`, `MultiEdit`, `NotebookEdit` | Checkpoint before writing code: first look whether this is already in the common layer. |
| [`claude_hook_gate_tool_shadow.py`](../tool/claude_hook_gate_tool_shadow.md) | `Write`, `Edit`, `MultiEdit`, `NotebookEdit` | Checkpoint on the same-named files: what a merge of packages cannot decide. |
<!-- /generated:hook-gates -->

Separately from the core live optional gates — one for accepting markup by frame and one for scouting
with background subagents; their code and pages live in add-on plugins depending on clacoto
(an example is `clacoto-dsh` in its own repository; the mechanism — `docs/tool/claude_plugin_ext.md`).

## 2. Where they are wired

The plugin wires them itself: `hooks/hooks.json` names one launcher, `hooks/hook.sh`, once per event,
with the whole event as its argument (`every:PreToolUse`). Claude Code reads that file from the installed plugin
copy, so nothing is written into `~/.claude/settings.json`. The launcher picks the interpreter and
runs one dispatcher process, which asks every gate of the event, those of the other switched-on
plugins included, and merges their answers
([`guide/hook_dispatcher.md`](../guide/hook_dispatcher.md)).

A session keeps the hooks of the plugin copy it was opened with. After an update run
`/reload-plugins`, otherwise the old gates keep answering.

## 3. Gates under another harness

Gates are written once and do not know which harness they ended up in: tool names
are compared case-insensitively, and the turn journal is found by `session_id` — the module closes
the difference, `tool/claude_hook_protocol.md`, §3.5. A harness that does not read `hooks/hooks.json` needs a
bridge that calls the same launcher at its own interception seams: without a bridge not a single
gate works, and the silence looks like "nothing to nitpick".

## 4. ⚠ Editing a gate does not change live sessions

The tests check the gate in the checkout; a live session runs the installed plugin copy. An edited
gate reaches the machine only with a release.

Which interpreter a hook runs on and how a new version reaches the machine —
[`rule/deploy_env.md`](../rule/deploy_env.md) § 3 and [`guide/deploy_ship.md`](../guide/deploy_ship.md) § 3.
