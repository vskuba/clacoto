"""Tests of the slide deck `web_deck`: the geometry and navigation verdicts — offline.

Chrome does not come up: `web_probe` is substituted with scripted answers (the measuring
JS is read — the slide number `k` is taken from it), `web_shot_capture` writes a
dummy PNG. Only the frames remain for a real browser; here — the decisions: fits /
phantom / a navigation failure / a slide's error.
"""
import os
import re

from clacoto_tools.web_ import web_deck


# ————— the refusal paths —————

def test_missing_deck_file_is_named_not_raised(tmp_path):
    """No file — a verdict in words and ok=False, without an exception."""
    res = web_deck.web_deck_check(str(tmp_path / 'nope.html'))
    assert res['ok'] is False and res['slides'] == 0
    assert res['error'] == 'the deck file was not found'


def test_deck_without_sections_refused(tmp_path, monkeypatch):
    """Not a single <section> — this is not a deck: a refusal, the n probe was twitched exactly once."""
    monkeypatch.setattr(web_deck, 'web_probe', _probe({0: {}}, n=0))
    res = web_deck.web_deck_check(_deck(tmp_path), shots=False)
    assert res['ok'] is False and 'section' in res['error']


# ————— the verdicts per slide —————

def test_all_slides_fit_and_switch_ok_is_true(tmp_path, monkeypatch):
    """All slides fit and switched — ok=True, frames one per slide in place."""
    shots = []
    monkeypatch.setattr(web_deck, 'web_probe', _probe(lambda k: {'vis': k}))
    monkeypatch.setattr(web_deck, 'web_shot_capture', _capture(shots))
    out = str(tmp_path / 'shots')
    os.makedirs(out)

    res = web_deck.web_deck_check(_deck(tmp_path), out_dir=out)

    assert res['ok'] is True and res['slides'] == 2
    assert [r['fits'] for r in res['rows']] == [True, True]
    assert [r['visible'] for r in res['rows']] == [0, 1]
    assert [os.path.basename(r['shot']) for r in res['rows']] == \
        ['slide-01.png', 'slide-02.png']
    assert all(os.path.isfile(p) for p in shots)


def test_content_below_viewport_marked_not_fitting(tmp_path, monkeypatch):
    """The bottom edge past the viewport — fits=False, ok=False; no sign of a phantom."""
    monkeypatch.setattr(web_deck, 'web_probe',
                        _probe({0: {'cb': 900}, 1: {'vis': 1}}))
    res = web_deck.web_deck_check(_deck(tmp_path), shots=False)
    assert res['ok'] is False
    assert res['rows'][0]['fits'] is False and res['rows'][0]['phantom'] is False


def test_phantom_box_overflow_honest_but_not_fatal(tmp_path, monkeypatch):
    """The box is inflated by 500px, no drawing there — a `phantom` row, the verdict unspoiled."""
    monkeypatch.setattr(web_deck, 'web_probe',
                        _probe(lambda k: {'sh': 1220, 'cb': 500}))
    res = web_deck.web_deck_check(_deck(tmp_path), shots=False)
    assert res['ok'] is True  # the content fit, the navigation walks — the deck is accepted
    assert all(r['phantom'] for r in res['rows'])
    assert res['rows'][0]['overflow']['down'] == 500


def test_right_overflow_breaks_fits(tmp_path, monkeypatch):
    """Spilling sideways (sw>iw by 120px) — the same refusal, the right counter honest."""
    monkeypatch.setattr(web_deck, 'web_probe',
                        _probe(lambda k: {'sw': 1400}))
    res = web_deck.web_deck_check(_deck(tmp_path), shots=False)
    assert res['ok'] is False
    assert res['rows'][0]['fits'] is False
    assert res['rows'][0]['overflow']['right'] == 120


def test_navigation_stuck_on_first_slide_reported(tmp_path, monkeypatch):
    """"Next" does not walk: at k=1 vis stayed 0 — ok=False, visible in the row."""
    monkeypatch.setattr(web_deck, 'web_probe', _probe({0: {}, 1: {'vis': 0}}))
    res = web_deck.web_deck_check(_deck(tmp_path), shots=False)
    assert res['ok'] is False
    assert res['rows'][1]['visible'] == 0 != res['rows'][1]['k']


def test_slide_probe_error_collected_and_shot_skipped(tmp_path, monkeypatch):
    """A slide's probe fell — the error into the row, the frame is not taken, ok=False."""
    shots = []
    monkeypatch.setattr(web_deck, 'web_probe',
                        _probe({0: {}, 1: RuntimeError('the probe fell')}))
    monkeypatch.setattr(web_deck, 'web_shot_capture', _capture(shots))
    res = web_deck.web_deck_check(_deck(tmp_path), out_dir=str(tmp_path / 's'))
    assert res['ok'] is False
    assert 'the probe fell' in res['rows'][1]['error']
    assert shots == [res['rows'][0]['shot']]  # the second frame was not twitched


def test_shot_failure_lands_in_row_error(tmp_path, monkeypatch):
    """The browser died on a frame — that is the row's error, not an exception outward."""
    def boom(src, out, **kw):
        raise FileNotFoundError('no browser')
    monkeypatch.setattr(web_deck, 'web_probe', _probe(lambda k: {'vis': k}))
    monkeypatch.setattr(web_deck, 'web_shot_capture', boom)
    res = web_deck.web_deck_check(_deck(tmp_path), out_dir=str(tmp_path))
    assert res['ok'] is False
    assert all('no browser' in r['error'] for r in res['rows'])


# ————— the JS generators —————

def test_go_prefers_show_then_clicks_sync_flag(tmp_path):
    """Navigation: show(k) where it exists, else k clicks; sync — without an await tail."""
    js = web_deck._deck_go(2)
    assert 'show(2)' in js and 'i<2' in js and 'await' in js
    assert 'await' not in web_deck._deck_go(2, sync=True)


def test_measure_returns_all_geometry_keys():
    """The measuring probe must return every field `web_deck_check` builds the row from."""
    js = web_deck._deck_measure(1)
    for key in ('vis', 'cb', 'sh', 'sw', 'ih', 'iw', 'n: S.length'):
        assert key in js


def _probe(states, n=2, extra=None):
    """A fake probe: by the slide number from the measuring JS it yields a scripted state."""
    def fake(deck, js, **kw):
        k = int(re.search(r'k: (\d+)', js).group(1))
        st = states(k) if callable(states) else states[k]
        if isinstance(st, Exception):
            raise st
        return {'k': k, 'n': n, 'vis': st.get('vis', k), 'cb': st.get('cb', 500),
                'sh': st.get('sh', 720), 'sw': st.get('sw', 1280),
                'ih': st.get('ih', 720), 'iw': 1280}
    return fake


def _capture(store):
    """A fake shooter: writes a dummy PNG at the given path."""
    def fake(src, out, **kw):
        store.append(out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, 'wb') as fh:
            fh.write(b'PNG' + out.encode())
    return fake


def _deck(tmp_path):
    d = tmp_path / 'deck.html'
    d.write_text('<html><body></body></html>', encoding='utf-8')
    return str(d)
