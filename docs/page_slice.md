# Page slice — a list page with one answer

> Page arithmetic looks like three lines and gets rewritten in every list. By
> the moment this module appeared it lay **in six places of three projects** —
> buyers, fingerprints, sessions, blocks, intents, the journal — and slightly
> differently everywhere.

## 1. How to call

```python
from page_.page_slice import page_answer, page_slice

bounds = page_slice(page, per_page)          # offset, limit, trimmed page
rows = await db.fetch(..., bounds['limit'], bounds['offset'])
return page_answer(rows, total, bounds['page'], bounds['per_page'], live=9)
```

| Function | Contract |
|---------|----------|
| `page_slice(page, per_page, total=None)` | `{page, per_page, offset, limit, pages}` |
| `page_count(total, per_page)` | how many pages; an empty list — one |
| `page_answer(rows, total, page, per_page, **extra)` | an envelope for the shared pager |

## 2. ⚠⚠ The trouble is not in the volume but in the edges

A page below one, a zero `per_page`, an empty list, a number greater than
the pages there are, `?page=abc` from the address bar. Every copy errs at its own edge, and
the error is not visible at once — the list simply shows the wrong thing.

| Edge | Answer |
|------|-------|
| an empty list | **one** page, not zero: it exists, it is just empty |
| `page` greater than there are | trimmed to the last, not a refusal |
| `page=abc`, `per_page=''` | the first page, the default |
| `per_page=100000` | the ceiling `PAGE_SLICE_PER_PAGE_MAX` |

⚠ The number is trimmed, not rejected: a person pressed "forward", the list shrank
meanwhile — a refusal would show an empty screen instead of a list that did not go
anywhere.

⚠ Ceil division with integers (`-(-a // b)`), not `math.ceil`: the latter converts to float,
and on millions of rows the last page would be lost to the error.

## 3. An envelope of one shape

`page_answer` assembles what the panel's shared pager
expects (`dashboard/js/pager.js`): `rows`, `total`, `page`, `pages`, `per_page`,
`shown`. Its own shape at every list would mean its own pager at every
page — exactly what we are leaving behind.

⚠⚠ `total` in the envelope is **what the pages are counted by**. For a list with a
filter that is the found, not the whole database; the database's size rides by its own field (`whole` at
the buyers). Put the database there — and "forward" would lead to pages that do not exist in
the selection.

⚠ `shown` — the length of `rows`, not `per_page`: on the last page there are fewer of them, and
the caption "shown 50 of 137" over seven rows would be a lie.