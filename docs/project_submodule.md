# Clacoto pointer: state and bump without stealing someone else's line

> Two checkouts of one repository diverge silently: the gitlink points at an old
> tip, an edit rode off into another directory, a panel spins without a fresh line and
> is silent. `project_submodule_state()` names the gitlink, a checkout's tip, the kinship
> of the lines and a list of files between them; `project_submodule_bump()` fetch'es a line from
> the second checkout, merges an unmerged one through a temporary branch and leaves the tip on
> the union. The commands work **against a project** — the one found by cwd or
> named by `--project`, not against the checkout from which they were launched (§4). The tool —
> `.clacoto/core/tools/dev/project_/project_submodule.py`,
> CLI: `python3 -m project_.project_submodule state|bump [--line] [--from] [--project]`.

## 1. Why two checkouts are two lines

`clacoto` lives in two directories as one repository: a standalone
lay-out (where the common layer is edited) and a submodule `<root>/project/.clacoto/core` (where a panel reads
it). A commit of an edit in one checkout does not move the pointer in the other; until
a person remembers `git add .clacoto/core`, a panel spins on an old
tip. The symptom is always the same: "the edit is in the file, but a panel does not see
it" — and that is not a panel's bug, but a divergence of a line with a gitlink.

From this, two rules. An edit of the common layer is committed in the checkout where they edit, and
the project's pointer is brought up to the new tip right there. The check "pointer ==
tip" is done by a tool, not by eye: with a detached HEAD the question "what is missing"
does not exist.

## 2. `project_submodule_state` — what and how diverges

```python
project_submodule_state() -> {'project', 'layer', 'gitlink', 'checkout',
                              'synced', 'ancestor', 'pushed', 'remote',
                              'dirty', 'behind', 'files'}
```

`gitlink` — a sha from the project's tree (`ls-tree HEAD Clacoto`). `ancestor` —
whether the gitlink is an ancestor of the checkout: the project's line is already inside the common one. `files` — `diff --stat`
between the lines: what exactly will arrive into the panel at a bump. Exactly this list a person
wants to see in words, not as a list of git objects. The answer also carries, besides,
`project` and `layer` — **which** project and **which** checkout were used: to work
silently somewhere else, the command no longer knows how (§4).

### ⚠⚠ 2.1 There are three lines, not two: a working tree is also a line

`synced` answers about the **pointer**: whether a gitlink and a checkout's tip converged. That
is little. An edit lying in a submodule's working tree unsaved does not get into the lay-out
at all — a submodule is pulled by gitlink and knows nothing of the disk — while `synced`
honestly says "converged" at this.

Therefore an answer carries two more fields:

| Field | What it means | Strictness |
|-------|---------------|------------|
| `dirty` | an edit in a checkout's working tree that is in neither the line nor the pointer (counting untracked files) | **stop**: a lay-out will not see it |
| `behind` | by how many commits the tip fell behind its origin's branch | a glance: a lag can be deliberate |

⚠⚠ **The price of blindness was measured 27.10.2026 on DatingAi.** An edit of `tools/system/round_/round_slot.py`
(the new `every` argument of `round_slot_due`) lay in a submodule's working tree
unsaved, and in the common layer's origin the same code was already there as a separate commit —
that is, the checkout was three behind. A project's commit that used this
argument rode off to prod **alone**. There nine laps were falling
`TypeError: round_slot_due() got an unexpected keyword argument 'every'` every
tick for ten hours: incoming letters were not taken, answers were not written, a panel
at this looked fine — the switches are raised, presence and sending
work, in a journal a questionnaire is empty. And `state`, raised exactly
against a divergence of lines, answered `synced: true, files: []`.

The answer of that time reads today at first glance:

```json
{"gitlink": "d5407de", "checkout": "d5407de", "synced": true,
 "dirty": ["tools/system/round_/round_slot.py"], "behind": 3, "files": []}
```

