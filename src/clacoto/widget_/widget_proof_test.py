"""Tests of the widget sample proof: every rule has an invented hook that fails it.

Search: widget proof tests, invented hook samples, sample proof failures
"""

import json
from pathlib import Path

from clacoto.widget_.widget import Text, Widget
from clacoto.widget_.widget_proof import (WIDGET_PROOF_BLESS_ENV, widget_proof,
                                          widget_proof_prompt_matches)


def test_prompt_of_constant_lines_matches_the_same_text():
    """A prompt without gaps matches its own lines and nothing else."""
    assert widget_proof_prompt_matches(
        ['first line', 'second line'], 'first line\nsecond line') == (True, '')
    assert widget_proof_prompt_matches(['second line'], 'first line\nsecond line')[0] is False


def test_prompt_gap_stands_for_any_text_over_lines():
    """A `<snake_case>` gap takes any text: a word inside a line or whole extra lines."""
    ok, _bad = widget_proof_prompt_matches(
        ['the move touches <why>, and in the last hour'], 'the move touches code, and in the last hour')
    assert ok
    ok, _bad = widget_proof_prompt_matches(['A', '<more_lines>', 'B'], 'A\nx\n\ny\nB')
    assert ok


def test_prompt_gap_needs_at_least_one_character():
    """A gap never matches empty: the words around it must still be separated."""
    assert widget_proof_prompt_matches(['a<g>b'], 'azb') == (True, '')
    assert widget_proof_prompt_matches(['a<g>b'], 'ab')[0] is False
    assert widget_proof_prompt_matches(['a', '<g>', 'b'], 'a\nb')[0] is False


def test_prompt_words_that_look_like_gaps_still_match():
    """A text holding a literal `<query>` is matched: a gap swallows it, a literal keeps it."""
    ok, _bad = widget_proof_prompt_matches(
        ['ask: cct find "<query>" now'], 'ask: cct find "take a screenshot" now')
    assert ok
    ok, _bad = widget_proof_prompt_matches(['ask: cct find <query> now'], 'ask: cct find "<query>" now')
    assert ok


def test_prompt_mismatch_names_the_first_line_not_found():
    """The answer points at the first prompt line whose words cannot be placed in order."""
    matched, bad = widget_proof_prompt_matches(['one', 'two <x>', 'three'], 'one\ntwo zz\nfour')
    assert not matched and bad == 'three'
    matched, bad = widget_proof_prompt_matches(['head', '<body>', 'tail'], 'head\nbody only')
    assert not matched and bad == 'tail'


def test_prompt_end_before_the_text_names_no_line():
    """Every line found but the text runs past the end: a mismatch with an empty line."""
    assert widget_proof_prompt_matches(['one'], 'one\ntwo') == (False, '')


def test_prompt_scan_stays_fast_on_a_long_text():
    """A long note with repeated letters scans linearly, without a runaway backtrack."""
    prompt = ['start', '<a>', '<b>', '<c>', 'end']
    long_text = 'start\n' + 'ab' * 50000 + '\nx\ny\nend'
    assert widget_proof_prompt_matches(prompt, long_text)[0] is True
    assert widget_proof_prompt_matches(prompt, long_text.replace('\nend', '\nnope'))[0] is False


def test_the_invented_hooks_are_proven(tmp_path):
    """A speaking and a silent sample for each invented hook prove with no problem."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello')
    _write_silent(folder, 'demo')
    _write(folder, 'other_tone', {'state': 'tone', 'text': 'tone'}, 'tone')
    _write_silent(folder, 'other')
    assert widget_proof(folder, _widgets()) == []


def test_a_widget_state_must_match_the_file_name(tmp_path):
    """A widget that decides another state than its file name is a problem."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'wrong', 'text': 'hello'}, 'hello')
    _write_silent(folder, 'demo')
    problems = widget_proof(folder, _widgets())
    assert any('widget state' in one for one in problems)


