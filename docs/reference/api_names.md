# Frozen plugin-facing surface — the names an extension may import

> The public seam between the base and its extensions: the level and the frozen `module:name`
> pairs an extension may import. The table is rendered from `clacoto_api.py`; a change to the
> list without a level bump is a precheck stop.

Search: frozen plugin surface names, clacoto API names, extension allowed imports, api level names table

## 1. The frozen list

Each row is one frozen name and the module that must still provide it. The command that
renders this block is `python -m clacoto.docs_.docs_blocks --docs`; the list is rendered from
`clacoto_api.py` and is never edited by hand.

<!-- generated:api-names -->
API level: **39**.

| Name | Address |
|---|---|
| `CLACOTO_ALIAS_KINDS` | `clacoto.clacoto.clacoto_alias` |
| `DeprecatedAlias` | `clacoto.clacoto.clacoto_alias` |
| `CLACOTO_API_LEVEL` | `clacoto.clacoto.clacoto_api` |
| `CLACOTO_API_NAMES` | `clacoto.clacoto.clacoto_api` |
| `clacoto_api_check` | `clacoto.clacoto.clacoto_api` |
| `CLACOTO_EXTENSIONS_GROUP` | `clacoto.clacoto.clacoto_extensions` |
| `CLACOTO_EXTENSIONS_CONTRACT` | `clacoto.clacoto.clacoto_extensions` |
| `CLACOTO_BASE_VERSION` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_extensions` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_extensions_tool_roots` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_extensions_report` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_plugin_registry_records` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_machine_stamp` | `clacoto.clacoto.clacoto_machine` |
| `clacoto_machine_refresh` | `clacoto.clacoto.clacoto_machine` |
| `CLACOTO_REPORT_ACTIONS` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_action` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_actions` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_default_interval` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_jobs` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_live_example` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_memory_edit` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_memory_forget` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_model` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_model_cached` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_recipe_dismiss` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_recipe_save` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_refresh` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_schema_version` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_result_cases` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections` | `clacoto.clacoto.clacoto_report` |
| `human_decision_answer` | `clacoto.human_.human_decision` |
| `job_store_read` | `clacoto.job_.job_store` |
| `job_store_update` | `clacoto.job_.job_store` |
| `job_validate_time_is_hhmm` | `clacoto.job_.job_validate` |
| `job_own_schedule_read` | `clacoto.job_.job_own_schedule` |
| `job_own_schedule_get` | `clacoto.job_.job_own_schedule` |
| `job_own_schedule_set` | `clacoto.job_.job_own_schedule` |
| `job_record_descriptions` | `clacoto.job_.job_record` |
| `clacoto_report_sections_collect` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_contract` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_group_default` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_order_default` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_slots_set` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_summary` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_tokens` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_usage_apply` | `clacoto.clacoto.clacoto_report` |
| `CLACOTO_RETRO_ASK` | `clacoto.clacoto.clacoto_retro` |
| `CLACOTO_RETRO_KEYS` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_extract` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_hash` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_instruction` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_normalize` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_out_instruction` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_parse` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_settings_set` | `clacoto.clacoto.clacoto_settings` |
| `clacoto_settings_state` | `clacoto.clacoto.clacoto_settings` |
| `clacoto_report_dir` | `clacoto.clacoto.clacoto_stats_cache` |
| `CLACOTO_STATS_RENDERER_CONTRACT` | `clacoto.clacoto.clacoto_stats_renderer` |
| `CLACOTO_STATS_RENDERER_GROUP` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_stats_renderer` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_stats_renderer_legacy` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_stats_renderer_page` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_versions` | `clacoto.clacoto.clacoto_versions` |
| `CLAUDE_SESSION_TRANSCRIPT_ROOT` | `clacoto.claude_.session.claude_session_transcript` |
| `CLAUDE_SESSION_TRANSCRIPT_HOMES` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_path` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_cwd` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_index` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_pass` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_subscription_same` | `clacoto.claude_.session.claude_subscription` |
| `http_guard_token` | `clacoto_tools.http_.http_guard` |
| `http_guard_allow` | `clacoto_tools.http_.http_guard` |
| `tool_find_bench_row_checks` | `clacoto.tool_.tool_find_bench` |
| `tool_find_bench_row_good` | `clacoto.tool_.tool_find_bench` |
| `ToolFindProject` | `clacoto.tool_.tool_find_project` |
| `file_walk_defaults` | `clacoto_tools.file_.file_walk` |
| `image_font_pick_defaults` | `clacoto_tools.image_.image_font_pick` |
| `TOOL_USAGE_FILE` | `clacoto.tool_.tool_usage` |
| `tool_usage_session_counts` | `clacoto.tool_.tool_usage_session` |
| `TOOL_USAGE_SIGNALS_VERSION` | `clacoto.tool_.tool_usage_decisions` |
| `TOOL_USAGE_DECISIONS_VERSION` | `clacoto.tool_.tool_usage_decisions` |
| `tool_retro_signal_records` | `clacoto.tool_.tool_retro_signal` |
| `clacoto_path_bootstrap` | `clacoto_tools.path` |
| `clacoto_path_expand` | `clacoto_tools.path` |
| `text_short` | `clacoto_tools.text_.text_short` |
| `code_dotted_name` | `clacoto_tools.code_.code_dotted` |
| `project_layer_template_render` | `clacoto.project.project_layer_template` |
| `project_layer_template_drift` | `clacoto.project.project_layer_template` |
| `project_layer_template_main` | `clacoto.project.project_layer_template` |
| `tests_plugin_seams_allow_patterns` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_api_mismatch_speaks_one_line` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_card_says_what_the_wiring_says` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_fake_systemctl` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_floors_point_at_the_repository` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_hook_context` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_never_raises_without_base` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_no_base` | `clacoto_tools.tests_.tests_plugin_seams` |
| `file_write_atomic` | `clacoto_tools.file_.file_write_atomic` |
| `clacoto_report_chain_plain` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_step_parts` | `clacoto.clacoto.clacoto_report` |
| `clacoto_hook_main` | `clacoto.clacoto.clacoto_hook` |
| `clacoto_hook_widgets_stage` | `clacoto.clacoto.clacoto_hook_widgets` |
| `clacoto_hook_widgets_shown` | `clacoto.clacoto.clacoto_hook_widgets` |
| `clacoto_hook_widgets_looks` | `clacoto.clacoto.clacoto_hook_widgets` |
| `clacoto_hook_widgets_agent_texts` | `clacoto.clacoto.clacoto_hook_widgets` |
| `clacoto_hook_widgets_failure_format` | `clacoto.clacoto.clacoto_hook_widgets` |
| `clacoto_hook_widget_on` | `clacoto.clacoto.clacoto_hook_widgets` |
| `clacoto_hook_widget_stage` | `clacoto.clacoto.clacoto_hook_widgets` |
| `hook_widget_common` | `clacoto.hook_.hook_widget` |
| `HookEvent` | `clacoto.hook_.hook_event` |
| `HOOK_EVENTS` | `clacoto.hook_.hook_event` |
| `hook_event_outcome` | `clacoto.hook_.hook_event` |
| `hook_event_badge` | `clacoto.hook_.hook_event` |
| `clacoto_hook_events` | `clacoto.hook_.hook_event` |
| `clacoto_journal_append` | `clacoto.clacoto.clacoto_journal` |
| `clacoto_journal_register` | `clacoto.clacoto.clacoto_journal` |
| `event_note` | `clacoto.event_.event_note` |
| `commit_pr_retry` | `clacoto.commit_.commit_pr` |
| `commit_pr_gh` | `clacoto.commit_.commit_pr` |
| `systemd_service_install` | `clacoto_tools.systemd_.systemd_service` |
| `clacoto_report_reports_dir` | `clacoto.clacoto.clacoto_report` |
| `docs_about_html` | `clacoto.docs_.docs_about` |
| `docs_about_packaged` | `clacoto.docs_.docs_about` |
| `claude_hook_claude_pid` | `clacoto.hook_.claude_hook.claude_hook` |
| `claude_hook_cli` | `clacoto.hook_.claude_hook.claude_hook` |
| `claude_hook_is_tool` | `clacoto.hook_.claude_hook.claude_hook` |
| `claude_hook_journal_path` | `clacoto.hook_.claude_hook.claude_hook` |
| `claude_hook_tool_calls` | `clacoto.hook_.claude_hook.claude_hook` |
| `claude_hook_transcript_rows` | `clacoto.hook_.claude_hook.claude_hook` |
| `claude_hook_wanted` | `clacoto.hook_.claude_hook.claude_hook` |
| `CLAUDE_HOOK_ARGV_ASSIGN_RE` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `CLAUDE_HOOK_ARGV_LAUNCHERS` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `CLAUDE_HOOK_ARGV_SHELLS` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `claude_hook_argv_c_texts` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `claude_hook_argv_is_interpreter` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `claude_hook_argv_split` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `claude_hook_argv_words` | `clacoto.hook_.claude_hook.claude_hook_argv` |
| `claude_hook_policy_asked` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_policy_forget` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_policy_note` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_policy_noted` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_policy_off` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_policy_remember` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_policy_spot` | `clacoto.hook_.claude_hook.claude_hook_policy` |
| `claude_hook_answer` | `clacoto.hook_.claude_hook.claude_hook_answer` |
| `claude_hook_answer_failure_widget` | `clacoto.hook_.claude_hook.claude_hook_answer` |
| `CLAUDE_PLUGIN_HOOKS_COMMAND` | `claude_plugin.claude_plugin_hooks` |
| `claude_plugin_hooks_build_from` | `claude_plugin.claude_plugin_hooks` |
| `claude_plugin_hooks_text_from` | `claude_plugin.claude_plugin_hooks` |
| `claude_plugin_hooks_write_from` | `claude_plugin.claude_plugin_hooks` |
| `project_exec` | `clacoto.project.project` |
| `HookRecord` | `clacoto.hook_.hook_record` |
| `JobRecord` | `clacoto.job_.job_record` |
| `project_registry_list` | `clacoto.project.project_registry` |
| `HOOK_RECORD_EXTENSION_GROUP` | `clacoto.hook_.hook_record` |
| `hook_record_discover` | `clacoto.hook_.hook_record` |
| `hook_contract_check` | `clacoto.hook_.hook_contract` |
| `Bar` | `clacoto.widget_.widget` |
| `Break` | `clacoto.widget_.widget` |
| `Command` | `clacoto.widget_.widget` |
| `Gap` | `clacoto.widget_.widget` |
| `Note` | `clacoto.widget_.widget` |
| `Span` | `clacoto.widget_.widget` |
| `Text` | `clacoto.widget_.widget` |
| `Title` | `clacoto.widget_.widget` |
| `Topic` | `clacoto.widget_.widget` |
| `Widget` | `clacoto.widget_.widget` |
| `widget_message` | `clacoto.widget_.widget_message` |
| `widget_plain` | `clacoto.widget_.widget_plain` |
| `widget_terminal` | `clacoto.widget_.widget_terminal` |
| `widget_proof` | `clacoto.widget_.widget_proof` |
<!-- /generated:api-names -->

## 2. Contracts behind the names

* **Session counts.** `tool_usage_session_counts` returns
  `{sessionId: {'runs', 'finds', 'failed', 'recipes', 'tools': {name: N}, 'projects': {project: {tool: N}}}}`;
  a read error answers `{}` rather than raising, and the result is cached while the unified
  journal's live segment `(mtime_ns, size)` and the legacy fallback's stamp stay unchanged. The
  base also keeps `tool_usage_session_overall` (not in the frozen table) for its own overall
  tally. The live sessions table (`--live`) and its panel graduated with the session
  machinery; the base keeps the journal tally and the frozen counts provider.
* **Usage journal.** Append-only JSONL at `~/.cache/tool_usage/usage.jsonl`, mode `0600`;
  `TOOL_USAGE_FILE` changes the path and `TOOL_USAGE_OFF=1` turns it off. Records carry `t`,
  `kind` (`run` | `find` | `recipe`), `project`, optional `session` and `cwd`, and
  `synthetic` / `origin` markers; only module names, return codes, seconds and search words
  are written — run arguments are not. By kind: `run` — `name`, `rc` (absent on hook records),
  `sec`; `find` — `query`, `hits`, `n`, `best`, `weak`; `recipe` — `recipe`, `root`.
  Every event is also dual-written to the unified event journal, and readers project `tool.*`
  back and merge the legacy file (`CLACOTO_JOURNAL_READ=0` reads legacy only). Writers stay in
  the base; extensions read through `tool_usage_session_counts`.
* **Transcript locator.** `CLAUDE_SESSION_TRANSCRIPT_ROOT` is `~/.claude/projects`;
  `CLAUDE_SESSION_TRANSCRIPT_HOMES` is the comma-separated list of project roots searched for a
  session folder (default `~/projects/*,/srv/www/*,~/*`). The transcript module imports only the
  standard library, so the base keeps the locator while the session machinery lives in its
  extension.
* **Moved helper.** `claude_session_switch_short(text, limit)` moved with the session plugin;
  `agent_tip` imports it from there. The old private `_claude_session_switch_short` stays as an alias there, not in the base
  ([../tool/claude_plugin_ext.md](../tool/claude_plugin_ext.md) §3.2).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          164f5ed4
-->
