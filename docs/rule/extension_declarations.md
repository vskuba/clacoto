# Extension declarations — env variables, channels, deprecated names and service records

> Four declarations travel in an extension's own repository: the environment variables its
> tools read, the paths and ports it owns, the old names it still answers to, and the services
> it runs. The base learns them without naming the extension.

Search: extension env variables declaration, env.json repo file, channel ledger extension paths ports, extension deprecated alias rows, service record declarations, clacoto.services entry point

## 1. Environment variables

A graduated tool reads variables the base never names. An extension declares them two ways.

**Entry points.** The standard entry-point group `clacoto_env` — one entry point resolves to a
sequence of `ConfigEnvVar` records (`clacoto/config_/config_env.py` — exact names and `*`
families), or to a callable returning one.

**Repo file (a plugin plugged in by path).** An extension that is not a pip package — checked
out by path and without `pyproject.toml` — has no entry points to register, so it declares its
variables in a committed **`.clacoto/env.json`** at its repository root: a JSON list of
`{"name", "purpose", "default", "secret", "owner"}` records (`*` families allowed; a name is an
exact name or a family, the same two kinds as in the base registry).

The lint passes the root it lints to `config_env_known`; the lookup starts there, walks up to
the repository boundary (a folder holding `.git`), and reads the first file it finds —
`.clacoto/env.json`, falling back to `clacoto.env.json` at the tree root. The fallback exists
because some repos gitignore `.clacoto/` whole (for `dsh.json`/`.env`): the *declaration* must
travel in commits, unlike those machine files. A repo with a folder-wide ignore line allows
just the declaration with `!.clacoto/`, then `.clacoto/*`, then `!.clacoto/env.json` (in that
order — git cannot re-include a file under an excluded directory); with the setup guards
(which ignore exactly `.clacoto/.env` and `.clacoto/dsh.json`) the file commits as is. A broken
or malformed file, like a broken entry point, declares nothing — failure-soft, cached per root.

`config_env_known` consults the base registry first and the extension slices after it, so the
env lint (`code_lint`, the precheck `env` gate) knows the extension's variables when linting
the extension's own repo — with no extension name in the base. The committed docs page
(`clacoto-tools/docs/reference/env_registry.md`) stays the base registry alone;
`python -m clacoto_tools.config_.config_env --extensions` prints what the installed plugins
declare, `--repo PATH` what the repo at PATH declares. See [../rule/env_config.md](../rule/env_config.md).

## 2. Paths and ports

Rule 9 says a file on disk or an HTTP port is a dependency like an import: one owner declares
the name, consumers ask. The ledger is `clacoto_tools.config_.config_channel`; the guard is
`clacoto.clacoto.code_.code_channel`, run as the precheck `channels` line. No extension name
lives in either: the guard judges whatever is **declared**, and a declaration reaches it three
ways —

* **the base ledger**: `CONFIG_CHANNELS` names the layer's state folders (journal, report
  cache, config home); an env row whose name ends in `PORT` and whose default is digits
  declares a port, and a `~/…` path default declares a path — one place holds the value, the
  `owner` column says who answers for it (`clacoto-tools/docs/reference/env_registry.md` stays
  the same one registry for names).
* **the repo declaration file** (§1): an extension's `.clacoto/env.json` is read by the same
  derivation — declaring `CLACOTO_<DOMAIN>_PORT` with a default *is* declaring the port
  channel — and the file may also be an object `{"vars": [...], "channels": [...]}`, the
  explicit rows being `{"kind": "path"|"port", "name", "purpose", "owner"}`. A plain list
  keeps declaring variables, so every existing file reads unchanged. The pip route is the same
  `clacoto_env` registration carrying a `channels` key.
* **the installed-plugin registry**: a scan of one repository sees the declarations of the
  other plugins on the machine through `installed_plugins.json` (the file already routes the
  plugin floors) — read-only, failure-soft, self skipped. A plugin that declared nothing still
  owns its state folder: the first folder under `~/.cache/<name>/` (or config/state/share)
  that matches an installed plugin is treated as that plugin's channel by shape.

