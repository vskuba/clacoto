"""The one registry of every deprecated alias the layer still answers to: old name, new name, place, dates.

Search: deprecated alias registry, old name to new name, when was this renamed, alias removal date,
which aliases are still supported, deprecated import path, the alias docs table, a plugin's own
alias rows, extension deprecated names registry.

The layer renames things often (the branding move, the core/tools split, the trailing-underscore
drop, the src-layout move) and keeps the old names working for consumers — but the knowledge of
*what was renamed, where the old name still lives, and when it may go* sprawled across comments,
`TRANSITION` markers and stale docs. This module is the one place that knowledge lives, on the
`clacoto_hook` / `config_env` precedent: a tuple of `DeprecatedAlias` records, readers that answer
from it, a generated docs page (`docs/alias_registry.md`), and gates that hold the tree to it.

## What is registered here, and what only by reference

* **Here, as data:** function/object aliases, re-export shim modules, constant rebinds, door
  functions, entry-point shims and markers, layout directories, hook renames, codemod pairs.
* **Env rows — derived, never copied:** an env rename is registered in `config_.config_env` itself
  (the `ConfigEnvVar.replaces` field); `clacoto_alias_rows` imports the registry and derives the
  env rows at call time. The env docs page gets a `Replaces` column from the same field.
* **`clacoto_path` rows — derived by reference:** the package renames (`CLACOTO_PATH_RENAMED`),
  the former-address folds (`_LEGACY_MODULE_PREFIXES`) and the gate-stats fold live in the
  bootstrap `clacoto_path.py`; the rows are derived from those tables through a **lazy import**
  at call time. A wheel without `clacoto_path` degrades silently (no path rows), exactly like
  `_project_tools_fold_renamed`. The bootstrap never imports this module — only `os`/`sys` there.
* **Plugin rows — registered in the plugin's own repo, never folded in:** a deprecated name an
  extension ships gets its row in the extension's repository, built from this module's
  `DeprecatedAlias` (the dependency rule lets the plugin import the base, never the reverse):
  a `kind` from `CLACOTO_ALIAS_KINDS`, a `where` relative to the plugin's root, the same date
  fields, a `note` naming the removal event; the plugin's own suite holds the row to them. The
  readers, page and wall here answer for base rows only — the precheck resolves every row's
  `where` against its own tree, so a folded foreign path would stop the base over another
  repository's debt. This is the documented way a plugin-side bridge stops being invisible
  **without a plugin name in the base** (rules 5/6, `docs/ecosystem.md` §3.7).

## The readers

* `clacoto_alias_of(old, kind='')` — the row for an old name (exact, then env family, then the
  machine shape, then module-prefix folding); `None` when the name is not a registered alias.
* `clacoto_alias_rows(kind='')` — every row: the static tuple plus the derived env and path rows.
* `clacoto_alias_warn(old, new, kind)` — one `stderr` line per old name per process, at the reader
  seams (the cct dispatch, the env fallbacks, the search annotation). Silent under
  `CLACOTO_USAGE_PROBE` and under pytest unless `CLACOTO_ALIAS_WARN` asks for it.
* `clacoto_alias_page()` / `clacoto_alias_page_drift(path)` — the generated docs page and its drift.
* `clacoto_alias_sites(path, root)` — the AST scan for alias *sites* (an `old = new` rebind, a
  re-export shim, an `import … as old` in a deprecated module): the completeness gate's eyes.
* `clacoto_alias_expired(today='')` — the rows whose `remove_after` has passed: the wall.

## The boundary

This is core (`clacoto.clacoto`). It imports the tool-side `config_env` (legal, core → tool) and
the bootstrap `clacoto_path` lazily. `config_env` never imports it — the `replaces` field is plain
data, so the tool side stays stdlib-only and the bootstrap stays `os`/`sys`.

The registry never migrates a caller and never removes an alias by itself: it records, warns,
annotates and gates. The migration and the removals are later phases, driven by the usage journal
and the `remove_after` dates written here.
"""
import ast
import datetime
import fnmatch
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

from clacoto.config_.config_env import CONFIG_ENV_VARS

# The kinds a row may carry. `constant` covers the re-exported constant rebinds; `layout` the
# directory moves and the codemod pairs; `cct-command` a run-name rename (none built-in today —
# the project's `clacoto_resolve` table is project data and never enters this registry).
CLACOTO_ALIAS_KINDS = ('function', 'module', 'cct-command', 'env-var', 'hook',
                       'entry-point', 'layout', 'constant')

# The env fallback dates: the commit the rename landed (git log -S). The env rows themselves are
# derived from config_env.replaces; only their `since` metadata lives here, so config_env stays
# a plain declaration with one extra field.
_CLACOTO_ALIAS_ENV_SINCE = {
    'PROJECT_AI_NAME': '2026-12-10',
    'PROJECT_AI_*': '2026-12-10',
    'PROJECT_AI_PYTHON': '2026-12-12',
    'CLACOTO_PLUGIN_PYTHON': '2026-12-12',
    'CLACOTO_PLUGIN_EVERYWHERE': '2026-12-12',
    'LLM_*_API_URL': '2026-12-15',
    'SQLLITE3_DIR': '2026-12-17',
}

# The reader seam where each old env name still supplies a value (the `where` of the derived row).
# The declaring entry's owner is the place to ask; this is the place the fallback actually runs.
_CLACOTO_ALIAS_ENV_WHERE = {
    'PROJECT_AI_NAME': 'project/project_tools.py:2996',
    'PROJECT_AI_*': 'project/project.py:112',
    'PROJECT_AI_PYTHON': 'scripts/claude_plugin/claude_plugin_launcher.py:79',
    'CLACOTO_PLUGIN_PYTHON': 'scripts/claude_plugin/claude_plugin_launcher.py:79',
    'CLACOTO_PLUGIN_EVERYWHERE': 'scripts/claude_plugin/claude_plugin_launcher.py:87',
    'LLM_*_API_URL': 'ai_/ai_local.py:72',
}

