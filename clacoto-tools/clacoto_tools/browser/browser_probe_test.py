"""Page-recon tests — offline: the container is substituted, no live browser needed.

The decisions that need no Chromium get checked: the walk order (the navigation is added
by itself), the snapshot in the same session as the steps, closing the session under any outcome, a refusal
as a field instead of an exception, and role trimming. The container trips themselves are intercepted on
`browser_upstream_request` — not one request leaves.
"""
import asyncio

import pytest

import clacoto_tools.browser.browser_probe as probe

URL = 'https://shop.test/cart'
PROXY = '198.51.100.4:8080'


SHOT = {'url': URL, 'title': 'Cart', 'elements': [
    {'role': 'textbox', 'name': 'E-mail', 'selector': '#email'},
    {'role': 'button', 'name': 'Checkout', 'selector': 'button.checkout'},
]}


# ————— element picking —————

def test_probe_fit_keeps_named_roles_with_a_selector():
    """Without a selector an element has nothing to ask a scenario about, a foreign role is not needed at all."""
    rows = [{'role': 'textbox', 'name': 'E-mail', 'selector': '#email'},
            {'role': 'img', 'name': 'Logo', 'selector': 'img.logo'},
            {'role': 'button', 'name': 'Silent', 'selector': ''}]

    assert probe._probe_fit(rows, ('textbox',)) == [
        {'role': 'textbox', 'name': 'E-mail', 'selector': '#email'}]


def test_probe_fit_without_roles_shows_everything():
    """An empty role list — "show them all": a person prunes the extra by themselves."""
    rows = [{'role': 'img', 'name': 'Logo', 'selector': 'img.logo'}]

    assert probe._probe_fit(rows, ()) == [
        {'role': 'img', 'name': 'Logo', 'selector': 'img.logo'}]


def test_probe_fit_keeps_the_page_order():
    """The snapshot's order is the page's order; sorting would hide what comes after what."""
    rows = [{'role': 'button', 'name': 'Second', 'selector': '.b'},
            {'role': 'textbox', 'name': 'First', 'selector': '.a'}]

    assert [row['selector'] for row in probe._probe_fit(rows, ())] == ['.b', '.a']


# ————— steps before the snapshot —————

def test_probe_page_walk_starts_with_the_goto(monkeypatch):
    """Got an address — opens it then: without the navigation the first step dies on an empty tab."""
    container = _wire(monkeypatch, {'/browser/scenario/run': {'status': 'ok', 'session_id': 's1'},
                                    '/browser/snapshot': SHOT})

    _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.fast-order'},
                                             {'action': 'fill', 'selector': '#qty', 'value': '2'}]))

    walk = container.payload('/browser/scenario/run')['scenario']['steps']
    assert walk[0] == {'action': 'goto', 'url': URL}
    assert [step['action'] for step in walk[1:]] == ['click', 'fill']
    assert container.payload('/browser/scenario/run')['keep_session'] is True


def test_probe_page_snapshot_is_taken_in_the_same_session(monkeypatch):
    """A modal opened by a step lives in the same session by the time of the snapshot."""
    container = _wire(monkeypatch, {'/browser/scenario/run': {'status': 'ok', 'session_id': 's1'},
                                    '/browser/snapshot': SHOT})

    _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.fast-order'}],
                                  selector='.modal'))

    assert container.payload('/browser/snapshot') == {'session_id': 's1', 'url': '',
                                                      'selector': '.modal'}


def test_probe_page_without_steps_takes_a_temporary_shot(monkeypatch):
    container = _wire(monkeypatch, {'/browser/snapshot': SHOT})

    got = _run(probe.browser_probe_page(URL))

    assert container.paths() == ['/browser/snapshot']
    assert container.payload('/browser/snapshot') == {'session_id': '', 'url': URL, 'selector': ''}
    assert got['error'] == '' and got['title'] == 'Cart'


def test_probe_page_waits_the_long_way_round(monkeypatch):
    """Recon is slower than an ordinary request — on a live site that is the norm, not a hang."""
    container = _wire(monkeypatch, {'/browser/scenario/run': {'status': 'ok', 'session_id': 's1'},
                                    '/browser/snapshot': SHOT})

    _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}]))

    assert [call['timeout'] for call in container.calls] == [probe.BROWSER_PROBE_TIMEOUT] * 2


def test_probe_page_carries_the_proxy_into_the_walk(monkeypatch):
    """Recon with an exit goes by the same exit the scenario will take later."""
    container = _wire(monkeypatch, {'/browser/scenario/run': {'status': 'ok', 'session_id': 's1'},
                                    '/browser/snapshot': SHOT})

    _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}],
                                  proxy=PROXY))

    assert container.payload('/browser/scenario/run')['proxy'] == PROXY


