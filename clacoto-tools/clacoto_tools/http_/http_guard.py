"""The access check of a loopback server: a per-machine token file plus an Origin allowlist.

Search: loopback server token guard, per-machine action token file, origin allowlist gate,
Documentation: http_pool
refuse a foreign origin click, 0600 token fail closed.

Any web page open in the browser can send a GET to loopback — CORS blocks reading the
answer, not the request — so the state-changing routes of a loopback server ask two
questions before they act:

* the Origin header: absent (a terminal link the browser opened, curl) or `null` (a local
  `file://` page) passes to the token question, as does one of the caller's local origins;
  a foreign web origin is refused even with a token;
* the per-machine token: generated once into the caller's own state file (0600 in a 0700
  dir), compared constant-time. A missing or unreadable token fails closed — the action is
  refused, the read-only routes stay open.

The mechanics only: the token file location and the origins set are the caller's domain —
each server passes its own state path and its own loopback origins; nothing here names a
particular server, port or state folder.
"""
import hmac
import os
import secrets
from pathlib import Path


def http_guard_token(token_file: str, home=None) -> str:
    """The per-machine token: read from `token_file`, created once when absent.

    Search: server token read or create, per-machine action token file, 0600 token create once.

    The token is 32 hex chars (128 bits); the file is owner-only (0600) in an owner-only dir
    (0700). A concurrent creator is harmless: the file is replaced atomically and the answer
    is re-read after the replace, so every caller returns the token that actually stands.
    Failure-soft: an unreadable or unwritable place answers '' — the check then refuses every
    state-changing request (fail closed).

    Args:
        token_file: the token's path, the caller's own state file; a leading `~` expands
            against the home. Never hard-coded here — the location is the caller's domain.
        home: overrides the home a leading `~` expands to (tests); an absolute path stands
            as it is.
    """
    raw = str(token_file)
    if home is not None and raw.startswith('~/'):
        path = Path(home).joinpath(raw[2:])
    else:
        path = Path(os.path.expanduser(raw))
    try:
        token = path.read_text(encoding='utf-8').strip()
        if token:
            return token
    except OSError:
        pass
    token = secrets.token_hex(16)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(token + '\n')
        os.replace(tmp, path)
        return path.read_text(encoding='utf-8').strip() or token
    except OSError:
        return ''


def http_guard_allow(origin, presented, token_file, origins, home=None) -> str:
    """Whether a state-changing request may act: '' when allowed, else the refusal reason.

    Search: server action check, allowed origin and token check, refuse a foreign origin action.

    The origin question first — a foreign web origin is refused even with a token; absent,
    `null` and the caller's local origins pass to the token question. The token compare is
    constant-time (`hmac.compare_digest`); an absent token file fails closed.

    Args:
        origin: the request's Origin header; absent/empty — a terminal link or curl, `null`
            — a local `file://` page; both pass to the token question.
        presented: the token the request carries; empty — refused.
        token_file: the token's path (`http_guard_token` reads or creates it).
        origins: the local origins a state-changing request may come from — the caller's
            own loopback set, never hard-coded here.
        home: overrides the token file's home (tests).
    """
    origin = str(origin or '').strip()
    if origin and origin != 'null' and origin not in origins:
        return f'a foreign origin may not act on the server: {origin}'
    token = http_guard_token(token_file, home)
    if not token:
        return 'the server token is not available'
    if not presented or not hmac.compare_digest(str(presented), token):
        return 'a valid server token is required'
    return ''