"""The terminal for tokens: `cct token_.token add NAME --can events,jobs | list | drop NAME`.

Search: token command line, add a token from the terminal, list tokens, drop a token.

Documentation: token_api

`add` prints the plaintext token once (nothing else on stdout); `list` shows names, rights and
dates but never a token or a hash; `drop` revokes a name. The token is never an argument on
this command line.
"""
import argparse
import sys
import time

from clacoto.token_.token_issue import token_issue_add, token_issue_drop, token_issue_list
from clacoto.token_.token_right import token_right_all


def _token_cli_text(value: float) -> str:
    """An epoch time as a local `YYYY-MM-DD HH:MM` line ('' for an unused zero time)."""
    if not value:
        return '-'
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(value))


def _main(argv: list) -> int:
    """CLI: add (prints the token once), list (names, rights, dates), drop a name."""
    ap = argparse.ArgumentParser(prog='token', description=__doc__)
    sub = ap.add_subparsers(dest='command', required=True)
    add = sub.add_parser('add', help='create a token and print it once')
    add.add_argument('name', help='the owner token name')
    add.add_argument('--can', default=','.join(token_right_all()),
                     help='comma-separated rights (events,jobs)')
    sub.add_parser('list', help='list names, rights and dates, never tokens or hashes')
    drop = sub.add_parser('drop', help='remove a token')
    drop.add_argument('name', help='the token name')
    ns = ap.parse_args(argv)
    if ns.command == 'add':
        got = token_issue_add(ns.name, rights=ns.can)
        if not got['ok']:
            print(got['error'], file=sys.stderr)
            return 1
        print(got['token'])
        return 0
    if ns.command == 'list':
        for entry in token_issue_list():
            print(f"{entry['name']} {','.join(entry['rights'])} "
                  f"{_token_cli_text(entry['created'])} {_token_cli_text(entry['last_used'])}")
        return 0
    got = token_issue_drop(ns.name)
    if not got['ok']:
        print(got['error'], file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
