"""
Summary of a Slack alert channel: which alert, over what, when it first fired and how often it repeated.

Search: summary of a slack alert channel, which alert fired when and how often, firings and resolutions of alerts from chat
Documentation: slack_alerts

Born during a DLQ investigation (2026-11): the time a message landed in the DLQ was found
only from the first `FIRING` in the channel history, and everything after it — daily
Alertmanager repeats of the very same state. Reading this by eye in the channel is
impossible: one `[FIRING:2]` post carries two different alerts (two queues), and elastalert
puts the text not in `text` but in `attachments[].text`.

## What is here

* `slack_alerts_bot_token` — the bot token from an env file; once stale it refreshes via the
  refresh token (`oauth.v2.access`) and writes both new halves back into the file.
  ⚠ the refresh token is single-use: the response always carries a new one, and it is saved
  before the access token is ever used.
* `slack_alerts_history` — the channel's `conversations.history` page by page (`next_cursor`).
* `slack_alerts_events` — posts → events: a `[FIRING:N] Name` parses into N alerts along the
  `*Alert:*` blocks, the subject being the queue (`Queue: \\`x\\``) or the back-tick values of
  the block's first line. For other bots (elastalert) the name is the attachment title, the
  subject — the `\\`…\\`` values of the text's first line. Each event also carries `sender`
  (username or bot_profile.name, may be '') and `text` — up to three lines of the alert body
  with links collapsed into captions.
* `slack_alerts_summary` — grouping by (name, subject): first and last FIRING, repeat count,
  RESOLVED.
* `slack_alerts_event_lines` — events → feed lines: the event line and, unless `brief`, up to
  three indented lines with the sender and the alert body.

All times in the output are UTC; summary and feed lines print under the header
`UTC time` (`SLACK_ALERTS_UTC_HEADER`); the time values themselves are not shifted.

⚠ PII: elastalert alerts sometimes carry client emails and PANs in `data:` queries.
The summary takes only titles and back-tick values of the first line; the event feed adds
up to three body lines, each cut to ~160 characters — full message bodies never get out.

## Env file

    SLACK_BOT_TOKEN=xoxe.xoxb-…            # lives ~12 h (token rotation)
    SLACK_BOT_TOKEN_EXPIRES_AT=1794950000  # epoch end of life
    SLACK_REFRESH_TOKEN=xoxe-1-…           # single-use
    SLACK_CLIENT_ID=… / SLACK_CLIENT_SECRET=…
    SLACK_CHANNEL_ALERTS_CRITICAL=C0123456789

CLI:

    python -m slack_.slack_alerts --env-file /srv/www/<project>/.env.local \\
        --channel-var SLACK_CHANNEL_ALERTS_CRITICAL --days 14
    python -m slack_.slack_alerts --env-file … --channel C0123456789 --events   # event feed
    python -m slack_.slack_alerts --env-file … --events --brief                 # feed without alert bodies
"""
import argparse
import datetime
import pathlib
import re
import sys
import time

from clacoto_tools.slack_.slack_ import slack_api_call

SLACK_ALERTS_API_BASE = 'https://slack.com/api'  # bot token: slack.com/api, not api.slack.com
SLACK_ALERTS_PAGE = 200
SLACK_ALERTS_REFRESH_MARGIN = 300  # refresh 5 minutes before end of life
SLACK_ALERTS_TITLE_RE = re.compile(r'^\[(FIRING|RESOLVED)(?::\d+)?\]\s*(\S+)')
SLACK_ALERTS_BLOCK_RE = re.compile(r'\*Alert:\*')
SLACK_ALERTS_QUEUE_RE = re.compile(r'Queue:\s*`([^`]+)`')
SLACK_ALERTS_TICK_RE = re.compile(r'`([^`]+)`')
SLACK_ALERTS_LINK_RE = re.compile(r'<[^>|]*\|([^>]*)>|<([^>]*)>')
SLACK_ALERTS_SUBJECT_MAX = 80
SLACK_ALERTS_BODY_LINES = 3    # max alert-body lines in the event feed
SLACK_ALERTS_BODY_MAX = 160    # characters per body line (longer — "…")
SLACK_ALERTS_UTC_HEADER = 'UTC time'  # output header: times are not shifted, they are UTC


