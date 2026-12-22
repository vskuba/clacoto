# config_channel — the ledger of paths and ports each layer owns

> `config_channel` turns the env registry and explicit rows into one ledger: each path or port
> has one owner and one zone. The `code_eco` guard reads the same rows, so a hard-coded literal
> of another zone's channel is a finding rather than a declaration.

Search: channel registry, declared paths and ports, config_channel ledger, extension channel declaration, cross layer channel lookup

## 1. What it is for

Take this page when a path or port is shared between layers and you need the owner, the zone
and the declaration that justifies the literal. The env half is
[config_env.md](config_env.md); the guard that consumes the ledger is `code_channel`.

## 2. Commands

```bash
PYTHONPATH=src:. python -m clacoto_tools.config_.config_channel
PYTHONPATH=src:. python -m clacoto_tools.config_.config_channel --repo PATH
```

`config_channel_records(root='')` returns the full ledger; `config_channel_repo(root='')`
returns only what one repository declares; `config_channel_format(channels)` renders it.

## 3. How it works

A channel enters the ledger three ways: an explicit row of `CONFIG_CHANNELS`, a path or port
derived from an env record whose default is a path or digits, or an explicit `channels` key in
a repo declaration or a `clacoto_env` registration. Every record carries a `zone` — `core`,
`tool` or `plugin` — except a base record derived from an env row, whose zone is empty until
the guard fills it from the owner's package; records also carry the owner, whose head is the
guard's input. A literal in one zone naming a channel owned by
another is a cross-layer reach; the ledger files themselves are exempt because they are the one
place the names live as data.

## 4. Known problems

1. **A literal is flagged as another zone's channel** — ask the owner's registry instead of
   repeating the path, port or env name; only the ledger file may carry the literal.
2. **A repo's channel is missing** — check the declaration's `channels` key and that its
   `clacoto_env` entry point imports; `--repo PATH` shows what was discovered.
3. **A port is derived from an env default** — the default must be digits; a non-numeric default
   declares no port, so add an explicit channel row if the port is real.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          5eed857d
config_channel 3b910d8b
-->
