"""The per-project outcome store: trusted records in git, drafts and counters machine-local.

Search: outcome store per project, trusted memory record, local draft state, the memory
gitignore, migrate-read old recipes, atomic outcome write, the outcome file lock.
Documentation: tool_outcome

This module is the store's FACE — the address consumers import (`outcome_store.outcome_store_lock`,
`outcome_store_trusted_save`). The store access itself lives in `outcome_base.py`, one floor below
the recipe store: a trusted record is the pattern file, the local half is the draft state, and the
draft builder writes both — so the outcome store, the record hub and the recipe store all read the
same primitives instead of importing each other. Every name below is re-bound from the leaf, so no
importer changed.

Design §6b (owner-approved): everything per project. A trusted record — the OUTCOME pattern
only — lives in `<project>/.clacoto/memory/<intent-id>.json` (committed: one project's knowledge,
sorted keys, stable formatting, no timestamps/sessions/counters). Drafts, counters, evidence and
timestamps live in `<project>/.clacoto/memory/local/` — the directory ignores itself: the first
local write puts a `.gitignore` with `*` inside it (the pattern pip/venv/pytest caches use).
`cct_setup` may also carry the dir mark in the project's own `.gitignore`, once, during setup;
runtime code never edits that tracked file. No `.clacoto/` — a no-op.

The project root is the MAIN checkout of the git repository: a linked worktree resolves through
the git common dir (`tool_recipe_files.tool_recipe_store_root_of`, the recipes' own resolver —
superproject → common-dir → toplevel → cwd), so every worktree writes the main repo's local dir.
Writes are atomic (a temp sibling, then `os.replace`); the local counters ride under an exclusive
`fcntl` file lock (parallel subagents share one store). Every write is failure-soft: a store that
cannot write never breaks the tool or the hook. `TOOL_USAGE_OFF=1` turns the automatic bookkeeping
off (the same switch as the usage journal); an explicit `--note` still writes.

Migrate-read: the old `<project>/.recipe/*.jsonl` recipes are readable as outcome records
(`outcome_store_migrate`) — no rewrite yet; the trusted store is the new home.
"""
from pathlib import Path

from clacoto_tools.config_.config_root import CLACOTO_DIR
from clacoto.tool_.outcome.outcome_base import (
    OUTCOME_QUERIES_MAX, OUTCOME_STORE_FOLDER, OUTCOME_STORE_LOCAL,
    OUTCOME_STORE_LOCAL_IGNORE, OUTCOME_STORE_WATERMARK, OutcomeRecord,
    outcome_base_intent_id as outcome_intent_id,
    outcome_base_phrase as outcome_phrase,
    outcome_base_store_dirs as outcome_store_dirs,
    outcome_base_store_folder as outcome_store_folder,
    outcome_base_store_local_drop as outcome_store_local_drop,
    outcome_base_store_local_ignore as outcome_store_local_ignore,
    outcome_base_store_local_list as outcome_store_local_list,
    outcome_base_store_local_load as outcome_store_local_load,
    outcome_base_store_local_save as outcome_store_local_save,
    outcome_base_store_lock as outcome_store_lock,
    outcome_base_store_root as outcome_store_root,
    outcome_base_store_trusted_any as outcome_store_trusted_any,
    outcome_base_store_trusted_drop as outcome_store_trusted_drop,
    outcome_base_store_trusted_load as outcome_store_trusted_load,
    outcome_base_store_trusted_one as outcome_store_trusted_one,
    outcome_base_store_trusted_path as outcome_store_trusted_path,
    outcome_base_store_trusted_save as outcome_store_trusted_save,
    outcome_base_store_watermark_load as outcome_store_watermark_load,
    outcome_base_store_watermark_save as outcome_store_watermark_save)
from clacoto.tool_.recipe.tool_recipe_files import (
    TOOL_RECIPE_FOLDER, tool_recipe_files_dir_load as tool_recipe_store_dir_load,
    tool_recipe_files_split_fn as tool_recipe_split_fn)


def outcome_store_record_from_recipe(recipe) -> OutcomeRecord | None:
    """A legacy recipe as an OUTCOME record — the one recipe→record translation.

    Search: recipe to outcome record, recipe as outcome, translate a recipe to the pattern.

    A recipe's task becomes the Outcome phrase (`outcome_phrase`); each step's `path.py:name`
    reference becomes a Do line (`cct pkg.module name`); its phrases plus the task are the query
    keys. None when the recipe has no task or no resolvable step. Shared by the migrate-read
    (`outcome_store_migrate`) and the recipe writer (`tool_recipe_store_save`) so the translation
    lives in one place — the record is the pattern, nothing of the legacy shape rides into it.
    """
    recipe = recipe if isinstance(recipe, dict) else {}
    task = str(recipe.get('task') or '').strip()
    if not task:
        return None
    do = []
    for step in recipe.get('steps') or []:
        if isinstance(step, dict) and step.get('agent'):
            continue                       # the exact recipe (with agent work) rides as local evidence
        parsed = tool_recipe_split_fn(step.get('fn', '') if isinstance(step, dict) else '')
        if not parsed:
            continue
        where, name = parsed
        module = where[:-3].replace('/', '.') if where.endswith('.py') else where.replace('/', '.')
        do.append(f'cct {module} {name}')
    if not do:
        return None
    queries = list(dict.fromkeys([task] + [str(p) for p in recipe.get('phrases') or []]))
    return OutcomeRecord(outcome=outcome_phrase(task), kind='tool', do=do,
                         queries=queries[:OUTCOME_QUERIES_MAX])
def outcome_store_migrate(root) -> dict:
    """Read the old `.recipe/*.jsonl` recipes as outcome records — no rewrite (migrate-read).

    Search: migrate-read recipes, old recipe as outcome, recipe to outcome record.

    Each recipe translates through `outcome_store_record_from_recipe` (the shared translation);
    the intent id comes from the task. Recipes with no resolvable step are skipped. The trusted
    store is untouched — this only reads (through the recipes' own read-only folder loader).
    """
    folder = Path(root) / TOOL_RECIPE_FOLDER
    out = {}
    for recipe in tool_recipe_store_dir_load(folder, owner=str(root)):
        record = outcome_store_record_from_recipe(recipe)
        if record is None:
            continue
        out[outcome_intent_id(str(recipe.get('task') or ''))] = record.to_dict()
    return out
