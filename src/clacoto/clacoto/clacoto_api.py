"""
The base's public API level: one integer an extension checks compatibility against.

Search: base api level, extension compatibility check, min_api_level check, frozen public names,
session start version mismatch line.
Documentation: clacoto_extensions

Each repository carries its own semver (`pyproject.toml`, mirrored in `.claude-plugin/plugin.json`);
compatibility across the ecosystem is NOT checked by comparing those versions — it is checked by
this **API level** (`docs/rule/ecosystem_versioning.md` §1). The level is an integer that moves only when the
base's public seam changes:

* a frozen public name (`CLACOTO_API_NAMES`) is added, removed or renamed;
* a frozen name's signature or guaranteed behaviour changes in a way an extension can notice.

A bug fix or an internal refactor does not move it. The names list and the level move together:
the precheck `api` check stops a change that edits `CLACOTO_API_NAMES` without bumping
`CLACOTO_API_LEVEL`, and the suite holds every frozen name to a live address.

An extension declares the minimal level it needs — `min_api_level` in its registration
(the canonical place, `docs/rule/ecosystem_versioning.md` §1) — and checks it at session start through its
existing SessionStart hook:

    from clacoto.clacoto.clacoto_api import clacoto_api_check
    line = clacoto_api_check(MIN_API_LEVEL, 'my-extension')
    if line:
        print(line)          # one clear line: what to update; never a crash, never silence

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_api     # the level and the frozen names
"""
import sys

