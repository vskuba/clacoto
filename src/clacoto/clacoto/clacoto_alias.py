"""The one registry of every deprecated alias the layer still answers to: old name, new name, place, dates.

Search: deprecated alias registry, old name to new name, when was this renamed, alias removal date,
which aliases are still supported, deprecated import path, the alias docs table, a plugin's own
alias rows, extension deprecated names registry.
Documentation: clacoto_alias

The layer renames things often (the branding move, the core/tools split, the trailing-underscore
drop, the src-layout move) and keeps the old names working for consumers — but the knowledge of
*what was renamed, where the old name still lives, and when it may go* sprawled across comments,
`TRANSITION` markers and stale docs. This module is the one place that knowledge lives, on the
`clacoto_hook` / `config_env` precedent: a tuple of `DeprecatedAlias` records, readers that answer
from it, a generated docs page (`docs/reference/alias_registry.md`), and gates that hold the tree to it.

## What is registered here, and what only by reference

* **Here, as data:** function/object aliases, re-export shim modules, constant rebinds, door
  functions, entry-point shims and markers, layout directories, hook renames, codemod pairs.
* **Env rows — derived, never copied:** an env rename is registered in `config_.config_env` itself
  (the `ConfigEnvVar.replaces` field) and dated there too (`renamed_on`, `remove_after`);
  `clacoto_alias_rows` imports the registry and derives the env rows at call time. The env docs
  page gets a `Replaces` column from the same field.
* **`clacoto_path` rows — derived by reference:** the package renames (`CLACOTO_PATH_RENAMED`)
  and the gate-stats fold live in `clacoto_tools.path`; the rows are derived from
  those tables through a **lazy import** at call time. The former-address folds
  (`CLACOTO_ALIAS_LEGACY_PREFIXES`) are core data because statistics keys are core state. A wheel
  without `clacoto_tools.path` degrades silently (no path rows), exactly like
  `_project_tools_fold_renamed`. The bootstrap never imports this module — only `os`/`sys` there.
* **Plugin rows — registered in the plugin's own repo, never folded in:** a deprecated name an
  extension ships gets its row in the extension's repository, built from this module's
  `DeprecatedAlias` (the dependency rule lets the plugin import the base, never the reverse):
  a `kind` from `CLACOTO_ALIAS_KINDS`, a `where` relative to the plugin's root, the same date
  fields, a `note` naming the removal event; the plugin's own suite holds the row to them. The
  readers, page and wall here answer for base rows only — the precheck resolves every row's
  `where` against its own tree, so a folded foreign path would stop the base over another
  repository's debt. This is the documented way a plugin-side bridge stops being invisible
  **without a plugin name in the base** (rules 5/6, `docs/rule/extension_declarations.md` §3).

## Every row carries a date

Every row of the base registry has a `remove_after`: an undated row is a bridge with no end, and
nothing on the tree ever has to say why an old name still answers. Wave 3 of the temporary-code
sweep dated the whole registry, and a date names the event its removal waits for — a consumer copy
bumping its pinned `.clacoto/core`, a layout sweep, one quiet window of the usage journal — so the
wall that fires when the date passes (`clacoto_alias_expired`, the precheck `alias` stop, the
`code_lint` `alias_use` stop) says what to check, not merely that time went by. A row whose date
passes is either removed or pushed with a reason written into its note; the date is never emptied
to make a finding go away. A plugin's own rows are held to the same by that plugin's suite
(`docs/rule/extension_declarations.md` §3).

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
the installed `clacoto_tools.path` lazily. `config_env` never imports it — the `replaces` field is plain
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

from clacoto.clacoto.clacoto_alias_path import (CLACOTO_ALIAS_LEGACY_PREFIXES,
                                                                    CLACOTO_ALIAS_PATH_RENAMED)
from clacoto_tools.config_.config_env import CONFIG_ENV_VARS

# The kinds a row may carry. `constant` covers the re-exported constant rebinds; `layout` the
# directory moves and the codemod pairs; `cct-command` a run-name rename (none built-in today —
# the project's `clacoto_resolve` table is project data and never enters this registry).
CLACOTO_ALIAS_KINDS = ('function', 'module', 'cct-command', 'env-var', 'hook',
                       'entry-point', 'layout', 'constant')

# The reader seam where each old env name still supplies a value (the `where` of the derived row).
# The declaring entry's owner is the place to ask; this is the place the fallback actually runs.
# The env DATES are not here: `ConfigEnvVar.renamed_on` and `.remove_after` carry them, so an env
# rename is declared and dated in one file and this registry only derives the row from it.
_CLACOTO_ALIAS_ENV_WHERE = {
    'PROJECT_AI_NAME': 'project/project_files.py:770',
    'PROJECT_AI_*': 'project/project.py:112',
    'PROJECT_AI_PYTHON': 'scripts/claude_plugin/claude_plugin_launcher.py:79',
    'CLACOTO_PLUGIN_PYTHON': 'scripts/claude_plugin/claude_plugin_launcher.py:79',
    'CLACOTO_PLUGIN_EVERYWHERE': 'scripts/claude_plugin/claude_plugin_launcher.py:87',
    'LLM_*_API_URL': 'ai_/ai_local.py:72',
    # The hook valves are read by the policy's two spellings, not by a file of their own;
    # the spot dir by its constant in the same module.
    'CLAUDE_GATE_SPOT_DIR': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:161',
    'CLAUDE_GATE_CODE_REVIEW_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_DEPLOY_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_FIND_FIRST_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_STRAY_FILE_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_TOOL_SHADOW_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_RETRO_OUT_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_LOOP_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_OUTCOME_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_TEST_SANDBOX_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
    'CLAUDE_GATE_SHARED_TMP_PASS': 'src/clacoto/hook_/claude_hook/claude_hook_policy.py:90',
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

# Former module addresses and core package rows are core data in `clacoto_alias_path`.

# The removal dates of the derived `clacoto_path` rows, one per fold family.
#
# `_CLACOTO_ALIAS_PATH_UNTIL` — the address folds (`CLACOTO_PATH_RENAMED`, its namesake module, and
# with them `clacoto_path_alias_install`). The date is an anchor, not the reason: the folds go when
# (a) the last short-name import is gone — `claude-shell/src/cli.py` and this layer's own files —
# and (b) one release passes with no alias line in the usage journal of `clacoto` and of the four
# consumer repos. Those repos pin `.clacoto/core` behind the release that renamed the addresses,
# so a cut before their bump is invisible until it is fatal — hence a date a quarter out, with the
# event written into the note rather than a calendar alone.
#
# `_CLACOTO_ALIAS_STATS_UNTIL` — the folds of former *statistics* addresses
# (`CLACOTO_ALIAS_LEGACY_PREFIXES`, the gate-stats fold). They answer for records the journal wrote under
# an old address; the journal keeps `CLACOTO_JOURNAL_DAYS` (90) of segments, so every pre-2026-12-13
# record is out of the window by 2027-03-13. Nothing else reads them either: the word-boundary scan
# of the six checkouts and the sibling projects (2026-12-19) found no code reference to
# `claude_.hook`, `claude_.plugin` or `claude_.claude_ext`.
_CLACOTO_ALIAS_PATH_UNTIL = '2027-06-15'
_CLACOTO_ALIAS_STATS_UNTIL = '2027-03-15'


class DeprecatedAlias(NamedTuple):
    """One deprecated alias: the old name, its replacement, where it lives, and its dates.

    `old` is the name as written (a function, a module address, a cct run name, an env key, a
    hook stem, a directory); `new` the canonical replacement. `where` is `package/module.py:line`
    relative to `src/clacoto` (or a root-relative path for `clacoto_tools/path.py`, `hooks/`,
    `scripts/`, `bin/`). `since` is the YYYY-MM-DD the rename landed; `remove_after` the YYYY-MM-DD past which
    the alias may be removed. `note` carries the callers / the removal precondition — the event the
    date stands for, so a wall that fires names what to check, not merely that time passed.

    A date is expected of every row: `clacoto_alias_test` holds the base rows to one, and a plugin
    row is held to the same by its own suite (rules 5/6, `docs/rule/extension_declarations.md` §3). `''` survives in
    the shape only as the allowance for a row whose deadline is genuinely not settled yet; a row of
    this file never uses it.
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
                    'project/project.py:73', '2026-12-16', '2027-06-15',
                    'the layer\'s own primary name today: 13 files import it from project.project, and eight '
                    'consumer repos name it; the rebind goes with the address folds, once the layer and the '
                    'pinned copies import config_root_project_root'),
    DeprecatedAlias('project_main_root', 'config_root_main_root', 'function',
                    'project/project.py:74', '2026-12-16', '2027-01-15',
                    'no code reader — only three docs name it (clacoto.md, project_runtime.md, '
                    'clacoto-tools/docs/tool/uvicorn_dev.md); re-point them with the cut'),
    DeprecatedAlias('project_layer_up', 'config_root_layer_up', 'function',
                    'project/project.py:75', '2026-12-16', '2027-01-15',
                    'no reader anywhere (scan of the six repos and the siblings, 2026-12-19)'),
    DeprecatedAlias('project_layer_checkout', 'config_root_layer_checkout', 'function',
                    'project/project.py:76', '2026-12-16', '2027-01-15',
                    'no reader anywhere (scan of the six repos and the siblings, 2026-12-19)'),
    DeprecatedAlias('project_tools_find_local', 'tool_find_project_local_find', 'function',
                    'project/project_tools.py:2422', '2026-12-15', '2027-01-15',
                    'no callers in repo; kept for older pinned consumer copies'),
    DeprecatedAlias('project_tools_local_find', 'tool_find_project_local_find', 'function',
                    'project/project_tools.py:2422', '2026-12-18', '2027-06-15',
                    'the local scorer moved to the tool_ floor (project < tool_); a consumer project\'s '
                    'clacoto_find.py imports the old name — the lazy door answers it until that project '
                    're-points'),
    # — doors: a public function under the old name whose body moved to a tool package —
    DeprecatedAlias('mysql_seed_split', 'sql_split_statements', 'function',
                    'mysql_/mysql_seed.py:96', '2026-10-05', '2027-03-15',
                    'a door: no code caller outside clacoto and no hit for the name in the usage journal '
                    '(checked 2026-12-19); the removal day re-runs `cct stats` for a quiet window'),
    DeprecatedAlias('tool_typo_prose', 'text_prose_lines', 'function',
                    'tool_/tool_typo.py:117', '2026-12-16', '2027-01-15',
                    'a door with root-aiming of its own, not a pure alias; docs/tool/tool_typo.md already '
                    're-points to text_prose_lines, so only the test twin is left'),
    # — the recipe store reader/writer (the file-prefix rule: tool_recipe_store_*) —
    DeprecatedAlias('tool_recipe_load', 'tool_recipe_store_load', 'function',
                    'tool_/recipe/tool_recipe_store.py:313', '2026-12-17', '2027-03-15',
                    'the store reader; the in-tree callers are migrated, external code may still import it '
                    '— the cut waits for one journal window (90 days) with no hit for the old name'),
    DeprecatedAlias('tool_recipe_save', 'tool_recipe_store_save', 'function',
                    'tool_/recipe/tool_recipe_store.py:314', '2026-12-17', '2027-03-15',
                    'the store writer; external consumers may still import it — one journal window (90 '
                    'days) with no hit for the old name is the precondition'),
    DeprecatedAlias('tool_recipe_dir', 'tool_recipe_store_dir', 'function',
                    'tool_/recipe/tool_recipe_store.py:315', '2026-12-17', '2027-03-15',
                    'the legacy recipes folder resolver; no code reader is left in the six repos or the '
                    'siblings (2026-12-19), external code may still import it'),
    # — universal code readers moved to the tools member —
    DeprecatedAlias('code_.code_dotted', 'clacoto_tools.code_.code_dotted', 'module',
                    'code_/code_dotted.py:9', '2026-12-25', '2027-06-15',
                    'add-on checks may import the old address; it goes when they pin a base past the move'),
    # — the placement-audit renames: ai_.ai_thread moved to ai_/framework —
    DeprecatedAlias('ai_thread_framework_run', 'ai_framework_dispatch_run', 'function',
                    'ai_/framework/ai_framework_dispatch.py:173', '2026-12-17', '2027-06-15',
                    'consumer workers and main_* import it via ai.ai_thread; the name goes with that fold, '
                    'when the consumer copies bump past the rename'),
    DeprecatedAlias('backup_engine_dump', 'mysql_backup_dump', 'function',
                    'mysql_/mysql_backup.py:73', '2026-12-17', '2027-06-15',
                    'consumer panel_backup_api modules import it via mysql_.backup_engine; it goes with '
                    'that fold'),
    DeprecatedAlias('backup_engine_restore', 'mysql_backup_restore', 'function',
                    'mysql_/mysql_backup.py:74', '2026-12-17', '2027-06-15',
                    'consumer panel_backup_api modules import it via mysql_.backup_engine; it goes with '
                    'that fold'),
    DeprecatedAlias('sql_export_value', 'mysql_export_value', 'function',
                    'mysql_/mysql_export.py:66', '2026-12-17', '2027-06-15',
                    'consumer panel_seed_api and mysql_carry import it via mysql_.sql_export; it goes with '
                    'that fold'),
    DeprecatedAlias('sql_export_tables', 'mysql_export_tables', 'function',
                    'mysql_/mysql_export.py:67', '2026-12-17', '2027-06-15',
                    'the pymysql dump fallback calls it; external callers via mysql_.sql_export, so it goes '
                    'with that fold'),
    DeprecatedAlias('AbstractRepository', 'MysqlRepository', 'function',
                    'mysql_/mysql_repository.py:221', '2026-12-17', '2027-06-15',
                    'consumer repositories subclass it via mysql_.repository.abstract_repository; it goes '
                    'with that fold'),
    DeprecatedAlias('sqllite3_llm_short_memory_init', 'ai_memory_short_init', 'function',
                    'ai_/ai_memory_short.py:117', '2026-12-17', '2027-01-15',
                    'the short memory moved to ai_; no reader of the old name is left in the six repos, the '
                    'siblings or the journal (2026-12-19)'),
    DeprecatedAlias('sqllite3_llm_short_memory_message_add', 'ai_memory_short_message_add', 'function',
                    'ai_/ai_memory_short.py:118', '2026-12-17', '2027-01-15',
                    'no reader of the old name anywhere (2026-12-19)'),
    DeprecatedAlias('sqllite3_llm_short_memory_messages', 'ai_memory_short_messages', 'function',
                    'ai_/ai_memory_short.py:119', '2026-12-17', '2027-01-15',
                    'no reader of the old name anywhere (2026-12-19)'),
    DeprecatedAlias('email_make', 'email_address_from_name', 'function',
                    'email_/email_address.py:194', '2026-12-17', '2027-06-15',
                    'a consumer imports it via email_.email_; the name goes with that fold'),
    DeprecatedAlias('email_local', 'email_address_local', 'function',
                    'email_/email_address.py:195', '2026-12-17', '2027-06-15',
                    'a consumer imports it via email_.email_; the name goes with that fold'),
    DeprecatedAlias('email_latin', 'email_address_latin', 'function',
                    'email_/email_address.py:196', '2026-12-17', '2027-01-15',
                    'no reader of the old name anywhere (2026-12-19); the twins stay with the fold'),
    # — cct command short names —
    DeprecatedAlias('/tool-stats', 'cct stats', 'cct-command',
                    'src/clacoto/hook_/claude_hook/claude_hook_tool_stats.py:41', '2026-12-17', '2027-02-15',
                    'the hook slash command stays live; cct stats is the canonical short entry. The cut: '
                    'the /tool-stats hook command goes, and with it the dashboard legacy render path'),
    # — constants re-exported under the old name —
    DeprecatedAlias('PROJECT_AI_DIR', 'CLACOTO_DIR', 'constant',
                    'config_/config_root.py:170', '2026-12-10', '2027-02-15',
                    're-exported through project.project; project_compat_test asserts the identity and goes '
                    'with the row — the brand-era name, cut with the rest of project_ai*'),
    DeprecatedAlias('PROJECT_AI_ENTRY', 'CLACOTO_ENTRY', 'constant',
                    'config_/config_root.py:171', '2026-12-10', '2027-02-15',
                    'project_compat_test pins it; cut with the rest of the project_ai* surface'),
    DeprecatedAlias('PROJECT_AI_ARTIFACT_DIRS', 'CLACOTO_ARTIFACT_DIRS', 'constant',
                    'config_/config_root.py:172', '2026-12-10', '2027-02-15',
                    'project_compat_test pins it; cut with the rest of the project_ai* surface'),
    DeprecatedAlias('PROJECT_TOOLS_ENTRY', 'CLACOTO_ENTRY', 'constant',
                    'project/project_tools.py:96', '2026-12-10', '2027-01-15',
                    'zero callers — nothing reads it; immediate removal candidate'),
    DeprecatedAlias('AI_FRAMEWORK_QUEUE_TTL', 'AI_FRAMEWORK_DISPATCH_QUEUE_TTL', 'constant',
                    'ai_/framework/ai_framework_dispatch.py:174', '2026-12-17', '2027-06-15',
                    'a consumer test imports it via ai.ai_thread, and consumer code names it; it goes with '
                    'that fold, when the consumer copies bump'),
    DeprecatedAlias('BACKUP_ENGINE_DUMP_TIMEOUT', 'MYSQL_BACKUP_DUMP_TIMEOUT', 'constant',
                    'mysql_/mysql_backup.py:75', '2026-12-17', '2027-06-15',
                    'consumer code names it via mysql_.backup_engine; it goes with that fold'),
    DeprecatedAlias('BACKUP_ENGINE_RESTORE_TIMEOUT', 'MYSQL_BACKUP_RESTORE_TIMEOUT', 'constant',
                    'mysql_/mysql_backup.py:76', '2026-12-17', '2027-06-15',
                    'consumer code names it via mysql_.backup_engine; it goes with that fold'),
    # — hook renames: the old function names, rebound in the canonical modules —
    DeprecatedAlias('claude_hook_gate_valve_names', 'claude_hook_policy_valve_names', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:286', '2026-12-26', '2027-06-15',
                    'the gate spelling of the two-spelling valve reader; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_off', 'claude_hook_policy_off', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:262', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_command_valve', 'claude_hook_policy_command_valve', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:263', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_spot', 'claude_hook_policy_spot', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:264', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_noted', 'claude_hook_policy_noted', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:265', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_note', 'claude_hook_policy_note', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:266', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_asked', 'claude_hook_policy_asked', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:267', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_remember', 'claude_hook_policy_remember', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:268', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_forget', 'claude_hook_policy_forget', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_policy.py:269', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_answer', 'claude_hook_answer', 'function',
                    'src/clacoto/hook_/claude_hook/claude_hook_answer.py:100', '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    DeprecatedAlias('claude_hook_gate_answer_failure_widget', 'claude_hook_answer_failure_widget',
                    'function', 'src/clacoto/hook_/claude_hook/claude_hook_answer.py:101',
                    '2026-12-26', '2027-06-15',
                    'released add-ons import the old gate names; the rebind goes with the gate address'),
    # — entry points: the bash shim and the migration markers —
    DeprecatedAlias('project_ai_setup', 'cct_setup', 'entry-point',
                    'project/bin/project_ai_setup:1', '2026-12-14', '2027-02-15',
                    'one-line bash exec shim; kept for unmigrated settings.json hook paths — no '
                    'settings.json on this machine names it (2026-12-19), the owner\'s other hosts must be '
                    'swept before the cut'),
    DeprecatedAlias('bin/project_ai', 'cct', 'entry-point',
                    'config_/config_root.py:166', '2026-12-10', '2027-02-15',
                    'migration marker (PROJECT_LEGACY_ENTRY); migrate removes it, and no checkout on this '
                    'machine still carries the file (2026-12-19)'),
    DeprecatedAlias('project_ai/bin/project_ai', 'cct', 'entry-point',
                    'config_/config_root.py:165', '2026-12-10', '2027-02-15',
                    'migration marker (CLACOTO_LEGACY_ENTRY); no checkout on this machine carries it '
                    '(2026-12-19)'),
    DeprecatedAlias('.clacoto/bin/cct', 'cct', 'entry-point',
                    'config_/config_root.py:164', '2026-12-12', '2027-03-15',
                    'survives only as a non-migrated-layout marker (CLACOTO_ENTRY); the date is the layout '
                    'sweep of the last unmigrated tree, with py_modules and _MARKER_OLD'),
    # — layout directories —
    DeprecatedAlias('project_ai/', '.clacoto/', 'layout',
                    'config_/config_root.py:135', '2026-12-10', '2027-02-15',
                    'CLACOTO_LEGACY_DIR; the folder is absent in every checkout on this machine '
                    '(2026-12-19), so the read goes with the rest of the project_ai* surface'),
    DeprecatedAlias('src/', '.clacoto/tools/', 'layout',
                    'config_/config_root.py:146', '2026-12-10', '2027-02-15',
                    'PROJECT_LEGACY_TOOLS_DIR; the former project tools floor, read until `cct migrate '
                    '--layout` moves a project\'s topics into .clacoto/tools/'),
    DeprecatedAlias('.clacoto/src/', '.clacoto/tools/', 'layout',
                    'config_/config_root.py:130', '2026-12-12', '2027-02-15',
                    'CLACOTO_SRC_LEGACY_DIR, the intermediate layout; absent in every checkout on this '
                    'machine (2026-12-19), the gates keep the read only for an unmigrated tree'),
    DeprecatedAlias('py_modules/', 'clacoto/', 'layout',
                    'config_/config_root.py:158', '2026-12-10', '2027-03-15',
                    'PROJECT_LEGACY_SUBMODULE_DIR; FreeFolder still has it (2026-12-19) — the cut is the '
                    'day that tree is migrated or archived, not the calendar'),
    DeprecatedAlias('clacoto/', '.clacoto/core/', 'layout',
                    'config_/config_root.py:157', '2026-12-11', '2027-03-15',
                    'CLACOTO_SUBMODULE_DIR; the rename-era submodule home, still the address of a pinned '
                    'copy in the sibling repos — it goes with the same layout sweep as py_modules'),
    DeprecatedAlias('claude_hook', 'clacoto.hook_.claude_hook', 'module',
                    'hooks/claude_hook/__init__.py:8', '2026-12-25', '2027-03-15',
                    'the core hooks stand in the package next to their registration; the released add-ons '
                    'still import the plumbing by the former address'),
    DeprecatedAlias('claude_plugin.claude_plugin_ext', 'clacoto.claude_.claude_plugin_ext', 'module',
                    'scripts/claude_plugin/__init__.py:4', '2026-12-25', '2027-03-15',
                    'the hooks run from an installed package, where the scripts/ floor does not exist; '
                    'the released add-ons still import the extension points by the former address'),
    DeprecatedAlias('tools/', 'src/clacoto/', 'layout',
                    'clacoto_tools/path.py:43', '2026-12-11', '2027-03-15',
                    'the former flat layout floor; an old checkout is still found by _MARKER_OLD '
                    '(requirements.txt + project_/project_.py), so the floor reads stay with that tree'),
    DeprecatedAlias('harness/', 'hooks/ + scripts/', 'layout',
                    'clacoto_tools/path.py:43', '2026-12-12', '2027-03-15',
                    'former plugin floor, one more release as a fallback; no enabled install carries it '
                    'here (2026-12-19), but the sibling repos\' hook.sh still probe it — they stop with '
                    'their bump'),
    DeprecatedAlias('plugins/', 'hooks/ + scripts/', 'layout',
                    'clacoto_tools/path.py:43', '2026-12-11', '2027-06-15',
                    'former floor folded out of module addresses (old-year statistics); the fold goes with '
                    'the address folds it feeds'),
    DeprecatedAlias('plugin/', 'hooks/ + scripts/', 'layout',
                    'clacoto_tools/path.py:43', '2026-12-11', '2027-06-15',
                    'former floor folded out of module addresses (old-year statistics); the fold goes with '
                    'the address folds it feeds'),
    # — the migrate codemod pairs (a third copy of the rename knowledge; drift-checked) —
    DeprecatedAlias('project_ai_', 'clacoto_', 'layout',
                    'project/project_tools.py:728', '2026-12-10', '2027-03-15',
                    'migrate codemod: namespaces and symbols — the migrator\'s own rule, so it outlives '
                    'every unmigrated tree (the same event as py_modules), and is not a deletable alias '
                    'before that'),
    DeprecatedAlias('PROJECT_AI_', 'CLACOTO_', 'layout',
                    'project/project_tools.py:729', '2026-12-10', '2027-03-15',
                    'migrate codemod: env keys and constants — the migrator\'s rule, it outlives the last '
                    'unmigrated tree'),
    DeprecatedAlias('ProjectAi', 'Clacoto', 'layout',
                    'project/project_tools.py:730', '2026-12-10', '2027-03-15',
                    'migrate codemod: class names — the migrator\'s rule, it outlives the last unmigrated '
                    'tree'),
    DeprecatedAlias('project_ai:begin/end', 'clacoto:begin/end', 'layout',
                    'project/project_tools.py:727', '2026-12-10', '2027-03-15',
                    'migrate codemod: the CLAUDE.md section markers — the migrator\'s rule, it outlives the '
                    'last unmigrated tree'),
    DeprecatedAlias('py_modules', 'clacoto', 'layout',
                    'project/project_tools.py:688', '2026-12-10', '2027-03-15',
                    'migrate codemod: the submodule home — the FreeFolder migration is the event'),
    DeprecatedAlias('clacoto', '.clacoto/core', 'layout',
                    'project/project_tools.py:699', '2026-12-11', '2027-03-15',
                    'migrate codemod: the layer folder into the layout container — the same layout sweep'),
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
    by reference, never copied. A wheel without `clacoto_tools.path` gives no path rows (silent).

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
    or `clacoto_tools.` is dropped, a renamed package head folds (`project_.project_tools` → the `project_` row),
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
    name = old
    for prefix in ('clacoto_tools.', 'clacoto.'):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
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
    """The docs page (`docs/reference/alias_registry.md`), generated from the registry alone.

    Search: generate the alias registry docs page, the deprecated alias markdown table

    Returns:
        str: the markdown page — one row per alias, sorted by kind then old name.
    """
    rows = sorted(clacoto_alias_rows(), key=lambda one: (one.kind, one.old))
    lines = [
        '# Deprecated alias registry — old names the layer still answers to',
        '',
        '> Generated from `clacoto/clacoto/clacoto_alias.py` — do not edit by hand.',
        '> Regenerate with `python -m clacoto.clacoto.clacoto_alias --docs`; the precheck',
        '> `alias` drift check holds the page to the registry.',
        '',
        'Search: old names still answered, alias rows by kind, deprecated name removal dates, which aliases expire, base alias registry table',
        '',
        '## 1. How to read the table',
        '',
        f'The layer answers to {len(rows)} deprecated aliases. A row records the old name, its',
        'canonical replacement, where the old name still lives, the date the rename landed',
        '(`since`), and the date past which it may be removed (`remove_after`). Every row carries a',
        'date, and a past date is a wall: the precheck `alias` check and `code_lint` `alias_use`',
        'stop, so the removal wave either cuts the row or pushes its date with a reason. The note',
        'names the event the date stands for — a consumer copy bumping its pinned core, a layout',
        'sweep, one quiet window of the usage journal — never a calendar alone.',
        '',
        '| Old | New | Kind | Where | Since | Remove after | Note |',
        '|-----|-----|------|-------|-------|--------------|------|',
    ]
    for one in rows:
        note = one.note.replace('|', '\\|')
        lines.append(f'| `{one.old}` | `{one.new}` | {one.kind} | `{one.where}` | '
                     f'{one.since} | {one.remove_after or "—"} | {note} |')
    lines.extend([
        '',
        '## 2. How rows are built',
        '',
        'Env rows derive from `config_.config_env` (`ConfigEnvVar.replaces`); the package renames',
        'derive from the installed `clacoto_tools.path` by reference (a wheel without it gives no',
        'path rows), and the former-address folds from the core alias registry. An extension registers its own deprecated names',
        'in the plugin\'s repo through the same `DeprecatedAlias` shape (`docs/rule/extension_declarations.md`',
        '§3); they are not listed here — this page is the base registry alone, identical with',
        'or without an extension installed, as the env page is. The registry never migrates a',
        'caller nor removes an alias by itself — it records, warns at the reader seams, annotates',
        'the search, and gates the tree (`code_lint` kinds `alias_use` / `alias_registration`,',
        'precheck `alias`).',
    ])
    lines.append('')
    return '\n'.join(lines)


