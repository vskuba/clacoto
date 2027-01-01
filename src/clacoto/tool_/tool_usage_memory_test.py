"""Search memory M5 tests: learned outcomes improve the tools — the decisions feed and the apply command.

Every test stands in a temp project (a temp `.clacoto/`, a temp one-tool catalog, a temp cache dir):
the real home and the real project's memory are never touched. No network, no models, no live reranker.
"""
import json
from pathlib import Path

import pytest

from clacoto_tools.config_.config_retro import config_retro_matured_create
from clacoto_tools.config_.config_setting import config_setting_set
import clacoto.tool_.tool_find as find
import clacoto.tool_.tool_find_memory as mem
# the roots law (which layer a search falls back to) lives in its own leaf now
import clacoto.tool_.tool_find_roots as roots
import clacoto.tool_.tool_usage_memory as um
from clacoto.tool_.outcome.outcome import (OutcomeRecord, outcome_avoid_tool, outcome_avoid_tool_keys,
                                           outcome_intent_id)
from clacoto.tool_.outcome import outcome_store as store
from clacoto.tool_.tool_catalog import tool_catalog
from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_IMPROVE,
                                                tool_usage_decisions)

NOW = 1_900_000_000


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """A temp clacoto project with a two-tool catalog: cwd inside it, roots → temp src, cache → temp."""
    (tmp_path / '.clacoto' / 'memory' / 'local').mkdir(parents=True)
    src = tmp_path / 'src'
    (src / 'acme_').mkdir(parents=True)
    (src / 'acme_' / 'acme_widget.py').write_text(
        'def acme_widget(name):\n    """Render a widget by name.\n\n'
        '    Search: render a widget; draw a widget by name."""\n', encoding='utf-8')
    (src / 'notify_').mkdir(parents=True)
    (src / 'notify_' / 'notify_send.py').write_text(
        'def notify_send(text):\n    """Send a widget notification to a channel.\n\n'
        '    Search: send a widget notification; notify a widget channel."""\n', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('TOOL_FIND_ROOTS', str(src))
    # the layer default is read by the roots leaf since the roots law moved out of the hub
    monkeypatch.setattr(roots, 'TOOL_CATALOG_ROOT', src)   # the temp catalog is the whole search world
    monkeypatch.setenv(mem.TOOL_FIND_CACHE_DIR_ENV, str(tmp_path / 'find-cache'))
    monkeypatch.delenv(mem.TOOL_FIND_MEMORY_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.delenv('TOOL_USAGE_SYNTHETIC', raising=False)
    return tmp_path


@pytest.fixture(autouse=True)
def event_notes(monkeypatch):
    """Capture core event notes so no test touches the real token or outbox."""
    notes = []
    import clacoto.event_.event_note as event_note_mod
    monkeypatch.setattr(event_note_mod, 'event_note',
                        lambda *a, **k: notes.append((a, k)) or {'ok': True, 'error': ''})
    return notes


# ── the Avoid parser ──


def test_outcome_avoid_tool_names_the_tool_before_the_dash():
    """The Avoid parser names the tool before the dash; a prose or empty Avoid names no tool."""
    assert outcome_avoid_tool(_record(avoid='notify_.notify_send — offered by the search, not used')) \
        == 'notify_.notify_send'
    assert outcome_avoid_tool(_record(avoid='notify_.notify_send - sends chat, not billing')) \
        == 'notify_.notify_send'
    assert outcome_avoid_tool(_record(avoid='guessing a module name')) == ''   # prose names no tool
    assert outcome_avoid_tool(_record(avoid='')) == ''


def test_avoid_tool_keys_check_a_real_catalog_tool(proj):
    """Avoid penalty keys form only for a tool that exists in the catalog, never for an invented one."""
    keys = outcome_avoid_tool_keys(_record(avoid='notify_.notify_send — offered'), [proj / 'src'])
    assert 'notify_.notify_send' in keys and 'notify_send' in keys
    # a tool not in the catalog earns no penalty keys
    assert outcome_avoid_tool_keys(_record(avoid='no_.no_such_tool — offered'), [proj / 'src']) == set()


# ── other-tool → improve_description ──


def test_other_tool_record_proposes_improve_description(proj):
    """The used tool did not rank confident for the coined-word query: propose its Search words."""
    query = 'fuzzle the quokka widget'                 # coined words: only 'widget' is in the catalog
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        do='cct acme_.acme_widget "<query>"', queries=[query]))
    report = _feed(proj, light=True)
    improves = [d for d in _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
                if (d.get('memory') or {}).get('source') == 'other-tool']
    assert len(improves) == 1
    decision = improves[0]
    assert decision['module'] == 'acme_.acme_widget'
    assert decision['search_words']                    # exact English words to add
    assert any('fuzzle' in w.lower() for w in decision['search_words'])
    assert decision['queries'] == [query]
    assert decision['path'].endswith('acme_widget.py')


