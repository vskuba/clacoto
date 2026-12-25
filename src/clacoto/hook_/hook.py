"""The core's hook records: every check of the layer, one record per event it stands at.

Search: core hook records, HOOKS registration, clacoto.hooks core declaration.

The one source of the dispatcher's wiring: `CLACOTO_HOOK_CHECKS` and `CLACOTO_HOOK_EVENTS`
in `clacoto.clacoto.clacoto_hook` are derived from this list. Every package declares its hooks
the same way: one `hook_/hook.py`, registered in the entry-point group `clacoto.hooks`. Declaring never imports a check: `run` is a string,
`<module>:<function>`, resolved at run time. The order of the list is the order of
running: records and gates run in this order, shows last (the dispatcher's rule).

One record per `(name, event)`: a check whose kind differs by event — `stray_file` is a
`gate` at `PreToolUse` and a `record` elsewhere — is two (or three) records with the same
name and different events. A record's `tools` are the row's matcher and the check's tools
together: a row without a tool filter (a non-tool event) leaves `tools` empty.

Registry: clacoto.hook_.hook:HOOKS
Documentation: hook_records
"""
from clacoto.hook_.hook_record import HookRecord

# The order inside the three M3 rows is the order the old groups ran their checks in —
# the first one to speak was the first one to answer, and that is the behaviour kept.
# The Stop row is deliberately NOT the old group order: `loop` runs FIRST. The live audit of
# 2026-12-21 found the creation hook starved — its siblings routinely blow their wall-time
# ceilings (median Stop total ≈ 2 377 ms) and a slow row ahead of it could eat the dispatch
# before the only hook that can grow the toolbox was ever evaluated.
HOOKS = [
    # PreToolUse on Write|Edit|MultiEdit|NotebookEdit — the write gates.
    HookRecord(
        name='find_first', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_find_first:claude_hook_gate_find_first',
        tools=('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash'),
        budget_ms=100, valve='CLAUDE_GATE_FIND_FIRST_PASS',
        asks='ask the search before acting', follow='search'),
        # not `cancel_once`: this gate holds until the search happens, the second
        # attempt does not pass — its deny is a plain deny, every time
    HookRecord(
        name='tool_exists', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_exists_check:claude_hook_gate_tool_exists_check',
        tools=('Write', 'Edit', 'MultiEdit', 'NotebookEdit'),
        budget_ms=100, cancel_once=True, valve='CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS',
        asks='search the tool exists before writing one', follow='search'),
    HookRecord(
        name='tool_shadow', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_shadow:claude_hook_gate_tool_shadow',
        tools=('Write', 'Edit', 'MultiEdit', 'NotebookEdit'),
        budget_ms=100, cancel_once=True, valve='CLAUDE_GATE_TOOL_SHADOW_PASS',
        asks='search the shadowed name first', follow='search'),
    # PreToolUse on Bash — the Bash gates. The incident of 19.12: one card's
    # `rm -rf /tmp/clacoto-tests-sandbox-*` killed the live test roots of three others.
    # The gate speaks first in the Bash row — before a command with a destructive target
    # reaches any other check, the refusal is the cheapest answer there is.
    HookRecord(
        name='shared_tmp', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_shared_tmp:claude_hook_gate_shared_tmp',
        tools=('Bash',), budget_ms=100, valve='CLAUDE_GATE_SHARED_TMP_PASS',
        asks='delete through the card own scratch only', follow='retry'),
    HookRecord(
        name='test_sandbox', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox:claude_hook_gate_test_sandbox',
        tools=('Bash',), budget_ms=100, valve='CLAUDE_GATE_TEST_SANDBOX_PASS',
        asks='run the suite through the sandbox wrapper', follow='tests_sandbox'),
    HookRecord(
        name='deploy', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy:claude_hook_gate_deploy',
        tools=('Bash',), budget_ms=100, valve='CLAUDE_GATE_DEPLOY_PASS',
        asks='integrate through the loop before landing', follow='deploy_integrate'),
    # The pre-bash segment of the old route denied with stray_file and ran it last —
    # behind a deny it was never reached, so its one cancel question stayed unspent:
    # as a gate here it is skipped the same way.
    HookRecord(
        name='stray_file', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file:claude_hook_gate_stray_file',
        tools=('Bash',), budget_ms=100, cancel_once=True,
        valve='CLAUDE_GATE_STRAY_FILE_PASS',
        asks='look where the output lands', follow='retry'),
    # PreToolUse without a tool filter — the retro OUT hook.
    HookRecord(
        name='retro_out', events=('PreToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_retro_out:claude_hook_gate_retro_out',
        budget_ms=100, valve='CLAUDE_GATE_RETRO_OUT_PASS'),
    # PostToolUse on Bash — the recipe hint and the usage journal.
    HookRecord(
        name='recipe_show', events=('PostToolUse',), kind='show',
        run='clacoto.hook_.claude_hook.claude_hook_recipe_show:claude_hook_recipe_show',
        tools=('Bash',), budget_ms=100),
    HookRecord(
        name='tool_usage', events=('PostToolUse',), kind='record',
        run='clacoto.hook_.claude_hook.claude_hook_tool_usage:claude_hook_tool_usage',
        tools=('Bash',), budget_ms=400),
    # PostToolUse on Write|Edit|MultiEdit — the code-review gate.
    HookRecord(
        name='code_review', events=('PostToolUse',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_code_review:claude_hook_gate_code_review',
        tools=('Write', 'Edit', 'MultiEdit'), budget_ms=100,
        valve='CLAUDE_GATE_CODE_REVIEW_PASS',
        asks='answer the review notes of the batch', follow='retry'),
    # PostToolUse without a tool filter — the retro IN hook.
    HookRecord(
        name='retro_in', events=('PostToolUse',), kind='record',
        run='clacoto.hook_.claude_hook.claude_hook_retro_in:claude_hook_retro_in',
        budget_ms=100),
    # UserPromptSubmit — the stray-file baseline, the statistics and the stats refresh.
    HookRecord(
        name='stray_file', events=('UserPromptSubmit',), kind='record',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file:claude_hook_gate_stray_file',
        budget_ms=100, cancel_once=True, valve='CLAUDE_GATE_STRAY_FILE_PASS',
        asks='look where the output lands', follow='retry'),
    HookRecord(
        name='tool_stats', events=('UserPromptSubmit',), kind='gate',
        run='clacoto.hook_.claude_hook.claude_hook_tool_stats:claude_hook_tool_stats',
        budget_ms=100, asks='show the statistics report to the human'),
    # The cached stats report refreshes itself: one stat of stats.json's age per prompt; a stale
    # model spawns a detached low-priority recollector and the check answers at once (record —
    # never skipped, never holds the turn). The machinery: clacoto.clacoto.clacoto_stats_cache.
    HookRecord(
        name='stats_refresh', events=('UserPromptSubmit',), kind='record',
        run='clacoto.hook_.claude_hook.claude_hook_stats_refresh:claude_hook_stats_refresh',
        budget_ms=100),
    # The search memory (design §7, docs/guide/search_memory.md): the record check builds the outcome
    # drafts of the closed search windows (incremental from a watermark, never holds the turn);
    # the confirmation gate blocks the turn once with the confirm/skip commands, so the agent — not
    # only the human — sees the ask. Both are silent no-ops outside a .clacoto/ project and under
    # TOOL_USAGE_OFF; the gate is silent too on stop_hook_active and in a DSH subagent/card session.
    HookRecord(
        name='outcome_draft', events=('UserPromptSubmit',), kind='record',
        run='clacoto.hook_.claude_hook.claude_hook_outcome_draft:claude_hook_outcome_draft',
        budget_ms=100),
    # Stop — the creation hook first (see the order note above), then the stray-file
    # reminder and the outcome drafts.
    HookRecord(
        name='loop', events=('Stop',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_loop:claude_hook_gate_loop',
        budget_ms=200, valve='CLAUDE_GATE_LOOP_PASS',
        asks='create project or universal tools, or answer the candidates',
        follow='tool-new'),
    HookRecord(
        name='stray_file', events=('Stop',), kind='record',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file:claude_hook_gate_stray_file',
        budget_ms=100, cancel_once=True, valve='CLAUDE_GATE_STRAY_FILE_PASS',
        asks='look where the output lands', follow='retry'),
    HookRecord(
        name='outcome_draft', events=('Stop',), kind='record',
        run='clacoto.hook_.claude_hook.claude_hook_outcome_draft:claude_hook_outcome_draft',
        budget_ms=100),
    HookRecord(
        name='outcome', events=('Stop',), kind='gate',
        run='clacoto.hook_.claude_hook.gate.claude_hook_gate_outcome:claude_hook_gate_outcome',
        budget_ms=100, valve='CLAUDE_GATE_OUTCOME_PASS',
        asks='confirm or skip the outcome drafts', follow='tool_find'),
]
