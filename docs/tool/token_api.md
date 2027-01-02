# Protected API — tokens, events and jobs behind one local service

> One core service listens on 127.0.0.1; every route needs a named token with a right, every
> event of the Events page goes through `POST /api/events`, and jobs register and report there; the
> dashboard lists their cards on the Planned page.

Search: API service, token rights events jobs, POST /api/events, jobs API, bearer token,
local service port, add-on token file

## 1. Purpose

The core runs one long-lived service (`clacoto.api_.api_server`) that owns the protected HTTP API on
the loopback interface. A token is a named secret with rights; the token store keeps only its
SHA-256. The Events page has one ingress: `POST /api/events`, used by scripts, add-ons and
the core's own events. Jobs register a command and schedule through the same service, which
runs at most two at a time, keeps their last runs and sends the events they report; the
dashboard's Planned page lists the job cards.

## 2. Commands

```bash
cct token_.token add deploy --can events,jobs   # prints the token once
cct token_.token list                           # names, rights, dates (never token or hash)
cct token_.token drop deploy
curl -sS -X POST http://127.0.0.1:8765/api/events \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"area":"Files","level":"warn","title":"Disk almost full","project":"deploy"}'
curl -sS -X POST http://127.0.0.1:8765/api/jobs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"nightly","title":"Nightly check","command":["/usr/local/bin/check"],"schedule":"daily 05:00","timeout":600}'
```

The service runs as the core's declared service record and user unit. The add-on token file is
`~/.local/state/<add-on>/token` (0600, folder 0700), written by the release step that
installs the add-on; the core keeps its hash under the add-on's name.

## 3. Tokens

The store is `~/.local/state/clacoto/tokens.json` (0600, folder 0700) with a side lock and
atomic replace. The record fields are name, SHA-256, rights, created and last_used (written at
most once a minute per token). Rights today: `events` (read and add events) and `jobs`
(register, list, drop and run jobs). A new right is one row in
`token_right.TOKEN_RIGHT_ROWS`.

`token_issue` adds, lists and drops tokens (and reconciles add-on token files); `token_store`
is the only reader and writer of the store; `token_filter` runs before every API route (the Intercepting Filter): no
token or an unknown token answers the same 401; a known token without the route's right
answers 403; over the limit answers 429. Every request with a known token counts (60 a minute
per token), unknown tokens share one small window (10 a minute). The token is compared in
constant time and never appears in an answer, a log, an exception text, the journal or the
process list. A removed add-on loses its file and hash; a valid existing file is never
overwritten. The core itself always gets `~/.local/state/clacoto/token`, so its own events
use this API. An unreadable token store still refuses every request with 401, but leaves one
stderr line and one `bad` event per start of the trouble (written straight through
`event_store_add`, since no token works then); it reports again only after the store is
readable and later breaks again.
Only the service reports its store: a client that looks up its own token name and cannot read
the store gets no name and writes no alert.

```bash
TOKEN=$(cct token_.token add demo --can events,jobs)   # printed once, keep it private
curl -sS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/api/jobs
```

## 4. Events

The body fields are `area`, `level`, `title`, optional `detail`, `project`, `id` and `t`;
optional `subject` (a short stable text, one line up to 160 characters) and `closes` (a
boolean, default false) name what the event is about and whether it closes that subject's
earlier trouble; the token's name becomes `source`. Success is 201 `{"ok": true}`. Refusals: 400 (a wrong field,
named), 401 (no or unknown token, the same answer), 403 (no `events` right), 405 (not POST),
413 (body over 16 KiB), 415 (not `application/json`), 429 (over the limit). There is no CORS
header at all. `event_note` and `cct event_.event_note --token-file FILE ...` are clients of
this route: when the service does not answer within 0.3 s the event is written as a file into
`~/.local/state/clacoto/outbox/` (0700) and the service takes it when it is up; the event
keeps the time it happened and an id prevents loss or duplication; `api_outbox` drains the
folder at service start and on a short poll through the same store, deduping by id across
restarts and concurrent clients. The tool and hook statistics do not go through the API. Old
journal rows stay readable and look the same on the Events page. The outbox preserves
`subject` and `closes` with the other body fields.

