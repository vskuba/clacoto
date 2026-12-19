# Deprecated alias registry

> Generated from `clacoto/clacoto/clacoto_alias.py` — do not edit by hand.
> Regenerate with `python -m clacoto.clacoto.clacoto_alias --docs`; the precheck
> `alias` drift check holds the page to the registry.

The layer answers to 133 deprecated aliases. A row records the old name, its
canonical replacement, where the old name still lives, the date the rename landed
(`since`), and the date past which it may be removed (`remove_after`, empty — no date).

Env rows derive from `config_.config_env` (`ConfigEnvVar.replaces`); the package renames
and former-address folds derive from the bootstrap `clacoto_path.py` by reference (a
wheel without it gives no path rows). An extension registers its own deprecated names
in the plugin's repo through the same `DeprecatedAlias` shape (`docs/ecosystem.md`
§3.7); they are not listed here — this page is the base registry alone, identical with
or without an extension installed, as the env page is. The registry never migrates a
caller nor removes an alias by itself — it records, warns at the reader seams, annotates
the search, and gates the tree (`code_lint` kinds `alias_use` / `alias_registration`,
precheck `alias`).

| Old | New | Kind | Where | Since | Remove after | Note |
|-----|-----|------|-------|-------|--------------|------|
| `/tool-stats` | `cct stats` | cct-command | `hooks/claude_hook/claude_hook_tool_stats.py:41` | 2026-12-17 | — | the hook slash command stays live; cct stats is the canonical short entry |
| `AI_FRAMEWORK_QUEUE_TTL` | `AI_FRAMEWORK_DISPATCH_QUEUE_TTL` | constant | `ai_/framework/ai_framework_dispatch.py:174` | 2026-12-17 | — | a consumer test imports it via ai.ai_thread |
| `BACKUP_ENGINE_DUMP_TIMEOUT` | `MYSQL_BACKUP_DUMP_TIMEOUT` | constant | `mysql_/mysql_backup.py:75` | 2026-12-17 | — |  |
| `BACKUP_ENGINE_RESTORE_TIMEOUT` | `MYSQL_BACKUP_RESTORE_TIMEOUT` | constant | `mysql_/mysql_backup.py:76` | 2026-12-17 | — |  |
| `CODE_DEF_ORDER_MAIN_LATE` | `CODE_LINT_MAIN_LATE` | constant | `code_/code_def_order.py:22` | 2026-12-15 | 2027-01-15 |  |
| `CODE_DEF_ORDER_PUBLIC_LATE` | `CODE_LINT_PUBLIC_LATE` | constant | `code_/code_def_order.py:24` | 2026-12-15 | 2027-01-15 |  |
| `CODE_DEF_ORDER_STOP` | `CODE_LINT_STOP` | constant | `code_/code_def_order.py:25` | 2026-12-15 | 2027-01-15 |  |
| `EMAIL_LOCAL_MAX` | `EMAIL_ADDRESS_LOCAL_MAX` | constant | `email_/email_address.py:201` | 2026-12-17 | — |  |
| `EMAIL_SHAPES` | `EMAIL_ADDRESS_SHAPES` | constant | `email_/email_address.py:195` | 2026-12-17 | — |  |
| `EMAIL_TAILS` | `EMAIL_ADDRESS_TAILS` | constant | `email_/email_address.py:196` | 2026-12-17 | — |  |
| `EMAIL_TAILS_FORCED` | `EMAIL_ADDRESS_TAILS_FORCED` | constant | `email_/email_address.py:197` | 2026-12-17 | — |  |
| `EMAIL_TAIL_SEPARATORS` | `EMAIL_ADDRESS_TAIL_SEPARATORS` | constant | `email_/email_address.py:198` | 2026-12-17 | — |  |
| `EMAIL_YEAR_FROM` | `EMAIL_ADDRESS_YEAR_FROM` | constant | `email_/email_address.py:199` | 2026-12-17 | — |  |
| `EMAIL_YEAR_TO` | `EMAIL_ADDRESS_YEAR_TO` | constant | `email_/email_address.py:200` | 2026-12-17 | — |  |
| `PROJECT_AI_ARTIFACT_DIRS` | `CLACOTO_ARTIFACT_DIRS` | constant | `config_/config_root.py:172` | 2026-12-10 | — |  |
| `PROJECT_AI_DIR` | `CLACOTO_DIR` | constant | `config_/config_root.py:170` | 2026-12-10 | — | re-exported through project.project; project_compat_test asserts the identity |
| `PROJECT_AI_ENTRY` | `CLACOTO_ENTRY` | constant | `config_/config_root.py:171` | 2026-12-10 | — |  |
| `PROJECT_LAYOUT_DEFAULTS` | `CONFIG_ROOT_LAYOUT_DEFAULTS` | constant | `project/project_layout.py:12` | 2026-12-16 | 2027-01-15 |  |
| `PROJECT_LAYOUT_FILE` | `CONFIG_ROOT_LAYOUT_FILE` | constant | `project/project_layout.py:13` | 2026-12-16 | 2027-01-15 |  |
| `PROJECT_TOOLS_ENTRY` | `CLACOTO_ENTRY` | constant | `project/project_tools.py:98` | 2026-12-10 | 2027-01-15 | zero callers — nothing reads it; immediate removal candidate |
| `PROJECT_VENV_MODULES_DIR` | `CLACOTO_MODULES_DIR` | constant | `project/project_venv.py:40` | 2026-12-14 | — | internal convenience inside project_venv.py, not consumer-facing |
| `SQLLITE3_TMP_DIR` | `SQLITE3_TMP_DIR` | constant | `sqlite3_/sqlite3_.py:227` | 2026-12-17 | — |  |
| `async_task_running` | `AI_FRAMEWORK_DISPATCH_RUNNING` | constant | `ai_/framework/ai_framework_dispatch.py:175` | 2026-12-17 | — | the running-slots registry; no external reader found |
| `.clacoto/bin/cct` | `cct` | entry-point | `config_/config_root.py:164` | 2026-12-12 | — | survives only as a non-migrated-layout marker (CLACOTO_ENTRY) |
| `bin/project_ai` | `cct` | entry-point | `config_/config_root.py:166` | 2026-12-10 | — | migration marker (PROJECT_LEGACY_ENTRY); migrate removes it |
| `project_ai/bin/project_ai` | `cct` | entry-point | `config_/config_root.py:165` | 2026-12-10 | — | migration marker (CLACOTO_LEGACY_ENTRY) |
| `project_ai_setup` | `cct_setup` | entry-point | `project/bin/project_ai_setup:1` | 2026-12-14 | — | one-line bash exec shim; kept for unmigrated settings.json hook paths |
| `CLACOTO_PLUGIN_EVERYWHERE` | `CLAUDE_PLUGIN_OPTION_EVERYWHERE` | env-var | `scripts/claude_plugin/claude_plugin_launcher.py:87` | 2026-12-12 | — | env fallback: the new name is read first, the old second |
| `CLACOTO_PLUGIN_PYTHON` | `CLAUDE_PLUGIN_OPTION_PYTHON` | env-var | `scripts/claude_plugin/claude_plugin_launcher.py:79` | 2026-12-12 | — | env fallback: the new name is read first, the old second |
| `PROJECT_AI_*` | `CLACOTO_*` | env-var | `project/project.py:112` | 2026-12-10 | — | env fallback: the new name is read first, the old second |
| `PROJECT_AI_NAME` | `CLACOTO_NAME` | env-var | `project/project_tools.py:2996` | 2026-12-10 | — | env fallback: the new name is read first, the old second |
| `PROJECT_AI_PYTHON` | `CLAUDE_PLUGIN_OPTION_PYTHON` | env-var | `scripts/claude_plugin/claude_plugin_launcher.py:79` | 2026-12-12 | — | env fallback: the new name is read first, the old second |
| `SQLLITE3_DIR` | `SQLITE3_DIR` | env-var | `ai_/ai_memory_short.py` | 2026-12-17 | — | env fallback: the new name is read first, the old second |
| `[A-Za-z]+\d+_*` | `LLM_*_API_URL` | env-var | `ai_/ai_local.py:72` | 2026-12-15 | — | machine-shape family fallback (ai_local_env), not a fixed rename; covers every LLM_* suffix, registered on the primary family |
| `AbstractRepository` | `MysqlRepository` | function | `mysql_/mysql_repository.py:221` | 2026-12-17 | — | consumer repositories subclass it via mysql_.repository.abstract_repository |
| `ai_thread_framework_run` | `ai_framework_dispatch_run` | function | `ai_/framework/ai_framework_dispatch.py:173` | 2026-12-17 | — | consumer workers and main_* import it via ai.ai_thread; the module fold answers |
| `backup_engine_dump` | `mysql_backup_dump` | function | `mysql_/mysql_backup.py:73` | 2026-12-17 | — | consumer panel_backup_api modules import it via mysql_.backup_engine |
| `backup_engine_restore` | `mysql_backup_restore` | function | `mysql_/mysql_backup.py:74` | 2026-12-17 | — | consumer panel_backup_api modules import it via mysql_.backup_engine |
| `browser_profile_copy_readonly` | `browser_profile_readonly_copy` | function | `browser/browser_profile.py:193` | 2026-12-17 | — | the action stood before the object; in-tree callers migrated, the old name answers for consumers |
| `browser_profile_read_cookies` | `browser_profile_cookies_read` | function | `browser/browser_profile.py:192` | 2026-12-17 | — | the action stood before the object; in-tree callers migrated, the old name answers for consumers |
| `browser_profile_read_localstorage` | `browser_profile_localstorage_read` | function | `browser/browser_profile.py:191` | 2026-12-17 | — | the action stood before the object; in-tree callers migrated, the old name answers for consumers |
| `code_def_order` | `code_lint` | function | `code_/code_def_order.py:35` | 2026-12-15 | 2027-01-15 | order findings only — the old scope; stale docs still teach it |
| `code_def_order_fix` | `code_lint_fix` | function | `code_/code_def_order.py:51` | 2026-12-15 | 2027-01-15 |  |
| `code_def_order_format` | `code_lint_format` | function | `code_/code_def_order.py:43` | 2026-12-15 | 2027-01-15 |  |
| `email_latin` | `email_address_latin` | function | `email_/email_address.py:194` | 2026-12-17 | — |  |
| `email_local` | `email_address_local` | function | `email_/email_address.py:193` | 2026-12-17 | — |  |
| `email_make` | `email_address_from_name` | function | `email_/email_address.py:192` | 2026-12-17 | — | consumers import email_make/email_local via email_.email_ |
| `mysql_seed_split` | `sql_split_statements` | function | `mysql_/mysql_seed.py:96` | 2026-10-05 | — | a door: two projects call it — find them via the usage journal before removal |
| `project_layer_checkout` | `config_root_layer_checkout` | function | `project/project.py:68` | 2026-12-16 | — |  |
| `project_layer_up` | `config_root_layer_up` | function | `project/project.py:67` | 2026-12-16 | — |  |
| `project_layout` | `config_root_layout` | function | `project/project.py:71` | 2026-12-16 | 2027-01-15 | no live callers; only project_layout_test.py via the shim |
| `project_main_root` | `config_root_main_root` | function | `project/project.py:66` | 2026-12-16 | — |  |
| `project_path_in_install` | `config_root_in_install` | function | `project/project.py:70` | 2026-12-16 | 2027-01-15 | zero live callers; only project__test.py |
| `project_root` | `config_root_project_root` | function | `project/project.py:65` | 2026-12-16 | — | still the layer's own primary name; 17 files import it from project.project |
| `project_root_of_checkout` | `config_root_of_checkout` | function | `project/project.py:69` | 2026-12-16 | 2027-01-15 | zero live callers; only the identity assertion in project__test.py |
| `project_tools_find_local` | `tool_find_project_local_find` | function | `project/project_tools.py:3029` | 2026-12-15 | 2027-01-15 | no callers in repo; kept for older pinned consumer copies |
| `project_tools_local_find` | `tool_find_project_local_find` | function | `project/project_tools.py:3029` | 2026-12-18 | — | the local scorer moved to the tool_ floor (project < tool_); cashier-service-ai clacoto_find.py imports the old name — a lazy door answers it |
| `project_worktree_php_run` | `php_worktree_run` | function | `project/project_worktree_php.py:12` | 2026-12-16 | 2027-01-15 |  |
| `project_worktree_php_test` | `php_worktree_test` | function | `project/project_worktree_php.py:13` | 2026-12-16 | 2027-01-15 |  |
| `project_worktree_php_up` | `php_worktree_up` | function | `project/project_worktree_php.py:14` | 2026-12-16 | 2027-01-15 |  |
| `sql_export_tables` | `mysql_export_tables` | function | `mysql_/mysql_export.py:67` | 2026-12-17 | — | the pymysql dump fallback calls it; external callers via mysql_.sql_export |
| `sql_export_value` | `mysql_export_value` | function | `mysql_/mysql_export.py:66` | 2026-12-17 | — | consumer panel_seed_api and mysql_carry import it via mysql_.sql_export |
| `sqllite3_connect_readonly` | `sqlite3_connect_readonly` | function | `sqlite3_/sqlite3_.py:222` | 2026-12-17 | — | the layer callers migrated to sqlite3_; consumers may still import it via sqllite3.sqllite3_ |
| `sqllite3_copy_readonly` | `sqlite3_readonly_copy` | function | `sqlite3_/sqlite3_.py:223` | 2026-12-17 | — |  |
| `sqllite3_kv_extract` | `sqlite3_kv_extract` | function | `sqlite3_/sqlite3_.py:224` | 2026-12-17 | — |  |
| `sqllite3_llm_short_memory_init` | `ai_memory_short_init` | function | `ai_/ai_memory_short.py:117` | 2026-12-17 | — | the short memory moved to ai_; old callers via sqllite3.sqllite3_llm_short_memory |
| `sqllite3_llm_short_memory_message_add` | `ai_memory_short_message_add` | function | `ai_/ai_memory_short.py:118` | 2026-12-17 | — |  |
| `sqllite3_llm_short_memory_messages` | `ai_memory_short_messages` | function | `ai_/ai_memory_short.py:119` | 2026-12-17 | — |  |
| `sqllite3_read_localstorage` | `sqlite3_localstorage_read` | function | `sqlite3_/sqlite3_.py:225` | 2026-12-17 | — |  |
| `sqllite3_scan_blob` | `sqlite3_blob_scan` | function | `sqlite3_/sqlite3_.py:226` | 2026-12-17 | — |  |
| `tool_cli_closest` | `cli_argparse_closest` | function | `tool_/tool_cli.py:19` | 2026-12-16 | 2027-01-15 | no callers; everyone uses cli_.cli_argparse |
| `tool_recipe_dir` | `tool_recipe_store_dir` | function | `tool_/recipe/tool_recipe_store.py:315` | 2026-12-17 | — | the legacy recipes folder resolver; external consumers may still import it |
| `tool_recipe_load` | `tool_recipe_store_load` | function | `tool_/recipe/tool_recipe_store.py:313` | 2026-12-17 | — | the store reader; internal callers migrated, external consumers may still import it |
| `tool_recipe_save` | `tool_recipe_store_save` | function | `tool_/recipe/tool_recipe_store.py:314` | 2026-12-17 | — | the store writer; external consumers may still import it |
| `tool_typo_prose` | `text_prose_lines` | function | `tool_/tool_typo.py:117` | 2026-12-16 | — | a door with root-aiming of its own, not a pure alias; docs and tests call it |
| `claude_gate_*_seen.json` | `claude_hook_gate_*_seen.json` | hook | `hooks/claude_hook/gate/claude_hook_gate.py:266` | 2026-12-13 | — | one release read-old-write-new (_seen_legacy) |
| `claude_hook.gate.claude_gate_*` | `claude_hook.gate.claude_hook_gate_*` | hook | `clacoto_path.py:845` | 2026-12-13 | — | the gates moved once; folded to saturation in statistics |
| `.clacoto/src/` | `.clacoto/tools/` | layout | `config_/config_root.py:130` | 2026-12-12 | — | CLACOTO_SRC_LEGACY_DIR, the intermediate layout |
| `PROJECT_AI_` | `CLACOTO_` | layout | `project/project_tools.py:1137` | 2026-12-10 | — | migrate codemod: env keys and constants |
| `ProjectAi` | `Clacoto` | layout | `project/project_tools.py:1138` | 2026-12-10 | — | migrate codemod: class names |
| `clacoto` | `.clacoto/core` | layout | `project/project_tools.py:1107` | 2026-12-11 | — | migrate codemod: the layer folder into the layout container |
| `clacoto/` | `.clacoto/core/` | layout | `config_/config_root.py:157` | 2026-12-11 | — | CLACOTO_SUBMODULE_DIR; the rename-era submodule home |
| `harness/` | `hooks/ + scripts/` | layout | `clacoto_path.py:79` | 2026-12-12 | — | former plugin floor, one more release as a fallback |
| `plugin/` | `hooks/ + scripts/` | layout | `clacoto_path.py:739` | 2026-12-11 | — | former floor folded out of module addresses (old-year statistics) |
| `plugins/` | `hooks/ + scripts/` | layout | `clacoto_path.py:81` | 2026-12-11 | — | former floor folded out of module addresses (old-year statistics) |
| `project_ai/` | `.clacoto/` | layout | `config_/config_root.py:135` | 2026-12-10 | — | CLACOTO_LEGACY_DIR; read until migrate --layout |
| `project_ai:begin/end` | `clacoto:begin/end` | layout | `project/project_tools.py:1135` | 2026-12-10 | — | migrate codemod: the CLAUDE.md section markers |
| `project_ai_` | `clacoto_` | layout | `project/project_tools.py:1136` | 2026-12-10 | — | migrate codemod: namespaces and symbols |
| `py_modules` | `clacoto` | layout | `project/project_tools.py:1096` | 2026-12-10 | — | migrate codemod: the submodule home |
| `py_modules/` | `clacoto/` | layout | `config_/config_root.py:158` | 2026-12-10 | — | PROJECT_LEGACY_SUBMODULE_DIR; the submodule home before the rename |
| `src/` | `.clacoto/tools/` | layout | `config_/config_root.py:146` | 2026-12-10 | — | PROJECT_LEGACY_TOOLS_DIR; the former project tools floor |
| `tools/` | `src/clacoto/` | layout | `clacoto_path.py:72` | 2026-12-11 | — | the former flat layout floor; old checkouts keep it (_MARKER_OLD) |
| `ai` | `ai_` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `ai_.ai_thread` | `ai_.framework.ai_framework_dispatch` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `browser_` | `browser` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `clacoto.clacoto_model_guard` | `tests_.tests_model_guard` | module | `clacoto_path.py:92` | 2026-12-18 | — | module move; the alias finder and cct dispatch fold it |
| `claude_.claude_ext` | `claude_plugin.claude_plugin_ext` | module | `clacoto_path.py:825` | 2026-12-12 | — | former address folded for statistics keys (clacoto_path_module_alias) |
| `claude_.hook` | `claude_hook` | module | `clacoto_path.py:825` | 2026-12-12 | — | former address folded for statistics keys (clacoto_path_module_alias) |
| `claude_.plugin` | `claude_plugin` | module | `clacoto_path.py:825` | 2026-12-12 | — | former address folded for statistics keys (clacoto_path_module_alias) |
| `code_.code_def_order` | `code_.code_lint` | module | `code_/code_def_order.py:1` | 2026-12-15 | 2027-01-15 | wrapper shim, emits DeprecationWarning at import; fix the stale docs first |
| `config` | `config_` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `email_.email_` | `email_.email_address` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `gnome_` | `gnome` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `gpu_` | `gpu` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `http_.http_card` | `media_.http_.http_card` | module | `clacoto_path.py:92` | 2026-12-18 | — | module move; the alias finder and cct dispatch fold it |
| `image_.image_sbi` | `media_.image_.image_sbi` | module | `clacoto_path.py:92` | 2026-12-18 | — | module move; the alias finder and cct dispatch fold it |
| `jetbrains_` | `jetbrains` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `microphone` | `microphone_` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `mysql_.backup_engine` | `mysql_.mysql_backup` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `mysql_.repository.abstract_repository` | `mysql_.mysql_repository` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `mysql_.sql_export` | `mysql_.mysql_export` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `person_` | `person` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `project.project_layout` | `config_.config_root` | module | `project/project_layout.py:1` | 2026-12-16 | 2027-01-15 | re-export shim; only its own test imports it |
| `project.project_worktree_php` | `php_.php_worktree` | module | `project/project_worktree_php.py:1` | 2026-12-16 | 2027-01-15 | re-export shim; no callers, core project_worktree imports php_ directly |
| `project_` | `project` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `project_.project_` | `project.project` | module | `clacoto_path.py:92` | 2026-12-14 | — | the namesake module folds with its package |
| `qdrant_` | `qdrant` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `sqllite3` | `sqlite3_` | module | `clacoto_path.py:92` | 2026-12-17 | — | package rename; the alias finder and cct dispatch fold it |
| `sqllite3.sqllite3_` | `sqlite3_.sqlite3_` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `sqllite3.sqllite3_llm_short_memory` | `ai_.ai_memory_short` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `state` | `state_` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `symfony_` | `symfony` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `tests_e2e` | `tests_.e2e` | module | `clacoto_path.py:92` | 2026-12-15 | — | package rename; the alias finder and cct dispatch fold it |
| `tiktok_` | `tiktok` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `tmux_` | `tmux` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `tool_.tool_cli` | `cli_.cli_argparse` | module | `tool_/tool_cli.py:1` | 2026-12-16 | 2027-01-15 | re-exports ToolArgumentParser and tool_cli_closest; docs/cli_argparse.md |
| `translator` | `translator_` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `translator_` | `translate_` | module | `clacoto_path.py:92` | 2026-12-17 | — | package rename; the alias finder and cct dispatch fold it |
| `translator_.translator_` | `translate_.translate_engine` | module | `clacoto_path.py:92` | 2026-12-17 | — | module move; the alias finder and cct dispatch fold it |
| `video_` | `video` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `web_.web_rpc` | `media_.web_.web_rpc` | module | `clacoto_path.py:92` | 2026-12-18 | — | module move; the alias finder and cct dispatch fold it |
| `whatsapp_` | `whatsapp` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
| `x11_` | `x11` | module | `clacoto_path.py:92` | 2026-12-14 | — | package rename; the alias finder and cct dispatch fold it |
