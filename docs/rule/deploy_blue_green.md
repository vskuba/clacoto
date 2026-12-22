# Deploy Rules — Blue-Green deploy

> Two identical slots, traffic is switched only after the new slot has answered the
> healthcheck. The source of truth about the current slot — the **proxy config**, not the
> runtime.

Search: blue green deploy slots, active slot in proxy config, healthcheck of the target slot, rollback keeps previous slot, blue green runtime switch

## 1. The scheme

| Element | Role |
|---------|------|
| proxy | accepts external traffic, proxies into the active slot |
| slot A | one application instance on its own internal port |
| slot B | the second instance, a different port |
| proxy config | the file that records the active slot's address |

The slots are fully equal: the same image is deployed into them, they differ only in name and
port. No "primary" and "backup" — there is only "active now".

## 2. The source of truth

> ⚠️ **Determining the active slot by the runtime (who is running, who answers) is a
> mistake.** During deploy both are running, and during a failure neither may answer. Then
> the script "guesses" and deploys over the working slot.

Correct: the active slot is recorded in the **proxy config** (or in a separate marker file
written together with it). It is read before the deploy and changed by one operation after a
successful healthcheck.

## 3. The sequence

1. **Read the active slot** from the config → the target slot = the other one.
2. **Build the image** of the new version.
3. **Bring up the target slot** on its port. The active one keeps serving traffic.
4. **Healthcheck of the target slot** — polling until success with a timeout.
5. **Migrations/data preparation** — per [database](database.md) (targeted, by hand, not with
   the full DDL file).
6. **Switch the proxy config** to the target slot and reload the proxy **without breaking
   connections** (graceful reload, not restart).
7. **Stop the previous slot** — but do not delete its image: it is needed for rollback.

Failure at steps 2–5 — the deploy aborts, traffic is still on the old slot, no rollback needed.
Failure after step 6 — rollback is needed.

## 4. Healthcheck

- a separate endpoint that checks **readiness to serve**, not just "the process is alive":
  the database connection, applied migrations, loaded configuration
- polling at an interval with an overall timeout (tens of seconds — the application does not
  start instantly)
- **an empty status code / connection error ≠ failure**: at start that is normal, it means
  "still coming up". Failure — an expired timeout or a steady 5xx
- the healthcheck goes **straight to the slot's port**, bypassing the proxy: otherwise you
  check the old slot

## 5. Rollback

Rollback is the same step 6 in the reverse direction: switch the proxy config to the previous
slot and reload the proxy. It is **fast exactly as long as the previous slot is not deleted** —
which is why its container and image are not cleaned right after the deploy.

Rollback stays **manual**. An automatic rollback on the first 5xx sounds good, but hides the
reason and breeds flapping between versions.

**What rollback does not undo:** applied schema and data changes. Hence the rule — schema
changes must be compatible with the previous version of the code (adding a column, not a
rename; a new field nullable or with a default). Otherwise rolling back the code breaks the
database.

## 6. Deploy checklist

1. New environment variables — in the CI secret (see [env config](env_config.md)), not on the
   server.
2. Schema changes are backwards compatible with the current working version of the code.
3. The healthcheck checks real readiness, not just the process.
4. The previous slot is preserved for rollback.
5. It is known how to roll back, **before** switching traffic, not after.

## 7. Rakes

1. **The active slot determined by the runtime** — deploy over the working slot
2. **Proxy `restart` instead of graceful reload** — dropped live connections
3. **Healthcheck through the proxy** — you check the old version
4. **A connection error taken for failure** — the deploy aborts at a normal start
5. **A breaking migration** — code rollback impossible, the database is already new

## 8. Why

A slot that has not passed the healthcheck must never take traffic; the proxy config is the one source of the active slot.

## 9. Example

❌ Switching traffic to the new slot before the healthcheck answers.
✅ Start the new slot, wait for the healthcheck, then switch the proxy config; keep the old slot for rollback.

## 10. Adjacent

* Releasing Clacoto itself — [`guide/deploy_ship.md`](../guide/deploy_ship.md); this page is about deploying an application.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d80cb12d
-->
