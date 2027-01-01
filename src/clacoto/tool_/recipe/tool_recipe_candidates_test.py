"""Recipe candidate checks: the stable id, the ref rules, the forget mark, the cache read.

Search: candidate stable id tests, resolve run key to ref tests, forget mark roundtrip,
candidates scan from cached report.

The fixtures never touch a live cache: `HOME` points at a temporary home so the cached report
lands in the test, the forget mark lands in a temporary project's outcome store, and the projects
are temporary git roots with fake tools whose `__main__` blocks make their functions CLI-reachable,
as the catalog reads them.
"""
import json
import os
import subprocess
import time

import pytest

from clacoto.tool_.outcome.outcome import outcome_intent_id
from clacoto.tool_.recipe.tool_recipe_candidates import (
    TOOL_RECIPE_CANDIDATE_AUTO_MIN, tool_recipe_candidates_dismiss,
    tool_recipe_candidates_forgotten, tool_recipe_candidates_from_cache,
    tool_recipe_candidates_id, tool_recipe_candidates_resolve_refs,
    tool_recipe_candidates_task, tool_recipe_candidates_why_text, tool_recipe_candidates_auto,
    tool_recipe_candidates_scan)
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now

NOW = tool_stable_test_clock_now()
DAY = time.strftime('%Y-%m-%d', time.localtime(NOW))


@pytest.fixture(autouse=True)
def _own_answers(tmp_path, monkeypatch):
    """Every test has its own machine-wide answers: one test's "not needed" is no fact of another."""
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'answers' / 'decisions.json'))


def test_id_is_the_steps_only_and_survives_case_and_spaces():
    """Same steps — same id; order and subcommand change it; the id does not know counts or days."""
    a = tool_recipe_candidates_id(['Deploy_.Deploy_Precheck', ' deploy_.deploy_smoke'])
    assert a == tool_recipe_candidates_id(['deploy_.deploy_precheck', 'deploy_.deploy_smoke'])
    assert a != tool_recipe_candidates_id(['deploy_.deploy_smoke', 'deploy_.deploy_precheck'])
    assert len(a) == 12 and int(a, 16) >= 0
    # the subcommand is part of the step key: `watch` and `purge` are different candidates
    assert (tool_recipe_candidates_id(['rabbit_.rabbit_dlq watch'])
            != tool_recipe_candidates_id(['rabbit_.rabbit_dlq purge']))
    assert tool_recipe_candidates_id(['x', '', None, ' y ']) == tool_recipe_candidates_id(['x', 'y'])
    assert tool_recipe_candidates_id([]) == tool_recipe_candidates_id(['', None])


def test_task_and_why_text_are_the_report_words():
    """The saver and the report must say the same thing: chain of humanized names, evidence line."""
    assert tool_recipe_candidates_task(['mymod_.mymod_one', 'pkg.sub.sub_go']) \
        == 'mymod one then sub go'
    text = tool_recipe_candidates_why_text(6, 'projA')
    assert 'executed 6 times in projA' in text and 'does not assemble' in text
    assert 'the projects' in tool_recipe_candidates_why_text(2, '')


def test_forget_mark_roundtrip_through_the_store(tmp_path):
    """[Not needed] lands a forget mark in the project outcome store; the forgotten check reads it."""
    proj = tmp_path / 'projA'
    (proj / '.clacoto').mkdir(parents=True)
    task = 'do a then b'
    assert tool_recipe_candidates_forgotten(str(proj), task) is False
    path = tool_recipe_candidates_dismiss('ab' * 6, key='a.b', task=task,
                                         project='projA', now=111.0, root=str(proj))
    intent = outcome_intent_id(task)
    assert path == str(proj / '.clacoto' / 'memory' / 'local' / f'{intent}.json')
    assert os.path.exists(path)
    mark = json.loads(open(path, encoding='utf-8').read())
    assert mark['forget'] is True and mark['source'] == 'forget' and mark['t'] == 111.0
    assert tool_recipe_candidates_forgotten(str(proj), task) is True
    # the local half ignores itself — the mark is machine-local, not committed
    assert (proj / '.clacoto' / 'memory' / 'local' / '.gitignore').read_text(encoding='utf-8') == '*\n'


def test_forgotten_missing_is_false(tmp_path):
    """A project that never forgot anything has no mark — the check is False, not an error."""
    proj = tmp_path / 'projA'
    (proj / '.clacoto').mkdir(parents=True)
    assert tool_recipe_candidates_forgotten(str(proj), 'never seen task') is False
    assert tool_recipe_candidates_forgotten(str(proj), '') is False
    assert tool_recipe_candidates_forgotten('', 'a task') is False


