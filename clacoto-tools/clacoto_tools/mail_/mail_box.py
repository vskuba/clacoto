"""Disposable mailbox: create it, read the letter, pull out the link/token.

Search: disposable mailbox for a signup, temporary email without a key, receive a letter and pull the confirmation link, mail tm api
Documentation: mail_box

Signing into a foreign site without your own key (registration, password reset)
calls for a mailbox that lives for minutes: create, receive the letter, take the
link out, forget it. mail.tm serves this API without a key; here is exactly the
same as by hand in curl, in one call and with body parsing (links and tokens come
out of the letter separately).

## What is here

* `mail_box_new` — create the box (address, password, token);
* `mail_box_letters` — read the box's letters;
* `mail_box_links` — pull links/tokens out of the body (the point of it all).

⚠ There is one backend for now (mail.tm); the function name does not depend on
it — a second backend fits alongside without touching callers.
"""
import json
import re
import secrets

import httpx

API = 'https://api.mail.tm'


async def mail_box_new() -> dict:
    """Create a disposable box: address, password, token.

    Search: create a disposable mailbox, temporary email address with password, throwaway inbox for registration

    Returns:
        {'ok': bool, 'login': 'address', 'password': 'password', 'token': 'Bearer…',
         'error': the reason in words (empty on success)}
    """
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            dom = (await c.get(f'{API}/domains', params={'page': 1})).json()
            dom = (dom.get('hydra:member') or dom.get('member'))[0]['domain']
            login = 'agent-' + secrets.token_hex(3) + '@' + dom
            pwd = 'Xq7!' + secrets.token_hex(6)
            # mail.tm gives a token only for a created address: create the account first.
            a = await c.post(f'{API}/accounts', json={'address': login, 'password': pwd})
            if a.status_code not in (200, 201):
                return {'ok': False, 'login': '', 'password': '', 'token': '',
                        'error': f'account {a.status_code}'}
            r = await c.post(f'{API}/token', json={'address': login, 'password': pwd})
            tok = r.json()['token'] if r.status_code == 200 else ''
            ok = r.status_code == 200
            return {'ok': ok, 'login': login, 'password': pwd, 'token': tok,
                    'error': '' if ok else 'the mail service returned no token'}
    except Exception as e:
        return {'ok': False, 'login': '', 'password': '', 'token': '',
                'error': f'{type(e).__name__}'}


async def mail_box_letters(box: dict, seen=()) -> dict:
    """Read the box's letters; each item's 'links' field holds body links/tokens.

    Search: read letters of a temp mailbox, new letters with links from the body, list received messages without repeating old ones

    Args:
        box: {'login','token'} from `mail_box_new`.
        seen: ids already read (so the next pass does not repeat the old ones).

    Returns:
        {'ok': bool, 'letters': [{'id','from','subject','links','intro'}],
         'new': [id], 'error': …}
    """
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f'{API}/messages',
                            headers={'Authorization': f"Bearer {box['token']}"})
            js = r.json()
        items = js.get('hydra:member') or js.get('member') or []
        letters = [{'id': m.get('id'), 'from': str(m.get('from', {}).get('address', '')),
                    'subject': m.get('subject', ''),
                    'links': mail_box_links(m.get('introText', '') or ''),
                    'intro': (m.get('introText') or '')[:120]}
                   for m in items if m.get('id') not in set(seen)]
        return {'ok': True, 'letters': letters,
                'new': [l['id'] for l in letters], 'error': ''}
    except Exception as e:
        return {'ok': False, 'letters': [], 'new': [], 'error': f'{type(e).__name__}'}


def mail_box_links(text: str) -> list:
    """Pull links and tokens out of the letter text (the reason signup and reset exist).

    Search: pull links and tokens out of a letter, confirmation link from the letter text, extract a reset token from an email

    Args:
        text: introText / the letter body.

    Returns:
        the list of found http(s) links and long suspicious tokens.
    """
    # ⚠ A letter body is often HTML and the link lives in `<a href="…">`: `\S+` would
    # drag the address with markup tails (`…abc">Go</a>`) — a silently broken path
    # where a clean one is needed. Quotes and angle brackets never occur in a real address.
    urls = re.findall(r'https?://[^\s"\'<>]+', text)
    toks = re.findall(r'[A-Za-z0-9_-]{20,}', text)
    return list(dict.fromkeys(urls + toks))
