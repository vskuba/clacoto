"""
Human-readable rendering of a Slack dump (channel/thread history in JSON) into compact report text.

Search: render a slack dump to compact text, channel history json too big for the tool output, readable report from a slack export
Documentation: slack_alerts

"list=2000+ messages do not fit into one tool_execute" and "tickets carry raw log dumps" — before
handing the conversation to a human or an LLM provider, the `conversations.history`/
`conversations.replies` JSON dump (raw api.slack.com/api/* responses, the same fields as in the
browser console) is cut into a compact digest: date-time in `YYYY-MM-DD HH:MM:SS UTC` format,
quotes prefixed with `> `, files/links on their own line, bots marked `(bot)`, long texts
truncated to `max_len` characters at most — secrets do not leak into the dump (cookie/token
values in the dump are masked by `data_/data_mask.py`).
"""
import datetime
import json

# ── constants ──

SLACK_RENDER_MAX_TEXT = 1500  # "2000+ messages do not fit into tool_execute": truncate the body
SLACK_RENDER_TS_FORMAT = '%Y-%m-%d %H:%M:%S UTC'  # "YYYY-MM-DD HH:MM:SS UTC format"
SLACK_RENDER_QUOTE = '> '  # "quote prefix"
SLACK_RENDER_BOT_TAG = ' (bot)'

# ── public API of the module ──


def slack_render_ts(ts: 'str | float') -> str:
    """Slack timestamp (fractional seconds since epoch) → 'YYYY-MM-DD HH:MM:SS UTC'.

    Search: slack fractioned timestamp to utc text, epoch seconds with milliseconds to a date, slack message time readable
    """
    try:
        seconds = float(ts)
    except (TypeError, ValueError):
        return str(ts)
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime(
        SLACK_RENDER_TS_FORMAT)


def slack_render_history(json_text: 'str | bytes', max_len: int = SLACK_RENDER_MAX_TEXT) -> tuple:
    """Parse the conversation JSON dump into compact text: `[time UTC] author: text`.

    Search: channel history json to compact lines, slack dump rendered with a length cap, thread messages as a readable digest

    "Human-readable rendering + quotes prefixed with `> `, time in `YYYY-MM-DD HH:MM:SS UTC`".
    A quote (message.ts -> another message's text) becomes a line with `> `, files —
    `file: <name>`, bots — the `(bot)` tag; `is_msg_merged`/`thread_ts` are marked.

    Args:
        json_text: the raw conversation JSON dump (`{"ok":true,"channel":"C0123456789","messages":[...]}`)
            or a bare list of messages.
        max_len: truncate a message body if it is longer than `max_len` characters
            ("…[trunc.]").

    Returns:
        (text, None) or (None, 'error text'); an empty list — ('', None).
    """
    messages, err = _slack_render_load(json_text)
    if messages is None:
        return None, err
    lines = []
    for msg in messages:
        if not isinstance(msg, dict):
            lines.append(f'(dump line without a JSON object: {str(msg)[:80]})')
            continue
        stamp = slack_render_ts(msg.get('ts'))
        who = _slack_render_author(msg)
        body = _slack_render_onespace(str(msg.get('text') or '').strip())
        tags = []
        if msg.get('bot_id') or msg.get('subtype') == 'bot_message' \
                or (isinstance(msg.get('icons'), dict) and msg['icons'].get('emoji')):
            tags.append(SLACK_RENDER_BOT_TAG)
        if msg.get('thread_ts') and msg.get('thread_ts') != msg.get('ts'):
            tags.append(f'(thread from {slack_render_ts(msg.get("thread_ts"))})')
        if msg.get('is_msg_merged'):
            tags.append('(merge: the merged text lives in the thread root)')
        head = f'[{stamp}] {who}{"".join(tags)}: '
        line = head + (body if len(body) <= max_len else body[:max_len] + '…[trunc.]')
        uniq = []
        for f in [x.get('name') or x.get('title') or 'attachment'
                  for x in msg.get('files') or [] if isinstance(x, dict)]:
            if f not in uniq:
                uniq.append(f)
        if uniq:
            line += ' file: ' + ', '.join(uniq)
        for att in msg.get('attachments') or []:
            if isinstance(att, dict):
                line += f' | attachment: ' + _slack_render_onespace(
                    str(att.get('title') or att.get('fallback') or att.get('text') or 'attach'))
        lines.append(line)
    return '\n'.join(lines), None


