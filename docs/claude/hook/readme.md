# Gates — what stands in the agent's path

> A gate does not ask to remember a rule, it stands in the path: a write, an edit, a deploy, the end
> of a turn — and is silent while there is nothing to nitpick. Here are the contract, the policy and the gates
> in full; the checks they call (`tool_instead`, `deploy_precheck`,
> `frontend_check_rules`) are described at their own modules.

| File | About |
|------|-------|
| `../../hook_pattern.md` | the shape of the hook **module** — one function `<stem>(event) -> dict` plus the `HOOK` card, the same in both trees, checked by `code_lint` (profile `hook`) and run live by the `hooks` line of `deploy_precheck`; read it before moving a hook to that shape |
| `claude_hook.md` | the hook contract: stdin JSON, the decision by return code, input parsing and the transcript tail — one module for all gates |
| `claude_hook_gate.md` | the interruption policy: the valve, the nitpick budget, a day's memory |
| `claude_hook_gate_tool_exists_check.md` | the code-writing gate: show what already does this, and undo one attempt |
| `claude_hook_gate_deploy.md` | the deploy gate: learn the deploy command from the text and do not let through with "stop" finds |
| `claude_hook_gate_stray_file.md` | the stray-file gate: temp output belongs in /tmp — cancel a stray write into the work tree once, and remind once at turn end about new untracked files |
| `claude_hook_gate_code_review.md` | the gate after an edit: the code is cut across three files — compare the touched parts with `code_rules.md`, without undoing the edit |

Separately from the core live optional gates — one for accepting markup by frame and one for scouting
with background subagents; their code and pages live in add-on plugins depending on clacoto
(an example is `clacoto-dsh` in its own repository; the mechanism — `docs/claude_plugin_ext.md`).

## How they are hung

The gates are written into `~/.claude/settings.json` — it is global, so they work in all
projects at once. In `command` the path is written in full, and `python` — **system
one**: the hook launches outside the project, and the specific project's `.venv` is unavailable to it.

## Gates under another harness

Gates are written once and do not know which harness they ended up in: tool names
are compared case-insensitively, and the turn journal is found by `session_id` — the module closes
the difference, `claude_hook.md`, §5. If your harness does not read `~/.claude/settings.json`, its
bridge must call the same commands at its own interception seams: without a bridge not a single
gate works, and the silence looks like "nothing to nitpick". The matchers in `settings.json` therefore
list the tool names in both cases.

## ⚠⚠ A gate executes from the checkout whose path is written into settings.json

…and the project's suite checks the submodule's copy at the pinned commit. Editing a gate
without moving the pointer means live sessions already work the new way while the tests check
the old: move the pointer together with the edit.