def test_redundant_record_is_skipped_by_the_feed(proj):
    """A record already marked redundant feeds no other-tool improve proposal."""
    query = 'fuzzle the quokka widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    mem.tool_find_memory_redundant_mark(proj, intent)
    report = _feed(proj, light=True)
    assert not [d for d in _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
                if (d.get('memory') or {}).get('source') == 'other-tool']


def test_redundancy_probe_marks_a_tool_that_already_ranks_confident(proj, monkeypatch):
    """The Do tool already ranks confident for the queries: the full report marks the record redundant."""
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '5.0')
    query = 'render a widget by name'                  # the tool's own wording: a confident real hit
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    report = _feed(proj, light=False)
    assert not [d for d in _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
                if (d.get('memory') or {}).get('source') == 'other-tool']
    assert mem.tool_find_memory_redundant(proj, intent) is True


def test_search_words_are_english_and_mask_values(proj):
    """The proposed Search words are English (RU rendered) and carry no masked value like an email."""
    query = 'отправить колбэк по платежу'  # cyrillic-key: a RU wording fixture the words test renders to English
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        outcome='Resend the payment callback', queries=[query]))
    words = um.tool_usage_memory_words_search(
        OutcomeRecord.from_dict(store.outcome_store_trusted_load(proj)[outcome_intent_id(query)]),
        um.tool_usage_memory_target('acme_.acme_widget', _bases(proj)))
    assert words and all(w.isascii() for w in words)
    # a value in the wording is masked out, not carried into the layer description
    rec = _record(queries=['email the report to boss@example.com'], outcome='Email the report')
    masked = um.tool_usage_memory_words_search(rec, None)
    assert all('example.com' not in w for w in masked)


# ── the one-command apply ──


def test_apply_edits_the_search_line_probes_and_marks_redundant(proj, monkeypatch):
    """Apply edits the Search line, the probe finds the tool confident, the record turns redundant and fades."""
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '5.0')
    query = 'fuzzle the quokka widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    report = _feed(proj, light=True)
    decision = next(d for d in _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
                    if (d.get('memory') or {}).get('source') == 'other-tool')
    result = um.tool_usage_memory_apply(decision)
    assert result['ok'] and result['confident'] and result['redundant']
    text = (proj / 'src' / 'acme_' / 'acme_widget.py').read_text(encoding='utf-8')
    assert 'fuzzle' in text.lower()                    # the words landed in the Search line
    assert mem.tool_find_memory_redundant(proj, intent) is True
    # the record now fades: the search no longer shows the learned block first
    read = mem.tool_find_memory_read(query)
    assert read['memory'] != 'trusted' and read['redundant'] is True
    assert not any('✓ learned' in line for line in mem.tool_find_memory_lines(read))


def test_apply_refuses_a_clarify_or_non_memory_decision(proj):
    """Apply refuses a clarify (Avoid) proposal and a non-memory decision, changing nothing."""
    clarify = {'kind': TOOL_USAGE_DECISION_IMPROVE, 'memory': {'source': 'avoid'},
               'module': 'notify_.notify_send', 'search_words': ['x']}
    assert um.tool_usage_memory_apply(clarify)['ok'] is False
    plain = {'kind': TOOL_USAGE_DECISION_IMPROVE, 'memory': {}, 'search_words': ['x']}
    assert um.tool_usage_memory_apply(plain)['ok'] is False


def test_apply_is_idempotent_on_already_present_words(proj):
    """Words the tool's Search line already speaks are not proposed again."""
    query = 'render a widget'                          # already one of the tool's Search phrases
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        outcome='Render a widget', queries=[query]))
    target = um.tool_usage_memory_target('acme_.acme_widget', _bases(proj))
    words = um.tool_usage_memory_words_search(
        OutcomeRecord.from_dict(store.outcome_store_trusted_load(proj)[intent]), target)
    assert words == []                                 # nothing new to add: the tool already speaks them


# ── own-code / shell → create ──


