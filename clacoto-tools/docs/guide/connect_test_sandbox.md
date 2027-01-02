# Connect the test sandbox — one command gives a Python project an isolated test run

> Any Python project can be told "there is a test sandbox, connect it and use it", and one command does it: a plain `pytest` then runs with a temporary home, the real home read-only, and the run recorded for the statistics.

Search: connect the test sandbox to a project, run project tests isolated from the home folder, test statistics of my project in the dashboard, one command test sandbox, connect pytest to clacoto sandbox, install test isolation into a project, undo test sandbox connection

## 1. For whom

A Python project with a `pytest` suite that does not know Clacoto yet. The project keeps its
own interpreter, its own dependencies and its own conftest; the command only switches on the
shared isolation (`tests_isolation`) and the OS sandbox (`tests_sandbox`) that already exist
in `clacoto-tools`. A project that already adopted the plugin by hand does not need the
command — a second `--apply` finds the block and changes nothing.

## 2. One command

From the project root, with the interpreter that has `clacoto-tools` on it:

1. Print the plan — nothing changes:

   ```bash
   python -m clacoto_tools.tests_.tests_connect
   ```

2. Connect it:

   ```bash
   python -m clacoto_tools.tests_.tests_connect --apply
   ```

3. Prove it:

   ```bash
   python -m clacoto_tools.tests_.tests_connect --check
   ```

The plan finds the project's own interpreter (`.venv`, `venv`, `app/.venv`, or `--python
PATH`), the root conftest pytest would take as its rootdir, and the development-dependency
file the project already has (`requirements-dev.txt`, `requirements-test.txt`, or a
`dev`/`test` group of `pyproject.toml`). When there is no development-dependency home, the
plan names the `requirements-dev.txt` it would create. Without `--apply` nothing is written.

When the project's interpreter has neither package installed (or its install does not
name a commit), pass the commit to pin with `--rev <40-hex commit>` — the plan stops and
names `--rev` until one is given.

## 3. What changes in the project

`--apply` makes exactly three changes, and nothing else:

- **The root conftest** gets one marked block (between `# BEGIN clacoto test sandbox` and
  `# END clacoto test sandbox`) that switches the isolation plugin on only when the package
  is importable. A server or a CI without the package runs the tests exactly as before. An
  existing `pytest_plugins` is extended, never doubled; a conftest that already has the block
  is left alone, and a project with no conftest gets one holding only the block.
- **The development dependencies** get both packages, pinned to one commit of the one
  repository that holds them (neither package is on PyPI, so no PyPI name is ever written):

  ```text
  clacoto @ git+https://github.com/vskuba/clacoto@<40-hex commit>
  clacoto-tools[tools] @ git+https://github.com/vskuba/clacoto@<40-hex commit>#subdirectory=clacoto-tools
  ```

  The commit comes from the installed distribution's `direct_url.json` (or from `--rev`
  when the install does not name one). Production dependencies are never touched, and
  nothing is committed or pushed.
- **The project's interpreter** gets both packages installed into it, by `pip` or by `uv`
  when the interpreter has no `pip`.

All refusals (dirty files, a Python older than 3.10, an unknown commit, no installer)
come before the install, and the two files are written only after a successful install,
so a failed install leaves no half-connected project. A second `--apply` changes
nothing.

## 4. How to check

```bash
python -m clacoto_tools.tests_.tests_connect --check
```

`--check` runs one throwaway test through the project's own interpreter — plain `pytest`,
no wrapper — with a stand-in "real home", so nothing of the person's home is at stake, and
prints one line per fact:

```text
ok - plain pytest entered the sandbox
ok - the home is a temporary one
ok - a write into the real home failed
ok - the run was recorded for the statistics
```

The exit code is 0 only when all four hold. The throwaway test and its scratch are removed
after the run. After a connection, the test statistics of the project appear in the
dashboard the same way they do for any other suite: every run records a `tests.run` event.

## 5. What may break at the first connection

A test that secretly relied on the machine it ran on goes red first. The table below is
what you see, why, and what to do. Only markers that exist are named; the missing ones are
named as missing, with the guard or setting that does the job today.

| What you see | Why | What to do |
|--------------|-----|------------|
| A test reads a real file of the home and finds nothing | Every test gets a temporary `HOME`, so `~/.config`, `~/.claude` and friends are empty | Mark the test `clacoto_real_env` (exists) to keep the real environment, or seed the file the test reads into its temporary home |
| A test needs the network and goes to a live site | The sandbox keeps the network, but a `tests_net_guard` fixture blocks every address that is not own — and a live site makes the test check someone else's state | No marker yet — allow the address in `tests_net_guard` (`ports=` / `pairs=`) in the conftest fixture, or stub the call; the missing marker is `clacoto_network` |
| A test needs a real database and cannot reach it | The database is a service, not the home — the network guard blocks its port, or the database was never raised for the test run | No marker yet — allow the database in `tests_net_guard` (`ports=(3306,)`) and raise it with `tests_db_reachable`; the missing marker is `clacoto_db` |
| A test drives a real browser and the browser will not start | Chrome's own sandbox cannot live inside the bubblewrap shape, and the browser profile is a file of the home | No marker yet — run that test with `CLACOTO_TESTS_SANDBOX_OFF=1` or through `tests_sandbox --no-sandbox`; the missing marker is `clacoto_browser` |
| A test binds a fixed port and the port is taken | The sandbox shares the network namespace, so a fixed port is still one port — a second run, or a live server, holds it | No marker yet — take a free port from the OS instead of fixing one, or run the test serially; the missing marker is `clacoto_port` |

The markers that exist are `clacoto_real_env`, `clacoto_bench`, `clacoto_real_encoder` and
`e2e`. The four missing markers — `clacoto_network`, `clacoto_db`, `clacoto_browser`,
`clacoto_port` — are not registered yet; the guard or setting in the table is the way in.

## 6. How to undo it

Remove the marked block (between `# BEGIN clacoto test sandbox` and `# END clacoto test
sandbox`) from the root conftest, and remove both git lines from the development-dependency
file — the `clacoto @ git+…` line and the `clacoto-tools[tools] @ git+…` line. The command
prints the same lines at the end of every run. The install stays in the interpreter —
uninstall it with `pip uninstall clacoto clacoto-tools` if you want it gone there too.

## 7. What it does not cover

- **Containers started through the Docker daemon.** The sandbox binds the host file system
  and makes the real home read-only inside it; a container's own home is the container's,
  and the daemon is outside the shape.
- **Languages other than Python.** The plugin is a pytest plugin; a Go, Rust or Node suite
  gets no isolation from this command.

The sandbox shape itself — bubblewrap, the fail-closed stop, the run budget — is on the
[`tests_sandbox` page](../tool/tests_sandbox.md); the isolation plugin is on the
[`tests_isolation` page](../tool/tests_isolation.md).

## 8. If a step fails

- `--apply` is refused with a file name: that file has uncommitted changes. Commit or stash
  them, then re-run `--apply`.
- `--check` is red on "plain pytest entered the sandbox": the marked block is missing from
  the root conftest or `clacoto-tools` is not in the project interpreter — re-run `--apply`.
- `--check` is red on "a write into the real home failed": bubblewrap is missing or
  `CLACOTO_TESTS_SANDBOX_OFF` is set — install bubblewrap, or drop the opt-out for the run.
- A test that was green goes red after the connection: it relied on the machine it ran on —
  see the table in § 5, and give it the marker or guard that allows its case.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7a057463
-->