def clacoto_alias_page_drift(path) -> list:
    """Does the committed docs page match the page generated from the registry.

    Search: alias registry docs drift check, does the alias docs page match the registry

    Args:
        path: the markdown file to compare (usually `docs/reference/alias_registry.md`).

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
    answers for (old = the pattern, new = the entry name). Both dates come from the declaring entry
    (`ConfigEnvVar.renamed_on`, `.remove_after`), so an env rename is registered *and dated* in
    `config_env` alone; only the reader seam — the row's `where` — is registry-side here.
    """
    out = []
    for var in CONFIG_ENV_VARS:
        if not var.replaces:
            continue
        if _CLACOTO_ALIAS_ENV_SHAPE.match(var.replaces):
            old, new = var.name, var.replaces
            note = ('env fallback: the new name is read first, the old second; '
                    + _clacoto_alias_env_event(var))
        else:
            old, new = var.replaces, var.name
            note = ('machine-shape family fallback (ai_local_env), not a fixed rename; covers every '
                    'LLM_* suffix, registered on the primary family; it ends when the machine files '
                    'are folded into this registry')
        out.append(DeprecatedAlias(old, new, 'env-var',
                                   _CLACOTO_ALIAS_ENV_WHERE.get(var.name, var.owner),
                                   var.renamed_on, var.remove_after, note))
    return out