def test_the_drawn_text_must_match_the_ans_byte_for_byte(tmp_path):
    """A changed draw against the approved .ans file is a problem."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello!')
    _write_silent(folder, 'demo')
    problems = widget_proof(folder, _widgets())
    assert any('drawn text differs' in one for one in problems)


def test_every_json_needs_its_ans_and_every_ans_needs_its_json(tmp_path):
    """A missing half of a speaking sample pair is reported in both directions."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello')
    (folder / 'demo_plain.ans').unlink()
    _write_silent(folder, 'demo')
    assert any('.json has no .ans' in one for one in widget_proof(folder, _widgets()))
    folder2 = _folder(tmp_path / 'second')
    _write_silent(folder2, 'demo')
    (folder2 / 'demo_plain.ans').write_text('hello', encoding='utf-8')
    problems = widget_proof(folder2, _widgets())
    assert any('.ans has no .json' in one for one in problems)
    assert any('hook has no speaking sample' in one for one in problems)


def test_a_file_of_an_unknown_hook_is_a_problem(tmp_path):
    """A sample file that no hook of the map owns is reported."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello')
    _write_silent(folder, 'demo')
    (folder / 'ghost_plain.json').write_text('{}', encoding='utf-8')
    (folder / 'ghost_plain.ans').write_text('', encoding='utf-8')
    problems = widget_proof(folder, _widgets())
    assert any('belongs to no hook' in one for one in problems)


def test_every_hook_needs_a_speaking_and_exactly_one_silent_sample(tmp_path):
    """A hook without a speaking sample or without its silent sample is reported."""
    folder = _folder(tmp_path)
    _write_silent(folder, 'demo')
    assert any('no speaking sample' in one for one in widget_proof(folder, _widgets()))
    folder2 = _folder(tmp_path / 'second')
    _write(folder2, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello')
    problems = widget_proof(folder2, _widgets())
    assert any('0 silent samples' in one for one in problems)
    _write_silent(folder2, 'other')
    assert any('other: hook has no speaking' in one
               for one in widget_proof(folder2, _widgets()))


def test_a_silent_sample_has_no_parts_and_an_empty_ans(tmp_path):
    """A silent sample whose widget has parts, or whose .ans carries a text, is a problem."""
    folder = _folder(tmp_path)
    _write_silent(folder, 'demo')
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello')
    (folder / 'demo_silent.ans').write_text('noise', encoding='utf-8')
    assert any('drawn text differs from demo_silent.ans' in one for one in widget_proof(folder, _widgets()))
    widgets = _widgets()
    widgets['demo'] = lambda payload: Widget(state='silent', parts=(Text(text='noise'),))
    folder2 = _folder(tmp_path / 'second')
    _write_silent(folder2, 'demo')
    _write(folder2, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'hello')
    assert any('silent sample has parts' in one
               for one in widget_proof(folder2, widgets))


def test_bless_rewrites_the_ans_file(tmp_path, monkeypatch):
    """The bless switch rewrites a speaking .ans and the proof then passes."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello'}, 'old')
    _write_silent(folder, 'demo')
    monkeypatch.setenv(WIDGET_PROOF_BLESS_ENV, '1')
    assert widget_proof(folder, {'demo': _widget}) == []
    assert (folder / 'demo_plain.ans').read_text(encoding='utf-8') == 'hello'


def test_a_speaking_sample_says_in_words_when_it_appears(tmp_path):
    """A speaking sample without `about` is a problem; the silent one needs none."""
    folder = _folder(tmp_path)
    _write(folder, 'demo_plain', {'state': 'plain', 'text': 'hello', 'about': ''}, 'hello')
    _write_silent(folder, 'demo')
    assert widget_proof(folder, {'demo': _widget}) == ['demo/plain: sample has no `about`, the plain words for this example']


def _widgets():
    """The map of two invented hook ids to the same payload-driven widget."""
    return {'demo': _widget, 'other': _widget}


def _widget(payload):
    """The invented widget: silent when asked, otherwise the state and text from the payload."""
    if payload.get('silent'):
        return Widget(state='silent', parts=())
    return Widget(state=str(payload.get('state') or 'plain'),
                  parts=[Text(text=str(payload.get('text') or ''))])


def _folder(path):
    """The sample folder under `path`, created."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write(folder, stem, payload, expected):
    """Write one speaking sample pair beside `folder`."""
    (folder / f'{stem}.json').write_text(json.dumps({'about': 'An example', **payload}), encoding='utf-8')
    (folder / f'{stem}.ans').write_text(expected, encoding='utf-8')


def _write_silent(folder, hook):
    """Write the single silent sample of `hook`, with its empty .ans file."""
    (folder / f'{hook}_silent.json').write_text(json.dumps({'silent': True}), encoding='utf-8')
    (folder / f'{hook}_silent.ans').write_text('', encoding='utf-8')