def test_trusted_own_code_proposes_create_with_do_look(proj):
    """A trusted own-code record proposes a create with a name/place and the Do as the draft task."""
    intent = outcome_intent_id('package the wheel by hand')
    store.outcome_store_trusted_save(proj, intent, _record(
        kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
        queries=['package the wheel by hand'], look=['docs/build.md']))
    report = _feed(proj, light=False)
    creates = [d for d in _by_kind(report, TOOL_USAGE_DECISION_CREATE)
               if (d.get('memory') or {}).get('source') == 'own-code']
    assert len(creates) == 1
    decision = creates[0]
    assert decision['suggest'] and decision['suggest']['name']
    assert decision['evidence']['memory'][0]['do'] == ['write the code by hand']


def test_drafts_lists_only_local_states_with_a_record(proj):
    """The drafts read is the store's local list: only states with a record and an outcome ride."""
    good = outcome_intent_id('package the wheel by hand')
    rec = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                  queries=['package the wheel by hand'])
    store.outcome_store_local_save(proj, good, {'record': rec.to_dict(), 'intent': good, 'repeats': 1})
    store.outcome_store_local_save(proj, 'no-record', {'repeats': 1})                # no record at all
    store.outcome_store_local_save(proj, 'empty-outcome',
                                   {'record': {'outcome': '', 'kind': 'shell'}, 'repeats': 1})
    (proj / '.clacoto' / 'memory' / 'local' / 'broken.json').write_text('{not json', encoding='utf-8')
    drafts = um.tool_usage_memory_drafts(proj)
    assert [d['intent'] for d in drafts] == [good]
    assert drafts[0]['state']['repeats'] == 1 and drafts[0]['record'].outcome == 'Widget carousel layout'


def test_drafts_need_three_repeats_for_create(proj):
    """A draft feeds create only at three identical successful repeats, not at two."""
    intent = outcome_intent_id('package the wheel by hand')
    rec = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                  queries=['package the wheel by hand'])
    store.outcome_store_local_save(proj, intent, {'record': rec.to_dict(), 'intent': intent, 'repeats': 2})
    report = _feed(proj, light=True)
    assert not [d for d in _by_kind(report, TOOL_USAGE_DECISION_CREATE)
                if (d.get('memory') or {}).get('source') == 'own-code']
    store.outcome_store_local_save(proj, intent, {'record': rec.to_dict(), 'intent': intent, 'repeats': 3})
    report = _feed(proj, light=True)
    assert [d for d in _by_kind(report, TOOL_USAGE_DECISION_CREATE)
            if (d.get('memory') or {}).get('source') == 'own-code']


# ── maturity of memory-create candidates: the real spread, not the hardcoded 1/1 ──


def test_candidate_seen_three_times_across_two_sessions_matures(proj):
    """Fix 2: three observations over two sessions carry real sessions/days into maturity."""
    intent = outcome_intent_id('package the wheel by hand')
    rec = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                  queries=['package the wheel by hand'])
    store.outcome_store_local_save(proj, intent, {
        'record': rec.to_dict(), 'intent': intent, 'repeats': 3, 'session': 'card-a',
        'obs': [[NOW - 2 * 86400, 'card-a'], [NOW - 86400, 'card-a'], [NOW, 'card-b']]})
    decision = _create_for(proj, intent)
    assert decision['occurrences'] == 3
    assert decision['sessions'] == 2 and decision['days'] == 3      # the ledger's real spread
    assert decision['first_t'] == NOW - 2 * 86400 and decision['last_t'] == NOW
    assert [m[0] for m in decision['marks']] == [int(NOW - 2 * 86400), int(NOW - 86400), int(NOW)]
    assert config_retro_matured_create(decision) is True            # was never matured at 1/1


def test_candidate_repeated_in_one_session_one_day_does_not_mature(proj):
    """The spread is honest: three repeats inside one session of one day stay unripe."""
    intent = outcome_intent_id('package the wheel by hand')
    rec = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                  queries=['package the wheel by hand'])
    store.outcome_store_local_save(proj, intent, {
        'record': rec.to_dict(), 'intent': intent, 'repeats': 3, 'session': 'card-a',
        'obs': [[NOW - 120, 'card-a'], [NOW - 60, 'card-a'], [NOW, 'card-a']]})
    decision = _create_for(proj, intent)
    assert decision['sessions'] == 1 and decision['days'] == 1
    assert config_retro_matured_create(decision) is False


