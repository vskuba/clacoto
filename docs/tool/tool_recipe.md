# Tool Recipe — a saved chain the search did not assemble

> A recipe is a task in human words plus an ordered chain of two or more tools that cover it.
> The search prints a relevant recipe after the ranked answer. A saved recipe is a trusted
> OUTCOME record in the project's memory store; legacy `.recipe/` files are read for migration
> only. The format contract is in [pattern_outcome.md](../rule/pattern_outcome.md).

Search: save a tool chain, recipe store, recipe candidates, recipe liveness, recipe block

## 1. Purpose — when to save one

Save when the search cannot assemble the chain itself: the steps are stable, the order matters,
and the same task will return. Do not save a chain the search already finds in the top-3 of every
step; `tool_recipe_save` refuses it unless `--force` is given. A recipe needs two or more tool
steps. An agent-work step may stay in the chain but is not searched.

## 2. Save from the command line

```bash
PYTHONPATH=. python3 -m clacoto.tool_.recipe.tool_recipe_save \
  --task 'take a screenshot of a page and send it to telegram' \
  --phrase 'page screenshot to a bot' \
  --step 'capture the page screenshot=web_/web_shot.py:web_shot_capture' \
  --step 'send the result to the bot=telegram_/telegram_ask.py:telegram_ask_send' \
  --why order --why-text 'the screenshot must exist before the send' \
  --note 'the screenshot is jpeg, the bot answers in text'
```

`--task` is the intent; `--phrase` is repeatable and adds wording variants. `--step TEXT=path.py:function`
is repeatable and ordered. `--why` names the hidden reason (`hidden_step`, `context_choice`,
`order`, `split`), `--why-text` (stored as `why_text`) explains it, `--note` is optional, `--id` sets the slug and
`--root` adds a search root for the liveness check. `--force` saves despite a successful
cross-check with the search. The command lints the record and writes it through the outcome store
to `<project>/.clacoto/memory/<intent-id>.json`; the task is the intent, so a second save for the
same task is refused.

The report's buttons use the candidate modes: `--candidate <id>` saves the cached candidate,
`--dismiss <id>` records "not needed", and `--auto` saves every candidate executed
`TOOL_RECIPE_CANDIDATE_AUTO_MIN` or more times that resolves and is not dismissed.
`--project DIR` overrides the project whose store is written.

## 3. Search and the recipe block

`tool_recipe_search` searches the personal recipes by words (the same tokenizer, kinship and
synonym table as `tool_find`) and by meaning (the shared encoder and the npz cache at
`~/.cache/tool_recipe/recipes.npz`), then merges the two lists with RRF (`TOOL_RECIPE_RRF_K` = 60)
and keeps recipes in the top-5 of either list. The semantic branch uses
`TOOL_RECIPE_SEMANTIC_MIN` (0.20). No external
reranker is called. A failure of one branch does not sink the other.

`tool_recipe_block` prints the block after the lexical answer and after the "by meaning:" block.
Only a recipe at or above the found floor with at least one live step is shown, at most
`TOOL_RECIPE_TOP` (2) and never more than `TOOL_RECIPE_MAX` (2). A dead step is marked `⚠ step is outdated`; a recipe whose every step is
dead is not shown. A recipe block failure is a quiet skip: the search still answers.

## 4. Store, files and liveness

A saved recipe is a trusted OUTCOME record: the trusted half lives in the project's memory store
and is committed; the legacy recipe view rides as machine-local evidence. `tool_recipe_store`
owns the read/write view, `tool_recipe_files` owns the `.recipe/` folder law, the
`path.py:name` grammar, the main git root resolver and the read-only walk of legacy `.recipe` files.
The project root is the main checkout; a worktree shares its repository's store. `TOOL_RECIPE_DIR`
overrides the legacy folder for tests and special cases.

`tool_recipe_live` checks each step against the search roots: the file exists and declares the
function. A file that does not parse is trusted by its existence; a missing file is dead. The
search marks every stored recipe live before ranking, so the step files of all stored recipes
are parsed — one AST parse per file, cached per process.

## 5. Candidates

A candidate is an executed chain the search does not assemble. `tool_recipe_candidates` owns the
stable id (the first 12 hex of the normalized step keys), the refs resolver from run keys to
`path.py:fn`, the forget mark in the chain project's local outcome store (and, under the candidate
id, in the machine-wide `~/.cache/clacoto/usage/recipe-decisions.json`, kept as long as a tool
decision), and the cached-report
lookup. The report shows candidates; [Save] calls the saver by id, [Not needed] writes the forget
mark. Same steps in the same order get the same id across reports and machines.

## 6. Known problems

1. **A saved chain is not a search result.** It prints after the ranked answer and never hides it.
2. **A renamed function makes a step dead.** The recipe still shows with the mark; re-save with
   the new reference.
3. **The task is the intent.** Two recipes with the same task collide; use a distinct task or edit
   the trusted record.
4. **A missing `.clacoto/` project cannot save.** Recipes are per project.
5. **A candidate that keeps appearing is not saved automatically** unless `--auto` is called.
6. **Old `.recipe/` files are not rewritten.** They are read for migration; new saves go to the
   outcome store.

## 7. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.recipe.tool_recipe_save --help
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/tool_recipe_save_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/tool_recipe_search_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/tool_recipe_store_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/tool_recipe_live_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/tool_recipe_candidates_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/tool_recipe_block_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0322d1b3
tool_recipe_block 455d2b51
tool_recipe_candidates 54d3209e
tool_recipe_files 7daa8bf3
tool_recipe_live 77998d03
tool_recipe_save 36e8203b
tool_recipe_search 235b6a03
tool_recipe_store 406df4f5
-->
