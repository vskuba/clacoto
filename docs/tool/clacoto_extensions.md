# clacoto_extensions — what the base finds installed, and what it promises to keep

> The public seam of the base: one API level, the frozen names an extension may import, and
> the discovery of `clacoto.extensions` registrations. The base names no extension; a broken,
> old or incompatible registration is skipped with a reason, never a crash.

Search: base API level check, frozen names an extension may import, discover installed extensions, extension version mismatch, skipped extension reason

## 1. What it is for

Take this page when you **write an extension** (what may I import, what do I declare), or when
you **diagnose a machine** (which extension was found, which was skipped and why). The
registration fields themselves are documented in
[../rule/extension_contract.md](../rule/extension_contract.md); the per-repo semver and the
bump rule are in [../rule/ecosystem_versioning.md](../rule/ecosystem_versioning.md).

## 2. Commands

| Task | Command |
|---|---|
| the API level and every frozen name | `python -m clacoto.clacoto.clacoto_api` |
| what is discovered as an extension | `python -m clacoto.clacoto.clacoto_extensions` |
| the installed versions and verdicts | `python -m clacoto.clacoto.clacoto_versions [--json]` |
| the same through the project launcher | `cct status [--json]` |
| a compatibility check from an extension | `clacoto_api_check(MIN_API_LEVEL, 'my-extension')` |

`clacoto_api_check(level, name)` answers `''` when the installed base is compatible, else one
clear line naming what to update; call it at session start, print the line, never crash. The
generated list of frozen names is [../reference/api_names.md](../reference/api_names.md).

```bash
python -m clacoto.clacoto.clacoto_extensions
```

## 3. How it works

`CLACOTO_API_LEVEL` and `CLACOTO_API_NAMES` live in `clacoto_api.py` and move together: a new,
removed or renamed public name, or a changed signature or guaranteed behaviour, bumps the
level; a bug fix does not. The precheck `api` check stops an edit to the names without the
bump. An extension declares `min_api_level` (and optionally `min_base_version`) in its
registration; discovery skips a registration whose requirement exceeds the installed base and
keeps it in `clacoto_extensions_report()` with its reason — `cct status` prints it. The
`contract` field versions the registration schema separately.

Discovery reads the pip entry-point group `clacoto.extensions` and, in plugin mode, the
enabled clacoto-dependent Claude Code plugins; the pip registration wins a duplicate name.
It is failure-soft: a missing, broken or throwing entry point degrades to "not present". Of
the declared fields the base consumes `tool_roots`, `usage_signals`, `retro_channels` and
`console_scripts`, `console_reads` (the words after which its command only looks); wiring `hooks_floor`, `scripts_floor` and `skills` stays the extension's
side. `clacoto_extensions_installed()` reads the same group's distribution metadata without
loading any registration and returns `{id, version}` rows sorted by id — the add-on inventory the
stats model carries. `clacoto_versions` also reports the `clacoto-tools` distribution: its version, the
range the core declares and whether it fits; a mismatch is one honest line, the exit code
stays `0` — status informs, it does not block.

## 4. Known problems

1. **An extension is installed but absent from discovery** — its `min_api_level` or
   `min_base_version` exceeds the base, its entry point does not import, or its `contract` is
   not `1`. `cct status` prints the skipped registration and the reason.
2. **A plugin-mode extension is invisible under the hook interpreter** — a plugin cache has
   no pip metadata; it must carry its registration in the manifest's `clacoto` block or its
   sidecar. The pip route and the plugin route are merged by name; the pip entry wins.
3. **`cct status` reports a mismatch but exits `0`** — by design: a status command informs,
   and the machine may still work. Read the line, update the base or the extension.
4. **A frozen name moved and the extension broke silently** — the names list is the contract;
   the precheck `api` check requires a level bump, but an extension that ignores the level can
   still import a removed name. Call `clacoto_api_check` at session start and pin
   `min_api_level` to what you really use.
5. **Two extensions register the same name** — the pip registration wins; a duplicate in the
   same source is skipped. Remove the stale registration rather than relying on order.
6. **`clacoto-tools` is missing or out of range** — the core declares `clacoto-tools>=1.0,<2`;
   an installed pair outside that range is reported, and a missing distribution is reported as
   missing, not hidden. Install both halves from the same release.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          fba53f83
clacoto_api   750a5cc4
clacoto_extensions 40688ad6
clacoto_versions 95bd4f37
-->
