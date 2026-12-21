# JSON state over `setting_`: defaults poured in, `dynamic=1` remembers

> Everything a round remembers between ticks (the schedule: whether the thing is active, the shifts,
> the last run and why it did not happen) — one `setting` row with JSON.
> Bare `setting_get` is silent about this: the value is a string, each domain invents
> the defaults by hand, `dynamic=1` is forgotten — and a person's state crawls
> onto the settings page. `setting_state(key, defaults)` parses and tops up;
> `setting_state_patch(key, patch)` edits over the state and writes with `dynamic=1`;
> `setting_state_clear(key)` removes it. The tool — `clacoto_tools/setting_/setting_state.py`,
> CLI: `python3 -m clacoto_tools.setting_.setting_state read|patch|clear <key>`.

## 1. One acceptance, not one per domain

Read → parse JSON (say so in words if it is not JSON) → top up with defaults →
give a dict; a patch — over the state, a write — with `dynamic=1`. What remains for the rounds
is their own work: what a day and a shift mean, what counts as state — that is the domain,
not the layer.

```python
state = await setting_state('photo.search.schedule', {'enabled': False})
state = await setting_state_patch('photo.search.schedule', {'enabled': True})
```

## 2. How state differs from a setting

A human edits a setting from the "Settings → Values" page; the state is edited by
code (counters, the last run, chosen sets), and there is nothing for a human to edit there —
so the row is written with `dynamic=1` and is not shown on the page.
A setting is fixed from the UI, the state — only by editing the row in the database, and that is always
someone else's page.

## Pitfalls

- **no row — not an error, but a fact**: one answer — the defaults in full; a round
  without a row lives by the defaults, and does not fall on a `KeyError`.
- **not a JSON object in the row** — a ValueError with text: the domain keeping the
  state is obliged to see that someone put something other than an object in there, not silence.
