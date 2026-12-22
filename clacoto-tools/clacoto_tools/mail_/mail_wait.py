"""Confirmation letter: wait for it on the box, pull the link, follow it through the same exit.

Search: wait for a confirmation letter, activation link by email, follow the email link through the same exit
Documentation: mail_box

Registration on a platform often ends not with `done` but "check your email":
the activation link lives in the letter, and it must be caught (letters take
minutes), pulled out of the body (`mail_box_letters` gives links from introText,
the full body is in the raw letter record) and followed **through the same
exit** as the registration: many platforms bind the confirmation token to the IP.

## What is here

* `mail_wait_letter` — wait for a letter on the box and pull its links out;
* `mail_wait_follow` — follow the link with one honest GET and return a verdict.

⚠ The confirmation link is **single-use**: call `mail_wait_follow` exactly once;
a repeat is the platform's refusal, not a reason to pound. If the letter already
reached us burned (mail.tm's mail scanner clicks links by itself) — do not retry,
go to the platform and ask to "send the letter again".

⚠ Some platforms only **show** a page with a "confirm" button behind the link
(defense against mail scanners). The `button` verdict says so honestly: from there
only a real click in a browser, no link automation here.
"""
import asyncio
import re
import sys
import time

from clacoto_tools.http_.http_pool import http_pool_client
from clacoto_tools.mail_.mail_box import API, mail_box_letters, mail_box_links
from clacoto_tools.web_.web_wall import WEB_WALL_UA, web_wall_scan

# the "press the button" page: the link alone does not finish confirmation
WEB_MAIL_BUTTON = re.compile(r'<(?:button|input[^>]*type="submit")[^>]*>'
                             r'|onclick[^>]*(confirm|verify)', re.I)
WEB_MAIL_ASK = re.compile(r'confirm|verify|подтверд|підтверд|активир', re.I)


async def mail_wait_letter(box: dict, contains: str = '', timeout: float = 180,
                           every: float = 4, seen=()) -> dict:
    """Wait for a letter on the box: fresh, matching, with links from the full body.

    Search: wait for a letter on the mailbox, fresh confirmation email with a link, poll the box for a letter from the platform

    Args:
        box: {'login','token'} from `mail_box_new`.
        contains: a substring of from/subject/greeting (the platform domain) — when
            empty any fresh letter is awaited.
        timeout: seconds to wait; a platform writes in a minute, or five.
        every: the pause between box polls.
        seen: ids of past letters — so yesterday's is not mistaken for today's.

    Returns:
        {'ok': bool, 'found': bool, 'id', 'from', 'subject', 'links': [...],
         'seen': [ids for the next pass], 'error': in words}
    """
    deadline = time.monotonic() + timeout
    read = set(seen)
    while time.monotonic() < deadline:
        got = await mail_box_letters(box, seen=read)
        if not got['ok']:
            return {'ok': False, 'found': False, 'id': '', 'from': '', 'subject': '',
                    'links': [], 'seen': sorted(read), 'error': got['error']}
        for letter in got['letters']:
            read.add(letter['id'])
            head = f"{letter['from']} {letter['subject']} {letter['intro']}"
            if contains and contains.lower() not in head.lower():
                continue
            links = list(letter['links'])
            raw = await _wait_raw(box, letter['id'])
            for part in raw:
                links += mail_box_links(part)
            return {'ok': True, 'found': True, 'id': letter['id'],
                    'from': letter['from'], 'subject': letter['subject'],
                    'links': list(dict.fromkeys(links)), 'seen': sorted(read), 'error': ''}
        await asyncio.sleep(every)
    return {'ok': True, 'found': False, 'id': '', 'from': '', 'subject': '',
            'links': [], 'seen': sorted(read),
            'error': f'no letter within {int(timeout)} s — widen the window or check the address'}


async def mail_wait_follow(url: str, proxy: str = '', timeout: float = 15) -> dict:
    """Follow the confirmation link with one GET and return a verdict.

    Search: follow the confirmation link with one get, click an email link through the same proxy, verdict on activating by a link

    Args:
        url: the link from the letter.
        proxy: the exit, the same one as the registration used (tokens bind to IP).

    Returns:
        {'ok': bool, 'verdict': 'done'|'button'|'wall'|'denied', 'status': the code,
         'url': the final one, 'wall': the dict from `web_wall_scan`, 'error': in words}

    ⚠ One call per link: a second attempt would burn it again and return a refusal
    already. Need another pass — ask the platform to reissue the letter.
    """
    async with http_pool_client(timeout=timeout, proxy=proxy, follow_redirects=True,
                                headers={'User-Agent': WEB_WALL_UA}) as c:
        r = await c.get(url)
    wall = web_wall_scan(r.text, status=r.status_code, headers=r.headers)
    out = {'status': r.status_code, 'url': str(r.url), 'wall': wall}
    if wall['wall']:
        return {**out, 'ok': False, 'verdict': 'wall',
                'error': 'wall on confirmation: ' + '; '.join(wall['evidence'])}
    if r.status_code >= 400:
        return {**out, 'ok': False, 'verdict': 'denied',
                'error': f'status {r.status_code} — the link may already be burned, '
                         'the letter needs reissuing'}
    if WEB_MAIL_BUTTON.search(r.text) and WEB_MAIL_ASK.search(r.text):
        return {**out, 'ok': False, 'verdict': 'button',
                'error': 'the page waits for a real click on the button — a link will not do'}
    return {**out, 'ok': True, 'verdict': 'done', 'error': ''}


async def _wait_raw(box: dict, msg_id: str) -> list:
    """The full letter body: the list's introText is partial, links come from the body."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f'{API}/messages/{msg_id}',
                            headers={'Authorization': f"Bearer {box['token']}"})
            js = r.json()
        html = js.get('html') or ''
        return [js.get('text') or '', html if isinstance(html, str) else ''.join(html)]
    except Exception:
        return []


if __name__ == '__main__':
    import asyncio
    a = sys.argv[1:]
    if len(a) < 2:
        print('usage: python -m mail_.mail_wait wait LOGIN TOKEN'
              ' [--contains substring] [--timeout secs]')
        print('               python -m mail_.mail_wait follow LINK [--proxy addr]')
        raise SystemExit(2)
    kv = {a[i]: a[i + 1] for i in range(len(a) - 1) if a[i].startswith('--')}
    if a[0] == 'wait':
        print(asyncio.run(mail_wait_letter({'login': a[1], 'token': a[2]},
                                          contains=kv.get('--contains', ''),
                                          timeout=float(kv.get('--timeout', 180)))))
    else:
        print(asyncio.run(mail_wait_follow(a[1], proxy=kv.get('--proxy', ''))))
