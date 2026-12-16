"""
What will actually go out to this database: the unapplied migrations and what they will do to it.

Search: what will really apply to this database, unapplied migrations before deploy, dangerous spots in the going-out set

Before a deploy one needs the answer not "how many files are in the directory" but
"which of them will apply **to that** database and what will they change there". That
answer is assembled by hand anew every time — a file list, a list of `migration_id` from
`_yoyo_migration`, the difference, and an eye over the texts looking for `DELETE`.

    PYTHONPATH=.clacoto/core python -m mysql_.migration.mysql_migration_pending \\
        migrations --source "ssh prod 'docker exec -i db mysql -N base'"

## ⚠⚠ yoyo does not descend into subdirectories — and this relies on that

Proven by experience: files in `migrations/local/` are applied **never**. It is not an
unfinished feature but a fuse: one-off data loads that have no business in production
are put there, and they physically cannot travel from there.

Therefore subdirectories are shown by a separate line "will not go out". One can be
wrong here both ways, and both roads hurt: counting a subdirectory as working — waiting
for a migration that will not come; counting the root as a subdirectory — hauling a
one-off load to production.

## ⚠⚠ Dangerous spots are named, but not forbidden

`DELETE`, `TRUNCATE`, `DROP`, `UPDATE` without `WHERE` — that is what makes a deploy
worth doing with a backup and with eyes, not something migrations never contain. The
tool **names** them; deciding is the human's job.

⚠ They are searched in code without comments: the word `DROP` in the explaining header
(and the explanations here are long) is not dangerous, yet gives more noise than the
real findings.

## ⚠ The state is read from the database one asks about

`source` — a command that takes SQL on stdin and prints the answer (as in
`mysql_collate_of` and `mysql_rehearse_run`). Empty — there is no check against the
database at all, and "goes out" means only "lies in the directory root": the difference
between "not applied" and "the database is not visible" must be seen in the report, not
assumed.
"""
import re
import sys

from pathlib import Path

# The file is run by path too. Then the file's directory lies first on the paths, and
# `import mysql_` finds the neighbouring module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

from clacoto.mysql_.migration.mysql_migration_check import mysql_migration_check_check
from clacoto.mysql_.mysql_source import mysql_source_ask

# The yoyo state table and the column holding the applied file's name without `.sql`.
MYSQL_MIGRATION_PENDING_TABLE = '_yoyo_migration'
MYSQL_MIGRATION_PENDING_COLUMN = 'migration_id'

# Dangerous spots: what exactly makes a migration one that asks for a backup and attention.
#
# ⚠ `UPDATE` without `WHERE` as a separate marker: an `UPDATE` in a migration is
# ordinary by itself, but without a condition it rewrites the whole table.
MYSQL_MIGRATION_PENDING_DANGER = (
    (r'\bTRUNCATE\s+(?:TABLE\s+)?`?(\w+)', 'TRUNCATE {0} — the table is wiped entirely'),
    (r'\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?`?(\w+)', 'DROP TABLE {0}'),
    (r'\bDROP\s+DATABASE\b', 'DROP DATABASE — the database is destroyed'),
    (r'\bDELETE\s+(?:\w+\s+)?FROM\s+`?(\w+)', 'DELETE FROM {0}'),
    (r'\bUPDATE\s+`?(\w+)`?\s+SET\b(?![^;]*\bWHERE\b)',
     'UPDATE {0} SET without WHERE — rewrites every row'),
    (r'\bDROP\s+(?:COLUMN\s+)?`?(\w+)`?\s*(?:,|;|$)', 'DROP COLUMN {0}'),
    (r'\bSET\s+FOREIGN_KEY_CHECKS\s*=\s*0',
     'FOREIGN_KEY_CHECKS = 0 — relation rules will not fire'),
)

# SQL comments: in these projects a migration header is a page of text, and searching
# dangerous words across it is pointless.
_COMMENT_LINE = re.compile(r'--[^\n]*')
_COMMENT_BLOCK = re.compile(r'/\*.*?\*/', re.S)


