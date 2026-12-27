"""Named event HTTP tokens: create once, show the token once, store only its SHA-256.

Search: create an event API token, list event tokens, drop an event token, check an event token,
event token store file.
Documentation: event

Tokens live in `~/.local/state/clacoto/event_tokens.json`: the folder is 0700, the file 0600
and the side lock 0600. A record holds only the name, the day it was created and the SHA-256
of the token; the plaintext token is printed once by `add` and never stored. The file is
replaced atomically under an exclusive lock, so two processes adding tokens at once lose
neither. `event_token_check` compares the supplied token's SHA-256 with every stored hash
using `hmac.compare_digest` and answers the matching name.

The terminal way:

    cct event_.event_token add NAME     # prints the token once
    cct event_.event_token list         # names and days only
    cct event_.event_token drop NAME
"""
import argparse
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

# The fixed store under the caller's home; the tests pass a temp path or set HOME.
EVENT_TOKEN_STATE_REL = '.local/state/clacoto/event_tokens.json'
EVENT_TOKEN_LOCK_SUFFIX = '.lock'


def event_token_path() -> Path:
    """The event-token store path: `~/.local/state/clacoto/event_tokens.json` in the current home.

    Search: event token store path, where event tokens live, event token file location.
    """
    return Path.home() / EVENT_TOKEN_STATE_REL


def event_token_add(name: str, path: str = '', now: float = None) -> dict:
    """Create one named token, store its SHA-256 and return the plaintext token once.

    Search: create an event API token, generate a named event token, add a token for the HTTP door.

    Answers `{"ok": True, "error": "", "name": name, "day": YYYY-MM-DD, "token": token}` on
    success. A duplicate name is refused without changing the old hash. The caller prints the
    token once and drops it; only the name, day and SHA-256 reach the file.
    """
    clean, error = _event_token_name(name)
    if error:
        return {'ok': False, 'error': error, 'name': '', 'day': '', 'token': ''}
    target = Path(path) if path else event_token_path()
    day = time.strftime('%Y-%m-%d', time.localtime(now if now is not None else time.time()))
    token = secrets.token_urlsafe(32)
    try:
        lock_fd = _event_token_lock(target)
    except OSError:
        return {'ok': False, 'error': 'event token store is not available',
                'name': '', 'day': '', 'token': ''}
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        tokens, read_error = _event_token_read(target)
        if read_error:
            return {'ok': False, 'error': read_error, 'name': '', 'day': '', 'token': ''}
        if clean in tokens:
            return {'ok': False, 'error': 'a token with that name already exists',
                    'name': '', 'day': '', 'token': ''}
        tokens[clean] = {'sha256': _event_token_hash(token), 'day': day}
        if not _event_token_write(target, tokens):
            return {'ok': False, 'error': 'event token store could not be written',
                    'name': '', 'day': '', 'token': ''}
        return {'ok': True, 'error': '', 'name': clean, 'day': day, 'token': token}
    except Exception:                    # noqa: BLE001 — a failed add never leaks the token
        return {'ok': False, 'error': 'event token store is not available',
                'name': '', 'day': '', 'token': ''}
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass


def event_token_list(path: str = '') -> list:
    """The stored token names and days, never a token or a hash; sorted by name.

    Search: list event tokens, show event token names and days, which event tokens exist.
    """
    target = Path(path) if path else event_token_path()
    tokens, error = _event_token_read(target)
    if error:
        return []
    return [{'name': name, 'day': str(tokens[name].get('day') or '')}
            for name in sorted(tokens)]


def event_token_drop(name: str, path: str = '') -> dict:
    """Remove one named token; the next check refuses it immediately.

    Search: drop an event token, remove a named event token, revoke an event token.
    """
    clean, error = _event_token_name(name)
    if error:
        return {'ok': False, 'error': error}
    target = Path(path) if path else event_token_path()
    try:
        lock_fd = _event_token_lock(target)
    except OSError:
        return {'ok': False, 'error': 'event token store is not available'}
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        tokens, read_error = _event_token_read(target)
        if read_error:
            return {'ok': False, 'error': read_error}
        if clean not in tokens:
            return {'ok': False, 'error': 'no event token with that name'}
        del tokens[clean]
        if not _event_token_write(target, tokens):
            return {'ok': False, 'error': 'event token store could not be written'}
        return {'ok': True, 'error': ''}
    except Exception:                    # noqa: BLE001 — dropping is failure-soft, never leaks a token
        return {'ok': False, 'error': 'event token store is not available'}
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass


