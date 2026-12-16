"""
The database being asked is described by **the operator's command** — the skill of asking it lives here.

Search: ask a database described by an operator command, the asking skill over any db command, run the db command the project gave

One's own database is reachable via `.env` (`mysql_query`), someone else's is not: production sits behind ssh, a copy
lives in another container, a rehearsal database is spun up for a while. For them one
convention has settled: a database is described by **a command that takes SQL on input and prints the answer**.

    docker exec -i db mysql -N base
    ssh prod 'docker exec -i db mysql -N base'

This module owns the convention. Before it, the skill of asking such a database was
spread across **six** files (`mysql_collate`, `mysql_rehearse`, `mysql_snapshot`,
`mysql_carry`, `mysql_schema_diff`, `mysql_migration_pending`), and each decided anew
what to do with the exit code, with `stderr` and with escaping. The divergences were not
theoretical: some counted an empty answer a failure, others — the norm; the
`mysql` warning about the password one part dropped, others printed it as a database error.

## ⚠⚠ `shell=True` is deliberate here and to the point

`source` is **the operator's** command, and inside it `docker exec` and ssh run quotes in
three layers. Parsing it into a list is forbidden: it is a shell string itself. Foreign input
never happens here — the string comes from one's own command line or from settings.

⚠ Hence the rule for callers: `source` **is not assembled from user data**.
A table name arriving from a request is not interpolated into the command.

## Three questions, three functions

| What you need | With what |
|-------|-----|
| the answer as it is, deciding about failure yourself | `mysql_source_ask` |
| rows as a table, failure as an exception | `mysql_source_rows` |
| the answer as JSON, not broken by escaping | `mysql_source_json` |

## ⚠⚠ Why JSON travels via base64

`mysql` in batch mode escapes tabs, line breaks and backslashes
in values — and breaks JSON itself with them on the first record with a long text. Base64 contains
not one character that would be escaped. ⚠ The line breaks that `TO_BASE64`
inserts every 76 characters are stripped **in the SQL**: stripping them afterwards is late — the batch mode
manages to turn each into a two-character `\\n` already inside base64, and parsing returns garbage.
"""
import base64
import json
import subprocess
import sys

from pathlib import Path

# The file is also run by path. Then the file's directory sits first on the path, and `import mysql_`
# finds the neighbouring module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

# How long we wait for an answer. ⚠ Not forever: the command goes through ssh, and a hung connection
# would otherwise stop a round or a deploy without explanation.
MYSQL_SOURCE_TIMEOUT = 120

# What in `stderr` is not an error message. ⚠ `mysql` prints this always, when
# the password is passed on the command line, and in reports it was read as the database's
# answer ('Written: mysql: [Warning] …').
MYSQL_SOURCE_NOISE = ('[Warning] Using a password',)


def mysql_source_ask(source, sql='', timeout=MYSQL_SOURCE_TIMEOUT) -> dict:
    """Ask the database with its own command; the decision about failure is the caller's.

    Search: ask the database with its own command, run the db command keeping the answer, one database question via the command

    Args:
        source: a command that takes SQL on input and prints the answer.
        sql: the query; empty — the command runs as it is (it is its own query).
        timeout: how long to wait for an answer.

    Returns:
        dict: `{ok, out, said}` — whether the database answered, its output and the failure message
        without service noise (`MYSQL_SOURCE_NOISE`).

    ⚠⚠ An exception **is not raised**: the callers have different rules. `mysql_migration_pending`
    on a silent database honestly answers "there was no comparison", while `mysql_schema_diff` must
    fall over — an empty snapshot would compare against a full one and declare that
    production holds "nothing". Merging them into one behaviour would have lied to one of the two.

    ⚠ A database that did not answer within the timeout is `ok = False` with `said` about the deadline, not
    an exception: for the caller it is the same failure as any other.
    """
    try:
        got = subprocess.run(str(source), shell=True, input=str(sql or ''),
                             capture_output=True, text=True, check=False,
                             timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'ok': False, 'out': '', 'said': f'the database did not answer within {timeout}s'}

    said = '\n'.join(one for one in (got.stderr or '').split('\n')
                     if one.strip() and not any(bad in one
                                                for bad in MYSQL_SOURCE_NOISE))

    return {'ok': got.returncode == 0, 'out': got.stdout, 'said': said.strip()}


def mysql_source_rows(source, sql, what='', timeout=MYSQL_SOURCE_TIMEOUT) -> list:
    """Answer rows as a table: a list of tuples over the columns.

    Search: db answer rows as tuples, table of rows from a command answer, parse command output into rows

    Args:
        source: the database command.
        sql: the query.
        what: what you asked about — goes into the failure text.
        timeout: how long to wait for an answer.

    Returns:
        list: one tuple per row, fields separated by tabs. An empty list — the database
        answered, but there are no rows.

    Raises:
        RuntimeError: the database did not answer.

    ⚠ Empty output lines are dropped, but `NULL` arrives **as a word** `NULL` and is
    indistinguishable from the string "NULL": such output is read for keys and names, not data. Data lives in —
    `mysql_source_json`.
    """
    got = mysql_source_ask(source, sql, timeout)
    if not got['ok']:
        raise RuntimeError(f"{what or 'query'}: {got['said'][:200] or 'the database is silent'}")

    return [tuple(one.split('\t')) for one in got['out'].split('\n') if one.strip()]


def mysql_source_json(source, sql, what='', timeout=MYSQL_SOURCE_TIMEOUT):
    """The answer as JSON, not broken by batch-mode escaping.

    Search: db answer as json unbroken by escaping, batch mode safe json from the db, json rows from the command

    Args:
        source: the database command.
        sql: a query returning **one** value — ready JSON (`JSON_ARRAYAGG(…)`,
            `JSON_OBJECT(…)`). The function builds the base64 wrapper itself.
        what: what you asked about — goes into the failure text.
        timeout: how long to wait for an answer.

    Returns:
        Parsed JSON: a list or a dictionary. An empty database answer — an empty list.

    Raises:
        RuntimeError: the database did not answer or the answer did not parse.

    ⚠⚠ Exactly this way, and not by reading TSV: in TSV `NULL` arrives as a word and is indistinguishable
    from the string "NULL", and numbers — from strings. For data transfer this is the difference between an
    empty field and a field holding a word inside. Why base64 — see ⚠⚠ in the module docstring.
    """
    packed = ("SELECT REPLACE(TO_BASE64(CAST((" + str(sql).rstrip('; \n')
              + ") AS CHAR)), '\\n', '')")
    got = mysql_source_ask(source, packed, timeout)

    if not got['ok']:
        raise RuntimeError(f"{what or 'query'}: {got['said'][:200] or 'the database is silent'}")

    ready = ''.join(got['out'].split())
    if not ready or ready.upper() == 'NULL':
        return []

    try:
        return json.loads(base64.b64decode(ready).decode('utf-8'))
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError) as bad:
        raise RuntimeError(f"{what or 'query'}: the answer did not parse — {bad}") from bad
