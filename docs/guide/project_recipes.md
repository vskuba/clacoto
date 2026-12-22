# Project recipes — save a chain the search should remember

> A recipe is a task in words plus an ordered chain of tool functions. It is stored as a trusted
> outcome record in `.clacoto/memory/<intent>.json`; the old `.recipe/*.jsonl` files are read as
> legacy, never written. `cct find` shows the relevant live recipes after its finds.

Search: save a recipe, store a tool chain, recipe save command, recipe from arguments, why the chain is not a plain search

## 1. What it is for

Save a recipe when the chain has something a search does not return by itself: a hidden step, a
context choice, an order, or a non-trivial split. A plain chain the search already finds is not
worth storing, and the save command refuses it unless `--force` is given. Recipes are project
records, not only a personal file; the legacy `.recipe/` folder is still read for old records.

The order is: run the chain once → save it with the reason → search for the task → read the recipe
after the finds.

## 2. Steps

1. Run the chain once and note the module functions.
2. Save the recipe with its reason:
   ```bash
   cct clacoto.tool_.recipe.tool_recipe_save \
     --task '<task in words>' \
     --step '<step text>=<path/to/module.py>:<function>' \
     --step '<step text>=<path/to/module.py>:<function>' \
     --why hidden_step|context_choice|order|split \
     --why-text '<what the recipe adds beyond a search hit>' \
     [--phrase '<another wording>'] [--note TEXT] [--id SLUG]
     [--root DIR] [--force]
   ```
3. Search for the task and read the recipe after the finds:
   ```bash
   cct find '<task in words>'
   ```
4. When the report proposes a candidate, use one of its modes:
   ```bash
   cct clacoto.tool_.recipe.tool_recipe_save --candidate <id> [--project DIR]
   cct clacoto.tool_.recipe.tool_recipe_save --dismiss <id> [--project DIR]
   cct clacoto.tool_.recipe.tool_recipe_save --auto [--project DIR]
   ```

- `--step` is repeatable; a recipe needs at least two tool steps. The reference is
  `path/to/module.py:function`; a spare prefix such as `.clacoto/` or `src/` is trimmed when the
  file is found in a search root.
- `--why` and `--why-text` are required. `--phrase` adds another wording for the same task.
- `--root` adds a search root for the cross-check; empty uses the normal search roots.
- `--force` saves even when the search already finds the chain.
- Exit codes: `0` — written; `1` — not savable (search already finds it, duplicate task, fewer than
  two steps, no `.clacoto/` project); `2` — bad arguments or a step file not found.

## 3. How it works

The save command builds the record, runs `tool_recipe_check`, verifies every step against the
search roots, and cross-checks the chain against the current search. It then writes through the
outcome store to `.clacoto/memory/<intent>.json`; the legacy view rides as machine-local evidence
under `.clacoto/memory/local/` (gitignored). The trusted pattern is committed; the evidence is
not. `cct find` shows at most two live recipes after its finds; a dead step is marked, and a
recipe whose every step is dead is not shown.

## 4. Worked example

```bash
cct clacoto.tool_.recipe.tool_recipe_save \
  --task 'run a check and keep its trace' \
  --step 'run the check=project/project_run.py:project_run_python' \
  --step 'save the trace=project/project_run_artifact.py:project_run_save' \
  --why order \
  --why-text 'the trace must be saved after the check returns'
cct find 'run a check and keep its trace'
```

The search prints the recipe after its tool finds. Run the same task without the recipe and the
search returns the two tools separately; the recipe is what adds the order and the storage step.

## 5. Check

Run the search for the same task again: the recipe must appear after the tool finds, with live
steps. Run the same task without the recipe and compare; if the search already returns the same
chain, the recipe adds nothing. A recipe whose steps are dead is not shown.

## 6. If it fails

| Symptom | Cause and fix |
|---------|---------------|
| `--why, --why-text required for a manual save` | Add the storage reason and one line saying what the search cannot give by itself. |
| `Step not found` | The path is not under a search root. Use the path relative to the tool directory; a spare `.clacoto/` or `src/` prefix is trimmed automatically. |
| Exit `1`: the search already finds this chain | The recipe adds nothing. Fix the docstrings instead, or pass `--force` if the order is the point. |
| Fewer than two tool steps | A recipe is a chain; one step belongs in a tool's own description. |
| A recipe is not shown | All its steps are dead, or the task text is not close enough to the query. Check the module paths with `cct list`. |
| An old `.recipe/*.jsonl` file is not updated | That folder is legacy and read-only. New saves go to `.clacoto/memory/`; migrate old content by saving the chain again. |
| `no .clacoto/ project here` | Run from the project root or pass the project through the candidate mode; a recipe needs the project's memory store. |
