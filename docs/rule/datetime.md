# Datetime Rules — time and time zones

> One rule covers everything: **any timestamp a human sees is shown in the time zone from
> the `timezone` setting.** A person checks it against the wall clock, not against the
> container's clock.

Search: time zones in timestamps, store in utc display in setting zone, read timezone setting once per batch, compare timestamps from one source, browser converts timestamp itself

## 1. Three zones that drift apart

Containers live by UTC — both the application and the database. The user lives in their own
zone. The `timezone` setting in the settings table (`'+3'`, `'UTC-2'`) says which one exactly.

Hence three sources of time, and they do not agree:

| Source | What it gives |
|----------|----------|
| `datetime.now()` in the container | the image's zone — UTC by a coincidence of settings, not by design |
| `NOW()` / `CURRENT_TIMESTAMP` in the database | the database's zone — also UTC |
| the `timezone` setting | the zone in which the human reads |

The rule is simple: **store in UTC, display in the setting's zone.**

## 2. What to do when displaying

Time read from the database is shifted before display. No "it will roughly match": a
three-hour gap looks like a stamp from the future or from the past, and the person starts
looking for a failure that does not exist.

```python
offset = await setting_get('timezone', '+0')
shown = datetime_offset_apply(row['created_at'], offset)
```

**Read the setting once per batch.** A list holds dozens of stamps; a query per row is a
query for nothing. A one-off display is covered by the ready `datetime_local(value)`, which
takes the offset itself.

## 3. What to do when comparing

You may compare only values **from one source**. The classic trap: the stamp was written by
the application in the setting's zone, and its freshness is checked through the database's
`NOW()`. With zones apart, a record is either forever "fresh" or instantly "rotten" — and
either looks like a random failure, not a zone mistake.

```python
# Like this: both sides from one source
stale_before = await datetime_now() - timedelta(seconds=60)
"... WHERE last_seen_at >= %s", (stale_before,)

# Not like this: the app wrote the stamp, the database computes the threshold
"... WHERE last_seen_at >= NOW() - INTERVAL 60 SECOND"
```

The same applies to manual checks: `TIMESTAMPDIFF(SECOND, <stamp>, NOW())` over a column the
application writes gives the zone difference, not the record's age.

## 4. Columns the frontend reads on its own

A separate case: the value goes to the browser, and the browser converts it itself —
`new Date(str + 'Z')`. Such columns are written **strictly in UTC** and are not shifted on
the server: otherwise the shift is applied twice.

A column has this feature for life. If it is written in UTC for the frontend, then no
server-side display may shift it, and vice versa. Mixing two conventions in one table is a
source of discrepancies caught by the eye and never by autotests.

## 5. Checklist

- [ ] a new timestamp: decided who reads it — the server or the browser;
- [ ] display to a human goes through the offset from the setting;
- [ ] the setting is read once per list, not per row;
- [ ] the freshness comparison takes both sides from one source;
- [ ] in manual database queries `NOW()` is not compared with an application stamp.

## 6. Why

UTC storage and one display zone stop a timestamp from changing meaning between the container and the reader.

## 7. Example

❌ `datetime.now()` written to the DB and shown as-is.
✅ Store UTC, read the `timezone` setting once, and show the converted value.
