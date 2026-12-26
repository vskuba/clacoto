# Git Conflict — the mechanical kinds of a merge conflict, resolved; the rest reported

> Resolve non-semantic merge conflicts by reading the three stages, unioning additive hunks, and reporting everything else with excerpts.

Search: resolve mechanical merge conflict, union additive conflict hunks, import and table row conflict, merge conflict safe ast check, cherry-pick conflict resolver

## 1. What it is for

`git_conflict` resolves conflicts that are not semantic: both sides appended at the same spot, a
registry entry, a table row, an import, a test function, or a constant. It reads the three stages
of every unmerged file, classifies each hunk, unions additive ones, and reports everything else
with base, ours, and theirs excerpts. It never stages, commits, or continues. `git_pick` uses it
for a single cherry-pick: a fully resolved pick is staged and continued, an unresolved one is
aborted.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_conflict
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_conflict /srv/repo --dry
```

The optional `repo` is the repository with a merge or cherry-pick in progress; the default is
cwd. `--dry` classifies and reports without writing any file.

## 3. What is resolved

The stages come from the index (`git ls-files -u`: base `:1`, ours `:2`, theirs `:3`). Hunks come
from `git merge-file -p --diff3` over them, so git's own merge machinery shows the base section.
Each hunk is classified:

| Kind | Shape | Taken |
|------|-------|-------|
| `identical` | ours equals theirs | one copy |
| `ours-only` / `theirs-only` | one side equals base | the other side |
| `additive` | both sides are base plus their own inserted lines | insertions woven in base order, ours then theirs |
| `collection-tail` | base ends a Python collection; each side appended entries before the closing token | entries joined with a comma, ast-validated |
| `imports` | every line is a Python import | union of the sides, deduped |
| `table-rows` | every line is a markdown table row | union of the sides, deduped |
| anything else | both sides changed the same lines | UNRESOLVED; markers stay and the hunk is reported |

The registry-tail case is the most common in the integration loop: `_CHECKS` gained `'commits'` on
one side and `'plugin'` on the other, both before the same closing brace, and the union keeps
both entries. Identical added blocks are taken once; a block contained in the other as a prefix is
contained, not doubled. Different blocks keep every line: two appended functions share `pass`
lines, and line-wise dedupe would eat a body.

## 4. The safety checks

- A resolved `.py` file must pass `ast.parse`. A union that breaks syntax reverts the whole file:
  markers stay, every hunk is reported as `reverted` with the parser's reason.
- The collection-tail union must parse on its own, standalone or wrapped in the matching opening
  token, before it is taken.
- An unresolved file is left exactly as the merge wrote it: markers in place, human edits
  untouched. Line numbers in the report refer to the diff3 render of the stages.
- Add/add (no base stage), delete/modify, binary, non-UTF-8, and non-regular blobs are refused
  with a reason, never guessed.

## 5. What it never does

Nothing is staged, committed, or continued: the caller decides. `git_pick_apply` (used by
`deploy_integrate`) stages and continues a fully resolved pick (`git add -u`, `cherry-pick
--continue` with the original author and the profile committer identity), and `deploy_integrate`
marks the pick row `auto-resolved N hunk(s)`. The precheck and the suite after it are the safety
net. Without a regeneration callback, anything unresolved aborts the pick with the unresolved
hunks in the report; `git_pick_apply` skips an empty pick (`empty`) or one the resolution emptied
(`emptied`), and accepts a `regen` callback that can rewrite generated files and let the pick
continue. `--dry` classifies and reports without writing a file.

## 6. The answer

A dict with `ok`, `files` (one entry per unmerged file: `file`, `resolved`, `hunks`, `auto`,
`kinds`, `note`, and `unresolved` hunks with `line`, `reason`, and the three excerpts), `resolved`
(the files written clean), `resolved_hunks`, `unresolved_hunks`, and `note`.

The CLI prints a table: file, hunks, auto-resolved, status, with unresolved hunks and excerpts
under it. Exit code 0 means everything resolved, 1 means not, 2 means git could not read the
repository or the conflict (including outside a repository).

## 7. Worked example

A conflict in a registry where both branches appended a check:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_conflict --dry
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_conflict
```

The dry run shows the `collection-tail` hunks and what would be taken. The second writes the
resolved files. If a hunk is `UNRESOLVED`, edit it by hand; the file still has its markers.

## 8. Pitfalls

- A semantic conflict is not resolved by a union. A hunk where both sides changed the same line is
  reported, not guessed.
- A resolved file that does not parse is reverted entirely, not partially. Fix the input and rerun.
- Add/add, delete/modify, binary, non-UTF-8, and non-regular files are refused. The caller must
  resolve those.
- The module never stages or continues. Run the repository's own pick flow after reading the
  report.
- `git_pick` stages and continues only when every hunk resolved; an unresolved pick is aborted.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          af4f368c
git_conflict  72498d95
git_pick      8f1280ee
-->
