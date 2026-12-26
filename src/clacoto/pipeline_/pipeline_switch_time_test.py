"""Tests for the shared release switch clock."""


def test_switch_time_exposes_monotonic():
    """The shared clock is the standard monotonic clock."""
    from clacoto.pipeline_ import pipeline_switch_time
    assert callable(pipeline_switch_time.time.monotonic)
    assert isinstance(pipeline_switch_time.pipeline_switch_time_monotonic(), float)
