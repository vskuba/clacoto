# Package check pattern — the new environment proves it works and the old one reads its data

> One `CHECKS` list in `check_/checks.py` and one `DATA` list in `data_/data.py` give the release
> a proof that the new environment answers and that the previous environment can still read the
> data it has written.

Search: package check pattern, CheckRecord shape, DataRecord shape, working check declaration, old version reads new data, temporary home data copy, no baseline yet

The record types and discovery live in `clacoto_tools.check_.checks_record`; the release runner
lives in `src/clacoto/deploy_/deploy_package_checks.py`; this page describes the kind. The release
steps are in [`guide/deploy_ship.md`](../guide/deploy_ship.md) § 3; the service kind is in
[`pattern_service.md`](pattern_service.md).

## 1. What it is for

A release used to prove that a new environment installs and imports, but not that its own
commands answer or that the data it writes is still readable after the previous environment
takes over. A package now declares those two proofs beside its code: small checks the new
environment runs, and the data stores it keeps with one write command and one read command. The
release runs both before the switch, so a package that cannot answer, hangs, or writes a form
the previous version cannot read stops while the machine is still on the old environment.

## 2. What counts as one

A working check is one `CheckRecord` in the package's `check_/checks.py` `CHECKS` list. It names
a check, a console-script command (not an interpreter or shell), a time limit, and the exit code
or output substring that is the good answer. A package with commands declares at least one
check; a package with no commands may still declare checks.

A data record is one `DataRecord` in the package's `data_/data.py` `DATA` list. It names a data
record, the files or folders it keeps under `home` or `project`, the new write command and the
previous read command. A package that writes data declares at least one data record. A cache
that is simply rebuilt, a log that is not read back, and a file that belongs to another package
are not this kind. The real data is never written by the check: only a temporary copy is.

## 3. Where it lives

The record file is `check_/checks.py` and `data_/data.py` inside the package (for example
`clacoto/check_/checks.py` and `clacoto/data_/data.py`). Installed packages expose the lists
through two entry-point groups, one spelling each:

* `clacoto.checks` -> `<package>.check_.checks:CHECKS`
* `clacoto.data` -> `<package>.data_.data:DATA`

`CHECKS` is a list of `CheckRecord`; `DATA` is a list of `DataRecord`. Discovery reads only those
groups. A misspelled entry point, a module that fails to load, or a list of another record type
is reported by package and reason, and the release stops. The records are read with:

```python
from clacoto_tools.check_.checks_record import (
    CheckRecord, DataRecord, checks_record_discover, checks_record_data_discover,
)
```

`checks_record_discover()` and `checks_record_data_discover()` return
`{'records': [...], 'errors': [{'package', 'reason'}]}`; records carry the package that declared
them. The runner is `deploy_package_checks_step` in
`src/clacoto/deploy_/deploy_package_checks.py`.

## 4. The shape

Every field is a frozen dataclass field. `CheckRecord` has required `name` and `command`;
`timeout` defaults to 5 seconds, `expect` to an empty substring, `exit_code` to 0, `stdin` to
empty, `stderr_absent` to empty, and `package` is filled by discovery. `command` is split with
`shlex` and run without a shell; it starts with a console script name installed in the
environment. `expect` is a substring the standard output must contain, `stderr_absent` a
substring the standard error must not contain. The time limit is per check and the check is
killed together with its process group when it expires. Each check and data command runs in a
clean environment with a temporary home and temporary directory; `TMUX` and `TMUX_PANE` are
dropped and `TMUX_TMPDIR` points at that temporary directory, so a check never talks to the
owner's tmux server.

