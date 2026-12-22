"""`page_slice` / `page_count` / `page_answer` tests: page arithmetic at every edge.

The module is pure arithmetic — nothing is mocked, only inputs from an address bar
(`abc`, empty, `1.5`, zero, negative, `100000`) and an empty list.
"""
from clacoto_tools.page_.page_slice import (PAGE_SLICE_PER_PAGE, PAGE_SLICE_PER_PAGE_MAX,
                              page_answer, page_count, page_slice)

# ————— page_slice: page bounds —————


def test_page_slice_computes_offset_and_limit_for_middle_page():
    """Middle of the list: offset `(page-1)*per_page`, limit — `per_page` itself."""
    bounds = page_slice(page=3, per_page=10, total=100)
    assert bounds == {'page': 3, 'per_page': 10, 'pages': 10,
                      'offset': 20, 'limit': 10}


def test_page_slice_defaults_to_first_page_of_fifty():
    """A call with no arguments — the first page of fifty, `pages` unknown."""
    bounds = page_slice()
    assert bounds['page'] == 1 and bounds['per_page'] == PAGE_SLICE_PER_PAGE == 50
    assert bounds['offset'] == 0 and bounds['limit'] == 50 and bounds['pages'] == 0


def test_page_slice_falls_back_to_first_page_on_garbage():
    """`?page=abc`, empty, `None`, zero, minus — all of that is the first page, not an error."""
    for bad in ('abc', '', None, 0, -7, '   '):
        assert page_slice(page=bad)['page'] == 1, bad
        assert page_slice(page=bad)['offset'] == 0, bad


def test_page_slice_accepts_query_string_numbers():
    """A number from the address bar is a string; `int()` of it is honest, a fraction floors down."""
    assert page_slice(page='2', per_page=10, total=100)['offset'] == 10
    assert page_slice(page=1.9, per_page=10)['page'] == 1


def test_page_slice_garbage_per_page_uses_default():
    """`?per_page=abc` or `1.5` — the default, not a crash and not one."""
    for bad in ('abc', '1.5', None, ''):
        assert page_slice(per_page=bad)['per_page'] == PAGE_SLICE_PER_PAGE, bad


def test_page_slice_per_page_never_below_one():
    """`?per_page=0` and negative — one row; a `LIMIT 0` query must not leave."""
    for bad in (0, -10):
        bounds = page_slice(page=1, per_page=bad, total=5)
        assert bounds['per_page'] == 1 and bounds['limit'] == 1, bad


def test_page_slice_per_page_capped_at_max():
    """`?per_page=100000` is trimmed by the ceiling: the browser doesn't render for a second."""
    bounds = page_slice(page=2, per_page=100000, total=10000)
    assert bounds['per_page'] == PAGE_SLICE_PER_PAGE_MAX == 500
    assert bounds['offset'] == 500


# ————— page-number edges and `total` —————


def test_page_number_trimmed_to_last_existing_page():
    """A number past the page count — clamped to the last, not refused."""
    bounds = page_slice(page=99, per_page=10, total=100)
    assert bounds['page'] == 10 and bounds['pages'] == 10 and bounds['offset'] == 90


def test_page_not_trimmed_when_total_unknown():
    """Without `total` there is nothing to clamp with: the number stays, `pages` is zero ("unknown")."""
    bounds = page_slice(page=99, per_page=10, total=None)
    assert bounds['pages'] == 0 and bounds['page'] == 99 and bounds['offset'] == 980


def test_empty_list_has_one_page_not_zero():
    """An empty list — one empty page, and any request clamps into it."""
    assert page_count(0) == 1
    bounds = page_slice(page=5, per_page=10, total=0)
    assert bounds == {'page': 1, 'per_page': 10, 'pages': 1, 'offset': 0, 'limit': 10}


def test_page_count_rounds_up_with_exact_integers():
    """Round-up division in integers: an even remainder adds none, a micron is exactly the border."""
    assert page_count(100, 10) == 10
    assert page_count(101, 10) == 11
    assert page_count(99, 10) == 10
    # exactly one more than an integral page count would be lost to float arithmetic;
    # `-(-a // b)` stays exact even on quintillion-row lists.
    assert page_count(10 ** 18 + 1, 1) == 10 ** 18 + 1


def test_page_count_garbage_inputs_stay_positive():
    """Negative and garbage `total` — one page; zero `per_page` — one row each."""
    assert page_count(-5) == 1
    assert page_count(None) == 1
    assert page_count('abc') == 1
    assert page_count(10, 0) == 10  # per_page floor = 1
    assert page_count(10, 'abc') == 1  # garbage per_page — the default 50


# ————— page_answer: the envelope for the shared pager —————


def test_page_answer_envelope_shape_and_shown_real_len():
    """The envelope shape is the one `pager.js` expects; `shown` is the page's real tail."""
    env = page_answer(rows=[1, 2, 3, 4, 5, 6, 7], total=137, page=3, per_page=50)
    assert set(env) >= {'rows', 'total', 'page', 'pages', 'per_page', 'shown'}
    assert env['shown'] == 7 and env['pages'] == 3 and env['page'] == 3
    assert env['rows'] == [1, 2, 3, 4, 5, 6, 7] and env['total'] == 137


def test_page_answer_clamps_page_and_counts_pages():
    """A request past the edge: the envelope carries the clamped number and an honest `pages`."""
    env = page_answer(rows=[], total=95, page=99, per_page=10)
    assert env['page'] == 10 and env['pages'] == 10 and env['shown'] == 0


def test_page_answer_extra_keys_merge_in():
    """`**extra` reaches the client next to the pager fields."""
    env = page_answer(rows=[1], total=1, live=9, filter='active')
    assert env['live'] == 9 and env['filter'] == 'active'


def test_page_answer_edge_inputs_do_not_crash():
    """No rows, negative `total`, page `abc` — an empty first-page answer."""
    env = page_answer(rows=None, total=-5, page='x')
    assert env['rows'] == [] and env['shown'] == 0 and env['total'] == 0
    assert env['page'] == 1 and env['pages'] == 1
