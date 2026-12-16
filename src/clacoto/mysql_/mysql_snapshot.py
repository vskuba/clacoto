"""
The same data in two databases: what diverged, if you drop the auto-numbers.

Search: same data in two databases compared, row diffs ignoring auto ids, what diverged between staging and prod

Comparing production with the working database is needed constantly — prompts, settings, and
registries are edited both here and there. A naive comparison does not work: the bases have their
own `id`s, and rows identical in meaning differ by every number. Therefore comparison goes
**by key** (what identifies a row: a name, a position), and references between rows
are reduced to that same key.

The live price of the question. Checking twelve workflows gave "all differ" — in fact
one step number inside JSON differed. A manual fingerprint via `GROUP_CONCAT`
lied differently: it silently cuts the result at a kilobyte, and two different step sets
gave the same hash.

## What a "reference" is

A row may point at another row of the same table: a `step_id` in a transition's JSON,
a number inside a variable's name (`tool_45_result_str`). After a move
between databases such a reference leads into emptiness, and this is the **quietest**
of breakages: the variable is not there — a section of the prompt simply disappears,
and the answer looks ordinary.

`--ref` describes where to look for them. Without it the check will show a false difference
at every reference. Measured on a live task: 23 "differences" without it and 2 real ones with it.

⚠ **There are usually several kinds of references, and you find them only by the residue.**
The order of work is: run without `--ref`, look at how the rows differ, and add
your own for each kind of number. For workflows there came out three:

    --ref 'metadata:_(\\d+)_result'          # a step number in a variable name
    --ref 'metadata:"step_id":\\s*"(\\d+)"'   # a transition's reference
    --ref 'metadata:"workflow_id":\\s*(\\d+)' # a subworkflow call

## ⚠⚠ Comparing the bases does not catch a breakage that is the same in both

This is the second question, and it **does not reduce to the first**. A live case: for three
steps out of seven the list inside JSON lay as a string instead of an array, the engine fell
over at every visit — while the check was silent, because production and the working one were
broken **identically**. The bases matching does not mean both are correct; it means
only that they are identical.

That is why there is `mysql_snapshot_shape` — an inspection of the shape **inside one**
database, without the second one. It asks not "what diverged" but "what here is unlike
its neighbours":

    type mix     one JSON path, but rows have different value kinds
                 (7 rows ARRAY, 3 rows STRING — those three are broken)
    swallowed    a string that itself parses as an object or an array
                 (a container folded into text: `"[{\\"a\\": 1}]"`)

⚠ The second tell is stronger than the first and is needed separately: if the field exists
**only** in the broken rows, there is no majority and nothing to compare against, while
"a string with JSON inside" is visible on its own.

## What it does not do

It does not carry. It shows what diverged — the human decides; half of the
differences turn out to be an edit that is exactly what must not be overwritten.

It also does not judge the shape: a type mix can be legitimate (a field is then empty, then
filled). The tool names the place, the human decides.
"""
import argparse
import base64
import json
import re
import subprocess
import sys
from pathlib import Path

# The file is run by path (`python3 clacoto/mysql_/mysql_snapshot.py`). Then
# the file's directory sits first on the path, and in it — `mysql_.py`; when searching,
# `import mysql_` the plain module beats the package without `__init__.py`. Therefore we
# remove our own directory from the paths and put `clacoto` at the front.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

# MySQL's concat limit by default is 1024 characters, and `GROUP_CONCAT` cuts silently.
# A fingerprint from a truncated string matches across different sets: that is how
# a difference in three steps out of twenty-four was once lost.
MYSQL_SNAPSHOT_CONCAT_MAX = 100_000_000

# How many characters of a value to show in the report. Further there is nothing
# to read anyway: a three-kilobyte prompt is not compared by eye, for that there is `--full`.
MYSQL_SNAPSHOT_VALUE_CUT = 70

# How deep to inspect the JSON shape. Two levels is not a compromise but a measure:
# `$.llm_to_json_variable` sits on the first, `$.workflow_invoke.outputs_map` on the
# second, and deeper the data begins, where a type mix is legal.
MYSQL_SNAPSHOT_SHAPE_DEPTH = 2

# How many example rows to name per kind. More is not needed: three show what
# the group is, and the full list is in the database.
MYSQL_SNAPSHOT_SHAPE_SHOW = 3


