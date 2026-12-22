# Deploy rules — one runtime environment, five rules

> Everything that works on a machine — hooks, `cct`, the board, services, the dashboard — runs
> from **one runtime environment**, and only the release command changes it. The release steps
> themselves are `docs/guide/deploy_ship.md`; the environments and their layout are
> `docs/rule/deploy_env.md`. Where the code does not follow a rule yet, § 4 says so.

Search: one runtime environment per machine, who may change the runtime environment, release rules
why one environment not one per extension, what is not built yet in deploy

## 1. Five rules

1. **One runtime environment per machine.** It holds the core, every extension, the dashboard and
   the services, with one version of each package.
2. **Every release is installed into a new directory.** After its check passes, the `current`
   pointer switches to it; the previous one stays for the rollback
   (`rule/deploy_env.md` § 2, `guide/deploy_ship.md` § 11).
3. **Only the release or update command changes it.** Hooks, services and agent cards only use
   it (§ 2).
4. **Hooks and services run from it and from nothing else.** They never look into a project's
   `.venv` (`rule/deploy_env.md` § 3).
5. **Development is separate.** Cards and tests work in their own environments and never touch
   the runtime one (`rule/deploy_env.md` § 4).

## 2. Who never writes to the runtime environment

* **A worktree or a checkout.** Unlanded code must not install, sync, convert or repair it, not
  even when its hooks are started with the real home directory. The rule is enforced, not hoped
  for: only the installed copy named in the plugin registry, or a session that exported
  `CLAUDE_PLUGIN_DATA`, may write the data directory; any other root opens it read-only and
  answers with at most one line.
* **A hook, a service or an agent card.** They use the environment; when it is missing or stale
  they say so and name the command.
* **Tests.** They get a temporary home (`rule/testing.md`).
* **A hand-typed `pip install`.** It changes one package and none of its pins, and no record
  remembers it.
* **A project.** Its `.venv` is its own; the runtime does not look into it and does not serve it.

❌ `pip install --no-deps --reinstall <package>` into the running environment: the package is
new, its dependencies are old, and the version number looks right.
✅ the release command: a whole environment from the pinned list, then the switch.

## 3. Why one environment, and what that costs

Why one and not one per extension: the extensions import each other and the core. Two shared
environments mean two sets of versions on one machine, and a release that reached only one of
them looks finished while half of the machine still runs the old code.

The price is plain: a bad release reaches everything at once. That is why the check before the
switch, the restart of services and the way back are part of the release and not advice — they
are steps 5–7 of `guide/deploy_ship.md` § 3 and its § 11.

## 4. What works today and what does not yet

Rules above are the target. This table is the honest state; a row leaves it together with the
commit that closes the gap.

| Rule | Today |
|---|---|
| one runtime environment (§ 1) | **two**: the plugin's, and a second one that the session extension keeps for its services and the dashboard |
| a worktree never writes to it (§ 2) | **works**: the write gate admits only the installed copy named in the registry, or an exported data directory |
| versioned environments and the switch (`rule/deploy_env.md` § 2) | **works**: `venvs/<stamp>` generations, the atomic `venvs/current`, the flock; a dead old process lock never blocks |
| only the release or update command builds (§ 2, `rule/deploy_env.md` § 2) | **works**: hooks never build; only a machine with no working environment starts one detached builder from the session start |
| hooks run on the runtime environment (`rule/deploy_env.md` § 3) | **partly**: `hooks/hook.sh` tries the `.venv` of the current project first |
| the release list and its journal (`guide/deploy_ship.md` § 4.1) | **missing**: every repository has its own lock, nothing compares them |
| real floors (`guide/deploy_ship.md` § 4) | **partly**: some extensions still declare `clacoto>=0.1.0` |
| the lock and the export agree (`guide/deploy_ship.md` § 4) | works — precheck `lock` |
| land, version, local tag (`guide/deploy_ship.md` § 3, step 1) | works — `deploy_integrate` |
| one command for steps 2–7 (`guide/deploy_ship.md` § 3) | **missing**: push, install and restart are separate manual steps; `deploy_ship` is in work |
| the update command (`guide/deploy_ship.md` § 7–8) | **missing**: the session after an update builds nothing and prints the command; running it is still a separate step until `deploy_ship` |
| an extension's refresh installs no packages (`guide/deploy_ship.md` § 10) | **not yet**: some extensions reinstall themselves into the environment at session start |
| check before the restart (`guide/deploy_ship.md` § 3, step 5) | **partly**: only the dashboard's refresh verifies versions and imports |
| all Python code comes from the environment (`rule/deploy_env.md` § 2.1) | **not yet**: the launcher puts the plugin copy's `src/`, `hooks/` and `scripts/` first, so the core of the hooks changes with `claude plugin update`, not with the switch |
| packages declare their services (`guide/deploy_ship.md` § 3) | **missing**: restarts are typed by hand |
| the previous version can read the data (`guide/deploy_ship.md` § 11) | **not checked**: nothing tests an old version against new files |
| rollback by switching back (`guide/deploy_ship.md` § 11) | **works**: the previous generation stays, `current` is pointed back at it; the restart of services is still typed by hand |

## 5. Example

❌ A card session "fixes" a missing import with a hand-typed `pip install` into the running
environment: one package moves, its pins do not, and the next session sees a different machine.
✅ The card names the problem; on the installed copy the release or update command builds the
new generation, checks it and moves `current` — every hook, service and card sees the same one
version.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4833de89
-->