# The package-rename dates: the underscore drop (e341eee1) and the later tests_ move (6bfa8953).
# The placement-audit module moves (2026-12-17) carry their own date; the composer moves
# out of the media floors (2026-12-18) carry theirs too.
_CLACOTO_ALIAS_PATH_SINCE = '2026-12-14'
_CLACOTO_ALIAS_PATH_SINCE_EXTRA = {'tests_e2e': '2026-12-15',
                                   'ai_.ai_thread': '2026-12-17',
                                   'mysql_.backup_engine': '2026-12-17',
                                   'mysql_.sql_export': '2026-12-17',
                                   'mysql_.repository.abstract_repository': '2026-12-17',
                                   'sqllite3': '2026-12-17',
                                   'sqllite3.sqllite3_': '2026-12-17',
                                   'sqllite3.sqllite3_llm_short_memory': '2026-12-17',
                                   'translator_': '2026-12-17',
                                   'translator_.translator_': '2026-12-17',
                                   'email_.email_': '2026-12-17',
                                   'http_.http_card': '2026-12-18',
                                   'image_.image_sbi': '2026-12-18',
                                   'web_.web_rpc': '2026-12-18',
                                   'clacoto.clacoto_model_guard': '2026-12-18'}


class DeprecatedAlias(NamedTuple):
    """One deprecated alias: the old name, its replacement, where it lives, and its dates.

    `old` is the name as written (a function, a module address, a cct run name, an env key, a
    hook stem, a directory); `new` the canonical replacement. `where` is `package/module.py:line`
    relative to `src/clacoto` (or a root-relative path for `clacoto_path.py`, `hooks/`, `scripts/`,
    `bin/`). `since` is the YYYY-MM-DD the rename landed; `remove_after` the YYYY-MM-DD past which
    the alias may be removed ('' — no date set, the alias stays until a consumer is found).
    `note` carries the callers / the removal precondition.
    """

    old: str
    new: str
    kind: str
    where: str
    since: str
    remove_after: str
    note: str = ''


