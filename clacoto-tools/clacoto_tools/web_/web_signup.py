"""Registration on someone else's site: take the form apart, fill it with a person, deliver a verdict.

Search: registration on someone else site, dissect the signup form and try it, does the platform stop automated signups
Documentation: web_signup_flow

The question the module answers: "does the platform let automated account creation through,
and what exactly did it answer". The form is someone else's, the fields are unknown, and the
answer must be parsed: done / confirmation mail / wall / duplicate / denial — and one must
not mistake one for the other.

## Boundaries, which are also the rules

* **A wall — stop.** A captcha, a JS challenge, a phone, identity verification — that is
  the verdict `wall` with a class from `web_wall_scan`; the module does not try to chip at it
  with automation and does not ask to call solvers.
* **One account per platform.** With the `ledger` key the module first reads the registry:
  if the domain already carries a row `kind='account'` — a refusal, without looking at the
  form. Multiplying anonymous accounts from one fingerprint is the way to a ban of the whole
  platform.
* **The verdict `done` is not a check.** The check is a public profile page
  (`web_peek_markers` without a cookie) and a frame (`web_shot`); the verdict only says the
  answer looks like success.

## What is here

* `web_signup_form` — take the form apart: fields, required ones, honeypot, csrf, a wall;
* `web_signup_try` — a full round: GET of the form (the csrf token from it itself, the same
  client), filling, POST, a verdict.

The person — a dictionary `{'email','login','name','first','last','phone','password'}`;
the form's other fields are closed by a direct hit of the name into the dict's key.
"""
import json
import re
import sys
from urllib.parse import urljoin, urlsplit

from clacoto_tools.http_.http_pool import http_pool_client
from clacoto_tools.web_.web_ledger import web_ledger_get
from clacoto_tools.web_.web_wall import WEB_WALL_UA, web_wall_scan

# the words of re-registration: "there already is such" — neither a refusal nor a success
WEB_SIGNUP_DUP = re.compile(
    r'уже (зарегистрир|создан|существу)|вже (зареєстру|створено|існує)'
    r'|already (registered|exists|taken)|is (already )?(taken|registered)'
    r'|email already|дубликат', re.I)
# the words "check your mail": the registration went into confirming the address
WEB_SIGNUP_MAIL = re.compile(
    r'подтверд\w*.{0,40}(почт|email|адрес)|підтверд\w*.{0,40}(пошт|електронн)'
    r'|check your (e-?mail|inbox)|verify your e-?mail|confirm your (e-?mail|account)'
    r'|activat\w+ (link|page)|письмо отправлен|листа надіслано', re.I)
WEB_SIGNUP_CSRF = re.compile(r'csrf|token|authenticity|nonce', re.I)
# a required consent checkbox — part of the registration; we set it ourselves;
# a disagreement with marketing though (without required) we do not touch: a person does not close it
WEB_SIGNUP_CONSENT = re.compile(r'agree|term|consent|policy|accept', re.I)
# honeypot: a hidden "human" field — a trap for a bot; it must not be filled
WEB_SIGNUP_HP = re.compile(r'website|homepage|company|fax|hp_|web_?url', re.I)
# the order matters: the confirmation and the password earlier than the login, the name — the most general
WEB_SIGNUP_KEYS = (
    ('confirm', ('passwordconfirmation', 'confirmpassword', 'passwordconfirm',
                 'password2', 'rpassword', 'verifypassword')),
    ('password', ('password', 'passwd', 'pass', 'newpassword', 'password1')),
    ('phone', ('phonenumber', 'telephone', 'phone', 'mobile', 'tel')),
    ('email', ('emailaddress', 'useremail', 'email', 'mail')),
    ('login', ('username', 'login', 'nickname', 'nick', 'handle', 'accountname', 'user')),
    ('first', ('firstname', 'givenname', 'first')),
    ('last', ('lastname', 'surname', 'familyname', 'last')),
    ('name', ('fullname', 'realname', 'displayname', 'name')),
)


async def web_signup_form(url: str, proxy: str = '', timeout: float = 15) -> dict:
    """Take the registration form apart: fields, csrf, honeypot, required ones, a wall.

    Search: dissect a registration form, fields csrf honeypot and required list, what does the signup ask for

    Args:
        url: the address of a page with a registration form.
        proxy: the exit's address (`http_proxy_url`) — the same run for the GET and all further.
        timeout: seconds per request.

    Returns:
        {'ok': bool, 'action': the submission address, 'method': 'GET'|'POST',
         'fields': {name: {'type','value','required','kind','skip'}},
         'wall': a dict from `web_wall_scan`, 'status': the code, 'url': the final one}
        kind — what the field resembles from the list `WEB_SIGNUP_KEYS`; skip — the reason
        not to fill ('honeypot', 'submit', 'csrf', ...).
    """
    async with http_pool_client(timeout=timeout, proxy=proxy, follow_redirects=True,
                                headers={'User-Agent': WEB_WALL_UA}) as c:
        r = await c.get(url)
    body = {'status': r.status_code, 'url': str(r.url),
            'wall': web_wall_scan(r.text, status=r.status_code, headers=r.headers)}
    form = _signup_pick(r.text)
    if not form:
        return {'ok': False, 'action': '', 'method': '', 'fields': {}, **body}
    return {'ok': True,
            'action': urljoin(str(r.url), _attr(form, 'action') or str(r.url)),
            'method': (_attr(form, 'method') or 'POST').upper(),
            'fields': _signup_fields(form), **body}


