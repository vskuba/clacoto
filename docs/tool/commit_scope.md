# Commit scope — what changed, who touched it, and whether the docs moved

> `commit_scope` groups a working tree by area and last author, and flags staged modules whose
> doc line is missing. `commit_style` checks the shape of a commit message. Use `commit_scope`
> before staging, `commit_style` before committing.

Search: what changed in this tree and who touched it, staged modules missing documentation line, commit message style check

## 1. What it is for

| Module | Job |
|--------|-----|
| `commit_scope` | report changes by area and last touch; list staged modules with no `Documentation:` line |
| `commit_style` | lint one commit message: subject, body, length, and the project's rules |

The order is: `commit_scope` to choose the commit boundary, stage it, `commit_style` to check the
message, then commit.

## 2. Commands

```bash
python -m clacoto.commit_.commit_scope [--root DIR]
python -m clacoto.commit_.commit_style <ref> [-n 1] [--root DIR]
```

- `commit_scope` prints the changed files grouped by area, with the last author and the staged
  modules that have no `Documentation:` line. It writes nothing.
- `commit_style` takes a ref (`HEAD`, a sha, or `A..B`) and `-n` for how many recent commits to
  lint (default `1`). It prints the findings and the count.
- Both accept `--root`; both return `0` unless an error occurs. A style finding is printed, not an
  exit code.

## 3. How it works

`commit_scope_changes` reads `git status` and `git diff` in the project root, folds paths to their
area (the top-level package or the `.clacoto/tools/<ns>_` namespace), and asks `git blame` for the
last author of each area. `commit_scope_guard` checks the staged modules for the
`Documentation:` line required by `docs/rule/pattern_tool.md`; a test file and an `__init__.py` are
skipped.

`commit_style_lint` splits the message into subject and body, measures the subject length, checks
the blank line, and applies the project's own rules. It reads the commit through `git log`; the
rules are the same ones the commit hooks use.

## 4. Worked example

```bash
python -m clacoto.commit_.commit_scope
git add src/clacoto/project/project_db.py
python -m clacoto.commit_.commit_scope
python -m clacoto.commit_.commit_style 'HEAD'
```

If the scope report flags a staged module, add the `Documentation:` line to its module docstring
before committing. If the style report is clean, commit; a finding names the line and the rule.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| A staged module is flagged | Its docstring has no `Documentation:` line, or the line is not right after `Search:`. Add it; tests and `__init__.py` are exempt. |
| The scope report shows a huge area | Many files under one top-level package; stage only the files of this change, or split the commit. |
| `commit_style` says nothing | The ref does not exist or `git log` failed; check `--root` and the ref. |
| Style findings do not fail CI | The tool prints them and returns `0`; the commit hook is the gate. |
| The blame author is not the last editor | Blame attributes lines, not the last commit that touched the file; the area summary is a hint, not a proof. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e3b54e72
commit_scope  a459e284  unverified
commit_style  d397649f  unverified
-->
