# HTTP proxy — going outside and checking that it really hides

> A proxy whose seen address matches ours hides nothing; a proxy can also pass our address in a header while showing a foreign origin.

Search: check proxy anonymity, proxy seen ip and headers, proxy reachability for a target site, proxy country by visible ip, parse proxy provider line, proxy pool rotation

## 1. Why

Sites count guests by the external address. A parser, a questionnaire, or an order card needs
its own exit, and one needs to know that the exit covers us. Three different questions are easy
to confuse:

| Question | Function |
|----------|----------|
| with what address the site sees us | `http_proxy_check(url)` |
| from what address the machine itself goes | `http_proxy_direct_ip()` |
| whether the proxy really hides us | `http_proxy_anonymity(url, direct_ip)` |

`http_proxy_pool` adds the next step for free public lists: fetch candidates, check them against
the target site, and rotate a live exit per attempt.

## 2. How to call

```python
from clacoto_tools.http_.http_proxy import (
    http_proxy_anonymity, http_proxy_direct_ip, http_proxy_url,
)

mine = (await http_proxy_direct_ip())['ip']
url = http_proxy_url('http', '198.51.100.4', 8080)
got = await http_proxy_anonymity(url, mine)
```

`direct_ip` is passed ready-made. On a registry walk it is one per batch; asking it per line
doubles the trips outside. `http_proxy_pool_fetch` pulls candidates, `http_proxy_pool_alive` keeps
the ones alive for the target, and `http_proxy_pool_rotate` hands out the next live proxy.

## 3. Matching addresses is not enough

A cheap proxy may go out with its own IP and put ours into `X-Forwarded-For`. The site reads the
header and sees us, while `origin` in the answer is foreign. `http_proxy_anonymity` also looks at
headers.

| Verdict | Meaning |
|---------|---------|
| `transparent` | our address is visible in `origin` or a header; `leak` names it |
| `anonymous` | we are not visible, but the intermediary is (`Via`, `X-Cache`) |
| `elite` | by this request we are not visible by anything |

The search is for our address inside a value, not for a header's presence. `X-Forwarded-For`
also appears on an honest channel with the previous hop. `elite` means not visible by this
request, not safe: a proxy that terminates TLS or keeps logs looks the same.

## 4. Three states, not "yes/no"

"Our address is visible" and "only the fact of a proxy is visible" are different troubles with
different prices. Merging them throws working channels out with leaky ones. `anonymous` suits
almost everywhere; `transparent` suits nowhere.

## 5. "Anonymous" and "reaches the site" are different questions

The anonymity check goes to its own service, which is close and fast. The same proxy may not let
a working site through at all: blocked range, 429, or a slow route. `http_proxy_reach(url, target)`
answers whether this address opens through this exit.

4xx and 5xx count as a failure: the site was reached, but one cannot work with it. `ok` answers
"can this exit be used", not "did bytes arrive". The wait (`HTTP_PROXY_REACH_TIMEOUT`, 25 s) is
larger than for checking one's own IP, because a foreign site through a free exit can take
fifteen seconds. Check a batch at once with `asyncio.gather`; a dead address holds the timeout
whole. Choose the first fit in delivery order, not the fastest answer: the speed of a main page
says nothing about whether the exit lives through the work. The scheme in `target` is
mandatory: a bare domain is not repaired, the answer comes back `ok: False` with `status: 0` and
the words `UnsupportedProtocol` in `error` — the same shape a dead proxy gives, so read the reason
and not only the flag.

## 6. Where the address is from is a separate question

The anonymity check says what address the site sees, not where that address is from. For a
Ukrainian store an order from Ecuador is visible at once. A registry label is not evidence: a
batch tagged `UA` turned out Mexican, Paraguayan, and Indonesian.

```python
from clacoto_tools.http_.http_proxy import http_proxy_country

where = await http_proxy_country(['203.0.113.20', '203.0.113.21'])
```

Ask about the **visible** address (`ip` from the check or anonymity result), not the connection
string; a port glued to the address is cut off on the way in. The proxy can be in one country and
exit through another. The lookup itself goes direct, over plain HTTP, not through the channel being
examined — the proxy is never asked where it is. A batch of a hundred is one trip; one by
one is a hundred trips, and the free service starts refusing. Between batches take a pause: the
limit is 15 requests a minute. Unrecognized addresses are absent from the answer, not empty
strings, and a found line carries `country` and `isp`.

## 7. A refusal is a result, not an incident

`http_proxy_check`, `http_proxy_anonymity`, and `http_proxy_reach` do not throw. They run in a
batch over a registry, and one dead line must not drop the rest. A refusal returns the same
shape as success, with `ok: False` and a textual `error`, so the caller stores the outcome through
one code path. The address service is `HTTP_PROXY_CHECK_URL`; the header service is
`HTTP_PROXY_HEADERS_URL` and is asked only for anonymity.