def mysql_snapshot_take(table: str, key: str, where: str = '',
                        source: str = '') -> dict:
    """
    Take a slice of the table: compare databases with each other, rows by key.

    Search: take a slice of a table for comparison, rows by key for diffing databases, snapshot rows of one table

    Args:
        table: the table.
        key: key fields comma-separated — what identifies a row in both bases
            (`name` or `workflow_id,position`). ⚠ Not `id`: the bases have their own
            auto-numbers, and by them no row will match.
        where: a selection condition without the word `WHERE`.
        source: empty — the local base; otherwise a command printing TSV
            (for example, a trip to production over ssh).

    Returns:
        `{'rows': {key: {field: value}}, 'ids': {id: key}}`.
        `ids` is needed to reduce references to keys: it holds the row number of this base.

    Raises:
        RuntimeError: the query did not execute.
    """
    return _rows_read(table, _key_fields(key), where, source)


def mysql_snapshot_sql(table: str, key: str, where: str = '',
                       columns: tuple = ()) -> str:
    """
    The query by which the slice is taken from the **second** base: its command is written by the human.

    Search: query taking the slice from the second db, the operator command for the other database, second side of the snapshot

    Args:
        table: the table.
        key: key fields comma-separated.
        where: a selection condition without the word `WHERE`.
        columns: column names; empty — we will ask the local base.

    Returns:
        Ready SQL printing three TSV columns: `id`, the key in base64, the body in
        base64 — exactly what `--other` expects.

    Raises:
        RuntimeError: no columns were given and the local base does not know the table.

    ⚠⚠ **Earlier this query was built, silently discarded, and moreover was
    wrong.** `_rows_read` received it as an argument and never used it, while
    inside stood `CAST(table AS JSON)` — a construct that does **not exist** in MySQL:
    `Unknown column 'agent_workflow' in 'field list'`. Dead code meanwhile
    looked like a contract, and the human copied the second base's command off it.
    Nobody checks unrunnable code — that is its property, not an accident.

    ⚠ The row is assembled by `JSON_OBJECT` over the column names: there is no other
    way to turn a table row into JSON in MySQL. The names are taken from the local base —
    the bases share a schema, otherwise there would be nothing to compare.

    ⚠⚠ `id` does **not** enter the body, and this is mandatory: the bases have their own
    auto-numbers, and had it gotten inside — every row would have shown a difference. The local
    side drops it too (`_rows_read`), the rule is one for both.

    ⚠ `CHAR(30)` as the key separator, not `'\\x1e'`: MySQL would have read the second as
    the text "x1e" — the same trap that spoiled nine records in `sql_build`.
    """
    fields = _key_fields(key)
    names = [str(one) for one in columns] or _columns_of(table)
    body = ', '.join(f"'{name}', `{name}`" for name in names if name != 'id')

    return (f'SET SESSION group_concat_max_len = {MYSQL_SNAPSHOT_CONCAT_MAX};'
            f' SELECT `id`, TO_BASE64(CONCAT_WS(CHAR(30), '
            + ', '.join(f'IFNULL(CAST(`{f}` AS CHAR), CHAR(0))' for f in fields)
            + f')), TO_BASE64(JSON_OBJECT({body}))'
            + f' FROM `{table}`' + (f' WHERE {where}' if where else ''))


def mysql_snapshot_diff(left: dict, right: dict, refs: tuple = ()) -> list:
    """
    How the slices differ in meaning, with references reduced to keys.

    Search: how two slices differ in meaning, row diffs with references reduced to keys, which rows diverged

    Args:
        left: the first base's slice (usually production).
        right: the second base's slice.
        refs: reference fields as `field` or `field:expression`, where the expression is
            a regex with one number group. Example:
            `('metadata:"step_id":\\s*"(\\d+)"',)`.

    Returns:
        A list of records `{'key', 'field', 'left', 'right', 'kind'}`; `kind` is
        `only_left`, `only_right`, or `changed`.

    ⚠ References are reduced **before** comparing, not after: otherwise each of them would
    give a false difference, and the real one would drown among them.
    """
    left_rows = _refs_resolve(left, refs)
    right_rows = _refs_resolve(right, refs)
    out = []

    for row_key in sorted(set(left_rows) | set(right_rows)):
        a, b = left_rows.get(row_key), right_rows.get(row_key)
        if a is None:
            out.append({'key': row_key, 'field': '', 'left': None,
                        'right': '', 'kind': 'only_right'})
            continue
        if b is None:
            out.append({'key': row_key, 'field': '', 'left': '',
                        'right': None, 'kind': 'only_left'})
            continue
        for field in sorted(set(a) | set(b)):
            if str(a.get(field)) != str(b.get(field)):
                out.append({'key': row_key, 'field': field,
                            'left': a.get(field), 'right': b.get(field),
                            'kind': 'changed'})

    return out


