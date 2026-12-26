"""The clock the release switch pipeline and its steps share.

Search: release switch clock.
Documentation: pipeline
"""
import time


def pipeline_switch_time_monotonic() -> float:
    """Read the shared monotonic clock, patched through this module's `time` name.

    Search: release switch clock.
    """
    return time.monotonic()
