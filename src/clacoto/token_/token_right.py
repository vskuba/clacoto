"""The rights a token can carry: one row per right.

Search: token rights registry, which rights a token has, events jobs token rights,
add a token right.

Documentation: token_api

Every right the API checks is declared here once, in `TOKEN_RIGHT_ROWS`; the service, the
terminal and the token store read this one table. A new right is one new row.
"""

# One row per right: its name and what it lets a token do. The order is the order `list` prints.
TOKEN_RIGHT_ROWS = (
    {'name': 'events', 'meaning': 'Read and add events of the Events page through the API.'},
    {'name': 'jobs', 'meaning': 'Register, list, drop and run jobs through the API.'},
    {'name': 'human', 'meaning': 'Add, list and answer human decision questions through the API.'},
)
# The names alone, in table order.
TOKEN_RIGHTS = tuple(row['name'] for row in TOKEN_RIGHT_ROWS)


def token_right_table() -> dict:
    """The rights table as a name -> meaning map, in table order.

    Search: token rights table, rights and their meaning.
    """
    return {row['name']: row['meaning'] for row in TOKEN_RIGHT_ROWS}


def token_right_check(right) -> bool:
    """Whether `right` is one of the table's rights.

    Search: check a token right name, is a right declared.
    """
    return isinstance(right, str) and right in TOKEN_RIGHTS


def token_right_parse(text) -> list:
    """Parse `--can events,jobs` into a cleaned, known right list; unknown names raise ValueError.

    Search: parse token rights list, --can events jobs.

    Args:
        text: comma-separated right names, or a list/tuple of names.

    Returns:
        list: the rights in table order, without repeats.

    Raises:
        ValueError: an empty value or a name that is not in the registry.
    """
    if isinstance(text, (list, tuple)):
        names = [str(one).strip() for one in text]
    elif isinstance(text, str):
        names = [one.strip() for one in text.split(',')]
    else:
        names = []
    names = [one for one in names if one]
    if not names:
        raise ValueError('at least one right is required: ' + ', '.join(TOKEN_RIGHTS))
    unknown = [one for one in names if one not in TOKEN_RIGHTS]
    if unknown:
        raise ValueError('unknown right: ' + ', '.join(unknown)
                         + '; known rights: ' + ', '.join(TOKEN_RIGHTS))
    chosen = set(names)
    return [one for one in TOKEN_RIGHTS if one in chosen]


def token_right_all() -> list:
    """Every right in the registry, in table order (the default for a new token).

    Search: all token rights, default token rights.
    """
    return list(TOKEN_RIGHTS)