def test_legacy_record_without_a_ledger_spreads_over_two_days(proj):
    """A record written before the ledger exists: its find/last stamp pair is still real evidence."""
    intent = outcome_intent_id('package the wheel by hand')
    rec = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                  queries=['package the wheel by hand'])
    store.outcome_store_local_save(proj, intent, {
        'record': rec.to_dict(), 'intent': intent, 'repeats': 3, 'session': 'solo',
        'find_t': NOW - 86400, 't': NOW})
    decision = _create_for(proj, intent)
    assert decision['sessions'] == 1 and decision['days'] == 2      # two days, one session
    assert decision['first_t'] == NOW - 86400 and decision['last_t'] == NOW
    assert config_retro_matured_create(decision) is True


def test_create_place_follows_the_tool_new_rule(proj, tmp_path):
    """The create place follows tool-new: a project tie → project, clearly generic → layer, doubt → project."""
    checkout = tmp_path / 'universal'
    (checkout / '.git').mkdir(parents=True)
    (checkout / 'universal_tools.json').write_text('{"marker": true}', encoding='utf-8')
    assert config_setting_set({'loop.universal_checkout': str(checkout)})['ok']
    layer = tmp_path / 'layer'
    (layer / 'docs').mkdir(parents=True)
    (layer / 'docs' / 'guide.md').write_text('guide', encoding='utf-8')
    (proj / 'scripts').mkdir(parents=True, exist_ok=True)
    (proj / 'scripts' / 'deploy.sh').write_text('#!/bin/sh\n', encoding='utf-8')
    bases = [{'base': layer, 'tag': 'layer', 'default': True, 'records': []},
             {'base': proj / 'src', 'tag': 'project', 'default': False, 'records': []}]
    tied = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                   look=['scripts/deploy.sh'])
    assert um.tool_usage_memory_place(tied, proj, bases)['scope'] == 'project'
    generic = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout',
                      look=['docs/guide.md'])
    assert um.tool_usage_memory_place(generic, proj, bases)['scope'] == 'universal'
    doubt = _record(kind='own-code', do='write the code by hand', outcome='Widget carousel layout')
    assert um.tool_usage_memory_place(doubt, proj, bases)['scope'] == 'project'   # in doubt — project


# ── Avoid → clarify improve + the ranking penalty ──


def test_avoid_proposes_clarify_improve_for_the_wrong_tool(proj):
    """An Avoid naming a catalog tool proposes a clarify improve for that wrongly offered tool."""
    query = 'send a widget notification'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        do='cct acme_.acme_widget "<query>"', queries=[query],
        avoid='notify_.notify_send — offered by the search, not used'))
    report = _feed(proj, light=True)
    clarify = [d for d in _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
               if (d.get('memory') or {}).get('source') == 'avoid']
    assert len(clarify) == 1 and clarify[0]['module'] == 'notify_.notify_send'
    assert clarify[0]['clarify'] is True


def test_avoid_penalty_demotes_but_never_removes(proj):
    """The named tool's weight drops by the bounded factor; it stays in the corpus (never hidden)."""
    query = 'send a widget notification'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        do='cct acme_.acme_widget "<query>"', queries=[query],
        avoid='notify_.notify_send — offered by the search, not used'))
    bases = _bases(proj)
    extra = mem.tool_find_memory_entries(bases)
    penalties = mem.tool_find_memory_penalties(query, bases)
    assert penalties.get('notify_.notify_send') == mem.TOOL_FIND_AVOID_PENALTY
    without = find._tool_find_rank(query, bases, 10, False, extra=extra)
    with_p = find._tool_find_rank(query, bases, 10, False, extra=extra, penalties=penalties)
    before = next(r for r in without if r['name'] == 'notify_send')
    after = next(r for r in with_p if r['name'] == 'notify_send')
    assert after['weight'] < before['weight']          # demoted
    assert after['weight'] > 0                         # never zeroed / removed
    assert 0 < mem.TOOL_FIND_AVOID_PENALTY < 1


def test_penalty_is_scoped_to_the_exact_intent(proj):
    """The penalty applies only to the learned intent, not to an unrelated query."""
    query = 'send a widget notification'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        queries=[query], avoid='notify_.notify_send — offered by the search, not used'))
    bases = _bases(proj)
    assert mem.tool_find_memory_penalties(query, bases)            # the learned intent: penalized
    assert mem.tool_find_memory_penalties('rotate the api signing key', bases) == {}   # another intent


def test_no_memory_means_no_penalty(proj, monkeypatch):
    """With memory off there is no penalty and no learned entry."""
    query = 'send a widget notification'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        queries=[query], avoid='notify_.notify_send — offered by the search, not used'))
    bases = _bases(proj)
    monkeypatch.setenv(mem.TOOL_FIND_MEMORY_ENV, '0')
    assert mem.tool_find_memory_penalties(query, bases) == {}
    assert mem.tool_find_memory_entries(bases) == []


