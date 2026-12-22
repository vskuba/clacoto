"""The query line for the journal: the same, but without secrets in the values.

Search: sql query line for the journal without secrets, query and values with passwords masked, log a query safely
Documentation: mysql_query

## Why

The journal prints every query together with its values (`| Args: (...)`), and this is
right: without values the line "UPDATE ... WHERE id = %s" answers none of the
debugging questions. But through those same values the journal receives everything the machine
authorizes itself with:

* an account password on someone else's site — as a plain `INSERT` argument;
* the cookie set after a login (`storage_state`) — whole, by kilobytes;
* passwords and keys inside a JSON settings column;
* a proxy connection string together with the channel password.

The journal also travels beyond the machine itself: it is read in consoles, copied into
chats, handed to support and stored for months. A secret that gets there is considered
disclosed — rotating it is cheaper than proving otherwise.

## How it is solved

Two ways to recognize a secret, and they work together.

**By column name.** We parse the query and match each `%s` with the column name
it goes into: `SET password = %s` — the third argument, `INSERT INTO t (a, b)
VALUES (%s, %s)` — by the column list. A name from `MYSQL_LOG_SECRET_COLUMNS` —
the value is replaced by the mark in full.

**By content.** The `settings` column is hardly secret — it holds addresses and
deadlines — but `"api_password": "…"` inside it is. Such pairs in JSON and the password
in `scheme://user:pass@host` are cut out of any value, wherever it goes.

⚠ **An empty value stays empty instead of turning into the mark.** "The password did not
arrive" is the most common trouble in these places, and it must be told apart at a glance.
The length is not shown either: by itself it is a hint to whoever guesses.

⚠ **The query parsing need not be complete.** If the column is not recognized, the value
is printed as is, and this is deliberate: the journal must not fall silent where parsing
tripped over an unfamiliar query shape. This does not weaken protection — secrets by
content are caught anyway.
"""

import re

# What replaces a secret. Three dots, not asterisks: an asterisk occurs in the values
# themselves, and "***" in the journal would read as part of the data.
MYSQL_LOG_MARK = '•••'

# Columns whose value is secret **always**, whatever it is. The list is by meaning,
# not by project: the names are the same everywhere accounts exist at all.
MYSQL_LOG_SECRET_COLUMNS = ('password', 'passwd', 'pass_hash', 'password_hash',
                            'secret', 'token', 'api_key', 'apikey', 'private_key',
                            'cookie', 'cookies', 'storage_state', 'proxy_url',
                            'credentials', 'auth')

# Keys inside JSON whose value is secret. The same list by meaning; searched by
# containment, so both `companion_password` and `api_password` match.
MYSQL_LOG_SECRET_KEYS = ('password', 'passwd', 'secret', 'token', 'api_key',
                         'apikey', 'private_key', 'cookie')

# ⚠ The column name is taken **right** before `%s`: `SET password = %s`. A dot in the name
# (`g.password`) and backticks are trimmed — only the name is compared.
_BEFORE = re.compile(r'[`"\[]?([A-Za-z_][\w.]*)[`"\]]?\s*(?:=|<=>|<>|!=|>=|<=|>|<|\bLIKE\b)\s*$',
                     re.IGNORECASE)

# The column list of an `INSERT`: the `%s` inside `VALUES` are spread over it.
_INSERT = re.compile(r'INSERT\s+(?:IGNORE\s+)?INTO\s+[`"\w.]+\s*\(([^()]*)\)\s*VALUES',
                     re.IGNORECASE)

# A "key: value" pair in JSON. The quotes may be escaped (`\"`), when the JSON
# sits as a string inside JSON — hence `\\?` in three places.
_JSON_PAIR = re.compile(
    r'(\\?"[^"\\]*(?:' + '|'.join(MYSQL_LOG_SECRET_KEYS) + r')[^"\\]*\\?"\s*:\s*\\?")'
    r'([^"\\]+)(\\?")', re.IGNORECASE)

# The insert tail whose `%s` do not belong to the column list.
_ON_DUPLICATE = re.compile(r'\bON\s+DUPLICATE\s+KEY\b', re.IGNORECASE)

# The password in a connection string: `scheme://user:pass@host`.
_URL_AUTH = re.compile(r'(://[^\s/@:]+:)([^\s/@]+)(@)')


