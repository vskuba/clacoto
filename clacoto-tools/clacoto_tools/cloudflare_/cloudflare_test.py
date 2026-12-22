"""`cloudflare_` tests: diagnosis parsing, network collection, widget classification, token waiting — offline.

The Playwright page, frames and responses are fakes: what is checked are the
module's decisions (which verdict, where to aim the mouse, what counts as a
token), not a live challenge.
"""
import asyncio

import clacoto_tools.cloudflare_.cloudflare as cf
from clacoto_tools.cloudflare_.cloudflare import (
    CLOUDFLARE_TOKEN_INPUT, CLOUDFLARE_TOKEN_MIN_LEN, CLOUDFLARE_WIDGET_HOST,
    cloudflare_challenge_diagnose, cloudflare_token_read, cloudflare_token_wait,
    cloudflare_watch, cloudflare_widget_box, cloudflare_widget_click,
    cloudflare_widget_state)

# A "long" token: exactly the threshold and past it.
TOKEN_OK = 'T' * (CLOUDFLARE_TOKEN_MIN_LEN + 20)


# ————— diagnosis from collected responses —————

def test_nonempty_token_beats_every_event_rule():
    """A non-empty token overrides everything: even a 401 on /pat/ from a past round."""
    events = [_ev('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/pat/', 401)]
    assert cloudflare_challenge_diagnose(events, TOKEN_OK)['verdict'] == 'passed'


def test_token_shorter_than_min_len_is_not_passed():
    """A field shorter than the threshold is not a token: an empty/truncated field is not success."""
    short = 'T' * (CLOUDFLARE_TOKEN_MIN_LEN - 1)
    assert cloudflare_challenge_diagnose([], short)['verdict'] == 'silent'


def test_no_events_at_all_is_silent():
    """Not a single challenge response — the verdict is `silent`, not `unknown`."""
    d = cloudflare_challenge_diagnose([])
    assert d['verdict'] == 'silent' and 'not a single' in d['why']


def test_pat_401_is_missing_private_state_token():
    """A 401 on the redemption call `/pat/` — the browser has nothing to pay PST with."""
    events = [_ev('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/pat/', 401)]
    d = cloudflare_challenge_diagnose(events)
    assert d['verdict'] == 'pat-missing' and 'Private State Token' in d['why']


def test_401_off_the_pat_path_is_not_pat_rule():
    """A 401 not on `/pat/` is not a PST sign: the verdict stays `unknown`."""
    events = [_ev('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/i/123', 401)]
    assert cloudflare_challenge_diagnose(events)['verdict'] == 'unknown'


def test_fo_4xx_names_address_reputation():
    """`/fo/` with 4xx — the challenge page was rejected on score, the question is the exit address."""
    events = [_ev('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/fo/123', 403)]
    d = cloudflare_challenge_diagnose(events)
    assert d['verdict'] == 'scored' and 'reputation' in d['why']


def test_fo_2xx_is_not_scored():
    """`/fo/` with 2xx — normal, we do not mention reputation."""
    events = [_ev('https://example.com/cdn-cgi/challenge-platform/h/b/fo/123', 200)]
    assert cloudflare_challenge_diagnose(events)['verdict'] == 'unknown'


def test_pat_rule_wins_over_scored_rule():
    """Both signs in one collection: PAT stands before score in the rule list."""
    events = [_ev('https://example.com/cdn-cgi/challenge-platform/h/b/fo/', 403),
              _ev('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/pat/', 401)]
    assert cloudflare_challenge_diagnose(events)['verdict'] == 'pat-missing'


def test_telemetry_204_is_norm_not_verdict():
    """A 204 on `/i/` — telemetry arrived, that is normal and not a rule of its own."""
    events = [_ev('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/i/xyz', 204)]
    assert cloudflare_challenge_diagnose(events)['verdict'] == 'unknown'


def test_unknown_verdict_counts_events():
    """In `unknown` the number of collected responses is named in the explanation."""
    events = [_ev('https://challenges.cloudflare.com/a', 200),
              _ev('https://challenges.cloudflare.com/b', 500)]
    d = cloudflare_challenge_diagnose(events)
    assert d['verdict'] == 'unknown' and '2 responses' in d['why']


# ————— collecting network responses —————

def test_watch_records_widget_and_platform_skips_others():
    """The listener stores the widget and challenge-platform, foreign addresses — past it."""
    page = _WatchPage()
    state = cloudflare_watch(page)
    page.emit('https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/fo/1', 403)
    page.emit('https://site.example/form.js', 200)
    page.emit('https://other.example/cdn-cgi/challenge-platform/i/2', 204)

    assert [e['url'] for e in state['events']] == [
        'https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/fo/1',
        'https://other.example/cdn-cgi/challenge-platform/i/2']
    assert [e['status'] for e in state['events']] == [403, 204]


