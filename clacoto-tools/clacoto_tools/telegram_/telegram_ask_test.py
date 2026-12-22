"""Tests for `telegram_ask`: exchanging messages with a bot — offline, fake client and clock.

Telethon is not started, there are no live waits: the module's `asyncio` is
replaced so that `sleep` advances virtual seconds — a 40-second `wait` and the
`idle` breather are verified instantly. We check the layer's decisions: where to
count new messages from, when the bot has "gone silent", what to write to files
and to the summary.
"""
import asyncio
import json

import clacoto_tools.telegram_.telegram_ask as m
import clacoto_tools.telegram_.telegram_session as session_mod


# ————— the "count from here" mark —————

def test_start_returns_last_message_id(monkeypatch):
    """The mark is the id of the chat's last message; one pass for it, limit=1."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900, 914])

    assert asyncio.run(m.telegram_ask_start(client, 'botX')) == 914
    assert client.limits == [1]


def test_start_on_empty_chat_is_zero(monkeypatch):
    """Empty chat — mark 0: counting will start from our own sent message."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())

    assert asyncio.run(m.telegram_ask_start(_Client(), 'botX')) == 0


# ————— sending and waiting for the reply —————

def test_send_collects_new_reply_exactly_once(monkeypatch):
    """Reply after sending — one row despite repeated polls; our own message not counted."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1})

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', wait=20, idle=4))

    assert res['ok'] is True and res['error'] == ''
    assert res['replies'] == [{'id': 1002, 'date': '2026-01-01 10:00:00', 'text': 'bot reply'}]
    # our own message (id 901) is the lower poll bound, not a bot reply
    assert client.since_seen[0] == 901


def test_send_gathers_whole_card_and_keeps_order(monkeypatch):
    """A card of several messages arrives in bursts: all replies, by id, empty text stays alive."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1, 1003: 3})
    client.msgs[1003].text = None

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', wait=20, idle=4))

    assert [r['id'] for r in res['replies']] == [1002, 1003]
    assert res['replies'][1]['text'] == ''


def test_send_silence_is_answered_no_error_row(monkeypatch):
    """Silence for `wait` — `ok=False`, "no reply", exactly `wait/2` polls: no faster, no longer."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900])

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', wait=6, idle=4))

    assert res == {'ok': False, 'replies': [], 'error': 'no reply'}
    assert client.polls == 3


def test_send_idle_waits_for_the_next_piece(monkeypatch):
    """Silence of `idle` after the last reply closes the exchange: no extra waiting up to `wait`."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1})

    asyncio.run(m.telegram_ask_send(client, 'botX', 'query', wait=40, idle=4))

    # reply on poll 1 (t=2), silence until t=6 — exit before the 40 s deadline
    assert client.polls == 3


def test_send_skips_answers_older_than_mark(monkeypatch):
    """`mark` is the watermark of the previous exchange: replies before it are not this reply."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1, 1003: 1})

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', mark=1002,
                                          wait=10, idle=4))

    assert [r['id'] for r in res['replies']] == [1003]


def test_send_mark_ahead_of_the_chat_is_silence(monkeypatch):
    """Mark ahead of all messages — nothing new by definition: silence, not an error."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1})

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', mark=99999,
                                          wait=4, idle=4))

    assert res['ok'] is False and res['error'] == 'no reply'


def test_send_cap_stops_at_newest_messages(monkeypatch):
    """`cap` is the ceiling per exchange: we do not go beyond the newest batch."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1, 1003: 1})

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', wait=4, idle=4, cap=1))

    assert [r['id'] for r in res['replies']] == [1003]
    assert client.limits[0] == 1


def test_send_cap_bounds_total_across_polls(monkeypatch):
    """`cap` bounds the whole exchange, not one poll: a later batch cannot grow past it."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    client = _Client(older=[900], bot={1002: 1, 1003: 2})

    res = asyncio.run(m.telegram_ask_send(client, 'botX', 'query', wait=10, idle=4, cap=1))

    assert [r['id'] for r in res['replies']] == [1002]


