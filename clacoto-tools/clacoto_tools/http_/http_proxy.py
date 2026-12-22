"""Network proxy: assemble an address, check it, learn the external IP.

Search: proxy address assembly and check, what is my external ip through the proxy, is this proxy anonymous
Documentation: http_proxy

⚠ **Why in the common layer, not in a project.** The proxy is needed by both ends of
one job: OtherAi drives Chromium through it, ExampleAi knocks on the site's API
through the very same one, keeps presence and the websocket. Had we spread this across
projects, we would have gotten two assemblies of one URL and two different readings of
"the proxy does not answer", diverging at the very first edit.

## What this is for at all

Consumer sites count accounts **by the external address**: from one IP they let several
profiles in, further logins get rejected. That is why a profile needs its own exit, and
needs it **in all doors at once** — the site sees the same account sometimes from the
browser, sometimes from our HTTP, and different addresses look worse to it than one
shared.

## What is here

* `http_proxy_parse` — break a provider's line into parts;
* `http_proxy_url` — assemble an address from parts, escaping the login and password;
* `http_proxy_hide` — the same address without the password: for the log and for the outward answer;
* `http_proxy_check` — go through the proxy and learn **by what address we are seen**;
* `http_proxy_direct_ip` — the same question, but **without a proxy**: from what address
  the machine itself goes. Needed for comparison: a proxy exiting with our own address
  hides nothing — and it is better to learn this in the registry than from the site.

⚠ **The line parsing is needed because channels are bought in batches.** The provider
sends a list — one line per exit, and each has its own format: someone
`socks5://user:pass@host:1080`, someone `host:1080:user:pass`. Setting up five such
fields per line is a sure way to get it wrong on the twentieth channel.

⚠ **The check answers the question "what is our exit", not "is the proxy alive".**
The difference is material: two different proxies often exit with the very same IP, and
then they share the site's limit without showing it in any way. That is why the check is
obliged to return the address it saw, and occupancy must be counted **by it**, not by
the connection string.

## ⚠ Two forms of one address

`httpx` decodes `%40` in the password, `websockets` does **not**: it takes userinfo
as is (`urlparse.username` does not touch percent-encoding) and sends it in
`Proxy-Authorization`. The very same address therefore works in HTTP and gets 407 in
the socket — exactly on those passwords that contain `@` or `:`, that is, on half of
what providers hand out.

Verified live on the bench: with a plain password the socket passes, with
`p%40ss%3Aword` — "proxy rejected connection: HTTP 407".

Hence two functions instead of one: `http_proxy_url` gives the escaped form (httpx,
Playwright and the registry expect it), `http_proxy_ws_url` — the same string with the
login and password decoded, for `websockets`. Parsing of the address does not suffer:
`urlparse` separates userinfo at the **last** `@`, and it is at the end.

## SOCKS

`socks5://` is something httpx understands only with the `socksio` package
(`httpx[socks]`). Its absence is not a proxy breakdown but a missing dependency, and
the conversation is different: in the first case they change the proxy, in the second
they install the package. That is why the case is parsed separately and named in words.
"""

import asyncio
import time
from urllib.parse import quote, unquote

import httpx

from clacoto_tools.logging_.logging_ import logger_info

# The schemes httpx understands. We do not take `socks4`: from live proxies it has
# nearly vanished, and an extra scheme in the list is an extra branch in the check.
HTTP_PROXY_SCHEMES = ('http', 'https', 'socks5', 'socks5h')

# Where we go for our own address. It answers `{"ip": "198.51.100.4", "country": "UA", …}`.
#
# ⚠ **We take the country from the same place as the address, not with a second
# request.** It is the very same knowledge ("where we are seen from"), and digging it
# out with two trips would mean doubling the check time for every exit — and they check
# them in batches of two dozen.
#
# ⚠ The service is over **HTTPS**: through the proxy goes the whole request, and over
# HTTP the channel's owner sees its content. There are no secrets here, but the rule
# is cheaper than the exception.
#
# ⚠ The address is set by a variable because the service will one day fall over or
# start demanding a key, and changing that by editing code in two projects is a bad
# plan. The answer may carry no country (a different service) — then it is simply empty.
HTTP_PROXY_CHECK_URL = 'https://ipinfo.io/json'

