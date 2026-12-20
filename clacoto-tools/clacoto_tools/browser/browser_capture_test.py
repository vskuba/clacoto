"""Tests for snapshots: frame plumbing, refusal instead of exception, long-page trimming.

The Playwright page is a stand-in: every `screenshot`/`evaluate` call is visible. What is
checked is the decision, not the mechanics: what to pay for a long page, what to do with stickies,
and that a failure must arrive as a dict, not a crash.
"""
import asyncio
import base64

import pytest

import clacoto_tools.browser.browser_capture as cap


# ————— element and whole page —————

def test_shot_returns_data_uri_and_weight():
    page = _Page(raw=b'JPEG\x00')
    answer = _run(cap.browser_capture_shot(page))

    assert answer['error'] == ''
    assert answer['bytes'] == len(b'JPEG\x00')
    assert base64.b64decode(answer['image'].split(',', 1)[1]) == b'JPEG\x00'
    assert answer['image'].startswith('data:image/jpeg;base64,')


def test_shot_failure_is_error_text_not_exception():
    """The frame hung — the snapshot must still answer: it is a debugging tool."""
    page = _Page(raises=TimeoutError('timeout 15000ms exceeded\n\ndetails\nmore details'))
    answer = _run(cap.browser_capture_shot(page))

    assert answer['image'] == '' and answer['bytes'] == 0
    assert answer['error'] == 'timeout 15000ms exceeded'


def test_shot_error_without_message_uses_exception_name():
    answer = _run(cap.browser_capture_shot(_Page(raises=RuntimeError(''))))

    assert answer['error'] == 'RuntimeError'


def test_shot_error_text_cut_to_200():
    answer = _run(cap.browser_capture_shot(_Page(raises=RuntimeError('x' * 500))))

    assert len(answer['error']) == 200


# ————— sticky —————

def test_selector_shot_waits_then_cuts_element():
    page = _Page()
    answer = _run(cap.browser_capture_shot(page, selector='#pay'))

    assert answer['error'] == ''
    assert ('locator', '#pay') in page.calls
    assert ('locator_wait', 'visible') in page.calls
    """With a crop by element the tamer isn't even called: `clip` and full page don't pair up anyway."""
    assert not any(name == 'screenshot' for name, _ in page.calls)


def test_selector_missing_comes_back_as_error():
    page = _Page(locator_raises=TimeoutError('element not found'))
    answer = _run(cap.browser_capture_shot(page, selector='#none'))

    assert answer['image'] == '' and 'element not found' in answer['error']


def test_selector_and_full_flag_prefer_selector():
    """Before a whole-page frame stickies get tamed, and always given back after."""
    page = _Page()
    _run(cap.browser_capture_shot(page, selector='#pay', full_page=True))

    assert not any(name == 'evaluate' for name, _ in page.calls)
    assert ('locator', '#pay') in page.calls


    """The shot failed — the tamers must still come off: the next step will click on the header."""


def test_full_flag_tames_sticky_before_and_restores_after():
    page = _Page()
    _run(cap.browser_capture_shot(page, full_page=True))

    evaluated = [script for name, script in page.calls if name == 'evaluate']
    assert evaluated[0] is cap.BROWSER_CAPTURE_FLAT_JS
    assert evaluated[-1] is cap.BROWSER_CAPTURE_UNFLAT_JS


def test_sticky_marks_restored_even_when_shot_fails():
    """The shot failed — the tamers must still come off: the next step will click on the header."""
    page = _Page(raises=TimeoutError('hung'))
    answer = _run(cap.browser_capture_shot(page, full_page=True))

    assert answer['error'] != ''
    evaluated = [script for name, script in page.calls if name == 'evaluate']
    assert evaluated[-1] is cap.BROWSER_CAPTURE_UNFLAT_JS


def test_flat_failure_swallowed_silently():
    """The tamer's own failure must not break either the shot or the restore."""
    page = _Page()

    async def _boom(script):
        if script is cap.BROWSER_CAPTURE_FLAT_JS:
            raise RuntimeError('context destroyed')
        return 0

    page.evaluate = _boom
    answer = _run(cap.browser_capture_shot(page, full_page=True))

    assert answer['error'] == ''


# ————— trimming a long page —————

