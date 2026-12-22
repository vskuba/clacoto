"""
Migration acceptance in one command: order, guards, letter swaps.

Search: migration acceptance in one command, migration order and guards check, what yoyo will do with this folder
Documentation: mysql_migration

yoyo reads migration files in name order, a human reads them by eye, and the eye
cannot see that an ALTER ahead of its CREATE file climbs into a table a fresh
database does not have yet (the panel does not start), that a file without an
information_schema guard breaks data on the second run, and that changing the label
of an already applied file means a quiet rerun. The function opens the `migrations/`
directory the way yoyo sees it and answers with a list of findings; it executes
nothing — it only reads.

The rakes that keep this from being a grep:
* rollout order is lexicographic by file names, and it is that one to check,
  not the date in the author's head;
* `_yoyo_migration` stores the migration_id of an applied file: a renamed
  (relabeled) file is new for yoyo and will apply a second time;
* in a query body the danger is not Cyrillic but a **mixed alphabet** and
  invisible signs — the breakdown below.

## ⚠⚠ A Cyrillic alias is legal, and the check lied about it

The claim here was: "an unquoted MySQL identifier accepts U+0080–U+00FF, Cyrillic
(U+0400+) is out of range, so `AS этап` is a syntax error".
The range was named wrong: MySQL accepts **U+0080–U+FFFF** in an unquoted name,
so `SELECT 'ДО' AS этап` answers `{'этап': 'ДО'}`, and stage labels in every
migration of these projects are written that way.

The cost of the mistake is measured: `non-latin-in-query` findings came out
**3988** for one migrations directory, and under them two real checks — `unguarded`
and `no-stage-markers` — were buried. A check that fires on a legal practice says
nothing, and instead makes people "fix" correct SQL.

What is actually dangerous and is checked now:

* **a mixed alphabet inside one word** — a letter swap. The Cyrillic `с` in
  `SELEСT` is indistinguishable by eye, and the query will not apply; the word comes
  out mixed, and that is what gets caught;
* **invisible and lookalike signs** — a non-breaking space, a soft hyphen, a dash
  instead of a minus, "curlies" instead of an apostrophe. They are not seen at all,
  and the query breaks on them silently.

Cyrillic in `--` comments, in `COMMENT '...'` and in string literals is the norm,
and neither of the two checks picks at it.
"""
import argparse
import asyncio
import re
from pathlib import Path

from clacoto_tools.sql_.sql_split import SQL_SPLIT_QUOTES, sql_split_masked

