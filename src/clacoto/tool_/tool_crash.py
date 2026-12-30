"""
The one-line error text a crash leaves for the usage journal: type, message, place.

Search: crash error text for journal, mask secrets in error message, where did the crash raise
Documentation: tool_usage

A crash is an unhandled exception (`tool_run` exits 70). The terminal keeps the full traceback,
but the journal only needs the last line a person would look for first: what class, what the
message said, and the file and line where the tool's own code (or the layer) gave up. The
message may hold tokens, passwords, cookies or a URL with credentials, so it is masked before
it is cut to length — and the home folder never leaves as a path.

The ready maskers do not fit a bare message: `browser_scenario_mask` needs the known secret
values as a dict, and `data_mask_text` keeps a prefix and a tail of a value and knows only
PAN/CVV and known token shapes. Here the message is masked by its own shape instead: values
after key-like words, whole `Authorization` and `Cookie` headers, card numbers, `Bearer ...`, credentials and whole query strings in URLs, e-mail
addresses, and long runs that look like a token.
"""
import re
import sys
import sysconfig
import traceback
from pathlib import Path

# The journal's error text cap: long enough for a useful message, short enough for a row.
TOOL_CRASH_TEXT_MAX = 300

# A run of at least this many token characters with both letters and digits is a token shape.
_TOOL_CRASH_LONG_MIN = 24
_TOOL_CRASH_LONG_RX = re.compile(r'(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{24,}(?![A-Za-z0-9+/=_-])')
# A key-like word: a bare name (`token`, `password`, `key`) or any word ending in one of them
# (`api_key`, `client_secret`, `accessToken`, `session_id`).
_TOOL_CRASH_KEY = (r'(?:\b[\w-]*?(?:token|secret|password|passwd|authorization|auth'
                   r'|cookie|session|signature|key)(?:[_-]\w*)?\b)')
# `key=value`, `key: value`, `"key": "value"` — the value is what is masked, the key stays.
_TOOL_CRASH_KEY_VALUE_RX = re.compile(
    r'(?P<head>' + _TOOL_CRASH_KEY + r'''\s*['"]?\s*[:=]\s*['"]?)'''
    r'''(?P<value>[^\s'\",;]+)''', re.IGNORECASE)
# A quoted value after a key-like word with only a space between them: `token "abc123"`.
_TOOL_CRASH_KEY_QUOTED_RX = re.compile(
    r'(?P<head>' + _TOOL_CRASH_KEY + r'''\s+['"])'''
    r'''(?P<value>[^'"]+)''', re.IGNORECASE)
_TOOL_CRASH_BEARER_RX = re.compile(r'(?P<head>\bBearer\s+)\S+', re.IGNORECASE)
# A whole header value: `Authorization: Basic abc` and `Cookie: a=1; b=2` hold more than one word.
_TOOL_CRASH_HEADER_RX = re.compile(
    r'''(?P<head>\b(?:Proxy-)?Authorization['"]?\s*[:=]\s*['"]?|\b(?:Set-)?Cookie['"]?\s*:\s*['"]?)[^'"]+''',
    re.IGNORECASE)
# A card number: 13 to 19 digits, plain or in groups split by a space or a dash.
_TOOL_CRASH_CARD_RX = re.compile(r'(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)')
_TOOL_CRASH_EMAIL_RX = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
_TOOL_CRASH_URL_CRED_RX = re.compile(r'(?P<head>://)(?:[^:\s/@]+(?::[^@\s/]+)?)@')
_TOOL_CRASH_QUERY_RX = re.compile(r'(?P<head>\?)[^\s\'"]+')


def tool_crash_mask(text: str) -> str:
    """Mask secrets in an error message and collapse its whitespace to single spaces.

    Search: mask secrets in error text, hide tokens passwords and urls in a crash message

    Masking runs before any cut, so a secret near the end of a long message is hidden even
    when the cut would drop it anyway. The home folder becomes `~`. The result is never
    longer than the input's meaning: key names stay, only their values go.
    """
    try:
        masked = ' '.join(str(text or '').split())
        home = str(Path.home())
        if home:
            masked = masked.replace(home + '/', '~/').replace(home, '~')
        masked = _TOOL_CRASH_QUERY_RX.sub(r'\g<head>***', masked)
        masked = _TOOL_CRASH_URL_CRED_RX.sub(r'\g<head>***@', masked)
        masked = _TOOL_CRASH_HEADER_RX.sub(r'\g<head>***', masked)
        masked = _TOOL_CRASH_BEARER_RX.sub(r'\g<head>***', masked)
        masked = _TOOL_CRASH_EMAIL_RX.sub('***', masked)
        masked = _TOOL_CRASH_CARD_RX.sub('***', masked)
        masked = _TOOL_CRASH_KEY_VALUE_RX.sub(r'\g<head>***', masked)
        masked = _TOOL_CRASH_KEY_QUOTED_RX.sub(r'\g<head>***', masked)

        def _long(match: re.Match) -> str:
            value = match.group(0)
            return '***' if any(c.isalpha() for c in value) and any(c.isdigit() for c in value) else value

        return _TOOL_CRASH_LONG_RX.sub(_long, masked)
    except Exception:  # noqa: BLE001 — a text that could not be masked is not kept at all
        return ''