async def web_signup_try(url: str, person: dict, password: str = '',
                         proxy: str = '', ledger: str = '', timeout: float = 20,
                         force: bool = False) -> dict:
    """One round of registration: form → filling → answer → verdict.

    Search: one signup round with a person, form filling answer and verdict, does registration pass this attempt

    Args:
        url: the address of the registration page (the form will be found by itself).
        person: {'email','login','name','first','last','phone'}; the rest — by a direct
            name of the form's field.
        password: the password; without it `person['password']`; nowhere — the field stays
            unclosed and the verdict will say `fields`.
        proxy: the exit's address — the same GET of the form and POST: the csrf pre-session
            is tied to the IP, changing the exit between GET and POST — a guaranteed refusal.
        ledger: the registry file (`web_ledger`); before the attempt the domain's person is read.
        force: True — go even if the domain is already in the registry (not needed without a reason).

    Returns:
        {'ok': bool, 'verdict': 'done'|'mail'|'wall'|'duplicate'|'denied'|
         'limit'|'fields'|'busy', 'site', 'status', 'url', 'sent': [name...],
         'missing': [...], 'wall': {...}, 'error': in words}
        `done`/`mail` — a signal to write the account into the registry (web_ledger_put,
        kind='account') and **to check with a public page**, not to believe the answer.
    """
    site = urlsplit(url).hostname or url
    if ledger and not force:
        got = web_ledger_get(ledger, key=site)
        busy = [x for x in got['rows'] if x.get('kind') == 'account']
        if busy:
            return {'ok': False, 'verdict': 'busy', 'site': site, 'status': 0,
                    'url': url, 'sent': [], 'missing': [], 'wall': {},
                    'error': f'the platform is already settled (login={busy[0].get("login", "?")}); '
                             'a second account from the same fingerprint — the way to a ban, '
                             'force=True only by a deliberate decision'}
    async with http_pool_client(timeout=timeout, proxy=proxy, follow_redirects=True,
                                headers={'User-Agent': WEB_WALL_UA}) as c:
        g = await c.get(url)
        form = _signup_pick(g.text)
        if not form:
            return {'ok': False, 'verdict': 'denied', 'site': site,
                    'status': g.status_code, 'url': str(g.url), 'sent': [],
                    'missing': [], 'wall': web_wall_scan(g.text, g.status_code, g.headers),
                    'error': 'the registration form was not found on the page'}
        fields = _signup_fields(form)
        payload, sent, missing = _signup_payload(fields, person, password)
        if missing:
            return {'ok': False, 'verdict': 'fields', 'site': site,
                    'status': g.status_code, 'url': str(g.url), 'sent': sent,
                    'missing': missing, 'wall': {},
                    'error': 'the required fields are not closed by the person'}
        action = urljoin(str(g.url), _attr(form, 'action') or str(g.url))
        method = (_attr(form, 'method') or 'POST').upper()
        r = (await c.post(action, data=payload) if method == 'POST'
             else await c.get(action, params=payload))
    wall = web_wall_scan(r.text, status=r.status_code, headers=r.headers)
    out = {'site': site, 'status': r.status_code, 'url': str(r.url),
           'sent': sent, 'missing': [], 'wall': wall}
    if wall['wall'] == 'limit':
        return {**out, 'ok': False, 'verdict': 'limit',
                'error': f'the window is awaited until {wall["wait"]} s'}
    if wall['wall']:
        return {**out, 'ok': False, 'verdict': 'wall',
                'error': 'the platform demands a manual pass: ' + '; '.join(wall['evidence'])}
    if WEB_SIGNUP_DUP.search(r.text):
        return {**out, 'ok': False, 'verdict': 'duplicate', 'wall': {},
                'error': 'the platform says such an account already exists'}
    if WEB_SIGNUP_MAIL.search(r.text):
        return {**out, 'ok': True, 'verdict': 'mail', 'wall': {},
                'error': 'the confirmation went to the mail — further mail_wait'}
    alert = re.search(r'alert[^>]*>(?:<i[^>]*></i>)?\s*([^<]{5,140})<', r.text, re.S | re.I)
    if r.status_code >= 400 or alert:
        return {**out, 'ok': False, 'verdict': 'denied', 'wall': {},
                'error': (alert.group(1).strip() if alert else f'status {r.status_code}')}
    return {**out, 'ok': True, 'verdict': 'done', 'wall': {}, 'error': ''}


