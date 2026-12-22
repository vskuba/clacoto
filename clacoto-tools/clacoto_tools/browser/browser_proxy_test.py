"""Browser exit-check tests — offline: the container is substituted, Chromium is not opened.

The deals the proxy picking rests on get checked: an empty exit goes as an empty
STRING (the container schema rejects `None` with code 422), the fingerprint is laid out at
session opening, the session is closed under any outcome except success with `keep=True`, a refusal
comes back in words and never throws, and the winner is the first fit one by
list order, not whoever answered faster.
"""
import asyncio

import pytest

import clacoto_tools.browser.browser_proxy as proxy

TARGET = 'https://shop.test/'
BASE = 'http://container.test:8000'
AGENT = {'user_agent': 'Safari/18.6', 'viewport': {'width': 390, 'height': 844}}


# ————— one check —————

def test_proxy_reach_sends_an_empty_proxy_as_a_string(monkeypatch):
    """The container schema rejects `None` with 422 — the no-proxy check would stop working."""
    container = _wire(monkeypatch, _ok())

    _run(proxy.browser_proxy_reach('', TARGET))

    assert container.payload('POST', '/browser/session')['proxy'] == ''


def test_proxy_reach_passes_the_proxy_as_it_was_given(monkeypatch):
    container = _wire(monkeypatch, _ok())

    _run(proxy.browser_proxy_reach('203.0.113.7:8080', TARGET))

    assert container.payload('POST', '/browser/session')['proxy'] == '203.0.113.7:8080'


def test_proxy_reach_spreads_the_agent_into_the_session_opening(monkeypatch):
    """The fingerprint is a context property: by a later trip it can never be set."""
    container = _wire(monkeypatch, _ok())

    _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET, agent=AGENT))

    assert container.payload('POST', '/browser/session') == {'proxy': '203.0.113.1:80', **AGENT}


def test_proxy_reach_waits_for_the_page_and_not_for_the_pager(monkeypatch):
    """`domcontentloaded` is the shared deal of all checks; had we waited for full load, we would drown on counters."""
    container = _wire(monkeypatch, _ok())

    _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET, timeout_ms=1500))

    assert container.payload('POST', '/browser/session/s1/goto') == {
        'url': TARGET, 'wait_until': proxy.BROWSER_PROXY_WAIT, 'timeout_ms': 1500}


def test_proxy_reach_turns_a_string_timeout_into_a_number(monkeypatch):
    """Addresses and timeouts come from the config as strings; Playwright expects a number of milliseconds."""
    container = _wire(monkeypatch, _ok())

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET, timeout_ms='2500'))

    assert container.payload('POST', '/browser/session/s1/goto')['timeout_ms'] == 2500
    assert got['ok']


def test_proxy_reach_counts_a_bad_timeout_as_a_failure(monkeypatch):
    """A fractional string is not a number of milliseconds: the answer must be words, not an exception."""
    _wire(monkeypatch, _ok())

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET, timeout_ms='2500.9'))

    assert not got['ok'] and '2500.9' in got['error'] and got['session_id'] == ''


def test_proxy_reach_closes_the_session_after_a_successful_probe(monkeypatch):
    """A dropped session holds a Chromium tab until the shared container restarts."""
    container = _wire(monkeypatch, _ok())

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert ('DELETE', '/browser/session/s1', None) == tuple(
        container.calls[-1][:3])
    assert got['ok'] and got['session_id'] == ''


def test_proxy_reach_keeps_the_session_when_somebody_asked(monkeypatch):
    """The winner's session is taken into work: closing it here would cut the trip off."""
    container = _wire(monkeypatch, _ok('s9'))

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET, keep=True))

    assert got['session_id'] == 's9'
    assert 'DELETE' not in [call[0] for call in container.calls]


def test_proxy_reach_closes_a_session_that_failed_to_open(monkeypatch):
    """A refusal is no reason to drop a session: it is already started and already holds a tab."""
    container = _wire(monkeypatch, {'/browser/session': {'session': {'session_id': 's1'}},
                                    '/browser/session/s1/goto': TimeoutError('')})

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert not got['ok'] and ('DELETE', '/browser/session/s1') in [(c[0], c[1]) for c in container.calls]


def test_proxy_reach_reports_a_container_without_a_session(monkeypatch):
    """With no session id there is nowhere to go — and no trip needed, the answer must say so plainly."""
    container = _wire(monkeypatch, {'/browser/session': {'session': {}}})

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert got == {'ok': False, 'ms': got['ms'], 'error': 'the container started no session',
                   'session_id': ''}
    assert container.paths() == ['/browser/session']


def test_proxy_reach_keeps_only_the_first_line_of_the_reason(monkeypatch):
    """`Page.goto` brings a twenty-line call log: a human needs the gist, not a traceback."""
    _wire(monkeypatch, {'/browser/session': {'session': {'session_id': 's1'}},
                        '/browser/session/s1/goto': RuntimeError(
                            'Timeout 20000ms exceeded.\nCall log:\n  - navigating to ' + TARGET)})

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert got['error'] == 'Timeout 20000ms exceeded.'


