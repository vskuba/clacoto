"""Checks for http_guard: the token file's shape and the origin/token decision matrix.

Covers: the read-or-create token (stable, 32 hex, 0600 in a 0700 dir), the foreign-origin
refusal even with a token, the absent/null/local origins with a token, the missing/wrong
token refusal, the fail-closed unreadable place, the caller's own origins set and the
real-home shape. The guard tests the session switch and the dashboard page servers each
carried a copy of, ported once with the path and the origins as parameters.
"""
import os
import stat
from pathlib import Path

from clacoto_tools.http_ import http_guard as guard

# The test's own state path and loopback origins: the caller's parameters, not a server's.
TOKEN_FILE = '~/.local/state/clacoto-http-guard-test/token'
ORIGINS = frozenset(f'http://{host}:{port}'
                    for host in ('127.0.0.1', 'localhost', '[::1]')
                    for port in (9127, 9128))


def test_token_is_created_once_owner_only(tmp_path):
    """The first call creates the 0600 file in a 0700 dir; later calls return the same token."""
    first = guard.http_guard_token(TOKEN_FILE, home=tmp_path)
    assert len(first) == 32 and all(c in '0123456789abcdef' for c in first)
    path = tmp_path / '.local' / 'state' / 'clacoto-http-guard-test' / 'token'
    assert path.read_text(encoding='utf-8').strip() == first
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert guard.http_guard_token(TOKEN_FILE, home=tmp_path) == first


def test_token_reads_an_existing_file(tmp_path):
    """An existing token is returned as is — every reader of the state file shares it."""
    path = tmp_path / '.local' / 'state' / 'clacoto-http-guard-test' / 'token'
    path.parent.mkdir(parents=True)
    path.write_text('a' * 32 + '\n', encoding='utf-8')
    assert guard.http_guard_token(TOKEN_FILE, home=tmp_path) == 'a' * 32


def test_token_unwritable_place_fails_closed(tmp_path):
    """A place that cannot be written answers '' — the check then refuses every action."""
    blocker = tmp_path / '.local'
    blocker.write_text('not a dir', encoding='utf-8')      # mkdir under a file fails
    assert guard.http_guard_token(TOKEN_FILE, home=tmp_path) == ''


def test_foreign_origin_is_refused_even_with_the_token(tmp_path):
    """A foreign web origin never acts, token or not — the origin question comes first."""
    token = guard.http_guard_token(TOKEN_FILE, home=tmp_path)
    for origin in ('https://evil.example', 'http://evil.example:9127', 'http://127.0.0.1.evil.example',
                   'http://127.0.0.1:9999', 'http://localhost:9129', 'https://127.0.0.1:9127'):
        reason = guard.http_guard_allow(origin, token, TOKEN_FILE, ORIGINS, home=tmp_path)
        assert reason and 'foreign origin' in reason, origin


def test_absent_null_and_local_origins_pass_with_the_token(tmp_path):
    """A terminal click (no Origin), a local file:// page (null) and the local servers pass."""
    token = guard.http_guard_token(TOKEN_FILE, home=tmp_path)
    for origin in ('', 'null', 'http://127.0.0.1:9127', 'http://localhost:9128',
                   'http://[::1]:9127', 'http://127.0.0.1:9128'):
        assert guard.http_guard_allow(origin, token, TOKEN_FILE, ORIGINS, home=tmp_path) == '', origin


def test_missing_or_wrong_token_is_refused(tmp_path):
    """No token or a wrong one — refused even without an Origin (an <img> GET sends none)."""
    guard.http_guard_token(TOKEN_FILE, home=tmp_path)
    for presented in ('', 'wrong', '0' * 32):
        reason = guard.http_guard_allow('', presented, TOKEN_FILE, ORIGINS, home=tmp_path)
        assert reason and 'token' in reason, presented
    assert guard.http_guard_allow('null', '', TOKEN_FILE, ORIGINS, home=tmp_path) != ''


def test_no_token_file_fails_closed(tmp_path):
    """When the token cannot exist at all, every state-changing request is refused."""
    blocker = tmp_path / '.local'
    blocker.write_text('not a dir', encoding='utf-8')
    reason = guard.http_guard_allow('', 'anything', TOKEN_FILE, ORIGINS, home=tmp_path)
    assert reason and 'not available' in reason


def test_token_file_under_the_real_home_shape(tmp_path, monkeypatch):
    """Without the home override the file lands under $HOME's state dir (the isolation home)."""
    monkeypatch.setenv('HOME', str(tmp_path))
    token = guard.http_guard_token(TOKEN_FILE)
    path = Path(os.path.expanduser(TOKEN_FILE))
    assert path.is_file() and path.read_text(encoding='utf-8').strip() == token


def test_origins_set_is_the_callers_own(tmp_path):
    """The allowlist is a parameter: an origin in the passed set passes, one outside is refused."""
    token = guard.http_guard_token(TOKEN_FILE, home=tmp_path)
    mine = frozenset({'http://127.0.0.1:9127'})
    assert guard.http_guard_allow('http://127.0.0.1:9127', token, TOKEN_FILE, mine, home=tmp_path) == ''
    reason = guard.http_guard_allow('http://localhost:9128', token, TOKEN_FILE, mine, home=tmp_path)
    assert reason and 'foreign origin' in reason