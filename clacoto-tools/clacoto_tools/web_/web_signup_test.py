"""Tests of `web_signup`: taking someone else's form apart, filling with a person, verdicts — offline.

The pool's client and the registry are substituted; what is checked is the decision of which
of the form's fields to close with what (and which not to touch), and the separation of the
verdicts into wall/limit/duplicate/mail/fields/denied/done/busy.
"""
import asyncio

import pytest

import clacoto_tools.web_.web_signup as signup
from clacoto_tools.web_.web_signup import (_attr, _signup_fields, _signup_kind, _signup_payload,
                             _signup_pick, web_signup_form, web_signup_try)

FORM_OK = """<html><body><form action="/do-register" method="post">
  <input type="hidden" name="csrf_token" value="T-42">
  <input type="email" name="user[email]" required>
  <input type="text" name="user[login]" required>
  <input type="password" name="password" required>
  <input type="password" name="password_confirmation" required>
  <input type="checkbox" name="agree_terms" required>
  <input type="checkbox" name="marketing">
  <input type="text" name="website">
  <input type="submit" name="commit" value="Register">
</form></body></html>"""

PERSON = {'email': 'a@b.test', 'login': 'tester', 'first': 'Ada', 'last': 'Lovelace'}


# ————— picking the form and parsing the fields —————

def test_form_with_password_is_the_registration():
    """Several forms — the registration is the one with a password; a login form without a password — past it."""
    page = ('<form><input name="q"></form>'
            + '<form class="log"><input name="login"></form>'
            + '<form><input type="password" name="pass"><button>ok</button></form>')
    assert 'type="password"' in _signup_pick(page)
    assert _signup_pick('<form><input name="login"></form>') == ''


def test_kind_reads_through_brackets_and_case():
    """`user[email]` is an email; the list's order resolves conflicts (confirm earlier than password)."""
    assert _signup_kind('user[email]') == 'email'
    assert _signup_kind('PasswordConfirmation') == 'confirm'
    assert _signup_kind('user_name') == 'login'
    assert _signup_kind('shoes_size') == ''


def test_fields_classify_honeypot_csrf_and_submit():
    """Each field gets a label: csrf we carry off as is, the honeypot we do not touch, the button sends submit."""
    f = _signup_fields('<form>'
                       '<input type="hidden" name="authenticity_token" value="x">'
                       '<input type="hidden" name="website">'
                       '<input type="text" name="email" required="required">'
                       '<select name="country"><option value="">—</option>'
                       '<option value="ua">UA</option></select>'
                       '<input type="submit" name="commit">'
                       '<input type="checkbox" name="agree_terms"></form>')
    assert f['authenticity_token']['skip'] == 'csrf'
    assert f['website']['skip'] == 'honeypot'
    assert f['email']['required'] is True and f['email']['kind'] == 'email'
    assert f['country']['type'] == 'select' and f['country']['value'] == ''
    assert f['commit']['skip'] == 'submit'
    assert f['agree_terms']['value'] == 'on'


def test_attr_reads_quotes_and_bare_flags():
    assert _attr('<input name="a" required>', 'name') == 'a'
    assert _attr("<input name='b'>", 'name') == 'b'
    assert _attr('<input required>', 'required') == ''
    assert _attr('<input>', 'name') is None


# ————— filling with a person —————

def test_payload_closes_fields_and_skips_what_must_stay_empty():
    """Body: csrf goes, the honeypot and marketing — not; first+last make the name; confirm = the password."""
    body, sent, missing = _signup_payload(_signup_fields(FORM_OK), PERSON, 'pw1')
    assert body['csrf_token'] == 'T-42' and body['user[email]'] == 'a@b.test'
    assert body['user[login]'] == 'tester' and body['password'] == 'pw1'
    assert body['password_confirmation'] == 'pw1'
    assert 'website' not in body and 'marketing' not in body and 'commit' not in body
    assert body['agree_terms'] == 'on'                # a required consent — part of the registration
    assert missing == [] and 'commit' not in sent


def test_payload_names_what_person_cannot_close():
    """A required field without a hit into the person — the verdict will be fields by this list."""
    body, sent, missing = _signup_payload(
        _signup_fields('<form><input name="email" required>'
                       '<input name="tax_id" required></form>'), PERSON, '')
    assert missing == ['tax_id'] and 'email' in sent


def test_payload_select_falls_back_to_first_option():
    """A select without a personal hit — the first option, so that the form does not return "choose…"."""
    body, _, _ = _signup_payload(_signup_fields(
        '<form><select name="country"><option value="">—</option>'
        '<option value="ua">UA</option></select></form>'), {}, '')
    assert body == {}                                 # an empty first option does not count
    body, _, _ = _signup_payload(_signup_fields(
        '<form><select name="country"><option value="ua">UA</option></select></form>'), {}, '')
    assert body == {'country': 'ua'}


# ————— the full round: verdicts (the network and the registry are substituted) —————

def test_try_done_sends_post_to_action_from_the_page(monkeypatch):
    """Success: a POST to the action from the form, csrf the same run; an answer without trigger words — verdict done."""
    _net(monkeypatch, _Resp(FORM_OK), _Resp('ok, account created'))
    out = asyncio.run(web_signup_try('https://site.test/registratura', PERSON, 'pw1'))
    assert out['ok'] and out['verdict'] == 'done' and out['status'] == 200
    assert out['error'] == '' and out['wall'] == {}