def test_watch_strips_query_with_request_tokens():
    """Request tokens do not enter the collection: nothing past `?` is stored."""
    page = _WatchPage()
    state = cloudflare_watch(page)
    page.emit('https://challenges.cloudflare.com/script?secret=TOKEN-VALUE', 200)

    assert state['events'][0]['url'] == 'https://challenges.cloudflare.com/script'
    assert 'TOKEN-VALUE' not in state['events'][0]['url']


def test_watch_truncates_long_url_to_tail():
    """A long address is stored as its last 120 characters — the path sign survives."""
    page = _WatchPage()
    state = cloudflare_watch(page)
    url = 'https://challenges.cloudflare.com/' + 'x' * 300 + '/pat/'
    page.emit(url, 401)

    assert state['events'][0]['url'] == url[-120:]
    assert state['events'][0]['url'].endswith('/pat/')


def test_watch_stop_detaches_listener():
    """Without `stop()` the listener outlives the session; after it, responses are not written."""
    page = _WatchPage()
    state = cloudflare_watch(page)
    state['stop']()
    page.emit('https://challenges.cloudflare.com/fo', 200)

    assert state['events'] == [] and page.listeners == []


# ————— the visible widget's state —————

def test_state_checkbox_text_is_checkbox_case_insensitive():
    """"Verify you are human" in any casing — the original checkbox."""
    for text in ('Verify you are human', 'VERIFY YOU ARE HUMAN'):
        assert _state([_frame_widget(text)]) == 'checkbox', text


def test_state_ok_and_error_marks():
    """The checkmark and the failure are recognized by the engine's own English captions."""
    assert _state([_frame_widget('Success! Verified')]) == 'ok'
    assert _state([_frame_widget('Verification failed')]) == 'error'


def test_state_error_mark_wins_over_ok_in_same_text():
    """Both captions in one text: `error` is earlier in the list — it answers."""
    assert _state([_frame_widget('success, but error happened')]) == 'error'


def test_state_spinner_empty_text_is_pending():
    """Empty text (a spinner, a picture checkmark) does not classify — `pending`."""
    assert _state([_frame_widget('')]) == 'pending'
    assert _state([_frame_widget(None)]) == 'pending'


def test_state_no_widget_frame_is_empty_string():
    """No challenge frame at all — an empty string, not `pending`."""
    assert _state([_Frame('https://site.example/', text='Verify you are human')]) == ''


def test_state_unclassifiable_frame_falls_to_next_frame():
    """The first challenge frame is silent — we look at the next one, not give up on it."""
    state = _state([_frame_widget(''), _frame_widget('Verified')])
    assert state == 'ok'


def test_state_detached_frame_does_not_break_scan():
    """A detached frame (an exception) does not drop the scan: we take a live one."""
    dead = _Frame(cf.CLOUDFLARE_WIDGET_HOST + '/a', fail=True)
    assert _state([dead, _frame_widget('Success')]) == 'ok'
    assert _state([dead]) == 'pending'  # one dead one — still `pending`


def test_state_text_beyond_200_chars_is_not_read():
    """Past the 200-character window the caption is not visible — `pending` remains."""
    assert _state([_frame_widget('a' * 250 + ' error')]) == 'pending'


# ————— finding the widget and clicking —————

def test_widget_box_returns_rect_and_searches_through_shadow():
    """The walk passes the challenge host and goes through shadow roots; the rect arrives as-is."""
    box = {'x': 10.0, 'y': 20.0, 'w': 300.0, 'h': 60.0, 'src': 'x'}
    page = _EvalPage(result=box)
    assert asyncio.run(cloudflare_widget_box(page)) == box
    assert page.arg == CLOUDFLARE_WIDGET_HOST
    assert 'shadowRoot' in page.script and 'iframe' in page.script


def test_widget_box_no_widget_is_none():
    """No widget — None, not an empty dict."""
    assert asyncio.run(cloudflare_widget_box(_EvalPage(result=None))) is None


def test_widget_click_hits_center_of_the_box():
    """The mouse hits the rect's center: `mouse.click`, not a synthetic element click."""
    page = _EvalPage(result={'x': 100.0, 'y': 50.0, 'w': 300.0, 'h': 60.0, 'src': ''})
    assert asyncio.run(cloudflare_widget_click(page)) is True
    assert page.mouse.clicks == [(250.0, 80.0)]


def test_widget_click_without_widget_is_false():
    """Neither a box nor a click: False and the mouse untouched."""
    page = _EvalPage(result=None)
    assert asyncio.run(cloudflare_widget_click(page)) is False
    assert page.mouse.clicks == []


def test_widget_click_thin_or_missing_box_is_false():
    """A width under 2 px is nothing to click — False without a click; exactly 2 px — we hit."""
    for w, clicked in ((0, False), (1.5, False), (2, True)):
        page = _EvalPage(result={'x': 10.0, 'y': 20.0, 'w': w, 'h': 10.0, 'src': ''})
        assert asyncio.run(cloudflare_widget_click(page)) is clicked, w
        assert (page.mouse.clicks != []) is clicked, w


