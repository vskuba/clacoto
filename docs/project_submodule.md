# The Clacoto pointer: state and bump without stealing someone else's line

> Two checkouts of one repository diverge silently: the gitlink points at the old tip, an
> edit has moved to another directory, the panel spins without the fresh line and stays silent.
> `project_submodule_state()` names the gitlink, the checkout's tip, the kinship of
> the lines and the list of files between them; `project_submodule_bump()` fetches the line from
> the second checkout, merges the unfused part through a temporary branch and leaves the tip on
> the merge. The commands work **against the project** — the one found by cwd or
> named by `--project`, not against the checkout they were launched from (§4). The tool —
> `.clacoto/core/src/clacoto/project_/project_submodule.py`,
> CLI: `python3 -m clacoto.project_.project_submodule state|bump [--line] [--from] [--project]`.

## 1. Why two checkouts are two lines

`clacoto` lives in two directories as one repository: a standalone deployment
(the common layer is edited there) and a submodule `<root>/project/.clacoto/core` (where the panel reads it
from there). A commit of an edit in one checkout does not move the pointer in the other; until
the human remembers about `git add .clacoto/core`, the panel spins on the old
tip. The symptom is always the same: "the edit is in the file, but the panel does not
see it" — and this is not a panel bug, it is a divergence of the line from the gitlink.

Two rules follow. The common layer's edit is committed in the checkout where it is edited, and
right there the project's pointer is brought to the new tip. The check "the pointer ==
the tip" is done with a tool, not with an eye: with a detached HEAD the question "what is missing"
does not exist.

## 2. `project_submodule_state` — what and how diverges

```python
project_submodule_state() -> {'project', 'layer', 'gitlink', 'checkout',
                              'synced', 'ancestor', 'pushed', 'remote',
                              'dirty', 'behind', 'files'}
```

`gitlink` — the sha from the project's tree (`ls-tree HEAD Clacoto`). `ancestor` —
the gitlink is an ancestor of the checkout: the project's line is already inside the common one. `files` — `diff --stat`
between the lines: what exactly will arrive in the panel on bump. Exactly this list a human
wants to see in words, not a list of git objects. The answer also carries
`project` and `layer` — **which** project and **which** checkout were used: a command that silently
works in the wrong place can no longer do it (§4).

### ⚠⚠ 2.1 There are three lines, not two: the working tree is a line too

`synced` answers about the **pointer**: whether the gitlink and the checkout's tip have met. This is
not enough. An edit lying unsaved in the submodule's working tree does not
reach the deployment at all — the submodule is pulled along the gitlink and knows nothing about the disk, — and `synced`
honestly says "they met".

So the answer carries two more fields:

| Field | What it means | Strictness |
|------|------------|-----------|
| `dirty` | an edit in the checkout's working tree that is in neither the line nor the pointer (counting untracked files) | **stop**: the deployment will not see it |
| `behind` | by how many commits the tip has fallen behind its origin branch | a glance: falling behind can be deliberate |

⚠⚠ **The price of blindness was measured on 27.10.2026 on DatingAi.** The edit of `src/clacoto/round_/round_slot.py`
(the new `every` argument of `round_slot_due`) lay unsaved in the submodule's working tree,
while in the common layer's origin the same code was already a separate commit —
that is, the checkout was three behind. The project's commit that used this argument
went to prod **alone**. There nine rounds fell
with `TypeError: round_slot_due() got an unexpected keyword argument 'every'` on every
tick of ten hours: the incoming mail was not picked up, the replies were not written, while the panel
looked correct — the switches are up, presence and sending
work, the questionnaire log is empty. And `state`, set up exactly against
the divergence of lines, answered `synced: true, files: []`.

The answer of that day reads at first glance today:

```json
{"gitlink": "d5407de", "checkout": "d5407de", "synced": true,
 "dirty": ["src/clacoto/round_/round_slot.py"], "behind": 3, "files": []}
```