# The static rows: everything that is not an env rename (config_env.replaces) and not a
# clacoto_path table entry (derived by reference). Ordered by kind, then old name.
CLACOTO_ALIASES = (
    # — functions / objects: the moved layout resolver (project.py, the core/tools split) —
    DeprecatedAlias('project_root', 'config_root_project_root', 'function',
                    'project/project.py:65', '2026-12-16', '',
                    'still the layer\'s own primary name; 17 files import it from project.project'),
    DeprecatedAlias('project_main_root', 'config_root_main_root', 'function',
                    'project/project.py:66', '2026-12-16', '', ''),
    DeprecatedAlias('project_layer_up', 'config_root_layer_up', 'function',
                    'project/project.py:67', '2026-12-16', '', ''),
    DeprecatedAlias('project_layer_checkout', 'config_root_layer_checkout', 'function',
                    'project/project.py:68', '2026-12-16', '', ''),
    DeprecatedAlias('project_root_of_checkout', 'config_root_of_checkout', 'function',
                    'project/project.py:69', '2026-12-16', '2027-01-15',
                    'zero live callers; only the identity assertion in project__test.py'),
    DeprecatedAlias('project_path_in_install', 'config_root_in_install', 'function',
                    'project/project.py:70', '2026-12-16', '2027-01-15',
                    'zero live callers; only project__test.py'),
    DeprecatedAlias('project_layout', 'config_root_layout', 'function',
                    'project/project.py:71', '2026-12-16', '2027-01-15',
                    'no live callers; only project_layout_test.py via the shim'),
    DeprecatedAlias('project_tools_find_local', 'tool_find_project_local_find', 'function',
                    'project/project_tools.py:3029', '2026-12-15', '2027-01-15',
                    'no callers in repo; kept for older pinned consumer copies'),
    DeprecatedAlias('project_tools_local_find', 'tool_find_project_local_find', 'function',
                    'project/project_tools.py:3029', '2026-12-18', '',
                    'the local scorer moved to the tool_ floor (project < tool_); cashier-service-ai '
                    'clacoto_find.py imports the old name — a lazy door answers it'),
    DeprecatedAlias('tool_cli_closest', 'cli_argparse_closest', 'function',
                    'tool_/tool_cli.py:19', '2026-12-16', '2027-01-15',
                    'no callers; everyone uses cli_.cli_argparse'),
    # — doors: a public function under the old name whose body moved to a tool package —
    DeprecatedAlias('mysql_seed_split', 'sql_split_statements', 'function',
                    'mysql_/mysql_seed.py:96', '2026-10-05', '',
                    'a door: two projects call it — find them via the usage journal before removal'),
    DeprecatedAlias('tool_typo_prose', 'text_prose_lines', 'function',
                    'tool_/tool_typo.py:117', '2026-12-16', '',
                    'a door with root-aiming of its own, not a pure alias; docs and tests call it'),
    # — the recipe store reader/writer (the file-prefix rule: tool_recipe_store_*) —
    DeprecatedAlias('tool_recipe_load', 'tool_recipe_store_load', 'function',
                    'tool_/recipe/tool_recipe_store.py:313', '2026-12-17', '',
                    'the store reader; internal callers migrated, external consumers may still import it'),
    DeprecatedAlias('tool_recipe_save', 'tool_recipe_store_save', 'function',
                    'tool_/recipe/tool_recipe_store.py:314', '2026-12-17', '',
                    'the store writer; external consumers may still import it'),
    DeprecatedAlias('tool_recipe_dir', 'tool_recipe_store_dir', 'function',
                    'tool_/recipe/tool_recipe_store.py:315', '2026-12-17', '',
                    'the legacy recipes folder resolver; external consumers may still import it'),
    # — the PHP suite re-exports (the php_ move) —
    DeprecatedAlias('project_worktree_php_run', 'php_worktree_run', 'function',
                    'project/project_worktree_php.py:12', '2026-12-16', '2027-01-15', ''),
    DeprecatedAlias('project_worktree_php_test', 'php_worktree_test', 'function',
                    'project/project_worktree_php.py:13', '2026-12-16', '2027-01-15', ''),
    DeprecatedAlias('project_worktree_php_up', 'php_worktree_up', 'function',
                    'project/project_worktree_php.py:14', '2026-12-16', '2027-01-15', ''),
    # — the code_def_order wrappers (the order rules moved into code_lint) —
    DeprecatedAlias('code_def_order', 'code_lint', 'function',
                    'code_/code_def_order.py:35', '2026-12-15', '2027-01-15',
                    'order findings only — the old scope; stale docs still teach it'),
    DeprecatedAlias('code_def_order_format', 'code_lint_format', 'function',
                    'code_/code_def_order.py:43', '2026-12-15', '2027-01-15', ''),
    DeprecatedAlias('code_def_order_fix', 'code_lint_fix', 'function',
                    'code_/code_def_order.py:51', '2026-12-15', '2027-01-15', ''),
    # — the placement-audit renames: ai_.ai_thread moved to ai_/framework —
    DeprecatedAlias('ai_thread_framework_run', 'ai_framework_dispatch_run', 'function',
                    'ai_/framework/ai_framework_dispatch.py:173', '2026-12-17', '',
                    'consumer workers and main_* import it via ai.ai_thread; the module fold answers'),
    DeprecatedAlias('backup_engine_dump', 'mysql_backup_dump', 'function',
                    'mysql_/mysql_backup.py:73', '2026-12-17', '',
                    'consumer panel_backup_api modules import it via mysql_.backup_engine'),
    DeprecatedAlias('backup_engine_restore', 'mysql_backup_restore', 'function',
                    'mysql_/mysql_backup.py:74', '2026-12-17', '',
                    'consumer panel_backup_api modules import it via mysql_.backup_engine'),
    DeprecatedAlias('sql_export_value', 'mysql_export_value', 'function',
                    'mysql_/mysql_export.py:66', '2026-12-17', '',
                    'consumer panel_seed_api and mysql_carry import it via mysql_.sql_export'),
    DeprecatedAlias('sql_export_tables', 'mysql_export_tables', 'function',
                    'mysql_/mysql_export.py:67', '2026-12-17', '',
                    'the pymysql dump fallback calls it; external callers via mysql_.sql_export'),
    DeprecatedAlias('AbstractRepository', 'MysqlRepository', 'function',
                    'mysql_/mysql_repository.py:221', '2026-12-17', '',
                    'consumer repositories subclass it via mysql_.repository.abstract_repository'),
    DeprecatedAlias('sqllite3_connect_readonly', 'sqlite3_connect_readonly', 'function',
                    'sqlite3_/sqlite3_.py:222', '2026-12-17', '',
                    'the layer callers migrated to sqlite3_; consumers may still import it '
                    'via sqllite3.sqllite3_'),
    DeprecatedAlias('sqllite3_copy_readonly', 'sqlite3_readonly_copy', 'function',
                    'sqlite3_/sqlite3_.py:223', '2026-12-17', '', ''),
    DeprecatedAlias('sqllite3_kv_extract', 'sqlite3_kv_extract', 'function',
                    'sqlite3_/sqlite3_.py:224', '2026-12-17', '', ''),
    DeprecatedAlias('sqllite3_read_localstorage', 'sqlite3_localstorage_read', 'function',
                    'sqlite3_/sqlite3_.py:225', '2026-12-17', '', ''),
    DeprecatedAlias('sqllite3_scan_blob', 'sqlite3_blob_scan', 'function',
                    'sqlite3_/sqlite3_.py:226', '2026-12-17', '', ''),
    DeprecatedAlias('sqllite3_llm_short_memory_init', 'ai_memory_short_init', 'function',
                    'ai_/ai_memory_short.py:117', '2026-12-17', '',
                    'the short memory moved to ai_; old callers via sqllite3.sqllite3_llm_short_memory'),
    DeprecatedAlias('sqllite3_llm_short_memory_message_add', 'ai_memory_short_message_add', 'function',
                    'ai_/ai_memory_short.py:118', '2026-12-17', '', ''),
    DeprecatedAlias('sqllite3_llm_short_memory_messages', 'ai_memory_short_messages', 'function',
                    'ai_/ai_memory_short.py:119', '2026-12-17', '', ''),
    DeprecatedAlias('email_make', 'email_address_from_name', 'function',
                    'email_/email_address.py:192', '2026-12-17', '',
                    'consumers import email_make/email_local via email_.email_'),
    DeprecatedAlias('email_local', 'email_address_local', 'function',
                    'email_/email_address.py:193', '2026-12-17', '', ''),
    DeprecatedAlias('email_latin', 'email_address_latin', 'function',
                    'email_/email_address.py:194', '2026-12-17', '', ''),
    # — the browser_profile grammar renames: the action moves to the end —
    DeprecatedAlias('browser_profile_read_localstorage', 'browser_profile_localstorage_read',
                    'function', 'browser/browser_profile.py:191', '2026-12-17', '',
                    'the action stood before the object; in-tree callers migrated, '
                    'the old name answers for consumers'),
    DeprecatedAlias('browser_profile_read_cookies', 'browser_profile_cookies_read', 'function',
                    'browser/browser_profile.py:192', '2026-12-17', '',
                    'the action stood before the object; in-tree callers migrated, '
                    'the old name answers for consumers'),
    DeprecatedAlias('browser_profile_copy_readonly', 'browser_profile_readonly_copy', 'function',
                    'browser/browser_profile.py:193', '2026-12-17', '',
                    'the action stood before the object; in-tree callers migrated, '
                    'the old name answers for consumers'),
    # — re-export shim modules —
    DeprecatedAlias('tool_.tool_cli', 'cli_.cli_argparse', 'module',
                    'tool_/tool_cli.py:1', '2026-12-16', '2027-01-15',
                    're-exports ToolArgumentParser and tool_cli_closest; docs/cli_argparse.md'),
    DeprecatedAlias('project.project_layout', 'config_.config_root', 'module',
                    'project/project_layout.py:1', '2026-12-16', '2027-01-15',
                    're-export shim; only its own test imports it'),
    DeprecatedAlias('project.project_worktree_php', 'php_.php_worktree', 'module',
                    'project/project_worktree_php.py:1', '2026-12-16', '2027-01-15',
                    're-export shim; no callers, core project_worktree imports php_ directly'),
    DeprecatedAlias('code_.code_def_order', 'code_.code_lint', 'module',
                    'code_/code_def_order.py:1', '2026-12-15', '2027-01-15',
                    'wrapper shim, emits DeprecationWarning at import; fix the stale docs first'),
    # — cct command short names —
    DeprecatedAlias('/tool-stats', 'cct stats', 'cct-command',
                    'hooks/claude_hook/claude_hook_tool_stats.py:41', '2026-12-17', '',
                    'the hook slash command stays live; cct stats is the canonical short entry'),
    # — constants re-exported under the old name —
    DeprecatedAlias('PROJECT_AI_DIR', 'CLACOTO_DIR', 'constant',
                    'config_/config_root.py:170', '2026-12-10', '',
                    're-exported through project.project; project_compat_test asserts the identity'),
    DeprecatedAlias('PROJECT_AI_ENTRY', 'CLACOTO_ENTRY', 'constant',
                    'config_/config_root.py:171', '2026-12-10', '', ''),
    DeprecatedAlias('PROJECT_AI_ARTIFACT_DIRS', 'CLACOTO_ARTIFACT_DIRS', 'constant',
                    'config_/config_root.py:172', '2026-12-10', '', ''),
    DeprecatedAlias('PROJECT_TOOLS_ENTRY', 'CLACOTO_ENTRY', 'constant',
                    'project/project_tools.py:98', '2026-12-10', '2027-01-15',
                    'zero callers — nothing reads it; immediate removal candidate'),
    DeprecatedAlias('PROJECT_VENV_MODULES_DIR', 'CLACOTO_MODULES_DIR', 'constant',
                    'project/project_venv.py:40', '2026-12-14', '',
                    'internal convenience inside project_venv.py, not consumer-facing'),
    DeprecatedAlias('PROJECT_LAYOUT_DEFAULTS', 'CONFIG_ROOT_LAYOUT_DEFAULTS', 'constant',
                    'project/project_layout.py:12', '2026-12-16', '2027-01-15', ''),
    DeprecatedAlias('PROJECT_LAYOUT_FILE', 'CONFIG_ROOT_LAYOUT_FILE', 'constant',
                    'project/project_layout.py:13', '2026-12-16', '2027-01-15', ''),
    DeprecatedAlias('CODE_DEF_ORDER_MAIN_LATE', 'CODE_LINT_MAIN_LATE', 'constant',
                    'code_/code_def_order.py:22', '2026-12-15', '2027-01-15', ''),
    DeprecatedAlias('CODE_DEF_ORDER_PUBLIC_LATE', 'CODE_LINT_PUBLIC_LATE', 'constant',
                    'code_/code_def_order.py:24', '2026-12-15', '2027-01-15', ''),
    DeprecatedAlias('CODE_DEF_ORDER_STOP', 'CODE_LINT_STOP', 'constant',
                    'code_/code_def_order.py:25', '2026-12-15', '2027-01-15', ''),
    DeprecatedAlias('AI_FRAMEWORK_QUEUE_TTL', 'AI_FRAMEWORK_DISPATCH_QUEUE_TTL', 'constant',
                    'ai_/framework/ai_framework_dispatch.py:174', '2026-12-17', '',
                    'a consumer test imports it via ai.ai_thread'),
    DeprecatedAlias('async_task_running', 'AI_FRAMEWORK_DISPATCH_RUNNING', 'constant',
                    'ai_/framework/ai_framework_dispatch.py:175', '2026-12-17', '',
                    'the running-slots registry; no external reader found'),
    DeprecatedAlias('BACKUP_ENGINE_DUMP_TIMEOUT', 'MYSQL_BACKUP_DUMP_TIMEOUT', 'constant',
                    'mysql_/mysql_backup.py:75', '2026-12-17', '', ''),
    DeprecatedAlias('BACKUP_ENGINE_RESTORE_TIMEOUT', 'MYSQL_BACKUP_RESTORE_TIMEOUT', 'constant',
                    'mysql_/mysql_backup.py:76', '2026-12-17', '', ''),
    DeprecatedAlias('SQLLITE3_TMP_DIR', 'SQLITE3_TMP_DIR', 'constant',
                    'sqlite3_/sqlite3_.py:227', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_SHAPES', 'EMAIL_ADDRESS_SHAPES', 'constant',
                    'email_/email_address.py:195', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_TAILS', 'EMAIL_ADDRESS_TAILS', 'constant',
                    'email_/email_address.py:196', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_TAILS_FORCED', 'EMAIL_ADDRESS_TAILS_FORCED', 'constant',
                    'email_/email_address.py:197', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_TAIL_SEPARATORS', 'EMAIL_ADDRESS_TAIL_SEPARATORS', 'constant',
                    'email_/email_address.py:198', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_YEAR_FROM', 'EMAIL_ADDRESS_YEAR_FROM', 'constant',
                    'email_/email_address.py:199', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_YEAR_TO', 'EMAIL_ADDRESS_YEAR_TO', 'constant',
                    'email_/email_address.py:200', '2026-12-17', '', ''),
    DeprecatedAlias('EMAIL_LOCAL_MAX', 'EMAIL_ADDRESS_LOCAL_MAX', 'constant',
                    'email_/email_address.py:201', '2026-12-17', '', ''),
    # — hook renames —
    DeprecatedAlias('claude_gate_*_seen.json', 'claude_hook_gate_*_seen.json', 'hook',
                    'hooks/claude_hook/gate/claude_hook_gate.py:266', '2026-12-13', '',
                    'one release read-old-write-new (_seen_legacy)'),
    # — entry points: the bash shim and the migration markers —
    DeprecatedAlias('project_ai_setup', 'cct_setup', 'entry-point',
                    'project/bin/project_ai_setup:1', '2026-12-14', '',
                    'one-line bash exec shim; kept for unmigrated settings.json hook paths'),
    DeprecatedAlias('bin/project_ai', 'cct', 'entry-point',
                    'config_/config_root.py:166', '2026-12-10', '',
                    'migration marker (PROJECT_LEGACY_ENTRY); migrate removes it'),
    DeprecatedAlias('project_ai/bin/project_ai', 'cct', 'entry-point',
                    'config_/config_root.py:165', '2026-12-10', '',
                    'migration marker (CLACOTO_LEGACY_ENTRY)'),
    DeprecatedAlias('.clacoto/bin/cct', 'cct', 'entry-point',
                    'config_/config_root.py:164', '2026-12-12', '',
                    'survives only as a non-migrated-layout marker (CLACOTO_ENTRY)'),
    # — layout directories —
    DeprecatedAlias('project_ai/', '.clacoto/', 'layout',
                    'config_/config_root.py:135', '2026-12-10', '',
                    'CLACOTO_LEGACY_DIR; read until migrate --layout'),
    DeprecatedAlias('src/', '.clacoto/tools/', 'layout',
                    'config_/config_root.py:146', '2026-12-10', '',
                    'PROJECT_LEGACY_TOOLS_DIR; the former project tools floor'),
    DeprecatedAlias('.clacoto/src/', '.clacoto/tools/', 'layout',
                    'config_/config_root.py:130', '2026-12-12', '',
                    'CLACOTO_SRC_LEGACY_DIR, the intermediate layout'),
    DeprecatedAlias('py_modules/', 'clacoto/', 'layout',
                    'config_/config_root.py:158', '2026-12-10', '',
                    'PROJECT_LEGACY_SUBMODULE_DIR; the submodule home before the rename'),
    DeprecatedAlias('clacoto/', '.clacoto/core/', 'layout',
                    'config_/config_root.py:157', '2026-12-11', '',
                    'CLACOTO_SUBMODULE_DIR; the rename-era submodule home'),
    DeprecatedAlias('tools/', 'src/clacoto/', 'layout',
                    'clacoto_path.py:72', '2026-12-11', '',
                    'the former flat layout floor; old checkouts keep it (_MARKER_OLD)'),
    DeprecatedAlias('harness/', 'hooks/ + scripts/', 'layout',
                    'clacoto_path.py:79', '2026-12-12', '',
                    'former plugin floor, one more release as a fallback'),
    DeprecatedAlias('plugins/', 'hooks/ + scripts/', 'layout',
                    'clacoto_path.py:81', '2026-12-11', '',
                    'former floor folded out of module addresses (old-year statistics)'),
    DeprecatedAlias('plugin/', 'hooks/ + scripts/', 'layout',
                    'clacoto_path.py:739', '2026-12-11', '',
                    'former floor folded out of module addresses (old-year statistics)'),
    # — the migrate codemod pairs (a third copy of the rename knowledge; drift-checked) —
    DeprecatedAlias('project_ai_', 'clacoto_', 'layout',
                    'project/project_tools.py:1136', '2026-12-10', '',
                    'migrate codemod: namespaces and symbols'),
    DeprecatedAlias('PROJECT_AI_', 'CLACOTO_', 'layout',
                    'project/project_tools.py:1137', '2026-12-10', '',
                    'migrate codemod: env keys and constants'),
    DeprecatedAlias('ProjectAi', 'Clacoto', 'layout',
                    'project/project_tools.py:1138', '2026-12-10', '',
                    'migrate codemod: class names'),
    DeprecatedAlias('project_ai:begin/end', 'clacoto:begin/end', 'layout',
                    'project/project_tools.py:1135', '2026-12-10', '',
                    'migrate codemod: the CLAUDE.md section markers'),
    DeprecatedAlias('py_modules', 'clacoto', 'layout',
                    'project/project_tools.py:1096', '2026-12-10', '',
                    'migrate codemod: the submodule home'),
    DeprecatedAlias('clacoto', '.clacoto/core', 'layout',
                    'project/project_tools.py:1107', '2026-12-11', '',
                    'migrate codemod: the layer folder into the layout container'),
)

