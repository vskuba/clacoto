# clacoto_alias — the registry of deprecated names and their removal dates

> One row for every old name the layer still answers to: the old name, the canonical
> replacement, where the old name still lives, when it landed and after which date it may go.
> The page [../reference/alias_registry.md](../reference/alias_registry.md) is generated from
> the registry; the precheck and the linter gate the tree against it.

Search: deprecated name lookup, alias removal date, old import path registry, generated alias page, check alias docs drift

## 1. What it is for

Use the registry to answer three questions: **is this old name still supported?**, **what is
the canonical replacement?**, and **when may this bridge be removed?** Do not add a plugin's
own old name here: a plugin registers its rows in its own repository with the same
`DeprecatedAlias` shape ([../rule/extension_declarations.md](../rule/extension_declarations.md)
§3). Env and path rows are derived from their owners (`config_env`, `clacoto_tools.path`),
never copied into this module.

## 2. Commands

| Task | Command |
|---|---|
| the whole generated page | `python -m clacoto.clacoto.clacoto_alias --docs` |
| check a committed page for drift | `python -m clacoto.clacoto.clacoto_alias --check docs/reference/alias_registry.md` |
| the row for one old name | `python -m clacoto.clacoto.clacoto_alias --of <old-name>` |
| the rows as data | `PYTHONPATH=src:. python -c "from clacoto.clacoto.clacoto_alias import clacoto_alias_rows; print(len(clacoto_alias_rows()))"` |

From Python the readers are `clacoto_alias_of(old, kind='')`, `clacoto_alias_rows(kind='')`,
`clacoto_alias_warn(old, new, kind)`, `clacoto_alias_page()`, `clacoto_alias_page_drift(path)`,
`clacoto_alias_sites(path, root)` and `clacoto_alias_expired(today='')`. The precheck `alias`
check fails on a past `remove_after` and on a page drift; `code_lint` kind `alias_use` stops
a new use of an old name.

```bash
python -m clacoto.clacoto.clacoto_alias --docs
```

## 3. How it works

The module holds the base registry as data and derives env rows at call time from
`config_.config_env` and path rows lazily through `clacoto_alias_path` from the installed
`clacoto_tools.path`. A row has
a `kind` from `function`, `module`, `cct-command`, `env-var`, `hook`, `entry-point`, `layout`
or `constant`, and a `remove_after` date naming the event the removal waits for — never a
bare calendar date. The reader seams warn once per old name per process on stderr; the warning
is silent under `CLACOTO_USAGE_PROBE` and under pytest unless `CLACOTO_ALIAS_WARN` asks for it.
The generated page and the precheck read the same rows, so the table and the gate cannot
disagree.

## 4. Known problems

1. **The page is edited by hand** — the next `--check` (and the precheck) reports drift. Change
   the row in `clacoto_alias.py`, regenerate with `--docs`, and commit both.
2. **A row's date has passed** — the wall fires: remove the alias and the row, or push the date
   with a reason written into the note. Never empty the date to make the finding disappear.
3. **A plugin's old name is missing from this page** — by design: plugin rows live in the
   plugin's repository and are held by its own suite. The base page answers for base rows only.
4. **No warning is printed for a known old name** — under a probe, a test, or a pip install
   whose import path differs, the warning is suppressed or the row is derived only when
   `clacoto_tools.path` is importable. Check with `--of`; a wheel without `path` has no path rows.
5. **The same old name appears twice** — the base row and a derived env/path row are one
   registry; `--of` resolves exact first, then env, then path. If two kinds genuinely collide,
   fix the registry, not the page.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          be6bcc3e
clacoto_alias 70a540ea  unverified
clacoto_alias_path 92d4ba22  unverified
-->
