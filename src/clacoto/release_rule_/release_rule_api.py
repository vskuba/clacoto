"""The frozen API names by level, edited by hand on every API change.

Search: release lint API levels, frozen names, min_api_level.
Documentation: deploy_lint
"""
from clacoto_tools.file_.file_walk import file_walk
from pathlib import Path
import ast
from clacoto.release_rule_.release_rule_base import _lint_prune_source

_LINT_API_LEVELS = {
    1: (
        'clacoto.clacoto.clacoto_api:CLACOTO_API_LEVEL',
        'clacoto.clacoto.clacoto_api:CLACOTO_API_NAMES',
        'clacoto.clacoto.clacoto_api:clacoto_api_check',
        'clacoto.clacoto.clacoto_extensions:CLACOTO_BASE_VERSION',
        'clacoto.clacoto.clacoto_extensions:CLACOTO_EXTENSIONS_CONTRACT',
        'clacoto.clacoto.clacoto_extensions:CLACOTO_EXTENSIONS_GROUP',
        'clacoto.clacoto.clacoto_extensions:clacoto_extensions',
        'clacoto.clacoto.clacoto_extensions:clacoto_extensions_report',
        'clacoto.clacoto.clacoto_extensions:clacoto_extensions_tool_roots',
        'clacoto.clacoto.clacoto_versions:clacoto_versions',
        'clacoto.claude_.session.claude_session_transcript:CLAUDE_SESSION_TRANSCRIPT_HOMES',
        'clacoto.claude_.session.claude_session_transcript:CLAUDE_SESSION_TRANSCRIPT_ROOT',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_cwd',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_index',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_pass',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_path',
        'clacoto.tool_.tool_usage:TOOL_USAGE_FILE',
        'clacoto.tool_.tool_usage_decisions:TOOL_USAGE_DECISIONS_VERSION',
        'clacoto.tool_.tool_usage_decisions:TOOL_USAGE_SIGNALS_VERSION',
        'clacoto.tool_.tool_usage_session:tool_usage_session_counts',
    ),
    2: (
        'clacoto.clacoto.clacoto_machine:clacoto_machine_refresh',
        'clacoto.clacoto.clacoto_machine:clacoto_machine_stamp',
    ),
    3: (
        'clacoto.clacoto.clacoto_report:CLACOTO_REPORT_ACTIONS',
        'clacoto.clacoto.clacoto_report:clacoto_report_action',
        'clacoto.clacoto.clacoto_report:clacoto_report_actions',
        'clacoto.clacoto.clacoto_report:clacoto_report_default_interval',
        'clacoto.clacoto.clacoto_report:clacoto_report_memory_edit',
        'clacoto.clacoto.clacoto_report:clacoto_report_memory_forget',
        'clacoto.clacoto.clacoto_report:clacoto_report_model',
        'clacoto.clacoto.clacoto_report:clacoto_report_model_cached',
        'clacoto.clacoto.clacoto_report:clacoto_report_recipe_dismiss',
        'clacoto.clacoto.clacoto_report:clacoto_report_recipe_save',
        'clacoto.clacoto.clacoto_report:clacoto_report_refresh',
        'clacoto.clacoto.clacoto_report:clacoto_report_schema_version',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_collect',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_contract',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_group_default',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_order_default',
        'clacoto.clacoto.clacoto_report:clacoto_report_summary',
        'clacoto.clacoto.clacoto_report:clacoto_report_usage_apply',
        'clacoto.clacoto.clacoto_stats_renderer:CLACOTO_STATS_RENDERER_CONTRACT',
        'clacoto.clacoto.clacoto_stats_renderer:CLACOTO_STATS_RENDERER_GROUP',
        'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer',
        'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer_legacy',
        'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer_page',
    ),
    4: (
        'clacoto.tool_.tool_find_bench:tool_find_bench_row_checks',
        'clacoto.tool_.tool_find_bench:tool_find_bench_row_good',
        'clacoto.tool_.tool_find_project:ToolFindProject',
    ),
    5: (
        'clacoto.clacoto.clacoto_stats_cache:clacoto_report_dir',
    ),
    6: (
        'clacoto.claude_.session.claude_subscription:claude_subscription_same',
    ),
    7: (
        'clacoto_tools.code_.code_dotted:code_dotted_name',
    ),
    9: (
        'clacoto.project.project_layer_template:project_layer_template_drift',
        'clacoto.project.project_layer_template:project_layer_template_main',
        'clacoto.project.project_layer_template:project_layer_template_render',
    ),
    10: (
        'clacoto.clacoto.clacoto_hook:clacoto_hook_main',
        'clacoto.clacoto.clacoto_report:clacoto_report_chain_plain',
        'clacoto.clacoto.clacoto_report:clacoto_report_step_parts',
        'clacoto.commit_.commit_pr:commit_pr_gh',
        'clacoto.commit_.commit_pr:commit_pr_retry',
    ),
    11: (
        'clacoto.clacoto.clacoto_alias:CLACOTO_ALIAS_KINDS',
        'clacoto.clacoto.clacoto_alias:DeprecatedAlias',
    ),
    12: (
        'clacoto.clacoto.clacoto_report:clacoto_report_slots_set',
    ),
    13: (
        'clacoto.clacoto.clacoto_settings:clacoto_settings_set',
        'clacoto.clacoto.clacoto_settings:clacoto_settings_state',
    ),
    14: (
        'clacoto.clacoto.clacoto_retro:CLACOTO_RETRO_ASK',
        'clacoto.clacoto.clacoto_retro:CLACOTO_RETRO_KEYS',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_extract',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_hash',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_instruction',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_normalize',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_out_instruction',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_parse',
    ),
    15: (
        'clacoto.clacoto.clacoto_report:clacoto_report_reports_dir',
        'clacoto.docs_.docs_about:docs_about_html',
        'clacoto.docs_.docs_about:docs_about_packaged',
    ),
    16: (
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
        'claude_plugin.claude_plugin_hooks:CLAUDE_PLUGIN_HOOKS_COMMAND',
        'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_build_from',
        'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_text_from',
        'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_write_from',
    ),
    17: (
        'clacoto.tool_.tool_retro_signal:tool_retro_signal_records',
    ),
    19: (
        'clacoto.clacoto.clacoto_report:clacoto_report_live_example',
        'clacoto.clacoto.clacoto_report:clacoto_report_result_cases',
    ),
    20: (
        'clacoto.project.project:project_exec',
        'clacoto_tools.file_.file_walk:file_walk_defaults',
        'clacoto_tools.file_.file_write_atomic:file_write_atomic',
        'clacoto_tools.http_.http_guard:http_guard_allow',
        'clacoto_tools.http_.http_guard:http_guard_token',
        'clacoto_tools.image_.image_font_pick:image_font_pick_defaults',
        'clacoto_tools.path:clacoto_path_bootstrap',
        'clacoto_tools.path:clacoto_path_expand',
        'clacoto_tools.systemd_.systemd_service:systemd_service_install',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_allow_patterns',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_api_mismatch_speaks_one_line',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_card_says_what_the_wiring_says',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_fake_systemctl',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_floors_point_at_the_repository',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_hook_context',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_never_raises_without_base',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_no_base',
        'clacoto_tools.text_.text_short:text_short',
    ),
    21: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_stage',
        'clacoto.clacoto.clacoto_journal:clacoto_journal_append',
    ),
    22: (
        'clacoto.clacoto.clacoto_extensions:clacoto_plugin_registry_records',
    ),
    23: (
        'clacoto.clacoto.clacoto_journal:clacoto_journal_register',
    ),
    24: (
        'clacoto_tools.code_.code_dotted:code_dotted_name',
    ),
    25: (
        'clacoto.hook_.hook_contract:hook_contract_check',
        'clacoto.hook_.hook_record:HOOK_RECORD_EXTENSION_GROUP',
        'clacoto.hook_.hook_record:HookRecord',
        'clacoto.hook_.hook_record:hook_record_discover',
    ),
    26: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_shown',
    ),
    27: (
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
        'clacoto.widget_.widget_plain:widget_plain',
        'clacoto.widget_.widget_terminal:widget_terminal',
    ),
    28: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_failure_format',
        'clacoto.widget_.widget_proof:widget_proof',
    ),
    29: (
        'clacoto.hook_.claude_hook.claude_hook_answer:claude_hook_answer',
        'clacoto.hook_.claude_hook.claude_hook_answer:claude_hook_answer_failure_widget',
        'clacoto.widget_.widget_message:widget_message',
    ),
    30: (
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_asked',
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_forget',
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_note',
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_noted',
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_off',
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_remember',
        'clacoto.hook_.claude_hook.claude_hook_policy:claude_hook_policy_spot',
    ),
    31: (
        'clacoto.clacoto.clacoto_report:clacoto_report_jobs',
        'clacoto.clacoto.clacoto_report:clacoto_report_tokens',
    ),
    32: (
        'clacoto.job_.job_record:JobRecord',
        'clacoto.project.project_registry:project_registry_list',
    ),
    33: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widget_on',
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widget_stage',
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_looks',
        'clacoto.hook_.hook_widget:hook_widget_common',
    ),
    34: (
        'clacoto.hook_.hook_event:HookEvent',
        'clacoto.hook_.hook_event:HOOK_EVENTS',
        'clacoto.hook_.hook_event:hook_event_outcome',
        'clacoto.hook_.hook_event:hook_event_badge',
        'clacoto.hook_.hook_event:clacoto_hook_events',
    ),
    35: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_agent_texts',
    ),
    # 36 froze no new name: it left the list — the dead `clacoto_report_page_refresh_s`,
    # whose setting changed nothing since the former report page went.
    36: (),
    37: (
        'clacoto.event_.event_note:event_note',
    ),
    38: (
        'clacoto.human_.human_decision:human_decision_answer',
        'clacoto.job_.job_store:job_store_read',
        'clacoto.job_.job_store:job_store_update',
        'clacoto.job_.job_validate:job_validate_time_is_hhmm',
    ),
    39: (
        'clacoto.job_.job_own_schedule:job_own_schedule_get',
        'clacoto.job_.job_own_schedule:job_own_schedule_read',
        'clacoto.job_.job_own_schedule:job_own_schedule_set',
        'clacoto.job_.job_record:job_record_descriptions',
    ),
}

def _lint_imported_frozen_names(root):
    """`module:name` -> API level of every frozen core name imported by non-test files."""
    levels = {}
    for level, names in _LINT_API_LEVELS.items():
        for name in names:
            levels[name] = level
    found = {}
    for path in sorted(file_walk(Path(root), suffixes=('.py',), prune=_lint_prune_source)):
        if path.name.endswith('_test.py') or path.name.startswith('test_'):
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            for alias in node.names:
                address = f'{node.module}:{alias.name}'
                if address in levels:
                    found[address] = levels[address]
    return found
