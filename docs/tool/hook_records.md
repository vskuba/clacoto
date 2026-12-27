# hook_records — hook declarations as records, one entry point per package

> A package declares its hooks in `hook_/hook.py` as `HOOKS`, a list of `HookRecord` objects,
> registered under `[project.entry-points."clacoto.hooks"]` with the one spelling
> `<package>.hook_.hook:HOOKS`. Declaring never imports the hook: `run` is a string,
> `<module>:<function>`. The order of a list is the order of running.

Search: hook record declaration, discover clacoto.hooks, HOOKS entry point, hook package registry

## 1. What it is for

The dispatcher (`docs/tool/clacoto_hook.md`) reads its checks from records, not from two
hand-written tables. A package that joins the one process per event declares its checks the same way
the package checks declare themselves — one record per check, one entry-point group — and
`hook_record_discover()` reads every installed package's list. The record is frozen and
self-validating: a bad declaration is refused at import, a broken package is reported with
its distribution name and the rest go on.

## 2. Commands

| Task | Command |
|---|---|
| list the registry of installed packages | `clacoto-hook --list` (exit 1 when a package has errors) |
| the registry as JSON | `clacoto-hook --list --json` |
| run one event for this project | `echo '<event json>' \| clacoto-hook PreToolUse` |
| run one event for another host | `echo '<event json>' \| clacoto-hook PreToolUse --host dsh` |

The script is `clacoto.hook_.hook_cli.hook_cli_main`; its project detection
(`clacoto_hook_project`, `clacoto_hook_everywhere`) is the one the plugin launcher uses too.

## 3. Declaring

```python
# <package>/hook_/hook.py
from clacoto.hook_.hook_record import HookRecord

HOOKS = [
    HookRecord(
        name='demo_gate',
        events=('PreToolUse',),
        kind='gate',
        run='demo_hooks.gate.demo_gate:demo_gate',
        tools=('Write', 'Edit'),
        budget_ms=100,
        valve='CLAUDE_HOOK_DEMO_PASS',
        asks='search first',
        follow='search',
    ),
]
```

Register the file in the package's `pyproject.toml`:

```toml
[project.entry-points."clacoto.hooks"]
<package> = "<package>.hook_.hook:HOOKS"
```

Fields: `name`, `events` (known events only), `kind` (`gate` | `show` | `record`), `run`
(`<module>:<function>`), `tools` (empty — any tool), `hosts` (empty — every host),
`budget_ms` (default 100), `timeout` (seconds a package may take at an event, default 10.0),
`cancel_once`, `valve`, `asks`, `follow`, `does` (one short line of what the hook does,
at most 80 characters, one line), `widget_on` (the widget starts on, default off).
`package` is filled by discovery with the
distribution name — the plugin name the on/off switch reads. A `(name, event)` repeated
inside one package keeps its first record and is an error of that package.

`hook_record_discover()` answers `{records, errors}`: the records in entry-point order,
each carrying its package; the errors, one per broken package or repeated `(name, event)`.
The list order is the order of running.

## 4. How it works

The one process per event (`clacoto_hook_event`) discovers the records, keeps those whose
event, tool, host and switched-on plugin fit, and runs them in order under the package's
time ceiling (the largest `timeout` of its chosen records). A broken package, a broken
record or a slow check costs one `stderr` line and never the others. The host comes from
`CLACOTO_HOOK_HOST` (empty — `claude`); for `claude` an add-on must be switched on, for any
other host an installed package is enough. Tool names compare without letter case; the
checks receive a copy of the input with the canonical spelling. An add-on that still ships
only `hooks/registry.json` keeps working through the old path; an add-on present in both is
run once, through the group.

The `hook_contract` module's `hook_contract_check(records)` proves a package's declaration
before the suite ships it: `run` imports and is callable, `kind`/`budget_ms` are known, a gate
has a valve or says why not, `name` is unique per event.

## 5. Known problems

1. **The record never runs** — the entry point is misspelled (the one spelling is
   `<package>.hook_.hook:HOOKS`), the package is not installed where the hook runs, or the
   add-on is switched off for `claude`. `clacoto-hook --list` shows the registry and the errors.
2. **A duplicate `(name, event)`** — one check stands at one event per package; split the
   declaration by event or merge the tools into the one record.
3. **The check runs in the old path too** — an add-on with both a group entry and a
   `hooks/registry.json` runs once, through the group; drop the `registry.json` when the
   group entry is ready.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b499f05b
hook          46f7041d  unverified
hook_cli      873394f9  unverified
hook_contract f8392eb0  unverified
hook_record   3ff24c30  unverified
-->