def slack_render_digest(json_text: 'str | bytes', max_len: int = SLACK_RENDER_MAX_TEXT) -> tuple:
    """Collapse the conversation JSON dump into a digest: author counts + quotes/files.

    Search: slack dump summary counts by sender, who said what how many times, condensed digest of a channel export

    "2000+ messages do not fit into tool_execute": instead of the full rendering — a per-author
    message counter, first/last timestamp, the quote tally (`SLACK_RENDER_QUOTE`) and files;
    long texts are truncated to `max_len`.

    Args:
        json_text: conversation JSON dump (see slack_render_history).
        max_len: body truncation for the digest quotes.

    Returns:
        (text, None) or (None, 'error text').
    """
    messages, err = _slack_render_load(json_text)
    if messages is None:
        return None, err
    by_author, first, last, quoted, files_n = {}, None, None, 0, 0
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        who = _slack_render_author(msg)
        by_author[who] = by_author.get(who, 0) + 1
        stamp = float(msg.get('ts') or 0)
        if stamp:
            first = stamp if first is None or stamp < first else first
            last = stamp if last is None or stamp > last else last
        if str(msg.get('text') or '').lstrip().startswith(SLACK_RENDER_QUOTE.strip()):
            quoted += 1
        files_n += len(msg.get('files') or [])
    lines = [f'messages: {len(messages)}']
    for who in sorted(by_author, key=by_author.get, reverse=True):
        lines.append(f'  {by_author[who]:>6}  {who}')
    if first is not None and last is not None:
        lines.append(f'span: {slack_render_ts(first)} .. {slack_render_ts(last)}')
    if quoted:
        lines.append(f'quotes ("{SLACK_RENDER_QUOTE.strip()}" at line start): {quoted}')
    if files_n:
        lines.append(f'files: {files_n}')
    return '\n'.join(lines), None


# ── implementation details ──


def _slack_render_load(json_text: 'str | bytes') -> tuple:
    """Parse the conversation dump: (message list, None) or (None, 'error text').

    The dump is a `conversations.history` object {ok, channel, messages:[...]} or a bare list
    of messages; parse errors — None in the first slot, the text in the second."""
    if not isinstance(json_text, (str, bytes)):
        return None, f'text must be str|bytes, got {type(json_text).__name__}'
    src = json_text.decode('utf-8', 'ignore') if isinstance(json_text, bytes) else json_text
    try:
        data = json.loads(src)
    except ValueError:
        return None, f'not JSON (first 60 characters: {src[:60]!r})'
    if isinstance(data, dict):
        for key in ('messages', 'events', 'threads'):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            return None, 'dump has no message lists (no messages/events/threads key)'
    if not isinstance(data, list):
        return None, 'the conversation dump is neither a message list nor an object with messages/events/threads'
    return data, None


def _slack_render_author(msg: dict) -> str:
    """Message author: real_name > display_name > user_profile>bot_id > user > id."""
    profile = msg.get('user_profile') if isinstance(msg.get('user_profile'), dict) else {}
    for key in ('real_name', 'display_name'):
        if profile.get(key):
            return str(profile[key])
    for key in ('username', 'name', 'user', 'user_team', 'bot_id', 'bot_profile'):
        if msg.get(key):
            return str(msg[key])
    return 'unknown author'


def _slack_render_onespace(text: str) -> str:
    """Collapse line breaks: one message — one dump line."""
    return ' '.join(text.split())


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('history', 'digest'), help='how to parse the dump')
    _P.add_argument('--path', default='-', help="dump file or '-' for stdin")
    _C = _P.parse_args()
    try:
        _src = sys.stdin.read() if _C.path == '-' else open(_C.path, 'r', encoding='utf-8').read()
    except OSError as err:
        print(f'error: dump {_C.path} cannot be read: {err}', file=sys.stderr)
        raise SystemExit(1) from None
    _fn = slack_render_history if _C.cmd == 'history' else slack_render_digest
    _text, _err = _fn(_src)
    if _text is None:
        print(f'error: {_err}', file=sys.stderr)
        raise SystemExit(1)
    print(_text)
    raise SystemExit(0)
