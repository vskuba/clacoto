# slack_alerts — summarize an alert channel and render a Slack dump

> A channel full of FIRING and RESOLVED posts hides when an alert first fired and how often it repeated. `slack_alerts` groups the events; `slack_render` turns a raw history JSON into compact text.

Search: summarize slack alert channel, which alert fired when and how often, render slack dump to compact text, slack channel history digest

## 1. Purpose

`slack_alerts` reads an alert channel and summarizes it. `slack_alerts_bot_token(env_file)` loads a bot token and refreshes it when stale; `slack_alerts_history(token, channel, oldest, limit)` pages the history; `slack_alerts_events(messages)` parses posts into events; `slack_alerts_summary(events)` groups by alert name and subject; `slack_alerts_event_lines(events, brief)` formats a feed. The CLI `slack_alerts` prints the summary or the feed. `slack_render` has `slack_render_history` and `slack_render_digest` for a raw conversation JSON, with a `history`/`digest` CLI.

Use it after an incident to find the first firing and the repeat count, or before handing a large dump to a person or a model.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_alerts --env-file .env \
  --channel C1234567890 --days 14
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_alerts --env-file .env \
  --channel-var SLACK_CHANNEL_ALERTS_CRITICAL --events --brief --limit 500
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_render history --path /tmp/history.json
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.slack_.slack_render digest --path /tmp/history.json
```

`--channel` is the channel id; `--channel-var` names the env key to use when `--channel` is empty; `--days` and `--limit` bound the history; `--events` prints the feed and `--brief` one line per event. `slack_render` takes a JSON dump path or `-` for stdin.

## 3. How it works

The bot token comes from an env file. When it is stale, `slack_alerts_bot_token` refreshes it with the refresh token via `oauth.v2.access` and writes both new halves back; the refresh token is single-use, so the new one is saved before the access token is used. `slack_alerts_history` calls `conversations.history` page by page. `slack_alerts_events` parses `[FIRING:N] Name` and splits the `*Alert:*` blocks into events (one per block; the N is not read separately); a subject is the queue in a back-tick value or the first line's back-tick values. For elastalert, the name is the attachment title and the subject comes from the text. The summary groups by name and subject with first and last firing, repeat count and RESOLVED state.

All times are UTC and printed under the `UTC time` header without shifting. PII is limited: the summary takes titles, the first text line when there is no title (cut to 80 characters) and back-tick values only; the event feed adds up to three body lines, each cut to about 160 characters. `slack_render_history` converts a conversation dump into `[time UTC] author: text` lines with quotes, files, bot marks and truncation; `slack_render_digest` gives per-author counts, first/last time and quote/file totals.

## 4. Known problems

- **The refresh token is single-use.** A failed save after a refresh loses the new token; the module writes it before use.
- **A missing channel id is a refusal.** Provide `--channel` or a `--channel-var` key in the env file.
- **The alert parsers are heuristics.** A changed Alertmanager or elastalert format can yield no events; check the raw messages.
- **The time is UTC, not local.** The header says so; do not shift the values twice.
- **The feed truncates PII, not the raw JSON.** A raw dump can contain emails and PANs; render it before sharing.
- **A refresh error can hide the token.** Read stderr; an expired token is not an empty channel.
- **`slack_render` expects Slack's JSON.** A bare list of messages also works; an unrelated JSON is an error.
- **The alert history may be empty.** The CLI says so in words; that is not a breakage.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          309e77f0
slack_alerts  3f7a1998
slack_render  6c7b088a
-->
