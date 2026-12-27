"""Issue, list, drop and reconcile tokens; add-on tokens take their own token file.

Search: issue a token, add a named token, list tokens, drop a token, add-on token file,
token written to state folder.

Documentation: token_api

The public functions answer a dict (`{'ok', 'error', ...}`) and never throw; helpers raise the
private store error from `token_store`. `add` is the only answer that carries the plaintext
token. An add-on's token is written by the release step that installs it to
`~/.local/state/<add-on>/token` (0600); the store keeps only its hash, and a valid token file
is never overwritten.
"""
import hashlib
import os
import re
import secrets
import time
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

from clacoto.token_.token_right import token_right_all, token_right_parse
from clacoto.token_.token_store import (_TokenStoreError, token_store_path, token_store_read,
                                        token_store_update)

TOKEN_ISSUE_ADDON_STATE_REL = '.local/state'
_TOKEN_ISSUE_NAME_CHARS = 80
_TOKEN_ISSUE_ADDON_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


def token_issue_add(name, rights=None, path='', now=None, token=None) -> dict:
    """Create one named token, store only its SHA-256, and answer the plaintext once.

    Search: create an API token, add a named token, issue a token with rights.

    Args:
        name: the owner name; unique in the store.
        rights: a right list, `events,jobs` text, or empty for all registry rights.
        path: the store path; empty — the real home's store.
        now: epoch seconds for created; empty — the wall clock.
        token: an explicit plaintext for a test/proof; empty — a fresh URL-safe secret.

    Returns:
        dict: `{ok, error, name, rights, created, token}`; token is empty on failure.
    """
    answer = {'ok': False, 'error': '', 'name': '', 'rights': [], 'created': 0.0, 'token': ''}
    try:
        clean = _token_issue_name(name)
        try:
            chosen = token_right_parse(token_right_all() if rights is None
                                       else ','.join(rights) if isinstance(rights, (list, tuple))
                                       else rights)
        except ValueError as bad:
            answer['error'] = str(bad)
            return answer
        stamp = time.time() if now is None else float(now)
        plain = str(token) if token else secrets.token_urlsafe(32)
        target = Path(path) if path else token_store_path()

        def change(tokens):
            if clean in tokens:
                return 'a token with that name already exists', False
            tokens[clean] = {'name': clean, 'sha256': _token_issue_hash(plain),
                             'rights': list(chosen), 'created': stamp, 'last_used': 0.0}
            return '', True

        error = token_store_update(target, change)
        if error:
            answer['error'] = error
            return answer
        answer.update(ok=True, name=clean, rights=chosen, created=stamp, token=plain)
        return answer
    except (_TokenStoreError, ValueError, OSError) as bad:
        answer['error'] = str(bad) if isinstance(bad, _TokenStoreError) \
            else 'token store is not available'
        return answer


def token_issue_list(path='') -> list:
    """The stored token names with their rights and dates, never a token or a hash; sorted by name.

    Search: list tokens, show token names rights and dates.
    """
    target = Path(path) if path else token_store_path()
    try:
        tokens = token_store_read(target)
    except (ValueError, OSError):
        return []
    return [{'name': name, 'rights': list(entry['rights']), 'created': entry['created'],
             'last_used': entry['last_used']}
            for name, entry in sorted(tokens.items())]


def token_issue_drop(name, path='') -> dict:
    """Remove one named token from the store; the next check refuses it at once.

    Search: drop a token, remove a named token, revoke a token.
    """
    answer = {'ok': False, 'error': ''}
    try:
        clean = _token_issue_name(name)
        target = Path(path) if path else token_store_path()

        def change(tokens):
            if clean not in tokens:
                return 'no token with that name', False
            del tokens[clean]
            return '', True

        error = token_store_update(target, change)
        answer['error'] = error
        answer['ok'] = not error
        return answer
    except (_TokenStoreError, ValueError, OSError):
        answer['error'] = 'token store is not available'
        return answer


def token_issue_addon_path(name, state_home='') -> Path:
    """The add-on token file: `~/.local/state/<add-on>/token`.

    Search: add-on token path, where an add-on keeps its token.
    """
    clean = _token_issue_addon_name(name)
    base = Path(state_home) if state_home else Path.home() / TOKEN_ISSUE_ADDON_STATE_REL
    return base / clean / 'token'


def token_issue_addon_issue(name, rights=None, path='', now=None, token_path='', state_home='') -> dict:
    """Give one installed add-on its token file (0600), keeping a valid existing token.

    Search: issue an add-on token, write the add-on token file, install add-on token,
    never overwrite a valid add-on token.

    The token file lives at `~/.local/state/<add-on>/token`; the store keeps its SHA-256 under
    the add-on's name. A token file whose SHA-256 matches the stored record is left untouched.
    A missing, broken or mismatched file gets a fresh token. The answer never carries the token.

    Returns:
        dict: `{ok, error, name, created}` — `created` is False when the valid file stayed.
    """
    answer = {'ok': False, 'error': '', 'name': '', 'created': False}
    try:
        clean = _token_issue_addon_name(name)
        chosen = token_right_parse(token_right_all() if rights is None
                                   else ','.join(rights) if isinstance(rights, (list, tuple))
                                   else rights)
        stamp = time.time() if now is None else float(now)
        target = Path(path) if path else token_store_path()
        file_path = Path(token_path) if token_path else token_issue_addon_path(clean, state_home)

        def change(tokens):
            current = _token_issue_read_addon(file_path)
            entry = tokens.get(clean)
            if _token_issue_valid_addon(entry, current, chosen):
                return (False, ''), False
            plain = current if _token_issue_known_addon(entry, current) \
                else secrets.token_urlsafe(32)
            if plain != current:
                _token_issue_write_addon(file_path, plain)
            tokens[clean] = {'name': clean, 'sha256': _token_issue_hash(plain),
                             'rights': list(chosen), 'created': stamp,
                             'last_used': entry.get('last_used', 0.0)
                             if isinstance(entry, dict) else 0.0}
            return (True, ''), True

        created, error = token_store_update(target, change)
        if error:
            answer['error'] = error
            return answer
        answer.update(ok=True, name=clean, created=bool(created))
        return answer
    except (_TokenStoreError, ValueError, OSError) as bad:
        answer['error'] = str(bad) if isinstance(bad, _TokenStoreError) \
            else 'add-on token could not be written'
        return answer


