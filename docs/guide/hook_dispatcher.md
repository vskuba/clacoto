# Hook dispatcher — register a hook and run one process per event

> One process per event imports every hook of that event and calls its function. The hook lives in
> a `HOOK` card; the registration is `HOOKS` — one `HookRecord` per `(name, event)` in
> `hook_/hook.py`. The entry-point group `clacoto.hooks` reads every package's declaration, and
> the dispatcher tables derive from those records. `hooks/hooks.json` is generated from the same
> registration.

Search: register a hook, hook dispatcher tables, extension hook dispatcher, hooks.json generator, hook event target

## 1. Before you start

Read the hook shape on [`docs/rule/pattern_hook.md`](../rule/pattern_hook.md): the module is one
`<stem>(event) -> dict` function with a literal `HOOK` card, and the file has a next-door test.
The dispatcher is `src/clacoto/clacoto/clacoto_hook.py`; its registration is `HOOKS` in
`src/clacoto/hook_/hook.py` — a list of `HookRecord` objects, one per `(name, event)`, with the
event, kind, `run` string, tools, budget, timeout, valve, `asks` and `follow`. The two dict tables
are derived from it for their present readers:

- `CLACOTO_HOOK_CHECKS` — every check: file, module, entry function, tools, kind, budget and valve;
- `CLACOTO_HOOK_EVENTS` — `(event, matcher) -> checks`, grouped from the records by `(event, tools)`.

The matcher lives only in `CLACOTO_HOOK_EVENTS`; `hooks/hooks.json`, the setup entries and the live
check are derived from it. A check's card must agree with the event the wiring calls it at, and the
`code_lint` hook profile checks the card's kind, name and keys. The three check kinds are `gate` (may deny), `record` (never skipped, writes a
journal) and `show` (speaks, last and skippable). The first deny wins; records still run.

## 2. Steps

1. Add a `HookRecord` for the `(name, event)` to `HOOKS` in `src/clacoto/hook_/hook.py` and
   register the module under `[project.entry-points."clacoto.hooks"]` with the one spelling
   `<package>.hook_.hook:HOOKS`. The record names the same module and function as the card:

   ```python
   HookRecord(name='note_show', events=('PostToolUse',), kind='show',
              run='clacoto.hook_.claude_hook.claude_hook_note_show:claude_hook_note_show',
              tools=('Bash',), budget_ms=200)
   ```

   The `CLACOTO_HOOK_CHECKS` / `CLACOTO_HOOK_EVENTS` tables derive from `HOOKS`; `clacoto-hook
   --list` shows the registry and its errors, and `hook_contract_check(HOOKS)` proves the
   declaration in the test.

2. Write the hook module and its `<stem>_test.py` by [`pattern_hook.md`](../rule/pattern_hook.md).
   A gate carries `valve` and a budget over 1 s carries `budget_why`; `pattern_hook_budget.md` says
   how to measure the budget.

3. An extension declares its hooks the same way: `HOOKS` in its own `hook_/hook.py` and the
   `clacoto.hooks` entry point with its own package name. The extension's subject is its
   manifest's `claude_<name>_` with the same grammar. It joins the one process per event
   through `clacoto_hook_event`, which discovers every installed package; a record with
   `hosts` stands only at those hosts, and for `claude` the plugin must be switched on
   (`CLACOTO_HOOK_HOST` names the host). An add-on that still ships only `hooks/registry.json`
   joins through the old path (`{"contract": 1, "declare": "…"}`); an add-on present in both
   runs once, through the group. A stop of one plugin never hides the stop of another, a broken
   or slow plugin is named on `stderr` and the rest go on. The module may also answer alone:

   ```python
   if __name__ == '__main__':
       import sys
       from clacoto.clacoto.clacoto_hook import clacoto_hook_main
       raise SystemExit(clacoto_hook_main(sys.argv[1:],
                                          checks=CLACOTO_FOO_HOOK_CHECKS,
                                          events=CLACOTO_FOO_HOOK_EVENTS))
   ```

   `clacoto_hook_main(argv, checks=…, events=…)` runs the caller's tables through the same loop. If
   the command line cannot carry the event target, pass `target_env=<ENV_NAME>` and let the env var
   hold it; if the row has a wait limit, pass `timeouts={(event, matcher): seconds}`. Without those
   arguments the base tables stand.

4. Generate `hooks/hooks.json` after editing a declaration. The base keeps it byte for byte with
   `claude_plugin_hooks_test`:

   ```bash
   PYTHONPATH=src:scripts:. python3 -m claude_plugin.claude_plugin_hooks
   ```

   The file has one line per event, `every:<Event>`; an extension that joins through the group
   keeps `hooks/hooks.json` empty. An extension without a declaration calls the reusable
   generator from its own regenerate script; one entry per `(event, matcher)` row, `timeouts`
   optional:

   ```python
   from claude_plugin.claude_plugin_hooks import claude_plugin_hooks_write_from
   claude_plugin_hooks_write_from(CLACOTO_FOO_HOOK_EVENTS,
                                 '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', ROOT, timeouts)
   ```

   Keep a regenerate-and-compare test next door, the way `claude_plugin_hooks_test` holds the
   base's file. `clacoto-hook --list` shows what the group discovered, and `clacoto-hook
   <Event>` runs one event for this project from the terminal.

## 3. Check the result

- Run the hook's next-door test and `claude_plugin_hooks_test`; the generated `hooks/hooks.json`
  must compare byte for byte. `clacoto-hook --list` must show the new record and no errors.
- Run `PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_hooks .` — the live `hooks` check verifies
  the wiring, the response validity and the timing.
- Run `PYTHONPATH=src:. python3 -m clacoto.clacoto.clacoto_hook -h`; it lists the event targets the
  table answers for and exits 0.
- `code_lint --profile hook` over the hook module reports a card, name or quiet-body finding on a
  changed file; the untouched debt is `look`.

## 4. When a step fails

| Symptom | What to do |
|---------|------------|
| `claude_plugin_hooks_test` compares a different file | regenerate `hooks/hooks.json`; never hand-edit the generated file |
| the dispatcher says the target is unknown | the row's `(event, matcher)` and the command's `Event[:matcher]` must be the same string |
| the hook is never called | check the record's `run` and `tools` against the file's stem and function, and `clacoto-hook --list` for its package |
| `code_lint` reports `hook_registry` or `hook_name` | make the literal `HOOK` card agree with the record and the file prefix |
| the hook is skipped silently | its valve is open, or a record after a deny is the only one that still runs; a show after a deny is skipped by design |
| the extension sees the base's hooks | an add-on stands on its own `clacoto.hooks` entry point; `clacoto-hook --list` shows which package each record belongs to |
| every check seems silent | the dispatcher's own breakage is silence and exit 0 by contract; run `deploy_hooks` and the next-door test |

The `clacoto_hook` docstring gives the merged-JSON contract and the journal events; the gates'
protocol and the exit codes are on `docs/tool/claude_hook_protocol.md`.