⚠ A path in `dirty` is taken by parsing on a space, not by a slice from the third character:
the `--porcelain` marker is two-character (` M `, `?? `), but the answer comes already `strip`ped,
and for the **first** line the marker's leading space is already eaten. A by-position slice cut off
a path's first letter, and it looked like a typo in a file's name.

## 3. `project_submodule_bump` — a merging dance, not a relocation

```python
project_submodule_bump(line='master', from_repo='/path/to/second/checkout') ->
    {'project', 'layer', 'sha', 'merged', 'files'}
```

The order the module does itself: a target from `--from` (the same branch there, where
the edit is) is taken by a fetch; if a checkout's HEAD is not an ancestor of the target, HEAD is merged
into `<line>` by a merge through a temporary branch — a union, not a relocation; the tip
stays on the merge. `merged: true` — means a checkout's line was unmerged and it was
not stolen; `files` — what this gave to the project. A pointer's commit (`git add .clacoto/core`, a message) — the business of whoever commits: the module names a sha, it does not
commit.

A bump without a merge is a relocation: a panel loses everything that was arranged in the second
checkout, and loses it silently. Exactly for this `state`, before an edit, shows `files`
between the lines, and `bump` itself makes a merge.

### ⚠⚠ A bare `--line master` aims at the **local** branch, and it is dead in a submodule

A `master` without `--from` resolves in a submodule's checkout, and there local branches
are **outdated by nature**: a submodule lives detached (`HEAD` on a sha, not on a
branch), and a `master` in it stays where `clone` left it. Nobody
moves it, because nobody uses it.

It looks like a tool's lie, and is recognized not at once:

```bash
python3 -m project_.project_submodule bump --line master
{'sha': 'aabe1d5…', 'merged': true, 'files': []}     # ← the same sha as was
```

The answer is truthful entirely: the target (`master` = `f7bb61c`) turned out to be an **ancestor** of the current
tip, and a merge of an outdated line honestly returned the tip in place. It was the target that
was wrong, not the answer. Measured 06.10.2026 in a big submodule-project: a pin stood 30 commits
behind, and `--line master` three times in a row "successfully" moved nothing.

A target is named by one of two ways — both point at a live line:

```bash
git -C .clacoto/core fetch origin                     # first, freshen
python3 -m project_.project_submodule bump --line origin/master
python3 -m project_.project_submodule bump --line master --from .clacoto/core
```

⚠ The check is on the spot, in one line: if a `sha` in the answer equals the former `checkout`
from `state`, a bump moved nothing — regardless of what `merged` says.

## 3.1 ⚠⚠ A person resolves a merge conflict — a tool returns the checkout

To merge by itself is possible only what does not argue. Two meaningful edits of one place —
that is a choice, and only whoever knows why they were made can make it.

Therefore `bump` at a conflict **refuses in words** and returns the checkout exactly
there where a person stood: an interrupted merge is undone, HEAD stands back onto
his line, a temporary branch is removed.

```
error: the lines diverged by content, an automatic merge did not work — arguing: conf.txt.
        The checkout is returned to its former line, nothing is lost.
        Resolve by hand: cd <checkout> && git merge master
```

⚠ **Formerly it threw a `CalledProcessError` in the middle of a merge.** A checkout stayed with a
conflict in the tree, on someone else's commit and with a dangling `_psm-tmp`, and a person saw
`Command '[...]' returned non-zero exit status 128` — neither what happened, nor where
his line is now. Worse, the tail broke the **next** attempt: a `branch`
onto a taken name fell, and the reason looked altogether different. Measured on a live
divergence DatingAi ↔ RhapsodyAi 01.10.2026; the affected checkout PersonaAI
stood on a commit of someone else's repository.

⚠ Before work a tool removes the tail of a past failure itself — an attempt after an
accident no longer runs aground onto a taken branch name.

### `--from` accepts a project's root, not only a path to the layer

"Take a line from DatingAi" — a natural wording, and to keep in mind
`…/DatingAi/.clacoto/core` a person is not obliged. A tool itself descends into a layer's subfolder
if it is there; a direct path to a checkout also works.