⚠ The path in `dirty` is taken by splitting on a space, not by a cut from the third character:
the `--porcelain` mark is two characters (` M `, `?? `), but the answer comes `strip`-ped,
and on the **first** line the leading space of the mark is already eaten. A cut by position cut off
the first letter of the path, and it looked like a typo in the file name.

## 3. `project_submodule_bump` — a dance of merge, not a move

```python
project_submodule_bump(line='master', from_repo='/path/to/second/checkout') ->
    {'project', 'layer', 'sha', 'merged', 'files'}
```

The order the module does itself: the target from `--from` (the same branch where the
edit is) is taken by fetch; if the checkout's HEAD is not an ancestor of the target, the HEAD is merged
into `<line>` by a merge through a temporary branch — a union, not a move; the tip
stays on the merge. `merged: true` — means the checkout's line was unfused and it was not
stolen; `files` — what this gave the project. The pointer's commit (`git add .clacoto/core`, the message) — the business of whoever commits: the module names the sha, it does not
commit.

A bump without a merge is a move: the panel loses everything that was arranged in the second
checkout, and loses it silently. That is exactly why `state` before the edit shows `files`
between the lines, and `bump` does the merge itself.

### ⚠⚠ A bare `--line master` aims at the **local** branch, and in a submodule it is dead

`master` without `--from` resolves in the submodule's checkout, and there local branches are
**stale by nature**: the submodule lives detached (`HEAD` on a sha, not on
a branch), and `master` in it stays where `clone` left it. Nobody moves it,
because nobody uses it.

This looks like the tool lying, and is not recognized at once:

```bash
python3 -m clacoto.project_.project_submodule bump --line master
{'sha': 'aabe1d5…', 'merged': true, 'files': []}     # ← the same sha as before
```

The answer is entirely truthful: the target (`master` = `f7bb61c`) turned out to be an **ancestor** of the current
tip, the merge of the stale line honestly returned the tip to its place. The target was wrong,
not the answer. Measured on 06.10.2026 in a big submodule project: the pin stood 30 commits
behind, and `--line master` three times in a row "successfully" moved nothing.

The target is named in one of two ways — both point at the live line:

```bash
git -C .clacoto/core fetch origin                     # refresh first
python3 -m clacoto.project_.project_submodule bump --line origin/master
python3 -m clacoto.project_.project_submodule bump --line master --from .clacoto/core
```

⚠ A check on the spot, in one line: if `sha` in the answer equals the previous `checkout`
from `state`, the bump moved nothing — regardless of what `merged` says.

## 3.1 ⚠⚠ A merge conflict is resolved by the human — the tool returns the checkout

Only what does not argue can be merged by itself. Two meaningful edits of one place —
this is a choice, and only the one who knows why they were made can make it.

So `bump` on a conflict **refuses in words** and returns the checkout exactly
to where the human stood: the interrupted merge is reverted, the HEAD stands back on
its line, the temporary branch is removed.

```
error: the lines diverged in content, the merge could not be done by itself — arguing: conf.txt.
        The checkout is returned to the former line, nothing is lost.
        Resolve by hand: cd <checkout> && git merge master
```

⚠ **Before it threw `CalledProcessError` in the middle of the merge.** The checkout was left with the
conflict in the tree, on a foreign commit and with a hanging `_psm-tmp`, and the human saw
`Command '[...]' returned non-zero exit status 128` — neither what happened, nor where
his line is now. Worse, the tail broke the **next** visit: `branch` on
a taken name fell, and the cause looked entirely different. Measured on a live
divergence of DatingAi ↔ RhapsodyAi on 01.10.2026; the damaged checkout of PersonaAI
stood on a commit of someone else's repository.

⚠ Before the work the tool removes the tail of the last failure itself — a visit after
a failure no longer stumbles on a taken branch name.

### `--from` takes the project root, not only the path to the layer

"Take the line from DatingAi" — a natural formulation, and keeping
`…/DatingAi/.clacoto/core` in mind is not required of a human. The tool descends into the layer's subfolder
itself if it is there; a direct path to the checkout also works.

