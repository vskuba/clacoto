# Extension points: how a harness is mixed into Clacoto

Clacoto knows nothing about any concrete harness. Instead of importing a concrete package
it looks for importable modules by name on `sys.path`: `claude_session_ext_*` for
session panels, `claude_hook_ext_*` for hooks. Found — it calls their functions, listed
below; no module, the module failed at import or the function threw — neutral default behavior. There is no registry, no config and no environment variables: everything an extension needs is to
lie a floor on the `sys.path` of the launching process.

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

## 2. The `claude_session_ext_*` family — session panels

| Function | contract | Without an extension |
|---------|----------|----------------|
| `agents_working() -> list` | background work per session: `[{owner, motor, queued, name/session/title/question}]`; `owner` — `card:<id>` or a human's key; `None` in the answer — the host is unavailable, the "background" column is not shown at all | the "background" column is empty |
| `calibrate(session_id) -> dict` | a `rate_limits` snapshot of this account (window, reset hours) for the window column | `window_pct` — `None`, without exact calibration |
| `savings_weights() -> dict` | a delta to the basket's base weights (`claude_session_tokens`) | only Clacoto's base weights |
| `harness_label() -> str` | the caption of your background in the "background" column | "background" |
| `agent_badge(agent) -> str` | a work badge in the table row | a gray plate with the motor's number/letter, "waiting for an answer" — an orange `?` on top of the plate |
| `agent_tip(agent) -> str` | a hover tip, HTML | `<html><b>N</b> · …` blindly |

## 3. The `claude_hook_ext_*` family — hooks

| Function | contract | Without an extension |
|---------|----------|----------------|
| `pause(session_id) -> list` | unpin background work that the session waits an answer from (a `g =` pause); return the names of the unpinned — they will land in the model's `additionalContext` | "nothing to unpin", the pause only sets a mark |
| `awaiting(session_id) -> bool` | a Stop gate: the session waits background under a live waiter — the turn can be released, the waiter will wake it | the turn is held on its own grounds (goal, plan, wakeup) |
| `journal(session_id) -> str` | the session's journal file, when the hook input did not bring `transcript_path` (the path bridge does not give it); `claude_hook_transcript_rows` knows how to read it, `.jsonl.zstd` included | "no history today": the gates that look at edits stay silent |

## 4. Rules for an extension

* Do not throw outward: the caller catches everything, but falling — is not the contract. A hook is a process for
  a second; do not slow the panel with an expensive call.
* Do not pull from the clacoto layer anything except the public constants and functions listed
  in the contract. The reverse direction is allowed: an extension may import clacoto.
* The module name — with the family prefix and the harness name: `claude_session_ext_<name>`. There may be several
  modules of one family: list results are concatenated, badges — the
  first non-empty is taken, `awaiting` — "at least one true".
* Panel tests silence discovery (`monkeypatch.setattr(<mod>.claude_plugin_ext,
  'claude_plugin_ext_modules', lambda prefix='': [])`): otherwise the plugin floor from `conftest`
  will mix its answers into bare Clacoto's tests. Your extension tests live with the plugin.

```bash
PYTHONPATH=. python3 -m claude_plugin.claude_plugin_ext            # what was found on sys.path
pytest <plugin-directory> -q                   # extension tests — in the plugin's repository
```