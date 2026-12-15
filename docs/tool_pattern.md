# Tool pattern: the one shape of a module tool (`code_lint`)

The canonical description of the shape every module tool carries in **both** trees — the layer's
`src/clacoto/**` and a project's `.clacoto/tools/**`. The naming grammar, the underscore policy and
the docstring style each keep their own page (`code_rules.md`, `naming_rules.md`,
`english_style.md`) — they describe a piece; this page assembles the whole and is what the
validator encodes. The validator is `src/clacoto/code_/code_lint.py`:

    cct code_.code_lint <file|dir> [--json] [--full] [--fix] [--profile layer|project]

It also runs by itself in two plug-in points: the edit checkpoint
(`claude_hook_gate_code_review`) and the `lint` line of `deploy_precheck`.

> **Not this kind of tool.** `docs/tool_rules.md` describes tools of a different kind — functions
> a DB registry calls from the scenario engine (async, returning a `dict`, errors as values).
> Their contract stays there, untouched; the module tools below are what `src/clacoto/**` and
> `.clacoto/tools/**` are actually written by, run through `cct` / `python -m`.

## The file

| Rule | Shape |
|------|-------|
| the name carries objects only, never an action | `task_bug.py` → `task_bug_create()`, not `task_bug_create.py` |
| a verb first is forbidden | `log_save.py` ❌ → `log.py` → `log_save()` (`code_rules.md` §1.1) |
| the name continues a word of a folder it lives under | `note_book/page_deep/page_flip.py` ✓ |
| package folders: a project's always `<name>_`; the layer's bare unless the bare name is a keyword or stdlib | `deploy_/`, `note_books_/`; `code_/`, `tests_/` (`naming_rules.md`) |
| a runnable module keeps its test next door | `note_take.py` + `note_take_test.py` — in both trees |

⚠ An old file whose name breaks the rule is **not** a wall: the validator advises about the debt
(`--full`) and stops only on a file the change makes new. The wrong name is renamed when someone
touches the name itself — which is what "rename it when you edit it" means for a name rule.

## The module

```python
"""Take notes into the book — notes of a work session, one file per day.

Search: take a note, note a session, note book append, work log line

CLI:

    cct note_book.note_take "called the vendor"
"""
import argparse
import sys


def note_take_note(text: str) -> str:
    """Take one note into today's page: why to call it, in the task's words.

    Search: take a note, add a note to the book
    """
    ...


def _today_page() -> Path:
    """Privates are named by meaning, sit below all publics, need no Search line."""


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(prog='note_take', description=__doc__)
    ap.add_argument('text', nargs='?', help='what to note')
    print(note_take_note(ap.parse_args(argv).text))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
```

* A public function's name starts with the file's namespace — the stem, its trailing `_` not
  part of it (`code_rules.md` §1.1). A helper that does not deserve to be found by search
  becomes **private** `_`; public means "someone will search for it".
* Privates live **below all publics**, the `__main__` guard is the very last line; order that
  drifted is repaired by `code_lint --fix`.
* The `Search:` line is required **twice**: in the module docstring and in every public function
  docstring, in both trees (the form — 3–8 English phrases, `english_style.md` §3). A misspelled
  marker (`Searh:`) is caught by `tool_catalog --typos`, not missed.
* A runnable module parses its arguments with `argparse` (or the layer's `ToolArgumentParser`),
  and `_main(argv) -> int` returns the exit code — `--help` says what the flags do.
* Names, comments and docstrings are Latin letters and English words (`code_rules.md` §1.2);
  `code_lint` reports Cyrillic the way the old `code_cyrillic` lane did.

## What the validator reports

| kind | means |
|------|-------|
| `module_docstring` | no summary line telling what the module is about |
| `search_line` | no `Search:` line — in the module docstring or a public function (a misspelled marker reports here too) |
| `cyrillic` | Cyrillic letters where English belongs (§1.2) |
| `folder_word` | the file name continues no word of any folder above it |
| `function_prefix` | a public function does not start with the file's namespace |
| `function_grammar` | an action stands before an object inside a name |
| `file_action` | an action verb in the file name — rename while it is new |
| `package_dir` | a package folder breaks the underscore policy (`naming_rules.md`) |
| `test_file` | a runnable tool without its next-door `_test.py` |
| `cli_help` | a runnable module without the argument-parsing contract |
| `public_after_private`, `main_not_last` | the two order rules — always stop, `--fix` moves the block |

## Stop and look

A rule over code your change touched (against `HEAD`, or a `--base` ref) **stops**: exit code 1.
The same rule over code you did not touch **looks**: it rides along silently and is listed only
with `--full` — an old tree is debt, not a wall, and a task of one file must not turn into a task
of the whole repository. The order rules and the `__main__` rule keep the old always-stop
behaviour: `code_def_order.py` stayed as a deprecated alias of this module for exactly that
history.

## Where the pieces live

| page | piece |
|------|-------|
| `code_rules.md` | the grammar and the order — **why** the shape is this (§1, §3, §7) |
| `naming_rules.md` | the trailing underscore in package names, both directions |
| `english_style.md` §3 | the `Search:` line form and its typo catching |
| `project_tools.md` §3 | the same contract seen from the project side |
| `tool_rules.md` | the other tool kind: DB registry, scenario engine |
