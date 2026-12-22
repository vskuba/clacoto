# Commit scope — what changed, who touched it, and whether the docs moved

> `commit_scope` groups a working tree by area and last author, and flags staged modules whose
> name is absent from the staged Markdown diff. `commit_style` checks the subject shape of commit
> messages. Use `commit_scope` before staging, `commit_style` before committing.

Search: what changed in this tree and who touched it, staged modules missing from staged docs, commit message subject style check

## 1. What it is for

| Module | Job |
|--------|-----|
| `commit_scope` | report changes by area and last touch; list staged modules whose name is absent from staged Markdown |
| `commit_style` | lint commit subjects: `<module>: <what and why>`, module existence, stop words and short bodies |

The order is: `commit_scope` to choose the commit boundary, stage it, `commit_style` to check the
message, then commit.

## 2. Commands

```bash
python -m clacoto.commit_.commit_scope [--root DIR]
python -m clacoto.commit_.commit_style <ref> [-n 1] [--root DIR]
```

- `commit_scope` prints the changed files grouped by area, with the last author and the staged
  modules whose names do not appear in the staged Markdown diff. It writes nothing.
- `commit_style` takes a ref (`HEAD`, a sha, or `A..B`) and `-n` for how many recent commits to
  lint (default `1`). It prints the findings and the count.
- Both accept `--root`; both return `0` unless an error occurs. A style finding is printed, not an
  exit code.

## 3. How it works

`commit_scope_changes` reads `git status`, folds each path to its first path part as the area, and
records the last touch from `git log -1 --format='%an: %s' -- <file>` per file. `commit_scope_guard`
takes staged `.py` files under `.clacoto/`, `project_ai/`, or `src/` (except `.clacoto` artifacts)
and reports each file stem that does not appear anywhere in the staged `.md` diff; it does not
check a `Documentation:` line and does not exempt tests or `__init__.py`.

`commit_style_lint` reads `git log -n --format='%h %s'` (subject only), checks
`<module>: <what and why>`, the module name against tracked file stems and parent directory names,
and a body that is not a stop word and is at least 12 characters. It does not read the commit
body, check a blank line, or measure subject length; it is not the commit hook.

## 4. Worked example

```bash
python -m clacoto.commit_.commit_scope
git add src/clacoto/project/project_db.py
python -m clacoto.commit_.commit_scope
python -m clacoto.commit_.commit_style 'HEAD'
```

If the scope report flags a staged module, add its name to a staged Markdown file before
committing. If the style report is clean, commit; a finding names the commit sha and the reason.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| A staged module is flagged | Its file stem does not appear in the staged `.md` diff. Add the module name to a staged Markdown file; there is no `Documentation:` check, and tests and `__init__.py` are not exempt. |
| The scope report shows a huge area | Many files share the first path part; the area is only that first part. Use the file list to choose what to stage. |
| `commit_style` says nothing | An invalid ref or a failed `git log` is an error: the tool prints git's text and exits `1`; check `--root` and the ref. |
| Style findings do not fail CI | The tool prints them and returns `0`; no hook in this repository calls it. |
| The last-touch author is not the last editor | The field is per file, from the last commit that touched it; the area summary is a hint, not a proof. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ca230e25
commit_scope  a459e284
commit_style  3921666b
-->
