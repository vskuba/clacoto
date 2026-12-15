"""Tests for `body_find`: the rank, post frame averaging, skips, the feed without sources — offline (insta and passports faked)."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import clacoto.image_.body_.body_find as bf
from clacoto.image_.body_.body_find import body_find

SRC = {'silhouette': 'песочные часы', 'volume': 'стройное', 'build': 'среднее',  # cyrillic-key: Russian body-dictionary values under test (body_)
       'waist': 'выражен', 'shoulders_vs_hips': 'равны', 'legs_vs_torso': 'равны',  # cyrillic-key: Russian body-dictionary values under test (body_)
       'muscle': 'гладко'}  # cyrillic-key: Russian body-dictionary values under test (body_)
NEAR = dict(SRC, volume='среднее')      # a neighbor on the fullness scale: score 0.9  # cyrillic-key: Russian body-dictionary values under test (body_)
FAR = dict(SRC, silhouette='яблоко')    # a silhouette dispute: score 0.7  # cyrillic-key: Russian body-dictionary values under test (body_)


def _insta(monkeypatch, batches):
    """A stand-in for `web_.web_insta`: a feed per URL, download batches per call order; no network."""
    seen = {'urls': [], 'concurrency': []}
    queue = list(batches)

    async def posts(url):
        seen['urls'].append(url)
        return [{'pk': 'post'}]

    async def download(_posts, out, concurrency=6):
        seen['concurrency'].append(concurrency)
        return queue.pop(0)

    monkeypatch.setitem(sys.modules, 'clacoto.web_.web_insta',
                        SimpleNamespace(web_insta_posts=posts,
                                        web_insta_download=download))
    return seen


def _passport(monkeypatch, candidates, src_ok=True):
    """A stand-in for `body_passport`: sources -> SRC, a frame file -> a passport from candidates.

    A candidates value: dict — the frame "read into" this passport,
    str — the frame was not read, here is the error text.
    """
    calls = {'source': [], 'frame': []}

    async def fake(paths, model_name=''):
        name = Path(paths[0]).name if paths else ''
        if name in candidates:
            calls['frame'].append((paths[0], model_name))
            p = candidates[name]
            return ({'success': True, 'passport': p, 'conflicts': {}}
                    if isinstance(p, dict) else {'success': False, 'error': p})
        calls['source'].append((list(paths), model_name))
        return ({'success': True, 'passport': SRC, 'conflicts': {}} if src_ok
                else {'success': False, 'error': 'not a single frame was read'})

    monkeypatch.setattr(bf, 'body_passport', fake)
    return calls


def _row(name, pk):
    return {'file': name, 'pk': pk, 'taken_at': 1000 + ord(name[0])}


# ————— the rank over sources —————

def test_rank_sorted_by_score_and_truncated(monkeypatch):
    """Candidates are sorted by similarity and trimmed by limit; the verdict has an explanation."""
    _insta(monkeypatch, [[_row('a.jpg', 'p1'), _row('b.jpg', 'p2'), _row('c.jpg', 'p3')]])
    calls = _passport(monkeypatch, {'a.jpg': FAR, 'b.jpg': SRC, 'c.jpg': NEAR})

    res = asyncio.run(body_find(['src.jpg'], ['https://insta/prof'], limit=2))

    assert res['success'] is True
    assert res['passport'] == SRC and res['skipped'] == []
    assert [i['score'] for i in res['items']] == [1.0, 0.9]
    assert res['items'][0]['pk'] == 'p2'
    assert res['items'][0]['fields']  # the per-field explanation is attached to the verdict
    assert calls['source'] == [(['src.jpg'], '')]


def test_multi_frame_post_averages_its_frames(monkeypatch):
    """A post with frames ranks once — averaged over its frames, all files kept."""
    _insta(monkeypatch, [[_row('a.jpg', 'p1'), _row('b.jpg', 'p1'),
                          _row('c.jpg', 'p2')]])
    _passport(monkeypatch, {'a.jpg': FAR, 'b.jpg': SRC, 'c.jpg': NEAR})

    res = asyncio.run(body_find(['src.jpg'], ['u']))
    by_pk = {i['pk']: i for i in res['items']}

    assert by_pk['p1']['score'] == pytest.approx((0.7 + 1.0) / 2)
    assert len(by_pk['p1']['files']) == 2 and by_pk['p1']['files'][0].endswith('a.jpg')
    # p2 (0.9) is above the averaged p1 (0.85)
    assert res['items'][0]['pk'] == 'p2'


def test_unreadable_frame_lands_in_skipped(tmp_path, monkeypatch):
    """An unreadable candidate frame does not drop the run: it is in skipped with path and cause."""
    _insta(monkeypatch, [[_row('good.jpg', 'p1'), _row('bad.jpg', 'p2')]])
    _passport(monkeypatch, {'good.jpg': SRC, 'bad.jpg': ' boom-cause'.strip()})

    res = asyncio.run(body_find(['src.jpg'], ['u'], out=str(tmp_path)))

    assert res['success'] is True
    assert [i['pk'] for i in res['items']] == ['p1']
    assert res['skipped'] == [f'{tmp_path / "bad.jpg"}: boom-cause']


def test_download_failures_filtered_from_rows(monkeypatch):
    """Lines with err — a download failure, they skip the compare but do not hinder the rest."""
    _insta(monkeypatch, [[_row('a.jpg', 'p1'), {'err': 'HTTP 404', 'pk': 'p9'}]])
    _passport(monkeypatch, {'a.jpg': SRC})

    res = asyncio.run(body_find(['src.jpg'], ['u']))
    assert res['success'] is True and [i['pk'] for i in res['items']] == ['p1']


def test_sources_without_a_single_frame_fail(monkeypatch):
    """Not a single downloaded frame — the run fails and says so."""
    _insta(monkeypatch, [[{'err': 'HTTP 500', 'pk': 'x'}]])
    _passport(monkeypatch, {})

    res = asyncio.run(body_find(['src.jpg'], ['u']))
    assert res['success'] is False and 'not a single frame' in res['error']


def test_unreadable_sources_stop_the_run(monkeypatch):
    """The sources were not read — nothing to compare, the rank is not computed at all."""
    _insta(monkeypatch, [])
    _passport(monkeypatch, {}, src_ok=False)

    res = asyncio.run(body_find(['src.jpg'], ['u']))
    assert res == {'success': False,
                   'error': 'the sources were not read: not a single frame was read'}


# ————— the feed without sources —————

def test_without_photos_feed_listed_unscored(tmp_path, monkeypatch):
    """Without sources — the feed as is: feed order, score=None, no fields."""
    _insta(monkeypatch, [[_row('a.jpg', 'p1'), _row('b.jpg', 'p2')]])
    calls = _passport(monkeypatch, {})

    res = asyncio.run(body_find([], ['u'], out=str(tmp_path)))

    assert res['success'] is True
    assert res['passport'] == {} and res['skipped'] == []
    assert [i['score'] for i in res['items']] == [None, None]
    assert res['items'][0]['files'] == [str(tmp_path / 'a.jpg')]
    assert res['items'][0]['fields'] == []
    assert calls['source'] == [] and calls['frame'] == []  # vision was not called at all


def test_empty_pk_falls_back_to_filename_stem(monkeypatch):
    """For a download line without pk the name is the file name tail, not an empty string."""
    _insta(monkeypatch, [[{'file': 'ab12cd.jpg', 'pk': '', 'taken_at': 7}]])
    _passport(monkeypatch, {})

    res = asyncio.run(body_find([], ['u']))
    assert res['items'][0]['pk'] == 'ab12cd'


# ————— parameter wiring —————

def test_several_sources_read_in_order_and_accumulate(monkeypatch):
    """Every URL is read once, source frames are not lost."""
    seen = _insta(monkeypatch, [[_row('a.jpg', 'p1')], [_row('b.jpg', 'p2')]])
    _passport(monkeypatch, {'a.jpg': SRC, 'b.jpg': NEAR})

    res = asyncio.run(body_find(['src.jpg'], ['u1', 'u2']))

    assert seen['urls'] == ['u1', 'u2']
    assert sorted(i['pk'] for i in res['items']) == ['p1', 'p2']


def test_model_and_concurrency_reach_the_workers(monkeypatch):
    """The model name reaches the passports, parallelism — the download."""
    seen = _insta(monkeypatch, [[_row('a.jpg', 'p1')]])
    calls = _passport(monkeypatch, {'a.jpg': SRC})

    asyncio.run(body_find(['src.jpg'], ['u'], model_name='local/m', concurrency=3))

    assert seen['concurrency'] == [3]
    assert [m for _, m in calls['source']] == ['local/m']
    assert [m for _, m in calls['frame']] == ['local/m']
