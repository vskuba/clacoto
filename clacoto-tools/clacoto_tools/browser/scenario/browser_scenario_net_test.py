"""Network capture tests — offline: the page is a substitute, we call the listeners ourselves.

What matters is not that `page.on` was called, but that a repeat-fit
request gets into the record and what hurts later does not: someone else's session in the headers, an answer
appended to the wrong request, megabytes of body for the journal's sake. The listener lives inside
the engine, so part of the checks are — "did the run not collapse".
"""
import asyncio

import pytest

import clacoto_tools.browser.scenario.browser_scenario_net as net_mod
from clacoto_tools.browser.scenario.browser_scenario_net import (BROWSER_SCENARIO_NET_BODY_LIMIT,
                                                   browser_scenario_net_dump,
                                                   browser_scenario_net_new,
                                                   browser_scenario_net_start,
                                                   browser_scenario_net_stop)


# ————— a record about a request —————

def test_new_state_is_empty_and_listeners_free():
    assert browser_scenario_net_new() == {'rows': [], 'filter': '', 'handler': None,
                                          'answer': None}


def test_row_carries_what_a_replay_needs():
    """The capture's meaning is to replace a run with one HTTP request: address, method, type, and body."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/api/chat', method='POST',
                                  post_data='{"text":"hi"}', resource_type='xhr',
                                  headers={'content-type': 'application/json'}))

    [row] = net['rows']

    assert row['method'] == 'POST' and row['url'] == 'https://site/api/chat'
    assert row['kind'] == 'xhr' and row['body'] == '{"text":"hi"}'
    assert row['headers'] == {'content-type': 'application/json'}
    # "there was no answer yet" is None, not an empty answer: a cut-off request is told apart.
    assert row['status'] is None and row['answer'] == ''


def test_session_headers_are_never_recorded():
    """⚠ Checks safety, not volume: `cookie` and `authorization` are the session itself,
    if they left into `extract`, someone else's login lies in our database in plain text."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(headers={
        'cookie': 'session=abc123', 'authorization': 'Bearer t0ken',
        'referer': 'https://site/chat', 'content-type': 'text/plain;charset=UTF-8',
        'x-extra': 'which must not travel'}))

    [row] = net['rows']

    assert 'cookie' not in row['headers'] and 'authorization' not in row['headers']
    assert 'x-extra' not in row['headers'], 'the list is closed: what is not in it is not written'
    assert row['headers']['referer'] == 'https://site/chat'
    assert row['headers']['content-type'] == 'text/plain;charset=UTF-8'


def test_header_value_is_capped():
    """A header's value is cut in the journal: `accept` sometimes has kilometers, and the request's
    address is needed whole — it is below."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(headers={'accept': 'x' * 5000}))

    assert len(net['rows'][0]['headers']['accept']) == 200


def test_body_is_capped_and_get_has_no_body():
    """An upload's body is a megabyte; it does not travel whole into the journal. A GET has no body at all,
    and that is not the listener's error."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(post_data='a' * 100_000))
    page.fire('request', _Request(post_data=None))

    assert len(net['rows'][0]['body']) == BROWSER_SCENARIO_NET_BODY_LIMIT
    assert net['rows'][1]['body'] == ''


def test_long_url_is_capped_in_the_row():
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/' + 'p' * 5000 + '?q=1'))

    assert len(net['rows'][0]['url']) == 1000


@pytest.mark.parametrize(('url', 'needle', 'kept'), [
    ('https://site/api/chat', 'api/chat', True),
    ('https://site/api/chat', 'API', True),          # case does not matter
    ('https://site/api/chat', 'image', False),
])
def test_filter_keeps_only_matching_urls(url, needle, kept):
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net, needle)
    page.fire('request', _Request(url=url))

    assert len(net['rows']) == (1 if kept else 0)


def test_rows_are_capped():
    """The stream sends dozens of requests; without a cap the trace would swell to uselessness."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    for i in range(net_mod.BROWSER_SCENARIO_NET_LIMIT + 60):
        page.fire('request', _Request(url=f'https://site/{i}'))

    assert len(net['rows']) == net_mod.BROWSER_SCENARIO_NET_LIMIT


def test_broken_request_does_not_break_the_run():
    """⚠ The listener lives inside Playwright: an exception in it would drop not the step,
    but the whole run."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Boom())

    assert net['rows'] == []


