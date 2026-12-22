# Tool pattern: the one shape of a module tool (`code_lint`)

The canonical description of the shape every module tool carries in **both** trees — the layer's
`src/clacoto/**` and a project's `.clacoto/tools/**`. The naming grammar, the underscore policy and
the docstring style each keep their own page (`rule/code.md`, `rule/naming.md`,
`rule/english_style.md`) — they describe a piece; this page assembles the whole and is what the
validator encodes. The validator is `src/clacoto/code_/code_lint.py`:

    cct code_.code_lint <file|dir> [--json] [--full] [--fix] [--profile layer|project]
    cct code_.code_lint <dir> --coverage      # public functions no test names — a hint, never a gate

It also runs by itself in two plug-in points: the edit checkpoint
(`claude_hook_gate_code_review`) and the `lint` line of `deploy_precheck`. Both pick up the
test profile automatically — a `*_test.py` in the batch is judged by the test rules below.

> **Not this kind of tool.** `docs/rule/llm_tool.md` describes tools of a different kind — functions
> a DB registry calls from the scenario engine (async, returning a `dict`, errors as values).
> Their contract stays there, untouched; the module tools below are what `src/clacoto/**` and
> `.clacoto/tools/**` are actually written by, run through `cct` / `python -m`.
>
> **And not a hook.** Under `hooks/**` a module the wiring registers (or that carries a `HOOK`
> card) answers an event, not a command line — its own shape and its own profile:
> `docs/rule/pattern_hook.md`. Every other module under `hooks/**` — a shared shim, a helper, the
> plumbing — is an ordinary tool and owes the shape below.

## The file

| Rule | Shape |
|------|-------|
| the name carries objects only, never an action | `task_bug.py` → `task_bug_create()`, not `task_bug_create.py` |
| a verb first is forbidden | `log_save.py` ❌ → `log.py` → `log_save()` (`rule/code.md` §1.1) |
| the name continues a word of a folder it lives under | `note_book/page_deep/page_flip.py` ✓ |
| package folders: a project's always `<name>_`; the layer's bare unless the bare name is a keyword or stdlib | `deploy_/`, `note_books_/`; `code_/`, `tests_/` (`rule/naming.md`) |
| a runnable module keeps its test next door | `note_take.py` + `note_take_test.py` — in both trees |

⚠ An old file whose name breaks the rule is **not** a wall: the validator advises about the debt
(`--full`) and stops only on a file the change makes new. The wrong name is renamed when someone
touches the name itself — which is what "rename it when you edit it" means for a name rule.

## The module

```python
"""Take notes into the book — notes of a work session, one file per day.

Search: take a note, note a session, note book append, work log line
Documentation: note_book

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
  part of it (`rule/code.md` §1.1). A helper that does not deserve to be found by search
  becomes **private** `_`; public means "someone will search for it".
* Privates live **below all publics**, the `__main__` guard is the very last line; order that
  drifted is repaired by `code_lint --fix`.
* The `Search:` line is required **twice**: in the module docstring and in every public function
  docstring, in both trees (the form — 3–8 English phrases, `rule/english_style.md` §3). A misspelled
  marker (`Searh:`) is caught by `tool_catalog --typos`, not missed.
* The `Documentation:` line is required **once**, in the module docstring, right after `Search:`:
  the name of the page in `docs/tool/` that explains the tool, without folder and extension.
  Several tools may name one page. A missing line, a page that does not exist and a page no tool
  names are all errors — `rule/pattern_docs_tie.md`.
* A runnable module parses its arguments with `argparse` (or the layer's `ToolArgumentParser`),
  and `_main(argv) -> int` returns the exit code — `--help` says what the flags do.
* Names, comments and docstrings are Latin letters and English words (`rule/code.md` §1.2);
  `code_lint` reports Cyrillic the way the old `code_cyrillic` lane did.

## The test file

A test is not a tool: the catalog does not index it, so the naming/Search/CLI rules above stand
down. A file is a test when it is `*_test.py` or `test_*.py`, when it is pytest's `conftest.py`,
or when it lives under a `tests/` suite dir. (`clacoto_tools/tests_/e2e/` is harness code, not a
suite dir — its part is `tests_`, and its files carry no `_test` suffix; the test rules skip it.)

| Rule | Shape |
|------|-------|
| **T1** the file is `<module>_test.py` **beside the module it tests**, or in a `tests/` suite dir for cross-cutting tests | `note_take.py` + `note_take_test.py`; `tests/layer_root_test.py` |
| **T2** a public test is named `test_<what>`, in Latin letters and English words; a `@pytest.fixture` is glue and keeps its public name | `test_note_take_returns_the_note`; a helper that is not a test becomes private `_` |
| **T3** the module docstring says what is covered (no `Search:` line is asked of a test) | `"""Checks for note_take: the note comes back as written."""` |
| **T4** every `test_` function has a one-line docstring saying what it catches | `"""The note text is returned unchanged."""` |
| **T5** a network import pairs with a stub/guard in the file (advisory) | `import requests` + `monkeypatch`/`http_mock_guard` (`rule/testing.md` §5.1) |
| **T7** one helper body copied across ≥3 test files → a shared fixture (advisory) | `_rows` in three files → the family `conftest.py` |
| **T8** a test asserts, uses `pytest.raises`, delegates to a local asserting helper, or documents itself `no-assert` | `assert …`, `with pytest.raises(…):`, `_refused(…)`, or `"""A no-assert test: …"""` |
| **order** public tests above, private helpers/fixtures below — the same rule as code | `--fix` moves a helper below the last test |

```python
"""Checks for note_take: the note comes back as written."""


