# Hook dispatcher — register a hook and run one process per event

> One process per event imports every hook of that event and calls its function. The hook lives in
> a `HOOK` card; the wiring lives in `CLACOTO_HOOK_EVENTS`; `hooks/hooks.json` is generated from the
> same registration. An extension runs its own tables through the same engine.

Search: register a hook, hook dispatcher tables, extension hook dispatcher, hooks.json generator, hook event target

## 1. Before you start

Read the hook shape on [`docs/rule/pattern_hook.md`](../rule/pattern_hook.md): the module is one
`<stem>(event) -> dict` function with a literal `HOOK` card, and the file has a next-door test.
The dispatcher is `src/clacoto/clacoto/clacoto_hook.py`; its two base tables are

- `CLACOTO_HOOK_CHECKS` — every check: file, module, entry function, tools, kind, budget and valve;
- `CLACOTO_HOOK_EVENTS` — `(event, matcher) -> checks`, in their order.

The matcher lives only in `CLACOTO_HOOK_EVENTS`; `hooks/hooks.json`, the setup entries and the live
check are derived from it. A check's card must agree with the event the wiring calls it at, and the
`code_lint` hook profile checks the card's kind, name and keys. The three check kinds are `gate` (may deny), `record` (never skipped, writes a
journal) and `show` (speaks, last and skippable). The first deny wins; records still run.

## 2. Steps

1. Add the hook check to `CLACOTO_HOOK_CHECKS` and its event row to `CLACOTO_HOOK_EVENTS`. The row
   names the same file, module and function as the card:

   ```python
   'note_show': {'file': 'hooks/claude_hook/claude_hook_note_show.py',
                 'module': 'claude_hook.claude_hook_note_show',
                 'func': 'claude_hook_note_show',
                 'tools': ('Bash',), 'kind': 'show', 'budget_ms': 200},
   ```

   Wire it in the event row, after records and gates, with the other shows:
   `('PostToolUse', 'Bash'): ('recipe_show', 'tool_usage', 'note_show')`.

2. Write the hook module and its `<stem>_test.py` by [`pattern_hook.md`](../rule/pattern_hook.md).
   A gate carries `valve` and a budget over 1 s carries `budget_why`; `pattern_hook_budget.md` says
   how to measure the budget.

3. An extension keeps its own tables — `CLACOTO_<NAME>_HOOK_CHECKS` and
   `CLACOTO_<NAME>_HOOK_EVENTS` — in its own dispatcher module. The extension's
   subject is its manifest's `claude_<name>_`; the base never lists an extension hook.
   It joins the one process per event by a declaration, `hooks/registry.json`:

   ```json
   {"contract": 1, "declare": "claude_foo.claude_foo_hook:claude_foo_hook_declare"}
   ```

   The function answers `{'checks': …, 'events': …, 'timeouts': {'Stop': 15}}` and may prepare
   what the hooks need; the extension's `hooks/hooks.json` is then `{"hooks": {}}`. A stop of
   one plugin never hides the stop of another, a broken or slow plugin is named on `stderr` and
   the rest go on (`clacoto_hook_event`). The module may also answer alone:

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

4. Generate `hooks/hooks.json` after editing a table. The base keeps it byte for byte with
   `claude_plugin_hooks_test`:

   ```bash
   PYTHONPATH=src:scripts:. python3 -m claude_plugin.claude_plugin_hooks
   ```

   The file has one line per event, `every:<Event>`. An extension without a declaration calls the
   reusable generator from its own regenerate script; one entry per `(event, matcher)` row,
   `timeouts` optional:

   ```python
   from claude_plugin.claude_plugin_hooks import claude_plugin_hooks_write_from
   claude_plugin_hooks_write_from(CLACOTO_FOO_HOOK_EVENTS,
                                  '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', ROOT, timeouts)
   ```

   Keep a regenerate-and-compare test next door, the way `claude_plugin_hooks_test` holds the
   base's file.

## 3. Check the result

- Run the hook's next-door test and `claude_plugin_hooks_test`; the generated `hooks/hooks.json`
  must compare byte for byte.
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
| the hook is never called | check the `module` and `func` in the table against the file's stem and function |
| `code_lint` reports `hook_registry` or `hook_name` | make the literal `HOOK` card agree with the table and the file prefix |
| the hook is skipped silently | its valve is open, or a record after a deny is the only one that still runs; a show after a deny is skipped by design |
| the extension sees the base's hooks | pass the extension's own `checks` and `events` to `clacoto_hook_main`; the base lists no extension |
| every check seems silent | the dispatcher's own breakage is silence and exit 0 by contract; run `deploy_hooks` and the next-door test |

The `clacoto_hook` docstring gives the merged-JSON contract and the journal events; the gates'
protocol and the exit codes are on `docs/tool/claude_hook_protocol.md`.
