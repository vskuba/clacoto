"""Tokens for the statistics model: the `meta.tokens` list without the secret hashes.

Search: token statistics, meta tokens list, fresh tokens for dashboard.

Documentation: token_api

The list is keyed by token name and carries only `name`, `rights`, `created` and `last_used`.
The store's `sha256` never leaves it. An unreadable store answers an empty list, never a
failure of the whole statistics model.
"""
from clacoto.token_.token_store import token_store_records


def token_stats_collect(path='') -> list:
    """Return the fresh `meta.tokens` list from the token store, sorted by name.

    Search: collect token statistics, token list for dashboard, fresh token rows.
    """
    records = token_store_records(path)
    return [{'name': name, 'rights': list(records[name].get('rights') or []),
             'created': records[name].get('created'),
             'last_used': records[name].get('last_used')}
            for name in sorted(records)]
