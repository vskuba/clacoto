"""Tests for `telegram_dialogs`: dialog kind, filter and name — offline, fake client.

Telethon is not started: `get_dialogs` returns prepared entities. We check the
layer's decision — how the kind is determined (class over flags), what the
filter cut off and what the name became.
"""
import asyncio

from clacoto_tools.telegram_.telegram_dialogs import telegram_dialogs_list


class User:
    """This is exactly the Telethon class name — the layer tells private chats by class name."""

    def __init__(self, id, first_name='Name', username=None):
        self.id, self.first_name, self.username = id, first_name, username


class Channel:
    def __init__(self, id, title, username=None, broadcast=False, megagroup=False):
        self.id, self.title, self.username = id, title, username
        self.broadcast, self.megagroup = broadcast, megagroup


class Chat:
    """Small chat: neither flag nor broadcast — by elimination this is `group`."""

    def __init__(self, id, title, username=None):
        self.id, self.title, self.username = id, title, username


def test_kinds_split_by_class_and_flags():
    """Private chat — by class `User`, channel — by `broadcast`, megagroup — by `megagroup`, rest — group."""
    rows = _list([User(1, 'Aunt'), Channel(2, 'News', broadcast=True),
                  Channel(3, 'Work', megagroup=True), Chat(4, 'Family')])

    assert [r['kind'] for r in rows] == ['user', 'channel', 'megagroup', 'group']
    assert [r['name'] for r in rows] == ['Aunt', 'News', 'Work', 'Family']
    assert [r['id'] for r in rows] == [1, 2, 3, 4]


def test_broadcast_wins_over_megagroup():
    """Both flags at once — this is a channel: the broadcast branch comes before megagroup."""
    [row] = _list([Channel(5, 'Hybrid', broadcast=True, megagroup=True)])

    assert row['kind'] == 'channel'


def test_filter_keeps_only_wanted_kinds_with_spaces():
    """Comma filter with spaces — keeps the named kinds, cuts the rest."""
    entities = [User(1), Channel(2, 'C', broadcast=True),
                Channel(3, 'M', megagroup=True), Chat(4, 'G')]
    rows = _list(entities, 'channel, megagroup')

    assert [r['kind'] for r in rows] == ['channel', 'megagroup']


def test_filter_user_only():
    """Only `user` — of four dialogs the private chat remains."""
    rows = _list([User(1), Channel(2, 'C', broadcast=True),
                  Channel(3, 'M', megagroup=True), Chat(4, 'G')], 'user')

    assert [r['name'] for r in rows] == ['Name']


def test_empty_kind_keeps_everything_including_empty_rows():
    """Empty filter — nothing is dropped; empty dialog list — empty answer."""
    assert len(_list([User(1), Chat(2, 'G')], '')) == 2
    assert _list([]) == []


def test_name_falls_back_from_title_to_first_name_to_str():
    """Name: `title`, absent — `first_name`, absent — `str(entity)`: a nameless row is not lost."""
    class Blank:                      # neither title nor first_name
        pass

    quiet = Channel(1, '')            # title empty, a channel has no first_name
    rows = _list([quiet, User(2, 'Irene'), Blank()])

    assert rows[0]['name'] == str(quiet)
    assert rows[1]['name'] == 'Irene'
    assert rows[2]['name'] == str(rows[2]['entity'])


def test_username_none_becomes_empty_string():
    """`username=None` (private) — empty string, not None: printing and joining don't break."""
    [row] = _list([Channel(1, 'Quiet')])

    assert row['username'] == ''


def test_username_arrives_as_plain_field():
    """Entity username — as is, without `@`: whoever prints adds it."""
    [row] = _list([Channel(1, 'Channel', username='news')])

    assert row['username'] == 'news'


def test_entity_object_survives_for_reuse():
    """`entity` is the same object: it is carried into `iter_participants` without name resolution."""
    channel = Channel(9, 'Channel')
    [row] = _list([channel])

    assert row['entity'] is channel


class _Dialog:
    def __init__(self, entity):
        self.entity = entity


class _Client:
    def __init__(self, entities):
        self._entities = entities

    async def get_dialogs(self):
        return [_Dialog(e) for e in self._entities]


def _list(entities, kind=''):
    return asyncio.run(telegram_dialogs_list(_Client(entities), kind))