def mysql_log_line(query, args=None) -> str:
    """The finished line for the journal: the query and the values, with secrets replaced by the mark.

    Search: journal line of a query with masked values, sql plus params without secrets, one logged query line

    Args:
        query: the query itself, as it goes to the database.
        args: a tuple of values or `None`.

    Returns:
        str: `[MySQL SQL]: <query> | Args: (...)`; without values — the query alone.

    ⚠ **It throws nothing.** This is a journal: it must print a line for any
    input, including one parsing never expected. If it trips — we print as it
    was, as long as the query is not lost.
    """
    if not args:
        return f'[MySQL SQL]: {query}'

    try:
        safe = mysql_log_args(query, args)
    except Exception:
        safe = args

    return f'[MySQL SQL]: {query} | Args: {safe}'


def mysql_log_args(query, args):
    """The query values with the secrets cut out. The shape — the same as the input's.

    Search: query params with secrets cut out, same shape values secrets removed, scrubbed params for the journal

    Separate from `mysql_log_line`: the values are needed by whoever prints them itself —
    in a report, in a trace, in a refusal text.

    A tuple and a list are parsed by position; everything else (a dict of named
    parameters, a single value) is cleaned by content — there is nothing to match
    them to columns with.
    """
    if isinstance(args, (list, tuple)):
        names = _names(str(query), len(args))
        out = [_value(one, names[i] if i < len(names) else '')
               for i, one in enumerate(args)]

        # The tuple is rebuilt as a tuple, not `type(args)(...)`: a named
        # tuple's constructor takes fields one by one, and a list does not fit there.
        return tuple(out) if isinstance(args, tuple) else out

    if isinstance(args, dict):
        return {key: _value(one, str(key)) for key, one in args.items()}

    return _value(args, '')


def mysql_log_secret(name: str) -> bool:
    """Whether a column with such a name is secret. Useful outside the journal too.

    Search: is this column name secret, secret column check by name, does this column hold secrets

    Comparison by containment: `api_password`, `password_hash` and `user_token`
    all three match — otherwise the list would have to be amended for every project, and
    it is a shared one.
    """
    low = str(name or '').rsplit('.', 1)[-1].strip('`"[] ').lower()

    return any(one in low for one in MYSQL_LOG_SECRET_COLUMNS)


# ── Private ────────────────────────────────────────────────────────────────

def _names(query: str, count: int) -> list[str]:
    """The column name for each `%s`, in order. Not parsed — an empty string.

    Two forms, and both occur in every project:

    * `INSERT INTO t (a, b) VALUES (%s, %s)` — by the column list. The list
      repeats in a circle: a multi-row insert enumerates `VALUES` in batches, and
      their columns are the same ones;
    * everything else (`SET a = %s`, `WHERE b = %s`) — by the text before `%s`.
    """
    out, columns = [], []
    values_from, values_to = -1, -1

    found = _INSERT.search(query)
    if found:
        columns = [one.strip().strip('`"[] ') for one in found.group(1).split(',')]
        values_from = found.end()
        # ⚠ The `ON DUPLICATE KEY UPDATE x = %s` tail is excluded from the `VALUES` area:
        # its `%s` stand after the column list but have nothing to do with it, and
        # spreading them in a circle would mean declaring anything and everything secret.
        dup = _ON_DUPLICATE.search(query, values_from)
        values_to = dup.start() if dup else len(query)

    seen = 0
    for spot in re.finditer(r'%s', query):
        if columns and values_from <= spot.start() < values_to:
            out.append(columns[seen % len(columns)])
            seen += 1
            continue

        before = _BEFORE.search(query[:spot.start()])
        out.append(before.group(1) if before else '')

    return out + [''] * max(0, count - len(out))


def _value(one, name: str):
    """One value: a secret one gets the mark, the rest — with its content scrubbed."""
    if mysql_log_secret(name):
        # An empty stays empty: "did not arrive" and "not shown" are different things.
        return one if one in (None, '', b'') else MYSQL_LOG_MARK

    if isinstance(one, str):
        return _clean(one)

    if isinstance(one, bytes):
        try:
            return _clean(one.decode('utf-8', 'replace')).encode('utf-8')
        except Exception:
            return one

    return one


def _clean(text: str) -> str:
    """Cuts secrets out of the content — with the shared rules, not its own.

    ⚠ **The rules live in `logging_/logging_secret.py`**, because they are needed not only
    by the database journal: someone else's site response body also goes into the journal and may also
carry a password. Two copies of these regexes would diverge the very first day someone
    extends the key list — and would diverge silently: the journal would look
    scrubbed.
    """
    from clacoto_tools.logging_.logging_secret import logging_secret_clean

    return logging_secret_clean(text)