def tool_crash_error(exc: BaseException) -> dict | None:
    """One journal-ready error for an exception: `{'type', 'text', 'where'}` or `None`.

    Search: crash error dict from exception, exception class message and where it raised

    `text` is the message with whitespace collapsed, masked and cut to
    `TOOL_CRASH_TEXT_MAX` characters. `where` is the last traceback frame in the tool's own
    code or the layer, as a path relative to its package or project. Any failure of the
    build is silent — `None` — so a crash never gains a second one from recording it.
    """
    try:
        return {'type': type(exc).__name__,
                'text': tool_crash_mask(str(exc))[:TOOL_CRASH_TEXT_MAX],
                'where': _tool_crash_where(exc)}
    except Exception:  # noqa: BLE001 — recording must never break the run
        return None


def _tool_crash_where(exc: BaseException) -> str:
    """The last frame in the tool's own code or the layer, as `relative/path.py:line`.

    Search: last own frame of traceback, crash where relative path

    The standard library and other packages' `site-packages` are skipped; the layer's own
    `clacoto` / `clacoto_tools` packages count even when installed under `site-packages`.
    With no own frame the deepest frame stands, relativized the same way. A filename with
    no own frame at all (`<frozen ...>`) keeps only its name — no home path ever leaks.
    """
    tb = getattr(exc, '__traceback__', None)
    frames = [frame for frame in (traceback.extract_tb(tb) if tb else [])
              if not str(frame.filename or '').startswith('<')]
    if not frames:
        return ''
    stdlib = _tool_crash_stdlib_roots()
    for frame in reversed(frames):
        if _tool_crash_is_own(frame.filename, stdlib):
            return f'{_tool_crash_relative(frame.filename)}:{frame.lineno}'
    frame = frames[-1]
    return f'{_tool_crash_relative(frame.filename)}:{frame.lineno}'


def _tool_crash_stdlib_roots() -> tuple:
    """The interpreter's own roots (stdlib / platstdlib / site dirs), resolved."""
    roots = []
    for key in ('stdlib', 'platstdlib', 'purelib', 'platlib'):
        try:
            value = sysconfig.get_path(key)
        except Exception:  # noqa: BLE001 — a missing root just does not filter anything
            value = ''
        if value:
            try:
                roots.append(Path(value).resolve())
            except OSError:
                roots.append(Path(value))
    return tuple(roots)


def _tool_crash_is_own(filename: str, roots: tuple) -> bool:
    """Whether a frame lies in the tool's own code or the layer, not in stdlib / other packages."""
    try:
        path = Path(filename).resolve()
    except OSError:
        return False
    if any(path.is_relative_to(root) for root in roots[:2]):  # stdlib, platstdlib
        return False
    if any(path.is_relative_to(root) for root in roots[2:]):  # purelib, platlib
        return any(part in ('clacoto', 'clacoto_tools') for part in path.parts)
    return True


def _tool_crash_relative(filename: str) -> str:
    """A frame path as a relative path: from `.clacoto` / the package, never a home path."""
    parts = Path(filename).parts
    for index, part in enumerate(parts):
        if part == '.clacoto':
            return '/'.join(parts[index:])
        if part == 'src' and index + 1 < len(parts) and parts[index + 1] in ('clacoto', 'clacoto_tools'):
            return '/'.join(parts[index + 1:])
        if part in ('clacoto', 'clacoto_tools'):
            return '/'.join(parts[index:])
    # A package folder (`db_/`, `zz_/`): the one nearest to the file, with the package folders
    # right above it. A folder far above may end with `_` by chance.
    packages = [index for index, part in enumerate(parts[:-1]) if part.endswith('_')]
    if packages:
        start = packages[-1]
        while start - 1 in packages:
            start -= 1
        return '/'.join(parts[start:])
    if len(parts) >= 2:
        return '/'.join(parts[-2:])
    return Path(filename).name