def test_penalty_never_removes_the_tool_from_a_real_search(proj):
    """A real `tool_find` still lists the Avoid tool (within a generous limit), only lower."""
    query = 'send a widget notification'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(
        do='cct acme_.acme_widget "<query>"', queries=[query],
        avoid='notify_.notify_send — offered by the search, not used'))
    found = find.tool_find(query, limit=10)
    assert any(r['name'] == 'notify_send' for r in found)          # present, not hidden


# ── redundancy on the read side ──


def test_redundant_record_is_not_indexed_and_fades(proj):
    """A redundant record is not indexed and the read side stops showing it as learned."""
    query = 'fuzzle the quokka widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        outcome='The learned quokka flow', queries=[query]))
    assert mem.tool_find_memory_entries(_bases(proj))              # indexed while fresh
    mem.tool_find_memory_redundant_mark(proj, intent)
    assert mem.tool_find_memory_entries(_bases(proj)) == []        # faded: not indexed
    read = mem.tool_find_memory_read(query)
    assert read['memory'] != 'trusted' and read['redundant'] is True


def test_redundant_mark_invalidates_the_result_cache(proj, monkeypatch):
    """Marking a record redundant moves the result-cache key, missing the cached ranking."""
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    query = 'render a widget by name'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    bases = _bases(proj)
    mem.tool_find_memory_cache_store(query, bases, 5, False, [{'name': 'acme_widget'}], 'confident')
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is not None
    mem.tool_find_memory_redundant_mark(proj, intent)
    assert mem.tool_find_memory_cache_lookup(query, bases, 5, False) is None   # the mark moved the key


def test_redundant_record_still_penalizes_its_avoid_tool(proj):
    """Redundancy fades the learned entry, but the wrong-tool Avoid claim still demotes its tool."""
    query = 'send a widget notification'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        queries=[query], avoid='notify_.notify_send — offered by the search, not used'))
    mem.tool_find_memory_redundant_mark(proj, intent)
    assert mem.tool_find_memory_penalties(query, _bases(proj))     # the penalty stands


# ── the decisions report contract ──


def test_memory_decisions_flow_through_the_report_contract(proj):
    """A memory decision rides the version-1 report contract: id, status, weight, memory evidence."""
    query = 'fuzzle the quokka widget'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(queries=[query]))
    report = _feed(proj, light=False)
    assert report['version'] == 1
    decision = next(d for d in report['decisions'] if (d.get('memory') or {}).get('source') == 'other-tool')
    assert len(decision['id']) == 12 and decision['status'] == 'new'
    assert decision['weight'] > 0 and decision['nearest'] is not None
    assert 'memory' in decision['evidence']


def test_the_machine_view_takes_no_memory_of_the_folder_it_was_started_in(proj, tmp_path, monkeypatch):
    """The stats page is one for the machine: a refresh started in a project adds no rows of its memory."""
    query = 'fuzzle the quokka widget'
    store.outcome_store_trusted_save(proj, outcome_intent_id(query), _record(queries=[query]))
    monkeypatch.chdir(proj)
    fed = lambda: [d for d in _feed(proj, light=False)['decisions'] if d.get('memory')]  # noqa: E731
    assert fed()
    home = tmp_path / 'machine-home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(home))
    assert not fed()


def test_no_store_means_no_memory_decisions(tmp_path, monkeypatch):
    """No .clacoto/ store means the report carries no memory decisions."""
    monkeypatch.chdir(tmp_path)                      # no .clacoto/ at all
    monkeypatch.delenv(mem.TOOL_FIND_MEMORY_ENV, raising=False)
    report = tool_usage_decisions([], [], [], {}, now=NOW, days=0, light=True)
    assert not [d for d in report['decisions'] if d.get('memory')]


def test_usage_cli_apply_is_one_command(proj, monkeypatch):
    """`cct usage --apply <id>` (project_tools_usage apply=): report → id → edit + probe + redundant."""
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '5.0')
    from clacoto.project.project_tools import project_tools_usage
    query = 'fuzzle the quokka widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    report = json.loads(project_tools_usage('acme', proj, as_json=True))
    decision = next(d for d in report['decisions']
                    if (d.get('memory') or {}).get('source') == 'other-tool')
    text = project_tools_usage('acme', proj, apply=decision['id'])
    assert 'redundant' in text                       # the tool ranked confident, the record fades
    assert mem.tool_find_memory_redundant(proj, intent) is True
    assert 'fuzzle' in (proj / 'src' / 'acme_' / 'acme_widget.py').read_text(encoding='utf-8').lower()
    assert project_tools_usage('acme', proj, apply='no-such-id') == 'no active decision no-such-id'


