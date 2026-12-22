"""Collection verdict tests: the manifest journal -> "closed / finish off / no frames" — offline.

Both persona files are written to tmp_path: `scenes.dataset.json` (what should
be) and `collection/manifest.json` (what is generated). No live farm — only the
state `comfyui_collection_status` gathers is checked.
"""
import json

from clacoto_tools.comfyui_.comfyui_collection import comfyui_collection_status


def test_all_passed_scenes_closed_without_warnings(tmp_path):
    """Every scene with a pass line is closed; the "finish off" and "missing" tails are absent entirely."""
    d = _persona(tmp_path, [{'id': 'a'}, {'id': 'b'}],
                 [{'scene': 'a', 'score': 0.71, 'pass': True},
                  {'scene': 'b', 'score': 0.55, 'pass': True}])
    assert comfyui_collection_status(d) == 'the collection closed 2/2'


def test_failed_scene_shown_as_weak_with_best_score(tmp_path):
    """A failed scene lands in "finish off seed+1000" with the best score, not the first."""
    d = _persona(tmp_path, [{'id': 'a'}, {'id': 'b'}],
                 [{'scene': 'a', 'score': 0.80, 'pass': True},
                  {'scene': 'b', 'score': 0.31, 'pass': False},
                  {'scene': 'b', 'score': 0.44, 'pass': False}])
    got = comfyui_collection_status(d)
    assert got == 'the collection closed 1/2; finish off seed+1000: b (best 0.44)'


def test_scene_without_rows_is_missing_not_weak(tmp_path):
    """No lines at all in the manifest — "frames missing entirely", not "weak"."""
    d = _persona(tmp_path, [{'id': 'a'}, {'id': 'gone'}],
                 [{'scene': 'a', 'score': 0.6, 'pass': True}])
    got = comfyui_collection_status(d)
    assert got == 'the collection closed 1/2; frames missing entirely: gone'


def test_faceless_scene_closed_by_any_row_without_score(tmp_path):
    """Any line closes a faceless scene (lines without a score); the score is not printed."""
    d = _persona(tmp_path, [{'id': 'a', 'face_on': False}], [{'scene': 'a', 'score': None}])
    assert comfyui_collection_status(d) == 'the collection closed 1/1'


def test_face_scene_with_unscored_row_is_not_closed(tmp_path):
    """A face scene with rows but no score stays weak, not closed."""
    d = _persona(tmp_path, [{'id': 'a', 'face_on': True}],
                 [{'scene': 'a', 'score': None}])
    assert comfyui_collection_status(d) == (
        'the collection closed 0/1; finish off seed+1000: a (no score)')


def test_passed_scene_reports_best_score_including_failed_attempts(tmp_path):
    """Among the tries there is a failed one — a closed scene still shows the maximum."""
    d = _persona(tmp_path, [{'id': 'a'}],
                 [{'scene': 'a', 'score': 0.40, 'pass': False},
                  {'scene': 'a', 'score': 0.66, 'pass': True}])
    assert comfyui_collection_status(d) == 'the collection closed 1/1'


def test_empty_collection_counts_zero_of_all(tmp_path):
    """No lines at all with several scenes — 0/N and all scenes in "missing entirely"."""
    d = _persona(tmp_path, [{'id': 'a'}, {'id': 'b'}], [])
    got = comfyui_collection_status(d)
    assert got == 'the collection closed 0/2; frames missing entirely: a, b'


def test_both_tails_listed_in_fixed_order(tmp_path):
    """Weak and missing — in the dataset order, both branches in one line."""
    d = _persona(tmp_path, [{'id': 'weak'}, {'id': 'ok'}, {'id': 'gone'}],
                 [{'scene': 'weak', 'score': 0.2, 'pass': False},
                  {'scene': 'ok', 'score': 0.9, 'pass': True}])
    got = comfyui_collection_status(d)
    assert got == ('the collection closed 1/3; finish off seed+1000: weak (best 0.20); '
                   'frames missing entirely: gone')


def _persona(tmp_path, scenes, rows):
    """The persona catalog: a scene dataset plus the manifest journal nearby."""
    (tmp_path / 'collection').mkdir()
    (tmp_path / 'scenes.dataset.json').write_text(json.dumps(scenes), encoding='utf-8')
    (tmp_path / 'collection' / 'manifest.json').write_text(json.dumps(rows), encoding='utf-8')
    return tmp_path
