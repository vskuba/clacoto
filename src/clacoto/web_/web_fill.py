"""A fingerprint of the site's fill: is the shop live or frozen — by the goods, not by the HTML.

Search: site fill fingerprint, is the shop live or frozen, marketplace content in motion, items and prices changes.

The question the module answers: "is the marketplace breathing?" — not once, but in
motion. A shop lives when its content moves: items appear, sold-out ones leave, prices
creep. Dropping in once a week to look is not an answer: memory between visits is needed,
and it lives here in the database.

## What we do NOT compare

Not HTML and not a screenshot: a shop's page is half noise — sale timers, "you viewed",
a recommendations carousel whose order changes from load to load. Comparing markup means
finding change every night, and on a dead site too. What is compared here are **only the
passed fields of an item**: the identifier (URL without parameters), price, availability.
The clock in the header never lands in this set.

## How the comparison works

The `web_fill_note` call receives a slice of the storefront — a list of items — and
matches it against what it remembers about `name` (the marketplace) from past slices:

* an item for the first time — `new`; gone from a full slice — `gone`;
* the price or availability shifted — `changed`;
* the slice's digital trace (`digest`) — a stable hash of the sorted tuples: the issuing
  order does not affect it, sorting heals that noise source too.

`web_fill_report` folds the diaries over a window and passes the verdict: `live` — the
content moved recently, `frozen` — silence longer than the threshold (the warehouse is
abandoned, and orders are better not sent there), `empty` — there were no slices at all.

## Storage

The `web_fill_*` family of tables — the project creates them in itself with a migration
(the deal is like `browser_*`: the module knows the names, the project seeds the schema):

```sql
CREATE TABLE IF NOT EXISTS `web_fill_item` (
    `name`        VARCHAR(190) NOT NULL,
    `item_id`     VARCHAR(190) NOT NULL,
    `price`       BIGINT       NULL COMMENT 'cents; NULL — the price is unknown',
    `in_stock`    TINYINT      NULL COMMENT '1 yes, 0 no, NULL — not said',
    `first_seen`  DATE         NOT NULL,
    `last_seen`   DATE         NOT NULL,
    `seen_days`   INT          NOT NULL DEFAULT 1,
    PRIMARY KEY (`name`, `item_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `web_fill_log` (
    `id`        BIGINT AUTO_INCREMENT PRIMARY KEY,
    `name`      VARCHAR(190) NOT NULL,
    `taken_at`  DATETIME     NOT NULL,
    `n_items`   INT          NOT NULL,
    `n_new`     INT          NOT NULL,
    `n_changed` INT          NOT NULL,
    `n_gone`    INT          NOT NULL,
    `whole`     TINYINT      NOT NULL DEFAULT 1,
    `digest`    CHAR(16)     NOT NULL,
    KEY `by_name` (`name`, `taken_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

## ⚠ The slice is full or partial

`whole=False` — the slice sees a **part** of the storefront (one category out of a
hundred): with such a slice vanished items are not counted — otherwise every selective
walk would report phantom "gone" for exactly what was not looked at this time.
`n_gone` makes sense only with `whole=True`.

* ⚠⚠ The item's identifier is normalized: scheme, `www`, host case, the trailing slash
  and **the whole query string** are thrown out. `?utm=…` is the same goods, and without
  normalization every ad link would birth a new item. Marketplaces whose items DO differ
  by a parameter (a rarity) pass `id` themselves — then normalization is not applied to
  the URL at all.
* ⚠ The price is compared in whole hundredths (`round(p*100)`): the floats "1999.9999999"
  and "2000.0000001" are one price, while float equality would report a change every slice.
* ⚠ `taken_at` — the calling machine's clock. Between projects in different timezones a
  shift of hours is tolerable: the verdict looks at days, not hours.
"""

import hashlib
import json
import sys
import urllib.parse
from datetime import datetime

from clacoto.logging_.logging_ import logger_info
from clacoto.mysql_.mysql_ import mysql_get_db_async
from clacoto.cli_.cli_argparse import ToolArgumentParser

