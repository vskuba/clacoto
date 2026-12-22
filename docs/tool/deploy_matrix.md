# Deploy Matrix — the land tests the whole dependency range

> A repository whose dependency is released separately can make its land test the whole range it
> declares instead of the one copy its interpreter happens to carry. The machinery is generic: no
> distribution name lives in the code, everything comes from the repository profile and its own
> `pyproject.toml`.

Search: test against the oldest allowed dependency version, dependency floor newest two venvs, check consumers of a tools-side land,
downstream repository checks before landing, public CI matrix for a dependency range,
matrix venv garbage collect, check consumers of a tools-side land

    cct deploy_.deploy_matrix <repo> [--full|--fast] [--worktree-root <base>] [--gc] [--json]

## 1. Purpose and commands

What the matrix checks: the repository against the versions of its neighbours it promises to
work with — the floor and the newest, each in its own venv.
```bash
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_matrix .              # the matrix for this repo
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_matrix --fast .       # the fast cell only
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_matrix --json .       # machine-readable result
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_matrix --gc .         # clear the matrix's venvs
```
## 2. Forward direction — the tested repo is the consumer

The profile lists dependencies under `matrix_deps` and optionally gives each one a source under
`matrix_source`:

```json
{
  "test": "PYTHONPATH=src:. {python} -m pytest -q -p no:cacheprovider -n 8",
  "matrix_deps": ["<dist-name>"],
  "matrix_source": {"<dist-name>": "$DEP_SOURCE or /path/to/checkout or https://git.example/dep.git"}
}
```

For every listed dependency the land test step reads the range from the repo's
`pyproject.toml` (`<dist>>=X.Y,<X+1` — the floor is the lower bound, the upper bound bounds the
newest), then builds **two** clean land-owned venvs and runs the repo's suite in both:

* `floor` — the dependency at the declared range's FLOOR, matched to the source tag of the same
  version;
* `newest` — the highest source tag/version the declared range allows (tags outside the upper
  bound are ignored).

`matrix_source` may be a local checkout path, an environment reference (`$VAR`, `${VAR}`,
`env:VAR`, or the bare name of a set variable), or a git URL (cloned into the cache). When a
dependency has no explicit source, the variable
`CLACOTO_MATRIX_SOURCE_<NORMALIZED_DIST>` or a direct `@ git+...` requirement URL is tried. The
source is read through its git tags, so the same checkout works in local runs and public CI.
The two venvs are cached under
`<worktree-parent>/<repo>-land/matrix/deps/<base-sha>/<lock-hash>/<dist>/<version>/venv` —
the dependency version, the tested tree's base-branch sha (or base dependency sha) and its lock hash (`nolock` without a lock)
key the cache, so a rerun reuses the pair while a moved tree, lock or version gets a fresh one.
Each venv carries the chosen dependency snapshot before the tested repo and the fallback
interpreter's site-packages; the dependency's version is also visible through
`importlib.metadata`.

The suite runs with the land's fast selection by default and the full suite with `--full` (a
batch always uses the full suite). The test row's detail logs one line per dependency:

```
dep <name> floor <v> · newest <v>
```

The first red end stops the land with that end and version named (`dep <name> floor <v> failed`
or `dep <name> newest <v> failed`), its whole output saved as the step log like any check, and
the default branch left untouched.

## 3. Reverse direction — a tools-side land checks its consumers

The profile of the candidate repository lists downstream checkouts and their suites:

```json
{
  "downstream": [
    {"repo": "$CORE_CHECKOUT or /path/to/core", "suite": "PYTHONPATH=src:. {python} -m pytest -q"}
  ]
}
```

`repo` resolves the same way as a matrix source path (path, env reference, or env variable
name). `suite` is a shell string or argv list; when omitted it falls back to the downstream
checkout's own `.clacoto/dsh.json` `test` command. For each entry the loop snapshots the
candidate at the integrated HEAD and runs the downstream suite in a clean land-owned venv with
the downstream checkout's code on the path (the candidate snapshot is the candidate build being
checked). The same venv cache is used:
`<worktree-parent>/<repo>-land/matrix/downstream/<base-sha>/<lock-hash>/<downstream>-<downstream-sha>/<candidate-version>/venv`
— the venv is keyed by the base sha (outside land: the repo's own HEAD), while the candidate
ref keys only the snapshot. The first red downstream stops the land as its own `downstream`
step, naming the downstream checkout and saving its log; no `downstream` key skips the step
with a note. A `downstream` entry whose repo cannot be resolved, or that ends up with no suite
command anywhere, fails the step: a silently skipped downstream would report a green matrix
that never ran.

## 4. Outside land

The same matrix is a public CI entry point: `cct deploy_.deploy_matrix <repo>`, the command line
at the head of the page. It snapshots the repo's current HEAD, runs the same floor/newest
dependency suites and every declared downstream suite, prints the same detail lines and returns
non-zero on the first red end. It writes no git ref and pushes nothing.

## 5. Known problems

* Each cell is a clean venv build, so the matrix is the slowest check in the landing. The
  cells are not outside the fast lane: in a fast land each of them runs the same selected
  tests the plain test step would, and a docs-only landing with no declared lints skips the
  whole step (§ 2).
* A consumer that declares `clacoto>=0.1.0` makes its floor cell meaningless — the floors
  themselves are still partly declared (`rule/deploy.md` § 4).

## 6. Adjacent

* `tool/deploy_integrate.md` § 1–2 — the land whose `test` and `downstream` steps run the matrix
* `guide/deploy_ship.md` § 4 — ranges, floors and the pinned set the matrix holds honest

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8cfd3345
deploy_matrix 06b0dbe4  unverified
-->
