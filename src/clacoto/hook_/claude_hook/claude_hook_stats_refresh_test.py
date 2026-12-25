"""Tests for the `UserPromptSubmit` record hook: the cached stats report refreshes itself, the turn is not held.

The hook is a thin floor over `clacoto.clacoto.clacoto_stats_cache.clacoto_stats_cache_tick`: it
hands the event over untouched and answers `{}`. The machinery (age check, lock, detached spawn)
is tested in `clacoto_stats_cache_test.py`; here the contract is the delegation, the silent answer
and the never-spawn-under-pytest guard. No stats files are written and no child is spawned — the
tests run under pytest, where the tick's guard holds.

Search: stats refresh hook silent record, hook delegates to the cache tick, hook never spawns under pytest
"""
from clacoto.hook_.claude_hook import claude_hook_stats_refresh as hook
from clacoto.clacoto import clacoto_stats_cache as cache


def test_the_hook_answers_silently_and_delegates_to_the_tick(monkeypatch):
    """A record speaks nothing: the answer is `{}` and the event reaches the core tick untouched."""
    seen = []
    monkeypatch.setattr(cache, 'clacoto_stats_cache_tick', lambda: seen.append('tick') or {})
    event = {'hook_event_name': 'UserPromptSubmit', 'prompt': 'hello', 'cwd': '/proj'}

    assert hook.claude_hook_stats_refresh(event) == {}
    assert seen == ['tick']


def test_a_minimal_or_broken_event_still_answers_without_an_exception(monkeypatch):
    """The shape's contract: an empty or half-empty event is an answer, never a traceback."""
    monkeypatch.setattr(cache, 'clacoto_stats_cache_tick', lambda: {})
    for event in ({}, {'prompt': None}, {'cwd': 42}, {'hook_event_name': 'UserPromptSubmit'}):
        assert hook.claude_hook_stats_refresh(event) == {}


def test_the_tick_never_spawns_under_pytest(monkeypatch, tmp_path):
    """Under pytest the guard holds: a stale model is due, but the tick spawns nothing (no lock)."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('CLACOTO_STATS_REFRESH', raising=False)
    folder = tmp_path / '.cache' / 'clacoto' / 'report'
    folder.mkdir(parents=True)
    model = folder / 'stats.json'
    model.write_text('{}')
    import os
    os.utime(model, (0, 0))                                 # ancient — stale, so due

    assert cache.clacoto_stats_cache_due() is True          # the age check says refresh
    assert hook.claude_hook_stats_refresh({}) == {}         # but the tick holds under pytest
    assert not (folder / 'stats.lock').exists()             # no spawn, no lock


def test_the_card_matches_the_dispatcher_registration():
    """The HOOK card and the dispatcher's table row agree on the event, the kind and the budget."""
    from clacoto.clacoto.clacoto_hook import CLACOTO_HOOK_CHECKS, CLACOTO_HOOK_EVENTS
    row = CLACOTO_HOOK_CHECKS['stats_refresh']
    assert hook.HOOK['event'] == 'UserPromptSubmit' and hook.HOOK['matcher'] == ''
    assert row['kind'] == 'record'                          # a record is never skipped
    assert row['func'] == 'claude_hook_stats_refresh'
    assert 'stats_refresh' in CLACOTO_HOOK_EVENTS[('UserPromptSubmit', '')]
