# Claude plugin extension points — how a harness is mixed into Clacoto

> Clacoto knows nothing about any concrete harness: it finds `claude_session_ext_*` and
> `claude_hook_ext_*` modules by name on `sys.path` and calls their documented functions.
> No registry, no config and no environment variables — an extension lies a floor on the
> `sys.path` of the launching process. No module, a failed import or a throwing function
> falls back to neutral behavior.

Search: claude plugin extension points, session and hook extension modules, sys.path extension floors, extension point fallbacks, plugin extension tests

## 1. What it is built from

| Module | What it does |
|--------|-----------|
| `scripts/claude_plugin/claude_plugin_ext.py` | walking `sys.path` by prefix (a directory floor is listed once and filtered, not a full `pkgutil.iter_modules`), memoized for `CLAUDE_PLUGIN_EXT_TTL` while `sys.path` is unchanged; the calls `claude_plugin_ext_call` / `_first` / `_any` / `_merge` |
| `hooks/` and `scripts/` of a clacoto-dependent plugin | that plugin's extension floors: this is where `claude_session_ext_*` goes (panels: subagents, calibration, badges, captions) and `claude_hook_ext_*` (hooks: unpinning cards, "is the session asleep"); an example — `clacoto-dsh` in its own repository |

The floors are the responsibility of the launcher: a plugin launcher decides for itself which extensions its processes will see. Bare Clacoto has no extensions — and all the points below answer neutrally.

The found list is memoized for a few seconds (`CLAUDE_PLUGIN_EXT_TTL`) keyed by the `sys.path`
snapshot: adding a floor is seen at once, a module appearing on a floor already on the path —
within the TTL. A long-lived panel thus walks the floors once per table build, not once per
extension call (a big floor like `/tmp` made the per-call walk cost seconds of CPU).

## 2. Commands


The first command prints the modules discovered on `sys.path`; the second is where an extension's
tests live, in the plugin's own repository.

## 3. The `claude_session_ext_*` family — session panels

The session panel that calls these functions graduated into the session extension plugin
(`docs/rule/ecosystem.md`); the base walker stays as the discovery plumbing, and the plugin
calls it (or its own `agents` entry-point seam) for the six functions below.

| Function | contract | Without an extension |
|---------|----------|----------------|
| `agents_working() -> list` | background work per session: `[{owner, motor, queued, name/session/title/question}]`; `owner` — `card:<id>` or a human's key; `None` in the answer — the host is unavailable, the "background" column is not shown at all | the "background" column is empty |
| `calibrate(session_id) -> dict` | a `rate_limits` snapshot of this account (window, reset hours) for the window column | `window_pct` — `None`, without exact calibration |
| `savings_weights() -> dict` | a delta to the basket's base weights (the session plugin's token weights) | only the base weights |
| `harness_label() -> str` | the caption of your background in the "background" column | "background" |
| `agent_badge(agent) -> str` | a work badge in the table row | a gray plate with the motor's number/letter, "waiting for an answer" — an orange `?` on top of the plate |
| `agent_tip(agent) -> str` | a hover tip, HTML | `<html><b>N</b> · …` blindly |

An `agent_tip` implementation shortens its lines with the panel's public helper
`claude_session_switch_short(text, limit)` (whitespace collapsed, at most `limit` characters,
the cut tail marked with `…`; the old private name `_claude_session_switch_short` stays as an
alias). The name is public on purpose: an extension must not reach for a private one (§5).
The helper travelled with the session machinery into its plugin — the import address changed
with the move, the name did not (`docs/reference/api_names.md`).

### 3.1 `table_columns` — extra table columns (declared, not implemented yet)

| Function | contract | Without a contribution |
|---------|----------|----------------|
| `table_columns() -> list` | extra columns for the session table, in order; each a descriptor `{'key': str, 'title': str, 'width': int, 'align': 'left'\|'right', 'render': callable(row) -> str, 'tip': callable(row) -> str (optional), 'order': float}` | only the built-in columns |

`render` returns one line (ANSI colors and OSC-8 links allowed); `tip` — the HTML hover over
the column's cells; `order` places the column among the built-ins (the `tools` column included).
Failure-soft as everywhere: a contributor that throws contributes nothing; the table never breaks.

**Migration.** No base code walks `table_columns` — the seam belongs to the session plugin
the session machinery graduated into. Column contributions are discovered through the
plugin's **own entry-point group `clacoto_session_columns`** (the standard entry-point
mechanism of `docs/rule/extension_contract.md` §2): each entry point resolves to a `table_columns` callable,
and the plugin's table builder merges the returned descriptors after the built-ins,
version-checked via the registration `contract` field. This **replaces the base
`claude_plugin_ext` walker for columns**: the six functions above keep the name-based walker
(the plugin calls it, with its own `agents` entry-point seam beside it); a column contributor
registers an entry point in `clacoto_session_columns`, not a `claude_session_ext_*` function.
The base names no extension — the group belongs to the session plugin, and the base walker
never learns it.

## 4. The `claude_hook_ext_*` family — hooks

| Function | contract | Without an extension |
|---------|----------|----------------|
| `pause(session_id) -> list` | unpin background work that the session waits an answer from (a `g =` pause); return the names of the unpinned — they will land in the model's `additionalContext` | "nothing to unpin", the pause only sets a mark |
| `awaiting(session_id) -> bool` | a Stop gate: the session waits background under a live waiter — the turn can be released, the waiter will wake it | the turn is held on its own grounds (goal, plan, wakeup) |
| `journal(session_id) -> str` | the session's journal file, when the hook input did not bring `transcript_path` (the path bridge does not give it); `claude_hook_transcript_rows` knows how to read it, `.jsonl.zstd` included | "no history today": the gates that look at edits stay silent |

## 5. Rules for an extension

* Do not throw outward: the caller catches everything, but falling — is not the contract. A hook is a process for
  a second; do not slow the panel with an expensive call.
* Do not pull from the clacoto layer anything except the public constants and functions listed
  in the contract. The reverse direction is allowed: an extension may import clacoto.
* The module name — with the family prefix and the harness name: `claude_session_ext_<name>`. There may be several
  modules of one family: list results are concatenated, badges — the
  first non-empty is taken, `awaiting` — "at least one true".
* Panel tests (they live with the session plugin) silence discovery
  (`monkeypatch.setattr(<mod>.claude_plugin_ext,
  'claude_plugin_ext_modules', lambda prefix='': [])`): otherwise the plugin floor from `conftest`
  will mix its answers into bare Clacoto's tests. Your extension tests live with the plugin.

```bash
PYTHONPATH=. python3 -m claude_plugin.claude_plugin_ext            # what was found on sys.path
pytest <plugin-directory> -q                   # extension tests — in the plugin's repository
```
## 6. Known problems

1. **A module is not discovered** — no floor with its name is on `sys.path`, or the module name
   does not start with `claude_session_ext_` or `claude_hook_ext_`. Run the discovery command
   above and check the launcher's `PYTHONPATH`.
2. **A function throws or returns the wrong shape** — the caller catches everything and falls
   back to neutral behavior; fix the extension, not the base. The extension's own tests belong in
   the plugin repository.
3. **A new floor is seen late** — the walk is memoized per `sys.path` snapshot: adding a floor is
   seen at once, while a module appearing on a floor already on the path waits for
   `CLAUDE_PLUGIN_EXT_TTL`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4b566a41
claude_plugin_ext 664e8636  unverified
-->
