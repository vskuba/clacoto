"""
A SQL file into separate statements: on `;` outside strings, names and comments.

Search: split a sql file into statements, semicolon outside strings and comments, dump file to separate queries
Documentation: sql_split

It seems like `sql.split(';')`. That is what people write, and it works exactly until
the first hand-written file: the semicolon lives inside values (prompts have dozens),
inside names in backticks and inside the file header where a human explains why the
migration is needed. Naive splitting tears a statement in half, and half of it leaves
for the database as a separate junk query.

## ⚠⚠ Comments must be parsed too, not only quotes

A copy of this function in the layer understood quotes but not comments: "seed files
are made by the export, not by a hand, and a `--` comment with a semicolon never
happens in them". For an export that is true. For migrations — no, and the price shows
in numbers: of 232 migration files of a neighbouring project **136** were parsed
wrong. The header stuck to the first statement, and the initial schema diverged in
count too — 108 statements against 125.

So the parsing here is one and complete: it suits both a machine dump and a
hand-written file. The reverse is false, and exactly this disagreement spread two
copies apart.

## ⚠ What counts as a boundary

- `'`, `"` and `` ` `` open a piece inside which `;` is text, not a separator.
  Backticks too: a column name with a semicolon is possible, and in it the parsing
  must stay silent.
- `\\` inside a string eats the next character as a pair — else `\\'` would
  close the string not where it is closed, and the rest of the file would be parsed
  upside down.
- `--` and `#` to the end of the line are **dropped**: a comment is not a statement,
  and handing it to the caller would mean offering it for execution.
"""

# What opens a piece inside which `;` stops being a separator. The backtick here is
# not for beauty — it is a column name, and a semicolon inside it is possible.
SQL_SPLIT_QUOTES = ("'", '"', '`')


def sql_split_statements(sql: str) -> list[str]:
    """
    Break SQL text into separate statements.

    Search: break sql into separate statements, split on semicolons not inside strings, sql dump into single queries

    Args:
        sql: file content — a dump, a migration, a one-off script.

    Returns:
        Statements without the trailing `;`, empties dropped. Comments are thrown
        away: a statement made of a header alone is not returned at all.

    ⚠ This is a parse of **text**, not of SQL: there is no grammar and no command
    understanding here. The task is exactly one — find the `;` that truly are
    separators. A full parser would cost more than the task and at the same time
    break on the first dialect extension.
    """
    statements, buf = [], []
    quote = None
    i = 0
    text = str(sql or '')

    while i < len(text):
        char = text[i]

        if quote:
            buf.append(char)
            # The escaped character is taken as a pair: a single `\'` would
            # otherwise close the string and lead the parsing into junk to the end.
            if char == '\\' and i + 1 < len(text):
                buf.append(text[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue

        if char in SQL_SPLIT_QUOTES:
            quote = char
            buf.append(char)
            i += 1
            continue

        # A comment to the end of the line. Inside it `;` is header text, not a
        # separator; the comment itself does not enter the statement.
        if text.startswith('--', i) or char == '#':
            end = text.find('\n', i)
            i = len(text) if end < 0 else end
            continue

        if char == ';':
            statements.append(''.join(buf).strip())
            buf = []
            i += 1
            continue

        buf.append(char)
        i += 1

    tail = ''.join(buf).strip()
    if tail:
        statements.append(tail)

    return [one for one in statements if one]


def sql_split_masked(sql: str) -> str:
    """
    SQL text where string and comment contents are beaten down to `X`, lines intact.

    Search: sql with strings beaten to x letters, masked sql text for searching signs, sql skeleton with comments blanked

    It is for those who search SQL for **signs**, not commands: a letter swap in a
    keyword, a non-breaking space, a dash instead of a minus. Only syntax remains
    outside — names, keywords, numbers, — and any finding in it is real.

    Args:
        sql: file content — a migration, a dump, a one-off script.

    Returns:
        Text of the same length in lines and characters: every sign inside quotes and
        comments replaced with `X`, line breaks in place. The line number in the
        answer matches the line number in the source.

    ⚠⚠ Quotes, backslashes and comments are parsed in ONE pass, and the order here is
    not a matter of taste. Cutting comments before quotes is impossible — an
    apostrophe in the header prose would open a literal and black out half the file;
    blinding quotes before comments is impossible — a `--` inside prompt text would
    tear the literal's tail off. Both orders were already tried on a migration
    catalog and gave 677 and 64 false findings respectively.

    ⚠ This is a parse of text, not of SQL: there is no grammar here, like its file
    neighbour. The task is exactly one — separate data from syntax.
    """
    text = str(sql or '')
    out = []
    quote = None
    i = 0

    while i < len(text):
        char = text[i]

        if quote:
            # ⚠ The escaped sign is taken as a pair: a single `\'` would otherwise
            # close the string and lead the parsing into junk to the end.
            if char == '\\' and i + 1 < len(text):
                out.append('X')
                out.append('\n' if text[i + 1] == '\n' else 'X')
                i += 2
                continue
            if char == quote:
                quote = None
                out.append(char)
            else:
                out.append('\n' if char == '\n' else 'X')
            i += 1
            continue

        if char in SQL_SPLIT_QUOTES:
            quote = char
            out.append(char)
            i += 1
            continue

        if text.startswith('--', i) or char == '#':
            end = text.find('\n', i)
            end = len(text) if end < 0 else end
            out.append('X' * (end - i))
            i = end
            continue

        out.append(char)
        i += 1

    return ''.join(out)
