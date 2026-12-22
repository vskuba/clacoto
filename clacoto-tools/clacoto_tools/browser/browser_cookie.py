"""The session login: save it, give it back, retell it to an ordinary HTTP client.

Search: session login save give back retell to http client, cookies for an ordinary client, manage browser login state
Documentation: browser_login

`storage_state` is the context's cookies and `localStorage`, that is **the very fact
that we are logged in**. The pool can hand it out and take it back (`browser_pool_storage_state`,
`browser_pool_session_open`), and the circle closes there: the next session
opens already authorized, without walking the login form. Here are three things
that circle was missing.

**Survive a restart.** The session registry lives in memory, and the login dies with the
container. Walking the login form costs tens of seconds and sometimes a code from an email —
paying that for every restart is unnecessary, and a state file settles it.

**Leave the browser.** Network interception (`net_watch`) answers which
request the page uses to do its work; the answer is useless until that request can be repeated
on behalf of the same session. `browser_cookie_header` gives exactly that: the
`Cookie:` string for an ordinary HTTP client. Then a 143 MB tab is replaced by a
tens-of-kilobytes request — the same economy `browser_ws` exists for.

**Know when the login dies.** Cookies have a term, and "the scenario suddenly stopped
working" almost always means "the login expired yesterday". `browser_cookie_expiry`
answers this before the scenario breaks.

⚠ **The login file equals a password.** It logs you in without a password and without a
second factor, so keep the directory next to secrets, not on a shared volume, and never
hand such a file outward — neither as an API answer nor into the journal.

## A second cookie picker lives nearby, and that is no accident

`http_heartbeat_cookies(storage_state, base)` does the same for its
consumer — the holder of someone else's session without a browser (`clacoto-tools/docs/tool/http_heartbeat.md`) — but
picks **softer**: by second-level domain, without checking path, `secure` or term,
and returns a dict for `httpx`, not a header string.

The difference is not cosmetic, and merging them in one move is not allowed. Here the
browser's rules are held strictly (a leading dot means "and subdomains", otherwise an exact
host match), there `site.com` deliberately matches `www.site.com`: the site
drops the cookie now on one host, now on the other, and a strict pick would leave a live
heartbeat without its needed cookie. While both have their own consumers, both live; merging
them is a separate edit with a check on a live site, not a side effect of moving files.
"""

import json
import os
import re
import time
from urllib.parse import urlsplit

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.logging_.logging_ import logger_info

# Where login states go. A separate directory, not shared with uploads:
# the files differ in price (see the warning above), and shouldn't be mixed.
BROWSER_COOKIE_DIR = config_get('BROWSER_STATE_DIR', '/tmp/browser_state')

# The file name is built from the state name; anything a name must not carry
# is replaced. The name arrives by request, and `../` in it would mean writing anywhere.
#
# `\w` with the Unicode flag, not Latin only: people name the states, and a Cyrillic name
# turned into `_` entirely — the file got an empty name and the write was refused. Letters
# of any alphabet are nothing to fear, separators are, and none are left here.
BROWSER_COOKIE_NAME_RE = re.compile(r'[^\w.-]+', re.UNICODE)

BROWSER_COOKIE_NAME_LIMIT = 60

# The term closer than which a login counts as "dies soon". A day: enough to
# notice and refresh the login before a night scenario fails on it.
BROWSER_COOKIE_SOON_SEC = 24 * 3600


def browser_cookie_header(storage_state: dict, url: str) -> str:
    """
    The `Cookie:` string for an ordinary HTTP client — the cookies a browser would send to `url`.

    Search: cookie header string for an http client, cookies a browser would send to a url, build the cookie header

    The pick is the browser's own, and every condition here is not for show:
    domain (otherwise someone else's cookie leaves, and with it someone else's session), path (a site
    can have its own cookie on `/admin`), the `secure` flag (over http such a cookie is not
    sent), and the term — an expired one the server won't accept, but will surely answer
    as if we weren't logged in, and you'd be debugging a symptom.

    Returns:
        `name=value; name2=value2`. Empty — no cookies for this address.
    """
    parsed = urlsplit(str(url or ''))
    host = (parsed.hostname or '').lower()
    path = parsed.path or '/'
    secure = parsed.scheme == 'https'
    now = time.time()

    pairs = []
    for cookie in _cookies(storage_state):
        if not _domain_match(host, str(cookie.get('domain') or '')):
            continue
        if not path.startswith(str(cookie.get('path') or '/')):
            continue
        if cookie.get('secure') and not secure:
            continue
        expires = float(cookie.get('expires') or -1)
        if 0 < expires < now:
            continue
        name = str(cookie.get('name') or '')
        if name:
            pairs.append(f'{name}={cookie.get("value", "")}')

    return '; '.join(pairs)


def browser_cookie_netscape(storage_state: dict) -> str:
    """
    All cookies in `cookies.txt` format — the one `curl` and its kin understand.

    Search: cookies in cookies txt format, netscape cookie file for curl, export cookies for curl

    Needed where the request is made not by our code: pull a file that only logs
    in to a logged-in client, check a server answer by hand from the console. The format is old, but it
    is the only one common to all those tools.

    The first line is a mandatory format mark: without it `curl` doesn't read the file.
    """
    lines = ['# Netscape HTTP Cookie File', '# saved by browser_cookie']

    for cookie in _cookies(storage_state):
        domain = str(cookie.get('domain') or '')
        if not domain:
            continue
        # The second column is "spreads to subdomains or not". In the format that is
        # exactly what a leading dot in the domain means, written as a separate word.
        subdomains = 'TRUE' if domain.startswith('.') else 'FALSE'
        secure = 'TRUE' if cookie.get('secure') else 'FALSE'
        expires = int(float(cookie.get('expires') or 0))
        # A session cookie (no term) is written as zero in this format.
        expires = expires if expires > 0 else 0
        lines.append('\t'.join([domain, subdomains, str(cookie.get('path') or '/'),
                                secure, str(expires), str(cookie.get('name') or ''),
                                str(cookie.get('value') or '')]))

    return '\n'.join(lines) + '\n'


