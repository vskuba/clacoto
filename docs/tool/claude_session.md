# Claude session — find a transcript and match a subscription account

> `claude_session_transcript` finds a Claude Code session's `.jsonl` transcript and the project
> folder it ran in; `claude_subscription` compares two weekly-reset stamps to decide whether two
> rate-limit snapshots belong to the same Anthropic account.

Search: where is the session transcript, the transcript of a Claude session, the project folder of a session, same subscription account sign, weekly reset drift comparison

## 1. What it is for

Use the transcript helpers when a session process is gone and you still need its conversation file
or the directory it worked in. Use the subscription helper when reading rate-limit snapshots from
disk: a stale snapshot may belong to a former account and must not be attributed to the current one.

The order is: find the path (`cwd` first if known), read the project folder, then read the file.

## 2. Commands

There is no CLI; both modules are library functions.

```python
from clacoto.claude_.session.claude_session_transcript import (
    claude_session_transcript_path,
    claude_session_transcript_cwd,
    claude_session_transcript_index,
    claude_session_transcript_pass,
)
from clacoto.claude_.session.claude_subscription import claude_subscription_same
```

- `claude_session_transcript_path(session_id, cwd='')` returns the `.jsonl` path, or `''`.
  Passing `cwd` checks the slug folder first and avoids a scan when that file exists; a miss
  still falls back to the index or scan.
- `claude_session_transcript_cwd(session_id)` returns the project folder, or `''` when the slug
  does not match a known folder.
- `claude_session_transcript_index()` returns `{session_id: path}` for the whole projects tree.
- `claude_session_transcript_pass()` is a context manager that shares one index across many
  lookups in a pass.
- `claude_subscription_same(left, right, drift)` takes two `seven_day.resets_at` values (epoch
  seconds, number or numeric string) and a drift tolerance in seconds; it returns a bool.

## 3. How it works

Transcripts live under `~/.claude/projects/<slug>/<sessionId>.jsonl`; the slug replaces every
character outside Latin letters and digits with `-`. `CLAUDE_SESSION_TRANSCRIPT_HOMES` is a
comma-separated list of folder globs used to expand a slug back to a real directory
(`~/projects/*,/srv/www/*,~/*` by default). A process without the variable, such as a system
service, takes it (`claude_session_transcript_homes`) from `env` in `~/.claude/settings.json`, so it sees the same projects as a session. `claude_session_transcript_index` scans folders in
sorted order, so a session id found in several folders keeps the first file in folder-name order
inside a pass; outside a pass the fallback glob has no such order.

`claude_subscription_same` treats two stamps as one account when both are non-zero and differ by
less than `drift` seconds. Empty, zero, or non-numeric values match nothing: they mean "unknown",
not "a reset at the epoch". The caller chooses the tolerance; the module has no constant of its
own.

## 4. Worked example

```python
from clacoto.claude_.session.claude_session_transcript import (
    claude_session_transcript_cwd,
    claude_session_transcript_path,
    claude_session_transcript_pass,
)

path = claude_session_transcript_path('session-id-here', cwd='/srv/app')
if not path:
    with claude_session_transcript_pass():
        path = claude_session_transcript_path('session-id-here')
print(path, claude_session_transcript_cwd('session-id-here'))

from clacoto.claude_.session.claude_subscription import claude_subscription_same

same = claude_subscription_same('1760000000', '1760003600', drift=12 * 3600)
```

The second call shares one index, which matters when a table resolves many sessions.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `path` is empty | The session id is wrong, the transcript tree is absent, or the file is not `.jsonl`. |
| The cwd is empty but the transcript exists | The slug did not match a real folder under `CLAUDE_SESSION_TRANSCRIPT_HOMES`; add the root to that variable. |
| A cwd guess is wrong | A missed guess already falls back to the index or scan, so omitting `cwd` is not required; an empty result means the session id or tree is wrong. |
| Two different accounts look the same | `drift` is too large; use hours, not days, and never zero values. |
| Zero stamps match | They do not: both must be non-zero. A zero means the account is unknown. |
| The environment variable change is ignored | `CLAUDE_SESSION_TRANSCRIPT_HOMES` is read at import time; set it before the process starts. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          74b6b24b
claude_session_transcript 07c53f64
claude_subscription 1cb7434d
-->