**The verdict is directional, like the rules themselves.** Inside the base: a universal-tool
file naming a core-owned path is the non-import twin of the tool→core import reach (rule 2); a
plugin repo naming a core folder of the base is rule 3/9 (ask, don't copy); the base naming a
plugin's folder is rule 6; plugin↔plugin is rule 5. Tool-owned folders are shared ground —
rules 1–3 let everyone use tools. The ledger files themselves are exempt by design: the
registry is exactly the one place where every layer's names live **as data**, and a
declaration is not a consumer hard-coding; anywhere else the literal is a finding — `stop` on
a new/changed line, `look` on existing debt (the `code_deps` split). A deliberate foreign
literal (a test pinning another layer's wire format) carries a `# channel-owner: why` mark on
its line and stays visible in the source instead of hidden in an allow-file.

## 3. Deprecated names

An extension that ships a deprecated name (an env fallback, a re-export, a constant it still
answers to) registers a row for it **in its own repository**, through the base's one alias
shape: `clacoto.clacoto.clacoto_alias.DeprecatedAlias` with its kind vocabulary
`CLACOTO_ALIAS_KINDS` — both frozen surface names
([../reference/api_names.md](../reference/api_names.md)), so the import rides the public face.
The row carries the old name, its replacement, a `kind` from `CLACOTO_ALIAS_KINDS`, a `where`
relative to the **plugin's** root, the date the rename landed (`since`), the date past which
the bridge may go (`remove_after`) and a `note` naming the removal event — the same columns
`docs/reference/alias_registry.md` shows for the base's own rows. The registration lives beside
the code that reads the old name, the way an extension declares its variables next to its
tools (§1):

```python
# the plugin's extension module
from clacoto.clacoto.clacoto_alias import DeprecatedAlias

def extension_alias_rows():
    """The deprecated names this plugin still answers for."""
    return (DeprecatedAlias('OLD_ENV_NAME', 'NEW_ENV_NAME', 'env-var',
                            'hooks/.../gate_x.py:76', '2026-12-12', '2027-02-15',
                            'remove once the host settings drop the old key'),)
```

**Who holds the row.** Rule 6 keeps every plugin name out of the base's registry — a folded
foreign row would also break the base's own gates: the precheck `alias` check resolves each
row's `where` against the checked-out tree and walls each passed `remove_after`, so a plugin
path in the list would stop the base over another repository's debt. The base's readers
(`clacoto_alias_rows`, `clacoto_alias_expired`) and the generated page therefore stay the base
registry alone — identical with or without an extension installed, as
`clacoto-tools/docs/reference/env_registry.md` is (§1). The **plugin's own suite** holds its
registry to the same properties: a valid `DeprecatedAlias` shape, a `kind` from the base's
vocabulary, a `where` that still names a live line in the plugin's tree, and a `remove_after`
that has not passed (the wall, judged at test time). The first registered row is
`clacoto-patterns`' `CLACOTO_PLUGIN_DESIGN_REVIEW`.

**No discovery hook yet, deliberately.** An entry-point group would let the base fold these
rows into `clacoto_alias_of` at run time — but nothing is pip-installed on this machine's
runtimes (the install bridge of [extension_contract.md](extension_contract.md) §2 is a pending
event), so a hook would read an empty list while adding a schema to hold. The row *shape* is
the stable seam: when a real reader arrives, the group and the fold land then, and no plugin
rewrite follows.

## 4. Service records

A service is declared once in the package's `service_/service.py` as a frozen `ServiceRecord`
([`pattern_service.md`](pattern_service.md)). Installed packages expose those records through the
standard entry-point group `clacoto.services`; the one spelling of an entry point is
`<package>.service_.service:SERVICES`, where `SERVICES` is a list of `ServiceRecord` objects.
The lint reads that same module and the release tool reads the same entry point with
`systemd_service_record_discover`. There is no repo file and no second written copy of the
record: all packages live in one runtime environment.

Discovery returns `{'records': [...], 'errors': [{'package', 'reason'}]}`. A package whose entry
point is misspelled, does not load, or is not that list is in `errors`; the release tool decides
what to do instead of treating the missing service as healthy.


## 5. Why

A name is declared where its owner can change it: env keys, paths and ports belong to the
extension that reads them, so the base must not hard-code them. Keeping the declaration in
the extension's repo lets the extension rename or remove a channel without editing the base,
and lets the guard point at the one owner when a literal appears elsewhere.

## 6. Example

❌ The base hard-codes `~/.cache/my-agent` in a module.
✅ The extension declares the path in `.clacoto/env.json`; the base reads it through
`config_channel` and the guard accepts the declared literal.