def mysql_snapshot_format(diff: list, left_name: str = 'left',
                          right_name: str = 'right', full: bool = False) -> str:
    """The differences report in words. Empty — they match.

    Search: row diff report in words, slices match message, render the data comparison
    """
    if not diff:
        return 'they match completely'

    lines, seen = [], None
    for item in diff:
        if item['key'] != seen:
            seen = item['key']
            lines.append(f"\n── {item['key']}")
        if item['kind'] == 'only_left':
            lines.append(f'   only in "{left_name}"')
            continue
        if item['kind'] == 'only_right':
            lines.append(f'   only in "{right_name}"')
            continue
        lines.append(f"   {item['field']}:")
        lines.append(f"     {left_name}:  {_cut(item['left'], full)}")
        lines.append(f"     {right_name}: {_cut(item['right'], full)}")

    changed = len({one['key'] for one in diff})
    lines.append(f'\nrows with differences: {changed}')

    return '\n'.join(lines).lstrip('\n')


def mysql_snapshot_shape(snapshot: dict,
                         depth: int = MYSQL_SNAPSHOT_SHAPE_DEPTH) -> list:
    """
    An inspection of the JSON shape inside **one** database: what here is unlike its neighbours.

    Search: json column shape inside one database, values unlike their neighbours, odd json in a column

    Args:
        snapshot: a slice from `mysql_snapshot_take`.
        depth: up to what nesting level to look.

    Returns:
        A list of records `{'kind', 'field', 'path', 'types', 'keys'}`, where `kind` is
        `conflict` (one path, different value kinds) or `swallowed` (a string that
        holds an object or an array).

    ⚠⚠ **The absence of a path is not a type mix.** A tool step has
    `$.tool_invoke`, a model step does not have it at all, and this is the norm: only
    the rows where the path **is present** are compared. Count otherwise and half the
    report turns out to be noise, and people stop reading it.
    """
    kinds, swallowed = {}, {}

    for row_key, body in (snapshot.get('rows') or {}).items():
        for field, value in (body or {}).items():
            got = _json_container(value)
            if got is None:
                continue
            _shape_walk(got, field, '$', row_key, depth, kinds, swallowed)

    out = []

    for (field, path), seen in sorted(kinds.items()):
        if len(seen) < 2:
            continue
        out.append({'kind': 'conflict', 'field': field, 'path': path,
                    'types': {name: sorted(keys) for name, keys in seen.items()},
                    'keys': []})

    for (field, path), keys in sorted(swallowed.items()):
        out.append({'kind': 'swallowed', 'field': field, 'path': path,
                    'types': {}, 'keys': sorted(keys)})

    return out


def mysql_snapshot_shape_format(found: list, full: bool = False) -> str:
    """The shape-inspection report in words. Empty — nothing to nitpick.

    Search: shape inspection report, nothing to nitpick message, render the json shape findings
    """
    if not found:
        return 'the shape is even: no type mix and no swallowed containers'

    lines = []

    for item in found:
        where = f"{item['field']}{item['path'][1:]}" if item['path'] != '$' \
            else item['field']

        if item['kind'] == 'swallowed':
            keys = item['keys'] if full else item['keys'][:MYSQL_SNAPSHOT_SHAPE_SHOW]
            lines.append(f'\n── {where}: a string, and JSON inside')
            lines.append(f"   rows: {len(item['keys'])}"
                         f" — {_keys_show(item['keys'], keys)}")
            continue

        lines.append(f'\n── {where}: value types do not agree')
        for name, keys in sorted(item['types'].items(),
                                 key=lambda pair: (-len(pair[1]), pair[0])):
            show = keys if full else keys[:MYSQL_SNAPSHOT_SHAPE_SHOW]
            lines.append(f'   {name}: {len(keys)} — {_keys_show(keys, show)}')

    lines.append(f'\nsuspicious spots: {len(found)}')

    return '\n'.join(lines).lstrip('\n')


def _json_container(value):
    """The value as an object or an array — or `None` if it is not a container.

    ⚠ A JSON column arrives sometimes parsed, sometimes a string: from the local base through
    the driver it is a string, from a foreign command — already parsed. We read both kinds, otherwise
    the inspection would work from one side only and be silent from the other.
    """
    if isinstance(value, (dict, list)):
        return value

    if not isinstance(value, str):
        return None

    text = value.strip()
    if not text or text[0] not in '{[':
        return None

    try:
        got = json.loads(text)
    except ValueError:
        return None

    return got if isinstance(got, (dict, list)) else None


