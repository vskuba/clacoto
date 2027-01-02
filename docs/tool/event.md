# Event notes — one home and one way in for every event

> Every event on the Events page goes through the protected local API as one `event.note`; a
> script, an add-on and the core's own writers use the same client and the same fields.

Search: add an event note, report an event from a script, event note fields, terminal event,
events HTTP API, event token, event outbox

## 1. Purpose

A note event carries an area, a level, a title, optional detail and project, its time, its id
and the token owner's name as source. It may also carry an optional `subject` (a short stable
fact it is about, for example `job:acme-addon/nightly`) and `closes: true` to say it closes an
earlier trouble of that subject. `event_note` is the one client; `event_store` is the
API's one writer and keeps a note once by id; `event_outbox` queues a note when the service is
down; `event_core` maps the core's old events (release, switch, rollback, setting change, tests
wrote home, out of memory, failed service, disk) to the same note form through `event_page`.
The core page still reads the old journal kinds (`deploy.release`, `setting.set`,
`tests.home_write`, `machine.oom`, `machine.service`, `machine.disk`) and draws them the same
as before, and `event_machine` reads the system journal into `event.note` through the API.

## 2. Commands

```bash
cct event_.event_note --area Files --level warn --title "Disk almost full" \
  --token-file ~/.local/state/my-addon/token
cct token_.token add my-addon --can events,jobs   # prints the token once
curl -sS -X POST http://127.0.0.1:8765/api/events \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"area":"Files","level":"warn","title":"Disk almost full","project":"deploy"}'
```

The Python way calls the same client and names the caller's token file:

```python
from clacoto.event_.event_note import event_note
event_note(area='Files', level='warn', title='Disk almost full',
           token_file='/home/me/.local/state/my-addon/token')
```

The HTTP body, its field limits and every status code are on the [API page](token_api.md);
the token's name becomes `source` and success answers 201 with the event id.

### 2.1 Answering an alert

```bash
cct event_.event_answer [--days N] [--json]          # open alerts and warnings, newest first
cct event_.event_answer --done <id> --note "what was done"
```

`event_answer` lists one line per subject — short id, level, area, project, title, how many
times the alert came and its last time. Answering writes one `event.note` through `event_note`
with `closes: true` and `answered: true` and the note as its detail; the page then shows the
row as `fixed_by: 'answer'` with the note as `fixed_note`, and the answering event itself
makes no row and no count of its own. An alert without a subject of its own is answered
under the derived subject `row:<area>/<project>/<title>`, which the page and the command
build the same way.

The same answer closes a row of an Overview error panel: a note with `closes: true` and
`answered: true` under a subject `overview:<panel>/<row key>` (the key is the run, the
repository-moment-step, the hook, the project-rule or the card id) rides in
`meta.row_answers`, newest per subject, kept 90 days. A subject longer than 160 characters
is cut and ends with the first eight hex digits of the SHA-256 of the whole key, so two
collections of the same data give the same short id. The nightly agent marks such rows
through `stats_overview --done <id> --note "what was done"`, which writes through this
same `event_note` and nothing else. A code-lint answer carries the findings at the answer
in the subject's value (`:<findings>`), the one place the note's public API has no field
of its own, so a grown number of findings opens the rule at once.

## 3. How it works

`event_note` checks the form once (`event_note_check`), resolves the token owner, posts to
`POST /api/events` and answers `{"ok": true, "error": ""}` when the API accepts or queues it.
The optional `subject`, `closes` and `answered` fields are validated there too: `subject` is
one line up to 160 characters, and `closes` and `answered` must be booleans. They travel
through the API and the outbox only when supplied, so an old sender keeps the exact old
payload and old journal rows stay as they were. A row with `closes: true` is an ordinary info
event on the page, unless it also carries `answered: true`, when it is an answer and makes no
row of its own.
An explicit token or token file that is missing is refused; the core's own writers pass none
and use `~/.local/state/clacoto/token`, issued by the release step (and lazily if absent).
The token never appears in an answer, the journal, an outbox file or an error.

When the service does not answer inside 0.3 s (connection refused, timeout, 5xx) the event is
written as a `0600` JSON file into `~/.local/state/clacoto/outbox/` (`0700`), named by the
SHA-256 of its id and carrying the event's own time and the resolved source. The API service
drains the folder at start and every half second through the same `event_store_add`; a
delivered or already-known id removes the file, so nothing is lost and nothing is doubled on
a replay or a restart. A 4xx answer is a refusal (bad token, bad field, rate limit), not a
queue request.

`event_store` checks the form and appends one `event.note` through the journal writer only
when the id is not already present; it shares the lock and the known-id cache with the outbox
drain, so two clients at once and a replay land each event once. The service answers 201 for
a duplicate id too, without writing a second row. Old rows without an id stay readable and
look the same on the page; the tool and hook statistics (`tests.run`, `tests.memory`,
`tool.run`, `hook.*`) still write the journal directly and do not go through the API.

The core writers (`deploy_ship_release`, `pipeline_step_bump`, `clacoto_settings`,
`deploy_workdirs`, `event_machine`, `clacoto_tests_seam`) call `event_core_note`, which maps
the old payload with `event_page_note` and sends the resulting note; the page reads both the
new `event.note` rows and the old kinds. A `switch` whose `version_from` equals `version_to`
changed nothing and writes no page event; its old `deploy.release` journal row stays for the
statistics readers. A release title names the package released: the project's own name
(`alpha-addon`, `clacoto` or `clacoto-tools`), never the internal `core` label.

The Events page data closes a `bad` or `warn` row when its subject has a closing `event.note`
with `closes: true` at or after the row: the row gets `fixed_at`, `fixed_note` (the closing
event's detail, `''` when it names none) and `fixed_by` — `'answer'` for an `answered`
closing, `'auto'` for an ordinary one. A row without a subject is closed under the derived
subject `row:<area>/<project>/<title>`, cut to the 160-character subject limit. The closing
event stays an ordinary info row and the chart buckets still count both events, unless it is
an answer. The lookup reads all event notes, so a closing event outside the shown days
still closes the row; a new failure after that closing is open again. Jobs write every
failure, timeout and refused registration under the subject `job:<owner>/<name>` and their
first `ok` or `nothing` run after a failure or refused registration writes one info event
titled `job NAME works again` with `closes: true`. How long a processed event stays shown is
the setting `badges.event_processed_days` (default 7, 1..90), next to
`badges.error_processed_days`.

## 4. Known problems

A refused event names the failing field and never echoes a token. Queued notes wait in the
caller's home and keep the time they happened. An unknown token is refused at once and never
queued. A broken JSON file stays in the outbox and counts as failed.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dda638a1
event_answer  37cc0346  unverified
event_core    5a0fccd8  unverified
event_machine df3277da  unverified
event_note    3b1e4a08  unverified
event_outbox  44b239b3  unverified
event_page    dd3aeebb  unverified
event_store   14c35248  unverified
-->
