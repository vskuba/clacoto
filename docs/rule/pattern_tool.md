# Tool pattern — the one shape of a module tool (`code_lint`)

> Every module tool in the layer and in a project has the same name grammar, order, docstrings and
> command-line contract. One shape lets a reader find the tool, lets the validator judge it, and keeps
> one mistake from being copied into every new file.

Search: module tool shape, tool file name rules, public function prefix, runnable module cli, private function order

The naming grammar, the underscore policy, the docstring shape and the English style keep their own pages
(`rule/code.md`, `rule/naming.md`, `rule/code_docstring.md`, `rule/english_style.md`) — they describe a piece; this page
assembles the whole and is what the validator encodes. The validator is
`src/clacoto/code_/code_lint.py`; its command and options are on
[`docs/tool/code_lint.md`](../tool/code_lint.md).

## 1. What it is for

Without one shape every tool spells its name, argument parser, order and docstring differently.
The reader cannot guess what a module does from its name, the search cannot find it, and the
validator cannot judge it. The pattern gives every tool one name, one order and one contract for
its command line.

## 2. What counts as one

A module tool is a public Python module in `src/clacoto/**` or in a project's
`.clacoto/tools/**`, run through `cct` or `python -m`. The tool rules cover its file name, its
public functions, its module and function docstrings, its argument parser and its next-door test.

Three neighbours are not this kind:

- **Not an LLM tool.** `docs/rule/llm_tool.md` describes functions a DB registry calls from the
  scenario engine (async, returning a `dict`, errors as values). Their contract stays there.
- **Not a hook.** A module under `hooks/**` that the wiring registers, or that carries a module-level
  `HOOK` card, answers an event rather than a command line — `docs/rule/pattern_hook.md`. Every other
  module under `hooks/**` (a shared shim, a helper) is an ordinary tool and owes this shape.
- **Not a test.** A `*_test.py`, `test_*.py`, `conftest.py` or a file under a `tests/` suite dir is
  judged by the test profile — `docs/rule/pattern_test.md`.

## 3. Where it lives

Both trees follow the same rules: the layer's `src/clacoto/**` and a project's `.clacoto/tools/**`.
The layer's package folders may drop the trailing underscore when the bare name is free; a project's
package folders always keep it (`rule/naming.md`). A runnable module keeps its test next door: a
`note_take.py` goes with `note_take_test.py` in both trees.

| Rule | Shape |
|------|-------|
| the name carries objects only, never an action | `task_bug.py` → `task_bug_create()`, not `task_bug_create.py` |
| a verb first is forbidden | `log_save.py` ❌ → `log.py` → `log_save()` ✅ (`rule/code.md` §2.1) |
| the name continues a word of a folder it lives under | `note_book/page_deep/page_flip.py` ✓ |
| package folders: a project's always `<name>_`; the layer's bare unless the bare name is a keyword or stdlib | `deploy_/`, `note_books_/`; `code_/`, `tests_/` (`rule/naming.md`) |
| a runnable module keeps its test next door | `note_take.py` + `note_take_test.py` — in both trees |

Where the pieces live:

| page | piece |
|------|-------|
| `rule/code.md` | the name grammar, with its reasons (§2) |
| `rule/code_layout.md` | the order of definitions and the `__main__` hook (§1–§2) |
| `rule/code_docstring.md` | the docstring shape and its lines (§1) |
| `rule/naming.md` | the trailing underscore in package names, both directions |
| `rule/english_style.md` | the `Search:` line form and its typo catching |
| `guide/project_tools.md` | the same contract seen from the project side |
| `rule/llm_tool.md` | the other tool kind: DB registry, scenario engine |
| `rule/pattern_hook.md` | the other module kind: a Claude Code hook under `hooks/**` |
| `rule/pattern_test.md` | the test profile automatically applied to test files |
| `tool/code_lint.md` | the command, its profiles, levels and debt ratchet |

⚠ An old file whose name breaks the rule is **not** a wall: the validator advises about the debt
with `--full` and stops only on a file the change makes new. The wrong name is renamed when someone
touches the name itself.

## 4. The shape

Complete sample — the module `note_take.py` and its next-door test `note_take_test.py`:

<!-- pattern_lint: allow command — the sample module is invented and not in the catalog -->

```python
"""Take notes into the book — notes of a work session, one file per day.

Search: take a note, note a session, note book append, work log line
Documentation: note_book

CLI:

    cct note_book.note_take "called the vendor"
"""
import argparse
import sys
from pathlib import Path


def note_take_note(text: str) -> str:
    """Take one note into today's page: why to call it, in the task's words.

    Search: take a note, add a note to the book, append a work log line
    """
    return text


def _today_page() -> Path:
    """Privates are named by meaning, sit below all publics, need no Search line."""
    return Path('today.md')


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(prog='note_take', description=__doc__)
    ap.add_argument('text', nargs='?', help='what to note')
    print(note_take_note(ap.parse_args(argv).text))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
```