def test_restart_watches_again_not_twice():
    """⚠ The second `net_watch` is "watch anew": otherwise the first capture's records would get into
    the second one and there would be nothing to tell which is which."""
    page = _Page()
    net = browser_scenario_net_new()
    browser_scenario_net_start(page, net, 'first')
    page.fire('request', _Request(url='https://site/first/1'))
    assert len(net['rows']) == 1

    track = browser_scenario_net_start(page, net, 'second')

    assert page.listeners('request') == 1 and page.listeners('response') == 1
    page.fire('request', _Request(url='https://site/first/1'))   # from the past capture
    page.fire('request', _Request(url='https://site/second/1'))

    assert [row['url'] for row in net['rows']] == ['https://site/second/1']
    assert track == 'watching "second"'


def test_track_line_names_the_filter():
    page, net = _Page(), browser_scenario_net_new()

    assert browser_scenario_net_start(page, net) == 'watching everything'
    assert browser_scenario_net_start(page, net, 'api/chat') == 'watching "api/chat"'


# ————— the answer to a request —————

def test_response_fills_the_last_unanswered_request_with_that_url():
    """⚠ The search from the end: one address is poked many times (status polls, retries),
    a search from the start would append the answer to the first of them."""
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/status'))
    page.fire('request', _Request(url='https://site/status'))

    page.fire('response', _Response(url='https://site/status', status=204))

    assert [row['status'] for row in net['rows']] == [None, 204]

    page.fire('response', _Response(url='https://site/status', status=200))

    assert [row['status'] for row in net['rows']] == [200, 204]


def test_response_after_an_answered_row_changes_nothing():
    """The third answer to the same two requests — not a new request and not spoiling the previous."""
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/x'))
    page.fire('response', _Response(url='https://site/x', status=200))

    page.fire('response', _Response(url='https://site/x', status=500))

    assert [row['status'] for row in net['rows']] == [200]


def test_response_to_a_request_we_never_recorded_is_dropped():
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net, '/api/')
    page.fire('response', _Response(url='https://site/static/app.js', status=200))

    assert net['rows'] == []


def test_response_of_truncated_url_still_finds_its_row():
    """The address cut in the record and in the answer listener must be identical: if they diverge —
    a long chat POST would have lived to the journal without a status."""
    url = 'https://site/api/chat?thread=' + 't' * 2000
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url=url))

    page.fire('response', _Response(url=url, status=201))

    assert net['rows'][0]['status'] == 201


def test_missing_status_becomes_zero_not_a_crash():
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/x'))
    page.fire('response', _Response(url='https://site/x', status=None))

    assert net['rows'][0]['status'] == 0


def test_json_answer_is_read_into_the_row():
    """⚠ 200 is "the server heard us". An application's refusal lives INSIDE the body: button
    pressed, answer 200, no order — without the body such a case cannot be parsed."""
    page, net = _Page(), browser_scenario_net_new()

    async def drive():
        browser_scenario_net_start(page, net)
        page.fire('request', _Request(url='https://site/order', method='POST'))
        page.fire('response', _Response(url='https://site/order', status=200,
                                        content_type='application/json; charset=utf-8',
                                        body='{"error":"out of stock"}'))
        await asyncio.sleep(0.05)

    asyncio.run(drive())

    assert net['rows'][0]['answer'] == '{"error":"out of stock"}'


def test_answer_body_is_capped():
    page, net = _Page(), browser_scenario_net_new()

    async def drive():
        browser_scenario_net_start(page, net)
        page.fire('request', _Request(url='https://site/log'))
        page.fire('response', _Response(url='https://site/log', content_type='text/plain',
                                        body='x' * 40_000))
        await asyncio.sleep(0.05)

    asyncio.run(drive())

    assert len(net['rows'][0]['answer']) == BROWSER_SCENARIO_NET_BODY_LIMIT


