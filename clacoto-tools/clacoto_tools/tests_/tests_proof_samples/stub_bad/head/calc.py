"""
Search: sample calc fixture for tests_proof.
Documentation: tests_proof
"""
def calc_add(a, b=1):
    """Search: sample calc fixture for tests_proof."""
    return a + b


def calc_run(x):
    """Search: sample calc fixture for tests_proof."""
    return x


async def calc_fetch(x):
    """Search: sample calc fixture for tests_proof."""
    return x


def caller():
    """Search: sample calc fixture for tests_proof."""
    calc_add(1, 2, 3)
    calc_run(1, 2)
    calc_add(*[1, 2])
    return None
