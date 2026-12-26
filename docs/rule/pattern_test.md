# Test pattern — the one shape of a test file (`code_lint`, test profile)

> A test is not a tool: the catalog does not index it, so the tool naming, Search and CLI rules stand
> down. The test rules keep a test next to its module, named by what it catches, documented,
> asserting and isolated from the network and the real model.

Search: test file shape, test naming profile, test docstring rule, no live network in test, real model in test

The test profile is part of `src/clacoto/code_/code_lint.py`; `code_lint` routes a test file to it
automatically. The command, its options and its levels are on
[`docs/tool/code_lint.md`](../tool/code_lint.md).

## 1. What it is for

A test is read when it breaks and searched by the module it covers. Without one shape tests sprawl
under ad-hoc names, some never assert, some open a live socket or load a real model, and a failing
suite sends the reader to the wrong file. The profile gives every test one placement, one name and
one documented claim.

## 2. What counts as one

A file is a test when it is `*_test.py` or `test_*.py`, when it is pytest's `conftest.py`, or when
it lives under a `tests/` suite dir. The test rules then apply to it.

- A `tests_/e2e/` folder is harness code, not a suite dir: its part is `tests_`, not `tests`, and its
  files carry no `_test` suffix.
- `conftest.py` is glue: it gets the module docstring, network and model checks, and the order rule,
  but none of the shape, name, docstring or assert rules. A `@pytest.fixture` in a test file is glue
  too: it keeps its public name.
- A test is not a module tool (`pattern_tool.md`) and not a hook (`pattern_hook.md`); a file that
  tests a hook is still a test and gets this profile.

## 3. Where it lives

In both trees a test lives next to the module it tests: `note_page.py` and `note_page_test.py` stand
in the same folder. A `tests/` suite dir is for cross-cutting tests that do not belong to one module.
`conftest.py` sits beside the tests it serves, and a hook's test is `<stem>_test.py` next to the hook.

A qualified test name — `<module>_<extra>_test.py` beside an existing `<module>.py` — is an accepted
variant, reported only as `look`.

## 4. The shape

Complete sample — `note_page.py` and its next-door test `note_page_test.py`:

```python
"""The note page — a sample subject for the test pattern.

Search: sample note page, page text, note page sample
"""
def note_page_text(text: str) -> str:
    """Return the note text as written.

    Search: return note page text, note text unchanged, read the note
    """
    return text
```

```python
"""Checks for note_page: the text comes back as written."""

from note_page import note_page_text


def test_note_page_text_returns_the_note():
    """The note text is returned unchanged."""
    assert note_page_text('x') == 'x'


def _note_sample() -> str:
    """Privates sit below the tests, exactly as in a tool."""
    return 'x'
```

- The module docstring says what the file covers. No `Search:` line is asked of a test.
- Every `test_` function has a one-line docstring saying what it catches.
- A test asserts, uses `pytest.raises`, delegates to a local asserting helper, or documents itself
  `no-assert`. A `@pytest.fixture` is glue and keeps its public name.
- Public tests stand above private helpers and fixtures; `--fix` moves a helper below the last test.
- A real-model library at module top is a `stop` unless the file carries the
  `clacoto_real_encoder` opt-in marker; a lazy import inside a guard test is not a module-top import.
- A test does not decide by the clock: a comparison of a clock difference against a number is a
  `stop` (`test_clock`, T10). A watchdog that compares two clock points is not a clock difference.