def _clacoto_alias_env_event(var) -> str:
    """What the date of one env row stands for — the removal precondition, in the row's own note.

    The consumer state was measured on this machine on 2026-12-19: which `.env*`, `settings.json`
    and `.clacoto/env.json` still set the name, and which sibling `hook.sh` still reads it.
    """
    events = {
        'PROJECT_AI_NAME': 'set nowhere in any .env*, settings.json or .clacoto/env.json',
        'PROJECT_AI_*': 'set nowhere in any .env*, settings.json or .clacoto/env.json',
        'PROJECT_AI_PYTHON': 'set nowhere; the launcher chain already answers with the current name',
        'CLACOTO_PLUGIN_PYTHON': 'set nowhere; the sibling repos\' hook.sh fallback lines go with '
                                 'their core bump',
        'CLACOTO_PLUGIN_EVERYWHERE': 'set nowhere; the plugin manifest line goes with the same sweep',
        'SQLLITE3_DIR': 'still set in machine files — renaming those lines is the event',
    }
    return events.get(var.name, 'the fallback answers for no reader left in the tree')


def _clacoto_alias_path_rows() -> list:
    """The clacoto_path rows, derived by reference through a lazy import — never copied.

    The package renames (`CLACOTO_PATH_RENAMED`), the namesake-module fold (`project_.project_`),
    the former-address folds (`CLACOTO_ALIAS_LEGACY_PREFIXES`) and the gate-stats fold. A wheel without
    `clacoto_tools.path` gives no rows (silent), exactly like `_project_tools_fold_renamed`.
    """
    try:
        import clacoto_tools.path
    except ImportError:
        return []

    out = []
    for old, new in clacoto_tools.path.CLACOTO_PATH_RENAMED.items():
        since = _CLACOTO_ALIAS_PATH_SINCE_EXTRA.get(old, _CLACOTO_ALIAS_PATH_SINCE)
        note = ('module move; the alias finder and cct dispatch fold it' if '.' in old
                else 'package rename; the alias finder and cct dispatch fold it')
        out.append(DeprecatedAlias(old, new, 'module', 'clacoto_tools/path.py:43', since,
                                   _CLACOTO_ALIAS_PATH_UNTIL,
                                   note + '; the fold table goes with the finder, once the consumer '
                                          'copies bump past the rename and one release logs no '
                                          'alias line'))
    for old, new in CLACOTO_ALIAS_PATH_RENAMED.items():
        since = _CLACOTO_ALIAS_PATH_SINCE_EXTRA.get(old, _CLACOTO_ALIAS_PATH_SINCE)
        note = ('module move; the core alias finder and cct dispatch fold it' if '.' in old
                else 'package rename; the core alias finder and cct dispatch fold it')
        out.append(DeprecatedAlias(old, new, 'module', 'clacoto/clacoto_alias_path.py:10', since,
                                   _CLACOTO_ALIAS_PATH_UNTIL,
                                   note + '; the fold table goes with the finder, once the consumer '
                                          'copies bump past the rename and one release logs no '
                                          'alias line'))
        if old == 'project_':
            out.append(DeprecatedAlias('project_.project_', 'project.project', 'module',
                                       'clacoto/clacoto_alias_path.py:10', since,
                                       _CLACOTO_ALIAS_PATH_UNTIL,
                                       'the namesake module folds with its package'))
    for old_parts, new_parts in CLACOTO_ALIAS_LEGACY_PREFIXES.items():
        out.append(DeprecatedAlias('.'.join(old_parts), '.'.join(new_parts), 'module',
                                   'clacoto/clacoto_alias_path.py:16', '2026-12-12', _CLACOTO_ALIAS_STATS_UNTIL,
                                   'former address folded for statistics keys (clacoto_path_module_alias); '
                                   'the event is the journal window — CLACOTO_JOURNAL_DAYS (90) drops the '
                                   'last record written under the old address by 2027-03-13'))
    out.append(DeprecatedAlias('clacoto.hook_.claude_hook.gate.claude_gate_*', 'clacoto.hook_.claude_hook.claude_hook_*',
                               'hook', 'clacoto_tools/path.py:43', '2026-12-13', _CLACOTO_ALIAS_STATS_UNTIL,
                               'the gates moved once; folded to saturation in statistics — the same '
                               'journal window retires the fold'))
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
    """The short module address of a file: `tool_/tool_find.py` → `tool_.tool_find` (src/clacoto stripped)."""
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
