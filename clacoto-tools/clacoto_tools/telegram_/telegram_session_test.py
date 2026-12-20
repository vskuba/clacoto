"""Tests for `telegram_session`: session path, login callbacks and code waiting — offline.

Telethon is replaced at the `TelegramClient` entry point: we check what the
layer decides — suffix cleanup of the path, `api_id` coercion, passing code and
password as callbacks, and the code-waiting branches (file appeared / did not
appear / nothing to ask with).
"""
import asyncio
from pathlib import Path

import pytest

import clacoto_tools.telegram_.telegram_session as m


@pytest.fixture
def fake_telethon(monkeypatch):
    _Client.instances = []
    monkeypatch.setattr('telethon.TelegramClient', _Client)
    return _Client


# ————— path, keys and login callbacks —————

def test_session_path_arrives_without_suffix(fake_telethon, tmp_path):
    """`.session` on input is cut off: Telethon appends it itself, no double extension."""
    asyncio.run(m.telegram_session_start('+380670000000', 1, 'h', str(tmp_path / 'acct.session')))

    assert fake_telethon.instances[0].session == str(tmp_path / 'acct')


def test_session_path_without_suffix_untouched(fake_telethon):
    """A path without extension stays a path: `with_suffix('')` does not trim it."""
    asyncio.run(m.telegram_session_start('+380670000000', 1, 'h', 'secrets/acct'))

    assert fake_telethon.instances[0].session == 'secrets/acct'


def test_api_id_becomes_number(fake_telethon):
    """`api_id` as a string from the CLI reaches the client as a number."""
    asyncio.run(m.telegram_session_start('+380670000000', '777', 'h', 's'))

    assert fake_telethon.instances[0].api_id == 777


def test_code_and_password_travel_as_callbacks(fake_telethon):
    """Code and password are lazy callbacks: called, they return exactly what the caller gave."""
    asyncio.run(m.telegram_session_start('+380670000000', 1, 'hash', 's',
                                        code='99999', password='2fa'))
    client = fake_telethon.instances[0]

    assert client.started['phone'] == '+380670000000'
    assert client.started['code_callback']() == '99999'
    assert client.started['password']() == '2fa'
    assert client is fake_telethon.instances[0]        # the same client returned outside


def test_callback_without_code_raises_where_telethon_asks(fake_telethon):
    """Neither code nor file: `start()` pulls the callback and gets a clear RuntimeError, no hang."""
    asyncio.run(m.telegram_session_start('+380670000000', 1, 'h', 's'))

    with pytest.raises(RuntimeError, match='neither code nor code_file'):
        fake_telethon.instances[0].started['code_callback']()


def test_started_client_is_returned(fake_telethon):
    """Outside — the same instance whose `start` ran: further MTProto calls go on it."""
    client = asyncio.run(m.telegram_session_start('+380670000000', 1, 'h', 's'))

    assert client is fake_telethon.instances[0] and client.started is not None


def test_me_maps_account_fields_with_fallbacks():
    """Account summary: missing fields — empty strings, `bot` — bool, id as is."""
    class _Me:
        id = 5
        username = 'vas'
        first_name = 'Vasya'
        last_name = None
        phone = None

    class _Bare:                      # the object has neither username nor phone
        id = 6
        first_name = None
        last_name = None

    got = asyncio.run(m.telegram_session_me(_client_of(_Me())))
    assert got == {'id': 5, 'username': 'vas', 'first_name': 'Vasya',
                   'last_name': '', 'phone': '', 'bot': False}

    got = asyncio.run(m.telegram_session_me(_client_of(_Bare())))
    assert got['username'] == '' and got['phone'] == '' and got['bot'] is False

    class _Bot(_Me):
        bot = True

    assert asyncio.run(m.telegram_session_me(_client_of(_Bot())))['bot'] is True


# ————— waiting for the code —————

def test_ready_code_returned_without_any_waiting(monkeypatch):
    """Code given — nothing to wait for: neither sleep nor file."""
    def no_sleep(_):
        raise AssertionError('nowhere to sleep: code is ready')

    monkeypatch.setattr(m.time, 'sleep', no_sleep)

    assert m._telegram_session_code('12345', '', 600) == '12345'


def test_no_code_and_no_file_named_says_so():
    """Neither code nor file address — the layer is no fortune teller: RuntimeError with an explanation."""
    with pytest.raises(RuntimeError, match='neither code nor code_file'):
        m._telegram_session_code('', '', 600)


def test_code_read_from_file_and_stripped(tmp_path):
    """Code file lies there in advance — spaces and line breaks are trimmed."""
    path = tmp_path / 'code.txt'
    path.write_text(' 482913\n', encoding='utf-8')

    assert m._telegram_session_code('', str(path), 600) == '482913'


def test_code_appears_midwait(monkeypatch, tmp_path):
    """Owner put the code on the second check: the loop picked it up without waiting for the timeout."""
    path = tmp_path / 'code.txt'
    path.write_text('', encoding='utf-8')            # exists, but empty
    ticks = []

    def fake_sleep(step):
        ticks.append(step)
        if len(ticks) == 2:
            path.write_text('97531', encoding='utf-8')

    monkeypatch.setattr(m.time, 'sleep', fake_sleep)

    assert m._telegram_session_code('', str(path), 600) == '97531'
    assert ticks == [m._TELEGRAM_SESSION_CODE_POLL] * 2


def test_code_never_arrives_times_out_naming_file_and_seconds(monkeypatch, tmp_path):
    """File empty the whole queue — TimeoutError with path and duration, not an eternal loop."""
    path = tmp_path / 'code.txt'
    path.write_text('', encoding='utf-8')
    monkeypatch.setattr(m.time, 'sleep', lambda _: None)

    with pytest.raises(TimeoutError) as caught:
        m._telegram_session_code('', str(path), 6)

    assert str(path) in str(caught.value) and 'within 6 s' in str(caught.value)


def test_missing_file_is_not_a_code_source_yet(monkeypatch, tmp_path):
    """No file at all — that is not a code; until the timeout — the same TimeoutError."""
    monkeypatch.setattr(m.time, 'sleep', lambda _: None)

    with pytest.raises(TimeoutError):
        m._telegram_session_code('', str(tmp_path / 'ghost.txt'), 2)


class _Client:
    """Record of `TelegramClient` and `start()` arguments: the layer puts path and callbacks here."""

    instances = []

    def __init__(self, session, api_id, api_hash):
        self.session, self.api_id, self.api_hash = session, api_id, api_hash
        self.started = None
        _Client.instances.append(self)

    async def start(self, **kwargs):
        self.started = kwargs
        return True


# ————— who am I —————

def _client_of(me):
    class _Client:
        async def get_me(self):
            return me

    return _Client()
