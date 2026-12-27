"""The one reader and writer of the token store: `~/.local/state/clacoto/tokens.json`.

Search: token store, read tokens.json, write tokens.json, lock the token store,
token record name hash rights created last used.

Documentation: token_api

The store holds one record per token: its name, the SHA-256 of the token, its rights, when it
was created and when it was last used (epoch seconds). The plaintext token is never stored.
The state folder is 0700, the file and its side lock are 0600, and every write replaces the
file atomically under the exclusive flock held for the whole read-change-write. No other
module reads or writes this file: they call the functions here.
"""
import contextlib
import fcntl
import json
import os
import time
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

from clacoto.token_.token_right import TOKEN_RIGHTS, token_right_check

TOKEN_STORE_STATE_REL = '.local/state/clacoto/tokens.json'
TOKEN_STORE_LOCK_SUFFIX = '.lock'
# last_used is written at most once in this many seconds for one token.
TOKEN_STORE_LAST_USED_MIN_S = 60.0
_TOKEN_STORE_FIELDS = frozenset(('name', 'sha256', 'rights', 'created', 'last_used'))


class _TokenStoreError(ValueError):
    """A private store error: a helper raises it, the public function turns it into a reason."""


def token_store_path() -> Path:
    """The token store path: `~/.local/state/clacoto/tokens.json` in the current home.

    Search: token store path, where tokens live, tokens.json location.
    """
    return Path.home() / TOKEN_STORE_STATE_REL


@contextlib.contextmanager
def token_store_lock(target=None):
    """Hold the exclusive side lock of one store: folder 0700, lock file 0600, flock, release.

    Search: lock the token store, token store context manager, exclusive token store lock.

    One context manager owns creating the folder and the lock file, taking the flock and
    releasing/closing it in every exit path.
    """
    path = Path(target) if target else token_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
    except OSError as bad:
        raise _TokenStoreError('token store folder is not available') from bad
    lock_path = path.with_name(path.name + TOKEN_STORE_LOCK_SUFFIX)
    try:
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as bad:
        raise _TokenStoreError('token store lock is not available') from bad
    try:
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as bad:
            raise _TokenStoreError('token store lock is not available') from bad
        yield path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def token_store_read(target=None) -> dict:
    """Read the store: `{name: {name, sha256, rights, created, last_used}}`; missing is `{}`.

    Search: read the token store, token records by name, load tokens.json.

    Raises:
        ValueError: the store is unreadable or a record is malformed (fail closed).
    """
    path = Path(target) if target else token_store_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as bad:
        raise _TokenStoreError('token store is unreadable') from bad
    if not isinstance(data, dict):
        raise _TokenStoreError('token store is unreadable')
    records = {}
    for name, entry in data.items():
        if not isinstance(name, str) or not name or not isinstance(entry, dict):
            raise _TokenStoreError('token store is unreadable')
        if set(entry) - _TOKEN_STORE_FIELDS or not _TOKEN_STORE_FIELDS - {'name'} <= set(entry):
            raise _TokenStoreError('token store is unreadable')
        stored_name = entry.get('name', name)
        sha = entry.get('sha256')
        rights = entry.get('rights')
        created = entry.get('created')
        last_used = entry.get('last_used', 0.0)
        if stored_name != name or not isinstance(sha, str) or len(sha) != 64 \
                or not isinstance(rights, list) or not rights \
                or any(not token_right_check(one) for one in rights) \
                or not _token_store_number(created) or not _token_store_number(last_used):
            raise _TokenStoreError('token store is unreadable')
        records[name] = {'name': name, 'sha256': sha, 'rights': list(rights),
                         'created': float(created), 'last_used': float(last_used)}
    return records


def token_store_write(target, tokens: dict) -> None:
    """Replace the store atomically at mode 0600; caller holds the lock.

    Search: write the token store, save tokens.json atomically.

    Raises:
        ValueError: the store folder or the atomic replace failed.
    """
    path = Path(target) if target else token_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        text = json.dumps(tokens, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        file_write_atomic(str(path), text, mode=0o600)
    except OSError as bad:
        raise _TokenStoreError('token store could not be written') from bad


def token_store_update(target, change):
    """Lock, read, let `change(tokens)` mutate the map, write when it asked, return its result.

    Search: change the token store atomically, token store read change write.

    `change` receives the tokens map and returns `(result, changed)`; the store is written only
    when `changed` is true. The lock covers the whole read-change-write.
    """
    with token_store_lock(target) as path:
        tokens = token_store_read(path)
        result, changed = change(tokens)
        if changed:
            token_store_write(path, tokens)
        return result


def token_store_touch(name: str, now=None, path='') -> bool:
    """Record a token's last use, at most once a minute per token; True when it was written.

    Search: touch token last used, token last_used rate, save token use time.
    """
    current = time.time() if now is None else float(now)
    target = Path(path) if path else token_store_path()

    def change(tokens):
        entry = tokens.get(name)
        if not isinstance(entry, dict):
            return False, False
        if current - float(entry.get('last_used') or 0.0) < TOKEN_STORE_LAST_USED_MIN_S:
            return False, False
        entry['last_used'] = current
        return True, True

    try:
        return bool(token_store_update(target, change))
    except (ValueError, OSError):
        return False


def _token_store_number(value) -> bool:
    """A finite int/float (not a bool) number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and value == value and value not in (float('inf'), float('-inf'))


def token_store_records(path='') -> dict:
    """The records of the store as a private copy; unreadable answers `{}` (fail closed).

    Search: all token records, token store snapshot.
    """
    try:
        return token_store_read(Path(path) if path else token_store_path())
    except ValueError:
        return {}


if __name__ == '__main__':
    raise SystemExit(0)