def test_note_take_returns_the_note():
    """The note text is returned unchanged."""
    assert note_take_note('x') == 'x'


def _note_fixture() -> str:
    """Privates sit below the tests, exactly as in a tool."""
    return 'x'
```

* The docstring is in **English**, like every identifier and comment (`rule/code.md` §1.2,
  `rule/testing.md` §2) — the old "docstring in Russian" line was stale; the measured tree is
  98.7% English.
* **T9** (`--coverage`) reports public functions of non-test modules that no test file references
  by name. It is a **hint, never a gate**: a function may be covered indirectly, and a name search
  cannot see that. It exits 0 whatever it says.
* `conftest.py` is glue: it gets the module-docstring and network checks and the order rule, but
  no shape/name/docstring/assert rule — it holds fixtures, not `test_` functions. A
  `@pytest.fixture` inside a test file is glue too: T2 leaves its public name alone.

## What the validator reports

| kind | means |
|------|-------|
| `module_docstring` | no summary line telling what the module is about |
| `search_line` | no `Search:` line — in the module docstring or a public function (a misspelled marker reports here too) |
| `documentation_line` | no `Documentation:` line in the module docstring, or the page it names does not exist (not built yet) |
| `cyrillic` | Cyrillic letters where English belongs (§1.2) |
| `folder_word` | the file name continues no word of any folder above it |
| `function_prefix` | a public function does not start with the file's namespace |
| `function_grammar` | an action stands before an object inside a name |
| `file_action` | an action verb in the file name — rename while it is new |
| `package_dir` | a package folder breaks the underscore policy (`rule/naming.md`) |
| `test_file` | a runnable tool without its next-door `_test.py` |
| `cli_help` | a runnable module without the argument-parsing contract |
| `test_shape`, `test_name`, `test_docstring`, `test_assert` | the test profile T1/T2/T4/T8 over a `*_test.py` |
| `test_network`, `test_duplicate` | the test profile T5/T7 — advisory only |
| `public_after_private`, `main_not_last` | the two order rules — always stop in a tool, `--fix` moves the block; in a test the debt is look |

## Stop and look

A rule over code your change touched (against `HEAD`, or a `--base` ref) **stops**: exit code 1.
The same rule over code you did not touch **looks**: it rides along silently and is listed only
with `--full` — an old tree is debt, not a wall, and a task of one file must not turn into a task
of the whole repository. The order rules and the `__main__` rule keep the old always-stop
behaviour in **tool** files: the checker was once its own module, `code_def_order.py`, and the
order rules stop there because that is where they always stopped (the deprecated address was
removed on 19.12 — `code_.code_lint` is the only one). In a **test** file the order rule reads the same but its debt is `look` —
321 files grew helpers-first, and `--fix` moves them when someone touches the file. The test
profile's T1/T2/T3/T4/T8 stop for new/changed code; T5/T7 are advisory; T9 never gates.

**The severity switch.** A rule can be promoted from "debt in an old file" to a wall everywhere:
the registry `CODE_LINT_STOP_ALWAYS` in `code_lint.py` names the kinds that **stop in every file**,
touched or not. It names `search_line` (since 18.12, when the five repos paid that debt): a missing
`Search:` line makes a tool unfindable, so every missing line stops the deploy, in a touched file or
not. Another rule joins the set the same way, one word, once its debt is paid.

**The debt ratchet.** Paying debt down is optional; adding it is not. The `debt` line of
`deploy_precheck` counts every rule's `--full` findings over the whole tree under check and
compares them with the counts on the base (`origin/master`): a rule whose count **grew** stops the
deploy, naming the rule, the before → after counts and the new offenders; a rule that shrank or
held passes. The base counts are cached by tree hash (`~/.cache/clacoto/lint_debt/`), so the slow
half — linting the base revision — runs only when the base moves. Each run also records its
per-rule counts as a `lint.debt` journal event, which the stats report reads: the Clacoto section's
"Lint debt" table shows rule × repo, the latest count and its change against the previous interval.
The ratchet is the backstop for growth the changed-file `lint` line cannot see (an untracked new
file, a hole in the changedness reasoning) and the trail that makes the whole-repo debt visible.

## Where the pieces live

| page | piece |
|------|-------|
| `rule/code.md` | the grammar and the order — **why** the shape is this (§1, §3, §7) |
| `rule/naming.md` | the trailing underscore in package names, both directions |
| `rule/english_style.md` §3 | the `Search:` line form and its typo catching |
| `guide/project_tools.md` §3 | the same contract seen from the project side |
| `rule/llm_tool.md` | the other tool kind: DB registry, scenario engine |
| `rule/pattern_hook.md` | the other module kind: a Claude Code hook under `hooks/**` — the `<stem>(event)` function and the `HOOK` card |