def test_proxy_reach_names_the_exception_when_it_said_nothing(monkeypatch):
    """Playwright's timeout has empty text — staying with an empty reason is not on."""
    _wire(monkeypatch, {'/browser/session': {'session': {'session_id': 's1'}},
                        '/browser/session/s1/goto': TimeoutError('')})

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert got['error'] == 'TimeoutError'


def test_proxy_reach_never_raises(monkeypatch):
    """Checks run over a list: one dead row must not drop the rest."""
    _wire(monkeypatch, {'/browser/session': ConnectionError('container down')})

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert got['ok'] is False and got['error'] == 'container down' and got['session_id'] == ''


def test_proxy_reach_swallows_a_refusal_to_close(monkeypatch):
    """The session could die together with the container: replacing the proxy answer with a complaint is not on."""
    _wire(monkeypatch, {'/browser/session': {'session': {'session_id': 's1'}},
                        '/browser/session/s1/goto': {'status': 'ok'},
                        '/browser/session/s1': ConnectionError('already closed')})

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert got['ok'] is True and got['error'] == ''


def test_proxy_reach_sends_every_hop_to_the_same_container(monkeypatch):
    container = _wire(monkeypatch, _ok(), BASE)

    _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET, base=BASE))

    assert [call[3] for call in container.calls] == [BASE] * 3


def test_proxy_reach_measures_its_own_visit(monkeypatch):
    _wire(monkeypatch, _ok())

    got = _run(proxy.browser_proxy_reach('203.0.113.1:80', TARGET))

    assert isinstance(got['ms'], int) and got['ms'] >= 0


# ————— the reason in words —————

def test_proxy_why_cuts_the_call_log_and_the_whole_line():
    assert proxy._why(RuntimeError('first\nsecond\nthird')) == 'first'


def test_proxy_why_falls_back_to_the_class_name():
    assert proxy._why(RuntimeError('   \n  ')) == 'RuntimeError'


def test_proxy_why_caps_the_reason_at_two_hundred():
    assert len(proxy._why(RuntimeError('x' * 500))) == 200


def test_proxy_pick_without_anything_to_try(monkeypatch):
    _pick_wire(monkeypatch, _Checker({}))

    got = _run(proxy.browser_proxy_pick([], TARGET))

    assert got == {'proxy': '', 'ms': 0, 'tried': 0, 'errors': {}, 'session_id': ''}


def test_proxy_pick_takes_the_first_workable_not_the_fastest(monkeypatch):
    """The list's order is knowledge the check round collected; one trip's speed does not cancel it."""
    checked = []

    async def reach(one, target, timeout_ms=proxy.BROWSER_PROXY_TIMEOUT_MS, keep=False,
                    agent=None, base=''):
        checked.append(one)
        await asyncio.sleep(0.05 if one == 'a' else 0)

        return {'ok': one in ('a', 'b'), 'ms': 5, 'error': '' if one == 'a' else 'silent',
                'session_id': ''}

    monkeypatch.setattr(proxy, 'browser_proxy_reach', reach)

    got = _run(proxy.browser_proxy_pick(['a', 'b', 'c'], TARGET, limit=3))

    assert got['proxy'] == 'a' and got['tried'] == 3 and len(checked) == 3


def test_proxy_pick_skips_the_ones_that_failed_and_says_why(monkeypatch):
    _pick_wire(monkeypatch, _Checker({'a': 'timeout', 'b': 'container down', 'c': ''}))

    got = _run(proxy.browser_proxy_pick(['a', 'b', 'c'], TARGET, limit=2))

    assert got['proxy'] == 'c' and got['tried'] == 3
    assert got['errors'] == {'a': 'timeout', 'b': 'container down'}


def test_proxy_pick_stops_after_the_batch_that_found_one(monkeypatch):
    """A batch is run to its end, the next ones are not: an extra trip into a live tab is costly."""
    checker = _pick_wire(monkeypatch, _Checker({'a': '', 'b': 'silent', 'c': '', 'd': ''}))

    _run(proxy.browser_proxy_pick(['a', 'b', 'c', 'd'], TARGET, limit=2))

    assert sorted(checker.checked) == ['a', 'b']


def test_proxy_pick_batches_no_more_than_the_limit(monkeypatch):
    """Each check is a live Chromium tab; twenty at once eat the shared container."""
    checker = _pick_wire(monkeypatch, _Checker({one: 'silent' for one in 'abcde'}))

    _run(proxy.browser_proxy_pick(list('abcde'), TARGET, limit=2))

    assert checker.max_live <= 2 and checker.max_live > 0


def test_proxy_pick_closes_the_extra_winning_sessions(monkeypatch):
    """The winner is one, but several tabs opened in the batch — someone must close them."""
    checker = _pick_wire(monkeypatch, _Checker({'a': '', 'b': ''}))

    got = _run(proxy.browser_proxy_pick(['a', 'b'], TARGET, keep=True, limit=2))

    assert got['proxy'] == 'a' and got['session_id'] == 'sess-a'
    assert checker.closed == ['sess-b']


