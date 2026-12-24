# Plugin venv — version-aware environment from the pinned export

> The plugin cache is replaced on update while the data directory survives. This module
> stamps the venv with the plugin version, the pinned requirements and the tools sources,
> builds a fresh generation beside the old one, probes it, and switches `venvs/current`
> only after the probe passes.

Search: plugin venv, version-aware venv sync, pinned requirements install, plugin venv import probe

## 1. Purpose

`scripts/claude_plugin/claude_plugin_venv.py` keeps the data-directory virtualenv in step
with the installed plugin. It is stdlib-only because the launcher runs on bare `python3`.
The freshness stamp is `<manifest version>@<digest>`: the manifest version comes from
`.claude-plugin/plugin.json`, the digest is the sha256 of `requirements-pinned.txt` (or the
unpinned floors when an older cache has no export), folded with a digest of the
`clacoto-tools` member's `pyproject.toml` and `.py` sources when that member exists. A
plugin update, a regenerated lock or a tools-only change therefore moves the stamp.

## 2. Commands

```bash
PYTHONPATH=src:scripts:. python3 -m pytest scripts/claude_plugin/claude_plugin_venv_test.py
PYTHONPATH=src:scripts:. python3 -c 'from claude_plugin.claude_plugin_venv import claude_plugin_venv_sync; print(claude_plugin_venv_sync())'
```

The second command is the explicit sync: it may create a missing venv and wait for another
build, except that once any release list exists it refuses because the release owns the
environment. Hooks and interpreter starts call `claude_plugin_venv_ensure`, which never builds
and never waits.

## 3. How it works

### 3.1 Stamps and generations

`claude_plugin_venv_stamp` combines the manifest version with the requirements digest.
`claude_plugin_venv_stamp_compare` compares dotted numeric versions: an old plain hash is
older than any versioned stamp, and at equal versions a different digest counts as newer.
`claude_plugin_venv_stamp_read` prefers the active versioned venv's
`.clacoto-plugin-stamp`, falling back to the legacy `venv-requirements.sha256`.

Each stamp gets a real directory under `venvs/<stamp>`; `venvs/current` is the stable link,
switched atomically after a successful probe. A finished generation is never removed by a
release or a session build: the release cleanup only reports old ones with the command that
moves them to the trash, and a session build clears only its own unfinished directory and
stale `.current-*` temporary links. A release never gives its stamp a sibling name: it takes a
finished `venvs/<stamp>` when the checks in `rule/deploy_env.md` § 2 all pass (the report says
`reused` and how many packages were checked), or refuses with what differs and
`cct deploy_.deploy_env --apply <stamp>`, leaving the generation exactly where it is. When a
session build meets a finished generation at its target name, the new one gets a sibling
name. If more than four generations remain, one warning line is written to the install log. The old `data/venv` path stays valid: its `bin/python*` names are
dispatchers to the active versioned interpreter, and `bin/python-legacy` is the real base
interpreter for old `CLACOTO_PLUGIN_VENV_SYNCING` install/probe commands.

### 3.2 Install and probe

`claude_plugin_venv_argv_install` uses `uv pip install --python <venv_python> -q -r
<requirements-pinned.txt>` when `uv` is on PATH, otherwise `<venv_python> -m pip install -q
-r ...`; an older cache without the export falls back to `requirements-tools.txt`.
`claude_plugin_venv_tools_argv` installs the `clacoto-tools` member non-editably with
`--no-deps` from the plugin cache, and returns `[]` when the member is absent.
`claude_plugin_venv_argvs_install` returns the pinned export command followed by the tools
command. The shell-quoted form is `claude_plugin_venv_command_install`.

The probe runs `import clacoto_tools; import clacoto.text_.text_short` with
`CLACOTO_PATH_ROOT` set to the plugin root, the plugin floors on `PYTHONPATH`, and
`CLACOTO_PLUGIN_VENV_SYNCING=1`; the timeout is 15 seconds. Success is recorded only after
this probe passes. A failure never switches `current` and keeps the old working venv.