def _signup_pick(html: str) -> str:
    """The form's block on the page: with a password — registration, without — not it."""
    best, score = '', 0
    for chunk in re.split(r'<form', html, flags=re.I)[1:]:
        block = '<form' + chunk.split('</form>', 1)[0]
        s = 2 if re.search(r'type="password"', block, re.I) else 0
        s += 1 if re.search(r'type="email"|name="[^"]*email', block, re.I) else 0
        s += 1 if re.search(r'type="submit"|<button', block, re.I) else 0
        if s > score:
            best, score = block, s
    return best if score else ''


def _signup_fields(form: str) -> dict:
    """The form's fields in a heap: name → type, value, requiredness, suspected kind."""
    fields: dict = {}
    for tag in re.findall(r'<(?:input|textarea)[^>]*>', form, re.I):
        name = _attr(tag, 'name')
        if not name:
            continue
        typ = (_attr(tag, 'type') or 'text').lower()
        fields[name] = {'type': typ, 'value': _attr(tag, 'value') or '',
                        'required': _attr(tag, 'required') is not None,
                        'kind': _signup_kind(name), 'skip': ''}
        if typ in ('submit', 'image', 'reset', 'button'):
            fields[name]['skip'] = 'submit'
        elif typ == 'hidden':
            fields[name]['skip'] = 'csrf' if WEB_SIGNUP_CSRF.search(name) else (
                'honeypot' if not fields[name]['value'] and WEB_SIGNUP_HP.search(name)
                else 'hidden')
    for m in re.finditer(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', form,
                         re.I | re.S):
        opts = re.findall(r'<option[^>]*value="([^"]*)"', m.group(2), re.I)
        fields[m.group(1)] = {'type': 'select', 'value': opts[0] if opts else '',
                              'required': 'required' in m.group(0).lower(),
                              'kind': _signup_kind(m.group(1)), 'skip': ''}
    for f in fields.values():
        if f['type'] in ('checkbox', 'radio') and not f['value']:
            f['value'] = 'on'
    return fields


def _signup_payload(fields: dict, person: dict, password: str) -> tuple:
    """What we send: the assembled body, the names sent, the list of unclosed ones."""
    who = {k.lower(): str(v) for k, v in person.items()}
    if not who.get('name') and (who.get('first') or who.get('last')):
        who['name'] = f"{who.get('first', '')} {who.get('last', '')}".strip()
    if password:
        who['password'] = password
    if who.get('password'):
        who.setdefault('confirm', who['password'])
    body, sent, missing = {}, [], []
    for name, f in fields.items():
        if f['skip']:
            if f['skip'] in ('csrf', 'hidden') and f['value']:
                body[name] = f['value']
            continue
        val = who.get(re.sub(r'[^a-z0-9]', '', name.lower()), '') or \
            (who.get(f['kind'], '') if f['kind'] else '')
        if not val and f['type'] in ('checkbox', 'radio') and f['required'] and \
                WEB_SIGNUP_CONSENT.search(name):
            val = 'on'  # a required consent — part of the registration, we set it ourselves
        if not val and f['type'] == 'select' and f['value']:
            val = f['value']
        if val:
            body[name] = str(val)
            sent.append(name)
        elif f['required']:
            missing.append(name)
    return body, sent, missing


def _signup_kind(name: str) -> str:
    """What the field resembles: by the normalized name, by the order of WEB_SIGNUP_KEYS."""
    key = re.sub(r'[^a-z0-9]', '', name.lower())
    for kind, names in WEB_SIGNUP_KEYS:
        if key in names:
            return kind
    for kind, names in WEB_SIGNUP_KEYS:
        if any(n in key or key in n for n in names):
            return kind
    return ''


def _attr(tag: str, attr: str) -> str | None:
    """An attribute of a form tag: double quotes, single quotes or a bare flag."""
    m = re.search(rf'{attr}\s*=\s*"([^"]*)"', tag, re.I) or \
        re.search(rf"{attr}\s*=\s*'([^']*)'", tag, re.I)
    if m:
        return m.group(1)
    return '' if re.search(rf'\b{attr}\b', tag, re.I) else None


if __name__ == '__main__':
    import asyncio
    a = sys.argv[1:]
    if len(a) < 2:
        print('usage: python -m web_.web_signup form URL [--proxy address]')
        print('               python -m web_.web_signup try URL --person \'{"email":"..."}\''
              ' [--password PASS] [--proxy address] [--ledger file]')
        raise SystemExit(2)
    kv = {a[i]: a[i + 1] for i in range(len(a) - 1) if a[i].startswith('--')}
    if a[0] == 'form':
        print(asyncio.run(web_signup_form(a[1], proxy=kv.get('--proxy', ''))))
    else:
        print(asyncio.run(web_signup_try(
            a[1], json.loads(kv.get('--person', '{}')), password=kv.get('--password', ''),
            proxy=kv.get('--proxy', ''), ledger=kv.get('--ledger', ''))))