CLACOTO_ALIAS_BY_OLD = {a.old: a for a in CLACOTO_ALIASES}

# The old names already spoken about in this process — the warn-once set.
_CLACOTO_ALIAS_WARNED: set = set()

# A `where` line suffix: `package/module.py:65`.
_CLACOTO_ALIAS_WHERE_LINE = re.compile(r'^(.*?):(\d+)$')

# The env-name shape (uppercase, digits, `*`): a `replaces` value of this shape means the entry
# is the deprecated old name and `replaces` is the new name; any other value (a machine-shape
# pattern) means the entry is the new family and the value describes the old names it answers for.
_CLACOTO_ALIAS_ENV_SHAPE = re.compile(r'^[A-Z0-9_*]+$')

# An UPPER_CASE module constant: a leading capital, then capitals/digits/underscores. The
# constant-reuse test judges only these — a lowercase rebind is a function/object alias candidate.
_CLACOTO_ALIAS_CONST_SHAPE = re.compile(r'^[A-Z][A-Z0-9_]*$')


def clacoto_alias_rows(kind: str = '') -> list:
    """Every deprecated-alias row: the static tuple plus the derived env and clacoto_path rows.

    Search: every deprecated alias row, the full alias registry list, aliases of one kind

    The env rows come from `config_env.replaces` (the rename is registered there, once); the
    package renames and former-address folds come from `clacoto_path` through a lazy import —
    by reference, never copied. A wheel without `clacoto_path` gives no path rows (silent).

    Args:
        kind: only rows of this kind; empty — every kind.

    Returns:
        list[DeprecatedAlias]: the rows, static first then env then path, each kind in old order.
    """
    rows = list(CLACOTO_ALIASES)
    rows.extend(_clacoto_alias_env_rows())
    rows.extend(_clacoto_alias_path_rows())
    if kind:
        rows = [one for one in rows if one.kind == kind]
    return rows