## 5. Jobs

`POST /api/jobs` registers or updates a job by name for the token's owner. An update with the same
schedule keeps the time of the next run. `GET /api/jobs`
lists the owner's jobs. `DELETE /api/jobs/NAME` drops one. `POST /api/jobs/NAME/run` starts
one now. The body fields are `name`, `title`, `command` (a list of texts; the first is an
absolute path of an existing executable owned by you or root and not writable by anyone else (a group with the owner alone in it is fine);
no shell), `schedule` (`every 5 min`, `every 2 h`, `daily 05:00`; absent means only on request)
and `timeout` seconds (1-3600). The service schedules the jobs, runs at most two at once,
never runs one job twice at once, makes up a missed start after sleep once, kills the whole
process group at the timeout and runs at low priority. A due job with no free slot keeps its
due time and waits for the next poll, oldest due first, without being lost or counted as
missed. Jobs run only while their owner holds a token with the `jobs` right: dropping the token
stops them, and removing an add-on removes its jobs. The child starts in HOME and gets a clean environment without any token.

`job_store` is the only reader and writer of `~/.local/state/clacoto/jobs.json` (0600, folder
0700, side lock, atomic replace), keyed by owner and job name; `job_validate` checks the
definition, `job_schedule` parses the three forms and computes the next start, `job_scheduler`
owns the service clock and the one-run-per-job rule, `job_runner` executes the command with a
clean environment (PATH, HOME, LANG, LC_ALL, TZ; no token variable), lower priority and a
bounded output tail, `job_own_schedule` keeps the person's own schedule in
`job-schedules.json` beside the store (0600, side lock, atomic replace) and moves the job's
`next_due` with it, and `job_stats` builds the `meta.jobs` map keyed by `owner/name` with the
definition, `description`, `declared_schedule`, `own_schedule` (`''` when unset), the effective
`schedule`, `timeout`, the `command` list, `next_due`, the stored `running` flag, the last run's `last_start`,
`last_status`, `last_seconds`, `last_summary`, `failing` and the last 50 runs. The person's
schedule wins over the declared schedule and over `time_setting`; an empty person schedule
returns the job to its declared schedule. `job_record_descriptions()` answers the declared
descriptions as `{owner: {name: text}}` without sending them to the job store. `token_stats` builds the
`meta.tokens` list (name, rights, created, last_used; never a hash). The dashboard reads both
fresh through `clacoto_report_jobs()` and `clacoto_report_tokens()` without rebuilding the model.

The job failure, timeout and refused-registration events carry the subject
`job:<owner>/<name>` (built by `job_store_subject`). The open trouble, including a refused
registration, is remembered in `job-trouble.json` beside `jobs.json`, so it survives a service
restart. The first `ok` or `nothing` run after a failure or refused registration writes one
`info` event titled `job NAME works again` with `closes: true` and the same subject; nothing
is written when no trouble is open, and concurrent runs write one closing event.

The script's answer is the LAST non-empty line of its stdout: one JSON object `{"status": "ok" |
"nothing" | "failed", "summary": text up to 300, "events": [event objects up to 20]}`. Stderr
is read separately, never answers for stdout, and its last non-empty line joins the summary of
a failed run; a warning on stderr after a good answer does not break the run. A non-zero code,
no answer, non-JSON, an unknown status or the timeout is a failure; silence is never success. A failure sends one event, the same failure in a row does not repeat it, and
recovery sends `works again`. The last 50 runs per job keep start, seconds, status and
summary; the statistics model carries them in `meta.jobs`. An update may name only the
changed fields; the name cannot change. A status failed script answer sends only the failure
event; a good answer's events are sent with the token owner as source and capped at 20.

### 5.1 Jobs of an add-on

A package declares its jobs once in `job_/job.py`: `JOBS` is a list of `JobRecord` objects from
`clacoto.job_.job_record`, with `name`, `title`, `command` (a console script name of the runtime
environment, never a path), optional `args`, `schedule`, `timeout` and `description` (one or
two plain English sentences for the Planned page, validated and kept out of the job store). The package registers the
group `clacoto.jobs` in `pyproject.toml` with the spelling `<package>.job_.job:JOBS`.

```python
from clacoto.job_.job_record import JobRecord

