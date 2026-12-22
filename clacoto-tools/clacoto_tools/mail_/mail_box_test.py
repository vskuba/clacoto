"""Tests for `mail_box`: the mail.tm dialogue and letter-body parsing — offline, client is a stand-in.

The network is replaced with an `httpx.AsyncClient` fake: what is checked is call
order (account first, then token), `hydra:member`/`member` parsing, the Bearer
header, error shapes, and the pure logic of `mail_box_links` — not one packet out.
"""
import asyncio
import re
from types import SimpleNamespace

import httpx
import pytest

import clacoto_tools.mail_.mail_box as mail_box
from clacoto_tools.mail_.mail_box import mail_box_links, mail_box_letters, mail_box_new


# ————— creating the box —————

def test_new_returns_login_password_and_token(monkeypatch):
    """The normal round: domains -> accounts -> token; login and password of our own shape."""
    fake, log = _client(_new_routes())
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    assert got['ok'] is True and got['error'] == '' and got['token'] == 'T-1'
    assert re.fullmatch(r'agent-[0-9a-f]{6}@bx\.test', got['login']), got['login']
    assert re.fullmatch(r'Xq7![0-9a-f]{12}', got['password']), got['password']
    assert [u.split(mail_box.API)[-1] for _, u, _ in log] == ['/domains', '/accounts', '/token']


def test_new_token_exchange_carries_created_credentials(monkeypatch):
    """The token is traded for exactly the address and password we created ourselves."""
    fake, log = _client(_new_routes())
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    creds = {'address': got['login'], 'password': got['password']}
    assert log[1][2]['json'] == creds           # created the account
    assert log[2][2]['json'] == creds           # traded the token with the same


def test_new_understands_old_member_key(monkeypatch):
    """The old mail.tm puts domains in `member`, not `hydra:member` — the address builds from either."""
    fake, _ = _client(_new_routes({'member': [{'domain': 'old.test'}]}))
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    assert got['ok'] is True and got['login'].endswith('@old.test')


def test_new_account_rejected_names_status_and_skips_token(monkeypatch):
    """No account created — no token is wheedled out, and the refusal code is named in words."""
    routes = {'/domains': _Resp({'hydra:member': [{'domain': 'bx.test'}]}),
              '/accounts': _Resp(status=422)}
    fake, log = _client(routes)
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    assert got['ok'] is False and got['error'] == 'account 422'
    assert got['login'] == '' and got['token'] == ''
    assert len(log) == 2                        # there was no /token call


def test_new_token_rejected_keeps_credentials_but_not_token(monkeypatch):
    """The mail service refused the exchange — we hand back the address and password, the token empty."""
    routes = _new_routes()
    routes['/token'] = _Resp({'detail': 'nope'}, status=401)
    fake, _ = _client(routes)
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    assert got['ok'] is False and got['token'] == ''
    assert got['login'].endswith('@bx.test') and got['password'].startswith('Xq7!')
    assert got['error'] == 'the mail service returned no token'


def test_new_token_answer_without_token_field_is_named(monkeypatch):
    """A 200 without a `token` field — a named error, not a KeyError escaping."""
    routes = _new_routes()
    routes['/token'] = _Resp({}, status=200)
    fake, _ = _client(routes)
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    assert got['ok'] is False and got['error'] == 'KeyError'


def test_new_network_failure_is_named_not_raised(monkeypatch):
    """The network dies — out comes a dict naming the trouble, not an exception."""
    fake, _ = _client({}, boom=httpx.ConnectError('no route'))
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_new())

    assert got == {'ok': False, 'login': '', 'password': '', 'token': '',
                   'error': 'ConnectError'}


# ————— reading letters —————

def test_letters_parse_fields_links_and_new_ids(monkeypatch):
    """A list letter: id, sender, subject, links from introText; `new` — the fresh ids."""
    payload = {'hydra:member': [{'id': '7', 'from': {'address': 'hi@site.test'},
                                 'subject': 'Confirm',
                                 'introText': 'go https://site.test/a?k=1 now'}]}
    fake, log = _client({'/messages': _Resp(payload)})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters({'login': 'a@bx.test', 'token': 'T-1'}))

    assert got['ok'] is True and got['new'] == ['7'] and got['error'] == ''
    [letter] = got['letters']
    assert letter['id'] == '7' and letter['from'] == 'hi@site.test'
    assert letter['subject'] == 'Confirm'
    assert letter['links'] == ['https://site.test/a?k=1']


def test_letters_send_box_token_as_bearer(monkeypatch):
    """The box is recognized by the `Authorization: Bearer <token>` header."""
    fake, log = _client({'/messages': _Resp({'hydra:member': []})})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    asyncio.run(mail_box_letters({'login': 'a@bx.test', 'token': 'T-1'}))

    assert log[0][2]['headers'] == {'Authorization': 'Bearer T-1'}