# The check must be fast: they run it in a batch over the whole registry. A proxy that
# thinks longer than fifteen seconds is unfit for the work anyway.
HTTP_PROXY_CHECK_TIMEOUT = 15.0

# How long we wait for a working site through the proxy. ⚠ More than for checking one's
# own IP: the check service is close and answers fast, while a foreign shop through a
# free exit hands out its home page even in fifteen seconds — and is perfectly alive at
# that.
HTTP_PROXY_REACH_TIMEOUT = 25.0

# Where we go for the address's country. ⚠ The batch method: a hundred addresses per
# trip. One by one that is a hundred trips, and the free service answers with refusal
# before we finish.
HTTP_PROXY_COUNTRY_URL = 'http://ip-api.com/batch?fields=status,countryCode,query,isp'

# How many addresses in a batch — the service's own limit.
HTTP_PROXY_COUNTRY_BATCH = 100

# The pause between batches. ⚠ The free limit is 15 requests a minute; under four
# seconds, and the rest of the list comes back refused.
HTTP_PROXY_COUNTRY_NAP = 4.2

HTTP_PROXY_COUNTRY_TIMEOUT = 30.0

# Where we go for the headers. ⚠ A separate service from `HTTP_PROXY_CHECK_URL`, and
# this is not a duplicate: that one answers "by what address we are seen", this one —
# "what else left along with the request". The second is asked less often (the
# anonymity check), the first — on every registry round.
HTTP_PROXY_HEADERS_URL = 'https://httpbin.org/get'

# The headers with which a proxy gives out whoever stands behind it. ⚠ The list is
# closed and short on purpose: we look in them for OUR address, not for the fact they
# exist, and an extra name adds nothing here.
HTTP_PROXY_LEAK_HEADERS = (
    'x-forwarded-for', 'x-real-ip', 'forwarded', 'client-ip', 'x-client-ip',
    'x-originating-ip', 'true-client-ip', 'cf-connecting-ip',
)

# The headers that show the request went through a middleman — even when our address
# did not leak. For a site this is enough to tell a proxy apart from an ordinary guest.
HTTP_PROXY_MARK_HEADERS = ('via', 'x-proxy-id', 'proxy-connection', 'x-cache')

# What we answer about anonymity. ⚠ Three states, not "yes/no": "our address is
# visible" and "only the proxy fact is visible" are different troubles with different
# prices, and merging them into one "not anonymous" means throwing out working channels
# together with leaky ones.
HTTP_PROXY_ANONYMITY = ('transparent', 'anonymous', 'elite')