# ── forget / edit by id (the base functions behind the dashboard's /action/memory) ──


def test_forget_drops_the_pattern_and_the_local_state(proj):
    """Forget removes the trusted file and the local state; a sibling record stays untouched."""
    query = 'fuzzle the quokka widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    store.outcome_store_local_save(proj, intent, {'repeats': 2, 'redundant': True})
    sibling = outcome_intent_id('render a widget by name')
    store.outcome_store_trusted_save(proj, sibling, _record())
    out = um.tool_usage_memory_forget(intent)
    assert out['ok'] is True and out['path'] == str(proj / '.clacoto' / 'memory' / f'{intent}.json')
    assert store.outcome_store_trusted_one(proj, intent) is None
    assert store.outcome_store_local_load(proj, intent) is None
    assert store.outcome_store_trusted_one(proj, sibling) is not None


def test_forget_refuses_a_malformed_id(proj):
    """Only the 16-hex intent id is a record id; anything else is refused before a write."""
    for bad in ('', 'xyz', 'a' * 17, '../escape', 'abcdef01234567890'):
        out = um.tool_usage_memory_forget(bad)
        assert out['ok'] is False and 'not a memory record id' in out['message'], bad


def test_forget_refuses_an_absent_record(proj):
    """A well-formed id with no record answers the reason, not an exception."""
    out = um.tool_usage_memory_forget('0' * 16)
    assert out['ok'] is False and 'no memory record' in out['message']


def test_forget_without_a_store(tmp_path, monkeypatch):
    """A project without .clacoto/ learns nothing — forget says so."""
    monkeypatch.chdir(tmp_path)
    out = um.tool_usage_memory_forget('0' * 16)
    assert out['ok'] is False and 'no memory store' in out['message']


def test_forget_gone_removes_the_record_local_state_and_pool_mirror(proj, monkeypatch,
                                                                     event_notes):
    """A gone Do tool forgets the record, its local state and its universal pool mirror."""
    from clacoto.tool_.outcome import outcome_match
    query = 'fuzzle the gone tool widget'
    intent = outcome_intent_id(query)
    monkeypatch.setattr(outcome_match, 'outcome_match_shareable', lambda record: True)
    monkeypatch.setattr(outcome_match, 'outcome_match_pool_root_allowed', lambda root: True)
    pool = proj / 'pool'
    monkeypatch.setenv(outcome_match.OUTCOME_MATCH_POOL_ENV, str(pool))
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct gone_.gone_tool "<query>"', queries=[query]))
    store.outcome_store_local_save(proj, intent, {'repeats': 2, 'redundant': True})
    assert (pool / f'{intent}.json').is_file()
    out = um.tool_usage_memory_forget_gone(proj)
    assert out == [{'intent': intent, 'outcome': 'Render the widget carousel',
                    'gone': ['gone_.gone_tool']}]
    assert store.outcome_store_trusted_one(proj, intent) is None
    assert store.outcome_store_local_load(proj, intent) is None
    assert not (pool / f'{intent}.json').exists()
    assert len(event_notes) == 1
    args, kwargs = event_notes[0]
    assert args == ('Memory', 'info',
                    f'Search memory: "{query}" forgotten, its tool gone_.gone_tool is gone')
    assert kwargs == {'project': proj.name}


def test_forget_gone_keeps_a_record_whose_tool_exists(proj):
    """A fresh record is untouched: no write, no local state dropped."""
    intent = outcome_intent_id('render a widget by name')
    store.outcome_store_trusted_save(proj, intent, _record())
    store.outcome_store_local_save(proj, intent, {'repeats': 2})
    assert um.tool_usage_memory_forget_gone(proj) == []
    assert store.outcome_store_trusted_one(proj, intent) is not None
    assert store.outcome_store_local_load(proj, intent) == {'repeats': 2}


def test_forget_gone_drops_a_record_with_one_gone_of_two_do_steps(proj):
    """One gone Do step makes the whole record stale, even with another live step."""
    query = 'fuzzle the mixed steps widget'
    intent = outcome_intent_id(query)
    record = OutcomeRecord(outcome='Render the widget carousel', kind='tool',
                           do=['cct acme_.acme_widget "<query>"',
                               'cct gone_.gone_tool "<query>"'],
                           queries=[query])
    store.outcome_store_trusted_save(proj, intent, record)
    out = um.tool_usage_memory_forget_gone(proj)
    assert [one['intent'] for one in out] == [intent]
    assert out[0]['gone'] == ['gone_.gone_tool']
    assert store.outcome_store_trusted_one(proj, intent) is None