def slack_alerts_bot_token(env_file: str, now: float | None = None) -> str:
    """Live bot token from the env file; when stale — refresh and write back into the file.

    Search: live slack bot token from the env file, refresh a stale slack token, token for reading the alert channel

    Args:
        env_file: path to the env file with SLACK_* keys (see the module docstring).
        now: current epoch time (for tests); None — time.time().

    Returns:
        the access token.
    """
    env = _env_read(env_file)
    now = time.time() if now is None else now
    expires = int(env.get('SLACK_BOT_TOKEN_EXPIRES_AT') or 0)
    if env.get('SLACK_BOT_TOKEN') and now < expires - SLACK_ALERTS_REFRESH_MARGIN:
        return env['SLACK_BOT_TOKEN']
    got, err = slack_api_call('oauth.v2.access', params={
        'client_id': env.get('SLACK_CLIENT_ID', ''),
        'client_secret': env.get('SLACK_CLIENT_SECRET', ''),
        'grant_type': 'refresh_token',
        'refresh_token': env.get('SLACK_REFRESH_TOKEN', ''),
    }, base=SLACK_ALERTS_API_BASE)
    if err or not isinstance(got, dict) or not got.get('ok'):
        raise RuntimeError(f"bot token refresh failed: {err or (got or {}).get('error')}")
    _env_write(env_file, {
        'SLACK_BOT_TOKEN': got['access_token'],
        'SLACK_REFRESH_TOKEN': got['refresh_token'],
        'SLACK_BOT_TOKEN_EXPIRES_AT': str(int(now + int(got.get('expires_in') or 0))),
    })
    return got['access_token']


def slack_alerts_history(token: str, channel: str, oldest: float = 0, limit: int = 1000) -> list:
    """Channel messages (fresh on top) page by page, up to `limit` of them.

    Search: slack channel messages page by page, history of an alert channel, pull the alert feed up to a limit

    Args:
        token: bot token.
        channel: channel id (`C0123456789`).
        oldest: lower epoch bound; 0 — no bound.
        limit: maximum number of messages overall.
    """
    messages, cursor = [], ''
    while len(messages) < limit:
        params = {'channel': channel, 'limit': str(min(SLACK_ALERTS_PAGE, limit - len(messages)))}
        if oldest:
            params['oldest'] = f'{oldest:.6f}'
        if cursor:
            params['cursor'] = cursor
        got, err = slack_api_call('conversations.history', token, params, base=SLACK_ALERTS_API_BASE)
        if err or not isinstance(got, dict) or not got.get('ok'):
            raise RuntimeError(f"conversations.history: {err or (got or {}).get('error')}")
        messages.extend(got.get('messages') or [])
        cursor = (got.get('response_metadata') or {}).get('next_cursor') or ''
        if not cursor:
            break
    return messages


def slack_alerts_events(messages: list) -> list:
    """Channel posts → events [{'ts','state','name','subject','text','sender'}] in time order up.

    Search: channel posts to alert events, firings and resolved split by alert blocks, parse slack alert posts into events

    A `[FIRING:2] Name` with two `*Alert:*` blocks gives two events; state is FIRING/RESOLVED
    or '' (not Alertmanager). Only bot posts are taken: human replies and `channel_join`
    service messages are not alerts, and their text does not get out. Each event carries
    `sender` — the sender name (username or bot_profile.name, may be '') — and `text`: up to
    three lines of the alert body (description, Queue, Num messages), links collapsed into
    captions, lines cut to ~160 characters.
    """
    events = []
    for msg in messages:
        if not (msg.get('bot_id') or msg.get('subtype') == 'bot_message'):
            continue
        ts = float(msg.get('ts') or 0)
        sender = _slack_alerts_sender(msg)
        for att in _slack_alerts_attachments(msg):
            events.extend(_events_of(ts, att.get('title') or att.get('fallback') or '',
                                     att.get('text') or '', sender, att.get('fields') or []))
    return sorted(events, key=lambda e: e['ts'])