# The base's public API level. ⚠ Bump it (and only it) when the public seam changes; the
# precheck `api` check holds the names list below and this number to moving together.
# Level 2 added the machine-refresh stamp seam (`clacoto_machine_stamp`, `clacoto_machine_refresh`)
# the extension SessionStart hooks call to refresh their installed machine pieces once per version.
# Level 3 added the report seam: the report facade (`clacoto_report_*` — the versioned model,
# the reports dir, the section contract and the fixed action API a dashboard page calls) and
# the renderer discovery seam (`clacoto_stats_renderer*` — the group a page renderer registers
# in). An extension on an older base reads the level and degrades to one clear line.
# Level 4 added the core-in-place `tool_` seam project benches call through the core's public
# API (rule 4 — the same one plugins use): the bench row scoring (`tool_find_bench_row_good`,
# `tool_find_bench_row_checks`) and the project find base `ToolFindProject` at its frozen
# address — its public `chain` is the CLI's exact chain, wrapper swap included.
# Level 5 added the read-only accessor seam the pickers read without importing the private
# constants (`file_walk_defaults`, `image_font_pick_defaults`, `clacoto_report_dir`) and the
# one public bootstrap an extension calls to put the base on the path (`clacoto_path_bootstrap`).
# Level 14 added the tool-loop retro contract: the instruction, the parser, the content hash and
# the OUT env reader (`clacoto_retro_*`), so a subagent plugin imports the one contract instead of
# keeping a copy of its own.
# Level 6 added the shared loopback-server access check (`http_guard_token`, `http_guard_allow` — the
# token-file and origin-allowlist mechanics the extension page servers copied between
# themselves) and the subscription same-account sign (`claude_subscription_same` — the
# weekly-reset drift comparison two extension readers copied).
# Level 9 added the shared kit seams of the plugins: the public test seams the plugin suites
# retyped one by one (`tests_plugin_seams_*` — the recording fake systemctl, the hook-card say,
# the without-base and API-mismatch acceptances, the allowlist loader, the floors sign) and the
# canonical layer-bootstrap kit (`project_layer_template_*` — the resolver, hook.sh, root
# finder and conftest rendered from five parameters, with a drift check beside them).
# Level 10 added the atomic text write seam (`file_write_atomic` — the temp-sibling + os.replace
# discipline with the file mode kept, which the config editor and the stats cache each kept for
# themselves), so a cache or an installer writes a whole file without ever showing a half one,
# and the seams an extension dispatcher needed: the facade's step chain in plain text
# (`clacoto_report_chain_plain`, `clacoto_report_step_parts`) and the one CLI entry
# `clacoto_hook_main` grown to take the target from an env var and cap a row by its wait;
# the ship seams close with the one retried gh/git runner of the commit package
# (`commit_pr_retry`, `commit_pr_gh`), which the ship and the env sync each kept beside
# their own commands; and the unit-install seam (`systemd_service_install`) lets a plugin
# installer keep its templates and paths while the base owns the
# compare/backup/reload/enable order.
# Level 11 added the deprecated-alias row shape — `DeprecatedAlias` with its kind vocabulary
# (`CLACOTO_ALIAS_KINDS`) — so an extension registers its own deprecated names in its own repo
# through the base's one shape (docs/rule/extension_declarations.md §3): the row type is core, and a plugin row
# is only honest when the shape is a frozen face.
# Level 12 added the report page's slots action (`clacoto_report_slots_set`, also dispatched as
# `slots.set`): the Tests page shows the machine-wide full-suite cap and changes it through the
# facade, the write, bounds and journal event staying the base's (`tests_.tests_budget`).
# Level 13 added the settings facade (`clacoto_settings_state`, `clacoto_settings_set`): the one
# settings store (key registry, precedence, the sparse file) answers through the core side, so a
# settings page reads every knob with its source and stores a validated change as one
# `setting.set` journal event (`config_/config_setting.py`, the universal store beneath).
# Level 15 added the report facade's reports folder (`clacoto_report_reports_dir`) and the base's
# About-page readers (`docs_about_html`, `docs_about_packaged`): the dashboard reads them through
# the frozen public face, never through the core modules behind them.
# Level 16 added the hook seam: the hook-input readers the delegating hooks read (`claude_hook_cli`,
# `claude_hook_is_tool`, `claude_hook_wanted`, `claude_hook_journal_path`, `claude_hook_transcript_rows`,
# `claude_hook_tool_calls`, `claude_hook_claude_pid`), the hook valve and seen-key memory (`claude_hook_policy_*`),
# the argv parsing kit of the command-inspecting hooks (`claude_hook_argv_*` and its constants), the
# hooks.json builders the plugin regeneration scripts call (`claude_plugin_hooks_*_from`) and the
# runnable-line builder `project_exec`: a plugin hook reaches the base's hook plumbing only at these
# frozen `module:name` addresses, never through the core modules behind them.
# Level 17 added the core retro signal reader (`tool_retro_signal_records`): the Subagents plugin
# reads the core's IN-hook retro records through the frozen public face, never through the core
# module behind it. Level 18 adds the `decision.decide` action to the report facade's fixed action
# table: the Retro page settles a usage decision through the frozen public face, never by
# importing the decisions engine itself.
# Level 20 moved the universal frozen addresses to the separate `clacoto_tools` package
# (`clacoto_tools.<pkg>:name`), keeping the old addresses available through the core alias
# finder for one minor release.
# Level 19 added the About live-example readers (`clacoto_report_live_example`,
# `clacoto_report_result_cases`): the dashboard renders real tool-loop terminal frames and the
# search-result reference through the frozen public face, never through the core modules behind it.
# Level 21 froze two seams the hooks and services of several extensions call and have no other
# way to: the hook answer's renderer input (`clacoto_hook_widgets_stage`) and the append to the
# one journal (`clacoto_journal_append`).
# Level 22 froze the installed plugin copy reader (`clacoto_plugin_registry_records`): the
# session plugin reads WHICH installation is newest through the public face, never by reading
# the registry file or private helpers itself.
# Level 23 froze `clacoto_journal_register`: an extension that writes the journal declares its
# kinds beside its writer (`event_/event.py`).
# Level 24 moved `code_dotted_name` to `clacoto_tools.code_.code_dotted`; the old
# `clacoto.code_.code_dotted` address stays working through a re-export shim.
# Level 25 froze the hook records: `HookRecord`, `hook_record_discover` and the
# `clacoto.hooks` group name, plus `hook_contract_check` — an add-on declares its hooks
# in `hook_/hook.py` as records and proves them with the contract, like the core.
# Level 28 froze the sample proof helper (`widget_proof`) and the hook failure formatter
# (`clacoto_hook_widgets_failure_format`): add-ons prove their approved looks and print the
# failure line through the frozen public face.
# Level 29 froze the hook message: `widget_message` draws its three lines, and
# `claude_hook_answer` with `claude_hook_answer_failure_widget` hand the person and
# the agent their own text. An add-on's hook speaks in the one look without private helpers.
# Level 30 moved the hook seam out of the `gate` folder: the policy and answer names live
# at `claude_hook_policy` / `claude_hook_answer`, the old `gate` addresses answering as aliases.
# Level 31 froze the fresh lists of jobs and tokens a dashboard reads.
# Level 32 froze `JobRecord` (an add-on declares its jobs in `job_/job.py`) and
# `project_registry_list`, the registered projects such a job may walk.
# Level 33 froze the common widget: `hook_widget_common` fills the one widget for
# a hook without its own look, and `clacoto_hook_widget_on` / `clacoto_hook_widget_stage`
# are the one on/off rule and the record hook's happened line; `clacoto_hook_widgets_looks`
# gives the page every hook's approved look and the neutral samples of the common widget.
# Level 34 froze the hook events: `HookEvent` / `HOOK_EVENTS` are the catalogue of
# the 35 events with their outcomes, `hook_event_outcome` reads the outcome of an
# answer, `hook_event_badge` gives its badge in force, and `clacoto_hook_events` gives
# every event with its badges and the registered hooks answering it.
# Level 35 froze `clacoto_hook_widgets_agent_texts`: what every hook tells the agent.
# Level 36 moved the frozen surface with the Settings redesign: the dead page-refresh
# accessor (`clacoto_report_page_refresh_s`, whose setting changed nothing) left the list.
# Level 37 froze `event_note`: the Overview answers write through it.
# Level 38 froze the Human decisions answer and the job store reads the Inspect Overview run uses.
# Level 39 froze the person's own job schedule (read, get, set) and declared job descriptions.
CLACOTO_API_LEVEL = 39