⚠⚠ **Formerly a project's root silently broke the whole dance.** A `fetch` pulled a line of
the **project itself**, someone else's history arrived — and further:
`merge-base --is-ancestor` answered "not an ancestor" even of matching lines,
and a merge ran aground onto `refusing to merge unrelated histories`. From outside this
looked like "the lines diverged" where they are identical, and a checkout at this
rode off onto a commit of someone else's repository.

The sign by which this is recognized in a refusal: there are **no** arguing files. A content
conflict always names at least one file; an empty list means a
merge did not start at all.

## 4. ⚠⚠ Against which project a command runs: a target and a refusal instead of a silent spoil

Before 05.12.2026 both commands counted as a target **the checkout in which a module's file
lies**. A launch from a project's directory with a `PYTHONPATH` onto a standalone checkout
(a natural one: "the layer is over there, and the project — here") led the command into
a standalone checkout. The result 05.12.2026 on acme-service-ai:

* `state` silently answered `gitlink: ""` — over my head, standalone, there is no project;
* `bump --line origin/master` moved the **standalone** checkout onto
  a detached HEAD — the checkout stayed without a branch, and a harness adapter's `land`
  refused to merge into it;
* neither an error nor a warning — a tool's lying was found out only at a land.

How a target is found now (in `tools/dev/project_/project_submodule.py`, `_target`):

1. **`--project DIR`** — a named project; if its tree has no gitlink of a layer
   submodule (`.clacoto/core`, at the not-migrated ones — `clacoto`/`py_modules`) — a refusal with a directory's name.
2. **A project from cwd** — if a git repository of the working directory holds a layer
   submodule (a gitlink in `ls-tree HEAD`), the target is it, from wherever
   the code was launched. `PYTHONPATH` decides whose code executes — and affects
   nothing else.
3. **A project above a submodule-checkout** — if standing in it (in cwd or where a module lives),
   above it a superproject with a pointer is found.

Nothing was found — **a refusal in words**: in a standalone checkout of the layer they edit a line directly,
not a pointer, and a command has nothing to do there. A message names a
checkout and shows how to call a command:

```
error: I cannot tell against which project the command runs: above the checkout /home/…/clacoto
       there is no project with a clacoto pointer, and cwd is not such a project; this very
       checkout is standalone, not a submodule. … Show the project:
       cd <project directory> && PYTHONPATH=.clacoto/core python3 -m project_.project_submodule state|bump …
       or --project <project directory>
```

Both commands name the **project and checkout used** in their output — the fields
`project` and `layer`: "what was taken with what" is visible before one is hit by it.

### ⚠⚠ a bump does not move a checkout standing on a branch

To move a checkout onto a commit means to detach a HEAD; on a submodule-checkout
that is the native state (there is no branch there), on a checkout with a branch — a loss of a branch.
Now `bump` looks at `symbolic-ref HEAD` **before any movement** and on a branch —
it refuses, touching nothing:

```
error: the checkout /home/…/clacoto stands on a branch 'master', and a bump moves
       a checkout onto a commit, detaching a HEAD — after it a branch will not remain.
       Move the line here by hand, with a merge: cd … && git merge origin/master.
```

`state` reads such a checkout: the refusal touches only movement.

## Rakes

- **`git fetch <path> <sha>` does not take a sha** — only a ref's name. A module fetch'es
  the same branch from someone else's checkout; a target sha is passed as an already existing label.
- **a pointer is edited in the same change as the edit** — I lived through one "I will add it later": "later"
  does not come, and a panel between two lines sees neither one edit.
- **`ls-tree` also answers outside a submodule context** (an ordinary tree entry) —
  a gitlink is told apart by the mode `160000`, not by a nonempty output; in a standalone
  checkout, before 05.12.2026, this gave a silent `gitlink: ""` instead of a refusal (§4).
- **a project's pre-push hook** does not let through a pointer that is not in the common line's origin: before a push of a
  project a tip must be pushed into origin, and not only
  lie in a local object.