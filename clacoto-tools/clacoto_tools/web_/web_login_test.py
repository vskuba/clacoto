"""Tests of the form login `web_login`: form parsing, login verdicts, the sweep with rotation.

httpx is puppeted entirely: the pages' answers are strings, there is no network batch. What
is taken apart are the decisions: how a miss differs from a lock, why a lock means "the pair
is unchecked", how the rotation pool survives a hang-up on another exit.
"""
import asyncio

import httpx
import pytest

from clacoto_tools.web_ import web_login

FORM_HTML = ('<html><body><form action="/login" method="post">'
             '<input name="username" type="text">'
             '<input name="password" type="password">'
             '<select name="zone"><option>1</option></select>'
             '<div class="alert alert-danger">Wrong login or password</div>'
             '</form></body></html>')


# ————— the form parsing —————

def test_form_reads_action_method_and_fail_marker(monkeypatch):
    """The form: action/method as they are, the failure alert — the miss's marker."""
    _client(monkeypatch, _Resp(FORM_HTML, 200))
    res = asyncio.run(web_login.web_login_form('https://s.example/login'))
    assert res['ok'] is True and res['status'] == 200
    assert res['action'] == '/login' and res['method'] == 'POST'
    assert res['fail_marker'] == 'Wrong login or password'


def test_form_defaults_method_post_without_form_refused(monkeypatch):
    """method not given — POST; a page without <form> is not a login questionnaire at all."""
    _client(monkeypatch, _Resp('<form><input name="u"></form>'))
    res = asyncio.run(web_login.web_login_form('https://s.example/x'))
    assert res['method'] == 'POST'
    _client(monkeypatch, _Resp('<html>stub</html>', 404))
    res = asyncio.run(web_login.web_login_form('https://s.example/x'))
    assert res['ok'] is False and res['status'] == 404


def test_form_field_names_all_found(monkeypatch):
    """All three field names are found — by them the caller substitutes the pair."""
    _client(monkeypatch, _Resp(FORM_HTML))
    res = asyncio.run(web_login.web_login_form('https://s.example/login'))
    assert set(res['fields']) == {'username', 'password', 'zone'}


def test_form_reports_password_field_type(monkeypatch):
    """The password type must reach the caller — by it the field is filled in."""
    _client(monkeypatch, _Resp(FORM_HTML))
    res = asyncio.run(web_login.web_login_form('https://s.example/login'))
    assert res['fields']['password'] == 'password'


def test_lock_marker_outranks_fail_marker(monkeypatch):
    """The lock page hands out the same alert as a miss: error_attempts decides first."""
    page = 'error_attempts: 10 ' + 'Wrong login or password'
    res = _try(monkeypatch, page, fail_marker='Wrong login or password')
    assert res['verdict'] == 'lock' and res['sign'] == web_login.LOGIN_LOCK


def test_fail_or_form_marker_is_miss_not_success(monkeypatch):
    """Either of the markers — "the form again", that is, a miss, not getting inside."""
    for kw in ({'fail_marker': 'wrong password'}, {'form_marker': 'name="username"'}):
        res = _try(monkeypatch, '<form><input name="username">wrong password', **kw)
        assert res['verdict'] == 'miss' and res['sign'] == 'login form'


def test_clean_answer_is_success_signed_by_title(monkeypatch):
    """Neither the lock nor the form — success; the sign — the taken `<title>` whole (a page snippet)."""
    res = _try(monkeypatch, '<html><title>Home | Site</title>panel</html>', 200)
    assert res['verdict'] == 'success' and res['sign'] == '<title>Home | Site</title>'


def test_transport_break_is_failure_signed_by_exception(monkeypatch):
    """The transport fell (not an http answer) — the error verdict with the exception's name, status 0."""
    res = _try(monkeypatch, '', raises=httpx.ConnectError('refused'))
    assert res == {'verdict': 'error', 'status': 0, 'sign': 'ConnectError'}