def test_proxy_pick_passes_keep_and_the_agent_down(monkeypatch):
    """The fingerprint must be laid out at opening: the winner's session leaves into work as is."""
    seen = []

    async def reach(one, target, timeout_ms=proxy.BROWSER_PROXY_TIMEOUT_MS, keep=False,
                    agent=None, base=''):
        seen.append((keep, agent))

        return {'ok': True, 'ms': 1, 'error': '', 'session_id': ''}

    monkeypatch.setattr(proxy, 'browser_proxy_reach', reach)

    _run(proxy.browser_proxy_pick(['a'], TARGET, keep=True, agent=AGENT))

    assert seen == [(True, AGENT)]


def test_proxy_pick_ignores_empty_rows_and_stringifies_the_rest(monkeypatch):
    """The list comes from the config: empty strings and numbers must not become an exit."""
    checker = _pick_wire(monkeypatch, _Checker({'8080': 'silent', 'a': ''}))

    got = _run(proxy.browser_proxy_pick(['', None, 'a', 8080], TARGET, limit=4))

    assert got['proxy'] == 'a' and got['tried'] == 2


def test_proxy_pick_survives_a_zero_limit(monkeypatch):
    """A zero limit must not turn into an endless loop on an empty step."""
    checker = _pick_wire(monkeypatch, _Checker({'a': 'silent', 'b': ''}))

    got = _run(proxy.browser_proxy_pick(['a', 'b'], TARGET, limit=0))

    assert got['proxy'] == 'b' and got['tried'] == 2 and checker.max_live == 1


def test_proxy_pick_says_nothing_worked_when_nothing_worked(monkeypatch):
    _pick_wire(monkeypatch, _Checker({'a': 'silent', 'b': 'timeout'}))

    got = _run(proxy.browser_proxy_pick(['a', 'b'], TARGET, limit=2))

    assert got['proxy'] == '' and got['tried'] == 2 and got['session_id'] == ''
    assert got['errors'] == {'a': 'silent', 'b': 'timeout'}


class _Container:
    """The stand-in container: remembers the trips and the addresses they went to."""

    def __init__(self, answers: dict, base: str = ''):
        self.answers = answers
        self.base = base
        self.calls = []

    async def __call__(self, method: str, path: str, payload=None,
                       timeout=None, base: str = ''):
        self.calls.append((method, path, payload, base))
        # The answer is found by the longest matching prefix: '/browser/session/s1/goto'
        # would otherwise fall into '/browser/session' and a path refusal would not show at all.
        matched = [(name, answer) for name, answer in self.answers.items()
                   if path.startswith(name)]
        if not matched:
            return {}

        answer = max(matched, key=lambda item: len(item[0]))[1]
        if isinstance(answer, Exception):
            raise answer

        return answer

    def paths(self) -> list:
        return [call[1] for call in self.calls]

    def payload(self, method: str, path_start: str) -> dict:
        for mode, path, payload, _ in self.calls:
            if mode == method and path.startswith(path_start):
                return payload or {}

        raise AssertionError(f'{method} {path_start} never happened: {self.paths()}')


def _ok(session_id: str = 's1'):
    return {'/browser/session': {'session': {'session_id': session_id}},
            '/browser/session/s1/goto': {'status': 'ok'},
            '/browser/session/s1': {'status': 'ok'}}


def _run(coro):
    return asyncio.run(coro)


def _wire(monkeypatch, answers: dict, base: str = '') -> _Container:
    container = _Container(answers, base)
    monkeypatch.setattr(proxy, 'browser_upstream_request', container)

    return container


# ————— picking from a list —————

class _Checker:
    """Stand-in checks: a dict value is the refusal reason, empty — the exit is fit."""

    def __init__(self, verdicts: dict, delay: float = 0.0):
        self.verdicts = verdicts
        self.delay = delay
        self.checked = []
        self.live = 0
        self.max_live = 0

    async def __call__(self, one, target, timeout_ms=proxy.BROWSER_PROXY_TIMEOUT_MS,
                       keep=False, agent=None, base=''):
        self.checked.append(one)
        self.live += 1
        self.max_live = max(self.max_live, self.live)
        try:
            await asyncio.sleep(self.delay)
            reason = self.verdicts.get(one, '')
            if reason:
                return {'ok': False, 'ms': 5, 'error': reason, 'session_id': ''}

            return {'ok': True, 'ms': 5, 'error': '',
                    'session_id': f'sess-{one}' if keep else ''}
        finally:
            self.live -= 1


def _pick_wire(monkeypatch, checker: _Checker) -> _Checker:
    async def close(session_id: str, base: str = ''):
        checker.closed.append(session_id)

    checker.closed = []
    monkeypatch.setattr(proxy, 'browser_proxy_reach', checker)
    monkeypatch.setattr(proxy, '_close', close)

    return checker