# Days of silence after which the warehouse is declared abandoned. Two weeks is the
# compromise: storefronts are refreshed in weekly batches, and a month without a single
# movement means there is nothing left to move.
WEB_FILL_FROZEN_DAYS = 14

# How many diary rows the report lifts at a time. Slices are frequent, but even over a
# year they add up to thousands; the aggregates are counted by the database, and into
# memory goes as much as a human can read.
WEB_FILL_LOG_ROWS = 400


async def web_fill_note(name: str, items, whole: bool = True,
                        when: datetime | None = None) -> dict:
    """Remember a slice of the storefront and report how it differs from memory.

    Search: remember a slice of the storefront and diff it, fill memory of the page, what changed on the listing since last time

    Args:
        name: the marketplace's key (domain, shop — the same one as in reports).
        items: the items; each a dict `{'url'|'id', 'price'?, 'in_stock'?}`
            or a tuple `(url_or_id, price, stock)`.
        whole: whether the slice is full; with `False` the vanished are not counted
            (see the module docstring).
        when: the slice's moment; the default — the calling machine's clock.

    Returns:
        dict: `n` — items in the slice, `new` / `changed` / `gone` — the movements,
        `whole` — how the slice was counted, `digest` — the digital trace (for matching
        two slices against each other without reading memory).

    Raises:
        ValueError: an empty `name`, or an item without any identifier.
    """
    if not str(name).strip():
        raise ValueError('web_fill_note: an empty name — the slice would be remembered under it')

    now = when or datetime.now()
    today = now.date()

    current: dict[str, tuple] = {}
    for item in items or ():
        if isinstance(item, dict):
            key = str(item.get('id') or item.get('url') or '').strip()
            price, stock = item.get('price'), item.get('in_stock')
            if not item.get('id'):
                key = web_fill_item_id(key)
        else:
            key, price, stock = (list(item) + [None, None])[:3]
            key = str(key).strip()
            if not isinstance(item, (list, tuple)) or _looks_url(key):
                key = web_fill_item_id(key)
        if not key:
            raise ValueError(f'web_fill_note: the item has neither url nor id: {item!r}')
        current[key] = (None if price is None else int(round(float(price) * 100)),
                        None if stock is None else (1 if stock else 0))

    pairs = sorted((key, price, stock) for key, (price, stock) in current.items())
    digest = hashlib.sha256('|'.join(
        f'{k}~{"" if p is None else p}~{"" if s is None else s}' for k, p, s in pairs
    ).encode('utf-8')).hexdigest()[:16]

    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT `item_id`, `price`, `in_stock`, `first_seen` FROM `web_fill_item`'
            ' WHERE `name` = %s', (str(name), ))
        memory = {row['item_id']: row for row in await db.fetchall() or []}

        fresh = sum(1 for key in current if key not in memory)
        moved = sum(1 for key, (price, stock) in current.items()
                    if key in memory and (
                        _cents(memory[key]['price']) != price
                        or _flag(memory[key]['in_stock']) != stock))
        vanished = 0
        if whole:
            vanished = sum(1 for key, row in memory.items()
                           if key not in current and row['first_seen'] <= today)

        if current:
            await db.executemany(
                'INSERT INTO `web_fill_item` (`name`, `item_id`, `price`, `in_stock`,'
                ' `first_seen`, `last_seen`, `seen_days`) VALUES (%s, %s, %s, %s, %s, %s, 1)'
                ' ON DUPLICATE KEY UPDATE `price` = VALUES(`price`),'
                ' `in_stock` = VALUES(`in_stock`),'
                ' `last_seen` = GREATEST(`last_seen`, VALUES(`last_seen`)),'
                ' `seen_days` = `seen_days` + (`last_seen` < VALUES(`last_seen`))',
                [(str(name), key, price, stock, today, today)
                 for key, (price, stock) in current.items()])

        await db.execute(
            'INSERT INTO `web_fill_log` (`name`, `taken_at`, `n_items`, `n_new`,'
            ' `n_changed`, `n_gone`, `whole`, `digest`)'
            ' VALUES (%s, %s, %s, %s, %s, %s, %s, %s)',
            (str(name), now, len(current), fresh, moved, vanished, 1 if whole else 0, digest))

    logger_info(f'[fill] {name}: {len(current)} items,'
                f' new {fresh}, moved {moved}, gone {vanished}')
    return {'n': len(current), 'new': fresh, 'changed': moved, 'gone': vanished,
            'whole': whole, 'digest': digest}