def test_dismiss_holds_when_the_project_is_gone(tmp_path, monkeypatch):
    """A chain of a removed copy has no project to mark: the machine-wide answer holds by its id."""
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'state' / 'decisions.json'))
    gone, cid = str(tmp_path / 'gone'), 'ab' * 6
    assert tool_recipe_candidates_forgotten(gone, 'a task', cid) is False
    path = tool_recipe_candidates_dismiss(cid, task='a task', root=gone, now=time.time())
    assert path == str(tmp_path / 'state' / 'recipe-decisions.json')
    assert tool_recipe_candidates_forgotten(gone, 'another wording', cid) is True
    assert tool_recipe_candidates_forgotten(gone, 'a task', 'cd' * 6) is False
    assert not os.path.exists(gone) and not (tmp_path / 'state' / 'decisions.json').exists()


def test_an_old_answer_is_forgotten(tmp_path, monkeypatch):
    """The answer expires as a tool decision does: the chain may be offered again."""
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'decisions.json'))
    tool_recipe_candidates_dismiss('ab' * 6, task='a task', now=time.time() - 91 * 86400)
    assert tool_recipe_candidates_forgotten('', 'a task', 'ab' * 6) is False


def test_resolve_follows_the_catalog_rules(tmp_path):
    """Function keys, declared subparsers, `<module>_<sub>`, the module's one function — each by
    its rule; a multi-function module without a subcommand and an unknown key stay manual."""
    proj = _proj(tmp_path)
    refs, ok = tool_recipe_candidates_resolve_refs(
        ['zzq_.zzq_main', 'zzq_.zzq_dlq watch', 'zzq_.zzq_solo'], str(proj))
    assert ok and refs == ['zzq_/zzq_main.py:zzq_main', 'zzq_/zzq_dlq.py:zzq_dlq_watch',
                           'zzq_/zzq_solo.py:zzq_solo_go']
    # the same module with the other subcommand resolves to the other function — chains split
    refs, ok = tool_recipe_candidates_resolve_refs(['zzq_.zzq_dlq purge'], str(proj))
    assert ok and refs == ['zzq_/zzq_dlq.py:zzq_dlq_purge']
    # a subcommand wired by a dispatch table, not argparse: the `<module>_<sub>` fallback
    refs, ok = tool_recipe_candidates_resolve_refs(['zzq_.zzq_taps open'], str(proj))
    assert ok and refs == ['zzq_/zzq_taps.py:zzq_taps_open']
    # nothing matches — manual, no guessing: a multi-verb module run without a subcommand, ...
    assert tool_recipe_candidates_resolve_refs(['zzq_.zzq_multi'], str(proj)) == ([], False)
    # ... an unknown key, ...
    assert tool_recipe_candidates_resolve_refs(['nope_.nope_mod'], str(proj)) == ([], False)
    # ... and one dead step spoils the whole chain — the saver saves only whole live chains.
    assert tool_recipe_candidates_resolve_refs(['zzq_.zzq_main', 'nope_.nope_mod'],
                                             str(proj)) == ([], False)


def test_scan_reads_the_cached_report_by_id(tmp_path, monkeypatch):
    """Every not-assembled sequence comes back keyed by its recomputable id, with the evidence
    the buttons need; assembled chains are not candidates."""
    proj = tmp_path / 'projA'
    proj.mkdir()
    key_a, model = _model(proj)
    _cache(tmp_path, monkeypatch, model)
    scan = tool_recipe_candidates_scan()
    cid = tool_recipe_candidates_id(['mymod_.mymod_one', 'mymod_.mymod_two'])
    assert scan[cid]['count'] == 6 and scan[cid]['root'] == str(proj)
    assert scan[cid]['task'] == 'one then two' and scan[cid]['dismissed'] is False
    assert scan[cid]['id'] == cid and cid in tool_recipe_candidates_from_cache(cid)['id']
    assert all(not row['assembled'] for row in scan.values())
    assert tool_recipe_candidates_from_cache('ff' * 6) is None


def test_scan_without_a_cache_is_an_error_line(tmp_path, monkeypatch):
    """No cached report: not an empty scan but a reason that names the refresh, — and the saver
    CLI turns it into exit 1, not into a silent nothing."""
    _cache(tmp_path, monkeypatch, {})
    (tmp_path / 'home' / '.cache' / 'clacoto' / 'report' / 'stats.json').unlink()
    out = tool_recipe_candidates_scan()
    assert isinstance(out, dict) and 'refresh' in out.get('error', '')
    assert tool_recipe_candidates_from_cache('ab' * 6)['error']