def clacoto_alias_of(old: str, kind: str = '') -> DeprecatedAlias | None:
    """The row for an old name, or None when the name is not a registered deprecated alias.

    Search: is this name a deprecated alias, the replacement for an old name, look up an alias

    The match order: exact old name; an env family (`PROJECT_AI_*` covers `PROJECT_AI_FOO`);
    the machine shape (`XX9_LARGE_API_URL`); then module-address folding — a leading `clacoto.`
    is dropped, a renamed package head folds (`project_.project_tools` → the `project_` row),
    and a former statistics address folds (`claude_.hook…` → `claude_hook…`).

    Args:
        old: the name as written — a function, a module address, an env key, a run name.
        kind: only match a row of this kind; empty — any kind.

    Returns:
        DeprecatedAlias | None: the row, or None.
    """
    rows = clacoto_alias_rows(kind)
    for one in rows:
        if one.old == old:
            return one
    for one in rows:
        if '*' in one.old and one.kind in ('env-var', 'hook') and fnmatch.fnmatch(old, one.old):
            return one
    for one in rows:
        if one.kind == 'env-var' and not _CLACOTO_ALIAS_ENV_SHAPE.match(one.old) \
                and re.match(one.old, old):
            return one
    # Module-address folding: a leading `clacoto.` is dropped, then a module row matches the
    # address whole or as its dotted head (`project_.project_tools` → the `project_` package row,
    # `claude_.hook.gate.x` → the `claude_.hook` former-address row).
    name = old[len('clacoto.'):] if old.startswith('clacoto.') else old
    for one in rows:
        if one.kind == 'module' and (one.old == name or name.startswith(one.old + '.')):
            return one
    return None


