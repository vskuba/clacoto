"""Tests for the outcome draft lifecycle: the auto-capture per classifier kind, the masked Do argv
and Look paths from the window, worked/rc, promotion by repetition, demotion on drift, the show
check (once-only, ceiling, silence), --note confirmation, explicit retro drafts, the journal events,
the worktree-writes-main rule, the prompt-closed window and the incremental watermark."""
import json
import os
import subprocess

import pytest

from clacoto.tool_.outcome import outcome_draft as D
from clacoto.tool_.outcome import outcome_store as S
from clacoto.tool_.outcome.outcome import outcome_from_retro, outcome_intent_id
from clacoto.tool_.tool_find_outcome_test import _ts, _use
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now

NOW = tool_stable_test_clock_now()
_GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME='vskuba', GIT_AUTHOR_EMAIL='vskuba@users.noreply.github.com',
                GIT_COMMITTER_NAME='vskuba', GIT_COMMITTER_EMAIL='vskuba@users.noreply.github.com')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A temp git project with a `.clacoto/demo_` catalog tool; the session stands in it."""
    main = tmp_path / 'main'
    (main / '.clacoto' / 'demo_').mkdir(parents=True)
    (main / '.clacoto' / 'demo_' / 'demo_tool.py').write_text(
        '"""A demo tool."""\n\n\ndef demo_tool_run():\n    """Run the demo."""\n', encoding='utf-8')
    (main / 'README.md').write_text('# demo\n', encoding='utf-8')
    _git(main, 'init', '-q')
    _git(main, 'add', '.')
    _git(main, 'commit', '-qm', 'init')
    monkeypatch.chdir(main)
    return main


@pytest.fixture
def transcripts(tmp_path, monkeypatch):
    """Point the transcript index at a temp projects tree; a writer for one session file."""
    root = tmp_path / 'projects'
    monkeypatch.setattr('clacoto.claude_.session.claude_session_transcript.CLAUDE_SESSION_TRANSCRIPT_ROOT',
                        str(root))
    folder = root / '-home-user-proj'
    folder.mkdir(parents=True)

    def write(sid, rows):
        path = folder / (sid + '.jsonl')
        with open(path, 'w', encoding='utf-8') as out:
            for row in rows:
                out.write(json.dumps(row) + '\n')
        return str(path)

    return write


def test_refresh_large_transcript_draft(repo, transcripts):
    """A long real-size transcript still yields the window's Do/Look on cold and warm passes."""
    rows = [_use('Read', NOW - 9000 + i // 20,
                 {'file_path': '/p/old-%d.md' % i, 'padding': 'x' * 240})
            for i in range(4000)]
    rows += [_use('Bash', NOW - 1990,
                  {'command': 'cd /x && cct demo_.demo_tool resend 550e8400-e29b-41d4-a716-446655440000'}),
             _use('Read', NOW - 1985, {'file_path': str(repo / 'README.md')})]
    path = transcripts('s1', rows)
    assert os.path.getsize(path) > 500_000
    events = [_find('resend callback', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1980)]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 1
    state = S.outcome_store_local_load(repo, outcome_intent_id('resend callback'))
    assert state['record']['do'] == ['cct demo_.demo_tool resend <uuid>']
    assert state['record']['look'] == ['README.md']
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 0    # watermark advanced


def test_refresh_used_draft(repo):
    """A found tool that ran → a tool draft, Do names the tool, worked, finalized when the window closed."""
    intent = outcome_intent_id('demo stats')
    events = [_find('demo stats', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990)]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 1
    state = S.outcome_store_local_load(repo, intent)
    assert state['record']['kind'] == 'tool'
    assert state['record']['do'] == ['cct demo_.demo_tool']
    assert state['worked'] is True and state['final'] is True


