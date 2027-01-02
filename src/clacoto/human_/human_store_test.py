"""The human decisions store: add, dedupe, answer, list, collect, bounds.

Search: human decisions store tests, human_decisions.json tests, human question dedupe tests
"""
import json
import os
import stat

import pytest

from clacoto.human_.human_store import (human_store_add, human_store_answer,
                                        human_store_collect, human_store_list,
                                        human_store_path, human_store_read)


def test_add_stores_a_question_and_returns_it(tmp_path):
    """An added question keeps every field, open, with no answer yet."""
    got = _add(tmp_path, project='demo', source='alice')
    assert got['status'] == 'open' and got['what'] == 'Deploy to production?'
    assert got['why'] == 'A person must choose' and got['recommendation'] == 'Ask first'
    assert got['project'] == 'demo' and got['source'] == 'alice' and got['t'] == 1000.0
    assert got['answer'] == '' and got['answered_t'] is None and got['id']
    rows = human_store_read(str(tmp_path / 'human_decisions.json'))
    assert rows == [{k: v for k, v in got.items() if k != 'duplicate'}]


def test_add_same_open_what_and_project_returns_existing_id(tmp_path):
    """The same open what of the same project is not added twice."""
    first = _add(tmp_path, project='demo')
    second = _add(tmp_path, project='demo', now=2000.0)
    assert second['id'] == first['id'] and second.get('duplicate') is True
    assert len(human_store_read(str(tmp_path / 'human_decisions.json'))) == 1
    other_project = _add(tmp_path, project='other', now=3000.0)
    assert other_project['id'] != first['id']
    # Once answered, the same what may be asked again.
    human_store_answer(first['id'], 'yes', now=4000.0, target=str(tmp_path / 'human_decisions.json'))
    again = _add(tmp_path, project='demo', now=5000.0)
    assert again['id'] != first['id'] and not again.get('duplicate')


def test_add_requires_why_and_recommendation_not_blank(tmp_path):
    """Blank why or recommendation is refused, naming the field."""
    with pytest.raises(ValueError, match='why'):
        _add(tmp_path, why='   ')
    with pytest.raises(ValueError, match='recommendation'):
        _add(tmp_path, recommendation='')
    with pytest.raises(ValueError, match='what'):
        _add(tmp_path, what='')


def test_add_limits_text_lengths(tmp_path):
    """What over 200, why over 500 and details over 2000 are refused."""
    with pytest.raises(ValueError, match='what'):
        _add(tmp_path, what='x' * 201)
    with pytest.raises(ValueError, match='why'):
        _add(tmp_path, why='x' * 501)
    with pytest.raises(ValueError, match='details'):
        _add(tmp_path, details='x' * 2001)


def test_answer_yes_no_and_text_and_only_once(tmp_path):
    """Answering sets status, answer and answered_t; a second answer keeps the first."""
    got = _add(tmp_path)
    target = str(tmp_path / 'human_decisions.json')
    answered = human_store_answer(got['id'], 'Yes', now=2000.0, target=target)
    assert answered['status'] == 'answered' and answered['answer'] == 'yes'
    assert answered['answered_t'] == 2000.0
    again = human_store_answer(got['id'], 'no', now=3000.0, target=target)
    assert again['answer'] == 'yes'
    text_question = _add(tmp_path, what='Which name?', now=4000.0)
    answered_text = human_store_answer(text_question['id'], 'Use the short name', now=5000.0,
                                       target=target)
    assert answered_text['answer'] == 'Use the short name'
    assert human_store_answer('missing', 'yes', now=6000.0, target=target) is None


def test_list_filters_by_status_newest_first(tmp_path):
    """--open and --answered lists hold only their status, newest first."""
    target = str(tmp_path / 'human_decisions.json')
    first = _add(tmp_path, what='First?', now=1000.0)
    _add(tmp_path, what='Second?', now=2000.0)
    human_store_answer(first['id'], 'no', now=3000.0, target=target)
    assert [one['what'] for one in human_store_list('open', target)] == ['Second?']
    assert [one['what'] for one in human_store_list('answered', target)] == ['First?']
    assert [one['what'] for one in human_store_list('', target)] == ['Second?', 'First?']


def test_collect_keeps_open_and_answered_of_last_90_days(tmp_path):
    """Collect keeps every open question and answered ones answered within 90 days."""
    target = str(tmp_path / 'human_decisions.json')
    old_open = _add(tmp_path, what='Old open?', now=1.0)
    recent = _add(tmp_path, what='Recent answered?', now=1000.0)
    stale = _add(tmp_path, what='Stale answered?', now=1000.0)
    human_store_answer(recent['id'], 'yes', now=1000.0, target=target)
    human_store_answer(stale['id'], 'yes', now=1000.0, target=target)
    now = 1000.0 + 90 * 86400 + 1  # stale is just past 90 days; open stays regardless
    got = human_store_collect(path=target, now=now)
    assert [one['id'] for one in got] == [old_open['id']]
    got_now = human_store_collect(path=target, now=1000.0 + 10 * 86400)
    assert {one['id'] for one in got_now} == {old_open['id'], recent['id'], stale['id']}


def test_store_file_is_0600_in_a_0700_folder(tmp_path, monkeypatch):
    """The store file and its folder carry the job store's modes."""
    target = tmp_path / 'state' / 'clacoto' / 'human_decisions.json'
    _add(tmp_path, target=str(target))
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert json.loads(target.read_text(encoding='utf-8'))


def test_store_path_uses_home(tmp_path, monkeypatch):
    """The default store path sits under the current home's state folder."""
    monkeypatch.setenv('HOME', str(tmp_path))
    assert human_store_path() == tmp_path / '.local' / 'state' / 'clacoto' / 'human_decisions.json'


def test_store_is_bounded(tmp_path, monkeypatch):
    """More than HUMAN_KEEP questions drop the oldest answered ones first."""
    import clacoto.human_.human_store as store

    monkeypatch.setattr(store, 'HUMAN_KEEP', 3)
    target = str(tmp_path / 'human_decisions.json')
    first = _add(tmp_path, what='One?', now=1000.0)
    human_store_answer(first['id'], 'yes', now=1100.0, target=target)
    for index, what in enumerate(('Two?', 'Three?', 'Four?'), start=2):
        _add(tmp_path, what=what, now=1000.0 + index)
    assert [one['what'] for one in human_store_read(target)] == ['Two?', 'Three?', 'Four?']
    assert os.path.exists(target)


def _add(tmp_path, what='Deploy to production?', why='A person must choose',
         recommendation='Ask first', **kwargs):
    kwargs.setdefault('now', 1000.0)
    kwargs.setdefault('target', str(tmp_path / 'human_decisions.json'))
    return human_store_add(what, why, recommendation, **kwargs)


