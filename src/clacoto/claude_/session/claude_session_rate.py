"""A snapshot of the Anthropic subscription limits: the catalogue and the "same account" sign.

At every turn Claude Code lays `rate_limits` into `~/.cache/claude-rate/<sessionId>.json`. The subscription
windows belong to the account, not to a session: after `/clear` or on another machine the snapshot may have
been left by a former account — the windows must not be taken from a foreign file.

The "same account" sign: the reset of the seven-day window of the entries of one account agrees up to a
drift — Anthropic shifts the weekly reset of the same account by hours, while a gap in days is already
another account. An empty reset matches nothing: it means "the account is unknown", not a reset.
"""
import os

# The catalogue of `rate_limits` snapshots written by the status line of Claude Code.
CLAUDE_SESSION_RATE_DIR = '~/.cache/claude-rate'
# How close the resets of one account are, sec: hours of drift — still the same one, days — already another.
CLAUDE_SESSION_RATE_DRIFT = 4 * 3600


def claude_session_rate_same(left, right) -> bool:
    """Whether it is the same subscription account, by two values of `seven_day.resets_at`."""
    a, b = _claude_session_rate_num(left), _claude_session_rate_num(right)
    return bool(a) and bool(b) and abs(a - b) < CLAUDE_SESSION_RATE_DRIFT


def _claude_session_rate_num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0