def http_proxy_parse(text: str, scheme: str = 'http') -> dict:
    """A provider's line → parts: `{scheme, host, port, username, password}`.

    Search: parse a provider proxy line, proxy host port login password parts, read a socks5 or http proxy string

    Understands the three notations that are exactly what gets met:

    * `socks5://user:pass@host:1080` — with the scheme named;
    * `host:1080:user:pass` — the most frequent from sellers, it has no scheme;
    * `host:1080` — a channel without authorization.

    Args:
        text: the line as the provider sent it.
        scheme: what to count a schemeless entry as. By default `http` — that is how
            most hand them out; SOCKS in such a line has to be chosen by hand.

    Returns:
        dict: the address parts. The password and login are **as in the line**, with no
        escaping: `http_proxy_url` escapes them at assembly.

    Raises:
        ValueError: parsing failed. The text suits a human as an answer: they pasted
            the line and must understand why it did not fit.

    ⚠ **A password with `:` and `@` breaks the short notation, and that is not our
    trouble.** In `host:port:user:pass` the separator is a colon, and a password `p:ss`
    makes the line ambiguous. Such channels are set up with the full notation with a
    scheme, where userinfo is separated by the last `@`; warning about this is cheaper
    than guessing.
    """
    raw = str(text or '').strip()
    if not raw:
        raise ValueError('empty string')

    if '://' in raw:
        got_scheme, rest = raw.split('://', 1)
        scheme = got_scheme.strip().lower()
    else:
        rest = raw

    username = password = ''

    # ⚠ **An `@` in the line does not yet mean "the full notation".** In the short one
    # it is met inside the password — `host:1080:user:p@ss` is a perfectly ordinary
    # line from a seller — and splitting at the last `@` made a host "ss" out of it.
    # Caught at the very first setup.
    #
    # We tell them apart by what stands **after** the last `@`: in the full notation
    # there is `host:port` there, that is, a colon and digits. No match — means `@` was
    # part of the password, and the entry is short.
    if '@' in rest and _host_port(rest.rsplit('@', 1)[1]):
        auth, rest = rest.rsplit('@', 1)
        username, _, password = auth.partition(':')
    else:
        # The short notation `host:port:user:pass`. We cut at the first two colons:
        # the remainder wholesale is the password, even if it has its own colons.
        parts = rest.split(':')
        if len(parts) >= 4:
            rest = ':'.join(parts[:2])
            username, password = parts[2], ':'.join(parts[3:])
        elif len(parts) == 3:
            raise ValueError('unclear entry: expected "host:port" or '
                             '"host:port:login:password"')

    host, _, port = rest.rpartition(':')
    if not host or not port.isdigit():
        raise ValueError('cannot parse host and port: expected "host:port"')

    if scheme not in HTTP_PROXY_SCHEMES:
        raise ValueError(f'scheme not in the list: {scheme}')

    return {'scheme': scheme, 'host': host.strip(), 'port': int(port),
            'username': username, 'password': password}


def http_proxy_url(scheme: str, host: str, port: int,
                   username: str = '', password: str = '') -> str:
    """The proxy address in one line: `socks5://user:pass@host:1080`.

    Search: proxy address in one line, socks five url with login and port, build the proxy string

    Args:
        scheme: `http`, `https`, `socks5` or `socks5h`.
        host: the proxy's name or address.
        port: the port.
        username: the login; empty — a proxy without a password.
        password: the password.

    Returns:
        str: an address fit for `httpx(proxy=…)` and for Playwright.

    ⚠ **The login and password are escaped.** Proxy providers regularly have `@`, `:`
    and `/` in the password, and it is exactly on them that the URL is parsed: an
    unescaped `p@ss` turns part of the password into a host name, and the error looks
    like "the proxy does not answer" — they would look for it anywhere but in the
    password.
    """
    scheme = str(scheme or 'http').strip().lower()
    if scheme not in HTTP_PROXY_SCHEMES:
        raise ValueError(f'proxy scheme not in the list: {scheme}')

    auth = ''
    if username:
        auth = quote(str(username), safe='') + \
               (':' + quote(str(password), safe='') if password else '') + '@'

    return f'{scheme}://{auth}{str(host).strip()}:{int(port)}'


def http_proxy_hide(url: str) -> str:
    """The same address, but without the password: `socks5://user:•••@host:1080`.

    Search: proxy address without the password, masked proxy for logs, printable proxy url

    For the log, the outward answer and the page. ⚠ The rule is simple: **the proxy
    password leaves its storage in exactly one direction** — into the client that will
    go through it. Everything else shows this line.
    """
    raw = str(url or '')
    if '@' not in raw or '://' not in raw:
        return raw

    scheme, rest = raw.split('://', 1)
    auth, host = rest.rsplit('@', 1)
    user = auth.split(':', 1)[0]

    return f'{scheme}://{user}:•••@{host}' if ':' in auth else f'{scheme}://{user}@{host}'


