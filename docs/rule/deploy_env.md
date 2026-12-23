# Deploy rules — environments: which exists for what

> Four environments live on one machine, and each has one job, one owner and one writer. The
> five rules behind them are `docs/rule/deploy.md`; the release steps are
> `docs/guide/deploy_ship.md`.

Search: environments on the machine and who writes each, project venv versus plugin venv, where the runtime environment lives on disk, which interpreter runs hooks and services

## 1. The four environments

```
 branch ──► land ──► release command ──► venvs/<stamp>  (new, checked)
 (own .venv)  deploy_integrate      deploy_ship § 3      │ switch
                                               ▼
                                         venvs/current
                     ┌────────────┬─────────────┼──────────────┬─────────────┐
                   hooks     cct (outside  board, status     services     dashboard
                              a project)
```

| Environment | What for | Who writes to it |
|---|---|---|
| **runtime** — the plugin data directory, `~/.claude/plugins/data/clacoto*/` | everything that runs on the machine: the core, all extensions, services | the release command (`guide/deploy_ship.md` § 3) and the update command (its § 8), nobody else |
| **project** — `<project>/.venv` | the tools and tests of that project, at the versions it pins | the project's owner |
| **development** — `.venv` of a checkout or of its worktree | writing and testing one repository | whoever works there |
| **landing** — created by `deploy_integrate` (`tool/deploy_integrate.md` § 2) | the test step of one landing | `deploy_integrate` |

## 2. Layout and switch (landed; the gaps live in `rule/deploy.md` § 4)

| Path in the data directory | Role |
|---|---|
| `venvs/<stamp>/` | one complete environment per release; never changed after its check passed |
| `venvs/current` | the link to the active one; replaced atomically |
| `venv/bin/python` | the stable address for hooks, units and scripts: a wrapper dispatching to whichever generation is `current` |
| `releases/<stamp>.json` | the release list of that environment and its result (`guide/deploy_ship.md` § 4.1) |
| `venv-install.log` | the output of the last build |

* **Stamp** — the core version plus a digest of the release list (`guide/deploy_ship.md` § 4.1),
  so a change in any package gives a new stamp even when the core version stays the same; in the
  monorepo the tools member's sources ride in the same hash, so a tools-only land re-syncs too.
  Today the freshness record is the stamp inside the active generation and the mirror
  `venv-requirements.sha256` beside `venvs/` — the name kept from the requirements-hash era.
* **One build at a time**, under an operating-system file lock: it disappears together with the
  process that held it. The older plugin versions left a lock file with a process number inside;
  a dead one never blocks or delays anybody and is cleared by the next build, a live one gets a
  bounded moment, after which the current environment simply keeps serving. The release lock
  is taken on the data directory itself (`ship.lock` only carries the holder): deleting the
  file mid-release cannot free a second release.
* **One owner of `current`.** The release command is the only writer of the link: once a
  release list is active, or a release holds its lock, a session hook never switches —
  it says the update command and leaves the link alone. Cleanup keeps the generation a
  running process started with, found from its command line, environment or mapped
  files (a start before the last switch makes it unknown, and unknown keeps every
  generation), not from the text `venvs/current` in its command line.
* **A hook neither builds nor waits, ever.** It runs on the environment in front of it; a build
  belongs to the release or update command. A working environment whose stamp is behind is used
  at once — no wait, no probe, no background build — and one line, said once per version, names
  the command that updates it (`guide/deploy_ship.md` § 8).
* **The one background build left is the first installation**: on a machine that has no
  working environment yet, the session start spawns a single detached builder, and concurrent
  starts collapse to it; the builder writes `venv-install.log`. After a build fails the old environment stays
  current and stamped old, and one line names the repair command and the log.
* **A build becomes `current` only after its check passed.** A failed build changes nothing
  except the log and one line with the command that repairs it.
* **A build contains only the release list.** Distributions absent from the list are absent from
  the new environment; nothing is copied from the previous or legacy venv. The copy of the list
  lives inside the environment and the active stamp names its generation.
