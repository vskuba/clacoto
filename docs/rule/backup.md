# Backup Rules — seed and backup

> Two different mechanisms with different jobs: **seed** carries architectural data between
> installations, **backup** restores the database after a failure. Confusing them is costly.

Search: seed vs backup, export architectural data, seed file format, full database dump, backup security

## 1. The difference

| | Seed | Backup |
|--|------|--------|
| Contents | selected tables (architecture) | the whole DB |
| Format | textual SQL | compressed dump |
| Purpose | first run of a fresh DB, carrying settings over | full restore |
| Application | `INSERT IGNORE` — safe to repeat | full overwrite |
| Auto-application | yes, at startup on an empty DB | no, manual only |
| In the repository | yes (it is part of the project configuration) | no |

## 2. Seed: exporting architectural data

### 2.1 File format

```sql
-- Seed SQL
-- Generated: <timestamp>
-- Tables: <list>

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- TABLE: <table>
INSERT IGNORE INTO `<table>` (`id`, ...) VALUES
  (1, ...),
  (2, ...);

SET FOREIGN_KEY_CHECKS = 1;
```

- `INSERT IGNORE` — a repeated application does not touch existing rows
- `FOREIGN_KEY_CHECKS = 0` around the inserts — removes the dependency on table order
- values are escaped by the driver's library function, not a home-grown one
- several files are stored by date in the name → one can roll back to the previous version

### 2.2 Which tables to include

**Include** — what is filled in by hand and is part of the architecture: nodes, roles,
permissions, users, settings, agent and workflow configurations, reference lists.

**Do not include:**

- what is **synchronized automatically** at every startup (the tool registry)
- what is **created dynamically** at runtime
- **runtime and logs**: sessions, traces, request journals, queues, plans

Rule: if a row is created by code, not by a human, it does not go into the seed.

### 2.3 Auto-application at startup

1. take the freshest seed file
2. check the "DB is fresh" flag — for example, `COUNT(*)` on a reference table equals zero
3. empty → apply; not empty → skip

The check is mandatory: without it every restart silently appends data.

### 2.4 SQL parsing

Splitting the file into statements **cannot be done with a plain `split(';')`** — a semicolon
occurs inside string literals. A splitter that knows about quotes and escaping is needed.

## 3. Backup: full dump

### 3.1 Creating

The preferred path is the standard DB dump utility:

```
<dump-tool> --single-transaction --routines --triggers --default-character-set=utf8mb4 <db>
# stdout → gzip(compresslevel=6) → <backup_dir>/backup_<timestamp>.sql.gz
```

**The password is passed via an environment variable, not in the command line** — arguments
are visible in the process list to everyone.

A fallback on a language driver (per table: DDL + all rows) is acceptable when the utility is
absent from the image, but it is less reliable: it does not carry triggers and procedures. You
need to know about this limitation before, not after an incident.

### 3.2 Restoring

Unpack the stream → feed it to the DB client's stdin with an explicit encoding. Requires the
client to be present in the image — if it is not, create works but restore does not, and this
is discovered at the worst moment. **Check restore in advance.**

### 3.3 Timeouts and storage

- the create timeout is shorter than the restore one (restore always takes longer)
- the backup directory — on a persistent volume, not inside the container layer
- sorting the list by name works as sorting by date if the timestamp is in the name

## 4. Security

1. **File name from the request — always validate:** forbid `/` and `..` (path traversal), allow
   only the expected extension.
2. **Block deleting the last backup** at both UI and API level — otherwise "cleaned up the
   list" means "left without a backup".
3. **Restore permission** — a separate permission, not the same one as viewing the list:
   restore overwrites the whole database.
4. **A backup contains all user data.** A downloaded file has the same sensitivity as the
   database itself: not into shared directories, not into chats, not into the repository.

## 5. Pitfalls

1. **Seed applied again** — the "DB is fresh" check was forgotten
2. **`split(';')`** — the file tears in the middle of a value with a semicolon
3. **No DB client in the image** — restore unavailable, discovered during an incident
4. **Password in command arguments** — visible in `ps`
5. **Auto-generated tables ended up in the seed** — they conflict with synchronization at
   startup

## 6. Why

Seed carries architecture to a fresh install and may repeat; backup restores a failed database and must be complete.

## 7. Example

❌ Restoring a full dump to seed a new installation.
✅ An `INSERT IGNORE` seed file at startup on an empty DB; a full compressed backup only for a restore.