The refusal words come from a table keyed by the exception's name — `ConnectTimeout` reads as "the
proxy did not answer in time", `ProxyError` as "the proxy refused, check the login and password" —
cut at 200 characters. A `socks5://` line on a machine without `socksio` is named apart as a missing
dependency: it is fixed by installing a package, not by changing the address. Every check opens its
own client with redirects turned off, because a reused connection answers "did it work back then".
`http_proxy_direct_ip` asks the same question without a proxy and repeats its cached answer for half
an hour; `force=True` asks again.

## 8. Parsing the provider's line

Channels are bought in batches with formats such as `socks5://user:pass@host:1080`,
`host:1080:user:pass`, and `host:1080`. `http_proxy_parse` understands these. A password with `:`
and `@` is ambiguous in the short record; enter such a channel with a full scheme. Where the guess
is safe, it is made: an `@` inside a short line's password stays there, because the last `@` counts
as the separator only when what follows looks like `host:port`, and after the login everything left
is the password, colons included. A line with three colon-separated parts, a port that is not
digits, or a scheme outside `http, https, socks5, socks5h` fails with a `ValueError` in words; a
line without a scheme counts as `http`, so SOCKS must be named.

`http_proxy_url` escapes login and password for httpx and Playwright; `http_proxy_ws_url` decodes
them for `websockets`. Confusing them gives 407 in a socket with working HTTP. The parts come back
from parsing exactly as the line held them: a line already carrying an escaped password parses to
that escaped form, and `http_proxy_parse(http_proxy_url(…))` returns the escape, not the secret.
For a log there is `http_proxy_hide`, which keeps the login and puts three dots in place of the
password; an address with no credentials is returned unchanged.

## 9. Proxy pool

`http_proxy_pool_fetch(sources, limit)` asks six public list-apis at once, twenty seconds apiece,
reads `ip` and `port` out of the JSON shapes or scans plain text for `ip:port`, and cuts duplicates
between the sources; every source that brought nothing is named in `errors`. `limit` cuts the list
after the duplicates were removed. For exits of one country there is
`http_proxy_pool_country_sources(code)`: the code goes into four addresses in the case each service
wants, and the wrong case is an empty list without explanations. A declared country is a label, not
a fact — confirm what arrived with `http_proxy_country`.

`http_proxy_pool_alive(proxies, probe, workers, timeout)` warms candidates in parallel, forty at a
time, six seconds each: a GET with a browser user agent, each probe through its own fresh client,
the address always given the `http://` scheme. A candidate counts alive on a 200 whose body runs
over a thousand characters, so a thin placeholder page is a refusal and a login wall is a
success — the question is this target, not a proxy in general. A list degrades within minutes.

`http_proxy_pool_rotate(proxies, per_ip)` is an attempt counter: its `next()` gives the next live
proxy, `burn()` strikes one out, and `left()` counts the handouts still due rather than the proxies
left. Addresses are stored with `http://` in front (an address that already has a scheme is kept as
it stands), each is handed out `per_ip` times in a round walk, and once everything is burnt `next()`
returns an empty string rather than raising.

A live foreign proxy is a foreign transport. Pass the address to `http_pool_transport(proxy)`
rather than mixing exits in one connection.

## 10. Worked example

Check one proxy, then whether it reaches the target:

```python
from clacoto_tools.http_.http_proxy import http_proxy_direct_ip, http_proxy_reach, http_proxy_url

mine = (await http_proxy_direct_ip())['ip']
url = http_proxy_url('http', '198.51.100.4', 8080)
print(await http_proxy_reach(url, 'https://shop.example'))
```

The result has `ok`, `status`, `ms`, `bytes`, and `error`. A `status` of 200 with `ok: True` is a
usable exit for this target; a 429 or a timeout is a refusal for this attempt.

## 11. Known problems

- Matching the exit address is not enough. Anonymity and reach are separate questions.
- A refusal is a result, not an incident. One dead line must not drop the rest of a batch.
- The provider's line is text. Parse it before trusting a field.
- A live foreign proxy is a foreign transport. Pass the address to `http_pool_transport` rather
  than mixing exits in one connection.
- The country a free list declares is a label. Confirm it with `http_proxy_country`; that lookup
  goes direct and not through the exit being examined.
- Alive for the pool means a 200 whose body runs past a thousand characters. A thin page is a
  refusal, a login wall is a success.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c565c9c0
http_proxy    2c99ed91
http_proxy_pool 11b9069c
-->