def test_forget_gone_leaves_own_code_and_shell_records(proj):
    """Hand-solved records name no Do module, so the whole-catalogue check never forgets them."""
    own_query, shell_query = 'export the sales chart', 'run the test suite'
    own = OutcomeRecord(outcome='Wrote an export script', kind='own-code',
                        do=['wrote scripts/export_chart.py'], queries=[own_query])
    shell = OutcomeRecord(outcome='Ran the test suite', kind='shell',
                          do=['ran pytest -q'], queries=[shell_query])
    for query, record in ((own_query, own), (shell_query, shell)):
        store.outcome_store_trusted_save(proj, outcome_intent_id(query), record)
        store.outcome_store_local_save(proj, outcome_intent_id(query), {'repeats': 1})
    assert um.tool_usage_memory_forget_gone(proj) == []
    for query in (own_query, shell_query):
        intent = outcome_intent_id(query)
        assert store.outcome_store_trusted_one(proj, intent) is not None
        assert store.outcome_store_local_load(proj, intent) == {'repeats': 1}


def test_forget_gone_refuses_when_the_core_catalogue_is_empty(proj, monkeypatch):
    """A core root with no tools is a broken environment: forget nothing."""
    query = 'fuzzle the broken core widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct gone_.gone_tool "<query>"', queries=[query]))
    empty = proj / 'empty-core'
    empty.mkdir()
    monkeypatch.setattr(roots, 'TOOL_CATALOG_ROOT', empty)
    assert um.tool_usage_memory_forget_gone(proj) == []
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_forget_gone_refuses_without_the_universal_collection(proj, monkeypatch):
    """The universal tools are part of the whole catalogue: their absence aborts the run."""
    import clacoto.tool_.tool_collections as collections
    query = 'fuzzle the missing universal widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct gone_.gone_tool "<query>"', queries=[query]))
    monkeypatch.setattr(collections, 'tool_collections', lambda: [])
    assert um.tool_usage_memory_forget_gone(proj) == []
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_forget_gone_refuses_when_an_extension_root_is_missing(proj, monkeypatch):
    """A declared extension root that is missing is a broken environment: forget nothing."""
    query = 'fuzzle the broken extension widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct gone_.gone_tool "<query>"', queries=[query]))
    missing = proj / 'missing-extension'
    monkeypatch.setattr(roots, 'tool_find_roots_extension_rows',
                        lambda: [(missing, 'acme-addon')])
    assert um.tool_usage_memory_forget_gone(proj) == []
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_forget_gone_refuses_when_a_project_root_yields_no_tools(proj):
    """A project tool root with a namespace that scans empty is a broken root: forget nothing."""
    query = 'fuzzle the empty project widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct gone_.gone_tool "<query>"', queries=[query]))
    empty = proj / '.clacoto' / 'tools' / 'empty_'
    empty.mkdir(parents=True)
    assert um.tool_usage_memory_forget_gone(proj) == []
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_forget_gone_never_runs_in_a_probe(proj, monkeypatch):
    """A probe run forgets nothing, even with a valid stale record."""
    query = 'fuzzle the probe widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(
        do='cct gone_.gone_tool "<query>"', queries=[query]))
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    assert um.tool_usage_memory_forget_gone(proj) == []
    assert store.outcome_store_trusted_one(proj, intent) is not None