_CREATE = re.compile(r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?(\w+)`?',
                     re.I)
_ALTER = re.compile(r'ALTER\s+TABLE\s+`?(\w+)`?', re.I)
_GUARD = re.compile(r'IF\s+NOT\s+EXISTS|INFORMATION_SCHEMA', re.I)
_MUTATES = re.compile(r'\b(?:ADD|DROP|MODIFY|CHANGE)\s+COLUMN|CREATE\s+TABLE',
                     re.I)
# A stage marker in a migration report. ⚠⚠ Russian words stand equal to English
# ones: projects write `SELECT 'ДО' AS этап`, and knowing only `before`/`after` the
# check declared "no stage markers" for 78 of 78 migrations — every single one. A
# check that always fires says nothing.
_STAGE = re.compile(r"'(before|after|ДО|ПОСЛЕ)'\s+AS\s+`?\w+", re.I | re.U)
_LABEL = re.compile(r'^(\d{14})_')
# Alphabets for finding a letter swap. ⚠ A copy of the same in `tool_/tool_typo.py`
# is deliberate (`rule/code_structure.md`, §3): two copies are not a pattern yet, while a
# shared file for the sake of three character classes would tie migration
# acceptance to the prose linter.
_CYRILLIC = re.compile(r'[а-яёА-ЯЁ]')
_LATIN = re.compile(r'[a-zA-Z]')
_NOT_LETTER = re.compile(r'[^a-zA-Zа-яёА-ЯЁ]+')
# Invisible and lookalike signs a query breaks on silently: non-breaking and narrow
# spaces, a soft hyphen, a dash instead of a minus, "curlies" instead of an
# apostrophe, BOM. ⚠ Box-drawing signs (U+2500) are not in here: they live in comments.
# ⚠ Written as escape sequences, not as the signs themselves: an invisible sign in
# the source of this constant cannot be told from a space — which is exactly the
# trouble it guards against, set up inside it.
MYSQL_MIGRATION_CHECK_INVISIBLE = frozenset(
    '\u00a0'    # non-breaking space
    '\u2007'    # figure space
    '\u202f'    # narrow no-break space
    '\u00ad'    # soft hyphen
    '\u2013'    # en dash instead of a minus
    '\u2014'    # em dash
    '\u2018\u2019'  # single curlies instead of an apostrophe
    '\u201c\u201d'  # double curlies instead of a quote
    '\ufeff'    # BOM
)
# A column added by the same ALTER with a non-NULL default, and a new unique
# key.
# ⚠⚠ Together they mark a start-up crash: the default gives **one value to every
# accumulated row**, and if duplicates already exist by the other key columns, the
# key will not build. The migration rolls back, and the app does not come up —
# yoyo retries it on every start.
# ⚠⚠ What decides is exactly **non-NULL**, not the presence of `DEFAULT`:
# `DEFAULT NULL` does not break the key (`_one_value_for_all`), and a check "just
# for a default" was calling to fix a working migration of a neighbour.
_ADD_UNIQUE = re.compile(r'ADD\s+UNIQUE\s+(?:KEY|INDEX)\s+`?\w+`?\s*\(', re.I)
# The author recounted duplicates before adding the key — nothing to raise.
# ⚠ This is how people guard in practice: `GROUP BY … HAVING COUNT(*) > 1` into an
# @-variable and a branch «ЕСТЬ ПОВТОРЫ: ключ не поставлен». The marker comes from
# the counting, not from the message words: every author writes their own text.
_COUNTS_DUPES = re.compile(r'HAVING\s+COUNT\s*\(\s*\*\s*\)\s*>\s*1', re.I)
_ADD_COLUMN = re.compile(r'^COLUMN\s+`?(\w+)`?', re.I)
_GENERATED = re.compile(r'GENERATED\s+ALWAYS\s+AS\s*\(', re.I)
_COMMENT_BLOCK = re.compile(r'/\*.*?\*/', re.S)
# A COMMENT literal in full (a plain '...' and a doubled ''...'' inside @sql,
# with `=` and without): its content is a column comment, Cyrillic there is legal.
_COMMENT_LITERAL = re.compile(
    r"COMMENT\s*=?\s*''(?:''|[^'])*?''|COMMENT\s*=?\s*'[^']*'", re.I)


def mysql_migration_check_check(migrations_dir, applied_ids=()) -> list[dict]:
    """The migrations directory through yoyo's eyes: a list of findings {file, kind, detail}.

    Search: findings in the migrations directory, order guards and glued queries check, what yoyo reads wrong

    Args:
        migrations_dir: the directory with *.sql (walked in name order).
        applied_ids: applied ids from `_yoyo_migration`; empty — an order check
            without the database state.

    Returns:
        [{'file', 'kind', 'detail'}, ...]; empty — the directory is clean.
    """
    files = sorted(Path(migrations_dir).glob('*.sql'))
    order = [f.name for f in files]
    texts = {f.name: f.read_text(encoding='utf-8') for f in files}
    created: dict[str, str] = {}
    for name in order:
        for t in _CREATE.findall(texts[name]):
            created.setdefault(t.lower(), name)

    findings: list[dict] = []

    def note(fname, kind, detail=''):
        findings.append({'file': fname, 'kind': kind, 'detail': detail})

    for name in order:
        raw = texts[name]
        masked = _masked_lines(raw)
        for t in {x.lower() for x in _ALTER.findall(raw)}:
            if t in created and order.index(created[t]) > order.index(name):
                note(name, 'alter-before-create',
                     f'table `{t}` is created only in {created[t]}')
        # ⚠⚠ A "stop" finding: a merged migration will not apply at all, and the app
        # will crash on start with it. It stands before the others — the rest are
        # about style, this one is about whether the file gets through.
        if merged := mysql_migration_split_merged(raw):
            note(name, 'merged-statements', merged)

        if any(_MUTATES.search(l.split('--')[0]) for l in masked) \
                and not any(_GUARD.search(l.split('--')[0]) for l in masked):
            note(name, 'unguarded', 'DDL without an information_schema guard')
        for key_cols in _unique_on_defaulted(raw):
            note(name, 'unique-on-defaulted-column',
                 f'key ({key_cols}) builds on a column where every '
                 'accumulated row will get the same value. Ask the production '
                 'database about duplicates by the other key columns — on your own '
                 'there may be none')
        body = '\n'.join(l.split('--')[0] for l in masked)
        if len(_STAGE.findall(body)) < 2:
            note(name, 'no-stage-markers', "no SELECT 'before'/'after' pair")
        # ⚠ The signs are searched in text where data and comments are already muted
        # by the shared parsing (`sql_split_masked`): what stays outside is syntax,
        # and any finding in it is real. Own parsing here happened three times and
        # was wrong all three — on multiline literals, on `\'` and on `--` in text.
        for no, query in enumerate(sql_split_masked('\n'.join(masked)).splitlines(), 1):
            if words := _letters_mixed(query):
                note(name, 'mixed-alphabet-in-query',
                     f'line {no}: ' + ', '.join(words))
            if marks := sorted(set(query) & MYSQL_MIGRATION_CHECK_INVISIBLE):
                note(name, 'invisible-char-in-query',
                     f'line {no}: ' + ', '.join(f'U+{ord(c):04X}' for c in marks))
    labels: dict[str, list[str]] = {}
    for name in order:
        if m := _LABEL.match(name):
            labels.setdefault(m.group(1), []).append(name)
    for names in labels.values():
        for n in names[1:]:
            note(n, 'shared-label', f'label {n[:14]} also at {names[0]}')

    applied = set(applied_ids or ())
    if applied:
        for name in order:
            if name.rsplit('.', 1)[0] not in applied:
                note(name, 're-runs-on-start',
                     'the database does not remember this id — it will roll on anew')
        for a in sorted(applied - {n.rsplit('.', 1)[0] for n in order}):
            findings.append({'file': a, 'kind': 'applied-not-on-disk',
                             'detail': 'the database remembers an id that is not here'})
    return findings


def mysql_migration_split_merged(raw: str) -> str:
    """Whether yoyo will glue the queries of this file. Empty — it cuts as written.

    Search: will yoyo glue the queries of this file, split markers in a migration file, statements that must not merge

    Args:
        raw: the text of the migration file.

    Returns:
        str: in words, how many queries will be lost. Empty — all is fine (or
        `sqlparse` is not installed — then there is no answer at all, see ⚠ below).

    ## ⚠⚠ Why: the file is applied NOT the way a human read it

    yoyo does not cut the file into queries itself, `sqlparse.split()` does — and
    that one loses the boundary on some expressions. Then two queries travel to the
    database as **one** line, MySQL answers `1064 … near 'UPDATE …'`, the migration
    does not apply, and the starting app crashes with it.

    ⚠ Measured on a live disaster: `sqlparse` 0.5.5 cut a file of eight queries into
    **two**. The production deploy fell, blue-green rolled the slot back.

    ## ⚠⚠⚠ Why neither the eye nor a rehearsal catches this

    By eye — because the file is syntactically flawless: the semicolons are in place.
    By rehearsal (`mysql_rehearse_run`) — because it runs the file **with the
    `mysql` client**, which has its own parser and accepts the same thing silently.
    That is, the only migration check ran by a route production does not travel.

    ## ⚠⚠ What counts is the DIFFERENCE, and only in one direction

    We compare how many queries `sqlparse` produced with the count of semicolons at
    the end of code lines — that is, with how a human reads the file.

    **Fewer** — a merge: a query will not arrive. **More** — not a trouble:
    `sqlparse` sometimes splits finer (two queries on a line, `DELIMITER`), and each
    piece stays viable.

    ⚠ The direction was measured, not guessed: on 295 files of two projects "more"
    met 27 times, "less" — never, and the broken file is caught. A check barking at
    27 live migrations would have been switched off on day one.

    ⚠⚠ The culprit is not a \"backslash\" as such: `LIKE '10\\_x%'` cuts correctly, while
    `REPLACE(REPLACE(x,'\\\\','\\\\\\\\'),'a','b')` — no longer. The difference is in
    the **nesting** of the call, and the query author is not obliged to track it.
    That is why the outcome is checked, not the style: we ask `sqlparse` itself what
    came out.
    """
    try:
        import sqlparse
    except ImportError:
        # ⚠ No parser — no answer either. To lie "clean" here is worse than to say
        # nothing, but there is no reason to knock down acceptance because of an
        # optional dependency: `sqlparse` comes with yoyo, and where yoyo is, so is it.
        return ''

    # ⚠ The count goes by SQL parsing, not by raw lines: a `;` inside a multiline
    # literal is value text, not a boundary; by raw lines the checker invented a
    # merge in a file where `sqlparse` cut everything right.
    wanted = _statement_ends(raw)
    got = len(sqlparse.split(raw))

    if got < wanted:
        return (f'yoyo will cut {got} queries instead of {wanted}: part will travel '
                f'as one line and will not apply')

    return ''


def _statement_ends(text: str) -> int:
    """How many query boundaries a human will see: a `;` that ends a line of
    code — not inside a string literal and not in a comment.

    Quoting is collapsed naively, left to right: a backslash eats nothing. Exactly
    that is how the eye collapses them in doubled `REPLACE`: in the accident line
    `'\\','\\\\'` the quotes balance and the `;` at the tail is real, while a parsing
    by `\\X` pairs, as in `sql_split_masked`, drags that line into a literal to the
    end of the file — and the check misses the real merge. Checked on both accident
    forms: a multiline literal with a `;` inside gives no boundary, a nested
    `REPLACE` — does.
    """
    ends = 0
    quote = None
    pending = False  # `;` is visible; to the line end after it only spaces and tail
    i = 0

    while i < len(text):
        char = text[i]

        if quote:
            if char == quote:
                quote = None
            i += 1
            continue

        if char in SQL_SPLIT_QUOTES:
            quote = char
            pending = False
            i += 1
            continue

        if text.startswith('--', i) or char == '#':
            end = text.find('\n', i)
            i = len(text) if end < 0 else end
            continue

        if char == ';':
            pending = True
        elif char == '\n':
            if pending:
                ends += 1
            pending = False
        elif char.strip():
            pending = False
        i += 1

    return ends + (1 if pending else 0)


def _masked_lines(raw: str) -> list[str]:
    """Lines of the file with block comments and COMMENT literals blanked to X
    (line numbers intact): whatever stays non-latin is the truth in the query."""
    out = _COMMENT_LITERAL.sub(lambda m: ''.join(
        '\n' if c == '\n' else 'X' for c in m.group(0)), raw)
    out = _COMMENT_BLOCK.sub(lambda m: ''.join(
        '\n' if c == '\n' else 'X' for c in m.group(0)), out)
    return out.splitlines()


def _letters_mixed(query: str) -> list[str]:
    """Words where Latin and Cyrillic stand together — a letter swap.

    ⚠ A finding is exactly a mixed word, not Cyrillic by itself:
    `SELECT 'ДО' AS этап` is legal (the breakdown in the file header), while `SELEСT`
    with a Cyrillic `с` is indistinguishable by eye and will not apply.
    """
    return sorted({word for word in _NOT_LETTER.split(query)
                   if word and _CYRILLIC.search(word) and _LATIN.search(word)})


def _unique_on_defaulted(raw: str) -> list[str]:
    """New unique keys leaning on a column with a default.

    Returns:
        the columns of each dangerous key as a string; empty — clean.

    ⚠⚠ The cost of a miss is dated 31.10.2026: such a migration dropped the panel
    for nine minutes. The column `message_id INT NOT NULL DEFAULT 0` entered a new
    `UNIQUE`, accumulated rows each got a zero, and two old records of one pair
    became a duplicate — the `ALTER` refused, the migration rolled back, the app did
    not come up. A rehearsal could not show this: on its own database there are no
    duplicates.

    ⚠⚠ Two tricks are **legal and raise no alarm** — a check that fires on a
    right decision says nothing, and this file already paid for such a one (3988
    findings, see the header):

    * muting by a generated column — `IF(status = 'нужное', поле, NULL)`
      removes the accumulated from the key, because `NULL` in a unique key does not
      count as a duplicate;
    * own duplicate counting in the file — the author recounted them and branches.

    The third trick raises no alarm at all and so needs no place in the list: a
    column that allows `NULL` (`_one_value_for_all`) keeps the accumulated out of
    the key — that is exactly what it does.

    Selectivity was measured on 376 live migrations of two projects: **not a single
    finding**. It fires only on the reproduced accident and on sabotaging each of
    the loopholes.
    """
    defaulted: set[str] = set()
    guarded: set[str] = set()
    if _COUNTS_DUPES.search(raw):
        return []
    # ⚠ The parsing goes in pieces "from ADD to ADD", not one regex over the whole
    # column: a type can carry a comma (`DECIMAL(10,2)`) and parentheses, and the
    # pattern "name … GENERATED" slips on them — catching `COLUMN` instead of the
    # column name.
    for piece in re.split(r'\bADD\s+', raw, flags=re.I)[1:]:
        m = _ADD_COLUMN.match(piece.strip())
        if not m:
            continue
        head = piece.split(';')[0]
        if (at := _GENERATED.search(head)) is not None:
            if re.search(r'\bNULL\b', _brackets_inside(head, head.find(
                    '(', at.end() - 1)), re.I):
                guarded.add(m.group(1).lower())
        elif _one_value_for_all(head):
            defaulted.add(m.group(1).lower())

    out = []
    for m in _ADD_UNIQUE.finditer(raw):
        cols = _brackets_inside(raw, m.end() - 1)
        named = {c.strip(' `\n\t').lower() for c in cols.split(',')}
        if named & defaulted and not named & guarded:
            out.append(', '.join(sorted(named)))
    return out


def _one_value_for_all(head: str) -> bool:
    """Whether accumulated rows get **one** value from this column.

    Args:
        head: the column declaration from `ADD COLUMN` to the query end.

    ⚠⚠ `DEFAULT NULL` is **not** one value but the absence of a value, and a
    unique key on such a column does not touch the accumulated at all: MySQL lets in
    any number of rows where at least one key column is `NULL`.
    Proven by experience both ways: `INT NULL DEFAULT NULL` builds a key over live
    duplicates, `INT NOT NULL DEFAULT 0` on the same data fails with `1062`.

    The price of telling them apart is named: not knowing it, the check declared a
    live migration of a neighbour (`workflow_variable_own`, `workflow_id INT NULL
    DEFAULT NULL`) a mine — i.e. it called to fix something that works.

    ⚠ `NOT NULL` without `DEFAULT` is dangerous too: the `ALTER` will put the
    implicit type default into the accumulated — a zero or an empty string — and
    that is one value for everyone again.
    """
    if re.search(r'\bNOT\s+NULL\b', head, re.I):
        return True
    if not (at := re.search(r'\bDEFAULT\b', head, re.I)):
        return False
    return not re.match(r'\s*NULL\b', head[at.end():], re.I)


def _brackets_inside(raw: str, at: int) -> str:
    """The content of a parenthesis opened at position `at`, counting the nesting.

    ⚠ Not `[^)]*`: a functional index carries its own parentheses inside
    (`(IF(status = 'x', y, NULL))`), and greediness and laziness both lie.
    """
    depth = 0
    for no in range(at, len(raw)):
        if raw[no] == '(':
            depth += 1
        elif raw[no] == ')':
            depth -= 1
            if depth == 0:
                return raw[at + 1:no]
    return ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Acceptance of the migrations directory: rollout order, guards, '
                    'letter swaps, reruns. Executes nothing.')
    ap.add_argument('dir', nargs='?', default='migrations')
    ap.add_argument('--db', action='store_true',
                    help='check against _yoyo_migration of a live database (from .env)')
    ns = ap.parse_args()

    async def _applied() -> list[str]:
        """Applied ids from `_yoyo_migration`: the address from .env, and when it is
       a container — the port published outward by the container holding mysql."""
        from urllib.parse import urlparse
        import subprocess
        import pymysql
        from clacoto_tools.mysql_.mysql_ import mysql_get_url
        from clacoto_tools.mysql_.mysql_host import mysql_host_reachable
        from urllib.parse import unquote
        p = urlparse(mysql_get_url())
        host, port = p.hostname, int(p.port or 3306)
        if not mysql_host_reachable(host, port):
            got = _published_mysql(port)
            if got:
                host, port = got
        conn = pymysql.connect(host=host, port=port, user=p.username,
                               password=unquote(p.password or ''),
                               db=p.path.lstrip('/'))
        with conn.cursor() as cur:
            cur.execute('SELECT migration_id FROM _yoyo_migration')
            ids = [r[0] for r in cur.fetchall()]
        conn.close()
        return ids

    def _published_mysql(container_port: int):
        import subprocess
        done = subprocess.run(
            ['docker', 'ps', '--format', '{{.Names}}\t{{.Ports}}'],
            capture_output=True, text=True)
        for line in (done.stdout or '').splitlines():
            parts = line.split('\t')
            if len(parts) == 2 and 'mysql' in parts[0]:
                m = re.search(r'[^,]*?:(\d+)->%d/tcp' % container_port,
                              parts[1])
                if m:
                    return '127.0.0.1', int(m.group(1))
        return ()

    try:
        ids = asyncio.run(_applied()) if ns.db else ()
        found = mysql_migration_check_check(ns.dir, ids)
        for item in found:
            print(f"{item['kind']:22} {item['file']:46} {item['detail']}")
        print(f'findings: {len(found)}')
    except Exception as err:
        raise SystemExit(f'error: {err}')
