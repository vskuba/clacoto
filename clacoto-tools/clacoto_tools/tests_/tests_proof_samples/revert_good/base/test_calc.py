from calc import limit


def test_limit():
    assert limit(20) == 10
    assert limit(3) == 3