def test_proxy_travels_as_own_transport(monkeypatch):
    """A proxy — as a separate kw to the client: the shared cache-transport dies of a race."""
    seen = {}

    class C:
        def __init__(self, **kw):
            seen.update(kw)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, headers=None):
            return _Resp('<title>ok</title>')
    monkeypatch.setattr(httpx, 'AsyncClient', C)

    asyncio.run(web_login.web_login_try('https://s.example/l', 'u', 'p',
                                        proxy='http://198.51.100.4:8080'))
    assert seen['proxy'] == 'http://198.51.100.4:8080'

    seen.clear()
    asyncio.run(web_login.web_login_try('https://s.example/l', 'u', 'p'))
    assert 'proxy' not in seen                      # without a proxy — the current exit


def test_sweep_stops_at_first_hit(monkeypatch):
    """The first hit ends the sweep: further pairs are not tugged."""
    res, used = _sweep(monkeypatch, [('a', '1'), ('b', '2'), ('c', '3')],
                       {'a': 'miss', 'b': 'success', 'c': 'miss'})
    assert res['verdict'] == 'success' and res['hit'] == ('b', '2')
    assert res['tested'] == 2 and res['skipped'] == 0


def test_sweep_all_misses_counts_every_pair(monkeypatch):
    """Solid misses — 'miss', every pair counted, the proxy without a pool is empty."""
    res, used = _sweep(monkeypatch, [('a', '1'), ('b', '2')],
                       {'a': 'miss', 'b': 'miss'})
    assert res['verdict'] == 'miss' and res['tested'] == 2
    assert [p for _, p in used] == ['', '']


def test_sweep_lock_burns_proxy_and_retries_same_pair(monkeypatch):
    """A lock — the pair is NOT checked: from a burned exit we try the same login anew."""
    ports = iter(['http://p1', 'http://p2'])
    burned = []
    pool = {'next': lambda: next(ports, ''), 'burn': burned.append}
    res, used = _sweep(monkeypatch, [('a', '1')], {'a': ['lock', 'miss']}, pool=pool)
    assert res == {'verdict': 'miss', 'hit': None, 'tested': 1, 'skipped': 0}
    assert burned == ['http://p1'] and [p for _, p in used] == ['http://p1', 'http://p2']


def test_sweep_lock_without_pool_skips_pair(monkeypatch):
    """A lock without a pool has nothing to repeat with: the pair goes to skipped, not to tested."""
    res, used = _sweep(monkeypatch, [('a', '1')], {'a': 'lock'})
    assert res['verdict'] == 'miss' and res['tested'] == 0 and res['skipped'] == 1


def test_sweep_exhausted_pool_stops_with_exhausted(monkeypatch):
    """No pool left — the 'exhausted' verdict, the unchecked pairs go to skipped."""
    ports = iter(['http://p1'])
    pool = {'next': lambda: next(ports, ''), 'burn': lambda p: None}
    res, used = _sweep(monkeypatch, [('a', '1'), ('b', '2')], {'a': 'error'}, pool=pool)
    assert res['verdict'] == 'exhausted' and res['tested'] == 0 and res['skipped'] == 1


class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


def _client(monkeypatch, resp=None, raises=None):
    """An AsyncClient puppet for one get/post: hands out resp or raises raises."""
    class C:
        def __init__(self, **kw):
            self.kw = kw

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            if raises:
                raise raises
            return resp

        async def post(self, url, data=None, headers=None):
            if raises:
                raise raises
            return resp
    monkeypatch.setattr(httpx, 'AsyncClient', C)
    return C


# ————— the login verdicts —————

def _try(monkeypatch, text, status=200, raises=None, **kw):
    _client(monkeypatch, _Resp(text, status), raises)
    return asyncio.run(web_login.web_login_try('https://s.example/login',
                                              'u', 'p', **kw))


# ————— the pair sweep with rotation —————

def _sweep(monkeypatch, pairs, script, pool=None, workers=1):
    """A sweep run with scripted verdicts per login (a list — per attempts)."""
    used = []

    async def fake(url, user, pwd, uf, pf, fail_marker='', form_marker='',
                   lock_marker=web_login.LOGIN_LOCK, proxy='', timeout=15):
        used.append((user, proxy))
        v = script[user]
        return {'verdict': v.pop(0) if isinstance(v, list) else v,
                'status': 200, 'sign': ''}
    monkeypatch.setattr(web_login, 'web_login_try', fake)
    res = asyncio.run(web_login.web_login_sweep(pairs, 'https://s/l', pool or {},
                                                workers=workers))
    return res, used