def browser_cookie_expiry(storage_state: dict) -> dict:
    """
    When the login dies: by the earliest dated cookie.

    Search: when the login dies by earliest cookie, cookie expiry of the session, when do the cookies expire

    We count by the **earliest**, not the last: a session is usually held by one
    cookie, and its death means logging out, no matter how long the rest have to live.

    Returns:
        dict: `expires_at` (as a string, empty — all session-only), `in_sec`, `in_days`,
        `soon` — dies within a day, `session_only` — how many cookies carry no term
        (they die with closing the context, and a file won't save them),
        `total`, `expired` — how many already expired.
    """
    now = time.time()
    soonest = 0.0
    session_only = 0
    expired = 0
    total = 0

    for cookie in _cookies(storage_state):
        total += 1
        expires = float(cookie.get('expires') or -1)
        if expires <= 0:
            session_only += 1
            continue
        if expires < now:
            expired += 1
            continue
        if soonest == 0.0 or expires < soonest:
            soonest = expires

    left = round(soonest - now) if soonest else 0

    return {
        'expires_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(soonest)) if soonest else '',
        'in_sec': left,
        'in_days': round(left / 86400, 1) if left else 0,
        'soon': bool(soonest) and left <= BROWSER_COOKIE_SOON_SEC,
        'session_only': session_only,
        'expired': expired,
        'total': total,
    }


def browser_cookie_state_save(storage_state: dict, name: str) -> str:
    """
    Puts the login state into a file. Returns the path.

    Search: save the login state to a file, persist the session cookies, write the cookie state

    The write goes through a temporary file with a rename: rewriting in place
    leaves a half-file if the process was killed mid-write — and a half-file holding a login
    is indistinguishable from a corrupted one, and that shows up on the next run, when you
    already need to be logged in.
    """
    path = _path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    temporary = f'{path}.tmp'
    with open(temporary, 'w', encoding='utf-8') as f:
        json.dump(storage_state or {}, f, ensure_ascii=False)
    os.replace(temporary, path)

    # Rights 600: the file equals a password, and a shared volume must not show it to neighbors.
    try:
        os.chmod(path, 0o600)
    except OSError as e:
        logger_info(f'[browser] could not set rights on the login file: {e}')

    logger_info(f'[browser] login state saved: {os.path.basename(path)}, '
                f'cookie {len(_cookies(storage_state))}')

    return path


def browser_cookie_state_load(name: str) -> dict:
    """
    Reads the login state from a file. No file — an empty dict, not an exception.

    Search: read the login state from a file, load saved cookies, restore the cookie state

    The empty dict because "there is no login" is a legitimate answer, the one
    every first session starts from: the caller will walk the login form and save the
    state itself. An exception here would force everyone to wrap the call in
    `try` just to get exactly that same empty dict.
    """
    path = _path(name)
    if not os.path.isfile(path):
        return {}

    try:
        with open(path, encoding='utf-8') as f:
            state = json.load(f)
    except Exception as e:
        # A broken file is not "there is no login", and silence here is wrong: the scenario
        # will go by the login form and be right, but the reason must be visible in the journal.
        logger_info(f'[browser] login file did not read: {e}')
        return {}

    return state if isinstance(state, dict) else {}


def browser_cookie_state_list() -> list[dict]:
    """Which login states lie on the disk: name, size, when saved.

    Search: which login states lie on disk, list saved cookie files, saved login states
    """
    directory = BROWSER_COOKIE_DIR
    if not os.path.isdir(directory):
        return []

    out = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith('.json'):
            continue
        path = os.path.join(directory, name)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        out.append({'name': name[:-len('.json')], 'bytes': stat.st_size,
                    'saved_at': time.strftime('%Y-%m-%d %H:%M:%S',
                                              time.localtime(stat.st_mtime))})

    return out


def _cookies(storage_state: dict) -> list[dict]:
    """The cookie list out of a state. A foreign shape — an empty list, not a crash:
    the state comes as a request body, from a file, and from someone else's browser."""
    cookies = (storage_state or {}).get('cookies')

    return [item for item in cookies if isinstance(item, dict)] if isinstance(cookies, list) else []


def _domain_match(host: str, domain: str) -> bool:
    """Whether a cookie fits this host.

    A leading dot in the domain means "and subdomains too": `.example.com` goes to
    `api.example.com` as well. Without the dot a cookie belongs to exactly one host — that's how the
    browser saved it, and widening the rule ourselves would mean handing cookies
    somewhere the browser itself would not send them.
    """
    domain = domain.lower().strip()
    if not domain or not host:
        return False

    if domain.startswith('.'):
        bare = domain[1:]
        return host == bare or host.endswith(f'.{bare}')

    return host == domain


def _path(name: str) -> str:
    """The state file path from its name. The name is cleaned: it arrives by request."""
    clean = BROWSER_COOKIE_NAME_RE.sub('_', os.path.basename(str(name or '').strip()))
    clean = clean.strip('._')[:BROWSER_COOKIE_NAME_LIMIT]
    if not clean:
        raise ValueError('login state name is empty')

    return os.path.join(BROWSER_COOKIE_DIR, f'{clean}.json')