# The frozen plugin-facing surface: every name an extension may import, as `module:name`.
# ⚠ The stability rule of `docs/rule/ecosystem_versioning.md` §1 applies to each entry: extend with defaulted
# parameters, never rename/reorder/delete. The list is rendered into `docs/reference/api_names.md` §1
# by the `api-names` docs block; a change here without a level bump is a precheck stop.
CLACOTO_API_NAMES = (
    'clacoto.clacoto.clacoto_alias:CLACOTO_ALIAS_KINDS',
    'clacoto.clacoto.clacoto_alias:DeprecatedAlias',
    'clacoto.clacoto.clacoto_api:CLACOTO_API_LEVEL',
    'clacoto.clacoto.clacoto_api:CLACOTO_API_NAMES',
    'clacoto.clacoto.clacoto_api:clacoto_api_check',
    'clacoto.clacoto.clacoto_extensions:CLACOTO_EXTENSIONS_GROUP',
    'clacoto.clacoto.clacoto_extensions:CLACOTO_EXTENSIONS_CONTRACT',
    'clacoto.clacoto.clacoto_extensions:CLACOTO_BASE_VERSION',
    'clacoto.clacoto.clacoto_extensions:clacoto_extensions',
    'clacoto.clacoto.clacoto_extensions:clacoto_extensions_tool_roots',
    'clacoto.clacoto.clacoto_extensions:clacoto_extensions_report',
    'clacoto.clacoto.clacoto_extensions:clacoto_plugin_registry_records',
    'clacoto.clacoto.clacoto_machine:clacoto_machine_stamp',
    'clacoto.clacoto.clacoto_machine:clacoto_machine_refresh',
    'clacoto.clacoto.clacoto_report:CLACOTO_REPORT_ACTIONS',
    'clacoto.clacoto.clacoto_report:clacoto_report_action',
    'clacoto.clacoto.clacoto_report:clacoto_report_actions',
    'clacoto.clacoto.clacoto_report:clacoto_report_default_interval',
    'clacoto.clacoto.clacoto_report:clacoto_report_jobs',
    'clacoto.clacoto.clacoto_report:clacoto_report_live_example',
    'clacoto.clacoto.clacoto_report:clacoto_report_memory_edit',
    'clacoto.clacoto.clacoto_report:clacoto_report_memory_forget',
    'clacoto.clacoto.clacoto_report:clacoto_report_model',
    'clacoto.clacoto.clacoto_report:clacoto_report_model_cached',
    'clacoto.clacoto.clacoto_report:clacoto_report_recipe_dismiss',
    'clacoto.clacoto.clacoto_report:clacoto_report_recipe_save',
    'clacoto.clacoto.clacoto_report:clacoto_report_refresh',
    'clacoto.clacoto.clacoto_report:clacoto_report_schema_version',
    'clacoto.clacoto.clacoto_report:clacoto_report_result_cases',
    'clacoto.clacoto.clacoto_report:clacoto_report_sections',
    'clacoto.human_.human_decision:human_decision_answer',
    'clacoto.job_.job_store:job_store_read',
    'clacoto.job_.job_store:job_store_update',
    'clacoto.job_.job_validate:job_validate_time_is_hhmm',
    'clacoto.job_.job_own_schedule:job_own_schedule_read',
    'clacoto.job_.job_own_schedule:job_own_schedule_get',
    'clacoto.job_.job_own_schedule:job_own_schedule_set',
    'clacoto.job_.job_record:job_record_descriptions',
    'clacoto.clacoto.clacoto_report:clacoto_report_sections_collect',
    'clacoto.clacoto.clacoto_report:clacoto_report_sections_contract',
    'clacoto.clacoto.clacoto_report:clacoto_report_sections_group_default',
    'clacoto.clacoto.clacoto_report:clacoto_report_sections_order_default',
    'clacoto.clacoto.clacoto_report:clacoto_report_slots_set',
    'clacoto.clacoto.clacoto_report:clacoto_report_summary',
    'clacoto.clacoto.clacoto_report:clacoto_report_tokens',
    'clacoto.clacoto.clacoto_report:clacoto_report_usage_apply',
    'clacoto.clacoto.clacoto_retro:CLACOTO_RETRO_ASK',
    'clacoto.clacoto.clacoto_retro:CLACOTO_RETRO_KEYS',
    'clacoto.clacoto.clacoto_retro:clacoto_retro_extract',
    'clacoto.clacoto.clacoto_retro:clacoto_retro_hash',
    'clacoto.clacoto.clacoto_retro:clacoto_retro_instruction',
    'clacoto.clacoto.clacoto_retro:clacoto_retro_normalize',
    'clacoto.clacoto.clacoto_retro:clacoto_retro_out_instruction',
    'clacoto.clacoto.clacoto_retro:clacoto_retro_parse',
    'clacoto.clacoto.clacoto_settings:clacoto_settings_set',
    'clacoto.clacoto.clacoto_settings:clacoto_settings_state',
    'clacoto.clacoto.clacoto_stats_cache:clacoto_report_dir',
    'clacoto.clacoto.clacoto_stats_renderer:CLACOTO_STATS_RENDERER_CONTRACT',
    'clacoto.clacoto.clacoto_stats_renderer:CLACOTO_STATS_RENDERER_GROUP',
    'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer',
    'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer_legacy',
    'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer_page',
    'clacoto.clacoto.clacoto_versions:clacoto_versions',
    'clacoto.claude_.session.claude_session_transcript:CLAUDE_SESSION_TRANSCRIPT_ROOT',
    'clacoto.claude_.session.claude_session_transcript:CLAUDE_SESSION_TRANSCRIPT_HOMES',
    'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_path',
    'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_cwd',
    'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_index',
    'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_pass',
    'clacoto.claude_.session.claude_subscription:claude_subscription_same',
    'clacoto_tools.http_.http_guard:http_guard_token',
    'clacoto_tools.http_.http_guard:http_guard_allow',
    'clacoto.tool_.tool_find_bench:tool_find_bench_row_checks',
    'clacoto.tool_.tool_find_bench:tool_find_bench_row_good',
    'clacoto.tool_.tool_find_project:ToolFindProject',
    'clacoto_tools.file_.file_walk:file_walk_defaults',
    'clacoto_tools.image_.image_font_pick:image_font_pick_defaults',
    'clacoto.tool_.tool_usage:TOOL_USAGE_FILE',
    'clacoto.tool_.tool_usage_session:tool_usage_session_counts',
    'clacoto.tool_.tool_usage_decisions:TOOL_USAGE_SIGNALS_VERSION',
    'clacoto.tool_.tool_usage_decisions:TOOL_USAGE_DECISIONS_VERSION',
    # Level 17: the core retro signal reader the Subagents plugin imports through the frozen face.
    'clacoto.tool_.tool_retro_signal:tool_retro_signal_records',
    # The first top-level (not `clacoto.*`) frozen name: the one public bootstrap an extension
    # calls to put the base on the path. It lives at the layer root, beside the package.
    'clacoto_tools.path:clacoto_path_bootstrap',
    # The layout's own floors laid out: the name the generated layer kits call to stand a
    # plugin root's `hooks/`, `scripts/` and `src/` on the path (Level 16), beside the bootstrap.
    'clacoto_tools.path:clacoto_path_expand',
    'clacoto_tools.text_.text_short:text_short',
    'clacoto_tools.code_.code_dotted:code_dotted_name',
    'clacoto.project.project_layer_template:project_layer_template_render',
    'clacoto.project.project_layer_template:project_layer_template_drift',
    'clacoto.project.project_layer_template:project_layer_template_main',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_allow_patterns',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_api_mismatch_speaks_one_line',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_card_says_what_the_wiring_says',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_fake_systemctl',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_floors_point_at_the_repository',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_hook_context',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_never_raises_without_base',
    'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_no_base',
    'clacoto_tools.file_.file_write_atomic:file_write_atomic',
    'clacoto.clacoto.clacoto_report:clacoto_report_chain_plain',
    'clacoto.clacoto.clacoto_report:clacoto_report_step_parts',
    'clacoto.clacoto.clacoto_hook:clacoto_hook_main',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_stage',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_shown',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_looks',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_agent_texts',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_failure_format',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widget_on',
    'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widget_stage',
    'clacoto.hook_.hook_widget:hook_widget_common',
    'clacoto.hook_.hook_event:HookEvent',
    'clacoto.hook_.hook_event:HOOK_EVENTS',
    'clacoto.hook_.hook_event:hook_event_outcome',
    'clacoto.hook_.hook_event:hook_event_badge',
    'clacoto.hook_.hook_event:clacoto_hook_events',
    'clacoto.clacoto.clacoto_journal:clacoto_journal_append',
    'clacoto.clacoto.clacoto_journal:clacoto_journal_register',
    'clacoto.event_.event_note:event_note',
    'clacoto.commit_.commit_pr:commit_pr_retry',
    'clacoto.commit_.commit_pr:commit_pr_gh',
    'clacoto_tools.systemd_.systemd_service:systemd_service_install',
    'clacoto.clacoto.clacoto_report:clacoto_report_reports_dir',
    'clacoto.docs_.docs_about:docs_about_html',
    'clacoto.docs_.docs_about:docs_about_packaged',
    # The hook seam, frozen at the addresses the plugin hooks write (Level 16): the hook floors
    # stand these top-level names on the path, the same way `clacoto_tools.path` stands beside the package.
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_claude_pid',
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_cli',
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_is_tool',
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_journal_path',
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_tool_calls',
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_transcript_rows',
    'clacoto.hook_.claude_hook.claude_hook:claude_hook_wanted',
    'clacoto.hook_.claude_hook.claude_hook_argv:CLAUDE_HOOK_ARGV_ASSIGN_RE',
    'clacoto.hook_.claude_hook.claude_hook_argv:CLAUDE_HOOK_ARGV_LAUNCHERS',
    'clacoto.hook_.claude_hook.claude_hook_argv:CLAUDE_HOOK_ARGV_SHELLS',
    'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_c_texts',
    'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_is_interpreter',
    'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_split',
    'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_words',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_asked',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_forget',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_note',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_noted',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_off',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_remember',
    'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_spot',
    'clacoto.hook_.claude_hook.claude_hook_answer:claude_hook_answer',
    'clacoto.hook_.claude_hook.claude_hook_answer:claude_hook_answer_failure_widget',
    'claude_plugin.claude_plugin_hooks:CLAUDE_PLUGIN_HOOKS_COMMAND',
    'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_build_from',
    'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_text_from',
    'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_write_from',
    'clacoto.project.project:project_exec',
    # Level 25: the hook records — declare in `hook_/hook.py`, prove with the contract.
    'clacoto.hook_.hook_record:HookRecord',
    'clacoto.job_.job_record:JobRecord',
    'clacoto.project.project_registry:project_registry_list',
    'clacoto.hook_.hook_record:HOOK_RECORD_EXTENSION_GROUP',
    'clacoto.hook_.hook_record:hook_record_discover',
    'clacoto.hook_.hook_contract:hook_contract_check',
    'clacoto.widget_.widget:Bar',
    'clacoto.widget_.widget:Break',
    'clacoto.widget_.widget:Command',
    'clacoto.widget_.widget:Gap',
    'clacoto.widget_.widget:Note',
    'clacoto.widget_.widget:Span',
    'clacoto.widget_.widget:Text',
    'clacoto.widget_.widget:Title',
    'clacoto.widget_.widget:Topic',
    'clacoto.widget_.widget:Widget',
    'clacoto.widget_.widget_message:widget_message',
    'clacoto.widget_.widget_plain:widget_plain',
    'clacoto.widget_.widget_terminal:widget_terminal',
    'clacoto.widget_.widget_proof:widget_proof',
)


