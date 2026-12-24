# Deploy env — list old plugin environments and move them to the trash by hand

> A finished plugin environment is never removed by a release or a session start. This
> command lists every generation with its version, state, size and date, and `--apply` moves
> only the old ones; the trash keeps enough information to put them back.

Search: old plugin environments list, move old release environments to trash, deploy env apply,
keep current previous newest two, unknown environment named move, plugin venv cleanup command

## 1. Purpose

`deploy_env` is the one command that removes a finished environment, and it only moves to the
trash: current, previous, the two newest older listed generations and any environment a live
process uses never move. A directory without a release list is listed `unknown` and moves only
when named. The release (`claude_plugin_venv_release_cleanup`) and the session build
(`claude_plugin_venv_sync`) only report old environments or clear their own unfinished
leftovers; neither removes a finished one. Its tests are `deploy_env_test` and
`deploy_trash_test`.

## 2. Commands

```bash
cct deploy_.deploy_env
cct deploy_.deploy_env --apply
cct deploy_.deploy_env --apply <environment-name>
```

Without arguments the command lists every generation under `<data>/venvs/` with its version,
state (`current`, `previous`, `used by a process`, `old` or `unknown`), size and date.
`--apply` without names moves the old environments; with names it considers only those names
and is the only way an `unknown` environment moves. `--trash-dir` names the freedesktop Trash
directory, `--data-dir` and `--claude-home` select the runtime folder. Any fault — a link
that cannot be read, a process table that cannot be read or a held build lock — stops moves.

## 3. How it works

The classification reads the current link, the current release list's `previous`, the matching
release list and active stamp of each directory, and the live process table through `/proc`.
The two newest older listed environments are protected after sorting by modification time; a
live process names its environment from its command line, environment or mapped files. Before
each move the command reads the process table again, so a generation that became live stays.
The move is shared with the plugin cache: `deploy_trash` tries `gio trash` with the Trash
`XDG_DATA_HOME`, then writes `files/<name>` and `info/<name>.trashinfo` itself with the original
path and deletion time; an explicit trash on another disk without `gio` is refused. The
freedesktop restore information lets the environment be put back at its old path, where its
interpreter still works.

## 4. Known problems

- The command never deletes; a restored environment must be moved back to its old path from
  the trash. A venv moved to another path is not usable because its scripts keep the old path.
- A held build lock or unavailable process table moves nothing; a release reports the old names
  and sizes but does not call this command itself.
- A named environment moves even when it is one of the two newest older listed ones.
- The two newest older listed generations are still shown as `old`; without a name they are not moved
  until newer old generations push them past the protected pair.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          33f51948
deploy_env    6b51faf2  unverified
deploy_env_test 1c0dc3b1  unverified
deploy_trash  7f407343  unverified
deploy_trash_test 8e154a38  unverified
-->