* **A checkout of the same version but another commit never installs and never rewrites the
  stamp** from a session; the release or update command is what settles the digest.
* **An older plugin copy never replaces a newer environment.** Sessions opened before an update
  keep the old copy in memory; they say once that plugins should be reloaded.
* **The active and the previous environment are never cleaned**, whatever their age: the previous
  one is the way back (`guide/deploy_ship.md` § 11). Any generation a live process uses stays
  (checked through `/proc`); a finished one is removed only when unused and older than a day.

The legacy in-place `venv/` is read only as a discovery source and fallback address; the
versioned builder does not copy its packages.

### 2.1 The plugin copy is not the environment

Claude Code keeps its own read-only copy of every plugin (`~/.claude/plugins/cache/…`) and
changes it by `claude plugin update`. Switching `current` does not touch that copy, and the copy
cannot be switched back by the release command. So the two have separate duties:

| Part | Holds |
|---|---|
| the plugin copy | what Claude Code reads itself: the manifest, the hooks list, the launcher, skills and commands |
| the runtime environment | all Python code the launcher starts, the core included |

* The copy is updated in step 8 of the release, last: after the switch, restart and live check are green (`guide/deploy_ship.md` § 3).
* **A launcher works with the environment before it and after it.** For a moment at every
  release, the old copies run on the new environment. Step 5 checks the launcher of each
  installed copy against the new environment before the switch, so a copy that does not
  answer stops the release while the machine is still wholly old.

## 3. Which interpreter runs what

Hooks, services, the board and the status line run on `venvs/current/bin/python` of the runtime
environment, also when the session is open inside a project with its own `.venv`. The user's
own answer (`python` in the plugin settings, `CLAUDE_PLUGIN_OPTION_PYTHON`, or the legacy
`CLACOTO_PLUGIN_PYTHON` / `CLACOTO_PYTHON`) outranks it: the first executable one wins. After
those answers `hooks/hook.sh` tries the project's `.venv`, then `venvs/current/bin/python` in the
plugin's data directory (the legacy `venv/bin/python` wrapper after it), and only then bare
`python3` — the standard-library-only launcher is the last resort while there is no
environment yet. That is the one deliberate exception to rule 4, for repairs: the release does
not manage such an interpreter, so the check after the switch names it when it leads anywhere
else. The wrappers in `venv/bin` — `python`, `python3`, `python3.X`, whichever of them the link
layout carried — dispatch to whichever generation is `current`; what each one really was moves
aside under `python-legacy` / `python3-legacy` and stays a real interpreter there. So during a
build, and in any link layout, a wrapper never calls itself in a circle.

`cct` inside a project runs the project's tools, so there the project's `.venv` is right.
Every candidate is probed with `import clacoto_tools` before use; none passes — exit code 2 and
one install line instead of a traceback. The full search order is in the header of `bin/cct`.

## 4. Development and tests

* Each checkout has its own `.venv`; a worktree uses it or creates its own. Neither is ever the
  runtime environment.
* Code is run from the source tree with `PYTHONPATH=src:.`, not installed into a shared place.
* The landing tests an extension against the **current** default branch of the base, in an
  interpreter its profile names (`tool/deploy_integrate.md` § 2); it builds itself, so a stale
  checkout cannot turn the result green.
* An editable install (`pip install -e`) is allowed in these environments only.
* To see an unreleased change live, build a separate environment and start the service from it on
  a spare port.

## 5. Why

Four jobs, four environments: what runs on the machine must not drift with what someone is
editing, and each write must have exactly one owner — otherwise a stray `pip install` in a card
silently changes the hooks of every session on the machine.

## 6. Example

❌ `pip install` into `venvs/current` "just to try" — the next build of the same stamp skips the
directory, the pin list says otherwise, and nobody can tell which import broke.
✅ A scratch generation built by the release command on a branch's requirements, checked, then
switched; the previous one stays until you are sure.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          07901b4c
-->
