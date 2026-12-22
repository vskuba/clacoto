# Page slice — a list page in one answer

> The page arithmetic looks like three lines and is written anew in every list. By
> the time this module appeared it lay **in six places of three projects** — buyers,
> fingerprints, sessions, blocks, intentions, the log, — and everywhere slightly
> different.

## 1. How to call it

```python
from page_.page_slice import page_answer, page_slice

bounds = page_slice(page, per_page)          # offset, limit, the trimmed page
rows = await db.fetch(..., bounds['limit'], bounds['offset'])
return page_answer(rows, total, bounds['page'], bounds['per_page'], live=9)
```

| Function | Contract |
|---------|----------|
| `page_slice(page, per_page, total=None)` | `{page, per_page, offset, limit, pages}` |
| `page_count(total, per_page)` | how many pages; an empty list — one |
| `page_answer(rows, total, page, per_page, **extra)` | the envelope for the shared pager |

## 2. ⚠⚠ The trouble is not in the amount but in the edges

A page less than one, a zero `per_page`, an empty list, a number bigger than the
pages, `?page=abc` from the address bar. Every copy errs in its own edge, and the
error is not visible right away — the list just shows the wrong thing.

| Edge | Answer |
|------|-------|
| an empty list | **one** page, not zero: it exists, it is just empty |
| `page` bigger than there is | trimmed to the last, not a refusal |
| `page=abc`, `per_page=''` | the first page, the default |
| `per_page=100000` | the `PAGE_SLICE_PER_PAGE_MAX` ceiling |

⚠ The number is trimmed, not rejected: the human pressed "forward", and during that
time the list shrank — a refusal would show an empty screen instead of a list that
did not go anywhere.

⚠ Ceiling division by integers (`-(-a // b)`), not `math.ceil`: that one converts to
float, and at millions of rows the last page would be lost on rounding error.

## 3. An envelope of one shape

`page_answer` assembles what the panel's shared pager expects
(`dashboard/js/pager.js`): `rows`, `total`, `page`, `pages`, `per_page`, `shown`. A
list's own shape would mean a pager of its own at every page — exactly what we are
moving away from.

⚠⚠ `total` in the envelope is **what the pages are counted by**. For a list with a
filter it is the found, not the whole database; the database size goes in its own
field (`whole` for buyers). Put the database there — and "forward" would take to
pages the selection does not have.

⚠ `shown` is the length of `rows`, not `per_page`: on the last page there are fewer,
and the caption "showing 50 of 137" over seven rows would be a lie.
