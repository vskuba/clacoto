# tests_lint — repository lints as tests

> A repository names its lints in `pyproject.toml`, and every test run carries them: a broken page
> fails the tests like a broken function.

Search: repository lint in the test run, declare lints in pyproject, docs lint fails the tests, lint as a pytest item

## 1. Purpose

A lint that nobody starts finds nothing. `tests_lint` makes each declared lint one more test, so the
full suite, a run of chosen files and the landing of a branch all run it.

## 2. Commands

Switch a lint on in the `pyproject.toml` of the repository:

```toml
[tool.clacoto.tests]
lints = ["docs"]
```

Run only the lints, or one of them:

```bash
python -m pytest pyproject.toml
python -m pytest pyproject.toml::docs
```

| Lint | Provided by | What must hold |
|---|---|---|
| `docs` | the core | `docs_lint` has 0 stops over the repository |
| `pattern` | the core | `pattern_lint` has 0 stops over the repository (live rules are not run) |

## 3. How it works

1. The shared isolation plugin adds `pyproject.toml` to the arguments of the run. A run that names
   a single test with `::` stays as it is.
2. The file is collected as one test per declared name.
3. The function behind a name comes through the `lints` key of the `clacoto.tests_seam` subscribers.
   It takes the repository root and returns the findings; an empty list passes.

The landing uses the same path. A change of documentation alone skips the suite and runs
`pyproject.toml`; a repository without lints skips the step as before.

## 4. Limits

- **A lint that cannot run fails.** No installed package provides the name, or the table cannot be
  read: the test is red, never green.
- **`-k` and `-m` filter the lints too**, as any other test.
- **Switch a lint on at zero findings.** It covers the whole repository, not the changed files.
- **Python 3.10 has no `tomllib`**, so a repository with the table fails there with that reason.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6e5bd6d8
tests_lint    fd496699  unverified
-->
