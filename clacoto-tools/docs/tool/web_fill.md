# web_fill — is a marketplace live or frozen, by its goods

> A shop is alive when its items move: new goods appear, sold-out ones leave, prices creep. `web_fill` remembers slices of a storefront and reports whether the content changed over a window.

Search: is a marketplace live or frozen, track item prices and stock over days, storefront activity by goods, marketplace fill fingerprint

## 1. Purpose

`web_fill` compares only the passed item fields: identifier (URL without query), price and availability. `web_fill_note` records a slice and reports what changed against memory; `web_fill_report` folds the diary over a window into `live`, `frozen` or `empty`; `web_fill_days` returns day-by-day activity.

Use it to decide whether a marketplace is worth sending orders to. Do not compare HTML or screenshots: a shop page is half noise (timers, carousels, "you viewed").

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_fill note --name shop.example --file /tmp/items.json
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_fill note --name shop.example --file - --part < /tmp/slice.json
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_fill report --name shop.example --days 14
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_fill days --name shop.example --days 30
```

`note` takes `--name`, `--file` (`-` reads stdin) and `--part` for a partial slice; `report` and `days` take `--name` and `--days`. The `--days` default is 30 for `report` and 14 for `days`. A slice is `[{"url"|"id": ..., "price": ..., "in_stock": ...}]` (tuples `(url_or_id, price, stock)` work from Python too).

## 3. How it works

`web_fill_note` matches the slice against what is remembered for the marketplace. An item seen for the first time is `new`; gone from a full slice is `gone`; a changed price or availability is `changed`. The digital trace is a stable hash of the sorted tuples, so the order of issuing does not affect it. A partial slice does not mark missing items as gone. An identifier from a URL is canonicalized: scheme, `www`, host case, trailing slash and the whole query string (and fragment) are dropped; an explicit `id` is taken as-is. Prices are rounded to whole cents (`round(p * 100)`), so float noise does not report a change.

`web_fill_report` folds the diaries over the window: `live` means content moved recently, `frozen` means silence longer than the 14-day threshold, `empty` means no slices. It returns the movement sums, `since_move` in whole days, `first`/`last` slice times and a `notes` count; the `empty` answer carries only `status`, `n_items` and `new_day`. `web_fill_days` gives the day-by-day activity as `{'day', 'notes', 'views', 'new', 'changed', 'gone'}` rows, newest first, with days that had no slice simply absent. The project creates the `web_fill_item` and `web_fill_log` tables with a migration; the module knows the names and does not create the schema.

## 4. Known problems

- **The project must create the tables.** A missing migration is a database error, not an empty report.
- **A partial slice must say so.** Without `--part`, every item absent from the slice is counted as gone.
- **Price is passed in major units and stored as cents.** `19.99` is remembered as `1999`; `NULL` means the price is unknown, not zero.
- **The item id is canonicalized.** A URL with tracking parameters is the same item as the clean URL; a changed product id is a new item.
- **The marketplace name is the key.** A typo in `--name` starts a separate history and reports `empty`.
- **HTML and screenshots are not compared.** A live shop with a static-looking page is still judged by goods, not by markup.
- **A frozen verdict needs a window.** One slice cannot show motion; collect for at least a few days.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f3d756f8
web_fill      a114ea0d
-->