def clacoto_alias_warn(old: str, new: str = '', kind: str = '') -> None:
    """Speak once per old name per process: `deprecated: old -> new (kind, removal date)`.

    Search: warn about a deprecated alias, the deprecated name stderr note, warn once per alias

    Called at the reader seams — the cct dispatch after the package fold, the env fallbacks where
    the old name supplied the value, the search annotation. Silent under `CLACOTO_USAGE_PROBE`
    (a probe is not a person) and under pytest unless `CLACOTO_ALIAS_WARN` asks for it (a test
    that pins the warning sets it). The removal date comes from the row when one is registered.

    Args:
        old: the deprecated name that was just used.
        new: the canonical replacement; empty — taken from the row.
        kind: the row kind to speak; empty — taken from the row.
    """
    if os.environ.get('CLACOTO_USAGE_PROBE', '').strip():
        return
    if 'PYTEST_CURRENT_TEST' in os.environ and not os.environ.get('CLACOTO_ALIAS_WARN', '').strip():
        return
    if old in _CLACOTO_ALIAS_WARNED:
        return
    _CLACOTO_ALIAS_WARNED.add(old)
    row = clacoto_alias_of(old, kind)
    new = new or (row.new if row else '')
    kind = kind or (row.kind if row else '')
    removal = f', removal {row.remove_after}' if row and row.remove_after else ''
    print(f'deprecated: {old} -> {new} ({kind}{removal})', file=sys.stderr)


def clacoto_alias_env_warn(name: str) -> None:
    """Warn once if `name` is a registered deprecated env key that just supplied a value.

    Search: warn when a deprecated env name supplies a value, the env fallback alias note

    A current env name (no row) gives no warning. The caller is an env reader seam — the
    launcher's interpreter/everywhere chains, the plugin hook's option reader, the layer's
    `CLACOTO_*` fallback. The registry's own valve (probe / pytest) decides silence.

    Args:
        name: the env key that supplied the value.
    """
    if clacoto_alias_of(name, 'env-var') is not None:
        clacoto_alias_warn(name, kind='env-var')


def clacoto_alias_page() -> str:
    """The docs page (`docs/alias_registry.md`), generated from the registry alone.

    Search: generate the alias registry docs page, the deprecated alias markdown table

    Returns:
        str: the markdown page — one row per alias, sorted by kind then old name.
    """
    rows = sorted(clacoto_alias_rows(), key=lambda one: (one.kind, one.old))
    lines = [
        '# Deprecated alias registry',
        '',
        '> Generated from `clacoto/clacoto/clacoto_alias.py` — do not edit by hand.',
        '> Regenerate with `python -m clacoto.clacoto.clacoto_alias --docs`; the precheck',
        '> `alias` drift check holds the page to the registry.',
        '',
        f'The layer answers to {len(rows)} deprecated aliases. A row records the old name, its',
        'canonical replacement, where the old name still lives, the date the rename landed',
        '(`since`), and the date past which it may be removed (`remove_after`, empty — no date).',
        '',
        'Env rows derive from `config_.config_env` (`ConfigEnvVar.replaces`); the package renames',
        'and former-address folds derive from the bootstrap `clacoto_path.py` by reference (a',
        'wheel without it gives no path rows). An extension registers its own deprecated names',
        'in the plugin\'s repo through the same `DeprecatedAlias` shape (`docs/ecosystem.md`',
        '§3.7); they are not listed here — this page is the base registry alone, identical with',
        'or without an extension installed, as the env page is. The registry never migrates a',
        'caller nor removes an alias by itself — it records, warns at the reader seams, annotates',
        'the search, and gates the tree (`code_lint` kinds `alias_use` / `alias_registration`,',
        'precheck `alias`).',
        '',
        '| Old | New | Kind | Where | Since | Remove after | Note |',
        '|-----|-----|------|-------|-------|--------------|------|',
    ]
    for one in rows:
        note = one.note.replace('|', '\\|')
        lines.append(f'| `{one.old}` | `{one.new}` | {one.kind} | `{one.where}` | '
                     f'{one.since} | {one.remove_after or "—"} | {note} |')
    lines.append('')
    return '\n'.join(lines)


def clacoto_alias_page_drift(path) -> list:
    """Does the committed docs page match the page generated from the registry.

    Search: alias registry docs drift check, does the alias docs page match the registry

    Args:
        path: the markdown file to compare (usually `docs/alias_registry.md`).

    Returns:
        list[dict]: findings (`where`, `what`, `level`); empty — in sync. A missing file is drift.
    """
    path = Path(path)
    want = clacoto_alias_page()
    try:
        have = path.read_text(encoding='utf-8')
    except OSError:
        return [{'where': str(path), 'what': 'the alias registry docs page is missing',
                 'level': 'stop'}]
    if have != want:
        return [{'where': str(path),
                 'what': 'the alias registry docs page drifted from clacoto_alias.py — '
                         'regenerate with `python -m clacoto.clacoto.clacoto_alias --docs`',
                 'level': 'stop'}]
    return []


