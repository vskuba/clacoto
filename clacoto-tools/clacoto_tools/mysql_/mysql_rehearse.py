"""
A migration on a copy of the live database: run it twice and show what came out.

Search: rehearse migration on live copy, test migration twice, idempotence check, migration rehearsal, dry run migration on dump.
Documentation: mysql_sync

A migration cannot be checked on one's own database: it differs from production in data, and
a migration breaks exactly on that data. The manual round looks like this — `mysqldump` over
ssh, `DROP DATABASE`, load, apply, apply **a second time**, compare. Twenty
minutes, and every time some table gets forgotten.

## What it catches

Measured on live migrations, all four breakages were found here, not in production:

- `JSON_EXTRACT` falls over on an empty `metadata` — for five of production's steps it is not JSON, and
  the migration aborts midway;
- `%if talk_history%` did not rename: the substitution looked for `%talk_history%`, but `%if ` stands before
  the name;
- the insert anchor missed the main step;
- the columns have different collations (`utf8mb4_general_ci` vs `utf8mb4_0900_ai_ci`),
  and comparing with a variable drops the query.

## ⚠ The second run is mandatory

Migrations get applied repeatedly more often than it seems: database recovery, a second
contour, a random restart. A non-idempotent one either falls over or quietly doubles
what it did — and on production there is nobody left to notice.

## ⚠ Tables come out on their own

By the named names it pulls in those they reference by foreign keys:
without the parent tables the load falls over on `Cannot add or update a child row`, and
without the reference tables (`*_type`) — on the insert. That is how it was: `agent_workflow_step_type`
got forgotten, and the rehearsal fell over not on the migration but on the preparation.

## Two flavors

| Flavor | When | What it runs |
|------|-------|---------------|
| `yoyo` (default) | SQL migrations over a production slice | `--dump` → apply → apply again, compare outputs |
| `doctrine` | a PHP service on Doctrine migrations | a disposable MySQL + console chain up → prev ×N → up, row counters and the idempotency verdict — the owner is `mysql_rehearse_doctrine` |
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import clacoto_tools.path  # noqa: F401

# How long we wait for the slice to be taken. A dump of several tables over ssh takes seconds, but
# the channel can be slow, and a break midway yields a useless copy.
MYSQL_REHEARSE_DUMP_TIMEOUT = 600

# How long we wait for the migration itself. A long one is usually a sign
# it walks rows one by one, and that is worth seeing before production.
MYSQL_REHEARSE_APPLY_TIMEOUT = 900


def mysql_rehearse_tables(tables: list, dump_cmd: str) -> list:
    """
    Extend the list of tables with those without which the copy will not load.

    Search: tables the rehearsal copy needs, pull in missing dependency tables, which tables must travel with the copy

    Args:
        tables: what the human named.
        dump_cmd: a command printing the schema (needed to ask about keys).

    Returns:
        The list of tables, including parents by foreign keys.

    ⚠ We ask **the source**, not one's own database: their table sets may
    diverge, and completing by one's own means missing someone else's.
    """
    # ⚠ Table names go **into the query text**, not by substitution: no database
    # can do the latter. Therefore we cut off everything that does not look like a table name —
    # there is no substitution here, but there is splicing.
    want = [one.strip() for one in tables
            if one.strip() and _name_ok(one.strip())]
    if not want:
        return []

    names = "', '".join(want)
    sql = ("SELECT DISTINCT REFERENCED_TABLE_NAME FROM"
           " information_schema.KEY_COLUMN_USAGE"
           f" WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ('{names}')"
           "   AND REFERENCED_TABLE_NAME IS NOT NULL")
    got = _run(dump_cmd.replace('{sql}', sql), MYSQL_REHEARSE_DUMP_TIMEOUT)
    extra = [line.strip() for line in got.splitlines() if line.strip()]

    return sorted(set(want) | set(extra))


def mysql_rehearse_run(migration: str, dump_cmd: str, apply_cmd: str,
                       reset_cmd: str) -> dict:
    """
    Run the migration twice on a fresh copy.

    Search: run the migration twice on a fresh copy, rehearse the migration on a clone, does the migration apply twice

    Args:
        migration: path to the migration file.
        dump_cmd: a command printing the dump of the needed tables.
        apply_cmd: a command taking SQL on input (both the dump and the
            migration go into it).
        reset_cmd: a command recreating an empty database from scratch.

    Returns:
        {'clean': the output of the first migration run, 'again': the output of the
         second, 'idempotent': bool — the "after" lines of both runs are equal}

    Raises:
        RuntimeError: the preparation or a run failed.

    ⚠ Matching outputs are **a sign, not proof** of idempotency:
    a migration can print the same yet do different things. The reverse is also false:
    a divergence can be honest — a migration with a «ДО» line will show `0` the first
    time and `5` the second, although the data after both runs is the same.

    ⚠⚠ Therefore **the lines with «ПОСЛЕ»** are compared, not the whole output: «ДО»
    by meaning must change, «ПОСЛЕ» must not. Caught on the very first live
    migration, where the tool cried about trouble that did not exist.
    """
    text = Path(migration).read_text(encoding='utf-8')

    _run(reset_cmd, MYSQL_REHEARSE_DUMP_TIMEOUT)
    dump = _run(dump_cmd.replace('{sql}', ''), MYSQL_REHEARSE_DUMP_TIMEOUT)
    if not dump.strip():
        raise RuntimeError('dump is empty: check the command that takes the slice')
    _feed(apply_cmd, dump)

    clean = _feed(apply_cmd, text)
    again = _feed(apply_cmd, text)

    return {'clean': clean, 'again': again,
            'idempotent': _after(clean) == _after(again)}


def mysql_rehearse_format(result: dict) -> str:
    """The rehearsal report in words.

    Search: rehearsal report in words, verdict of the double run, render the migration rehearsal
    """
    mark = 'yes' if result.get('idempotent') else '⚠ NO — the second run gave something else'

    return ('── clean run\n' + (result.get('clean') or '(no output)')
            + '\n\n── repeat\n' + (result.get('again') or '(no output)')
            + f'\n\nidempotent: {mark}')


def _name_ok(name: str) -> bool:
    """Whether it looks like a table name: letters, digits, underscore, schema dot.

    ⚠ A missing quote here is not "sloppiness" but someone else's SQL in a query against
    the live schema. A table name cannot be passed by substitution, so the check
    at the entrance is the only defense.
    """
    return bool(re.fullmatch(r'[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?', str(name)))


def _run(command: str, timeout: int) -> str:
    """Run a shell command and return its output.

    ⚠ `shell=True` is deliberate: commands with `docker exec` and ssh arrive here, where
    quotes run three layers deep. The string comes from one's own command line, there is no
    foreign input here.
    """
    got = subprocess.run(command, shell=True, capture_output=True,
                         text=True, errors='replace', timeout=timeout)
    if got.returncode:
        raise RuntimeError(f'{command[:60]}…: {got.stderr.strip()[:300]}')

    return got.stdout


def _feed(command: str, payload: str) -> str:
    """Feed SQL to a command on input and return its output together with errors.

    ⚠ We **do not raise** an error: a migration failure is exactly what the
    rehearsal is for; it must be shown to the human, not hidden under an exception.

    ⚠⚠ `errors='replace'`, and that is no decoration. The MySQL client quotes in the error
    **a piece of data**, and data lies any which way — `latin1`, truncated UTF-8,
    binary. Without this argument the rehearsal fell over with `UnicodeDecodeError` deep inside
    `subprocess`, never reaching the output: instead of a migration failure the human got
    a python traceback in which neither the migration nor SQL is mentioned at all.
    Caught live on `chat_initiative` (byte `0x8d` in the client output).
    """
    got = subprocess.run(command, shell=True, input=payload,
                         capture_output=True, text=True, errors='replace',
                         timeout=MYSQL_REHEARSE_APPLY_TIMEOUT)

    return (got.stdout or '') + (got.stderr or '')


def _after(text: str) -> str:
    """The part of the output that must match between the two runs.

    ⚠ We take **the tally**, not the whole output: the «ДО» line differs by meaning — the first
    run sees an untouched database, the second sees its own work. «ПОСЛЕ» must match: if it
    differs, the migration really did something twice.

    ⚠ Not a single line with «ПОСЛЕ» — we compare everything: a migration may have no
    check queries at all, and then extra alarm is better than a missed one.
    """
    lines = [line.rstrip() for line in str(text).splitlines() if line.strip()]
    tail = [line for line in lines
            if 'ПОСЛЕ' in line or 'AFTER' in line.upper()]
    if not tail:
        return '\n'.join(lines)

    # ⚠ Together with the line we take the next one too: in mysql's tabular output values
    # stand on the same line, and in the vertical one (`\G`) — under it.
    out = []
    for i, line in enumerate(lines):
        if 'ПОСЛЕ' in line or 'AFTER' in line.upper():
            out.extend(lines[i:i + 2])

    return '\n'.join(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Run the migration twice on a fresh copy (yoyo) or up->prev->up on a disposable MySQL (doctrine).')
    parser.add_argument('target', help='yoyo: the migration file; doctrine: the repository root')
    parser.add_argument('--flavor', choices=('yoyo', 'doctrine'), default='yoyo',
                        help='what to run (see "Two flavors" in the docstring)')
    parser.add_argument('--dump', default='',
                        help='a command printing the dump; `{sql}` in it will be replaced '
                             'with the service query when using --tables')
    parser.add_argument('--apply', default='',
                        help='a command taking SQL on input')
    parser.add_argument('--reset', default='',
                        help='a command recreating an empty database from scratch')
    parser.add_argument('--tables', default='',
                        help='tables comma-separated: shows which are missing '
                             'by foreign keys, and runs nothing')
    parser.add_argument('--worktree', default='',
                        help='doctrine: the copy whose code runs; empty — the repository itself')
    parser.add_argument('--image', default='mysql:8.0', help='doctrine: the mysql image')
    parser.add_argument('--prev', type=int, default=1, help='doctrine: how many migrations to roll back')
    parser.add_argument('--sql-check', default='',
                        help='doctrine: a control query compared between phases')
    args = parser.parse_args()

    try:
        if args.flavor == 'doctrine':
            from clacoto_tools.mysql_.mysql_rehearse_doctrine import (mysql_rehearse_doctrine_format,
                                                        mysql_rehearse_doctrine_run,
                                                        mysql_rehearse_doctrine_runner)
            outcome = mysql_rehearse_doctrine_run(args.target, args.worktree, args.image,
                                                  args.prev, args.sql_check,
                                                  run_in_worktree=mysql_rehearse_doctrine_runner())
            print(mysql_rehearse_doctrine_format(outcome))
            raise SystemExit(0 if outcome['ok'] and outcome['idempotent'] else 1)

        if args.tables:
            print(' '.join(mysql_rehearse_tables(args.tables.split(','), args.dump)))
            raise SystemExit(0)
        for flag in ('--dump', '--apply', '--reset'):
            if not getattr(args, flag[2:].replace('-', '_')):
                raise RuntimeError(f'{flag} is required for the yoyo flavor')

        print(mysql_rehearse_format(
            mysql_rehearse_run(args.target, args.dump, args.apply, args.reset)))
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