def token_issue_addon_drop(name, path='', token_path='', state_home='') -> dict:
    """Remove an add-on's stored hash and its token file; a removed add-on loses its token.

    Search: drop an add-on token, remove add-on token file.
    """
    answer = {'ok': False, 'error': ''}
    try:
        clean = _token_issue_addon_name(name)
        target = Path(path) if path else token_store_path()
        file_path = Path(token_path) if token_path else token_issue_addon_path(clean, state_home)

        def change(tokens):
            existed = tokens.pop(clean, None) is not None
            return existed, existed

        token_store_update(target, change)
        try:
            file_path.unlink(missing_ok=True)
        except OSError:
            pass
        answer['ok'] = True
        return answer
    except (_TokenStoreError, ValueError, OSError):
        answer['error'] = 'token store is not available'
        return answer


def token_issue_addon_reconcile(present, path='', state_home='') -> dict:
    """Give every present add-on a token and drop the tokens of removed add-ons.

    Search: reconcile add-on tokens, issue tokens for installed add-ons, removed add-on loses token.

    A stored token counts as an add-on's when its token file exists under
    `~/.local/state/<name>/token`; human tokens have no such file and are never touched. A
    present add-on keeps its valid token file, a removed add-on loses both file and record.

    Args:
        present: the installed add-on names (strings) right now.
        path: the token store path; empty — the real home's store.
        state_home: the state folder; empty — `~/.local/state`.

    Returns:
        dict: `{ok, error, issued, kept, dropped}` with sorted name lists.
    """
    answer = {'ok': False, 'error': '', 'issued': [], 'kept': [], 'dropped': []}
    try:
        target = Path(path) if path else token_store_path()
        base = Path(state_home) if state_home else Path.home() / TOKEN_ISSUE_ADDON_STATE_REL
        wanted = []
        for name in present or []:
            clean = _token_issue_addon_name(name)
            if clean not in wanted:
                wanted.append(clean)
        for name in sorted(wanted):
            got = token_issue_addon_issue(name, path=str(target), state_home=str(base))
            if not got['ok']:
                answer['error'] = got['error'] or 'add-on token could not be written'
                return answer
            (answer['kept'] if not got['created'] else answer['issued']).append(name)
        for name in sorted(token_store_read(target)):
            if name in wanted:
                continue
            if not (base / name / 'token').is_file():
                continue
            dropped = token_issue_addon_drop(name, path=str(target), state_home=str(base))
            if not dropped['ok']:
                answer['error'] = dropped['error'] or 'add-on token could not be dropped'
                return answer
            answer['dropped'].append(name)
        answer['ok'] = True
        return answer
    except (ValueError, OSError) as bad:
        answer['error'] = str(bad)
        return answer


def _token_issue_name(name) -> str:
    """A token/owner name: one line, 1..80 characters; raises ValueError with the reason."""
    if not isinstance(name, str):
        raise ValueError('token name must be text')
    clean = name.strip()
    if not clean:
        raise ValueError('token name is required')
    if len(clean) > _TOKEN_ISSUE_NAME_CHARS:
        raise ValueError(f'token name must be at most {_TOKEN_ISSUE_NAME_CHARS} characters')
    if any(ord(char) < 32 or ord(char) == 127 for char in clean):
        raise ValueError('token name must not contain control characters')
    return clean


def _token_issue_addon_name(name) -> str:
    """An add-on name: a safe folder name, also a valid token name; raises ValueError."""
    clean = _token_issue_name(name)
    if not _TOKEN_ISSUE_ADDON_RE.match(clean):
        raise ValueError('add-on name must be letters, digits, dot, dash or underscore')
    return clean


def _token_issue_hash(token: str) -> str:
    """The SHA-256 hex of one token; plaintext is never stored."""
    return hashlib.sha256(str(token).encode('utf-8')).hexdigest()


def _token_issue_read_addon(path: Path) -> str:
    """The plaintext token currently in the add-on's token file, '' when missing/unusable."""
    try:
        text = path.read_text(encoding='utf-8').strip()
        return text if text and not any(char.isspace() for char in text) else ''
    except (OSError, UnicodeDecodeError):
        return ''


def _token_issue_valid_addon(entry, current: str, rights: list) -> bool:
    """Whether the existing token file matches the stored record and carries the wanted rights."""
    if not isinstance(entry, dict) or not current:
        return False
    stored = entry.get('sha256')
    return isinstance(stored, str) and _token_issue_hash(current) == stored \
        and list(entry.get('rights') or []) == list(rights)


def _token_issue_known_addon(entry, current: str) -> bool:
    """Whether the file's token is already the stored token (keep its plaintext, renew rights)."""
    return (isinstance(entry, dict) and bool(current)
            and entry.get('sha256') == _token_issue_hash(current))


def _token_issue_write_addon(path: Path, token: str) -> None:
    """Write the add-on token file at 0600 in a 0700 folder atomically."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        file_write_atomic(str(path), token + '\n', mode=0o600)
    except OSError as bad:
        raise _TokenStoreError('add-on token could not be written') from bad
