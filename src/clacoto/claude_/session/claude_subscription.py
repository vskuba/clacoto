"""The Anthropic subscription's "same account" sign: the weekly reset drift comparison.

Search: same subscription account sign, weekly reset drift comparison, whose rate limits
are these, seven day resets_at account match.
Documentation: claude_session

The subscription windows belong to the account, not to a session: a `rate_limits` snapshot
on disk may have been left by a former account, and its windows must not be taken from a
foreign file. The sign that two snapshots belong to one account: their `seven_day.resets_at`
values agree up to a drift — Anthropic shifts the weekly reset of the same account by hours,
while a gap in days is already another account. An empty/zero reset matches nothing: it means
"the account is unknown", not a reset.

The mechanics only: the drift tolerance is the caller's parameter — each reader passes its
own constant; nothing here names a particular plugin, snapshot catalogue or state folder.
"""


def claude_subscription_same(left, right, drift) -> bool:
    """Whether it is the same subscription account, by two values of `seven_day.resets_at`.

    Search: same subscription account or another one, the weekly window reset agrees,
    weekly reset drift comparison.

    Exact equality does not work here: Anthropic shifts the weekly reset for the same
    account by hours — one account when the values differ by less than `drift` seconds
    (a difference in days is already another account). An empty/zero reset matches
    nothing: that is "account unknown", not a reset.

    Args:
        left: one `seven_day.resets_at` value — epoch seconds, a number or a numeric string.
        right: the other value, the same shape.
        drift: the tolerance in seconds the caller keeps — hours of drift are still the
            same account, days are already another.
    """
    a, b = _claude_subscription_num(left), _claude_subscription_num(right)
    return bool(a) and bool(b) and abs(a - b) < drift


def _claude_subscription_num(value) -> float:
    """`resets_at` as a number for matching the account; empty/non-numeric — 0.0 ("nothing")."""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0