def test_try_posts_to_urljoin_action_and_records_sent(monkeypatch):
    """A relative action is brought up to the page's address; sent — the names actually sent."""
    client = _net(monkeypatch, _Resp(FORM_OK), _Resp('ok'))
    out = asyncio.run(web_signup_try('https://site.test/registratura', PERSON, 'pw1'))
    assert client.calls[-1][0] == 'POST' and client.calls[-1][1] == 'https://site.test/do-register'
    assert set(out['sent']) >= {'user[email]', 'password'}
    assert client.calls[-1][2]['csrf_token'] == 'T-42'   # the token goes, but is not "filled in"


def test_try_wall_stops_before_pressing(monkeypatch):
    """A captcha on the answer — the wall verdict with evidence; chipping at it with an autoform is not tried."""
    _net(monkeypatch, _Resp(FORM_OK),
         _Resp('<div class="g-recaptcha"></div>'))
    out = asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))
    assert not out['ok'] and out['verdict'] == 'wall' and out['wall']['wall'] == 'captcha'


def test_try_limit_is_a_separate_verdict(monkeypatch):
    """429 — neither a wall nor a refusal: we wait, the window from the header."""
    resp = _Resp('too many requests', status=429)
    resp.headers = {'Retry-After': '90'}
    _net(monkeypatch, _Resp(FORM_OK), resp)
    out = asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))
    assert out['verdict'] == 'limit' and 'window' in out['error']


def test_try_duplicate_and_mail_are_not_denied(monkeypatch):
    """«Already exists» and «check the mail» — separate verdicts, not a refusal on an empty spot.
    The sample pages stay in Russian: they are data, the Russian branch of the verdict regexes."""
    _net(monkeypatch, _Resp(FORM_OK), _Resp('Пользователь уже зарегистрирован'))
    assert asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))['verdict'] == 'duplicate'
    _net(monkeypatch, _Resp(FORM_OK), _Resp('Проверьте почту: письмо отправлено'))
    assert asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))['verdict'] == 'mail'


def test_try_denied_uses_alert_text(monkeypatch):
    """A refusal with an alert — by the text from the alert, not just a code."""
    _net(monkeypatch, _Resp(FORM_OK),
         _Resp('<div class="alert alert-error">Fill in all fields</div>'))
    out = asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))
    assert not out['ok'] and out['verdict'] == 'denied'
    assert out['error'] == 'Fill in all fields'


def test_try_missing_fields_never_posts(monkeypatch):
    """An unclosed required field — the verdict fields and not a single POST: do not expose half the questionnaire."""
    page = FORM_OK.replace('name="user[login]"', 'name="tax_id"')
    client = _net(monkeypatch, _Resp(page))
    out = asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))
    assert out['verdict'] == 'fields' and out['missing'] == ['tax_id']
    assert [c[0] for c in client.calls] == ['GET']


def test_try_form_absent_is_denied_with_wall(monkeypatch):
    """There is no form on the page — a refusal, and the wall verdict from the GET page is attached."""
    _net(monkeypatch, _Resp('<html>Just a moment…</html>', status=200))
    out = asyncio.run(web_signup_try('https://site.test/', PERSON))
    assert out['verdict'] == 'denied' and out['wall']['wall'] == 'challenge'


def test_try_get_form_sends_params_in_query(monkeypatch):
    """The GET method on the form — the parameters go as a query string, no body is needed."""
    client = _net(monkeypatch, _Resp(FORM_OK.replace('method="post"', 'method="get"')),
                  _Resp('ok'))
    asyncio.run(web_signup_try('https://site.test/', PERSON, 'pw'))
    verb, url, params = client.calls[-1]
    assert verb == 'GET' and 'user[email]' in params and url == 'https://site.test/do-register'


def test_try_busy_by_ledger_without_a_single_request(monkeypatch):
    """The domain is already settled — a refusal before the network; force=True overrides only by a decision."""
    monkeypatch.setattr(signup, 'web_ledger_get',
                        lambda path, key: {'rows': [{'kind': 'account', 'login': 'x'}]})
    client = _net(monkeypatch)
    out = asyncio.run(web_signup_try('https://site.test/', PERSON, ledger='ledger.json'))
    assert not out['ok'] and out['verdict'] == 'busy' and client.calls == []


def test_form_parses_action_method_fields_and_wall(monkeypatch):
    """`web_signup_form` — the same parsing without a submission: the action from the answer's url, the fields with labels."""
    _net(monkeypatch, _Resp(FORM_OK))
    out = asyncio.run(web_signup_form('https://site.test/registratura'))
    assert out['ok'] and out['action'] == 'https://site.test/do-register'
    assert out['method'] == 'POST' and 'csrf_token' in out['fields'] and out['wall']['wall'] == ''


class _Resp:
    def __init__(self, text='', status=200, url='https://site.test/registratura'):
        self.text, self.status_code, self.url, self.headers = text, status, url, {}


def _net(monkeypatch, *responses):
    """A client fake: a queue of answers for GET/POST and a record of what was sent."""
    class _Client:
        calls = []

        def __init__(self, queue):
            self.queue = queue

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, params=None):
            _Client.calls.append(('GET', url, params))
            return self.queue.pop(0)

        async def post(self, url, data=None):
            _Client.calls.append(('POST', url, data))
            return self.queue.pop(0)

    _Client.calls = []
    client = _Client(list(responses))
    monkeypatch.setattr(signup, 'http_pool_client', lambda **kw: client)
    return client