- `--coverage` (T9) reports public functions of non-test modules that no test file references by
  name. It is a hint, never a check: a function may be covered indirectly, and a name search cannot
  see that. It exits 0 whatever it says.

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `public_after_private` | stop | lint | public tests stand above private helpers and fixtures; `--fix` moves the block | tests read from the top down: checks first, helpers last (`rule/code_layout.md` §1) |
| `main_not_last` | stop | lint | a `__main__` guard in a test file is the very last block | a guard above a helper raises `NameError` when the file runs (`rule/code_layout.md` §2) |
| `module_docstring` | stop | lint | the module docstring opens with a one-line summary of what the file covers | the reader learns what is covered without reading every test |
| `test_shape` | stop | lint | a test is `<module>_test.py` beside its module, or lives under `tests/` | the test of a module is found by its name, and a module without one is visible |
| `test_name` | stop | lint | a public test is named `test_<what>` in Latin letters and English words | Cyrillic breaks `-k`; the prefix shows which module broke (`rule/testing.md` §2.1) |
| `test_docstring` | stop | lint | every `test_` function has a one-line docstring saying what it catches | the docstring explains what exactly is caught (`rule/testing.md` §2.1) |
| `test_network` | look | lint | a network import at module top pairs with a stub or guard in the file | a live external call checks a foreign system, not us (`rule/testing_isolation.md` §2) |
| `test_model_import` | stop | lint | a real-model import at module top carries the `clacoto_real_encoder` marker | a real model load OOM-kills a worker and checks the model, not meaning (`rule/testing_model.md` §1) |
| `test_duplicate` | look | lint | one private helper body is not copied across three or more test files | the family `conftest.py` would hold the shared helper once (`rule/code_structure.md` §3) |
| `test_assert` | stop | lint | a test asserts, raises, delegates to a local asserting helper, or says `no-assert` | a test that checks nothing is green for any code |
| `test_clock` | stop | lint | a comparison of a clock difference against a number is not the answer | a slow or busy machine must not change what a test says (`rule/pattern_test.md` §5) |
| `cyrillic` | stop | lint | test names and identifiers use Latin letters and English words | Cyrillic test names break `pytest -k` and force a layout change (`rule/code_latin.md` §1) |

### 5.1 What to assert instead of time

A test must give the same answer on a quiet machine and on a loaded one. Ask what the test really
wants and assert that directly:

- **It does not wait** — assert that `sleep`/wait was not called, or that the recorded pauses are
  exactly the expected list.
- **It runs in parallel** — use a barrier that opens only when every part has arrived; the test
  cannot finish unless all parts are inside at once.
- **It does not block the caller** — return from the call while the event the worker needs is still
  unset, then set it and assert what was delivered.
- **It is cheap** — count the costly calls (files read, processes started, texts parsed) and assert
  their exact number and targets.
- **It gives up in time** — assert the limit passed to the call, or make the fake raise the timeout;
  do not measure elapsed time and assert `< N`.

A generous watchdog may stay when it is passed as a timeout to a call and nothing asserts elapsed
time. A fake clock is exact when the code consumes time itself: return fixed readings, record the
pauses, and let the test assert the resulting decisions rather than the machine's weather.

## 6. Exceptions

A test has no per-file `allow` marker: a finding over an untouched test is debt at `look`, and a
finding on changed code is `stop`. The documented exceptions are in the profile itself:

- `conftest.py` and `@pytest.fixture` are glue; the name, shape, docstring and assert rules do not
  judge them.
- A qualified test name is accepted with `look`, not `stop`.
- A real-model bench is allowed by the `clacoto_real_encoder` marker.
- A test that asserts elsewhere documents itself with `no-assert`.
- A deadline built from `time.monotonic()` and compared with another clock point is a watchdog, not
  a clock difference; a short timeout passed to a call and not measured by the test is not a finding.
- `--coverage` is a hint and never holds a landing.

## 7. Moving old ones

1. Move a new test beside its module or under `tests/`; an old misplaced test is debt at `look`.
2. Give the file its module docstring, rename public tests to `test_<what>`, and add the one-line
   docstring to every test that lacks one.
3. Run `code_lint --fix --dry` to see order moves, then `code_lint --fix` to apply them.
4. Add a stub or guard for a network import; add the `clacoto_real_encoder` marker only for an
   explicit model bench.
5. Run the test file and `cct code_.code_lint <file> --coverage`; the profile reports debt, not a wall,
   on untouched lines.

## 8. How tests are started

A test file is only half the pattern: the command that runs it is one launcher for every
repository — the interpreter and environment of a landing, the settings-only workers, memory and
distribution, the clean copy of the commit. The rule, the launcher and the one table of checks and
faults live in [deploy rules § 6](deploy.md#6-how-tests-are-started); this page does not repeat
them.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7e8a03f2
-->
