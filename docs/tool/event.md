# Event notes — one home and one way in for every event

> An add-on, service or script declares an event once and adds it through the same `event_note`
> function, whether the caller is Python, the terminal or the HTTP door.

Search: add an event note, report an event from a script, event note fields, event from the terminal,
events HTTP API, event token

## 1. Purpose

A note event carries an area, a level, a title, optional detail and project, its time and who
says it. The Events page reads the one `event.note` journal kind; the caller does not write the
page or the journal itself. `event_page` chooses the page record and collects the section, and
`event_machine` reads the system journal into the same journal once.

## 2. Commands

The terminal ways call `event_note` and manage the HTTP tokens:

```bash
cct event_.event_note --area Files --level warn --title "Disk almost full" --source deploy
cct event_.event_token add deploy   # prints the token once
cct event_.event_token list         # names and days only
cct event_.event_token drop deploy
```

The Python way calls the same function:

```python
from clacoto.event_.event_note import event_note
event_note(area='Files', level='warn', title='Disk almost full', source='deploy')
```

The HTTP way posts the same fields without `source` to `/api/events`; the token's name
becomes the source. A host that accepts the API passes the request to `event_request`:

```bash
curl -X POST http://127.0.0.1:PORT/api/events \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"area":"Files","level":"warn","title":"Disk almost full","project":"deploy"}'
```

Success is 201 `{"ok": true}`. `event_request` answers 400 (a wrong field, named), 401 (no or
wrong token, the same answer), 405 (not POST), 413 (over 16 KiB), 415 (not JSON) and 429 (more
than 60 valid requests a minute for one token). There is no CORS header at all.

## 3. How it works

`event_note(area, level, title, detail='', project='', t=None, source='')` checks the contract:
area 1-40 characters, level `info`, `warn` or `bad`, title one line of 1-200 characters, detail
up to 2000 characters, `t` in Unix seconds and not more than five minutes ahead. The title and
area are folded to one line and control characters are removed from every text field. HTML is
kept as plain text. The one `event.note` row goes through the journal with `live=True`, so the
journal's secret scrub stays in force. The Statistics Events section only calls
`event_page_collect`; its `EVENT_PAGE_RECORDS` table maps each old kind and `event.note` to a
function(payload, event) that returns the record. `event_machine_sync` reads the kernel and
user journal into `machine.*` rows before the section reads them. `event_token` keeps the named
HTTP tokens in `~/.local/state/clacoto/event_tokens.json` and checks them in constant time;
`event_token_check` returns the matching name. `event_request` is the pure HTTP contract:
`event_request(method, headers, body, now=None)` checks the request and calls `event_note`, without
a server in the core.

## 4. Known problems

A refused event answers `{"ok": False, "error": "..."}` and the reason names the field. A title
or area that becomes empty after cleaning is refused. The journal is the only store; a failed
write returns `ok` false and never raises.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e92207c8
event_machine df3277da
event_note    cae7ce57
event_page    b0d64e29
event_request f03ed84e
event_token   6e76f115
-->