⚠⚠ **Before, the project root silently broke the whole dance.** `fetch` pulled the line of
**the project itself**, a foreign history arrived — and further:
`merge-base --is-ancestor` answered "not an ancestor" even for matching lines,
and the merge stumbled on `refusing to merge unrelated histories`. From outside this
looked like "the lines diverged" where they were identical, and the checkout
moved to a commit of someone else's repository.

The sign by which this is recognized in the refusal: there are **no** arguing files. A content
conflict always names at least one file; an empty list means the
merge did not start at all.

## 4. ⚠⚠ Against which project the command: the target and a refusal instead of a silent corruption

Before 05.12.2026 both commands took the target to be **the checkout the module's file
lies in**. A launch from the project's directory with `PYTHONPATH` pointing at a standalone checkout
(a natural one: "the layer is over there, and the project — here") steered the command to the
standalone checkout. The outcome of 05.12.2026 on acme-service-ai:

* `state` silently answered `gitlink: ""` — over me, the standalone one, there is no project;
* `bump --line origin/master` moved the **standalone** checkout to a
  detached HEAD — the checkout was left without a branch, and the harness adapter's `land`
  refused to merge into it;
* no error, no warning — the tool's lie was discovered only at land.

How the target is found now (in `src/clacoto/project_/project_submodule.py`, `_target`):

1. **`--project DIR`** — the named project; if its tree has no submodule gitlink of the layer
   (`.clacoto/core`, for the un-migrated ones — `clacoto`/`py_modules`) —
   a refusal with the directory's name.
2. **The project from cwd** — if the working directory's git repository holds
   the layer's submodule (a gitlink in `ls-tree HEAD`), the target is it, wherever
   the code was launched from. `PYTHONPATH` decides whose code is executed, — and nothing else
   affects anything.
3. **The project above the submodule checkout** — if standing in it (in cwd or where the module
   lives), the superproject with the pointer is found above it.

Nothing found — **a refusal in words**: in the layer's standalone checkout the line is edited
directly, not the pointer, and the command has nothing to do there. The message names
the checkout and shows how to call the command:

```
error: I cannot tell against which project the command runs: above the checkout /home/…/clacoto
        there is no project with the clacoto pointer, and cwd is not such a project; this very
        checkout is standalone, not a submodule. … Show the project:
        cd <project directory> && PYTHONPATH=.clacoto/core python3 -m clacoto.project_.project_submodule state|bump …
        or --project <project directory>
```

Both commands in the output name **the project and the checkout used** — the fields
`project` and `layer`: "what was taken with what" is visible before it has been hit.

### ⚠⚠ bump does not move a checkout standing on a branch

Moving a checkout to a commit — means detaching the HEAD; on a submodule checkout
this is the native state (there is no branch there), on a checkout with a branch — the loss of the branch.
Now `bump` looks at `symbolic-ref HEAD` **before any movement** and on a branch —
refuses, touching nothing:

```
error: the checkout /home/…/clacoto stands on the branch 'master', and bump moves
        the checkout to a commit, detaching the HEAD — the branch after it will not remain.
        Move the line here by hand, by merge: cd … && git merge origin/master.
```

`state` reads such a checkout: the refusal is only about movement.

## Pitfalls

- **`git fetch <path> <sha>` does not take a sha** — only a ref name. The module fetches
  the same branch from the other checkout; a sha target is carried by an already existing ref.
- **the pointer is edited in the same change as the edit** — one survived a
  "I'll add it later": "later" never comes, and the panel between the two lines sees
  no edit at all.
- **`ls-tree` answers outside a submodule context too** (an ordinary tree entry) —
    the gitlink is told apart by the mode `160000`, not by a non-empty output; in a standalone
    checkout before 05.12.2026 this gave a silent `gitlink: ""` instead of a refusal (§4).
- **the project's pre-push hook** does not let a pointer that is not in the common line's origin:
    before the project's push the tip must have been launched to the origin, not only
    lie in a local object.