def slack_alerts_summary(events: list) -> list:
    """Events → [{'name','subject','first','last','fired','resolved','state'}], fresh on top.

    Search: alert summary per name and subject, first and last firing of each alert, what is firing in the channel
    """
    groups: dict = {}
    for ev in events:
        row = groups.setdefault((ev['name'], ev['subject']), {
            'name': ev['name'], 'subject': ev['subject'], 'first': ev['ts'], 'last': ev['ts'],
            'fired': 0, 'resolved': 0, 'state': ''})
        row['first'], row['last'] = min(row['first'], ev['ts']), max(row['last'], ev['ts'])
        if ev['state'] == 'RESOLVED':
            row['resolved'] += 1
        else:
            row['fired'] += 1
        row['state'] = ev['state']
    return sorted(groups.values(), key=lambda r: r['last'], reverse=True)


def slack_alerts_format_ts(ts: float) -> str:
    """epoch → 'MM-DD HH:MM' UTC.

    Search: epoch to readable utc time, message timestamp as day and hour, format a slack timestamp
    """
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%m-%d %H:%M')


def slack_alerts_event_lines(events: list, brief: bool = False) -> list:
    """Events → feed lines: per event one "time state name subject" line,
    and with `brief=False` also up to three indented lines with the sender and alert body.

    Search: alert events as feed lines, one line per firing with sender on demand, alert feed for the report

    Args:
        events: events from slack_alerts_events (in time order up).
        brief: True — the old one-line form without the alert body.
    """
    lines = []
    for ev in events:
        lines.append(f"{slack_alerts_format_ts(ev['ts'])}  {ev['state'] or '-':<8} "
                     f"{ev['name']:<50} {ev['subject']}")
        if brief:
            continue
        head = f"{ev['sender']}: " if ev.get('sender') else ''
        for text in (ev.get('text') or [])[:SLACK_ALERTS_BODY_LINES]:
            lines.append(f'    {head}{text}')
    return lines


def slack_alerts_main(argv=None) -> int:
    """The alert channel CLI: print the summary of firings or the event feed for an env file.

    Search: slack alerts cli, alert channel summary in the shell, alert events command line

    Args:
        argv: the arguments; empty — `sys.argv[1:]`, the usual `python -m` run.

    Returns:
        int: the exit code — 0 when the channel was read (an empty one printed in words
        too), 1 on a refusal (no channel id, a token or history error).
    """
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--env-file', required=True)
    ap.add_argument('--channel', default='', help='channel id')
    ap.add_argument('--channel-var', default='SLACK_CHANNEL_ALERTS_CRITICAL',
                    help='env-file key holding the channel id (if --channel is empty)')
    ap.add_argument('--days', type=float, default=14)
    ap.add_argument('--limit', type=int, default=1000)
    ap.add_argument('--events', action='store_true', help='event feed instead of the summary')
    ap.add_argument('--brief', action='store_true', help='feed one line per event, no alert body')
    args = ap.parse_args(argv)
    channel = args.channel or _env_read(args.env_file).get(args.channel_var, '')
    if not channel:
        print(f'no channel id: --channel or {args.channel_var} in {args.env_file}', file=sys.stderr)
        return 1
    try:
        token = slack_alerts_bot_token(args.env_file)
        messages = slack_alerts_history(token, channel, time.time() - args.days * 86400, args.limit)
    except RuntimeError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    events = slack_alerts_events(messages)
    if not events:  # emptiness is indistinguishable from breakage — name the silence in words
        print(f'no alerts for {args.days:g} d (channel {channel})')
        return 0
    print(SLACK_ALERTS_UTC_HEADER)  # the times below are UTC, no shift to the local zone
    if args.events:
        for line in slack_alerts_event_lines(events, brief=args.brief):
            print(line)
        return 0
    for row in slack_alerts_summary(events):
        print(f"{slack_alerts_format_ts(row['first'])} .. {slack_alerts_format_ts(row['last'])}  "
              f"fired={row['fired']:<3} resolved={row['resolved']:<3} {row['state'] or '-':<8} "
              f"{row['name']:<50} {row['subject']}")
    return 0


