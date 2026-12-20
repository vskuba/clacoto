"""Tests for slack_render: parsing a conversation JSON dump into a digest and into text (no network).

We touch no Slack — the input is the same `conversations.history` JSON dumps the module is
meant to parse; what gets checked is the line format, authorship, quotes, truncation and
the error paths.
"""
import json

import pytest

from clacoto_tools.slack_.slack_render import (
    _slack_render_author,
    _slack_render_load,
    slack_render_digest,
    slack_render_history,
    slack_render_ts,
)

MSG_1 = {'ts': '1700000000.000200', 'user': 'U1', 'user_profile': {'real_name': 'Ann Potts'},
         'text': 'hello\n   world'}
MSG_2 = {'ts': '1699999900', 'user': 'U2', 'username': 'bob', 'text': '> quote anna',
         'files': [{'name': 'log.txt'}]}


# ————— timestamp —————

def test_render_ts_formats_as_utc_wall_clock():
    """Fractional epoch seconds → "YYYY-MM-DD HH:MM:SS UTC"."""
    assert slack_render_ts('1795013580.000200') == '2026-11-18 14:53:00 UTC'
    assert slack_render_ts(1700000000) == '2023-11-14 22:13:20 UTC'


def test_render_ts_non_numeric_passes_through():
    """A non-number does not crash the parse: in as it came, out as it goes."""
    assert slack_render_ts('abc') == 'abc'
    assert slack_render_ts(None) == 'None'


# ————— dump parsing —————

def test_load_accepts_dict_with_messages_events_or_threads():
    """The three wrapper keys are equal; messages has priority."""
    for key in ('messages', 'events', 'threads'):
        messages, err = _slack_render_load(json.dumps({'ok': True, key: [MSG_1]}))
        assert (messages, err) == ([MSG_1], None), key
    messages, _ = _slack_render_load(json.dumps({'messages': [MSG_1], 'events': [MSG_2]}))
    assert messages == [MSG_1]


def test_load_accepts_bare_list_and_bytes():
    messages, err = _slack_render_load(json.dumps([MSG_1]).encode('utf-8'))
    assert (messages, err) == ([MSG_1], None)


def test_load_rejects_non_json_and_wrong_shapes():
    text, err = _slack_render_load('not json arrived')
    assert text is None and 'not JSON' in err
    assert 'no message lists' in _slack_render_load('{"ok": true}')[1]
    assert 'neither a message list' in _slack_render_load('5')[1]
    assert 'str|bytes' in _slack_render_load({'messages': []})[1]


# ————— author —————

def test_author_prefers_profile_names_then_logins():
    """real_name > display_name (in user_profile) > username…; with nothing — "unknown author"."""
    assert _slack_render_author(MSG_1) == 'Ann Potts'
    assert _slack_render_author({'user_profile': {'display_name': 'Ann'}, 'username': 'ann'}) == 'Ann'
    assert _slack_render_author(MSG_2) == 'bob'
    assert _slack_render_author({'bot_id': 'B1'}) == 'B1'
    assert _slack_render_author({}) == 'unknown author'


# ————— history —————

def test_history_line_one_per_message_collapsed_text():
    """One message — one line: `[time UTC] author: text`, line breaks collapsed."""
    text, err = slack_render_history(json.dumps({'ok': True, 'messages': [MSG_1, MSG_2]}))
    assert err is None
    assert text.splitlines() == [
        '[2023-11-14 22:13:20 UTC] Ann Potts: hello world',
        '[2023-11-14 22:11:40 UTC] bob: > quote anna file: log.txt',
    ]


def test_history_empty_dump_is_empty_text_not_error():
    assert slack_render_history('[]') == ('', None)
    assert slack_render_history('{"ok": true, "messages": []}') == ('', None)


def test_history_error_propagates_from_loader():
    text, err = slack_render_history('not json')
    assert text is None and 'not JSON' in err


def test_history_non_dict_rows_marked_not_crashed():
    """Bare strings/numbers in the list — a marker line, the parse carries on."""
    text, err = slack_render_history('[1, "message text", {"ts": "1700000000", "user": "U", "text": "ok"}]')
    assert err is None
    lines = text.splitlines()
    assert lines[0] == '(dump line without a JSON object: 1)'
    assert lines[1] == '(dump line without a JSON object: message text)'
    assert lines[2].endswith('] U: ok')


