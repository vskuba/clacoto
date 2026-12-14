"""Tests for `body_compare`: weights, scale neighbors, invisible fields, caveats — pure logic, no network."""
import pytest

from clacoto.image_.body_.body_ import BODY_CORE_FIELDS, BODY_NOT_VISIBLE
from clacoto.image_.body_.body_compare import BODY_COMPARE_WEIGHTS, body_compare

FULL = {
    'silhouette': 'песочные часы', 'volume': 'стройное', 'build': 'среднее',
    'waist': 'выражен', 'shoulders_vs_hips': 'равны', 'legs_vs_torso': 'равны',
    'muscle': 'гладко', 'framing': 'весь силуэт', 'coverage': 'облегающая',
}


def _row(res, field):
    return next(r for r in res['fields'] if r['field'] == field)


def test_weights_cover_core_fields_and_sum_to_one():
    """The weight invariant: every checked core field has a weight, the sum is one."""
    assert set(BODY_COMPARE_WEIGHTS) == set(BODY_CORE_FIELDS)
    assert sum(BODY_COMPARE_WEIGHTS.values()) == pytest.approx(1.0)


def test_identical_passports_score_one():
    """A matching passport — score 1.0, all core fields in the explanation, no caveats."""
    res = body_compare(FULL, dict(FULL))
    assert res['success'] is True and res['score'] == 1.0
    assert len(res['fields']) == len(BODY_CORE_FIELDS)
    assert all(r['points'] == 1.0 for r in res['fields'])
    assert res['caveats'] == {}


def test_row_shows_values_and_weight():
    """The per-field explanation — what each side brought and the field's weight."""
    res = body_compare(FULL, dict(FULL))
    assert _row(res, 'volume') == {'field': 'volume', 'a': 'стройное',
                                   'b': 'стройное', 'points': 1.0, 'weight': 0.2}


def test_adjacent_on_ordered_scale_halves_the_weight():
    """A neighbor in an ordered row — half the weight: стройное~среднее is no dispute."""
    res = body_compare(FULL, dict(FULL, volume='среднее'))
    assert _row(res, 'volume')['points'] == 0.5
    assert res['score'] == pytest.approx(1.0 - BODY_COMPARE_WEIGHTS['volume'] * 0.5)


def test_far_on_ordered_scale_gives_zero():
    """One row value apart — no longer a neighbor, zero weight."""
    a = dict(FULL, build='хрупкое')
    res = body_compare(a, dict(a, build='крупное'))
    assert _row(res, 'build')['points'] == 0.0
    assert res['score'] == pytest.approx(1.0 - BODY_COMPARE_WEIGHTS['build'])


def test_neighbors_on_unordered_field_give_zero():
    """Silhouette is not in ORDERED: values neighboring in the list — no match at all."""
    a = dict(FULL, silhouette='груша')
    res = body_compare(a, dict(a, silhouette='прямоугольник'))
    assert _row(res, 'silhouette')['points'] == 0.0
    assert res['score'] == pytest.approx(1.0 - BODY_COMPARE_WEIGHTS['silhouette'])


def test_invisible_field_dropped_and_weight_redistributed():
    """«не видно» on one side drops from the compare, the weight lives on the other fields."""
    b = dict(FULL, waist=BODY_NOT_VISIBLE, volume='среднее')
    res = body_compare(FULL, b)
    assert [r['field'] for r in res['fields']] == [f for f in BODY_CORE_FIELDS
                                                   if f != 'waist']
    # comparable: 0.30 + 0.20*0.5 + 0.15 + 0.10 + 0.10 + 0.05 = 0.80 on weight 0.90
    assert res['score'] == round(0.80 / 0.90, 4)


def test_missing_key_treated_as_invisible():
    """A missing field key — the same as «не видно»: it drops out, it does not punish."""
    b = {k: v for k, v in FULL.items() if k != 'muscle'}
    res = body_compare(FULL, b)
    assert 'muscle' not in [r['field'] for r in res['fields']]
    assert res['score'] == 1.0


def test_both_sides_without_comparable_fields_score_none():
    """Nothing to compare — score=None, not zero: a portrait is no reason to mark two."""
    res = body_compare({'framing': 'по пояс'}, {'framing': 'весь силуэт'})
    assert res['success'] is True and res['score'] is None
    assert res['fields'] == []


def test_caveats_list_only_differing_frame_fields():
    """Frame caveats — only the diverged ones enter the explanation, both sides whole."""
    res = body_compare(FULL, dict(FULL, framing='по пояс'))
    assert res['caveats'] == {'framing': ['весь силуэт', 'по пояс']}


def test_caveats_silent_when_one_side_missing():
    """A caveat on one side only — no comparison, it does not creep into caveats."""
    b = {k: v for k, v in FULL.items() if k != 'coverage'}
    res = body_compare(FULL, b)
    assert 'coverage' not in res['caveats']


def test_frame_fields_never_move_the_score():
    """Caveats explain the difference of the frames but change no verdict about the figure."""
    res = body_compare(FULL, dict(FULL, framing='портрет', coverage='скрывающая'))
    assert res['score'] == 1.0
    assert set(res['caveats']) == {'framing', 'coverage'}