def clacoto_alias_sites(path, root='.') -> list:
    """The alias *sites* in one module: an `old = new` rebind, a re-export shim, an `import … as old`.

    Search: find alias sites in a module, the old=new rebind scan, re-export shim detection

    The completeness gate's eyes (`code_lint` `alias_registration`, precheck `alias`). A site is
    a candidate deprecated alias by shape; whether it is registered is the caller's question
    (`clacoto_alias_of`). Test files give no sites — a test's local shorthand is not a
    consumer-facing alias. The shapes:

    * a module-level `old = new` Name rebind whose two names are kin (one ends with the other,
      they share a trailing word, or they are the same words reordered) — the object-alias
      pattern; a `pytest_*` target is the pytest API, never an alias. An UPPER_CASE constant
      bound to an imported cross-prefix UPPER_CASE constant is the `constant_reuse` sub-shape —
      a reuse, not a rename; the gate holds it advisory, never a wall;
    * a re-export-only shim module (docstring + imports + `__all__` + Name rebinds, nothing else)
      — the site is the module address itself;
    * an `import … as old` / `from … import new as old` in a module whose docstring says
      deprecated — the re-exported old name.

    Args:
        path: the module file.
        root: the tree root the module address is relative to.

    Returns:
        list[dict]: `old`, `line`, `shape` ('assign' | 'constant_reuse' | 'shim' | 'reexport');
        [] for a test or a file that does not parse. 'constant_reuse' is an UPPER_CASE constant
        rebind of an imported cross-prefix constant — a reuse, not a renamed old name; the gate
        treats it as advisory (see `_clacoto_alias_constant_reuse`).
    """
    path = Path(path)
    if _clacoto_alias_is_test(path):
        return []
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
        return []
    return clacoto_alias_sites_tree(tree, path, root)


def clacoto_alias_sites_tree(tree, path, root='.') -> list:
    """The alias sites of an already-parsed module — the same scan, no second parse.

    Search: alias sites from a parsed tree, the old=new rebind scan without a reparse

    `code_lint` holds the parsed tree already and calls this; `clacoto_alias_sites` parses the
    file and delegates here. A test file gives no sites — the caller routes it away first.

    Args:
        tree: the parsed module (`ast.parse`).
        path: the module file (for the shim's module address).
        root: the tree root the module address is relative to.

    Returns:
        list[dict]: `old`, `line`, `shape` ('assign' | 'constant_reuse' | 'shim' | 'reexport').
    """
    path = Path(path)
    out = []
    imported = _clacoto_alias_imported_names(tree)
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Name):
            target, value = node.targets[0].id, node.value.id
            if _clacoto_alias_kin(target, value):
                shape = ('constant_reuse'
                         if _clacoto_alias_constant_reuse(target, value, imported) else 'assign')
                out.append({'old': target, 'line': node.lineno, 'shape': shape})

    if _clacoto_alias_shim(tree):
        out.append({'old': _clacoto_alias_module_address(path, root), 'line': 1, 'shape': 'shim'})

    if _clacoto_alias_deprecated_doc(tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.asname and alias.asname != alias.name:
                        out.append({'old': alias.asname, 'line': node.lineno, 'shape': 'reexport'})
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname and alias.asname != alias.name:
                        out.append({'old': alias.asname, 'line': node.lineno, 'shape': 'reexport'})
    return out


def clacoto_alias_expired(today: str = '') -> list:
    """The rows whose `remove_after` has passed — the aliases that may now be removed.

    Search: which aliases are past their removal date, expired deprecated aliases, the removal wall

    Args:
        today: the YYYY-MM-DD to judge against; empty — the current date.

    Returns:
        list[DeprecatedAlias]: the rows with a `remove_after` strictly before `today`.
    """
    today = today or datetime.date.today().isoformat()
    return [one for one in clacoto_alias_rows()
            if one.remove_after and one.remove_after < today]


def _clacoto_alias_env_rows() -> list:
    """The env rows, derived from `config_env.replaces` — the rename is registered there, once.

    A `replaces` of the env-name shape means the entry is the deprecated old name (old = the
    entry name, new = replaces); any other value is a machine-shape pattern the new family
    answers for (old = the pattern, new = the entry name). The `since` metadata lives in
    `_CLACOTO_ALIAS_ENV_SINCE`; the `where` is the declaring entry's owner.
    """
    out = []
    for var in CONFIG_ENV_VARS:
        if not var.replaces:
            continue
        if _CLACOTO_ALIAS_ENV_SHAPE.match(var.replaces):
            old, new = var.name, var.replaces
            note = 'env fallback: the new name is read first, the old second'
        else:
            old, new = var.replaces, var.name
            note = ('machine-shape family fallback (ai_local_env), not a fixed rename; '
                    'covers every LLM_* suffix, registered on the primary family')
        out.append(DeprecatedAlias(old, new, 'env-var',
                                   _CLACOTO_ALIAS_ENV_WHERE.get(var.name, var.owner),
                                   _CLACOTO_ALIAS_ENV_SINCE.get(var.name, ''), '', note))
    return out


def _clacoto_alias_path_rows() -> list:
    """The clacoto_path rows, derived by reference through a lazy import — never copied.

    The package renames (`CLACOTO_PATH_RENAMED`), the namesake-module fold (`project_.project_`),
    the former-address folds (`_LEGACY_MODULE_PREFIXES`) and the gate-stats fold. A wheel without
    `clacoto_path` gives no rows (silent), exactly like `_project_tools_fold_renamed`.
    """
    try:
        import clacoto_path
    except ImportError:
        return []

    out = []
    for old, new in clacoto_path.CLACOTO_PATH_RENAMED.items():
        since = _CLACOTO_ALIAS_PATH_SINCE_EXTRA.get(old, _CLACOTO_ALIAS_PATH_SINCE)
        note = ('module move; the alias finder and cct dispatch fold it' if '.' in old
                else 'package rename; the alias finder and cct dispatch fold it')
        out.append(DeprecatedAlias(old, new, 'module', 'clacoto_path.py:92', since, '', note))
        if old == 'project_':
            out.append(DeprecatedAlias('project_.project_', 'project.project', 'module',
                                       'clacoto_path.py:92', since, '',
                                       'the namesake module folds with its package'))
    for old_parts, new_parts in clacoto_path._LEGACY_MODULE_PREFIXES.items():
        out.append(DeprecatedAlias('.'.join(old_parts), '.'.join(new_parts), 'module',
                                   'clacoto_path.py:825', '2026-12-12', '',
                                   'former address folded for statistics keys (clacoto_path_module_alias)'))
    out.append(DeprecatedAlias('claude_hook.gate.claude_gate_*', 'claude_hook.gate.claude_hook_gate_*',
                               'hook', 'clacoto_path.py:845', '2026-12-13', '',
                               'the gates moved once; folded to saturation in statistics'))
    return out


def _clacoto_alias_kin(target: str, value: str) -> bool:
    """Are two rebind names kin — a plausible old→new alias, not an unrelated constant rebind.

    One ends with the other, they share a trailing underscore word, or they are the same words
    reordered (`project_tools_find_local` / `project_tools_local_find`). A `pytest_*` target is
    the pytest plugin API, never a deprecated alias.
    """
    if target == value or target.startswith('pytest_'):
        return False
    if target.endswith(value) or value.endswith(target):
        return True
    tw, vw = target.split('_'), value.split('_')
    if tw[-1] == vw[-1]:
        return True
    return sorted(tw) == sorted(vw)


def _clacoto_alias_imported_names(tree) -> frozenset:
    """The names this module binds by import — `from m import X`, `import m as X`, `import m`.

    Search: which names a module imports, import-bound names for the constant-reuse test
    """
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                out.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.asname or alias.name.split('.')[0])
    return frozenset(out)


