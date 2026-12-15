"""Tests for `body_`: the model task, answer parsing, frame merging — offline, vision faked."""
import asyncio
import json
import sys
from types import SimpleNamespace

import pytest

from clacoto.image_.body_.body_ import (BODY_CORE_FIELDS, BODY_FRAME_FIELDS, BODY_NOT_VISIBLE,
                                _body_json, _body_merge, _body_prompt,
                                body_passport, body_passport_wait)


async def _no_sleep(_delay):
    """Instant sleep: a frame's second attempt must not cost the test two seconds."""


def _vision(monkeypatch, answer):
    """A stand-in for the lazy `ai_vision_describe`: answer(bytes, n) -> str, may throw.

    Returns a call journal [{image, prompt, model}] — it shows which frame was
    read with what and whether the model name reaches vision.
    """
    calls = []

    async def describe(image_bytes, prompt, model_name=''):
        calls.append({'image': image_bytes, 'prompt': prompt, 'model': model_name})
        return answer(image_bytes, len(calls))

    # `ai_vision` itself drags the provider registry and httpx — the stand-in holds only what is needed
    monkeypatch.setitem(sys.modules, 'clacoto.ai_.vision.ai_vision',
                        SimpleNamespace(ai_vision_describe=describe))
    monkeypatch.setattr(asyncio, 'sleep', _no_sleep)
    return calls


# ————— the model task —————

def test_prompt_offers_every_field_with_closed_dictionary():
    """Every passport field is named in the task with its dictionary and «не видно»."""
    p = _body_prompt()
    fields = {**BODY_CORE_FIELDS, **BODY_FRAME_FIELDS}
    for field, vals in fields.items():
        assert f'{field}: ' in p
        assert ' | '.join(vals + [BODY_NOT_VISIBLE]) in p
    # plus «не видно» in the explanatory phrase — if the count drifts, a field lost a value
    assert p.count(BODY_NOT_VISIBLE) == len(fields) + 1


def test_prompt_never_offers_height():
    """Height is never in the passport: the task must not slip it to the model."""
    p = _body_prompt()
    assert 'рост:' not in p and 'height:' not in p  # ru + en spelling


# ————— answer parsing —————

def test_json_fenced_answer_is_cleaned_and_filtered():
    """The ```json fence and keys outside the dictionaries do not pass into the passport."""
    raw = ('Вот оценка:\n```json\n' + json.dumps(
        {'silhouette': 'песочные часы', 'framing': 'весь силуэт',
         'height_cm': 170, 'comment': 'догадка модели'}, ensure_ascii=False)  # ru values: kept data
        + '\n```')
    assert _body_json(raw) == {'silhouette': 'песочные часы',
                               'framing': 'весь силуэт'}


def test_json_plain_object_without_fences():
    """A bare object without explanations is read as is."""
    assert _body_json('{"volume": "стройное"}') == {'volume': 'стройное'}


def test_json_without_object_names_the_failure():
    """A non-JSON answer — ValueError with the answer start, not a silent empty passport."""
    with pytest.raises(ValueError, match='did not answer JSON'):
        _body_json('The photo does not show the whole figure')


def test_json_broken_object_names_the_failure():
    """Truncated JSON — ValueError with the parse cause."""
    with pytest.raises(ValueError, match='did not parse'):
        _body_json('{"volume": стройное}')


# ————— frame merging —————

def test_merge_all_frames_agree():
    """Agreeing frames — the same values, no conflicts."""
    merged, conflicts = _body_merge(
        [{'volume': 'стройное', 'framing': 'весь силуэт'},
         {'volume': 'стройное', 'framing': 'весь силуэт'}])
    assert merged == {'volume': 'стройное', 'framing': 'весь силуэт'}
    assert conflicts == {}


def test_merge_core_majority_wins_but_conflict_is_logged():
    """The majority of frames wins the core field, the dispute is cropped into conflicts."""
    merged, conflicts = _body_merge(
        [{'volume': 'стройное'}, {'volume': 'стройное'}, {'volume': 'среднее'}])
    assert merged['volume'] == 'стройное'
    assert conflicts['volume'] == sorted(['стройное', 'среднее'])


def test_merge_core_tie_becomes_not_visible():
    """A tie in a core field — «не видно», not a plausible invention."""
    merged, conflicts = _body_merge([{'build': 'хрупкое'}, {'build': 'крупное'}])
    assert merged['build'] == BODY_NOT_VISIBLE
    assert conflicts['build'] == sorted(['хрупкое', 'крупное'])