async def web_fill_report(name: str, days: int = 30) -> dict:
    """The marketplace's verdict by the fill memory over a window.

    Search: marketplace verdict from the fill memory, is the storefront active over a window, listing health for the period

    Args:
        name: the same key the slices were laid under.
        days: the window's depth in days.

    Returns:
        dict: `status` — `live` (the content moved), `frozen` (silence longer than
        `WEB_FILL_FROZEN_DAYS`) or `empty` (there were no slices); `n_items` — how many
        items remember a sighting over the window; `new` / `changed` / `gone` — sums of
        the movements; `new_day` — items seen for the first time in the past day;
        `since_move` — days since the last movement (None if there was none);
        `first` — the earliest slice; `last` — the latest.

    ⚠ `new` is the sum of first-appearance events over the window, not "how much is new
    right now": an item is born new exactly once, and while the marketplace is younger
    than the window, `new` is identically equal to `n_items` — that is a property of the
    metric, not of the storefront. The question "what is new now?" is answered by
    `new_day`.
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT COUNT(*) n, MIN(first_seen) first_seen,'
            ' SUM(`first_seen` >= NOW() - INTERVAL 1 DAY) new_day'
            ' FROM `web_fill_item`'
            ' WHERE `name` = %s AND `last_seen` >= CURDATE() - INTERVAL %s DAY',
            (str(name), int(days)))
        catalog = await db.fetchone() or {}
        await db.execute(
            'SELECT COUNT(*) n, MIN(taken_at) first_at, MAX(taken_at) last_at,'
            ' SUM(`n_new`) new, SUM(`n_changed`) changed, SUM(`n_gone`) gone,'
            ' MAX(CASE WHEN `n_new` + `n_changed` + (`whole` * `n_gone`) > 0'
            '     THEN `taken_at` END) moved_at'
            ' FROM `web_fill_log` WHERE `name` = %s AND `taken_at` >= NOW() - INTERVAL %s DAY',
            (str(name), int(days)))
        diary = await db.fetchone() or {}

    if not diary.get('n'):
        return {'status': 'empty', 'n_items': int(catalog.get('n') or 0),
                'new_day': int(catalog.get('new_day') or 0)}

    moved_at = diary.get('moved_at')
    # Whole days, not `.days`: for a negative remainder (the slice was just taken, the
    # clocks drifted a second apart) `.days` gives −1, and "there was a movement" would
    # read as "tomorrow".
    since_move = (max(0, int((datetime.now() - moved_at).total_seconds() // 86400))
                  if moved_at else None)
    status = ('live' if since_move is not None and since_move < WEB_FILL_FROZEN_DAYS
              else 'frozen')
    return {
        'status': status,
        'n_items': int(catalog.get('n') or 0),
        'new': int(diary.get('new') or 0),
        'new_day': int(catalog.get('new_day') or 0),
        'changed': int(diary.get('changed') or 0),
        'gone': int(diary.get('gone') or 0),
        'first': str(diary.get('first_at') or ''),
        'last': str(diary.get('last_at') or ''),
        'since_move': since_move,
        'notes': int(diary.get('n') or 0),
    }


async def web_fill_days(name: str, days: int = 14) -> dict:
    """The storefront's day-by-day activity over a window — the shop's viability raw.

    Search: day by day storefront activity, per day listing activity, is the shop alive these days

    Args:
        name: the same key the slices were laid under.
        days: the window's depth in days.

    Returns:
        dict: `rows` — days from newer to older, a row is
        `{'day', 'notes', 'views', 'new', 'changed', 'gone'}`: `notes` — slices taken,
        `views` — items in them in total (the walk's intensity, not uniqueness),
        `new` / `changed` / `gone` — the movements. Days without slices are absent from
        the list: the silence is visible exactly by the missing row, padding zeros here
        is pointless — the reader keeps the counter.

    ⚠ `gone` is summed only from full slices (`whole = 1`): under a partial one, unseen
    is not vanished, otherwise every selective walk would report phantom "gone" for
    exactly what was not looked at this time.
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT DATE(`taken_at`) day, COUNT(*) notes, SUM(`n_items`) views,'
            ' SUM(`n_new`) new, SUM(`n_changed`) changed,'
            ' SUM(CASE WHEN `whole` = 1 THEN `n_gone` ELSE 0 END) gone'
            ' FROM `web_fill_log` WHERE `name` = %s'
            '   AND `taken_at` >= CURDATE() - INTERVAL %s DAY'
            ' GROUP BY day ORDER BY day DESC', (str(name), int(days)))
        rows = await db.fetchall() or []

    return {'rows': [{'day': str(r['day']), 'notes': int(r['notes'] or 0),
                      'views': int(r['views'] or 0), 'new': int(r['new'] or 0),
                      'changed': int(r['changed'] or 0),
                      'gone': int(r['gone'] or 0)} for r in rows]}