A release environment carries the core as a package, so its probe is `isolated`: the interpreter
starts with `-I` and without `CLACOTO_PATH_ROOT`. Sources beside it, on the caller's `PYTHONPATH`
or in the working directory, neither hide a broken environment nor break a good one.

### 3.3 Sync, ensure and failure lines

`claude_plugin_venv_sync(root, data, create_missing=True, ...)` is the explicit install or
refresh. It may wait up to `CLAUDE_PLUGIN_VENV_SYNC_WAIT_SECONDS` (120 s) for another
build's lock and up to `CLAUDE_PLUGIN_VENV_INSTALL_TIMEOUT` (900 s) for an install. Its
report is `{action, ok, stamp, line, error, log}` with action `current`, `synced`,
`created`, `failed`, `running`, `newer`, `absent`, `release` or `skipped`. An older plugin
root never replaces a newer installed venv; it keeps the newer one and reports the reload
line (ensure speaks it at most once).

**First installation versus release ownership.** Session sync is the first-install path:
nothing in the data directory can work yet and no release list exists. It copies non-pinned
distributions from the current generation (if any) and the legacy `venv/` into the new
generation and verifies their imports before switching; that is the only place packages
outside the release list survive. The reason is that those packages predate any release list
and nowhere else keeps them. As soon as a release list appears — failed or rolled back counts
too — the release owns the environment: when a working active release environment names the
same plugin version, `claude_plugin_venv_sync` returns `action='current'`; otherwise it returns
`action='release'` without building, copying or switching, and
`claude_plugin_venv_refresh_start` returns False. The release builder
(`claude_plugin_venv_release_build`) installs only the release list and never copies
packages from a previous or legacy venv.

`claude_plugin_venv_ensure` never builds, waits or spawns; it may take the build lock without
waiting when a current venv needs legacy-dispatcher repair. A working venv is used at once
even when its stamp is newer, older or different; a different stamp returns
`stale` (with at most one update-command line) or `newer` (with at most one reload line),
except that a working current release environment for the same plugin version returns
`current` silently. A missing venv is `absent`, left to SessionStart's background build; when there is no
working venv and the root may not write the data directory, the result is `skipped`. A root may
write only when it is the installed copy named by `.claude/plugins/installed_plugins.json` or
when `CLAUDE_PLUGIN_DATA` is set explicitly; otherwise the data directory stays untouched.

`claude_plugin_venv_failure_line` names the update command
`cct deploy_.deploy_ship <repo> --update` and the log `venv-install.log`; the stale,
read-only and failure lines never offer a `pip install` into the runtime environment. `claude_plugin_venv_degrade_say` speaks that line once per stamp through
the `venv-degraded.stamp` marker (a root that may not write the marker speaks it every time)
and clears the marker after a successful sync.
`claude_plugin_venv_refresh_start` starts one detached background builder for a brand-new
machine, only when no release list exists and no release lock is held; the
`venv-install.spawn` lock keeps concurrent starts to one. Other marker and lock files are
`venv-install.lock`, `venv-install.flock`, `venv-reload.stamp` and `venv-behind.stamp`.
Stale-lock age is 4 hours and the legacy pid grace is 5 seconds. The one-time stale line is
keyed by stamp, not by version.

## 4. Known problems

- A distribution carried over from the previous or legacy venv during first-install session
  sync that cannot be imported blocks the switch; the old working venv stays in charge and
  the fix line names the update command. Release builds never carry such packages.
- An older plugin copy keeps a newer venv and asks for a plugin reload; it does not
  downgrade the environment.
- `ensure` reports `stale` for a working venv behind the current root; it does not repair it
  automatically. Only the explicit sync or the first-install background build installs.
- A checkout that is not the installed copy and has no explicit `CLAUDE_PLUGIN_DATA` never
  writes the data directory, so its first build cannot start there.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ebe4eb9a
claude_plugin_venv 753239eb
-->