`DataRecord` has required `name`, `paths`, `write` and `read`; `root` defaults to `home`
(`home` or `project`), `timeout` to 5 seconds, `write_expect` and `read_expect` to empty, and
`package` is filled by discovery. `paths` is a tuple of relative files or folders inside the
root; absolute paths, `..` and `~` are rejected. `write` runs in the new environment on a
temporary copy, then `read` runs in the previous environment (`venvs/current` before the
switch) on the same copy. `write_expect` and `read_expect` are substrings the command output
must contain; both commands must exit 0. When the previous version has no declaration for
that record, its new read command is used in the previous environment if that environment has
the command installed; otherwise the report says `no baseline yet` for that package and data record.

```python
# file: sample_plugin/check_/checks.py
from clacoto_tools.check_.checks_record import CheckRecord

CHECKS = [
    CheckRecord(
        name='sample-find',
        command='sample-plugin find "probe"',
        timeout=10.0,
        expect='Search:',
    ),
]
```

```python
# file: sample_plugin/data_/data.py
from clacoto_tools.check_.checks_record import DataRecord

DATA = [
    DataRecord(
        name='settings',
        paths=('.config/sample-plugin',),
        root='home',
        write='sample-plugin settings set memory.similarity 0.71',
        read='sample-plugin settings get memory.similarity',
        read_expect='0.71',
        timeout=10.0,
    ),
]
```

```toml
# file: pyproject.toml
[project.entry-points."clacoto.checks"]
sample-plugin = "sample_plugin.check_.checks:CHECKS"

[project.entry-points."clacoto.data"]
sample-plugin = "sample_plugin.data_.data:DATA"
```

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `packages_declare_checks_and_data` | stop | lint | a package with commands declares a `clacoto.checks` entry point; a package that writes data declares a `clacoto.data` entry point | a package that never proves its commands or data fails only after the switch or in the next release |
| `CheckRecord` fields | stop | discovery | one file `check_/checks.py` with a list through `<package>.check_.checks:CHECKS`; a simple name, console-script command, positive limit and string expectations | a check in another place or with an interpreter cannot be trusted to run from the new environment |
| `DataRecord` fields | stop | discovery | one file `data_/data.py` with a list through `<package>.data_.data:DATA`; relative paths under `home` or `project`, new write command, old read command | a second declaration or a path outside the root can copy or write the wrong data |
| old read | stop | check | the previous environment reads the new-written copy with the declared command; a failure says the change must go in two releases | data that the previous version cannot read breaks a rollback |
| no baseline | report | check | a previous version without a declaration and without the new read command (or its subcommand) is reported as `no baseline yet` by package and data name, never as green | an old version that predates the declaration has nothing to prove against |

If an answer is red, a command exceeds its limit, a record cannot be read, a copy fails, or
the previous environment rejects the copy, the release stops before the switch naming the
package and check. A missing source path starts the temporary copy empty; a store that exists
but cannot be copied is a stop naming the relative path and the error type. Checks and data
proofs each get their own temporary home and run in parallel; the step result's `sec` is the
time for the whole step, not a time per check or record. The temporary folder is removed, and
neither copied values nor command answers are reported.

## 6. Exceptions

Use an exception in `.lekalo14/exceptions.yaml` as described on [`pattern.md`](pattern.md) § 6 only
with a stated reason; an empty reason is itself a stop. A package that writes no data needs no
`DataRecord`; a package with no
commands needs no check. A rebuilt cache or another package's file is not a data store of this
kind; do not declare it to silence the rule.

## 7. Moving old ones

1. Add `check_/checks.py` with one `CheckRecord` for each command that must answer from the new
   environment, and `data_/data.py` with one `DataRecord` for each store the package keeps.
2. Put the commands in `[project.scripts]`; the check command starts with a console script, never
   an interpreter or a shell. Keep the existing data store in its real place; point `paths` at it.
3. Choose the new write command and the previous read command that work before this release;
   put them in the data record with their expected answers.
4. Register both lists through the two entry-point groups with the exact package spelling.
5. Run `python -m clacoto.deploy_.deploy_lint .`, then release: the check step runs the checks
   and both data commands before the switch. A first release with no previous declaration reports
   `no baseline yet` for that package and record; the next release proves the old read.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          fb064c63
-->
