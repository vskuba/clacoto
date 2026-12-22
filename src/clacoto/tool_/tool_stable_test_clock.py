"""The stable test clock shared by the stats/outcome tests.

Search: stable test clock, midnight flake fix, pinned noon test now, day bucket test clock.
Documentation: tool_report

Those tests place synthetic events a few hours before their `NOW` and then read the day buckets
those events must land in. With a raw `time.time()` captured at import, a run between 00:30 and
~02:00 pushes the earliest events onto the previous day while the newest ones stay on the current
day, so the "today" bucket loses runs and the day assertions fail — a daily midnight flake (seen
live 18.12 00:37 in `test_live_run_buckets_and_items`, `assert 1 == 3`).

`tool_stable_test_clock_now()` answers with local noon of the day the run started: every event
within a few hours before it stays on the same day at any run hour, and the day itself still
matches the real day, so windows anchored on the real clock ("last 30 days", "last 7 days") still
include the test events. The code under test takes its `now` as a parameter (or filters only the
window's lower bound and never drops future events), so passing this value freezes the code's
clock consistently with the test's own day buckets.
"""
import time
from datetime import datetime


def tool_stable_test_clock_now() -> float:
    """Epoch seconds at local noon of the current day — the tests' stable `NOW`.

    Search: stable noon test now, midnight-safe stats clock, pinned noon for day buckets.
    """
    return datetime.fromtimestamp(time.time()).replace(hour=12, minute=0, second=0,
                                                       microsecond=0).timestamp()