```python
"""Checks for note_take: the note comes back as written."""

from note_take import note_take_note


def test_note_take_returns_the_note():
    """The note text is returned unchanged."""
    assert note_take_note('x') == 'x'
```

- A public function starts with the file's namespace — the stem, its trailing `_` not part of it
  (`rule/code.md` §2.2). A helper nobody searches for becomes private `_`.
- Privates live below all publics; the `__main__` guard is the very last line. Drifted order is
  repaired by `code_lint --fix`.
- The `Search:` line is required in the module docstring and in every public function, in both
  trees (3–8 English phrases, `rule/english_style.md`). A misspelled marker is reported by
  `code_lint` as `search_line`.
- The `Documentation:` line is required once, in the module docstring right after `Search:`: the
  page name in `docs/tool/` without folder and extension. The tie and its check are on
  [`pattern_docs.md`](pattern_docs.md) and [`pattern_docs_tie.md`](pattern_docs_tie.md).
- A runnable module parses arguments with `argparse` or the layer's `ToolArgumentParser`, and
  `_main(argv) -> int` returns the exit code; `--help` says what the flags do.
- Names, comments and docstrings are Latin letters and English words (`rule/code_latin.md` §1).

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `public_after_private` | stop | lint | every private definition is below the last public one; `--fix` moves the block | the file is opened to learn what the module can do, not how it does it (`rule/code_layout.md` §1) |
| `main_not_last` | stop | lint | the `__main__` guard is the very last block; `--fix` puts it there | a guard above a private definition raises `NameError` when the module runs (`rule/code_layout.md` §2) |
| `module_docstring` | stop | lint | the module docstring opens with a one-line summary | the first line is what `cct find` catches and `cct list` shows (`guide/project_tools.md`) |
| `search_line` | stop | lint | a `Search:` line sits in the module docstring and in every public function | a missing line makes a tool unfindable |
| `cyrillic` | stop | lint | names, keys and identifiers use Latin letters and English words | Cyrillic names need a layout change to type or select (`rule/code_latin.md` §1) |
| `folder_word` | stop | lint | the file name continues a word of a folder above it | the folder chain is part of the name's namespace (`rule/code_folders.md` §1) |
| `function_prefix` | stop | lint | every public function starts with the file's namespace | the name says which file it lives in, and two packages never collide |
| `function_grammar` | stop | lint | objects come first and the action last | a verb before an object breaks the namespace and scatters neighbors (`rule/code.md` §2.1) |
| `file_action` | stop | lint | a file name carries objects; the action lives in its functions | the file names the subject and its functions add their actions (`rule/code.md` §2.1) |
| `package_dir` | stop | lint | a package folder follows the trailing-underscore policy | a bare name can shadow a stdlib or installed library (`rule/naming.md`) |
| `test_file` | stop | lint | a runnable tool keeps `<stem>_test.py` next to it | a missing test is seen in the folder listing |
| `cli_help` | stop | lint | a runnable module parses arguments with argparse or `ToolArgumentParser`, and `--help` explains the flags | an agent learns the arguments from `--help` instead of reading the source |
| `env_registry` | stop | lint | an env read names a variable declared in `config_.config_env` or the extension registry | one registry feeds the files, the lint and the generated page, so they cannot drift (`rule/env_config.md` §6) |
| `alias_use` | stop | lint | code names the live name, not a registered deprecated alias; a past `remove_after` is a wall | the registry records old names so removal is planned; a call keeps the alias alive (`reference/alias_registry.md`) |
| `alias_registration` | stop | lint | an alias site in the layer has a registry row; a `constant_reuse` row is always `look` | a name kept for old callers is removed only if someone can see it exists |

## 6. Exceptions

`code_lint` has no per-file `allow` marker: an untouched file's finding is debt at `look`, and a
changed definition's finding is `stop`. The `pattern_lint: allow` marker belongs to the documentation
linter's page check (`pattern_docs.md` §6).

A kind's exception is its profile: a test file is routed to the test profile, a wired or card-carrying
hook to the hook profile, and `cli_help` stands down for a hook because a hook has no flags.

## 7. Moving old ones

1. Run the validator over the folder and read the `stop` findings; `--full` lists the untouched debt.
2. Fix the name or the docstring only when the change touches it; an old wrong name is advised, not
   demanded. The changed file's new definition stops.
3. Run `code_lint --fix --dry` to see the order moves, then `code_lint --fix` to apply them.
4. Add the next-door test and the missing `Documentation:` line when the tool is new or its page is
   being written.
5. Run the validator again and the tool's test; a clean run has no `stop` findings.

History is in git: an old module path or a removed rule is not repeated on the page.