def test_auto_wants_frequent_undismissed_only(tmp_path, monkeypatch):
    """`--auto` proposes what the rule allows: >= AUTO_MIN executions, not forgotten; a [Not needed]
    forget mark in the chain project's store is the last word."""
    proj = tmp_path / 'projA'
    (proj / '.clacoto').mkdir(parents=True)
    key_a, model = _model(proj)
    _cache(tmp_path, monkeypatch, model)
    scan = tool_recipe_candidates_scan()
    rows = tool_recipe_candidates_auto(scan)
    assert rows and all(row['count'] >= TOOL_RECIPE_CANDIDATE_AUTO_MIN for row in rows)
    assert rows == sorted(rows, key=lambda row: -row['count'])   # most executed first
    dead = tool_recipe_candidates_id(['gone_.gone_mod'])
    assert any(row['id'] == dead for row in rows)
    tool_recipe_candidates_dismiss(dead, task='gone thing', project='projA', root=str(proj))
    assert tool_recipe_candidates_forgotten(str(proj), 'gone thing') is True
    assert dead not in {row['id'] for row in tool_recipe_candidates_auto()}


def _proj(tmp_path):
    """A temporary git project with CLI-reachable fake tools of every catalog shape."""
    proj = tmp_path / 'projY'
    tools = proj / '.clacoto' / 'tools' / 'zzq_'
    tools.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(proj)], check=True)
    (tools / 'zzq_main.py').write_text(
        '"""Module named after its function."""\n'
        'def zzq_main():\n    """Do the main thing."""\n'
        'if __name__ == "__main__":\n    zzq_main()\n', encoding='utf-8')
    (tools / 'zzq_dlq.py').write_text(
        '"""Queue chores behind subcommands."""\n'
        'import argparse\n'
        'def zzq_dlq_purge(q):\n    """Purge the queue."""\n'
        'def zzq_dlq_watch(q):\n    """Watch the queue."""\n'
        'if __name__ == "__main__":\n'
        '    p = argparse.ArgumentParser(prog="zzq_dlq")\n'
        '    sub = p.add_subparsers(dest="cmd")\n'
        '    sub.add_parser("purge").set_defaults(func=zzq_dlq_purge)\n'
        '    sub.add_parser("watch").set_defaults(func=zzq_dlq_watch)\n', encoding='utf-8')
    (tools / 'zzq_solo.py').write_text(
        '"""A module whose CLI is its one function."""\n'
        'def zzq_solo_go(a):\n    """Go."""\n'
        'if __name__ == "__main__":\n    zzq_solo_go(1)\n', encoding='utf-8')
    (tools / 'zzq_multi.py').write_text(
        '"""Two verbs, no name of its own."""\n'
        'def zzq_fetch():\n    """Fetch."""\n'
        'def zzq_ship():\n    """Ship."""\n', encoding='utf-8')
    (tools / 'zzq_taps.py').write_text(
        '"""Subcommands wired through a dispatch table, not argparse."""\n'
        'ACTIONS = {"open": "zzq_taps_open", "close": "zzq_taps_close"}\n'
        'def zzq_taps_open(q):\n    """Open the tap."""\n'
        'def zzq_taps_close(q):\n    """Close the tap."""\n', encoding='utf-8')
    return proj


def _cache(tmp_path, monkeypatch, model):
    """The cached v4 report of a temporary home (the forget mark lives in the project store, not here)."""
    home = tmp_path / 'home'
    report = home / '.cache' / 'clacoto' / 'report'
    report.mkdir(parents=True)
    (report / 'stats.json').write_text(json.dumps(model), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    return home


def _model(proj):
    key_a, key_b, key_low = 'mymod_.mymod_one|mymod_.mymod_two', 'gone_.gone_mod', 'slow_.slow_x'
    return key_a, {
        'version': 4, 'days': [DAY], 'sections': [{
            'id': 'recipes',
            'data': {DAY: {'projA': {'executed': {
                key_a: [6, 1, NOW], key_b: [7, 0, NOW], key_low: [2, 0, NOW]}}}},
            'items': {'executed': {
                key_a: {'tools': ['mymod_.mymod_one', 'mymod_.mymod_two'], 'assembled': False,
                        'needs_manual': False, 'task': 'one then two', 'project': 'projA',
                        'root': str(proj)},
                key_b: {'tools': ['gone_.gone_mod'], 'assembled': False, 'needs_manual': True,
                        'task': 'gone thing', 'project': 'projA', 'root': str(proj)},
                key_low: {'tools': ['slow_.slow_x', 'slow_.slow_y'], 'assembled': False,
                          'needs_manual': False, 'task': 'slow thing', 'project': 'projA',
                          'root': str(proj)}}}}]}
