# Clacoto pointer — state and bump without stealing someone else's line

> The layer is a submodule at `.clacoto/core`; the project pins its tip with a gitlink. `state`
> names the gitlink, the checkout's tip, the files between them, and uncommitted work; `bump`
> fetches the target line, merges what is not yet in the checkout, and leaves the tip on the merge.
> Both commands work against the project named by `--project`, by cwd, or above the submodule.

Search: clacoto pointer state, bump the submodule without losing a line, gitlink checkout divergence, uncommitted submodule work

## 1. What it is for

Two checkouts of one repository drift silently: the gitlink points at an old tip, an edit lives in
another checkout, and the panel still runs the old line. Use `project_submodule` to see the
divergence before the edit and to move the pointer after it.

The order is: `state` → commit the layer edit in its checkout → `bump` → `git add .clacoto/core`
and commit the pointer. Commit the pointer in the same change as the edit; "later" never comes,
and the panel sees neither line until it does. The tool names the sha; it does not commit the
pointer for you.

## 2. Commands

```bash
python -m clacoto.project.project_submodule state [--project DIR] [--no-fetch]
python -m clacoto.project.project_submodule bump --line origin/master
    [--from DIR] [--project DIR]
```

- `state` prints one JSON object: `project`, `layer`, `gitlink`, `checkout`, `synced`,
  `ancestor`, `pushed`, `remote`, `dirty`, `behind`, `files`.
- `--no-fetch` makes `state` judge the push verdict from already fetched branches without the
  network.
- `bump --line` names a branch or a ref; the default is `master`. Use `origin/master`, or pass
  `--from DIR` to take the line from another checkout.
- `--from` accepts the project root or the path to the layer checkout.
- `--project` names the project whose pointer is asked about. Without it the target is found from
  cwd, then from the superproject above the submodule. A named project whose tree has no layer
  gitlink is refused with the directory's name; a standalone layer checkout has no project above
  it and is refused in words, because the line there is edited directly, not through a pointer.

## 3. How it works

The module is `src/clacoto/project/project_submodule.py`; its callable surface is
`project_submodule_state()` and `project_submodule_bump()`, the same two commands as §2.

`state` compares the gitlink from the project tree with the submodule checkout's tip. `synced` is
true when those two shas are equal; it says nothing about the working tree. `pushed` says whether
the checkout tip was found on an origin branch, and `remote` names that branch (`''` — nowhere);
a pointer moved to an unpushed sha drops the deployment with `upload-pack: not our ref`. `dirty`
lists uncommitted files in the checkout (including untracked files), and `behind` counts commits
the tip has fallen behind its origin branch. `files` is the diff stat between the lines: what a
bump would bring. `ancestor` says whether the gitlink is already contained in the checkout.

With `--from`, `bump` fetches the target from that second checkout; without it, the target
resolves in the submodule itself (local branches there are stale, so use `origin/<branch>` after a
fetch or pass `--from`). If the checkout's HEAD is not an ancestor of the target, it merges HEAD
into the target through a temporary branch, so the second line is preserved instead of being
overwritten. It returns `{project, layer, sha, merged, files}` and does
not commit. A content conflict is refused in words: the interrupted merge is aborted, the checkout
returns to its former line, and the temporary branch is removed. A checkout standing on a branch is
also refused before any movement, because bump detaches HEAD.

## 4. Worked example

```bash
python -m clacoto.project.project_submodule state
# make and commit the edit in .clacoto/core
python -m clacoto.project.project_submodule bump --line origin/master --from ../other-checkout
git add .clacoto/core
git commit -m "Clacoto: move the layer pointer"
```

Read `state` first: if `dirty` is non-empty, the deployment will not see those edits. If `files` is
empty and `synced` is true, there is nothing to bump.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `bump --line master` moves nothing | In a submodule, local `master` is stale. Use `origin/master` or `--from` a checkout where the line is live. |
| `synced` is true but the panel misses an edit | The edit is uncommitted (`dirty`), the checkout is behind its origin, or the pointer was not committed in the same change. Commit it and stage `.clacoto/core` with it. |
| `bump` refuses with a content conflict | Two lines changed the same place. Resolve it by hand in the checkout; the tool returned the checkout to its former line and left no temporary branch. |
| `bump` refuses because the checkout is on a branch | A branch would be lost by detaching HEAD. Merge the line by hand or move the checkout to a detached state first. |
| A sha is passed to `--line` with `--from` | `git fetch` takes a ref name, not a sha. Fetch the branch and pass the ref; without `--from`, a sha already in the submodule resolves. |
| `state` reports a different project than expected | Pass `--project DIR`; the output names both the project and the layer it used. |
| The project push hook rejects the pointer | The new tip must be on the layer's origin, not only in a local object. Push the layer first. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9e3b5830
project_submodule 41b130b9
-->