def mysql_migration_pending(migrations_dir, applied=(), source='') -> list[dict]:
    """The migrations that will apply to the database, and what they will do to it.

    Search: migrations that will apply to this database, unapplied migrations with their effect, what deploys to this db next

    Args:
        migrations_dir: the directory with `*.sql`.
        applied: the applied `migration_id`; empty — no check against the database happened.
        source: a command that takes SQL and prints the answer; given — `applied`
            is taken from the database by it, and the `applied` argument is not needed.

    Returns:
        list[dict]: entries `{file, label, runs, danger, why}` in application order.
        `runs` — whether it goes out (false for applied ones and for those lying in a
        subdirectory), `danger` — the list of dangerous spots in words, `why` — why not.

    ⚠⚠ Subdirectory files **are** in the answer, but with `runs = False`: knowing that
    they exist and will not go out matters more than not seeing them at all — otherwise
    a one-off data load looks lost.

    ⚠ The check against the database did not happen (no `source`, the database is
    unreachable) — `runs` is true for every root file, including already applied ones.
    The report will say so outright.
    """
    where = Path(migrations_dir)
    known = set(mysql_migration_pending_applied(source) if source else applied)
    out = []

    for one in sorted(where.rglob('*.sql')):
        label = one.stem
        deep = one.parent != where

        if deep:
            why = f'subdirectory {one.parent.name}/ — yoyo does not descend into subdirectories'
        elif label in known:
            why = 'already applied'
        else:
            why = ''

        out.append({'file': str(one.relative_to(where)), 'label': label,
                    'runs': not why, 'why': why,
                    'danger': _danger_of(one.read_text(encoding='utf-8',
                                                       errors='replace'))})

    return out


def mysql_migration_pending_applied(source) -> list[str]:
    """The applied `migration_id` from the database one asks about.

    Search: applied migration ids from the database, what yoyo already ran here, applied set of migrations

    Args:
        source: a command that takes SQL on stdin and prints the answer in lines.

    Returns:
        list[str]: names of the applied migrations. Empty — the state table does not
        exist yet (the database is clean) or the database did not answer.

    ⚠⚠ An empty answer is ambiguous, and these cases cannot be told apart here: `mysql -N`
    on a clean database and the same one on an access error print equally little. Hence
    the caller must say in the report "the check did not happen" — on its own the empty
    list only means "no applied ones are visible".
    """
    # ⚠ A failure here is not an exception: for this question "the database is silent"
    # is a lawful answer (see ⚠⚠ above), so we take `mysql_source_ask`, not `…_rows`.
    got = mysql_source_ask(source,
                           f'SELECT {MYSQL_MIGRATION_PENDING_COLUMN} '
                           f'FROM {MYSQL_MIGRATION_PENDING_TABLE}')
    if not got['ok']:
        return []

    return [one.strip() for one in got['out'].split('\n') if one.strip()]


def mysql_migration_pending_format(rows, checked=True) -> str:
    """The report in words: what goes out, what does not, and where the dangerous spots are.

    Search: report of the going-out migrations, what applies and what is dangerous in words, render the pending list
    """
    runs = [one for one in rows if one['runs']]
    held = [one for one in rows if not one['runs']]
    out = [f'Migrations going out: {len(runs)} of {len(rows)}.']

    if not checked:
        out.append('⚠ There was no check against the database — "goes out" means "it lies in '
                   'the directory root", not "it is not applied".')

    for one in runs:
        out.append(f"\n  → {one['file']}")
        for bad in one['danger']:
            out.append(f'      ⚠ {bad}')

    deep = [one for one in held if 'subdirectory' in one['why']]
    if deep:
        out.append(f'\nWill not go out — subdirectories ({len(deep)}):')
        for one in deep:
            out.append(f"  · {one['file']}")

    done = len(held) - len(deep)
    if done:
        out.append(f'\nAlready applied: {done}.')

    risky = sum(len(one['danger']) for one in runs)
    if risky:
        out.append(f'\n⚠⚠ Dangerous spots in what goes out: {risky}. Backup before writing.')

    return '\n'.join(out)


def main() -> int:
    """CLI: exit code 1 — the going-out set has dangerous spots; 0 — clean.

    Search: pending migrations from the command line, dangerous spots check as cli with exit code, run the migration pending report
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='What will actually go out to the database and what it will do to it.')
    ap.add_argument('migrations', help='the directory with *.sql')
    ap.add_argument('--source', default='',
                    help='a command that takes SQL and prints the answer')
    ap.add_argument('--check', action='store_true',
                    help='also check the directory (mysql_migration_check)')
    ns = ap.parse_args()

    rows = mysql_migration_pending(ns.migrations, source=ns.source)
    print(mysql_migration_pending_format(rows, checked=bool(ns.source)))

    if ns.check:
        bad = mysql_migration_check_check(ns.migrations)
        print(f'\nFindings across the directory: {len(bad)}'
              + (' — see mysql_migration_check' if bad else ''))

    return 1 if any(one['danger'] for one in rows if one['runs']) else 0


def _danger_of(text: str) -> list[str]:
    """Dangerous spots in a migration text — by code, without comments."""
    body = _COMMENT_LINE.sub(' ', _COMMENT_BLOCK.sub(' ', text))
    out = []

    for pattern, said in MYSQL_MIGRATION_PENDING_DANGER:
        for got in re.finditer(pattern, body, re.IGNORECASE):
            said_now = said.format(*(got.groups() or ('',)))
            if said_now not in out:
                out.append(said_now)

    return out


if __name__ == '__main__':
    sys.exit(main())