def http_proxy_ws_url(url: str) -> str:
    """The same address, but with the login and password decoded — for `websockets`.

    Search: proxy url decoded for websockets, percent decoded proxy for the ws library, proxy form for websockets

    ⚠ **Not cosmetics, a fix of a real failure.** `websockets` sends userinfo in
    `Proxy-Authorization` as is, without decoding: the password `p%40ss%3Aword` leaves
    to the proxy exactly with these characters, and it answers 407. `httpx` decodes the
    same line and passes — that is, the profile's HTTP doors work while the chat is
    silent, and it looks like the socket's trouble, not the password's.

    Empty at the entrance — empty at the exit: "there is no exit" stays "there is no
    exit".
    """
    raw = str(url or '')
    if '://' not in raw or '@' not in raw:
        return raw

    scheme, rest = raw.split('://', 1)
    auth, host = rest.rsplit('@', 1)
    username, _, password = auth.partition(':')

    auth = unquote(username) + (':' + unquote(password) if password else '')

    return f'{scheme}://{auth}@{host}'


# Our own external address and when it was learned. It changes rarely (for a server —
# nearly never), and asking it for every page render means going outward for a line
# that has not changed in a month.
_direct: dict = {'ip': '', 'country': '', 'at': 0.0}

# How long this answer lives. Half an hour: an address change at the server is an
# event they learn about without us, and keeping it forever is impossible — a dynamic
# address happens even at a developer's machine.
HTTP_PROXY_DIRECT_FRESH_SEC = 30 * 60


async def http_proxy_direct_ip(force: bool = False) -> dict:
    """From what address the machine goes outward **without** a proxy.

    Search: my external ip without a proxy, direct exit address of the machine, what ip does the site see without the proxy

    Args:
        force: ask again, ignoring the cache.

    Returns:
        dict: `ip`, `country` and `ok`. No get-through — `ok: False` and an empty
        address; that is not trouble, it is "we do not know right now".

    ⚠ **Why it is here at all.** A proxy whose seen address matches ours hides
    nothing: the request goes past it, or it is transparent. For a site counting
    accounts by IP this is the worst case — all "proxied" profiles turn out on one
    address, and we would learn about it from the blocks. The comparison costs one
    trip per half hour.

    ⚠ **Raises nothing** for the same reason as `http_proxy_check`: it is called on a
    page render, and a service's refusal must not drop the exit list.
    """
    if not force and _direct['ip'] and time.monotonic() - _direct['at'] < HTTP_PROXY_DIRECT_FRESH_SEC:
        return {'ip': _direct['ip'], 'country': _direct['country'], 'ok': True}

    got = await http_proxy_check('')
    if got['ok']:
        _direct.update({'ip': got['ip'], 'country': got['country'], 'at': time.monotonic()})

    return {'ip': got['ip'], 'country': got['country'], 'ok': got['ok']}


async def http_proxy_check(url: str = '', check_url: str = HTTP_PROXY_CHECK_URL,
                           timeout: float = HTTP_PROXY_CHECK_TIMEOUT) -> dict:
    """Goes outward through the proxy and returns the address it saw.

    Search: external ip through the proxy, does the proxy work and what ip shows, check a proxy by opening the ip api

    Args:
        url: the proxy address (`http_proxy_url`). **Empty — we go directly**: with the
            same code we answer the question "and what address do we ourselves have".
        check_url: where we go for our IP. The answer is expected as JSON with an `ip`
            field.
        timeout: the waiting limit, seconds.

    Returns:
        dict: `ok` — whether it went, `ip` — by what address we are seen, `country` —
        the ISO-3166 alpha-2 country code (`UA`, `DE`), `ms` — how long the trip took,
        `error` — the refusal's reason in words (empty on success).

    ⚠ **Raises nothing.** The check is run in a batch over the whole registry, and one
    dead line must not drop the rest. A refusal is a check result, not an incident.

    ⚠ **Its own client, not the common transport.** The check goes once in a line's
    life and must open the connection afresh: a reused connection would answer the
    question "did the proxy work back then", not "does it work now".
    """
    started = time.monotonic()

    try:
        async with httpx.AsyncClient(proxy=url or None, timeout=timeout,
                                     follow_redirects=False) as client:
            response = await client.get(check_url)
            response.raise_for_status()
            body = response.json()
    except ImportError as e:
        # `socks5://` without the `socksio` package. A separate branch on purpose: this
        # is a missing dependency, not the proxy's trouble, and it is fixed by
        # installing `httpx[socks]`, not by changing the address.
        return _fail(f'no SOCKS support: {e}; install httpx[socks]', started)
    except httpx.HTTPError as e:
        # ⚠ The exception's text is sometimes empty — for `ConnectTimeout` it is always
        # empty, and the line came out as "ConnectTimeout:" with a colon into nowhere.
        # The type name tells a human nothing, so the frequent cases get their own
        # phrase.
        return _fail(_why(e), started)
    except ValueError as e:
        # The answer did not parse as JSON: usually it is the provider's stub page or
        # a "pay for access" portal served instead of our request.
        return _fail(f'the answer is not as expected: {e}'[:200], started)

    ip = str((body or {}).get('ip') or '').strip()
    if not ip:
        return _fail('the service gave no address', started)

    # The country code — two letters and uppercase: that is how ISO writes it, and
    # that is how they compare it. Absent from the answer — empty, not "??": "we do not
    # know" and "the country is such" are different things, and the second must not
    # come out of a default.
    country = str((body or {}).get('country') or '').strip().upper()[:2]

    logger_info(f'[proxy] {http_proxy_hide(url) if url else "direct exit"} → {ip}'
                + (f' ({country})' if country else ''))

    return {'ok': True, 'ip': ip, 'country': country, 'ms': _ms(started), 'error': ''}


