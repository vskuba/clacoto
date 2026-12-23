# Code Deps Tests — select the tests a change touches

> Builds the module-level reverse dependency graph and walks it from the changed files to
> the test files. It returns the list; it does not run the tests.

Search: select tests affected by a change, run only affected tests, test selection by dependency graph, full run triggers

## 1. What it is for

The namespace graph of `code_deps` answers "who reads whom" per package; a test run needs
the finer grain of one module per file. This tool turns the graph around, walks the reverse
edges from the changed files, and selects the tests of every changed module plus the tests
of every module that depends on a changed one, transitively. A module's tests are its
next-door `<module>_test.py` and every test file that reaches it through the graph.

Changed data files (a lexicon, a `.txt`, a `.json` a module reads) seed the modules whose
string constants name them, and through them their dependents. Docstring prose is not a
reference.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps_tests . --base master
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps_tests . --base master --explain
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps_tests . --json
```

`--base REF` is the git ref the change stands against (`base...HEAD` plus the working
tree); `--explain` prints the dependency chain behind each selected test; `--json` is the
machine answer. The exit code is 0; the decision is in the printed list.

## 3. How it works

The changed files come from `git diff --name-only <base>...HEAD` plus the working tree
(unstaged, staged, untracked); an explicit `changed=` list can be passed instead for a
measurement over historical commits. A **full run** is forced, with the reason printed,
when the change touches what the whole suite stands on:

- any `conftest.py`, directly or through a chain of real imports — its fixtures load for
  every test; a soft string reference (a cache-reset name) is not an import;
- pytest config or dependencies: `pyproject.toml`, `pytest.ini`, `setup.cfg`, `tox.ini`,
  `requirements*`, `uv.lock`;
- the test isolation plugin `tests_/tests_isolation.py`;
- `sitecustomize.py`, `setup.py`;
- a hub module whose transitive reverse-dependents exceed 40% of all modules. A purely
  additive hub edit (a new constant or function, no existing definition touched) selects
  the hub's own tests, its direct importers and the tests naming the added symbols;
- a changed file that maps to no module and is not prose (`.md`, `.rst`) — an unmapped
  change is not proven safe.

Machine-local artifacts are dropped before any trigger sees them: untracked files under
the agent and memory folders, cache directories, `.pickle` files and the local profile
files `.env`, `.clacoto/.env`, `.clacoto/dsh.json`. Git decides: the same path committed
stays a real change and is judged as any other data file.

## 4. Known problems

- **Nothing here runs the tests.** The runners are `deploy_integrate` (its test step is
  fast by default for a single branch; a bare sandbox run opts in with `--fast`,
  `CLACOTO_TESTS_FAST=1`, or `tests.fast`) and the test-sandbox plan.
- **A modified or removed hub definition stays a full run**, as does a change to a hub
  that a conftest imports. Only a purely additive hub edit is narrowed.
- **A soft string reference is not an import** and forces nothing — do not rely on it to
  select a conftest-dependent test.
- **An unmapped non-prose file forces the whole suite**; a new file type without a module
  address cannot be proven safe.
- In the layer checkout the command is
  `PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps_tests`; bare
  `cct code_deps_tests` is not a module name.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8c71f599
code_deps_tests a8412d55
-->