def test_probe_page_shows_only_the_asked_roles(monkeypatch):
    _wire(monkeypatch, {'/browser/snapshot': _elements(
        {'role': 'textbox', 'name': 'E-mail', 'selector': '#email'},
        {'role': 'button', 'name': 'Add to cart', 'selector': '.add'},
        {'role': 'img', 'name': 'Banner', 'selector': 'img.banner'})})

    got = _run(probe.browser_probe_page(URL, roles=('textbox', 'button')))

    assert [row['role'] for row in got['elements']] == ['textbox', 'button']


# ————— outcome —————

def test_probe_page_closes_the_session_after_the_shot(monkeypatch):
    """A dropped session holds a Chromium tab until the container restarts."""
    kept: list = []
    _wire(monkeypatch, {'/browser/scenario/run': {'status': 'ok', 'session_id': 's1'},
                        '/browser/snapshot': SHOT}, kept)

    _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}]))

    assert kept == ['s1']


def test_probe_page_closes_the_session_when_the_shot_fails(monkeypatch):
    kept: list = []
    _wire(monkeypatch, {'/browser/scenario/run': {'status': 'ok', 'session_id': 's1'},
                        '/browser/snapshot': RuntimeError('snapshot did not come off')}, kept)

    got = _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}]))

    assert kept == ['s1'] and got['error'].startswith('snapshot did not come off')


def test_probe_page_never_raises(monkeypatch):
    """Recon is called from the panel: a foreign site need not answer and must not drop the page."""
    _wire(monkeypatch, {'/browser/snapshot': ConnectionError('container silent' + '!' * 300)})

    got = _run(probe.browser_probe_page(URL))

    assert got['elements'] == [] and len(got['error']) == 200


def test_probe_page_reports_the_steps_that_did_not_pass(monkeypatch):
    """A refusal of the steps is an answer about the steps, not an empty element list."""
    _wire(monkeypatch, {'/browser/scenario/run': {'status': 'error',
                                                  'error': 'step 2: locator not found'}})

    got = _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}]))

    assert got['error'] == 'step 2: locator not found' and got['elements'] == []


def test_probe_page_falls_back_to_words_when_the_walk_gave_no_reason(monkeypatch):
    _wire(monkeypatch, {'/browser/scenario/run': {'status': 'timeout'}})

    got = _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}]))

    assert got['error'] == 'steps did not pass'


def test_probe_page_closes_the_session_of_a_failed_walk(monkeypatch):
    kept: list = []
    _wire(monkeypatch, {'/browser/scenario/run': {'status': 'error', 'session_id': 's1',
                                                  'error': 'step 2 did not pass'}}, kept)

    _run(probe.browser_probe_page(URL, steps=[{'action': 'click', 'selector': '.x'}]))

    assert kept == ['s1']


def test_probe_page_carries_the_proxy_without_steps(monkeypatch):
    """The docstring's promise: recon goes where the scenario will go later."""
    container = _wire(monkeypatch, {'/browser/snapshot': SHOT})

    _run(probe.browser_probe_page(URL, proxy=PROXY))

    assert any(call['payload'].get('proxy') == PROXY for call in container.calls)


class _Container:
    """The stand-in container: remembers every trip, answers canned."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls = []

    async def __call__(self, method: str, path: str, payload=None,
                       timeout=None, base: str = ''):
        self.calls.append({'method': method, 'path': path, 'payload': payload,
                           'timeout': timeout, 'base': base})
        answer = self.answers[path]
        if isinstance(answer, Exception):
            raise answer

        return answer

    def paths(self) -> list:
        return [call['path'] for call in self.calls]

    def payload(self, path: str) -> dict:
        for call in self.calls:
            if call['path'] == path:
                return call['payload']

        raise AssertionError(f'never went to {path}: {self.paths()}')


def _close_spy(kept: list):
    async def close(session_id: str, base: str = ''):
        kept.append(session_id)

    return close


def _wire(monkeypatch, answers: dict, kept: list | None = None) -> _Container:
    container = _Container(answers)
    monkeypatch.setattr(probe, 'browser_upstream_request', container)
    monkeypatch.setattr(probe, 'browser_session_close', _close_spy(kept if kept is not None else []))

    return container


def _run(coro):
    return asyncio.run(coro)


def _elements(*rows: dict) -> dict:
    return {'url': URL, 'title': 'Cart', 'elements': list(rows)}