# ————— the `_run` pass —————

def test_run_writes_files_counts_silence_and_closes(monkeypatch, tmp_path):
    """CLI pass: one json per query with a sanitized name, silent counter, client closed."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    monkeypatch.setattr(m, 'config_get', lambda key, *a: '1')
    client = _Client(answers={'ping?': 1})
    monkeypatch.setattr(session_mod, 'telegram_session_start',
                        _fake(lambda *a, **kw: client))

    summary = asyncio.run(m._run('botX', ['ping?', 'quiet!'], str(tmp_path), pause=0))

    assert summary == {'asked': 2, 'silent': 1}
    assert client.disconnected is True
    saved = json.loads((tmp_path / 'ping_.json').read_text(encoding='utf-8'))
    assert saved['query'] == 'ping?' and saved['ok'] is True and len(saved['replies']) == 1
    assert json.loads((tmp_path / 'quiet_.json').read_text(encoding='utf-8'))['ok'] is False


def test_run_truncates_file_name_to_sixty(monkeypatch, tmp_path):
    """File name is 60 characters max: a brick-long query won't exceed hostile FS limits."""
    monkeypatch.setattr(m, 'asyncio', _FakeAsyncio())
    monkeypatch.setattr(m, 'config_get', lambda key, *a: '1')
    long_query = 'q' * 70
    client = _Client(answers={long_query: 0})
    monkeypatch.setattr(session_mod, 'telegram_session_start',
                        _fake(lambda *a, **kw: client))

    asyncio.run(m._run('botX', [long_query], str(tmp_path), pause=0))

    assert (tmp_path / ('q' * 60 + '.json')).is_file()


class _FakeAsyncio:
    """The module's `asyncio`: sleep advances time, `time()` is the same counter."""

    def __init__(self):
        self.now = 0.0

    def get_running_loop(self):
        return self

    def time(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds


class _Msg:
    def __init__(self, id, text='bot reply', date='2026-01-01 10:00:00'):
        self.id, self.text, self.date = id, text, date


class _Client:
    """Fake Telethon client.

    `older` — what was in the chat before the query; `bot` — replies: id → from
    which poll they are visible; `answers` — for `_run`: query text → how many
    replies the bot will give.
    """

    def __init__(self, older=(), bot=None, answers=None):
        self.msgs = {i: _Msg(i, 'before query') for i in older}
        self.bot = dict(bot or {})
        for i in self.bot:
            self.msgs[i] = _Msg(i)
        self.answers = answers or {}
        self._last = max(older, default=0)   # ids of real messages; bot replies come after them
        self.polls = 0
        self.since_seen = []
        self.limits = []
        self.sent = None
        self.disconnected = False

    async def get_entity(self, bot):
        return 'chat:' + bot

    async def send_message(self, chat, text):
        self._last += 1
        self.sent = _Msg(self._last, text)
        self.msgs[self.sent.id] = self.sent
        for _ in range(self.answers.get(text, 0)):
            self._last += 1
            self.msgs[self._last] = _Msg(self._last)
            self.bot[self._last] = self.polls + 1
        return self.sent

    def iter_messages(self, chat, limit=None, min_id=0, ids=None):
        if ids is None:
            self.polls += 1                # count passes: the second pass for text is not a new poll
            live = [msg for i, msg in self.msgs.items()
                    if i not in self.bot or self.polls >= self.bot[i]]
            self.since_seen.append(min_id)
            self.limits.append(limit)
            picked = sorted((msg for msg in live if msg.id > min_id),
                            key=lambda msg: msg.id, reverse=True)[:limit]
        else:
            picked = [self.msgs[i] for i in sorted(ids)]

        async def _gen():
            for msg in picked:
                yield msg

        return _gen()

    async def disconnect(self):
        self.disconnected = True


# ————— fakes —————

def _fake(fn):
    """A synchronous function as a coroutine: stub for `telegram_session_start`."""
    async def coro(*args, **kwargs):
        return fn(*args, **kwargs)

    return coro
