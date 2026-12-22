# clacoto_machine — the once-per-plugin-version refresh stamp

> A plugin update replaces its read-only cache but not the machine pieces installed outside
> it. The stamp answers whether those pieces are older than the plugin, and the refresh claims
> the work once per new install — at most once, failure-soft, never blocking the session.

Search: plugin version refresh stamp, machine pieces refresh, once per install refresh, plugin git commit stamp, idempotent background refresh

## 1. What it is for

Take this when a plugin has pieces outside its cache (a status-line script, a systemd user
unit, a venv, a bridge hooks file) and a SessionStart hook should refresh them after an update.
The base owns the stamp, the claim and the once rule; **what** to refresh is the extension's
installer, passed as `refresh` or `command`. The command below only prints the stamp; it does
not refresh.

## 2. Commands

| Task | Command |
|---|---|
| the stamp of an install | `python -m clacoto.clacoto.clacoto_machine /path/to/plugin` |
| the stamp from Python | `clacoto_machine_stamp(plugin_root)` |
| claim and run a refresh | `clacoto_machine_refresh(plugin_root, stamp_path, refresh=…, command=…, name='…')` |
| the detached child (internal) | `python -m clacoto.clacoto.clacoto_machine --run-child …` |

`clacoto_machine_stamp(plugin_root)` returns `<version>@<sha>`: the manifest version plus the
install's commit from the plugin registry's `gitCommitSha`; a dev checkout without a registry
entry falls back to `git rev-parse HEAD`. `clacoto_machine_refresh` compares that stamp with
the one stored beside the plugin's data directory, and only when it differs claims the refresh
with a lock, runs `refresh` or spawns `command`, and records the outcome.

```bash
python -m clacoto.clacoto.clacoto_machine /path/to/plugin
```

## 3. How it works

The stamp is claimed **before** the work, so a refresh happens at most once per new version
even if the work crashes. A failure is recorded and reported, never raised; a failed synchronous
`refresh` is not retried until the version or the install commit moves, while a failed
background `command` is retried after a 60-second cooldown. A session still open on an older
version answers `superseded` and does not refresh, so an old session cannot roll the machine
back. The lock is `O_EXCL`; an abandoned
lock older than the stale age is cleared. Two lands with the same version share a cache
directory name, which is why the commit is part of the stamp; the registry match is by
`installPath`. The child writes the final record and releases the lock.

## 4. Known problems

1. **`--help` prints `(unknown)`** — the CLI takes the plugin root as its first argument and
   treats `--help` as that root. Pass the path; `--run-child` is the only flag it parses.
2. **The stamp does not move after an update** — the registry has no `gitCommitSha` for this
   `installPath` and the cache is not a git checkout, so the sha is empty. Reinstall through
   the plugin marketplace or pass a root whose registry entry is present.
3. **A failed refresh is not retried** — true for the synchronous `refresh`: the stamp was
   claimed before the work, so fix the cause and bump the version (or reinstall a new commit);
   the next claim sees a new stamp. A failed background `command` retries after a minute.
4. **The refresh runs in every session** — the stamp record is stored beside the plugin's data
   directory; if that directory is not writable or is a fresh temp home each session, every
   session claims again. Check `stamp_path` and the data directory.
5. **The stamp has no commit part without git metadata** — a dev checkout without a registry
   entry uses `git rev-parse HEAD`; with no git metadata the sha is empty, so same-version
   edits are invisible. Use a real install when you need the commit part.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          91899ccc
clacoto_machine 1991b1e9
-->