def test_merge_frame_field_takes_worst_reading():
    """A frame caveat is voted by the worst (most compare-interfering) frame reading."""
    merged, conflicts = _body_merge(
        [{'coverage': 'облегающая'}, {'coverage': 'скрывающая'}])
    assert merged['coverage'] == 'скрывающая'
    assert 'coverage' in conflicts


def test_merge_frame_invisible_beats_any_reading():
    """One "invisible" frame devalues the neighbors' reports on the caveat."""
    merged, _ = _body_merge([{'framing': 'весь силуэт'}, {'framing': BODY_NOT_VISIBLE}])
    assert merged['framing'] == BODY_NOT_VISIBLE


def test_merge_ignores_empty_values():
    """An empty field value — "the frame said nothing", not a reading and not a dispute."""
    merged, conflicts = _body_merge([{'volume': 'стройное'}, {'volume': ''}])
    assert merged == {'volume': 'стройное'} and conflicts == {}


def test_merge_drops_field_absent_in_every_frame():
    """A field absent from every frame never appears in the passport."""
    merged, conflicts = _body_merge([{}, {}])
    assert merged == {} and conflicts == {}


# ————— passport over files (vision faked) —————

def test_passport_merges_frames_and_passes_model(tmp_path, monkeypatch):
    """Two frames read and merged; path, bytes, task and model name reach vision."""
    (tmp_path / 'a.jpg').write_bytes(b'AAA')
    (tmp_path / 'b.jpg').write_bytes(b'BBB')
    answer = json.dumps({'silhouette': 'груша', 'framing': 'по пояс'},
                        ensure_ascii=False)
    calls = _vision(monkeypatch, lambda data, n: answer)

    res = asyncio.run(body_passport([str(tmp_path / 'a.jpg'), str(tmp_path / 'b.jpg')],
                                    model_name='local/test'))

    assert res['success'] is True
    assert res['passport']['silhouette'] == 'груша'
    assert res['conflicts'] == {}
    assert [f['path'] for f in res['frames']] == [str(tmp_path / 'a.jpg'),
                                                  str(tmp_path / 'b.jpg')]
    assert [c['image'] for c in calls] == [b'AAA', b'BBB']
    assert all(c['model'] == 'local/test' for c in calls)
    assert calls[0]['prompt'] == _body_prompt()


def test_passport_flaky_frame_gets_a_second_try(tmp_path, monkeypatch):
    """A frame's network failure — one retry; the run does not sink over it."""
    (tmp_path / 'a.jpg').write_bytes(b'A')
    (tmp_path / 'b.jpg').write_bytes(b'B')
    tries = {}

    def answer(data, n):
        tries[data] = tries.get(data, 0) + 1
        if data == b'A' and tries[data] == 1:
            raise TimeoutError('network failure')
        return json.dumps({'volume': 'среднее'}, ensure_ascii=False)

    calls = _vision(monkeypatch, answer)
    res = asyncio.run(body_passport([str(tmp_path / 'a.jpg'), str(tmp_path / 'b.jpg')]))

    assert res['success'] is True
    assert len(calls) == 3  # a, a (retry), b
    assert 'error' not in res['frames'][0]


def test_passport_all_frames_failed_lists_every_path(tmp_path, monkeypatch):
    """No frame was read — success=false with each path and cause."""
    (tmp_path / 'a.jpg').write_bytes(b'A')

    def answer(data, n):
        raise RuntimeError('boom')

    _vision(monkeypatch, answer)
    res = asyncio.run(body_passport([str(tmp_path / 'a.jpg')]))

    assert res['success'] is False and 'passport' not in res
    assert 'RuntimeError: boom' in res['error']
    assert str(tmp_path / 'a.jpg') in res['error']


def test_passport_wait_sync_wrapper(tmp_path, monkeypatch):
    """A synchronous entry for the CLI: the same result without an own event loop."""
    (tmp_path / 'a.jpg').write_bytes(b'A')
    _vision(monkeypatch, lambda data, n: json.dumps({'waist': 'выражен'}))
    res = body_passport_wait([str(tmp_path / 'a.jpg')])
    assert res['success'] is True and res['passport'] == {'waist': 'выражен'}