def event_token_check(token: str, path: str = '') -> str:
    """The name of the stored token whose SHA-256 matches `token`, else ''.

    Search: check an event token, token name from bearer token, verify an event token.

    The supplied token is hashed and compared with `hmac.compare_digest` against every stored
    hash, never stopping at the first match. Missing, malformed or unreadable store answers ''
    (fail closed); no answer names or reveals the token.
    """
    value = str(token or '')
    if not value:
        return ''
    target = Path(path) if path else event_token_path()
    tokens, error = _event_token_read(target)
    if error:
        return ''
    digest = _event_token_hash(value)
    found = ''
    for name in sorted(tokens):
        entry = tokens.get(name)
        stored = entry.get('sha256') if isinstance(entry, dict) else ''
        if isinstance(stored, str) and hmac.compare_digest(digest, stored):
            found = name
    return found


def _event_token_name(name) -> tuple:
    """A token name: non-empty text with no control character; a tuple carries the error."""
    if not isinstance(name, str):
        return '', 'token name must be text'
    clean = name.strip()
    if not clean:
        return '', 'token name is required'
    if any(ord(char) < 32 or ord(char) == 127 for char in clean):
        return '', 'token name must not contain control characters'
    return clean, ''


def _event_token_hash(token: str) -> str:
    """The stored SHA-256 hex of one token; the plaintext is never stored."""
    return hashlib.sha256(str(token).encode('utf-8')).hexdigest()


def _event_token_lock(target: Path) -> int:
    """Open and hold the side lock file (0600) in the owner-only folder (0700); returns its fd."""
    target.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(target.parent, 0o700)
    lock_path = target.with_name(target.name + EVENT_TOKEN_LOCK_SUFFIX)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.chmod(lock_path, 0o600)
    except OSError:
        pass
    return fd


def _event_token_read(target: Path) -> tuple:
    """The store map and an error; missing is empty, malformed is refused (fail closed)."""
    if not target.exists():
        return {}, ''
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}, 'event token store is unreadable'
    if not isinstance(data, dict):
        return {}, 'event token store is unreadable'
    tokens = {}
    for name, entry in data.items():
        if not isinstance(name, str) or not name or not isinstance(entry, dict):
            return {}, 'event token store is unreadable'
        stored = entry.get('sha256')
        day = entry.get('day')
        if not isinstance(stored, str) or len(stored) != 64 or not isinstance(day, str):
            return {}, 'event token store is unreadable'
        tokens[name] = {'sha256': stored, 'day': day}
    return tokens, ''


def _event_token_write(target: Path, tokens: dict) -> bool:
    """Replace the store atomically at mode 0600; only name, day and SHA-256 are written."""
    try:
        text = json.dumps(tokens, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        file_write_atomic(str(target), text, mode=0o600)
        return True
    except OSError:
        return False


def _main(argv: list) -> int:
    """CLI: add (prints the token once), list (names and days), drop a named event token."""
    ap = argparse.ArgumentParser(prog='event_token', description=__doc__)
    sub = ap.add_subparsers(dest='command', required=True)
    add = sub.add_parser('add', help='create a token and print it once')
    add.add_argument('name', help='the token name')
    sub.add_parser('list', help='list token names and days, never tokens')
    drop = sub.add_parser('drop', help='remove a token')
    drop.add_argument('name', help='the token name')
    ns = ap.parse_args(argv)
    if ns.command == 'add':
        got = event_token_add(ns.name)
        if not got['ok']:
            print(got['error'], file=sys.stderr)
            return 1
        print(got['token'])
        return 0
    if ns.command == 'list':
        for entry in event_token_list():
            print(f"{entry['name']} {entry['day']}")
        return 0
    got = event_token_drop(ns.name)
    if not got['ok']:
        print(got['error'], file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