def _shape_walk(node, field: str, path: str, row_key: str, depth: int,
                kinds: dict, swallowed: dict) -> None:
    """Walk a JSON level, noting each path's kind and the swallowed containers.

    ⚠ We do not descend into arrays: a path with a number (`$.items[7]`) has nothing to compare
    against — under the same number a neighbouring row holds another element. The array
    is noted whole, with kind `ARRAY`.
    """
    if depth <= 0 or not isinstance(node, dict):
        return

    for name, value in node.items():
        here = f'{path}.{name}'
        kinds.setdefault((field, here), {}).setdefault(
            _json_kind(value), set()).add(row_key)

        # ⚠ We look for a swallowed container **inside** the parsed JSON, not at the
        # column as a whole: the column itself is a legitimate string with JSON, and counting
        # it as a tell would mean raising an alarm at every row of the table.
        if isinstance(value, str) and _json_container(value) is not None:
            swallowed.setdefault((field, here), set()).add(row_key)

        if isinstance(value, dict):
            _shape_walk(value, field, here, row_key, depth - 1, kinds, swallowed)


def _json_kind(value) -> str:
    """The value's kind in the same words MySQL's `JSON_TYPE` uses.

    ⚠ The words are deliberately not our own: finding `STRING` in the report, the human checks
    the finding with a `SELECT JSON_TYPE(…)` query word for word, without translation.

    ⚠ `bool` is checked **before** `int`: in Python it is int's subclass, and the
    reverse order would call `true` an integer.
    """
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return 'BOOLEAN'
    if isinstance(value, dict):
        return 'OBJECT'
    if isinstance(value, list):
        return 'ARRAY'
    if isinstance(value, str):
        return 'STRING'
    if isinstance(value, int):
        return 'INTEGER'
    if isinstance(value, float):
        return 'DOUBLE'

    return type(value).__name__.upper()


def _keys_show(all_keys: list, show: list) -> str:
    """An enumeration of keys with an "and N more" tail."""
    tail = len(all_keys) - len(show)

    return ', '.join(show) + (f' and {tail} more' if tail > 0 else '')


def _columns_of(table: str) -> list:
    """The column names of a table in the local base."""
    from clacoto.mysql_.mysql_query import mysql_query_run

    got = mysql_query_run(
        'SELECT `column_name` AS nm FROM `information_schema`.`columns`'
        ' WHERE `table_schema` = DATABASE() AND `table_name` = %s'
        ' ORDER BY `ordinal_position`', (str(table),))
    names = [str(row.get('nm')) for row in got['rows']]

    if not names:
        raise RuntimeError(
            f'the local base does not know the table `{table}` — pass the columns as an argument')

    return names


def _key_fields(key: str) -> list:
    """The key fields as a list — or a refusal if there is no key."""
    fields = [one.strip() for one in str(key).split(',') if one.strip()]

    if not fields:
        raise RuntimeError('a key is needed: what identifies a row in both bases')

    return fields


def _rows_read(table: str, fields: list, where: str, source: str) -> dict:
    """Run the query here or through a foreign command and parse the TSV."""
    if source and source.startswith('@'):
        # A slice taken in advance: `--other @file`. The safe path and the only one
        # if the second base is behind seven doors — the command there is written by the human,
        # while a ready TSV is carried here.
        lines = Path(source[1:]).read_text(encoding='utf-8').splitlines()
    elif source:
        # ⚠ `shell=True` here is deliberate: `source` is a command the operator
        # would type themselves (`ssh host "docker exec … mysql -e '…'"`), with quotes
        # three layers deep. Parsing it as an argument list is impossible without taking the
        # tool's meaning away. There is no foreign input here: the string comes from our own
        # command line. Where this bothers — there is `--other @file`.
        raw = subprocess.run(source, shell=True, capture_output=True,
                             text=True, timeout=300)
        if raw.returncode:
            raise RuntimeError(f'the source did not answer: {raw.stderr.strip()[:200]}')
        lines = raw.stdout.splitlines()
    else:
        from clacoto.mysql_.mysql_query import mysql_query_run

        got = mysql_query_run(_select_plain(table, fields, where))
        lines = ['\t'.join([str(row['id']),
                            _b64(_join_key(row, fields)),
                            _b64(json.dumps(
                                {k: v for k, v in row.items() if k != 'id'},
                                ensure_ascii=False, sort_keys=True, default=str))])
                 for row in got['rows']]

    rows, ids = {}, {}
    for line in lines:
        part = line.rstrip('\n').split('\t')
        if len(part) != 3:
            continue
        row_id, key_b64, body_b64 = part
        key = _unb64(key_b64).replace('\x1e', ' / ')
        try:
            body = json.loads(_unb64(body_b64))
        except ValueError:
            # ⚠ The body did not parse as JSON — we put it in as is, under a service key.
            # The name is in Latin: Cyrillic in identifiers and keys is forbidden
            # (`code_rules.md`, §1.2), and the `tool_typo --cyrillic` check saw it.
            body = {'_raw': _unb64(body_b64)}
        rows[key] = body
        ids[int(row_id)] = key

    return {'rows': rows, 'ids': ids}


