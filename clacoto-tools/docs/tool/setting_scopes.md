# Settings in the database — the general row and rows scoped to a user or a node

> One `setting` table holds every configuration value; `setting_get`, `setting_set` and
> `setting_delete` address a row by the key plus the pair `(user_id, node_id)`, where an
> empty id means "the general row", not "any row".

Search: read a setting from the database, setting scoped to a user or a node, values stored as strings in settings, upsert a settings row

## 1. Purpose

`setting_.py` is how the program asks and remembers configuration: a general value for
everyone, a per-user override, a per-node override. Everything project-wide that is not
a secret — the timezone for `datetime_.py`, feature switches, prompts — lives here as
one row per (key, scope).

## 2. How to run

```python
from clacoto_tools.setting_.setting_ import setting_get, setting_set, setting_delete

zone = await setting_get('timezone', '+0')                # the general row
await setting_set('timezone', '+3', user_id=7)            # the override for user 7
await setting_delete('timezone', user_id=7)               # back to the general row
```

## 3. How it works

`setting_get(key, default, user_id, node_id)` selects by `key` and the scope condition —
`user_id IS NULL` for an empty id, `user_id = %s` otherwise — and answers `default` when
no row matches. `setting_set` upserts by hand: UPDATE first; when no row changed, a
SELECT decides whether to INSERT, because `rowcount` is also zero when the value
did not change. `setting_delete` runs the same scope condition; the scope columns make a
general row and a scoped row different rows that never shadow each other silently.

## 4. Known problems

1. **Values come back as strings.** `setting_set` stores `str(value)`, so a saved `1`
   or `True` returns as `'1'` — compare accordingly, and remember the `bool('0')` trap
   when converting back.
2. **An empty scope id is `IS NULL`, not a wildcard**: a call without `user_id` neither
   reads nor deletes a user's row.
3. **The hand-made upsert can still race**: two processes at the same moment can leave
   two rows, since a unique index over columns with `NULL` does not collide.
4. **`setting_delete` answers `True` even when nothing was there** — it does not tell
   "deleted" from "was already gone".
5. **A program-driven value should pass `dynamic=1`** in `setting_set` — that is how the
   state-on-settings pattern tells machine writes from human ones; see the
   `setting_state` page for that pattern.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8e7a926f
setting       878e71f5  unverified
-->
