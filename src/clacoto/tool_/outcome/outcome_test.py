"""Tests for the outcome record: shape, render, intent identity, placeholders, note parsing,
the lint's STOP/LOOK cases and the retro-to-draft bridge."""
import pytest

from clacoto.tool_.outcome import outcome as M


@pytest.fixture
def project(tmp_path):
    """A temp project with a `.clacoto/` namespace tool and a Look file the lint can resolve."""
    (tmp_path / '.clacoto' / 'demo_').mkdir(parents=True)
    (tmp_path / '.clacoto' / 'demo_' / 'demo_tool.py').write_text(
        '"""A demo tool."""\n\n\ndef demo_tool_run():\n    """Run the demo."""\n', encoding='utf-8')
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / 'guide.md').write_text('# Guide\n', encoding='utf-8')
    return tmp_path


def test_record_normalizes_and_round_trips():
    """Construction strips, dedupes and caps; to_dict/from_dict keep the pattern fields."""
    record = M.OutcomeRecord(outcome='  Do it  ', kind=' tool ', do=[' a ', 'a', 'b', ''],
                             look=[' x ', 'x'], queries=['q', 'q', 'r'])
    assert record.outcome == 'Do it' and record.kind == 'tool'
    assert record.do == ['a', 'b'] and record.look == ['x'] and record.queries == ['q', 'r']
    again = M.OutcomeRecord.from_dict(record.to_dict())
    assert again.to_dict() == record.to_dict()
    assert M.OutcomeRecord.from_dict(None).outcome == ''      # a broken input never raises


def test_queries_capped():
    """At most OUTCOME_QUERIES_MAX wordings ride as match keys."""
    record = M.OutcomeRecord(queries=[f'q{i}' for i in range(20)])
    assert len(record.queries) == M.OUTCOME_QUERIES_MAX


def test_render_full_block_and_alignment():
    """The block carries the six fields; extra Do/Look steps align under the first."""
    text = M.outcome_render(_clean(do=['cct demo_.demo_tool resend <uuid>', 'cct demo_.demo_tool verify <uuid>'],
                                   look=['docs/guide.md', 'docs/other.md']))
    lines = text.splitlines()
    assert lines[0] == 'Outcome: Resend a provider callback'
    assert lines[1] == 'Kind:    other-tool'
    assert lines[2].startswith('Do:      cct demo_.demo_tool resend')
    assert lines[3].startswith('         cct demo_.demo_tool verify')   # aligned continuation
    assert 'Avoid:   ' in text and 'Guard:   ' in text


def test_render_omits_empty_optional_fields():
    """An empty Avoid/Guard/Look leaves no line; queries are machine keys, never rendered."""
    text = M.outcome_render({'outcome': 'Do it', 'kind': 'answer-only', 'do': [],
                             'look': [], 'avoid': '', 'guard': '', 'queries': ['secret wording']})
    assert 'Avoid:' not in text and 'Guard:' not in text and 'Look:' not in text
    assert 'secret wording' not in text


def test_intent_id_stable_and_normalized():
    """One intent across wordings: tool_find's own tokens/stems converge the id; a different task differs."""
    assert M.outcome_intent_id('Resend callbacks') == M.outcome_intent_id('resend callback')
    assert M.outcome_intent_id('resend callback') != M.outcome_intent_id('send a message')
    assert len(M.outcome_intent_id('anything')) == 16
    assert M.outcome_query_norm('Resend callbacks') == M.outcome_query_norm('resend callback')


def test_phrase_english_capital_and_cut():
    """An English query is capitalized and cut at a word boundary to the phrase ceiling."""
    assert M.outcome_phrase('resend the callback') == 'Resend the callback'
    long = 'word ' * 40
    phrase = M.outcome_phrase(long)
    assert len(phrase) <= M.OUTCOME_PHRASE_MAX and not phrase.endswith(' ')


def test_phrase_cyrillic_translated():
    """A Cyrillic query is phrased through the translator (best effort; --note corrects the rest)."""
    phrase = M.outcome_phrase('отправить колбэк')  # cyrillic-key: a Cyrillic query the translator renders
    assert phrase and phrase[0].isupper() and len(phrase) <= M.OUTCOME_PHRASE_MAX


def test_placeholders_mask_values_keep_structure():
    """Values become named placeholders; module addresses, flags and subcommand words stay."""
    argv = ('cct provider_.provider_callback resend 550e8400-e29b-41d4-a716-446655440000 '
            '--env stage --url https://example.com/x --mail a@example.com --ip 192.0.2.1 '
            '--day 2024-01-02 --num 123456 --hash deadbeefdeadbeef')
    masked = M.outcome_placeholders(argv)
    assert 'provider_.provider_callback' in masked and '--env stage' in masked
    assert '<uuid>' in masked and '<url>' in masked and '<email>' in masked
    assert '<ip>' in masked and '<date>' in masked and '<id>' in masked and '<hash>' in masked
    assert '550e8400' not in masked and 'example.com' not in masked


def test_placeholders_quoted_span_and_path():
    """A quoted span with spaces becomes <text>; a path-like token becomes <path>."""
    assert M.outcome_placeholders('cct demo_.demo_tool run "hello world"') .endswith('<text>')
    assert '<path>' in M.outcome_placeholders('cct demo_.demo_tool run /var/log/app.log')