def test_binary_answer_is_not_downloaded():
    """Pictures and scripts: megabytes in memory for a journal line nobody
    will read. The body is read only for the parsable types."""
    page, net = _Page(), browser_scenario_net_new()
    response = _Response(url='https://site/pic.png', content_type='image/png', body='x' * 100)

    async def drive():
        browser_scenario_net_start(page, net)
        page.fire('request', _Request(url='https://site/pic.png'))
        page.fire('response', response)
        await asyncio.sleep(0.05)

    asyncio.run(drive())

    assert net['rows'][0]['answer'] == '' and response.reads == 0


def test_unreadable_body_leaves_the_row_and_the_run_alone():
    page, net = _Page(), browser_scenario_net_new()

    async def drive():
        browser_scenario_net_start(page, net)
        page.fire('request', _Request(url='https://site/x'))
        page.fire('response', _Response(url='https://site/x', content_type='application/json',
                                        body='boom', explode=True))
        await asyncio.sleep(0.05)

    asyncio.run(drive())

    assert net['rows'][0]['answer'] == '' and net['rows'][0]['status'] == 200


def test_body_reader_without_a_loop_is_quiet():
    """The listener is synchronous: outside the loop there are no tasks, and that is no reason to drop the step."""
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/x'))
    page.fire('response', _Response(url='https://site/x', content_type='application/json'))

    assert net['rows'][0]['status'] == 200 and net['rows'][0]['answer'] == ''


# ————— removing and handing out —————

def test_stop_removes_listeners_and_is_silent_about_nothing():
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    browser_scenario_net_stop(page, net)

    page.fire('request', _Request(url='https://site/x'))
    assert net['rows'] == [] and page.listeners('request') == 0

    browser_scenario_net_stop(page, net)          # a repeated one — silently
    browser_scenario_net_stop(page, None)          # a run without capture
    browser_scenario_net_stop(page, browser_scenario_net_new())


def test_dump_returns_rows_and_filters_over_them():
    """Watch wide, parse narrow: one run answers both "what leaves at all"
    and "but where does this go"."""
    page, net = _Page(), browser_scenario_net_new()
    browser_scenario_net_start(page, net)
    page.fire('request', _Request(url='https://site/api/chat'))
    page.fire('request', _Request(url='https://site/static/app.js'))
    browser_scenario_net_stop(page, net)

    assert [row['url'] for row in browser_scenario_net_dump(net)] == \
        ['https://site/api/chat', 'https://site/static/app.js']
    assert [row['url'] for row in browser_scenario_net_dump(net, 'API/CHAT')] == \
        ['https://site/api/chat']
    assert browser_scenario_net_dump(net, 'no-miss') == []


def test_dump_of_nothing_is_an_empty_list():
    assert browser_scenario_net_dump(None) == []
    assert browser_scenario_net_dump({}) == []


# ————— the substitutes —————


class _Page:
    """A substitute page: it folds listeners into a list and calls them by `fire`."""

    def __init__(self):
        self._handlers = {}

    def on(self, event, handler):
        self._handlers.setdefault(event, []).append(handler)

    def remove_listener(self, event, handler):
        held = self._handlers.get(event, [])
        if handler in held:
            held.remove(handler)

    def listeners(self, event):
        return len(self._handlers.get(event, []))

    def fire(self, event, subject):
        for handler in list(self._handlers.get(event, [])):
            handler(subject)


class _Request:
    def __init__(self, url='https://site/x', method='GET', post_data='', headers=None,
                 resource_type='document'):
        self.url, self.method, self.post_data = url, method, post_data
        self.headers = headers if headers is not None else {'content-type': 'text/plain'}
        self.resource_type = resource_type


class _Response:
    def __init__(self, url='https://site/x', status=200, content_type='application/json',
                 body='', explode=False):
        self.url, self.status, self.body = url, status, body
        self.headers = {'content-type': content_type}
        self.explode, self.reads = explode, 0

    async def text(self):
        self.reads += 1
        if self.explode:
            raise RuntimeError('body unavailable: the page already left')
        return self.body


class _Boom:
    """A request that dropped everything the listener tries to read."""

    @property
    def headers(self):
        raise RuntimeError('no connection')

    @property
    def post_data(self):
        raise RuntimeError('no connection')

    @property
    def resource_type(self):
        raise RuntimeError('no connection')

    @property
    def method(self):
        raise RuntimeError('no connection')

    @property
    def url(self):
        raise RuntimeError('no connection')