def test_forget_gone_keeps_a_record_proven_by_the_main_checkout_from_a_worktree(tmp_path, monkeypatch):
    """A linked worktree branch without a newer tool never wipes the main checkout's record."""
    import subprocess
    from clacoto.tool_.outcome import outcome_match
    repo = tmp_path / 'main-repo'
    (repo / '.clacoto' / 'memory' / 'local').mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('TOOL_FIND_ROOTS', raising=False)
    core = tmp_path / 'core'
    (core / 'core_').mkdir(parents=True)
    (core / 'core_' / 'core_tool.py').write_text(
        'def core_tool():\n'
        '    """Do the core work.\n\n    Search: do core work."""\n',
        encoding='utf-8')
    monkeypatch.setattr(roots, 'TOOL_CATALOG_ROOT', core)
    monkeypatch.setattr(outcome_match, 'outcome_match_pool_root_allowed', lambda root: False)
    git = ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.com']
    subprocess.run(git + ['init', '-q', str(repo)], check=True)
    # The branch starts without the main checkout's later tool.
    subprocess.run(git + ['-C', str(repo), 'add', '.clacoto'], check=True)
    subprocess.run(git + ['-C', str(repo), 'commit', '--allow-empty', '-qm', 'store'],
                   check=True)
    worktree = tmp_path / 'branch-wt'
    subprocess.run(git + ['-C', str(repo), 'worktree', 'add', '-q', '-b', 'feature',
                          str(worktree)], check=True)
    (repo / 'src' / 'new_').mkdir(parents=True)
    (repo / 'src' / 'new_' / 'new_tool.py').write_text(
        'def new_tool():\n'
        '    """Do the new work.\n\n    Search: do new work."""\n',
        encoding='utf-8')
    query = 'fuzzle the main checkout widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(repo, intent, _record(
        do='cct new_.new_tool "<query>"', queries=[query]))
    monkeypatch.chdir(worktree)
    assert um.tool_usage_memory_forget_gone(worktree) == []
    assert store.outcome_store_trusted_one(repo, intent) is not None


def test_edit_replaces_the_phrase_and_keeps_the_steps(proj):
    """Edit writes the new Outcome phrase; Kind, Do and the query keys stay as they were."""
    query = 'fuzzle the quokka widget'
    intent = outcome_intent_id(query)
    store.outcome_store_trusted_save(proj, intent, _record(queries=[query]))
    out = um.tool_usage_memory_edit(intent, 'Fuzzle the quokka widget properly')
    assert out['ok'] is True and out['path'].endswith(f'{intent}.json')
    data = store.outcome_store_trusted_one(proj, intent)
    assert data['outcome'] == 'Fuzzle the quokka widget properly'
    assert data['do'] == ['cct acme_.acme_widget "<query>"'] and data['queries'] == [query]


def test_edit_refuses_an_empty_phrase(proj):
    """No new phrase — nothing is written."""
    intent = outcome_intent_id('fuzzle the quokka widget')
    store.outcome_store_trusted_save(proj, intent, _record())
    out = um.tool_usage_memory_edit(intent, '   ')
    assert out['ok'] is False and 'no new Outcome phrase' in out['message']
    assert store.outcome_store_trusted_one(proj, intent)['outcome'] == 'Render the widget carousel'


def test_edit_refuses_a_phrase_that_does_not_lint(proj):
    """A non-English or overlong phrase is a STOP lint finding — the record is not rewritten."""
    intent = outcome_intent_id('fuzzle the quokka widget')
    store.outcome_store_trusted_save(proj, intent, _record())
    for bad in ('Фуззлить виджет_quokka', 'x' * 81):  # cyrillic-key: non-English phrase the English-only Outcome lint must reject
        out = um.tool_usage_memory_edit(intent, bad)
        assert out['ok'] is False and 'does not lint' in out['message'], bad
    assert store.outcome_store_trusted_one(proj, intent)['outcome'] == 'Render the widget carousel'


def test_edit_refuses_an_absent_record_or_a_malformed_id(proj):
    """The edit guards mirror the forget ones: id shape first, then the record's presence."""
    assert 'not a memory record id' in um.tool_usage_memory_edit('nope', 'New phrase')['message']
    out = um.tool_usage_memory_edit('0' * 16, 'New phrase')
    assert out['ok'] is False and 'no memory record' in out['message']


def _record(kind='other-tool', do='cct acme_.acme_widget "<query>"',
            outcome='Render the widget carousel', avoid='', queries=None, look=()):
    return OutcomeRecord(outcome=outcome, kind=kind, do=[do] if do else [], look=list(look),
                         avoid=avoid, guard='',
                         queries=queries or ['render a widget by name'])


def _bases(proj):
    return [{'base': proj / 'src', 'tag': 'project', 'default': False,
             'records': tool_catalog(proj / 'src')}]


def _feed(proj, light=False, inventory=None):
    return tool_usage_decisions([], inventory or [], [], {}, now=NOW, days=0, light=light)


def _create_for(proj, intent):
    """The memory create decision of this intent from a full report feed."""
    report = _feed(proj, light=True)
    row = [d for d in _by_kind(report, TOOL_USAGE_DECISION_CREATE)
           if (d.get('memory') or {}).get('intent') == intent]
    assert len(row) == 1, f'no single create decision for {intent}: {row}'
    return row[0]


def _by_kind(report, kind):
    return [d for d in report['decisions'] if d['kind'] == kind]