def _clacoto_alias_constant_reuse(target: str, value: str, imported: frozenset) -> bool:
    """Is an UPPER_CASE rebind a cross-module constant reuse rather than a renamed old name.

    Search: constant reuse not an alias, imported constant rebind under another module prefix

    Both names are UPPER_CASE constants, the bound value is imported into this module, and the two
    carry different module prefixes — the first underscore word, the module/brand head
    (`DEPS_JS_SKIP` reuses `FILE_WALK_SKIP`, it does not rename it). A same-prefix rebind keeps the
    module's own head and stays a genuine alias candidate. Telling a reuse from a rename for certain
    would need git history (was the old name a removed definition); that is too costly per site, so
    the caller downgrades a reuse to advisory (`look`) instead of a wall — never a `stop`.
    """
    if not (_CLACOTO_ALIAS_CONST_SHAPE.match(target) and _CLACOTO_ALIAS_CONST_SHAPE.match(value)):
        return False
    if value not in imported:
        return False
    return target.split('_', 1)[0] != value.split('_', 1)[0]


def _clacoto_alias_shim(tree) -> bool:
    """Is the module a re-export-only shim: docstring + imports + `__all__` + Name rebinds, nothing else."""
    body = list(tree.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    if not body:
        return False
    has_import = False
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            has_import = True
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == '__all__':
                    continue
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Name):
                    continue
                return False
        else:
            return False
    return has_import


def _clacoto_alias_deprecated_doc(tree) -> bool:
    """Does the module docstring say it is deprecated — the marker for `import … as old` re-exports."""
    doc = (ast.get_docstring(tree) or '').lower()
    return 'deprecated' in doc or 'deprecation' in doc


def _clacoto_alias_is_test(path: Path) -> bool:
    """Is this a test file — a `*_test.py` / `test_*.py` module, conftest, or a `tests/` suite file."""
    if path.name == 'conftest.py' or path.stem.endswith('_test') or path.name.startswith('test_'):
        return True
    return 'tests' in path.parts


def _clacoto_alias_module_address(path: Path, root) -> str:
    """The short module address of a file: `tool_/tool_cli.py` → `tool_.tool_cli` (src/clacoto stripped)."""
    path = Path(path).resolve()
    root = Path(root).resolve()
    try:
        rel = path.relative_to(root)
    except ValueError:
        rel = path
    parts = list(rel.parts)
    if parts[:2] == ['src', 'clacoto']:
        parts = parts[2:]
    if parts and parts[-1].endswith('.py'):
        parts[-1] = parts[-1][:-3]
    return '.'.join(parts)


def _clacoto_alias_warn_reset() -> None:
    """Forget the spoken-about old names — the test hook (the config_env reset precedent)."""
    _CLACOTO_ALIAS_WARNED.clear()


def _main(argv=None) -> int:
    """CLI: `--docs` prints the page, `--check PATH` reports drift (exit 1), `--of OLD` looks a name up.

    Search: alias registry CLI, print the alias docs, check alias docs drift, look up an old name
    """
    import argparse
    ap = argparse.ArgumentParser(description='The deprecated-alias registry: docs, drift, lookup.')
    ap.add_argument('--docs', action='store_true', help='print the generated docs page')
    ap.add_argument('--check', metavar='PATH', default='', help='check a docs page for drift (exit 1 on drift)')
    ap.add_argument('--of', metavar='OLD', default='', help='print the row for an old name')
    ns = ap.parse_args(argv)

    if ns.of:
        row = clacoto_alias_of(ns.of)
        if row is None:
            print(f'{ns.of}: not a registered deprecated alias')
            return 1
        print(f'{row.old} -> {row.new} ({row.kind}, {row.where}, since {row.since}, '
              f'remove after {row.remove_after or "—"})')
        return 0
    if ns.check:
        found = clacoto_alias_page_drift(ns.check)
        for one in found:
            print(f"{one['where']}: {one['what']}")
        if not found:
            print('alias registry docs in sync')
        return 1 if found else 0
    sys.stdout.write(clacoto_alias_page())
    return 0


if __name__ == '__main__':
    sys.exit(_main())
