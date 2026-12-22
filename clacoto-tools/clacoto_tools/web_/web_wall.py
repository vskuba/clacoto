"""A wall or an answer: captcha, JS challenge, phone, verification, limit, block.

Search: detect a wall in an answer, captcha js challenge or block, when automation must stop
Documentation: web_signup_flow

A wall is not a network error and not a password miss: past this point automation must not
go. The module answers the question "what did the answer run into" and prescribes an action:
`human` (stop, a manual pass is needed), `wait` (the rate-limit window will pass on its
own), `change_exit` (the antibrute force lock — the pair is NOT verified), `none` (we get
through further).

Captcha solvers are here not **on purpose**: to bypass the "you are not a robot" check means
to bypass the platform's rules. The module's task is to see the wall BEFORE the hammering
starts, and to stop the round with an explanation in `evidence`.

## What is here

* `web_wall_scan` — a verdict by html/status/headers, without the network;
* `web_wall_probe` — the same on a live address: a GET with your own exit and a verdict.

The order of parsing matters: the limit is recognized before the contents (the limit's
plug-page is full of words about a captcha from the hint), the CF challenge — before
everything else (the form drowns inside the challenge page). The phone — only the pair
"field + a confirmation word": `type="tel"` is also there in a live shop's delivery form.
"""
import re
import sys

from clacoto_tools.http_.http_pool import http_pool_client

WEB_WALL_UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'

# (wall, markers, action) — parsed in order, the first flare decides
WEB_WALL_KINDS = (
    # the Cloudflare interstitial: the form behind it is unavailable entirely
    ('challenge', (r'cf-chl', r'challenges\.cloudflare\.com', r'Just a moment',
                   r'challenge-platform', r'__cf_chl', r'cf_chl_opt'), 'human'),
    # captcha widgets: recaptcha / hCaptcha / Turnstile / a home-grown picture
    ('captcha', (r'g-recaptcha', r'google\.com/recaptcha', r'grecaptcha',
                 r'g-recaptcha-response', r'h-captcha', r'hcaptcha\.com',
                 r'cf-turnstile', r'<img[^>]{0,120}captcha', r'name="[^"]*captcha'),
     'human'),
    # identity verification: passport/RNOKPP/Diia — there is no and can be no automation here
    ('identity', (r'IDENTITY_VERIFICATION', r'верификац\w*\s+(особи|личности)',
                  r'верифікаці\w*\s+особи', r'РНОКПП', r'diia\.', r'\bKYC\b',
                  r'identity[- ]verification'), 'human'),
    # a block/ban of an account or an address
    ('blocked', (r'account.{0,40}(suspended|disabled|banned|blocked)',
                 r'заблокирован', r'заблоковано', r'access denied by',
                 r'cloudflare error 1020'), 'human'),
    # the antibrute-force lock: the pair is not verified, another exit is needed (web_login)
    ('lock', (r'error_attempts', r'too many (login |failed )?attempts',
              r'account.{0,30}locked', r'занадто багато спроб'), 'change_exit'),
)

# the rate-limit text: the code can also be 200 when the answer is explained by words
WEB_WALL_RATE_TEXT = re.compile(
    r'rate[ _-]?limit|RATE_LIMITED|слишком (много|часто)|попробуйте (позже|позднее)'
    r'|спробуйте пізніше|too many requests', re.I)
# the confirmation word by the phone field: without it tel is just a delivery phone
WEB_WALL_PHONE_ASK = re.compile(r'подтвержд|вериф|подтверд|підтверд|verify|verification|\bsms\b|смс|код', re.I)


def web_wall_scan(html: str = '', status=None, headers=None) -> dict:
    """What the answer ran into: a verdict with the wall, the action and the evidence.

    Search: what wall did the answer hit, captcha challenge or block verdict, evidence of the wall in the response

    Args:
        html: the answer's body (for a JS-rendered page — the outerHTML from a browser).
        status: the HTTP code, if it is known.
        headers: the answer's headers (`Retry-After`, `cf-mitigated`).

    Returns:
        {'wall': ''|'challenge'|'captcha'|'identity'|'blocked'|'lock'|'phone'|'limit',
         'action': 'none'|'human'|'wait'|'change_exit',
         'wait': seconds until a retry attempt or None (the window is appointed by the site),
         'evidence': [what exactly was found]}
    """
    ev: list = []
    wait = None
    status = int(status) if status is not None and str(status).isdigit() else None
    head = {str(k).lower(): str(v) for k, v in (headers or {}).items()}

    # the limit — earlier than the contents: 429/Retry-After are recognized regardless of the plug
    if status == 429 or WEB_WALL_RATE_TEXT.search(html or ''):
        ra = head.get('retry-after', '')
        wait = int(ra) if ra.isdigit() else None
        ev.append('status 429' if status == 429 else 'rate-limit in words')
        if wait:
            ev.append(f'Retry-After={wait}')
        return {'wall': 'limit', 'action': 'wait', 'wait': wait, 'evidence': ev}

    # the Cloudflare answer can fly in without challenge-html — by the header
    if head.get('cf-mitigated', '').lower() == 'challenge':
        return {'wall': 'challenge', 'action': 'human', 'wait': None,
                'evidence': ['the cf-mitigated: challenge header']}

    for wall, markers, action in WEB_WALL_KINDS:
        for m in markers:
            if re.search(m, html or '', re.I):
                ev.append(f'{wall}: {m}')
                return {'wall': wall, 'action': action, 'wait': None, 'evidence': ev}

    if (re.search(r'type="tel"|name="[^"]*phone', html or '', re.I)
            and WEB_WALL_PHONE_ASK.search(html or '')):
        return {'wall': 'phone', 'action': 'human', 'wait': None,
                'evidence': ['a phone field + a confirmation word on the page']}

    if status == 451 or (status == 403
                        and re.search(r'blocked|заблокир|заблоковано|lawful', html or '', re.I)):
        return {'wall': 'blocked', 'action': 'human', 'wait': None,
                'evidence': [f'status {status} with blocking text']}

    return {'wall': '', 'action': 'none', 'wait': None, 'evidence': []}


async def web_wall_probe(url: str, proxy: str = '', timeout: float = 15) -> dict:
    """Ask a live address and deliver a verdict about a wall — without a login and a browser.

    Search: ask the address for a wall verdict, live wall check without a browser, is this site behind a wall

    The point for a watcher: "does the platform let anyone through at all" before any login.
    The answer — the fields of `web_wall_scan` plus `status` and the `url` of the final point.

    ⚠ A verdict by a bare GET is honest for static pages; a page where the captcha is
    inserted by JS after loading will be seen only as the outerHTML from a browser — bring
    that body into `web_wall_scan` as well.
    """
    async with http_pool_client(timeout=timeout, proxy=proxy,
                                follow_redirects=True,
                                headers={'User-Agent': WEB_WALL_UA}) as c:
        r = await c.get(url)
    verdict = web_wall_scan(r.text, status=r.status_code, headers=r.headers)
    verdict.update({'status': r.status_code, 'url': str(r.url)})
    return verdict


if __name__ == '__main__':
    import asyncio
    if len(sys.argv) < 2:
        print('usage: python -m web_.web_wall URL [--proxy address]')
        raise SystemExit(2)
    args = sys.argv[1:]
    px = args[args.index('--proxy') + 1] if '--proxy' in args else ''
    print(asyncio.run(web_wall_probe(args[0], proxy=px)))