# ————— reading and waiting for the token —————

def test_token_read_uses_contract_selector_and_passes_value():
    """The response field is found by the `cf-turnstile-response` contract; the value arrives as-is."""
    page = _EvalPage(result='tok-123')
    assert asyncio.run(cloudflare_token_read(page)) == 'tok-123'
    assert CLOUDFLARE_TOKEN_INPUT in page.script or page.arg == CLOUDFLARE_TOKEN_INPUT
    assert 'cf-turnstile-response' in CLOUDFLARE_TOKEN_INPUT


def test_token_wait_returns_token_once_it_is_long_enough(monkeypatch):
    """The field fills after the click — we wait exactly until then and return the token."""
    reads = ['', '', TOKEN_OK]
    naps = _patch_polling(monkeypatch, reads)

    assert asyncio.run(cloudflare_token_wait(_NullPage(), timeout_ms=10000)) == TOKEN_OK
    assert naps.calls == 2


def test_token_wait_short_token_is_never_a_result(monkeypatch):
    """A short field is not a token: spin until the timeout and return an empty string."""
    naps = _patch_polling(monkeypatch, ['short'] * 10)
    got = asyncio.run(cloudflare_token_wait(_NullPage(), timeout_ms=3000, poll_ms=1000))

    assert got == '' and naps.calls == 3


def test_token_wait_min_len_boundary_is_accepted(monkeypatch):
    """Exactly `CLOUDFLARE_TOKEN_MIN_LEN` characters — already a token, one poll less of waiting."""
    reads = ['', 'T' * CLOUDFLARE_TOKEN_MIN_LEN]
    _patch_polling(monkeypatch, reads)

    assert asyncio.run(cloudflare_token_wait(
        _NullPage(), timeout_ms=3000, poll_ms=1000)) == 'T' * CLOUDFLARE_TOKEN_MIN_LEN


def test_token_wait_zero_timeout_gives_up_immediately(monkeypatch):
    """A zero budget — not a single poll, an empty string: it does not hang."""
    naps = _patch_polling(monkeypatch, [''])
    assert asyncio.run(cloudflare_token_wait(_NullPage(), timeout_ms=0)) == ''
    assert naps.calls == 0


# ————— fakes —————


def _ev(url, status):
    """A collection row in `cloudflare_watch` format."""
    return {'url': url, 'status': status}


class _WatchPage:
    """A page stand-in for `cloudflare_watch`: listeners and a manual response call."""

    def __init__(self):
        self.listeners = []

    def on(self, event, fn):
        assert event == 'response'
        self.listeners.append(fn)

    def remove_listener(self, event, fn):
        self.listeners.remove(fn)

    def emit(self, url, status):
        for fn in list(self.listeners):
            fn(_Response(url, status))


class _Response:
    def __init__(self, url, status):
        self.url = url
        self.status = status


class _Frame:
    """The challenge iframe frame: text on `body` or a crash (a detached frame)."""

    def __init__(self, url, text='', fail=False):
        self.url = url
        self._text = text
        self._fail = fail

    async def text_content(self, selector):
        assert selector == 'body'
        if self._fail:
            raise RuntimeError('frame detached')
        return self._text


def _frame_widget(text, fail=False):
    return _Frame('https://' + CLOUDFLARE_WIDGET_HOST + '/cdn-cgi/challenge-platform/h/b/f',
                  text=text, fail=fail)


def _state(frames):
    """One step of `cloudflare_widget_state` over fake frames."""
    page = _StatePage(frames)
    return asyncio.run(cloudflare_widget_state(page))


class _StatePage:
    def __init__(self, frames):
        self.frames = frames


class _EvalPage:
    """A page stand-in for `evaluate`: argument recording, a scripted result."""

    def __init__(self, result=None):
        self.result = result
        self.script = ''
        self.arg = None
        self.mouse = _Mouse()

    async def evaluate(self, script, arg=None):
        self.script, self.arg = script, arg
        return self.result


class _Mouse:
    def __init__(self):
        self.clicks = []

    async def click(self, x, y):
        self.clicks.append((x, y))


class _NullPage:
    """A dummy page: `cloudflare_token_read` is replaced, the page is never read."""


class _NoSleep:
    """A replacement for the module's `asyncio.sleep`: polling without real time, but by the tick."""

    def __init__(self):
        self.calls = 0

    async def sleep(self, seconds):
        self.calls += 1


def _patch_polling(monkeypatch, reads):
    """Token polls over the `reads` list (empty past its end) without sleep; returns the counter."""
    state = {'i': 0}

    async def fake_read(page):
        token = reads[state['i']] if state['i'] < len(reads) else ''
        state['i'] += 1
        return token

    naps = _NoSleep()
    monkeypatch.setattr(cf, 'cloudflare_token_read', fake_read)
    monkeypatch.setattr(cf, 'asyncio', naps)
    return naps