def test_note_fields_lines_bare_and_repeat():
    """Field lines parse; a bare text is Outcome; repeated Do/Look collect; an unknown field errors."""
    fields, err = M.outcome_note_fields('Outcome: Do it\nKind: tool\nDo: cct a.b run\nDo: cct a.b verify\nLook: x.md')
    assert err == ''
    assert fields['outcome'] == 'Do it' and fields['kind'] == 'tool'
    assert fields['do'] == ['cct a.b run', 'cct a.b verify'] and fields['look'] == ['x.md']
    bare, err2 = M.outcome_note_fields('just a phrase')
    assert err2 == '' and bare['outcome'] == 'just a phrase'
    _, err3 = M.outcome_note_fields('Bogus: value')
    assert 'unknown field' in err3


def test_lint_clean_record(project):
    """A well-formed record whose tool resolves and whose Look path exists is clean."""
    findings = M.outcome_lint(_clean(), root=project, roots=[project / '.clacoto'])
    assert findings == []


def test_lint_stop_cases(project):
    """Each broken pattern field is a STOP with its own kind."""
    base = [project / '.clacoto']
    cases = [
        (_clean(outcome=''), 'outcome_missing'),
        (_clean(outcome='x' * 90), 'outcome_long'),
        (_clean(kind='nonsense'), 'kind_unknown'),
        (_clean(do=[]), 'do_missing'),
        (_clean(do=['cct demo_.demo_tool a', 'cct demo_.demo_tool b',
                    'cct demo_.demo_tool c', 'cct demo_.demo_tool d']), 'do_count'),
        (_clean(do=['cct no_.such_tool run']), 'do_unknown'),
        (_clean(do=['cct demo_.demo_tool resend 550e8400-e29b-41d4-a716-446655440000']), 'do_value'),
        (_clean(kind='own-code', do=['cct demo_.demo_tool run']), 'do_body'),
        (_clean(look=['docs/missing.md']), 'look_path'),
        (_clean(look=['a.md', 'b.md', 'c.md', 'd.md']), 'look_count'),
        (_clean(outcome='сделать дело'), 'english'),  # cyrillic-key: a Cyrillic Outcome the English lint stops
        (_clean(outcome='card 4111111111111111'), 'secret'),
        (_clean(do=['cct demo_.demo_tool run <BadPlace>']), 'placeholder'),
    ]
    for record, kind in cases:
        kinds = {f['kind'] for f in _stops(M.outcome_lint(record, root=project, roots=base))}
        assert kind in kinds, (kind, kinds)


def test_lint_long_line_stop(project):
    """A rendered line over the ceiling is a STOP."""
    record = _clean(guard='g' * 250)
    assert 'line_long' in {f['kind'] for f in _stops(M.outcome_lint(record, root=project, roots=[project / '.clacoto']))}


def test_lint_look_cases(project):
    """A bare-name Look reference and a Do on an answer-only record are LOOK, not STOP."""
    base = [project / '.clacoto']
    assert 'look_name' in {f['kind'] for f in _looks(M.outcome_lint(_clean(look=['dashboard']), root=project, roots=base))}
    assert 'do_answer' in {f['kind'] for f in _looks(M.outcome_lint(
        {'outcome': 'Answered', 'kind': 'answer-only', 'do': ['said it'], 'look': []}, root=project, roots=base))}


def test_lint_default_roots_resolve_layer(tmp_path, monkeypatch):
    """With no explicit roots the lint resolves a layer catalog tool from the standing project."""
    monkeypatch.chdir(tmp_path)
    record = {'outcome': 'Show tool usage', 'kind': 'tool', 'do': ['cct tool_.tool_usage --days 7'],
              'look': [], 'avoid': '', 'guard': ''}
    assert _stops(M.outcome_lint(record, root=tmp_path)) == []


def test_from_retro_records_drafts(project):
    """searched_not_found and hand_written become own-code drafts; the ids come back."""
    retro = {'searched_not_found': [{'query': 'capture a screen', 'what_i_did_instead': 'wrote a helper by hand'}],
             'hand_written': [{'what': 'a frame differ', 'where': 'docs/guide.md'}]}
    ids = M.outcome_from_retro(project, retro)
    assert len(ids) == 2
    from clacoto.tool_.outcome import outcome_store as S
    first = S.outcome_store_local_load(project, ids[0])
    assert first['record']['kind'] == 'own-code' and first['source'] == 'retro'
    assert first['record']['do'] == ['wrote a helper by hand']
    second = S.outcome_store_local_load(project, ids[1])
    assert second['record']['look'] == ['docs/guide.md']


def test_from_retro_answer_only_and_noop(project, tmp_path):
    """Nothing done instead → answer-only; no .clacoto/ project → no drafts."""
    ids = M.outcome_from_retro(project, {'searched_not_found': [{'query': 'a thing'}]})
    from clacoto.tool_.outcome import outcome_store as S
    assert S.outcome_store_local_load(project, ids[0])['record']['kind'] == 'answer-only'
    assert M.outcome_from_retro(tmp_path / 'elsewhere', {'hand_written': [{'what': 'x'}]}) == []


def _clean(**over):
    record = {'outcome': 'Resend a provider callback', 'kind': 'other-tool',
              'do': ['cct demo_.demo_tool resend <uuid> --env stage'],
              'look': ['docs/guide.md'], 'avoid': 'demo_.other — offered, not used',
              'guard': 'prod only with --allow-prod', 'queries': ['resend callback']}
    record.update(over)
    return record


def _stops(findings):
    return [f for f in findings if f['level'] == 'stop']


def _looks(findings):
    return [f for f in findings if f['level'] == 'look']
