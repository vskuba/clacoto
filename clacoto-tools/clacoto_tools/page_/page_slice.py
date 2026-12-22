"""List page: offset, limit and page count — in one answer.

Search: pagination of a list page, offset limit and page count in one answer, page arithmetic for a panel
Documentation: page_slice

Page arithmetic looks like three lines and gets rewritten in every list:
`offset = (page - 1) * per_page`, `pages = max(1, -(-total // per_page))`. By
the time this module appeared it sat **in six places across three projects** —
buyers, fingerprints, sessions, blocks, intents, journal — and slightly
different in each.

The trouble is not volume but edges: page below one, zero `per_page`, an empty
list, a page number past what exists. Each copy gets its own edge wrong, and the
bug shows up late — the list just shows the wrong thing.

## ⚠⚠ `pages` is never zero

An empty list is **one** page, not zero: the page exists, it is merely empty.
Zero here would mean "no pages at all", and the pager would show "1 of 0".

## ⚠ The page number is clamped, not rejected

A person pressed "next" on the last page and the list shrank since — there is no
reason to demand a refusal: the last existing page is returned. A refusal would
mean an empty screen instead of a list that went nowhere.

## ⚠ One answer shape for all lists

`page_answer` builds the envelope the panel's shared pager expects
(`dashboard/js/pager.js`): `rows`, `total`, `page`, `pages`, `per_page`,
`shown`. A per-list shape would mean a per-page pager — exactly what we are
moving away from.
"""

# Rows per page when the caller says nothing. ⚠ Fifty is not taste: that is what
# fits a laptop screen without scrolling the table, and a person reads no more
# anyway — they page through.
PAGE_SLICE_PER_PAGE = 50

# Ceiling for rows per page. ⚠ Needed against `?per_page=100000` in the address
# bar: such a request hands the browser a table it takes a second to render, and
# it looks like "the panel hung".
PAGE_SLICE_PER_PAGE_MAX = 500


def page_slice(page: int = 1, per_page: int = PAGE_SLICE_PER_PAGE,
               total: int = None) -> dict:
    """Page bounds: `{'page', 'per_page', 'offset', 'limit', 'pages'}`.

    Search: page bounds offset and limit, current page window for a query, page and per page to offset

    Args:
        page: number starting at one; below one or not a number — the first page.
        per_page: rows per page; clamped by `PAGE_SLICE_PER_PAGE_MAX`.
        total: how many rows in all. If known — the number is clamped to the last
            page and `pages` is computed; `None` — nothing to compute with, and
            `pages` comes as zero meaning "unknown".

    ⚠⚠ Pass `total` when you know it, and compute it **before** fetching rows.
    Without it the number is not clamped, and a `?page=9999` request fetches rows
    at an offset past the end: the answer comes with a clamped number ("47 of
    47") and an empty list. That looks like "the last page is empty", not like a
    past-the-edge request — caught by a test exactly that way.
    """
    per_page = _whole(per_page, PAGE_SLICE_PER_PAGE)
    per_page = min(max(1, per_page), PAGE_SLICE_PER_PAGE_MAX)
    page = max(1, _whole(page, 1))

    pages = 0
    if total is not None:
        pages = page_count(total, per_page)
        # ⚠ Clamp, don't reject (see the header): the list may have shrunk
        # between two clicks, and that is no reason to show an empty screen.
        page = min(page, pages)

    return {'page': page, 'per_page': per_page, 'pages': pages,
            'offset': (page - 1) * per_page, 'limit': per_page}


def page_count(total: int, per_page: int = PAGE_SLICE_PER_PAGE) -> int:
    """How many pages a list has; an empty list has one.

    Search: how many pages a list has, page count of a total, empty list has one page

    ⚠ Round-up division without `math.ceil`: it converts to float, and on large
    lists (millions of rows) the last page would be lost to rounding.
    `-(-a // b)` stays integral and is always exact.
    """
    per_page = max(1, _whole(per_page, PAGE_SLICE_PER_PAGE))

    return max(1, -(-max(0, _whole(total, 0)) // per_page))


def page_answer(rows: list, total: int, page: int = 1,
                per_page: int = PAGE_SLICE_PER_PAGE, **extra) -> dict:
    """The page envelope — the one the panel's shared pager expects.

    Search: the page envelope for the panel pager, list response with rows and total and pages, paged json for the frontend

    Args:
        rows: the rows of this page.
        total: how many rows in all (regardless of page).
        page, per_page: what was requested.
        extra: what to add to the answer — counters, filters, anything of your own.

    Returns:
        `{'rows', 'total', 'page', 'pages', 'per_page', 'shown', **extra}`.

    ⚠ `shown` is the length of `rows`, not `per_page`: the last page has fewer,
    and a caption "showing 50 of 137" over seven rows would lie.
    """
    bounds = page_slice(page, per_page, total)

    return {'rows': list(rows or []), 'total': max(0, _whole(total, 0)),
            'page': bounds['page'], 'pages': bounds['pages'],
            'per_page': bounds['per_page'], 'shown': len(rows or []),
            **extra}


# ── implementation details ─────────────────────────────────────────────────

def _whole(value, default: int) -> int:
    """An integer from anything; if it fails — the default.

    ⚠ A page number arrives from the address bar, where it can be empty, `abc`,
    or `1.5`. Crashing on that is not allowed: it is not a server error but a
    typo in a link, and the answer should be the first page.
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