def _events_of(ts: float, title: str, text: str, sender: str = '', fields: list | None = None) -> list:
    """One attachment → events: `*Alert:*` blocks for Alertmanager, otherwise a single event.

    Each event carries `sender` and up to three `text` body lines (attachment fields and text
    lines, links collapsed into captions). The state is looked for both in the attachment
    title and in the first text line (posts without attachments, blocks only).
    """
    title = _plain(title).strip()
    head = SLACK_ALERTS_TITLE_RE.match(title)
    if not head and not title:
        first = _plain(text).strip().splitlines()
        head = SLACK_ALERTS_TITLE_RE.match(first[0]) if first else None
    if head:
        state, name = head.group(1), head.group(2)
        blocks = SLACK_ALERTS_BLOCK_RE.split(text)[1:] or [text]
        return [{'ts': ts, 'state': state, 'name': name, 'subject': _subject(b),
                 'text': _slack_alerts_body(b, fields), 'sender': sender} for b in blocks]
    first = _plain(text).strip().splitlines()[:1]
    name = title or (first[0][:SLACK_ALERTS_SUBJECT_MAX] if first else '?')
    return [{'ts': ts, 'state': '', 'name': name, 'subject': _subject(text if title else ''),
             'text': _slack_alerts_body(text, fields), 'sender': sender}]


def _slack_alerts_attachments(msg: dict) -> list:
    """Message attachments; without them the body is block sections or the bare text."""
    if msg.get('attachments'):
        return msg['attachments']
    blocks = _slack_alerts_blocks(msg.get('blocks'))
    if blocks:
        return blocks
    return [{'title': '', 'text': msg.get('text') or ''}]


def _slack_alerts_blocks(blocks: list) -> list:
    """blocks → a pseudo-attachment: the header block is the title, other sections joined by a line."""
    title, texts = '', []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        text = ((block.get('text') or {}).get('text') or '').strip()
        if not text:
            continue
        if block.get('type') == 'header' and not title:
            title = text
        else:
            texts.append(text)
    return [{'title': title, 'text': '\n'.join(texts)}] if title or texts else []


def _slack_alerts_sender(msg: dict) -> str:
    """Sender name of the post: username (Alertmanager, elastalert) or bot_profile.name."""
    if msg.get('username'):
        return str(msg['username'])
    profile = msg.get('bot_profile') if isinstance(msg.get('bot_profile'), dict) else {}
    return str(profile.get('name') or '')


def _slack_alerts_body(text: str, fields: list) -> list:
    """Alert body → up to three lines: attachment fields as "Title: value" and text
    lines; links collapsed into captions, duplicates removed, a line cut to ~160 characters."""
    lines = []
    for field in fields or []:
        if isinstance(field, dict) and (field.get('title') or field.get('value')):
            lines.append(f"{field.get('title') or ''}: {field.get('value') or ''}".strip(': '))
    lines.extend(line for line in _plain(text).splitlines() if line.strip())
    out, seen = [], set()
    for line in lines:
        line = ' '.join(line.split())
        if len(line) > SLACK_ALERTS_BODY_MAX:
            line = line[:SLACK_ALERTS_BODY_MAX - 1] + '…'
        if line and line not in seen:
            seen.add(line)
            out.append(line)
        if len(out) >= SLACK_ALERTS_BODY_LINES:
            break
    return out


def _subject(block: str) -> str:
    """Alert subject: the queue, otherwise the `…` values of the first non-empty line."""
    queue = SLACK_ALERTS_QUEUE_RE.search(block)
    if queue:
        return queue.group(1)
    lines = [line for line in _plain(block).splitlines() if line.strip()]
    ticks = SLACK_ALERTS_TICK_RE.findall(lines[0]) if lines else []
    return ' '.join(ticks)[:SLACK_ALERTS_SUBJECT_MAX]


def _plain(text: str) -> str:
    """Slack link markup `<url|text>` → text, `<url>` → url."""
    return SLACK_ALERTS_LINK_RE.sub(lambda m: m.group(1) or m.group(2) or '', text or '')


def _env_read(env_file: str) -> dict:
    """KEY=VALUE lines of the env file as a dict (comments and blank lines skipped)."""
    out = {}
    for line in pathlib.Path(env_file).read_text().splitlines():
        m = re.match(r'^([A-Z_][A-Z0-9_]*)=(.*)$', line.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _env_write(env_file: str, values: dict) -> None:
    """Replace key values in the env file in place; append missing ones at the end."""
    path = pathlib.Path(env_file)
    text = path.read_text()
    for key, value in values.items():
        text, n = re.subn(rf'^{key}=.*$', lambda _m: f'{key}={value}', text, count=1, flags=re.M)
        if not n:
            text = text.rstrip('\n') + f'\n{key}={value}\n'
    path.write_text(text)


if __name__ == '__main__':
    raise SystemExit(slack_alerts_main(sys.argv[1:]))