def test_refresh_other_draft_avoid(repo):
    """A different same-namespace tool → other-tool, Avoid names the offered tool."""
    events = [_find('demo stats', NOW - 2000, repo, hits=['clacoto.demo_.demo_tool']),
              _run('clacoto.demo_.demo_other', NOW - 1990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    state = S.outcome_store_local_load(repo, outcome_intent_id('demo stats'))
    assert state['record']['kind'] == 'other-tool'
    assert 'demo_.demo_tool' in state['record']['avoid']


def test_an_unclear_search_is_asked_about_once_and_is_no_answer_by_itself(repo):
    """The tool is not known → one question naming what ran; only the agent's note makes a record."""
    events = [_find('demo stats', NOW - 2000, repo, hits=[]), _run('clacoto.whatsapp_.send', NOW - 1990)]
    assert D.outcome_draft_refresh(root=repo, now=NOW - 1980, events=events) == 0    # the window is still open
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 1
    intent = outcome_intent_id('demo stats')
    assert S.outcome_store_local_load(repo, intent)['record'] == {} and S.outcome_store_trusted_load(repo) == {}
    assert D.outcome_draft_show(root=repo, session='other') == []
    line, = D.outcome_draft_show(root=repo, session='s1')
    assert line == ('Which tool solved "demo stats"? Ran after the search: whatsapp_.send. Name it:\n'
                    '  cct find --note \'demo stats\' "Kind: tool" "Do: cct <tool>"')
    assert D.outcome_draft_show(root=repo, session='s1') == []
    again = [_find('demo stats', NOW - 1000, repo, hits=[]), _run('clacoto.whatsapp_.send', NOW - 990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=again)
    assert D.outcome_draft_show(root=repo, session='s1') == []                       # asked once, not every time
    ok, text = D.outcome_draft_note('demo stats', 'Outcome: count by hand\nKind: shell\nDo: count the rows', root=repo)
    assert ok, text
    assert S.outcome_store_trusted_load(repo)[intent]


@pytest.mark.parametrize('fields', [('Kind: tool', 'Do: cct demo_.demo_tool'), ('Kind: own-code', 'Do: scripts/count.py')])
def test_the_answers_the_question_offers_are_accepted(repo, fields):
    """Every form the question prints makes a trusted record as it stands, without an Outcome field."""
    ok, text = D.outcome_draft_note('demo stats', '\n'.join(fields), root=repo)
    assert ok, text
    record = S.outcome_store_trusted_load(repo)[outcome_intent_id('demo stats')]
    record = record.to_dict() if hasattr(record, 'to_dict') else record.get('record', record)
    assert record['kind'] == fields[0].split(': ')[1] and record['do'] == [fields[1].split(': ')[1]]


def test_refresh_nothing_skips(repo):
    """A search nothing followed drafts nothing; the watermark still advances past it."""
    events = [_find('demo stats', NOW - 2000, repo, hits=[])]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 0
    assert S.outcome_store_local_list(repo) == {}


def test_refresh_do_argv_masked_and_look(repo, transcripts):
    """The window's Bash argv is masked to placeholders; the Read paths become Look (repo-relative)."""
    transcripts('s1', [
        _use('Bash', NOW - 1990, {'command': 'cd /x && cct demo_.demo_tool resend 550e8400-e29b-41d4-a716-446655440000 --env stage'}),
        _use('Read', NOW - 1985, {'file_path': str(repo / 'README.md')}),
    ])
    events = [_find('resend callback', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1980)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    state = S.outcome_store_local_load(repo, outcome_intent_id('resend callback'))
    assert state['record']['do'] == ['cct demo_.demo_tool resend <uuid> --env stage']
    assert state['record']['look'] == ['README.md']
    assert '550e8400' not in json.dumps(state)


def test_refresh_words_kinds(repo, transcripts):
    """No tool ran → the transcript category drafts a words-only Do (own-code/shell/web/subagent/answer)."""
    cases = [([_use('Edit', NOW - 1990)], 'own-code'),
             ([_use('Bash', NOW - 1990, {'command': 'git status'})], 'shell'),
             ([_use('WebFetch', NOW - 1990)], 'web'),
             ([_use('Agent', NOW - 1990)], 'subagent')]
    for i, (rows, kind) in enumerate(cases):
        transcripts('s1', rows)
        events = [_find(f'task {kind}', NOW - 2300 + i * 100, repo, hits=[])]
        D.outcome_draft_refresh(root=repo, now=NOW, events=events)
        state = S.outcome_store_local_load(repo, outcome_intent_id(f'task {kind}'))
        assert state['record']['kind'] == kind, kind
        assert state['record']['do'] and 'cct' not in state['record']['do'][0]


def test_refresh_failed_run_not_worked(repo):
    """A non-zero rc of the used tool → worked False (no promotion on a failure)."""
    events = [_find('demo stats', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990, rc=1)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    state = S.outcome_store_local_load(repo, outcome_intent_id('demo stats'))
    assert state['worked'] is False


def test_promotion_two_identical(repo, tmp_path, monkeypatch):
    """Two identical successful drafts of one intent → a trusted record; memory.draft then memory.trusted."""
    journal = _journal(monkeypatch, tmp_path)
    intent = outcome_intent_id('demo stats')
    events = [_find('demo stats', NOW - 5000, repo), _run('clacoto.demo_.demo_tool', NOW - 4990),
              _find('demo stats', NOW - 4000, repo), _run('clacoto.demo_.demo_tool', NOW - 3990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    trusted = S.outcome_store_trusted_one(repo, intent)
    assert trusted is not None and trusted['kind'] == 'tool'
    assert S.outcome_store_local_load(repo, intent)['repeats'] == 2
    rows = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    kinds = [row['kind'] for row in rows]
    assert 'memory.draft' in kinds and 'memory.trusted' in kinds
    # B3: the project and cwd are attributed at WRITE time, not left for the stats to guess.
    for row in rows:
        assert row['project'] == repo.resolve().name
        assert row['cwd'] == str(repo.resolve())


def test_demotion_last_three_differ(repo, tmp_path, monkeypatch):
    """A trusted record is demoted when the last three finalized drafts all differ from it."""
    journal = _journal(monkeypatch, tmp_path)
    intent = outcome_intent_id('demo stats')
    events = [_find('demo stats', NOW - 9000, repo), _run('clacoto.demo_.demo_tool', NOW - 8990),
              _find('demo stats', NOW - 8000, repo), _run('clacoto.demo_.demo_tool', NOW - 7990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    assert S.outcome_store_trusted_one(repo, intent) is not None
    for i, mod in enumerate(['clacoto.demo_.demo_a', 'clacoto.demo_.demo_b', 'clacoto.demo_.demo_c']):
        t = NOW - 1200 + i * 100
        events += [_find('demo stats', t, repo), _run(mod, t + 1)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    assert S.outcome_store_trusted_one(repo, intent) is None
    assert 'memory.demoted' in _kinds(journal)


def test_show_once_only_ceiling_and_silence(repo, transcripts):
    """Show: one line per new non-tool draft, at most three, once only; tool/trusted drafts are silent."""
    for i, query in enumerate(['alpha task', 'beta task', 'gamma task', 'delta task']):
        transcripts('s1', [_use('Edit', NOW - 1990)])
        events = [_find(query, NOW - 2300 + i * 100, repo, hits=[])]
        D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    lines = D.outcome_draft_show(root=repo)
    assert len(lines) == D.OUTCOME_DRAFT_SHOW_MAX == 3
    assert all('cct find --note' in line for line in lines)
    rest = D.outcome_draft_show(root=repo)                   # the fourth rides the next Stop
    assert len(rest) == 1
    assert D.outcome_draft_show(root=repo) == []             # every draft shown once only
    # a used (tool) draft is silent
    events = [_find('demo stats', NOW - 1000, repo), _run('clacoto.demo_.demo_tool', NOW - 990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    assert all('demo stats' not in line for line in D.outcome_draft_show(root=repo))


def test_note_confirms_and_lints(repo, tmp_path, monkeypatch):
    """--note merges fields, writes a trusted record on a clean lint, and refuses a STOP."""
    journal = _journal(monkeypatch, tmp_path)
    ok, text = D.outcome_draft_note('a fresh task', 'Outcome: Do a fresh thing\nKind: answer-only', root=repo)
    assert ok and 'Trusted record written' in text
    assert S.outcome_store_trusted_one(repo, outcome_intent_id('a fresh task'))['kind'] == 'answer-only'
    assert 'memory.trusted' in _kinds(journal)
    bad, why = D.outcome_draft_note('another', 'Outcome: x\nKind: nonsense', root=repo)
    assert not bad and 'STOP' in why
    assert S.outcome_store_trusted_one(repo, outcome_intent_id('another')) is None


def test_note_corrects_existing_draft(repo):
    """A note over an auto draft corrects its fields and confirms it."""
    events = [_find('demo stats', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    ok, _ = D.outcome_draft_note('demo stats', 'Outcome: Show the demo stats\nGuard: only on stage', root=repo)
    assert ok
    trusted = S.outcome_store_trusted_one(repo, outcome_intent_id('demo stats'))
    assert trusted['outcome'] == 'Show the demo stats' and trusted['guard'] == 'only on stage'


def test_note_no_project(tmp_path):
    """No .clacoto/ project — the note explains and writes nothing."""
    ok, why = D.outcome_draft_note('x', 'Outcome: y', root=tmp_path / 'bare')
    assert not ok and 'no .clacoto/' in why


def test_explicit_draft_promotes_at_once(repo, tmp_path, monkeypatch):
    """Item (fix 4, law 21.12.2026): a stated MAIN-SESSION outcome is trusted at its first statement
    — the lint checks it. (A card's retro statement is not this bar: see the retro tests below.)"""
    journal = _journal(monkeypatch, tmp_path)
    record = {'outcome': 'Capture a screen', 'kind': 'own-code', 'do': ['wrote a helper by hand'],
              'look': [], 'avoid': '', 'guard': ''}
    first = D.outcome_draft_explicit(repo, 'capture a screen', record, source='stated')
    assert first
    trusted = S.outcome_store_trusted_one(repo, first)
    assert trusted is not None and trusted['kind'] == 'own-code'
    state = S.outcome_store_local_load(repo, first)
    assert state['repeats'] == 1 and state['source'] == 'stated' and state['trust'] == 'stated'
    bad = D.outcome_draft_explicit(repo, 'broken claim',
                                   {'outcome': 'Do the broken claim', 'kind': 'nonsense',
                                    'do': ['by hand'], 'look': [], 'avoid': '', 'guard': ''},
                                   source='stated')
    assert bad and S.outcome_store_trusted_one(repo, bad) is None
    # one event per statement: a promoted statement journals `memory.trusted`, a STOPped one — `memory.draft`
    assert _kinds(journal) == ['memory.trusted', 'memory.draft']


def test_stated_restatement_replaces_the_trusted_record(repo):
    """A corrected statement of the same intent replaces the trusted record it wrote before."""
    record = {'outcome': 'Capture a screen', 'kind': 'own-code', 'do': ['wrote a helper by hand'],
              'look': [], 'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, 'capture a screen', record, source='stated')
    assert S.outcome_store_trusted_one(repo, intent)['outcome'] == 'Capture a screen'
    corrected = {'outcome': 'Grab the window image', 'kind': 'own-code',
                 'do': ['used the screenshot helper'], 'look': [], 'avoid': '', 'guard': ''}
    again = D.outcome_draft_explicit(repo, 'capture a screen', corrected, source='stated')
    assert again == intent
    trusted = S.outcome_store_trusted_one(repo, intent)
    assert trusted['outcome'] == 'Grab the window image'
    assert trusted['do'] == ['used the screenshot helper']


def test_auto_capture_does_not_replace_a_stated_record(repo):
    """The classifier's words are an inference: a later auto draft never overwrites a stated record
    and loses the stated provenance — only the solver's own restatement (or --note) heals it."""
    record = {'outcome': 'Capture a screen', 'kind': 'own-code', 'do': ['wrote a helper by hand'],
              'look': [], 'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, 'capture a screen', record, source='stated')
    assert S.outcome_store_trusted_one(repo, intent) is not None
    events = [_find('capture a screen', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    trusted = S.outcome_store_trusted_one(repo, intent)
    assert trusted['outcome'] == 'Capture a screen'            # the stated words still stand
    state = S.outcome_store_local_load(repo, intent)
    assert state['source'] == 'auto'                           # the stated bar is not inherited
    assert state['record']['kind'] != 'own-code'               # the draft now holds the inferred record


def test_stated_record_demotes_on_drift(repo, tmp_path, monkeypatch):
    """A trusted-by-statement record still answers to the drift law: four differing inferred
    finals (the last three all away from it) pull it down."""
    journal = _journal(monkeypatch, tmp_path)
    record = {'outcome': 'Capture a screen', 'kind': 'own-code', 'do': ['wrote a helper by hand'],
              'look': [], 'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, 'capture a screen', record, source='stated')
    assert S.outcome_store_trusted_one(repo, intent) is not None
    events = []
    for i, mod in enumerate(['clacoto.demo_.demo_a', 'clacoto.demo_.demo_b',
                             'clacoto.demo_.demo_c', 'clacoto.demo_.demo_d']):
        t = NOW - 1200 + i * 100
        events += [_find('capture a screen', t, repo), _run(mod, t + 1)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    assert S.outcome_store_trusted_one(repo, intent) is None
    assert 'memory.demoted' in _kinds(journal)


def test_refresh_skips_probe_and_card_searches(repo):
    """Item 3: a probe / bench / smoke / DSH-card search is synthetic, not a person's intent — it
    drafts nothing (the layer's one live-work rule `tool_usage_event_live`), so a card's scratch
    searches never become the orchestrator's drafts. A live search of a real session still drafts."""
    probe = dict(_find('probe query', NOW - 2000, repo), synthetic=True, origin='probe')
    card = _find('card scratch', NOW - 1900, repo, session='continuous-abc123')
    worktree = dict(_find('worktree scratch', NOW - 1800, repo), synthetic=True, origin='dsh-worktree')
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=[probe, card, worktree]) == 0
    assert S.outcome_store_local_list(repo) == {}
    assert D.outcome_draft_refresh(root=repo, now=NOW,
                                   events=[_find('demo stats', NOW - 1000, repo),
                                           _run('clacoto.demo_.demo_tool', NOW - 990)]) == 1


def test_retro_draft_stays_with_its_card(repo):
    """Item 3: a retro statement carries its card's session — shown only under that card, never to
    the orchestrator; a session-less retro draft (a legacy card statement) is never shown at all.
    (Since 21.12.2026 a retro draft stays an unconfirmed signal whatever it holds — fix 4's
    stated-at-once bar moved to main-session statements only; this one breaks `kind_unknown` too.)"""
    record = {'outcome': 'Retry the payment callback', 'kind': 'nonsense', 'do': [],
              'look': [], 'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, 'retry payment callback', record,
                                      source='retro', session='continuous-card9')
    assert intent
    assert S.outcome_store_local_load(repo, intent)['session'] == 'continuous-card9'
    assert D.outcome_draft_show(root=repo, session='orchestrator-uuid') == []   # not the orchestrator's
    assert D.outcome_draft_show(root=repo, session='continuous-card9')          # the card's own hook
    # a legacy session-less retro draft is never shown — owner unknown, never the orchestrator's
    D.outcome_draft_explicit(repo, 'legacy helper', record, source='retro')
    assert D.outcome_draft_show(root=repo, session='orchestrator-uuid') == []
    assert D.outcome_draft_show(root=repo) == []                                # even in "every draft" mode


def test_from_retro_carries_the_card_session(repo):
    """Item 3: outcome_from_retro hands the card's id onto every draft it records, so none of them
    blocks the orchestrator's Stop hook."""
    ids = outcome_from_retro(repo, {'searched_not_found': [{'query': 'retry payment callback'}],
                                    'hand_written': [{'what': 'csv cleaner', 'where': 'h.py'}]},
                             session='continuous-card7')
    assert len(ids) == 2
    for intent in ids:
        assert S.outcome_store_local_load(repo, intent)['session'] == 'continuous-card7'
    assert D.outcome_draft_show(root=repo, session='orchestrator') == []


def test_retro_not_found_never_becomes_trusted(repo):
    """Lead 21.12.2026: a searched_not_found retro entry is decisions signal, never a trusted
    committed record — the own-code variant and the empty answer-only one, however often it repeats."""
    retro = {'searched_not_found': [
        {'query': 'alert watch loop script scheduled'},
        {'query': 'transcript scanner pair stderr window',
         'what_i_did_instead': 'transcript scanner pairing tool_use commands with tool_result stderr'}]}
    ids = outcome_from_retro(repo, retro)
    assert len(ids) == 2
    for intent in ids:
        assert S.outcome_store_trusted_one(repo, intent) is None
        state = S.outcome_store_local_load(repo, intent)
        assert state['signal'] is True and state['repeats'] == 1
        assert not (repo / '.clacoto' / 'memory' / f'{intent}.json').exists()   # committed memory stays clean
    outcome_from_retro(repo, {'searched_not_found': [{'query': 'alert watch loop script scheduled'}]})
    state = S.outcome_store_local_load(repo, ids[0])
    assert state['repeats'] == 2                       # the repeats still count for the decisions feed
    assert S.outcome_store_trusted_one(repo, ids[0]) is None


def test_retro_hand_written_never_becomes_trusted(repo):
    """Lead's law 21.12.2026 (the stray bf3733ce): a retro `hand_written` entry is decisions signal
    too — however clean it lints and however often it repeats, it never commits by itself. The
    paths that commit the intent stay: a `--note`, a main-session statement, real-search repeats."""
    (repo / 'scripts').mkdir(parents=True)
    (repo / 'scripts' / 'csv_clean.py').write_text('def clean():\n    """Clean a csv."""\n', encoding='utf-8')
    retro = {'hand_written': [{'what': 'csv cleaner for the export fix',
                               'where': 'scripts/csv_clean.py'}]}
    ids = outcome_from_retro(repo, retro)
    intent = outcome_intent_id('csv cleaner for the export fix')
    assert ids == [intent]
    assert S.outcome_store_trusted_one(repo, intent) is None
    assert not (repo / '.clacoto' / 'memory' / f'{intent}.json').exists()
    state = S.outcome_store_local_load(repo, intent)
    assert state['signal'] is True and state['source'] == 'retro'
    outcome_from_retro(repo, retro)                        # a restatement: repeats count, never trust
    state = S.outcome_store_local_load(repo, intent)
    assert state['repeats'] == 2 and S.outcome_store_trusted_one(repo, intent) is None
    ok, _ = D.outcome_draft_note('csv cleaner for the export fix',
                                 'Outcome: Clean a csv for the export fix\nKind: own-code\n'
                                 'Do: ran the cleaner helper\nLook: scripts/csv_clean.py', root=repo)
    assert ok and S.outcome_store_trusted_one(repo, intent) is not None   # the human path is intact


def test_stray_retro_replay_commits_nothing(repo):
    """The exact 20.12.2026 retro replay (the four strays found in a consumer's committed memory):
    none of the four intent ids may land a committed file — the `hand_written` entry names a code
    identifier as its query, the three `searched_not_found` ones are not-found signals."""
    (repo / '.clacoto' / 'tools' / 'consumer_').mkdir(parents=True)
    (repo / '.clacoto' / 'tools' / 'consumer_' / 'consumer_watch.py').write_text(
        '"""A demo tool."""\n\n\ndef consumer_watch_run():\n    """Watch."""\n', encoding='utf-8')
    retro = {'searched_not_found': [
                 {'query': 'alert watch loop script scheduled'},
                 {'query': 'tool.run events stderr tail args shape journal'},
                 {'query': 'transcript scanner pairing tool_use commands with tool_result stderr '
                            'for a time window',
                  'what_i_did_instead': 'transcript scanner pairing tool_use commands with '
                                        'tool_result stderr for a time window'}],
             'hand_written': [{'what': '_is_auth_401 text probe reusing logs_auth._HTTP_401_RE',
                               'where': '.clacoto/tools/consumer_/consumer_watch.py'}]}
    ids = outcome_from_retro(repo, retro, session='continuous-card')
    # the same intents the strays were committed under (their on-disk ids, evidence 20.12.2026)
    assert ids == ['eb885640851e4726', '3ffb0e2d4a55db9a', '8c2ab0e3b7ab20db', 'bf3733ce40431caa']
    for intent in ids:
        assert S.outcome_store_trusted_one(repo, intent) is None
        assert not (repo / '.clacoto' / 'memory' / f'{intent}.json').exists()
        assert S.outcome_store_local_load(repo, intent)['signal'] is True


def test_code_shaped_query_is_refused_at_the_stated_bar(repo):
    """A query that is not a natural-language need (identifier- or path-shaped) never commits by an
    automatic bar — even under the stated bar with a content-complete, lint-clean record. A human
    `--note` is the solver's own word and still commits."""
    claim = {'outcome': 'Probe a 401 auth line in text', 'kind': 'own-code',
             'do': ['matched the line against the auth log regex'], 'look': [],
             'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, '_is_auth_401 probe reuses logs_auth._HTTP_401_RE',
                                      claim, source='stated')
    assert intent and S.outcome_store_trusted_one(repo, intent) is None
    again = D.outcome_draft_explicit(repo, 'src/clacoto/tool_/outcome/outcome.py lint', claim,
                                     source='stated')
    assert again and S.outcome_store_trusted_one(repo, again) is None   # a path-shaped query too
    ok, _ = D.outcome_draft_note('_is_auth_401 probe reuses logs_auth._HTTP_401_RE',
                                 'Outcome: Probe a 401 auth line in text\nKind: own-code\n'
                                 'Do: matched the line against the auth log regex', root=repo)
    assert ok and S.outcome_store_trusted_one(repo, intent) is not None


def test_empty_stated_claim_is_uncommittable(repo):
    """A stated answer-only/own-code record with no Do and no Look is the query re-cased: a
    machine-local draft at most, even without the signal mark — the settle floor under the bar."""
    empty = {'outcome': 'What does the flag mean', 'kind': 'answer-only', 'do': [], 'look': [],
             'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, 'what does the flag mean', empty, source='stated')
    assert intent and S.outcome_store_trusted_one(repo, intent) is None
    state = S.outcome_store_local_load(repo, intent)
    assert 'trust' not in state and 'signal' not in state        # the floor held on its own law
    filled = {'outcome': 'What does the flag mean', 'kind': 'answer-only',
              'do': ['read the argparse block in tool_find.py'], 'look': [], 'avoid': '', 'guard': ''}
    again = D.outcome_draft_explicit(repo, 'what does the flag mean', filled, source='stated')
    assert S.outcome_store_trusted_one(repo, again) is not None  # with content the stated law stands


def test_worktree_writes_main(repo, tmp_path):
    """A find whose cwd is a linked worktree drafts into the MAIN checkout's local store."""
    work = tmp_path / 'work'
    _git(repo, 'worktree', 'add', '-q', str(work))
    events = [_find('demo stats', NOW - 2000, work), _run('clacoto.demo_.demo_tool', NOW - 1990, cwd=str(work))]
    assert D.outcome_draft_refresh(root=work, now=NOW, events=events) == 1
    intent = outcome_intent_id('demo stats')
    assert S.outcome_store_local_load(repo, intent) is not None      # main has the draft
    assert not (work / '.clacoto' / 'memory').exists()               # the worktree has no store


def test_prompt_closes_window(repo):
    """An open window is finalized by a new user prompt of its session (prompt=True)."""
    events = [_find('demo stats', NOW - 10, repo), _run('clacoto.demo_.demo_tool', NOW - 5)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)        # window still open (gap)
    assert S.outcome_store_local_load(repo, outcome_intent_id('demo stats'))['final'] is False
    D.outcome_draft_refresh(root=repo, session='s1', prompt=True, now=NOW, events=events)
    assert S.outcome_store_local_load(repo, outcome_intent_id('demo stats'))['final'] is True


def test_watermark_incremental(repo):
    """A closed find is not re-drafted on the next pass; a new find of the intent is."""
    events = [_find('demo stats', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990)]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 1
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 0   # watermark past it
    events += [_find('demo stats', NOW - 1000, repo), _run('clacoto.demo_.demo_tool', NOW - 990)]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 1   # the new find only


def test_usage_off_disables_capture_and_show(repo, monkeypatch):
    """TOOL_USAGE_OFF=1 turns the auto capture and the show off; an explicit note still writes."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    events = [_find('demo stats', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990)]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 0
    assert D.outcome_draft_show(root=repo) == []
    ok, _ = D.outcome_draft_note('explicit task', 'Outcome: Do it\nKind: answer-only', root=repo)
    assert ok


def test_probe_and_bench_finds_skipped(repo):
    """Probe and bench finds are not people's searches — they draft nothing. The journal marks
    them `synthetic: true` with an `origin` at the source (`tool_usage_log`); the live-work rule
    excludes them by that marking, not by a bare `probe` field a real record never carries."""
    probe = _find('demo stats', NOW - 2000, repo)
    probe['synthetic'] = True
    probe['origin'] = 'probe'
    bench = _find('demo stats', NOW - 1900, repo)
    bench['synthetic'] = True
    bench['origin'] = 'bench'
    events = [probe, bench, _run('clacoto.demo_.demo_tool', NOW - 1890)]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 0


def test_cli_note_layer_entry(repo, capsys):
    """`python -m tool_.tool_find --note` writes the trusted record and exits 0; a STOP exits 1."""
    from clacoto.tool_.tool_find import tool_find_main
    with pytest.raises(SystemExit) as exc:
        tool_find_main(['--note', 'cli task', 'Outcome: Do the cli task', 'Kind: answer-only'])
    assert exc.value.code == 0
    assert 'Trusted record written' in capsys.readouterr().out
    assert S.outcome_store_trusted_one(repo, outcome_intent_id('cli task')) is not None
    with pytest.raises(SystemExit) as bad:
        tool_find_main(['--note', 'cli task', 'Kind: nonsense'])
    assert bad.value.code == 1


def test_cli_note_project_entry(repo, capsys):
    """The project CLI (`cct find --note`) carries the same confirmation route."""
    from pathlib import Path

    from clacoto.tool_.tool_find_project import ToolFindProject, tool_find_project_main

    class DemoFind(ToolFindProject):
        def roots(self):
            return [Path(repo) / '.clacoto']

    with pytest.raises(SystemExit) as exc:
        tool_find_project_main(DemoFind, ['--note', 'project task', 'Outcome: Do the project task', 'Kind: answer-only'])
    assert exc.value.code == 0
    assert S.outcome_store_trusted_one(repo, outcome_intent_id('project task')) is not None


def test_block_reason_and_once_only(repo):
    """The hook reason carries the draft line, the --note command and the confirm/skip instruction;
    the drafts are marked shown, so a second call is empty (once per draft). A retro draft belongs
    to its card (item 3) — the hook speaks under that card's own session, never the orchestrator's.
    (A retro statement is a signal draft since 21.12.2026 — never trusted by itself, always asked.)"""
    outcome_from_retro(repo, {'searched_not_found': [
        {'query': 'block task', 'what_i_did_instead': 'wrote a script by hand'}]},
        session='continuous-card1')
    reason = D.outcome_draft_block(root=repo, session='continuous-card1')
    assert 'block task' in reason and 'cct find --note' in reason
    assert 'skip' in reason and 'Never solved' in reason
    assert D.outcome_draft_block(root=repo, session='continuous-card1') == ''
    assert D.outcome_draft_block(root=repo, session='orchestrator-uuid') == ''   # never the orchestrator's


def test_block_empty_when_nothing_and_tool_silent(repo):
    """No draft — empty; a used (tool) draft is silent (the search settled it, nothing to confirm)."""
    assert D.outcome_draft_block(root=repo) == ''
    events = [_find('demo stats', NOW - 2000, repo), _run('clacoto.demo_.demo_tool', NOW - 1990)]
    D.outcome_draft_refresh(root=repo, now=NOW, events=events)
    assert D.outcome_draft_block(root=repo) == ''


def test_confirm_promotes_a_signal_draft_to_trusted_tool(repo):
    """A later real tool run confirms the searched_not_found need: kind tool, trusted, signal spent."""
    query = 'find the demo tool by intent'
    outcome_from_retro(repo, {'searched_not_found': [
        {'query': query, 'what_i_did_instead': 'wrote a script by hand'}]})
    intent = outcome_intent_id(query)
    assert S.outcome_store_trusted_one(repo, intent) is None
    assert D.outcome_confirm(query, 'demo_.demo_tool', root=repo) == intent
    record = S.outcome_store_trusted_one(repo, intent)
    assert record and record['kind'] == 'tool' and record['do'] == ['cct demo_.demo_tool']
    state = S.outcome_store_local_load(repo, intent)
    assert state['source'] == 'confirmed' and state.get('trust') == 'confirmed'
    assert not state.get('signal')


def test_retro_naming_the_solving_tool_confirms_itself(repo):
    """A retro line that already names the tool uses the same confirm seam instead of a stuck draft."""
    query = 'run the demo tool now'
    ids = outcome_from_retro(repo, {'searched_not_found': [
        {'query': query, 'what_i_did_instead': 'ran cct demo_.demo_tool by hand'}]})
    assert len(ids) == 1
    record = S.outcome_store_trusted_one(repo, ids[0])
    assert record and record['kind'] == 'tool'
    assert record['do'] == ['cct demo_.demo_tool']
    state = S.outcome_store_local_load(repo, ids[0])
    assert state['source'] == 'confirmed' and not state.get('signal')


def test_skip_marks_seen_not_trusted(repo, tmp_path, monkeypatch):
    """`skip` marks the draft shown without writing a trusted record; the hook is silent afterwards.
    (A retro statement is a signal draft since 21.12.2026 — never trusted by itself, stays a draft.)"""
    journal = _journal(monkeypatch, tmp_path)
    outcome_from_retro(repo, {'searched_not_found': [
        {'query': 'skip task', 'what_i_did_instead': 'wrote a script by hand'}]})
    intent = outcome_intent_id('skip task')
    ok, text = D.outcome_draft_note('skip task', 'skip', root=repo)
    assert ok and 'skip' in text.lower()
    assert S.outcome_store_local_load(repo, intent)['shown'] is True
    assert S.outcome_store_trusted_one(repo, intent) is None      # skipped, not trusted
    assert D.outcome_draft_block(root=repo) == ''
    assert 'memory.skipped' in _kinds(journal)                    # the answer is on record


def test_skip_case_insensitive_and_no_draft_noop(repo):
    """`SKIP` dismisses too; skipping a query with no draft is a harmless success."""
    outcome_from_retro(repo, {'searched_not_found': [{'query': 'upper task', 'what_i_did_instead': 'x'}]})
    ok, _ = D.outcome_draft_note('upper task', 'SKIP', root=repo)
    assert ok and S.outcome_store_local_load(repo, outcome_intent_id('upper task'))['shown'] is True
    ok, text = D.outcome_draft_note('never captured', 'skip', root=repo)
    assert ok and 'nothing to skip' in text.lower()


# ── the observation ledger (fix 2): the record remembers where and when it was seen ──


def test_ledger_spreads_statements_over_sessions_and_days(repo, monkeypatch):
    """Each finalized statement stamps the ledger; a same-day repeat refreshes, a new day appends."""
    import clacoto.tool_.outcome.outcome_base as B
    clock = [NOW]
    monkeypatch.setattr(B.time, 'time', lambda: clock[0])
    record = {'outcome': 'Export the invoice as a PDF', 'kind': 'own-code', 'do': [],
              'look': [], 'avoid': '', 'guard': ''}
    intent = D.outcome_draft_explicit(repo, 'export the invoice pdf', record,
                                      source='retro', session='card-a')
    assert intent
    clock[0] = NOW + 600                       # same session, same day: refreshes, never grows
    D.outcome_draft_explicit(repo, 'export the invoice pdf', record, source='retro',
                             session='card-a')
    clock[0] = NOW + 86400                     # the next day, a different card: a new episode
    D.outcome_draft_explicit(repo, 'export the invoice pdf', record, source='retro',
                             session='card-b')

    state = S.outcome_store_local_load(repo, intent)
    assert state['repeats'] == 3
    assert state['obs'] == [[NOW + 600, 'card-a'], [NOW + 86400, 'card-b']]


def test_ledger_records_find_moments_in_refresh(repo):
    """Auto-capture stamps the ledger with the FIND's moment and session, not the refresh time."""
    events = [_find('demo export', NOW - 2 * 86400, repo, session='s1'),
              _run('clacoto.demo_.demo_tool', NOW - 2 * 86400 + 10, session='s1')]
    assert D.outcome_draft_refresh(root=repo, now=NOW - 86400, events=events) == 1
    events = [_find('demo export', NOW - 86400 + 300, repo, session='s2'),
              _run('clacoto.demo_.demo_tool', NOW - 86400 + 310, session='s2')]
    assert D.outcome_draft_refresh(root=repo, now=NOW, events=events) == 1

    state = S.outcome_store_local_load(repo, outcome_intent_id('demo export'))
    assert [one[1] for one in state['obs']] == ['s1', 's2']
    assert state['obs'][0][0] == NOW - 2 * 86400      # the find's own stamp, not the processing time


def test_observe_repairs_caps_and_refuses_bad_stamps():
    """The ledger builder is failure-soft: garbage rebuilds, over-cap trims, bad stamps no-op."""
    import clacoto.tool_.outcome.outcome_base as B
    state = {'obs': 'not a list'}
    B.outcome_base_observe(state, session='c1', ts=NOW)
    assert state['obs'] == [[NOW, 'c1']]
    for index in range(40):                    # every stamp another day, another session
        B.outcome_base_observe(state, session=f'c{index % 3}', ts=NOW + 86400 * (index + 1))
    assert len(state['obs']) == B.OUTCOME_OBS_MAX
    assert state['obs'][-1] == [NOW + 86400 * 40, 'c0']
    broken = {'obs': [['nope', 'x'], [0, 'y'], 'junk']}
    B.outcome_base_observe(broken, session='c9', ts='not a number')
    assert broken['obs'] == [['nope', 'x'], [0, 'y'], 'junk']   # a bad stamp writes nothing


def test_journal_events_build_the_same_drafts_as_a_full_parse(repo, tmp_path, monkeypatch):
    """The drafts the windowed journal reader feeds equal the drafts a full parse of the files feeds.

    Search: draft content equals full parse, journal windowed read drafts equality, torn aged foreign lines
    """
    import time
    from clacoto.clacoto.clacoto_journal import clacoto_journal_legacy, clacoto_journal_merge
    from clacoto.tool_.tool_usage_journal import _usage_merge_key
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('CLACOTO_JOURNAL_READ', raising=False)
    journal = tmp_path / 'events.jsonl'
    legacy = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    now = time.time()

    def envelope(kind, t, payload):
        return json.dumps({'v': 1, 't': t, 'kind': kind, 'session': 's1', 'project': 'demo',
                           'cwd': str(repo), 'payload': payload})

    aged = tmp_path / 'events-20250101-000000.jsonl'              # rotated long before the window
    aged.write_text(envelope('tool.find', now - 5 * 86400,
                              {'query': 'an aged query', 'hits': ['demo_.demo_tool']}) + '\n',
                    encoding='utf-8')
    os.utime(aged, (now - 5 * 86400, now - 5 * 86400))
    journal.write_text('\n'.join([
        envelope('tool.find', now - 300, {'query': 'a demo tool to run',
                                          'hits': ['demo_.demo_tool'],
                                          'shown': ['demo_.demo_tool']}),
        envelope('tool.run', now - 240, {'name': 'demo_.demo_tool', 'rc': 0}),
        envelope('tool.find', now - 5 * 86400, {'query': 'an old query in a fresh file',
                                                'hits': ['demo_.demo_tool']}),
        envelope('tests.run', now - 100, {'name': 'foreign', 'rc': 0})]) + '\n'
        + envelope('tool.find', now - 60, {'query': 'a torn query', 'hits': ['demo_.demo_tool']})[:20],
        encoding='utf-8')
    legacy.write_text(json.dumps({'t': int(now - 5 * 86400), 'kind': 'find', 'project': 'demo',
                                  'query': 'a legacy aged query', 'hits': [], 'session': 's1'})
                      + '\n', encoding='utf-8')

    def snapshot(store_root):
        tree = {}
        for folder, _, files in os.walk(store_root / '.clacoto'):
            if 'demo_' in folder:
                continue
            for one in files:
                spot = os.path.join(folder, one)
                tree[os.path.relpath(spot, store_root)] = open(spot, 'rb').read()
        return tree

    since = now - 86400                                           # the naive reference: parse all
    envelopes = []
    for spot in [aged, journal]:
        for line in spot.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if (isinstance(event, dict) and event.get('t', 0) >= since
                    and str(event.get('kind') or '').startswith('tool.')):
                envelopes.append(event)
    legacy_rows = []
    for line in legacy.read_text(encoding='utf-8').splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('t', 0) >= since:
            legacy_rows.append(event)
    reference = clacoto_journal_merge(
        [r for r in (clacoto_journal_legacy(e) for e in envelopes) if r is not None],
        sorted(legacy_rows, key=lambda e: e.get('t', 0)), _usage_merge_key, slack=1)

    drafted = D.outcome_draft_refresh(root=repo, session='s1',
                                      now=now + 30)              # events=None: the reader's way
    first = snapshot(repo)
    import shutil
    shutil.rmtree(repo / '.clacoto' / 'memory', ignore_errors=True)
    by_full = D.outcome_draft_refresh(root=repo, session='s1', now=now + 30,
                                      events=reference)
    assert drafted == by_full and drafted >= 1
    second = snapshot(repo)
    assert second == first, {spot: (first.get(spot), second.get(spot))
                             for spot in set(first) | set(second)
                             if first.get(spot) != second.get(spot)}  # byte for byte, same drafts


def _find(query, t, cwd, hits=None, session='s1'):
    hits = hits if hits is not None else ['clacoto.demo_.demo_tool']
    return {'kind': 'find', 'query': query, 't': t, 'session': session,
            'cwd': str(cwd), 'hits': hits, 'shown': hits}


def _run(name, t, rc=0, session='s1', cwd=''):
    return {'kind': 'run', 'name': name, 't': t, 'session': session, 'rc': rc, 'cwd': cwd}


def _journal(monkeypatch, tmp_path):
    path = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(path))
    return path


def _kinds(path):
    if not path.is_file():
        return []
    return [json.loads(line)['kind'] for line in path.read_text(encoding='utf-8').splitlines()]


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, env=_GIT_ENV,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