async def http_proxy_anonymity(url: str, direct_ip: str = '',
                               check_url: str = HTTP_PROXY_HEADERS_URL,
                               timeout: float = HTTP_PROXY_CHECK_TIMEOUT) -> dict:
    """Whether the proxy really hides us: the address, the headers, the verdict.

    Search: is the proxy anonymous, does the proxy leak the real ip, proxy honesty verdict with evidence

    Args:
        url: the proxy address (`http_proxy_url`). Empty — a refusal: the question
            "does the direct exit hide us" has no meaning.
        direct_ip: our real address. Empty — it will ask itself
            (`http_proxy_direct_ip`), but on a registry round they pass it ready:
            otherwise this is an extra outward trip per line.
        check_url: the service that gives out `origin` and `headers`.
        timeout: the waiting limit, seconds.

    Returns:
        dict: `ok` — whether we got through; `ip` — by what address we are seen;
        `anonymity` — one of `HTTP_PROXY_ANONYMITY`; `leak` — the header our address
        leaked through (empty if it did not leak); `marks` — the middleman's marker
        headers; `ms`, `error`.

    ⚠⚠ **Matching addresses is not enough.** A proxy can exit with its own IP and
    still send `X-Forwarded-For: <our address>` — the site will read the header and
    see us. This is the most frequent case of cheap channels, and by `origin` alone it
    is indistinguishable from an honest one: the address is foreign after all.

    ⚠ `elite` does not mean "safe" — it means "by this request we are not visible". A
    proxy that inserts itself into TLS or keeps its own log looks the same; the check
    answers the question "what left to the site", and only that.

    ⚠ Raises nothing, just like `http_proxy_check`: a refusal is a check result, not
    an incident. It must not drop a batch of lines.
    """
    started = time.monotonic()
    if not str(url or '').strip():
        return {**_fail('the proxy address is not set', started),
                'anonymity': '', 'leak': '', 'marks': []}

    mine = str(direct_ip or '').strip()
    if not mine:
        mine = (await http_proxy_direct_ip())['ip']

    try:
        async with httpx.AsyncClient(proxy=url, timeout=timeout,
                                     follow_redirects=False) as client:
            response = await client.get(check_url)
            response.raise_for_status()
            body = response.json()
    except ImportError as e:
        return {**_fail(f'no SOCKS support: {e}; install httpx[socks]', started),
                'anonymity': '', 'leak': '', 'marks': []}
    except httpx.HTTPError as e:
        return {**_fail(_why(e), started), 'anonymity': '', 'leak': '', 'marks': []}
    except ValueError as e:
        return {**_fail(f'the answer is not as expected: {e}'[:200], started),
                'anonymity': '', 'leak': '', 'marks': []}

    seen = str((body or {}).get('origin') or '').strip()
    headers = {str(k).lower(): str(v) for k, v in ((body or {}).get('headers') or {}).items()}
    leak, marks = _leak_find(headers, mine)

    # ⚠ Our address in `origin` is also a leak, and the crudest one: the request left
    # past the proxy, or the proxy is transparent. It is marked with the same field so
    # the caller parses one case, not two.
    if mine and mine in seen:
        leak = leak or 'origin'

    anonymity = 'transparent' if leak else ('anonymous' if marks else 'elite')

    return {'ok': True, 'ip': seen, 'country': '', 'ms': _ms(started), 'error': '',
            'anonymity': anonymity, 'leak': leak, 'marks': marks}


