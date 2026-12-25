# Code Python — code that loads on the oldest promised Python

> The tests run on the newest Python, but the repository promises an older one in
> `requires-python`. This lint finds, statically, the code that loads on the new
> Python and dies on the oldest promised Python.

Search: oldest promised python, annotation evaluated at import, f-string own quote, requires-python lint

## 1. Purpose

A repository that promises Python 3.10 must load on Python 3.10. Two Python
changes make a break silent when the tests run on 3.14:

* Before Python 3.14 an annotation is evaluated when the function is defined,
  so `def show(payload) -> Widget:` with `Widget` imported only inside the body
  dies with `NameError` at import on 3.10-3.13 and passes on 3.14, where
  annotations are lazy.
* Before Python 3.12 an f-string expression cannot reuse the f-string's own
  quote, cannot contain a backslash, and a single-quoted f-string cannot span
  lines. PEP 701 removed all three limits, so on 3.12+ the same text is fine.

The lint is a test-run lint, named `python`, beside `docs`. Switch it on in
`pyproject.toml`:

```toml
[tool.clacoto.tests]
lints = ["docs", "python"]
```

The core provides it through the `lints` key of its `clacoto.tests_seam`
subscription, as `docs` is provided.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_python .            # a repository root
PYTHONPATH=src:. python3 -m clacoto.code_.code_python . ; echo $?  # exit 1 — findings
python -m pytest pyproject.toml::python                            # only the lint as a test
```

Inside a project the layer lives under `.clacoto/core`, so point `PYTHONPATH`
there. A finding is one line, `path:line  what: how to fix`.

## 3. How it works

The scan is static and reads the oldest promised Python from `requires-python`
in `pyproject.toml`. A repository with no `requires-python` gets one finding
that says so, never a silent pass. Only tracked `*.py` files (`git ls-files`)
are scanned, so no folder is skipped silently.

* **Annotations.** On an oldest Python below 3.14, every function or method
  annotation (arguments, `*args`, `**kwargs`, return) and every class or
  module variable annotation is checked: a name not bound at module level, in
  the enclosing class or in an enclosing function, and not quoted, is a
  finding. A name bound only under `if TYPE_CHECKING:` does not count — that
  branch never runs at import. `from __future__ import annotations` defers
  every annotation, so the scan stays silent for such a module.
* **F-strings.** On an oldest Python below 3.12, `tokenize` reads the
  expression parts of f-strings (`FSTRING_START` / `FSTRING_MIDDLE` /
  `FSTRING_END`, Python 3.12+): an expression reusing the f-string's own quote,
  containing a backslash, or containing a line break in a single-quoted
  f-string is a finding. A nested f-string with the other quote and a
  triple-quoted f-string with a line break are not findings. On a running
  Python without those tokens, `ast.parse` itself raises, and that error is
  the finding.

No second interpreter is started, and no other module is touched.

## 4. Known problems

- **Binding order is not tracked.** A name bound anywhere at module level
  counts, even after the def that uses it. A conditional import counts too —
  the scan knows the name is bound when the branch runs, not whether the
  branch runs. The price is a rare missed finding, not a false alarm.
- **Only tracked files count.** An untracked file is not scanned until it is
  added; the lint covers the repository as committed.
- **`requires-python` is read for its lower bound** (`>=`, `>`, `==`, `~=`,
  `===`). A promise with only an upper bound gets one finding, as does a
  missing one.
- **The f-string scan needs a 3.12+ running Python** for the tokenize path;
  on an older running Python every pre-3.12 f-string already fails the parse,
  and the parse error stands for the finding.
- **A file that does not parse is reported once**, as a syntax error on the
  running Python, and its other scans do not run.
- **Local variable annotations are not checked**: Python does not evaluate
  them, so an unbound name there is harmless.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d89a0c16
code_python   fb89f489  unverified
-->
