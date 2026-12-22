# Git Conflict — the mechanical kinds of a merge conflict, resolved; the rest reported

> `git_conflict` resolves the conflicts that are not semantic: both sides appended at the
> same spot — a registry entry, a table row, an import, a test function, a constant. It reads
> the three stages of every unmerged file, classifies each hunk, unions the additive ones and
> reports everything else with base/ours/theirs excerpts. It never stages, commits or continues.

    cct git_.git_conflict [<repo>] [--dry]

## 1. What is resolved

The stages come from the index (`git ls-files -u`: base `:1`, ours `:2`, theirs `:3`); the
hunks come from `git merge-file -p --diff3` over them — git's own merge machinery, with the
base section visible. Each conflict hunk is classified:

| Kind | Shape | Taken |
|------|-------|-------|
| `identical` | ours == theirs | one copy |
| `ours-only` / `theirs-only` | one side equals base | the other side |
| `additive` | both sides = base + their own inserted lines | the insertions woven in base order, ours then theirs |
| `collection-tail` | base ends a Python collection `…X)` / `…X}` / `…X]`, each side appended entries before the closing token | token-level union of the entries, comma-joined, ast-validated |
| `imports` | every line of the hunk is a Python import | union of the sides, deduped |
| `table-rows` | every line of the hunk is a markdown table row | union of the sides, deduped |
| anything else | both sides changed the same lines | UNRESOLVED — markers stay, the hunk is reported |

The registry-tail case is the one the integration loop meets most: `_CHECKS` gained
`'commits'` on one side and `'plugin'` on the other, both before the same closing brace —
the union keeps both entries. Identical added blocks are taken once; a block contained in
the other as a prefix is contained, not doubled. Different blocks keep every line: two
appended functions share `pass` lines, and a line-wise dedupe would eat a body.

## 2. ⚠⚠ The safety gates

* A resolved `.py` file must pass `ast.parse`. A union that breaks the syntax reverts the
  whole file: the markers stay, every hunk is reported as `reverted` with the parser's reason.
* The collection-tail union must parse on its own — standalone or wrapped in the matching
  opening token, since a hunk is usually a collection's tail — before it is taken.
* An unresolved file is left exactly as the merge wrote it: markers in place, human edits
  untouched. Line numbers in the report refer to the diff3 render of the stages.
* Add/add (no base stage), delete/modify, binary, non-UTF-8 and non-regular blobs are
  refused with a reason — never guessed.

## 3. What it never does

Nothing is staged, committed or continued: the caller decides. `deploy_integrate` stages
and continues a fully resolved pick (`git add -u`, `cherry-pick --continue` with the original
author and the profile committer identity) and marks the pick row `auto-resolved N hunk(s)`;
the precheck and the suite after it are the safety net. Anything unresolved aborts the pick
as before, with the unresolved hunks in the report. `--dry` classifies and reports without
writing a single file.

## 4. The answer

A dict: `ok`, `files` (one entry per unmerged file: `file`, `resolved`, `hunks`, `auto`,
`kinds`, `note`, `unresolved` hunks with `line`, `reason` and the three excerpts),
`resolved` (the files written clean), `resolved_hunks`, `unresolved_hunks`, `note`.
The CLI prints it as a table — file, hunks, auto-resolved, status — with the unresolved
hunks and their excerpts under it; exit code 0 when everything resolved, 1 when not,
2 outside a repository.
