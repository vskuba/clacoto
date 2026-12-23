from calc import limit


def test_limit_below_threshold():
    assert limit(3) == 3
