# HTTP proxy — going outside and checking that it really hides

> A proxy whose seen address matches ours hides nothing.
> Worse: a proxy can go out with **someone else's** address while sending ours in
> a header — by a single `origin` that is indistinguishable from an honest one.

## 1. Why

Sites count guests by the external address. A questionnaire, an order card, a parser needs
its own exit — and one needs to know the exit works: not just "answers" but
**covers us**.

The module answers three different questions, and confusing them is expensive:

| Question | Function |
|--------|---------|
| with what address they see us | `http_proxy_check(url)` |
| from what address the machine itself goes | `http_proxy_direct_ip()` |
| whether the proxy really hides us | `http_proxy_anonymity(url, direct_ip)` |

## 2. How to call

```python
from http_.http_proxy import (http_proxy_anonymity, http_proxy_direct_ip,
                              http_proxy_parse, http_proxy_url)

mine = (await http_proxy_direct_ip())['ip']        # 198.51.100.20
url = http_proxy_url('http', '198.51.100.4', 8080)
got = await http_proxy_anonymity(url, mine)
# {'ok': True, 'ip': '198.51.100.4', 'anonymity': 'elite', 'leak': '', 'marks': []}
```

⚠ `direct_ip` is passed **ready-made**: on a registry walk it is one per batch, and
asking it per line means doubling the number of trips outside.

## 3. ⚠⚠ Matching addresses is not enough

The most frequent trouble of cheap channels: the proxy goes out with its own IP and puts ours into
`X-Forwarded-For`. The site reads the header and sees us — even though `origin` in the
answer is foreign, and the check "seen address ≠ ours" says "all is fine".

Therefore `http_proxy_anonymity` also looks at headers:

| Verdict | What it means |
|---------|-----------|
| `transparent` | our address is visible — in `origin` or in a header (`leak` names it) |
| `anonymous` | we are not visible, but the intermediary is (`Via`, `X-Cache`…) |
| `elite` | by this request we are not visible by anything |

⚠ What is sought is **our address inside the value**, not the header's mere presence:
`X-Forwarded-For` happens even on an honest channel — it puts the previous hop there.
The trouble starts when we stand in it.

⚠ `elite` does not mean "safe" — it means "by this request we are not visible".
A proxy substituting itself into TLS or keeping its own log looks the same.

## 4. ⚠ Three states, not "yes/no"

"Our address is visible" and "only the fact of a proxy is visible" — different troubles with different prices.
Merging them into one "not anonymous" means throwing out working channels together with
leaky ones: `anonymous` suits almost everywhere, `transparent` suits nowhere.

## 4.1 ⚠⚠ "Anonymous" and "reaches the site" are different questions

The anonymity check goes to **its own** service: it is close, answers everyone and
almost always fast. The same proxy may not let a working site through at all —
by blocking a range, a limit (429), or just a slow route.

Measured on a live registry of over two thousand free addresses: of
twelve with the verdict `elite` the main page of an online store opened **two**, another
two answered 429, the rest were silent on timeout. Sending took any of them
as fit, spent a minute of browser and fell with `ERR_TIMED_OUT` — and it looked
like a scenario breakage, not a choice of exit.

Hence `http_proxy_reach(url, target)`: whether **this** address opens through
**this** exit.

```python
from http_.http_proxy import http_proxy_reach

got = await http_proxy_reach('http://198.51.100.4:8080', 'https://shop.example')
# {'ok': True, 'status': 200, 'ms': 14820, 'bytes': 187651, 'error': ''}
```

⚠ 4xx and 5xx count as a failure: the site was reached, but one cannot work with it — a 429
from this address will not become a 200 on the next step. `ok` answers the question "can
this exit be used", not "did the bytes arrive".

⚠ The wait (`HTTP_PROXY_REACH_TIMEOUT`, 25 s) is larger than for checking one's own
IP: a foreign site through a free exit serves the main page even in fifteen seconds —
and is perfectly alive meanwhile.

⚠⚠ Check **in a batch at once**. A dead address holds the timeout whole, and
eight in a row — that is over three minutes a person stares at a motionless
page. `asyncio.gather` over the taken list; the choice — the first fit **in
delivery order**, not "who answered faster": the answer speed of a main page says nothing
about whether the address lives to the end of the work.

⚠ The scheme in `target` is mandatory. A venue's address is usually stored as
a person entered it — a bare domain; on such a line httpx falls with
`UnsupportedProtocol`, and the sweep rejects eight live addresses in a row, blaming
the proxy for it.

## 4.2 ⚠⚠ Where the address is from is a separate question, and a source label cannot be trusted

The anonymity check answers "with what address they see us", but not "where this
address is from". For work these are different questions: to a Ukrainian store an order from Ecuador
is visible at once, and no browser fingerprint will cover that.

A case from life. In the registry over two thousand addresses stood with the label `UA` —
it was put at entry, by the filter's country. In truth, of 154 checked Ukrainian
there turned out to be **none**:

    ID 23 · PH 13 · MX 13 · TR 10 · US 9 · TH 7 · SY 7 · CO 7

Orders to the Ukrainian store went out from Indonesia, the Philippines and Syria. There
was no code error in it — nobody simply asked.

```python
from http_.http_proxy import http_proxy_country

where = await http_proxy_country(['203.0.113.20', '203.0.113.21'])
# {'203.0.113.20': {'country': 'DE', 'isp': 'Example Hosting GmbH'},
#  '203.0.113.21':      {'country': 'US', 'isp': 'Example Cable Co'}}
```

⚠⚠ One must ask about the **visible** address (`seen_ip` from the check), not about
the connection string. Caught live: the proxy `198.51.100.21` is Ukrainian by
address but goes out through `203.0.113.22` — a Russian one. The store sees the second.

⚠ In a batch, a hundred at a time: one by one that is a hundred trips, and the free service
answers with refusals before the list ends. Between batches a pause — the limit is 15 requests
a minute.

⚠ Unrecognized addresses are simply absent from the answer. An empty string would have meant
"country unknown", and that is a different statement than "we did not ask" — and
you cannot overwrite yesterday's knowledge with it.

## 5. A refusal is a result, not an incident

Neither `http_proxy_check`, nor `http_proxy_anonymity`, nor `http_proxy_reach` throws
anything: they are run in a batch over the registry, and one dead line must not drop the rest. A refusal
comes with the same keys as success (`ok: False`, `error` in words) — so the
caller writes the outcome to the database with one code path.

⚠ Two services, not one: for the address we go to `HTTP_PROXY_CHECK_URL`, for
headers to `HTTP_PROXY_HEADERS_URL`. The first is asked on every walk,
the second — only during the anonymity check, and it is pricier.

## 6. Parsing the provider's line

Channels are bought in batches, and each has its format: `socks5://user:pass@host:1080`,
`host:1080:user:pass`, `host:1080`. All of this `http_proxy_parse` understands.

⚠ A password with `:` and `@` breaks the short record — it is ambiguous by construction.
Such channels are entered with a full record with a scheme.

⚠ Two forms of one address: `http_proxy_url` escapes the login and password (that is how
httpx and Playwright wait), `http_proxy_ws_url` — decodes (that is how `websockets` waits).
Confusing them means getting 407 in a socket with working HTTP.