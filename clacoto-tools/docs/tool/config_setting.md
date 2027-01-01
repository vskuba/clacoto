# Config setting — the machine settings store, channel registry, and retro settings shape

> One sparse settings file with validation, env precedence, etags, and one registry of owned paths and ports.

Search: one settings store for the machine, settings etag conflict, channel registry owner of path and port, retro channel settings, quiet hours settings

## 1. What it is for

`config_setting` owns the registry of settings and the sparse JSON file
`~/.config/clacoto/settings.json`. It provides `config_setting_get`, `config_setting_state`,
`config_setting_set`, and `config_setting_reset`. Precedence is env over setting over default.
Writes are all-or-nothing, validated, locked, and checked against the caller's etag.
Each row carries the words and the place the settings page shows: `label` (the full name in
the details), `short` (the left-list label, empty means `label`), `help`, and `tab`/`group`/
`order`; `config_setting_state` returns them with every row, and the page tabs and groups are
the contract in `CONFIG_SETTING_PAGE_TABS` and `CONFIG_SETTING_PAGE_GROUPS`.

`config_channel` is the registry of paths and ports owned by each layer ([config_channel.md](config_channel.md)). `config_retro` owns the
settings shape for retro channels and quiet hours, and the create-maturity thresholds,
including `loop.create_chain_days`: the different days a repeated chain must run on to
become a new-tool decision of its own.

The registry reads the universal tools' own `SETTINGS` directly from the same package through a
lazy import, so those rows work without installed metadata or a checkout around them; the core
and add-ons register through `clacoto.settings` or a plugin sidecar.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_channel
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_channel --repo PATH
```

For the settings store, call the functions from Python:

```python
from clacoto_tools.config_.config_setting import (
    config_setting_get, config_setting_state, config_setting_set,
)

value = config_setting_get('tests.slots')
state = config_setting_state()
result = config_setting_set({'tests.slots': 3}, who='operator', etag=state['etag'])
```

`config_channel` prints the ledger of channels; `--repo PATH` prints the declarations of a repo.

## 3. Worked example

Read the current settings state, then change one value with the etag it returned:

```python
from clacoto_tools.config_.config_setting import config_setting_get, config_setting_set, config_setting_state

state = config_setting_state()
print(state['etag'])
print(config_setting_get('tests.slots'))
config_setting_set({'tests.slots': 3}, who='operator', etag=state['etag'])
```

If another writer changed the file between the read and the write, the set is refused as a
conflict. Read the state again instead of retrying blindly.

## 4. Known problems

- An env value shadows the file. An env value that does not parse is ignored and reported as
  `env_invalid`, not silently trusted.
- A stored value outside the row's bounds is reported as invalid and reads fall back to the
  default. Fix the stored value rather than relying on the fallback.
- The file is sparse: only values differing from the default are stored. A fresh machine has no
  file.
- Unknown keys survive uninstall. The state lists them as orphaned, and a reinstall finds them.
- `config_channel` is a declaration ledger. The guard that reads it lives in the core; the
  registry itself does not enforce ownership.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          404e6177
config_retro  b39a85c3
config_setting 5db66a35
settings      ff6de368
-->