JOBS = [
    JobRecord(name='nightly', title='Nightly check', command='nightly-check',
              args=('--all',), schedule='daily 05:00', timeout=600),
]
```

```toml
[project.entry-points."clacoto.jobs"]
addon = "addon.job_.job:JOBS"
```

After the switch, once the add-on tokens exist and the API of the new generation answers
`/health` (waited for at most 15 s), the release discovers those records from the new environment
and sends each one to `POST /api/jobs` with the owner's own token file
`~/.local/state/<add-on>/token`. The command sent is
`<runtime data dir>/venvs/current/bin/<script>` — `current` is not resolved, so the next release
keeps the same address. `POST /api/jobs` carries an optional boolean `declared` field in the job
body (default `false`); the release sets it to `true`, while a job registered by hand leaves it
`false` and is never removed by the release. The release then lists the owner's jobs and deletes
the `declared` ones the add-on no longer declares. A failure (no API answer, a missing token,
a refused job) never stops the release: it prints one line and writes one `bad` event naming the
add-on, the job and the reason. The statistics model's `meta.jobs` carries the same
`declared` boolean on every job.

## 6. How it works

The service listens on 127.0.0.1 only; the port comes from the `api.port` setting (default
8765). The `Host` header must be `127.0.0.1` or `localhost` with that port. Every route is
one row `{method, path, right, function}`; a row without a right stops the service at start.
`GET /health` is the unauthenticated health answer `{ok, service, version}` the service record
checks; when the outbox or job scheduler fails to start, its loop raises or a queued event cannot be
stored, it answers
`ok: false` naming the failed part, writes one stderr line and one `bad` event per start of
the trouble, and clears the part when its loop succeeds again. Body limit is 16 KiB and a slow
client has a read time limit. `api_routes` holds the
table and its validation, `api_handlers` holds the route functions, `api_server` owns the
listener, the token check and the limits, `service_.service` declares the record, and the job
routes (`api_handlers_jobs_create`, `api_handlers_jobs_list`, `api_handlers_jobs_drop`,
`api_handlers_jobs_run`) call the
scheduler in the same process.

## 7. Known problems

A refusal carries JSON `{"ok": false, "error": ...}` and names the bad field or the refused
right without revealing a token. A request outside `127.0.0.1`/`localhost` with the listening
port is refused. An event whose service is down waits in the outbox and is delivered once
when the service starts; the event time is the moment it happened, not the delivery time. A
job that prints far more than its answer is cut to a bounded tail, so its last line still
answers; a timeout kills the whole process group.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          899ab8b3
api_handlers  617652cb  unverified
api_outbox    ff778642  unverified
api_routes    76d67083  unverified
api_server    ba239a36  unverified
job           75451162  unverified
job_own_schedule 917cc9c5  unverified
job_record    1ee55c6f  unverified
job_runner    caed7927  unverified
job_schedule  0597ec96  unverified
job_scheduler c420726b  unverified
job_stats     235478f7  unverified
job_store     cb630e98  unverified
job_validate  934e2b36  unverified
service       1b219212  unverified
token         9801810d  unverified
token_filter  49be58a4  unverified
token_issue   9cd6a9ea  unverified
token_right   96715c9a  unverified
token_stats   0aabb37a  unverified
token_store   80305161  unverified
-->