async def http_proxy_reach(url: str, target: str,
                           timeout: float = HTTP_PROXY_REACH_TIMEOUT) -> dict:
    """Whether the proxy reaches **this** address; the answer is the code and the trip length.

    Search: does the proxy reach this address, proxy to host probe with code and trip, can the proxy open this url

    Args:
        url: the proxy address (`http_proxy_url`). Empty — we go directly, with the
            same code: "and does this open at all without a proxy".
        target: where we knock — usually the home page of the site the work is ahead
            with.
        timeout: the waiting limit, seconds.

    Returns:
        dict: `ok` — whether the site answered with a 2xx/3xx code, `status` — the
        answer code (0 if we did not get through), `ms` — how long the trip took,
        `bytes` — the body length, `error` — the reason in words (empty on success).

    ⚠⚠ **"Anonymous" and "reaches" are different questions, and the second does not
    follow from the first.** The anonymity check (`http_proxy_anonymity`) goes to its
    own service: it is close, answers everyone, and nearly always fast. A working site
    may not let the same proxy in at all — by blocking the range, a limit (429), or
    just a slow route. A measurement on the live registry: of twelve addresses with the
    `elite` verdict **two** reached the shop, another two answered 429.

    ⚠ 4xx and 5xx count as a failure: we reached the site, but working with it is
    impossible — a 429 from this address will not become a 200 at the next step. `ok`
    answers the question "can this exit be used", not "did we touch bytes".

    ⚠ Redirects are NOT followed (`follow_redirects=False`): a 301 from the home page
    is already proof the site answers, and walking the chain means measuring other
    people's hops instead of our exit.

    ⚠ **Raises nothing** — like `http_proxy_check`: the check is run in a batch, and
    one dead line must not drop the rest.
    """
    started = time.monotonic()

    try:
        async with httpx.AsyncClient(proxy=url or None, timeout=timeout,
                                     follow_redirects=False) as client:
            response = await client.get(target)
    except Exception as error:  # noqa: BLE001 — the reason is returned in words
        return {'ok': False, 'status': 0, 'ms': _ms(started), 'bytes': 0,
                'error': _why(error)}

    code = int(response.status_code)
    ok = 200 <= code < 400

    return {'ok': ok, 'status': code, 'ms': _ms(started),
            'bytes': len(response.content),
            'error': '' if ok else f'the site answered {code}'}