def test_tall_content_is_clipped_to_max_height_from_top():
    page = _Page(tall=40000, wide=900)
    _run(cap.browser_capture_shot(page, full_page=True))

    shot = [kw for name, kw in page.calls if name == 'screenshot'][-1]
    assert shot['clip'] == {'x': 0, 'y': 0, 'width': 900,
                            'height': cap.BROWSER_CAPTURE_FULL_MAX_HEIGHT}
    assert 'full_page' not in shot, 'clip and full_page together — paying twice'


def test_short_content_shoots_whole_without_clip():
    page = _Page(tall=1200, wide=900)
    _run(cap.browser_capture_shot(page, full_page=True))

    shot = [kw for name, kw in page.calls if name == 'screenshot'][-1]
    assert shot.get('full_page') is True and 'clip' not in shot


def test_unmeasurable_content_still_shoots():
    """The height didn't measure — we shoot as is; the mystery of height is no reason to lose the frame."""
    page = _Page(tall=1, wide=1, eval_raises=RuntimeError('no context'))
    answer = _run(cap.browser_capture_shot(page, full_page=True))

    # evaluate fails inside _capture_long and is quenched there: the frame goes without clip
    assert answer['error'] == ''
    shot = [kw for name, kw in page.calls if name == 'screenshot'][-1]
    assert shot.get('full_page') is True and 'clip' not in shot


# ————— PDF —————

def test_pdf_keeps_backgrounds():
    page = _Page(raw=b'%PDF-1.4')
    answer = _run(cap.browser_capture_pdf(page))

    assert answer['pdf'].startswith('data:application/pdf;base64,')
    assert page.calls[-1] == ('pdf', {'print_background': True, 'landscape': False})


def test_pdf_error_headless_only_comes_back_as_text():
    page = _Page(raises=RuntimeError('Printing failed'))
    answer = _run(cap.browser_capture_pdf(page))

    assert answer['pdf'] == '' and answer['error'] == 'Printing failed'


# ————— the tamer: JS constants —————

def test_flat_js_rules_keep_dialogs_and_hide_small_fixed():
    """A modal (a dialog or a large one) stays untouched; sticky — static, small fixed — hidden."""
    js = cap.BROWSER_CAPTURE_FLAT_JS

    assert "role=dialog" in js and "aria-modal" in js
    assert "'sticky'" in js and "'static'" in js
    assert "visibility" in js and "hidden" in js
    # tamed nodes are remembered and returned — the page is live
    assert '__browserShotTouched' in js
    assert 'cssText' in cap.BROWSER_CAPTURE_UNFLAT_JS


class _Locator:
    def __init__(self, page, raises=None):
        self.page = page
        self.raises = raises

    @property
    def first(self):
        return self

    async def wait_for(self, state='', timeout=0):
        self.page.calls.append(('locator_wait', state))
        if self.raises:
            raise self.raises

    async def screenshot(self, **kwargs):
        self.page.calls.append(('locator_shot', kwargs))
        return self.page.raw


class _Page:
    """Frame `raw`; `raises` — what screenshot/evaluate answers with; viewport sizes — tall/wide."""

    def __init__(self, raw=b'AB', raises=None, tall=0, wide=0, locator_raises=None,
                 eval_raises=None):
        self.raw = raw
        self.raises = raises
        self.eval_raises = eval_raises
        self.tall = tall
        self.wide = wide
        self.locator_raises = locator_raises
        self.calls = []

    async def screenshot(self, **kwargs):
        self.calls.append(('screenshot', kwargs))
        if self.raises:
            raise self.raises
        return self.raw

    async def pdf(self, **kwargs):
        self.calls.append(('pdf', kwargs))
        if self.raises:
            raise self.raises
        return self.raw

    async def evaluate(self, script):
        self.calls.append(('evaluate', script))
        if self.eval_raises:
            raise self.eval_raises
        if self.raises and 'scrollHeight' in script:
            raise self.raises
        if 'Height' in script:
            return self.tall
        if 'Width' in script:
            return self.wide
# ————— the ordinary frame —————

    def locator(self, selector):
        self.calls.append(('locator', selector))
        return _Locator(self, self.locator_raises)


def _run(coro):
    return asyncio.run(coro)
