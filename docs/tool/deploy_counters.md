# Deploy Counters — shared counters resolved by rule

> The counters several branches move at once — `CLACOTO_API_LEVEL`, `CLACOTO_API_NAMES`
> (`src/clacoto/clacoto/clacoto_api.py`), `TOOL_STATS_MODEL_VERSION`
> (`src/clacoto/tool_/tool_stats.py`) — are ecosystem numbers, not line content, so the merge
> decides them by rule instead of stopping the batch.

Search: resolve a counter conflict automatically, api level after two branches added names, repair
api level drift, stats model version both sides moved, regenerate docs after a pick

    cct deploy_.deploy_counters <repo> [--base master]   # repair drift in a clean tree
    cct deploy_.deploy_counters <repo> --plan            # what the rules say, write nothing

## 1. Purpose and commands

The counters step resolves the conflicts that counters leave behind — the api level and the
frozen api names, the stats model version — by rules, not by a human coin flip.
```bash
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_counters .           # repair the checkout against HEAD
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_counters --plan .    # what the rules say, write nothing
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_counters --base master .
```
## 2. The rules

Mid-pick the integrate loop hands the resolver to `git_.git_pick` as the regeneration callback
(`tool/deploy_integrate.md` § 6); the `counters` step applies the drift pass after the picks
(its § 1):

| situation | resolution |
|---|---|
| a pick where both sides added frozen names | names: the union (ours, then theirs' additions); level: max(both) **+ 1** — the union freezes more surface than either bump covered |
| a pick where the names did not move, both sides re-levelled | level: max(both) |
| `TOOL_STATS_MODEL_VERSION` moved on both sides | max(both) + 1 (a trailing `# N: …` history note is kept) |
| drift: names differ from the default branch, the level did not move | level: base + 1 (this is exactly the precheck `api` stop, repaired) |
| drift: names added by two or more branches | level: max(base, tree, every contributing branch) + 1 |
| drift: the tree's version below the default's | version: max(tree, base) + 1 |
| anything moved | the generated docs re-render from the merged tree: the env and alias registry pages, every registered docs block (api-names, the hook-gate table, the docs contents, the About fact lists) and the packaged About copy (`deploy_.deploy_regen`) |
| the profile declares `regen_goldens` | the command runs in the worktree after the picks; the files it rewrote are committed and named in the row |

## 3. ⚠ What the rules never touch

The rules own **declaration lines only**: whole-line integer constants and the named collection
entries. A conflicted counter file whose clash reaches any other line (real code), a constant
with no parseable value, a conflict beyond the named collection — all refuse, the markers stay
and the pick aborts with the original report: **real code conflicts are never auto-resolved
here**. Whatever the rules repair is committed as one
`chore: shared counters resolved for the integrated set` commit; a rerun recognises its own
counters commit on the scratch branch (`tool/deploy_integrate.md` § 4) and does not stack a
second one. The suite stays the safety net, and the batch bisect (`tool/deploy_batch.md`) names
the culprit branch.

## 4. Known problems

* A counter with a hand-written value the rules cannot parse is left untouched — silently by
  design (§ 3): the plan lists only what the rules would change, so a counter left alone
  appears nowhere in its output.

## 5. Adjacent

* `guide/deploy_ship.md` § 4.2 — which version number moves and who moves it
* `reference/deploy_checks.md` — the `api` row these rules repair

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a4ebc0e5
deploy_counters 539b4396  unverified
-->
