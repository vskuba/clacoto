"""`ai_memory_short_test`: the agent's short memory — append and read replies, offline.

Strategy: the module opens its sqlite connection **at import**, so the fixture points
`DATA_DIR`/`SQLITE3_DIR` at `tmp_path` and re-imports the module fresh — no shared
`/tmp` file, no live database beyond the local sqlite engine. The append/read order, the
`limit` trim and the deprecated names are checked on it.
"""
import importlib
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path; we unfold the paths the same way
# the layer modules do — the repository root first.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest


@pytest.fixture
def memory(tmp_path, monkeypatch):
    """A fresh short-memory module whose sqlite file lives in tmp_path."""
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('SQLITE3_DIR', 'mem')
    monkeypatch.delenv('SQLLITE3_DIR', raising=False)
    for name in ('clacoto.ai_.ai_memory_short', 'clacoto.sqllite3.sqllite3_llm_short_memory'):
        sys.modules.pop(name, None)
    mod = importlib.import_module('clacoto.ai_.ai_memory_short')
    yield mod
    mod.conn.close()


# ————— append and read —————


def test_message_add_then_messages_reads_in_order(memory):
    """Appended replies read back old → new, ready for a prompt."""
    memory.ai_memory_short_message_add('u1', 'assistant', 'agent', 'first')
    memory.ai_memory_short_message_add('u1', 'assistant', 'agent', 'second')

    got = memory.ai_memory_short_messages('u1', 'agent')

    assert got == ['first', 'second']          # old → new, ready for a prompt


def test_messages_limit_trims_to_the_latest(memory):
    """The limit keeps the latest N replies, still old → new."""
    for one in ('a', 'b', 'c', 'd'):
        memory.ai_memory_short_message_add('u1', 'assistant', 'agent', one)

    got = memory.ai_memory_short_messages('u1', 'agent', limit=2)

    assert got == ['c', 'd']                   # the latest two, still old → new


def test_memory_is_per_user_and_agent(memory):
    """One user/agent pair never sees another pair's replies."""
    memory.ai_memory_short_message_add('u1', 'assistant', 'agent', 'mine')
    memory.ai_memory_short_message_add('u2', 'assistant', 'agent', 'theirs')
    memory.ai_memory_short_message_add('u1', 'assistant', 'other', 'other-agent')

    assert memory.ai_memory_short_messages('u1', 'agent') == ['mine']


def test_init_is_idempotent(memory):
    """Calling init twice is safe — CREATE TABLE IF NOT EXISTS."""
    memory.ai_memory_short_init()
    memory.ai_memory_short_init()              # CREATE TABLE IF NOT EXISTS — no error
    memory.ai_memory_short_message_add('u1', 'assistant', 'agent', 'ok')

    assert memory.ai_memory_short_messages('u1', 'agent') == ['ok']


# ————— the deprecated names and the legacy env answer —————


def test_old_sqllite3_memory_names_alias_the_new(memory):
    """The old sqllite3 short-memory module and names resolve to ai_memory_short."""
    old = importlib.import_module('clacoto.sqllite3.sqllite3_llm_short_memory')
    assert old is memory
    assert old.sqllite3_llm_short_memory_init is memory.ai_memory_short_init
    assert old.sqllite3_llm_short_memory_message_add is memory.ai_memory_short_message_add
    assert old.sqllite3_llm_short_memory_messages is memory.ai_memory_short_messages


def test_legacy_sqllite3_dir_still_places_the_file(tmp_path, monkeypatch):
    """With only SQLLITE3_DIR set, the db file still lands under it (legacy fallback)."""
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.delenv('SQLITE3_DIR', raising=False)
    monkeypatch.setenv('SQLLITE3_DIR', 'oldmem')
    for name in ('clacoto.ai_.ai_memory_short', 'clacoto.sqllite3.sqllite3_llm_short_memory'):
        sys.modules.pop(name, None)
    mod = importlib.import_module('clacoto.ai_.ai_memory_short')
    try:
        assert mod.db_path == str(tmp_path / 'oldmem' / 'llm_short_memory.db')
    finally:
        mod.conn.close()