def test_letters_seen_ids_are_excluded(monkeypatch):
    """`seen` — so the next pass does not repeat the old letters."""
    payload = {'hydra:member': [_msg('7'), _msg('8')]}
    fake, _ = _client({'/messages': _Resp(payload)})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters(_box(), seen=['7']))

    assert [l['id'] for l in got['letters']] == ['8'] and got['new'] == ['8']


def test_letters_intro_capped_at_120_chars(monkeypatch):
    """The greeting goes into the output trimmed — no 300-character sheet is dragged in."""
    payload = {'hydra:member': [{'id': '1', 'introText': 'word ' * 60}]}
    fake, _ = _client({'/messages': _Resp(payload)})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters(_box()))

    assert len(got['letters'][0]['intro']) == 120


def test_letters_understands_old_member_key(monkeypatch):
    """The same fallback to the old `member` in the letter list too."""
    fake, _ = _client({'/messages': _Resp({'member': [_msg('3')]})})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters(_box()))

    assert [l['id'] for l in got['letters']] == ['3']


def test_letters_answer_without_list_is_usable_empty(monkeypatch):
    """A response with no letter list at all — empty output, not a crash."""
    fake, _ = _client({'/messages': _Resp({'detail': 'page not found'})})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters(_box()))

    assert got['ok'] is True and got['letters'] == [] and got['new'] == []


def test_letters_without_sender_come_with_empty_from(monkeypatch):
    """A letter without `from` has an empty sender, not a parsing collapse."""
    fake, _ = _client({'/messages': _Resp({'hydra:member': [{'id': '5'}]})})
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters(_box()))

    assert got['letters'][0]['from'] == '' and got['letters'][0]['links'] == []


def test_letters_failure_is_named_in_error(monkeypatch):
    """Network/parsing went hoarse — `ok=False` naming the trouble, letters empty."""
    fake, _ = _client({}, boom=httpx.ConnectError('down'))
    monkeypatch.setattr(mail_box, 'httpx', SimpleNamespace(AsyncClient=fake))
    got = asyncio.run(mail_box_letters(_box()))

    assert got['ok'] is False and got['letters'] == [] and got['new'] == []
    assert got['error'] == 'ConnectError'


# ————— links and tokens from the body —————

def test_links_take_urls_in_order_of_appearance():
    """http and https come out in source order, whole, with the query."""
    text = 'a http://one.test/x then https://two.test/y?k=1'
    assert mail_box_links(text) == ['http://one.test/x', 'https://two.test/y?k=1']


def test_links_add_long_token_without_url():
    """A token without an address (20+ alphabet characters) is a find too: it is used without a link."""
    token = 'Ab3' * 7                            # 21 characters
    assert mail_box_links(f'code {token} enter it manually') == [token]


def test_links_ignore_short_words_and_plain_text():
    """Plain text and a 19-character tail do not creep into the output."""
    assert mail_box_links('just a text, nothing secret 1234567890123456789') == []


def test_links_deduplicate_keeping_first_order():
    """A repeat of the same link is not duplicated; first-appearance order survives."""
    text = 'https://a.test/x again https://a.test/x and more'
    assert mail_box_links(text) == ['https://a.test/x']


def test_links_empty_text_gives_nothing():
    assert mail_box_links('') == []


def test_bug_url_inside_html_anchor_must_be_clean():
    """A link from `<a href="…">` must come out clean — letter bodies are often HTML."""
    links = mail_box_links('<a href="https://site.test/confirm?k=abc">Go</a>')
    assert links == ['https://site.test/confirm?k=abc']


# ————— stand-ins —————

class _Resp:
    """The fake's answer: the wanted status and the json it hands back."""

    def __init__(self, payload=None, status=200):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def _client(routes, boom=None):
    """A `httpx.AsyncClient` replacement: answers by address tail, writes a call log (method, url, kw)."""
    log = []

    class _Fake:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, **kw):
            log.append(('GET', url, kw))
            if boom:
                raise boom
            return _route(url, routes)

        async def post(self, url, **kw):
            log.append(('POST', url, kw))
            if boom:
                raise boom
            return _route(url, routes)
    return _Fake, log


def _route(url, routes):
    """The answer by address tail; a foreign address — a loud test error, not a silent swap."""
    for frag, resp in routes.items():
        if url.endswith(frag):
            return resp
    raise AssertionError(f'unexpected address {url}')


def _new_routes(domains_payload=None):
    """mail.tm's normal answer to the domains -> accounts -> token round."""
    return {'/domains': _Resp(domains_payload or {'hydra:member': [{'domain': 'bx.test'}]}),
            '/accounts': _Resp(status=201),
            '/token': _Resp({'token': 'T-1'}, status=200)}


def _msg(id, frm='hi@site.test', subject='Hi', intro=''):
    return {'id': id, 'from': {'address': frm}, 'subject': subject, 'introText': intro}


def _box():
    return {'login': 'agent-aa@bx.test', 'token': 'T-1'}
