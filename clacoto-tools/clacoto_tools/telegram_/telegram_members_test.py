"""Tests for `telegram_members`: number normalization, duplicates, failed channel — offline, fake client.

Telethon is not started: `get_entity` and `iter_participants` are fakes, while
`phone_parse` is real: we check the layer's decision, not the library — what
lands in the database rows, what in `failed` and what does not land at all.
"""
import asyncio

import clacoto_tools.telegram_.telegram_members as m


class ChatAdminRequiredError(Exception):
    """Same name signature as Telethon's: the class name lands in `failed`."""


# ————— what lands in the rows —————

def test_visible_phone_is_normalized_with_operator():
    """Local `067…` — into international `+380…` with operator; last name intact, no patronymic."""
    result, _ = _rows(['@alpha'], {'@alpha': [
        _User(1, '0671234567', 'Maria', 'Shevchenko')]})

    assert result['rows'] == [{'phone': '+380671234567', 'first_name': 'Maria',
                               'last_name': 'Shevchenko', 'middle_name': '',
                               'operator_code': '067', 'username': '', 'channel': 'alpha'}]
    assert result['failed'] == []


def test_phoneless_and_self_subscribers_never_reach_rows():
    """Without a number and the account itself — skipped: a phone database, not a list of everyone."""
    result, _ = _rows(['@alpha'], {'@alpha': [
        _User(1, None), _User(2, '+380501112233', is_self=True),
        _User(3, '+380501112244', 'Peter')]})

    assert [r['phone'] for r in result['rows']] == ['+380501112244']


def test_unparseable_phone_skips_silently_without_failed():
    """A garbage number is not a broken channel: the subscriber misses the rows, `failed` is empty."""
    result, _ = _rows(['@alpha'], {'@alpha': [_User(1, 'not-a-number')]})

    assert result == {'rows': [], 'failed': []}


def test_duplicate_phone_across_channels_keeps_first_meeting():
    """Same number in another format and channel — first meeting, the duplicate is not a row."""
    result, _ = _rows(['@alpha', '@beta'], {
        '@alpha': [_User(1, '+380671234567', 'First')],
        '@beta': [_User(2, '0671234567', 'Second')]})

    assert len(result['rows']) == 1
    assert result['rows'][0]['first_name'] == 'First' and result['rows'][0]['channel'] == 'alpha'


def test_non_ukrainian_phone_keeps_number_without_operator():
    """Non-Ukrainian number — its own normalization, `operator_code` empty: country code is not operator."""
    result, _ = _rows(['@alpha'], {'@alpha': [_User(1, '+14155552671', 'Don')]})

    assert result['rows'][0]['phone'] == '+14155552671'
    assert result['rows'][0]['operator_code'] == ''


def test_limit_reaches_iter_participants_as_none_or_number():
    """`limit=0` — "as many as it gives" (None), `limit=3` — exactly 3: Telethon expects precisely this."""
    _, client = _rows(['@a', '@b'], {}, limit=0)
    assert client.limits == [None, None]

    _, client = _rows(['@a'], {}, limit=3)
    assert client.limits == [3]


# ————— how a channel is named —————

def test_channel_names_come_from_link_or_tag_or_entity():
    """`@name`, `t.me/name/` and a link — to one name; an entity from dialogs — by its own `title`."""
    entity = _Chat('My group')
    result, _ = _rows(['@chan', 'https://t.me/chan/', 't.me/chan', entity],
                      {'@chan': [_User(1, '0671110000')],
                       'https://t.me/chan/': [_User(2, '0671110001')],
                       't.me/chan': [_User(3, '0671110002')],
                       entity: [_User(4, '0671110003')]})

    assert [r['channel'] for r in result['rows']] == \
        ['chan', 'chan', 'chan', 'My group']


def test_original_channel_string_goes_to_get_entity():
    """Name cleanup is for the report; Telegram searches the original string: that is what goes to the API."""
    _, client = _rows(['t.me/chan'], {})

    assert client.queries == ['t.me/chan']


# ————— a channel that did not open —————

def test_denied_channel_lands_in_failed_others_keep_going():
    """Someone else's channel without admin rights — a row in `failed`, the other channels collected."""
    result, _ = _rows(['@broken', '@alpha'],
                      {'@alpha': [_User(1, '0671234567')]}, errors={'@broken'})

    assert result['rows'][0]['channel'] == 'alpha'
    [fail] = result['failed']
    assert fail['channel'] == 'broken'
    assert fail['err'].startswith('ChatAdminRequiredError:')


def test_row_order_follows_channels_then_users():
    """Row order — channels in order, within a channel subscribers in delivery order."""
    result, _ = _rows(['@beta', '@alpha'], {
        '@beta': [_User(1, '0670000001'), _User(2, '0670000002')],
        '@alpha': [_User(3, '0670000003')]})

    assert [r['phone'] for r in result['rows']] == \
        ['+380670000001', '+380670000002', '+380670000003']


class _User:
    def __init__(self, id, phone=None, first_name='Ivan', last_name='', username=None,
                 is_self=False):
        self.id, self.phone = id, phone
        self.first_name, self.last_name, self.username = first_name, last_name, username
        if is_self:
            setattr(self, 'self', True)      # in Telethon the attribute is named `self`


class _Chat:
    """Entity from `get_dialogs`: the channel name is taken from it itself."""

    def __init__(self, title):
        self.title = title


class _Client:
    """Fake client: users per channel, channels from `errors` fail."""

    def __init__(self, users=None, errors=()):
        self.users = users or {}
        self.errors = set(errors)
        self.limits = []
        self.queries = []

    async def get_entity(self, channel):
        self.queries.append(channel)
        if channel in self.errors:
            raise ChatAdminRequiredError('You are not a member of this chat')
        return ('entity', channel)

    def iter_participants(self, entity, limit):
        self.limits.append(limit)
        async def gen():
            for user in self.users.get(entity[1], []):
                yield user
        return gen()


def _rows(channels, users=None, errors=(), limit=0, client=None):
    client = client or _Client(users, errors)
    return asyncio.run(m.telegram_members_phones(client, channels, limit)), client