def web_fill_item_id(url_or_id: str) -> str:
    """The item's canonical identifier from an address.

    Search: canonical item id from a marketplace url, which listing is this address, parse the item identifier

    Throws out the scheme, `www`, the trailing slash and **the parameters in full**: the
    same card with `?utm_source=…` and without is the same goods, and counting it as new
    at every link means devaluing the whole report.
    """
    raw = str(url_or_id).strip()
    if '://' not in raw and '/' not in raw and '?' not in raw:
        return raw  # this IS the id, we do not touch it
    parts = urllib.parse.urlsplit(raw if '://' in raw else 'http://' + raw)
    host = parts.netloc.lower().removeprefix('www.')
    path = parts.path.rstrip('/')
    return host + path


def _looks_url(key: str) -> bool:
    return '://' in key or key.count('/') > 1 or '.' in key.split('/')[0]


def _cents(value) -> int | None:
    return None if value is None else int(value)


def _flag(value) -> int | None:
    return None if value is None else int(value)


# ── CLI ────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import argparse
    import asyncio

    parser = ToolArgumentParser(
        description='A fingerprint of the storefront fill: note — remember a slice, '
                    'report — the verdict.')
    sub = parser.add_subparsers(dest='mode', required=True)

    p_note = sub.add_parser('note', help='remember a slice from a JSON file (- = stdin)')
    p_note.add_argument('--name', required=True, help='the marketplace key')
    p_note.add_argument('--file', required=True, help='items: [{url|id, price?, in_stock?}]')
    p_note.add_argument('--part', action='store_true',
                        help='the slice is partial, do not count "gone"')

    p_report = sub.add_parser('report', help='what the database remembers of the marketplace')
    p_report.add_argument('--name', required=True)
    p_report.add_argument('--days', type=int, default=30)

    p_days = sub.add_parser('days', help='the day-by-day activity over a window')
    p_days.add_argument('--name', required=True)
    p_days.add_argument('--days', type=int, default=14)

    args = parser.parse_args()

    if args.mode == 'note':
        raw = sys.stdin.read() if args.file == '-' else open(args.file, encoding='utf-8').read()
        result = asyncio.run(web_fill_note(args.name, json.loads(raw), whole=not args.part))
    elif args.mode == 'days':
        result = asyncio.run(web_fill_days(args.name, days=args.days))
    else:
        result = asyncio.run(web_fill_report(args.name, days=args.days))
    print(json.dumps(result, ensure_ascii=False, default=str, indent=1))
