"""`setting_state_test`: JSON state over `setting_` — parsing, defaults, dynamic=1.

`setting_get`/`setting_set`/`setting_delete` are replaced in the module's namespace:
no database needed, the layer's trick is checked — parse JSON, top up with defaults,
write with `dynamic=1` and human-readable unicode, on error — name the reason.
"""
import asyncio
import json
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import setting_` trips over
# the neighbouring `setting_.py`; we arrange the paths the same way the layer's own
# modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.setting_.setting_state as mod


def _row(monkeypatch, raw):
    """Fake setting row: `setting_get` returns `raw` as is."""
    async def fake_get(key, default=None, **kw):
        return raw
    monkeypatch.setattr(mod, 'setting_get', fake_get)


def _recorder(monkeypatch, raw=None):
    """We read `raw`, writes are collected into the list `writes` as tuples (key, value, kwargs)."""
    _row(monkeypatch, raw)
    writes = []

    async def fake_set(key, value, **kw):
        writes.append((key, value, kw))
        return True

    async def fake_delete(key, **kw):
        writes.append((key, None, kw))

    monkeypatch.setattr(mod, 'setting_set', fake_set)
    monkeypatch.setattr(mod, 'setting_delete', fake_delete)
    return writes


# ————— setting_state: reading —————


def test_state_absent_row_is_defaults_copy(monkeypatch):
    """No row — the answer lives on defaults and it is a copy: the round does not spoil the template."""
    _row(monkeypatch, '')
    defaults = {'active': False, 'shifts': []}

    state = asyncio.run(mod.setting_state('circle.search', defaults))

    assert state == {'active': False, 'shifts': []}
    state['active'] = True
    assert defaults['active'] is False


def test_state_without_row_and_without_defaults_is_empty_dict(monkeypatch):
    """Neither a row nor defaults — an empty dict, not None: a round step without a fork."""
    _row(monkeypatch, '')
    assert asyncio.run(mod.setting_state('k')) == {}


def test_state_saved_wins_over_defaults(monkeypatch):
    """Key by key: the saved overrides the default, missing keys are topped up."""
    _row(monkeypatch, json.dumps({'last_run': '2026-12-05', 'active': True}))

    state = asyncio.run(mod.setting_state(
        'circle.search', {'active': False, 'reason': None}))

    assert state == {'active': True, 'reason': None, 'last_run': '2026-12-05'}


def test_state_without_defaults_returns_saved_as_is(monkeypatch):
    """No defaults — whatever is in the row is the answer."""
    _row(monkeypatch, '{"a": 1}')
    assert asyncio.run(mod.setting_state('k')) == {'a': 1}


def test_state_garbage_names_key_and_is_not_json(monkeypatch):
    """Junk in the row — ValueError names the key and says it is not JSON."""
    _row(monkeypatch, 'hand-typed text {')

    with pytest.raises(ValueError) as err:
        asyncio.run(mod.setting_state('circle.search'))
    assert "'circle.search'" in str(err.value)
    assert 'is not JSON' in str(err.value)


@pytest.mark.parametrize('raw, type_name', [
    ('[1, 2]', 'list'),
    ('123', 'int'),
    ('"text"', 'str'),
    ('null', 'NoneType'),
])
def test_state_valid_json_but_not_object_is_rejected(monkeypatch, raw, type_name):
    """JSON is valid but not an object — the same ValueError with the type name."""
    _row(monkeypatch, raw)

    with pytest.raises(ValueError) as err:
        asyncio.run(mod.setting_state('k'))
    assert 'not a JSON object' in str(err.value)
    assert type_name in str(err.value)


def test_state_error_shows_only_first_80_chars(monkeypatch):
    """Long junk is trimmed in the error: the first 80 characters make it into the message."""
    _row(monkeypatch, 'y' * 200)

    with pytest.raises(ValueError) as err:
        asyncio.run(mod.setting_state('k'))
    assert 'y' * 80 in str(err.value)
    assert 'y' * 81 not in str(err.value)


# ————— setting_state_patch —————


def test_patch_merges_returns_and_saves(monkeypatch):
    """Patch on top of the saved: the result returned, the same pair of keys went to the database."""
    writes = _recorder(monkeypatch, json.dumps({'a': 1}))

    state = asyncio.run(mod.setting_state_patch('circle.search', {'b': 2}))

    assert state == {'a': 1, 'b': 2}
    [(key, value, kw)] = writes
    assert key == 'circle.search'
    assert json.loads(value) == {'a': 1, 'b': 2}
    assert kw.get('dynamic') == 1


def test_patch_over_empty_row_starts_from_defaults(monkeypatch):
    """No state yet — the patch lands on defaults, not on an empty dict."""
    writes = _recorder(monkeypatch, '')

    state = asyncio.run(mod.setting_state_patch('k', {'active': True},
                                                defaults={'active': False, 'tz': 'UTC'}))

    assert state == {'active': True, 'tz': 'UTC'}
    assert json.loads(writes[0][1]) == {'active': True, 'tz': 'UTC'}


def test_patch_keeps_unmentioned_keys(monkeypatch):
    """The patch edits its own keys and does not touch others — state is not lost halfway."""
    _recorder(monkeypatch, json.dumps({'last_run': 'X', 'active': True}))

    state = asyncio.run(mod.setting_state_patch('k', {'active': False}))

    assert state == {'last_run': 'X', 'active': False}


def test_patch_written_with_dynamic_flag(monkeypatch):
    """The write carries `dynamic=1` — otherwise human-facing state climbs onto the settings page."""
    writes = _recorder(monkeypatch, '')
    asyncio.run(mod.setting_state_patch('k', {'a': 1}))
    assert writes[0][2].get('dynamic') == 1


def test_patch_saves_unicode_readable(monkeypatch):
    """ensure_ascii=False: Cyrillic in JSON lies as letters, not `\\uXXXX`."""
    writes = _recorder(monkeypatch, '')

    asyncio.run(mod.setting_state_patch('k', {'reason': 'нет смены'}))

    assert 'нет смены' in writes[0][1]
    assert '\\u' not in writes[0][1]


def test_patch_on_garbage_raises_without_write(monkeypatch):
    """Reading broken state — error before the write: hand-written content is not overwritten."""
    writes = _recorder(monkeypatch, 'not json {')

    with pytest.raises(ValueError):
        asyncio.run(mod.setting_state_patch('k', {'a': 1}))
    assert writes == []


# ————— setting_state_clear —————


def test_clear_removes_the_row(monkeypatch):
    """Clearing the state — delete by the same key without extra parameters."""
    writes = _recorder(monkeypatch)

    assert asyncio.run(mod.setting_state_clear('circle.search')) is None
    [(key, value, kw)] = writes
    assert key == 'circle.search' and value is None and kw == {}
