# JSON state over setting: defaults poured in, dynamic=1 remembers — keep a round's state in one setting row with patching and writes

> Keep a round's state in one setting row as JSON, top up missing defaults, patch it, and write with `dynamic=1`.

Search: json state in setting row, defaults for state dictionary, patch state dynamic setting, state not shown on settings page, read state key with defaults

## 1. What it is for

A round remembers the schedule, whether the thing is active, the shifts, the last run, and why it
did not happen. `setting_state` keeps that in one `setting` row as JSON. Bare `setting_get` gives
a string, each domain invents defaults by hand, and `dynamic=1` is forgotten, so a person's state
crawls onto the settings page. `setting_state` parses, tops up defaults, and gives a dictionary;
`setting_state_patch` edits over the state and writes with `dynamic=1`; `setting_state_clear`
removes it.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.setting_.setting_state read photo.search.schedule --defaults '{"enabled": false}'
PYTHONPATH=clacoto-tools python -m clacoto_tools.setting_.setting_state patch photo.search.schedule --patch '{"enabled": true}'
PYTHONPATH=clacoto-tools python -m clacoto_tools.setting_.setting_state clear photo.search.schedule
```

The database is visible from the host on the published port; `MYSQL_HOST` and `MYSQL_PORT` are
named by the caller. `--defaults` and `--patch` take JSON objects.

## 3. One acceptance, not one per domain

Read, parse JSON (say so in words if it is not JSON), top up with defaults, and return a dict. A
patch is applied over the state and written with `dynamic=1`.

```python
state = await setting_state('photo.search.schedule', {'enabled': False})
state = await setting_state_patch('photo.search.schedule', {'enabled': True})
```

What a day and a shift mean, and what counts as state, is the domain, not the layer.

## 4. How state differs from a setting

A human edits a setting from the "Settings -> Values" page. The state is edited by code:
counters, the last run, chosen sets. There is nothing for a human to edit, so the row is written
with `dynamic=1` and is not shown on the page. A setting is fixed from the UI; a state is changed
only by the code that owns it. Manual correction means editing the row in the database, and that
is always someone else's page.

## 5. Worked example

Read a state that has no row yet, then patch one field:

```python
from clacoto_tools.setting_.setting_state import setting_state, setting_state_patch

state = await setting_state('photo.search.schedule', {'enabled': False, 'shifts': []})
updated = await setting_state_patch('photo.search.schedule', {'enabled': True})
```

The first call returns the defaults in full. The second merges the edited field over the current
state and stores the merged state with `dynamic=1`; fields not named in the patch stay as they
are.

## 6. Pitfalls

- No row is not an error. The defaults are returned in full, and a round without a row lives by
  the defaults.
- A row that is not a JSON object raises a `ValueError` with text. The domain must see that
  someone stored something other than an object, not get silence.
- `setting_state_clear` removes the row. A round then starts from defaults again.
- A patch is not a replacement. Fields not named in the patch stay as they are.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          67c0fa41
setting_state d370a246
-->