async def http_proxy_country(ips: list,
                             timeout: float = HTTP_PROXY_COUNTRY_TIMEOUT) -> dict:
    """The country and provider for a batch of addresses: `{ip: {'country', 'isp'}}`.

    Search: country and provider of ips, geo of a batch of proxies, which country is this ip from

    Args:
        ips: the addresses (without ports). Repeats and junk are filtered out by
            themselves.
        timeout: the waiting limit per batch.

    Returns:
        dict: address → `{'country': 'UA', 'isp': 'Kyivstar'}`. Addresses not learned
        are simply absent from the answer — an empty line would mean "the country is
        unknown", and that is a different claim than "we did not ask".

    ⚠⚠ WHY. The anonymity check answers "by what address we are seen", but not "where
    this address is from". Meanwhile for the work these are different questions: to a
    Ukrainian shop an order from Ecuador is visible at once, and no browser fingerprint
    covers that. A live case: two thousand addresses stood in the registry tagged `UA`,
    and on inspection turned out Mexican, Paraguayan and Indonesian — the tag was set
    at setup, by the filter's country, not by the address itself.

    ⚠ We ask in a BATCH: a hundred addresses per trip. One by one that is a hundred
    trips, and the free service answers them with refusal before we finish.

    ⚠ **Raises nothing.** They call it across the whole registry, and a service's
    refusal is no reason to drop the proxy check: the same contract as `http_proxy_check`.
    """
    rows = []
    for one in (ips or []):
        host = str(one or '').split(':')[0].strip()
        if host and host not in rows:
            rows.append(host)
    if not rows:
        return {}

    found = {}
    async with httpx.AsyncClient(timeout=timeout) as client:
        for at in range(0, len(rows), HTTP_PROXY_COUNTRY_BATCH):
            part = rows[at:at + HTTP_PROXY_COUNTRY_BATCH]
            try:
                response = await client.post(
                    HTTP_PROXY_COUNTRY_URL,
                    json=[{'query': host} for host in part])
                response.raise_for_status()
                body = response.json()
            except Exception as error:  # noqa: BLE001 — see the docstring
                logger_info(f'address countries: no answer — {_why(error)}')
                continue

            for row in body or []:
                if str(row.get('status') or '') != 'success':
                    continue
                found[row['query']] = {
                    'country': str(row.get('countryCode') or '').upper()[:2],
                    'isp': str(row.get('isp') or '')[:190],
                }

            # ⚠ The pause between batches: the free limit is 15 requests a minute,
            # and without it the rest of the list comes back refused.
            if at + HTTP_PROXY_COUNTRY_BATCH < len(rows):
                await asyncio.sleep(HTTP_PROXY_COUNTRY_NAP)

    return found


# The refusals that happen more often than the rest — in words. The others show by
# type name: it at least tells one from another.
HTTP_PROXY_WHY = {
    'ConnectTimeout': 'the proxy did not answer in time',
    'ConnectError': 'cannot reach the proxy',
    'ProxyError': 'the proxy refused — check the login and password',
    'ReadTimeout': 'the proxy took the request but did not answer',
    'RemoteProtocolError': 'the proxy dropped the connection',
    'ReadError': 'the proxy dropped reading mid-way',
    'WriteError': 'the proxy dropped the transfer',
    'ConnectionResetError': 'the proxy reset the connection',
    'PoolTimeout': 'no free connection was waited for',
}


def _leak_find(headers: dict, mine: str) -> tuple:
    """Whether our address leaked into the headers and whether the middleman is visible.

    Returns:
        `(the header name holding our address or '', the list of marker headers)`.

    ⚠ We look for **our address inside the value**, not for the header's mere presence:
    a `X-Forwarded-For` happens even on an honest channel — it puts its own previous
    hop there. The trouble begins when it is us standing in it.
    """
    leak = ''
    for name in HTTP_PROXY_LEAK_HEADERS:
        if mine and mine in headers.get(name, ''):
            leak = name
            break

    marks = [name for name in HTTP_PROXY_MARK_HEADERS if headers.get(name)]

    return leak, marks


def _host_port(text: str) -> bool:
    """Does it look like `host:port`. Needed to tell the full notation from the short one."""
    host, _, port = str(text).rpartition(':')

    return bool(host) and port.isdigit()


def _why(error: Exception) -> str:
    """The refusal in words: the exception's text, and absent it — a phrase by type."""
    name = type(error).__name__
    text = str(error).strip()

    if text:
        return f'{HTTP_PROXY_WHY.get(name, name)}: {text}'[:200]

    return HTTP_PROXY_WHY.get(name, name)


def _fail(error: str, started: float) -> dict:
    """A check refusal as one view: the same form as success has.

    ⚠ The form matches success **by keys**, not just by looks: the caller puts the
    outcome into the base with the same code, and a missing key would turn into a
    `KeyError` exactly at the moment the proxy died.
    """
    return {'ok': False, 'ip': '', 'country': '', 'ms': _ms(started), 'error': error}


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