def test_history_tags_bots_threads_and_merges():
    """(bot) — by bot_id/subtype/icon; a thread — only when thread_ts != ts; a merge — by flag."""
    bot = {'ts': '1700000000', 'bot_id': 'B1', 'text': 'report'}
    bot_icon = {'ts': '1700000000', 'text': 'ping', 'icons': {'emoji': ':bell:'}}
    thread = {'ts': '1700000300', 'user': 'U1', 'thread_ts': '1700000000', 'text': 'in thread'}
    root = {'ts': '1700000000', 'user': 'U1', 'thread_ts': '1700000000',
            'is_msg_merged': True, 'text': 'root'}
    human = {'ts': '1700000000', 'user': 'U1', 'text': 'plain'}
    text, _ = slack_render_history(json.dumps([bot, bot_icon, thread, root, human]))
    lines = text.splitlines()
    assert lines[0].startswith('[2023-11-14 22:13:20 UTC] B1 (bot): ')
    assert '(bot)' in lines[1]
    assert 'U1(thread from 2023-11-14 22:13:20 UTC):' in lines[2]
    assert '(thread from' not in lines[3] and '(merge' in lines[3]
    assert '(bot)' not in lines[4] and '(thread' not in lines[4]


def test_history_truncates_body_not_the_head():
    """A body longer than max_len — "…[trunc.]" on the body, the `[time] author:` head intact."""
    body = 'x' * 20
    dump = json.dumps({'messages': [{'ts': '1700000000', 'user': 'U', 'text': body}]})
    line, _ = slack_render_history(dump, max_len=9)
    assert line == '[2023-11-14 22:13:20 UTC] U: ' + 'x' * 9 + '…[trunc.]'
    assert 'trunc.' not in slack_render_history(dump, max_len=20)[0]


def test_history_files_dedup_and_fallback_names():
    """name > title > "attachment"; duplicates of one name — once."""
    msg = {'ts': '1700000000', 'user': 'U', 'text': 'files',
           'files': [{'name': 'a.png'}, {'name': 'a.png'}, {'title': 'b.txt'}, {}]}
    line, _ = slack_render_history(json.dumps([msg]))
    assert line.endswith('file: a.png, b.txt, attachment')


def test_history_attachments_appended_with_fallback_chain():
    """title > fallback > text > "attach" — every attachment gets its own marker."""
    msg = {'ts': '1700000000', 'user': 'U', 'text': 'alert',
           'attachments': [{'text': 'attachment text'}, {'title': 'title'}, {}]}
    line, _ = slack_render_history(json.dumps([msg]))
    assert line.endswith('| attachment: attachment text | attachment: title | attachment: attach')


# ————— digest —————

def test_digest_counts_authors_and_spans_period():
    """Per-author counts (descending), span — min..max over ts, quotes and files counted."""
    messages = [MSG_1,
                {'ts': '1700000300', 'user': 'U1', 'user_profile': {'real_name': 'Ann Potts'},
                 'text': 'more'},
                MSG_2]
    text, err = slack_render_digest(json.dumps({'ok': True, 'messages': messages}))
    assert err is None
    assert text.splitlines() == [
        'messages: 3',
        '       2  Ann Potts',
        '       1  bob',
        'span: 2023-11-14 22:11:40 UTC .. 2023-11-14 22:18:20 UTC',
        'quotes (">" at line start): 1',
        'files: 1',
    ]


def test_digest_counts_junk_rows_but_skips_them_from_stats():
    """A junk row — into "messages", but not into authors and not into the span."""
    text, _ = slack_render_digest('[%s, 42]' % json.dumps(MSG_1))
    assert text.splitlines()[0] == 'messages: 2'
    assert 'unknown author' not in text
    assert 'span:' in text


def test_digest_without_timestamps_omits_period_line():
    text, _ = slack_render_digest(json.dumps([{'user': 'U', 'text': 'no time'}]))
    assert 'span:' not in text and 'messages: 1' in text


@pytest.mark.parametrize('bad', ['not json', {'key': 'no lists'}])
def test_digest_error_paths_match_history(bad):
    """The same failures for history and digest — one error for both."""
    text, err = slack_render_digest(bad)
    assert text is None
    assert err == slack_render_history(bad)[1]
