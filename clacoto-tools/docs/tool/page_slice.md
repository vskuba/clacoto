# page_slice — one answer for a list page's bounds

> Every list rewrites offset, limit and page count and gets one edge wrong. `page_slice` centralizes the arithmetic and `page_answer` builds the envelope the shared pager expects.

Search: pagination bounds for a list page, offset limit and page count, clamp a page number, list pager envelope

## 1. Purpose

`page_slice` computes `page`, `per_page`, `offset`, `limit` and `pages` from a page request. `page_count` returns the page count for a total. `page_answer` wraps rows into the shared envelope the panel's pager (`dashboard/js/pager.js`) expects: `rows`, `total`, `page`, `pages`, `per_page`, `shown`. Use it for every list page instead of a local arithmetic copy.

## 2. Commands

```python
from clacoto_tools.page_.page_slice import page_answer, page_slice

bounds = page_slice(page, per_page, total)
rows = await db.fetch(..., bounds['limit'], bounds['offset'])
return page_answer(rows, total, bounds['page'], bounds['per_page'], whole=all_rows)
```

`page_slice(page=1, per_page=50, total=None)` returns the bounds; `page_count(total, per_page)` returns the count; `page_answer(rows, total, page=1, per_page=50, **extra)` returns the envelope. `PAGE_SLICE_PER_PAGE` is 50 and `PAGE_SLICE_PER_PAGE_MAX` is 500.

## 3. How it works

A page below one or a non-number becomes the first page; a non-number `per_page` becomes the default, zero or negative becomes one, and a value above 500 is capped. When `total` is known, a page past the end is clamped to the last existing page and `pages` is computed; when `total` is `None`, the page is not clamped and `pages` is zero, meaning unknown. The page count is computed with integer ceiling division, not `math.ceil`, so a large total is not rounded away.

An empty list is one page, not zero. `shown` is the length of the returned rows, not `per_page`: the last page may have fewer. `total` in the envelope is the count the pages are computed from; for a filtered list it is the found count, while the database size goes in an extra field such as `whole`.

## 4. Known problems

- **Pass `total` when it is known.** Without it the page is not clamped and a `?page=9999` request fetches rows far beyond the data.
- **Compute `total` before fetching rows.** A count after the fetch can disagree with the page that was read.
- **`pages=0` means unknown, not empty.** An empty list with a known total has `pages=1`.
- **Do not count a filtered list with the whole database size.** The pager would show pages the selection does not have.
- **`shown` is the real row count.** Do not render it as `per_page`; the last page has fewer rows.
- **A per-list envelope would need a per-list pager.** Use `page_answer`; extra fields are merged in.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a5977e94
page_slice    baaca5fc
-->