def clacoto_api_check(min_api_level, name='') -> str:
    """One clear line when an extension needs a newer base API level; '' when it fits.

    Search: check extension min api level, session start compatibility line, base update hint.

    The SessionStart-hook half of the contract: an extension passes the `min_api_level` it
    declares and its own name; the answer is a single line naming what to update, or an empty
    string when the installed base serves the extension. Never raises — a hook that crashes
    on a version mismatch is worse than the mismatch.

    Args:
        min_api_level: the integer level the extension needs; None — no requirement ('').
            An unreadable value is itself reported as one line (never silence).
        name: the extension's name for the line; empty — a generic subject.

    Returns:
        str: '' when compatible, else one line: who needs what, what is installed, what to update.
    """
    if min_api_level is None:
        return ''
    try:
        want = int(min_api_level)
    except (TypeError, ValueError):
        return (f'{name or "an extension"} declares an unreadable min_api_level '
                f'({min_api_level!r}) — declare an integer in the registration')
    if want <= CLACOTO_API_LEVEL:
        return ''
    return (f'{name or "an extension"} needs base API level {want}, the installed clacoto '
            f'provides {CLACOTO_API_LEVEL} — update the base (pip install -U clacoto, '
            f'or refresh the plugin install)')


def _main(argv) -> int:
    """CLI: print the API level and the frozen public names."""
    print(f'CLACOTO_API_LEVEL = {CLACOTO_API_LEVEL}')
    for one in CLACOTO_API_NAMES:
        print(f'  {one}')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
