# Plugin extensions — find harness modules by name on `sys.path`

> Clacoto knows no concrete harness. It walks the import floors for modules named
> `claude_session_ext_*` and `claude_hook_ext_*`, calls their documented functions, and
> falls back to a neutral default when none answers. There is no registry and no setting.

Search: plugin extension points, session extension modules, hook extension modules, sys.path extension discovery

## 1. Purpose

`scripts/claude_plugin/claude_plugin_ext.py` is the discovery and call plumbing for
harness extensions. A session extension contributes panels, tables, calibration and
badges; a hook extension contributes pause, awaiting, journal, scratch and usage-signal
answers. The module finds extension modules by name prefix on `sys.path`, imports them,
and provides safe calls (`claude_plugin_ext_call`, `claude_plugin_ext_first`,
`claude_plugin_ext_any`, `claude_plugin_ext_merge`) whose failures are swallowed.
A plugin launcher decides which floors its processes see; bare Clacoto has none and every
point answers neutrally.

## 2. Commands

```bash
PYTHONPATH=src:scripts:. python3 -m claude_plugin.claude_plugin_ext
PYTHONPATH=src:scripts:. python3 -m pytest scripts/claude_plugin/claude_plugin_ext_test.py
```

The first command prints every visible extension module and its file; when none is visible it
prints nothing, which means the neutral default everywhere.

## 3. How it works

### 3.1 Discovery and the memo

`claude_plugin_ext_modules(prefix=CLAUDE_PLUGIN_EXT_SESSION)` returns the importable
`prefix*` modules in alphabetical name order. `CLAUDE_PLUGIN_EXT_SESSION` is
`claude_session_ext_`; `CLAUDE_PLUGIN_EXT_HOOK` is `claude_hook_ext_`. A directory floor
is listed once and filtered by prefix, not walked with `pkgutil.iter_modules`; a package
is a directory with an `__init__` file of any importable suffix (the package import may
still fail and be skipped). Names starting with `__` and names ending in `_test` are
skipped. A module that fails to import is skipped: an extension must not knock down the
caller.

The result is memoized in `_CLAUDE_PLUGIN_EXT_CACHE` for `CLAUDE_PLUGIN_EXT_TTL` (5.0
seconds), per prefix and invalidated when the `sys.path` tuple changes. A new floor is
seen at once; a module appearing on an existing floor is seen within the TTL.

### 3.2 The two families

The `claude_session_ext_*` family has six functions. Module names are the family prefix
plus the harness name:

| Function | Contract | Without an extension |
|----------|----------|----------------------|
| `agents_working()` | background work per owner, `{owner: [card, ...]}`; a card carries `motor`, `question`, `name`, `session`, `title` and `queued`; `None` means the host is unavailable and the panel uses its cache | the background column is empty |
| `calibrate(session_id)` | the account's subscription-window price calibration (`five_hour`/`seven_day` with `per_pct`, `used_pct`, `units`) | `window_pct` is `None` |
| `savings_weights()` | extra weights for the token basket | only the base weights |
| `harness_label()` | caption of the background column | `bg` |
| `agent_badge(agent)` | colored work badge | a gray plate with the motor's number or first letter, plus an orange `?` for a question |
| `agent_tip(agent)` | HTML hover tip | a neutral caption with the motor/name and optional question |

The session plugin asks the `agents` entry point of its own group first. The base walker
answers only when no entry point provides anything, so an extension visible both ways is
not counted twice ([`ecosystem.md`](../rule/ecosystem.md)).

The session plugin also exports the public helper `claude_session_switch_short(text, limit)`,
which collapses whitespace, cuts at the limit and marks the tail with `…`. The old private
name `_claude_session_switch_short` stays as an alias there; the import address changed with
the move, the name did not ([`api_names.md`](../reference/api_names.md)).

The `claude_hook_ext_*` family has `pause(session_id)` (detach background work the session
waits for and return the names), `awaiting(session_id)` (whether a live waiter holds the
turn), `journal(session_id)` (the journal path when `transcript_path` is absent),
`temp_scratch(session_id)` (the session's own scratch roots for the shared-temp gate), and
`usage_signals()` (retro signals for the tool-decisions report). Without an extension,
`pause` has nothing to detach, `awaiting` is false, `journal` is empty, `temp_scratch`
returns no roots and `usage_signals` contributes nothing.

The report asks the `usage_signals` providers named in extension registrations first
([`extension_contract.md`](../rule/extension_contract.md) §4) and walks the
`claude_hook_ext_*` modules only when no registration provides one.

For several modules of one family, list results are concatenated,
`claude_plugin_ext_first` takes the first non-empty value, `claude_plugin_ext_any` is true
when at least one answers truthy, and `claude_plugin_ext_merge` combines dicts with later
module names overwriting earlier keys. A module missing the function is skipped; a function
that throws contributes nothing.

### 3.3 Column contributions

No base code calls `table_columns`. The session plugin owns the column seam through the
`clacoto_session_columns` entry-point group (the standard entry-point mechanism of
[`extension_contract.md`](../rule/extension_contract.md) §2): an entry point resolves to a
`table_columns` callable, a list of descriptors or a registration dict with `contract` and
`columns` (the contract version is checked); the plugin's table builder normalizes and
merges the descriptors after the built-ins. A
descriptor carries `key`, `title`, `width`, `align`, `render`, optional `tip` and `order`;
the first contribution of a key wins. The session plugin also keeps the old
`claude_session_ext_*` `table_columns()` walker as a fallback, and an entry-point key wins
over a duplicate from the walker. The base walker does not know the entry-point group.

## 4. Known problems

- Discovery is by module name, not by a declared capability; a typo in the prefix makes an
  extension invisible.
- A function that throws is silently skipped; debugging requires the module-level test or
  a direct call.
- Tests that need a neutral environment must monkeypatch
  `claude_plugin_ext_modules` to return an empty list, otherwise the plugin floor on
  `conftest` can mix answers into bare Clacoto tests.
- An extension may import Clacoto's public names; do not import private clacoto names. A
  hook is a short-lived process, so an extension must stay cheap.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c25ff343
claude_plugin_ext 664e8636
-->