def _select_plain(table: str, fields: list, where: str) -> str:
    """The query for the local base: we will parse on the Python side."""
    return (f'SELECT * FROM `{table}`' + (f' WHERE {where}' if where else ''))


def _join_key(row: dict, fields: list) -> str:
    return '\x1e'.join(str(row.get(f, '')) for f in fields)


def _refs_resolve(snapshot: dict, refs: tuple) -> dict:
    """Replace row numbers with their keys — in all reference fields."""
    ids = snapshot.get('ids') or {}
    rows = {k: dict(v) for k, v in (snapshot.get('rows') or {}).items()}
    if not refs:
        return rows

    for spec in refs:
        field, _, pattern = str(spec).partition(':')
        pattern = pattern or r'_(\d+)_result'
        for body in rows.values():
            if field not in body or body[field] is None:
                continue
            body[field] = re.sub(
                pattern,
                lambda m: str(m.group(0)).replace(
                    m.group(1), f'«{ids.get(int(m.group(1)), "?")}»'),
                str(body[field]))

    return rows


def _b64(text: str) -> str:
    return base64.b64encode(str(text).encode('utf-8')).decode()


def _unb64(text: str) -> str:
    """The base64 parsing as MySQL prints it.

    ⚠ `TO_BASE64` **breaks the line every 76 characters**, and in TSV the break
    arrives as a literal `\\n`. We remove both kinds of whitespace garbage here, not
    in the caller: otherwise everyone taking a slice would stumble on this themselves —
    the error message ("485 cannot be 1 more than a multiple of 4") says nothing
    about the reason.
    """
    raw = re.sub(r'\s|\\n', '', str(text))

    return base64.b64decode(raw + '=' * (-len(raw) % 4)).decode('utf-8', 'replace')


def _cut(value, full: bool) -> str:
    if value is None:
        return '—'
    text = ' '.join(str(value).split())

    return text if full or len(text) <= MYSQL_SNAPSHOT_VALUE_CUT \
        else text[:MYSQL_SNAPSHOT_VALUE_CUT] + f'… ({len(text)} chars)'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Checking one table in two databases by meaning, not by id.')
    parser.add_argument('table', help='the table')
    parser.add_argument('--key', required=True,
                        help='what identifies a row: `name` or `wf_id,position`')
    parser.add_argument('--where', default='', help='a selection condition without WHERE')
    parser.add_argument('--other', default='',
                        help='a command printing the second base slice in TSV '
                             '(id, key base64, body base64); not needed for '
                             '--sql and --shape')
    parser.add_argument('--ref', action='append', default=[],
                        help='a reference field: `field` or `field:regex-with-a-group`')
    parser.add_argument('--shape', action='store_true',
                        help='an inspection of the JSON shape inside a base, without the second one: '
                             'a type mix and swallowed containers')
    parser.add_argument('--depth', type=int, default=MYSQL_SNAPSHOT_SHAPE_DEPTH,
                        help='the depth of the shape inspection')
    parser.add_argument('--sql', action='store_true',
                        help='print the query for the second base and exit')
    parser.add_argument('--full', action='store_true', help='do not cut values')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    try:
        if args.sql:
            print(mysql_snapshot_sql(args.table, args.key, args.where))
            raise SystemExit(0)

        here = mysql_snapshot_take(args.table, args.key, args.where)

        # ⚠ The shape inspection goes **before** the comparing and on its own: it does not
        # need the second base, and a breakage identical in both is visible to it only.
        if args.shape:
            found = mysql_snapshot_shape(here, args.depth)
            print(json.dumps(found, ensure_ascii=False, indent=2, default=str)
                  if args.json else mysql_snapshot_shape_format(found, args.full))
            raise SystemExit(0)

        if not args.other:
            raise SystemExit('error: --other is needed (or --shape / --sql)')

        there = mysql_snapshot_take(args.table, args.key, args.where, args.other)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')

    got = mysql_snapshot_diff(there, here, tuple(args.ref))

    if args.json:
        print(json.dumps(got, ensure_ascii=False, indent=2, default=str))
    else:
        print(mysql_snapshot_format(got, 'that base', 'this base', args.full))
