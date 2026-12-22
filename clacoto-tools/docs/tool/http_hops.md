# Redirect chains in batches: the build's canonical seam is visible as a matrix — trace each hop and summarize canonical outcomes

> Trace a redirect chain hop by hop without following redirects, and summarize many URLs as a matrix of canonical outcomes.

Search: redirect chain hop by hop, where a domain leads, canonical host www or apex, http to https redirect check, batch url redirect matrix

## 1. What it is for

Checking where a domain actually leads by hand means `curl -IL` for every URL and assembling each
batch anew. `http_hops` walks without `follow_redirects`, hop by hop, and runs a batch in
parallel. The canonical behaviour is visible in a summary: to apex, to www, same form, cross
domain, or dead.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_hops https://www.example.com/ --method HEAD
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_hops https://example.com/ http://example.com/ --method GET
```

`--method` sets the request method. The default is GET. A response that does not redirect is a
one-hop chain. The CLI is the trace over each URL, printed as `url [code] -> …`, plus the
`summary:` line; it exits 1 when no URL answered. The hop ceiling and the twelve seconds per hop
are not exposed here — for those, call the functions.

## 3. One chain

```python
from clacoto_tools.http_.http_hops import http_hops_trace

r = http_hops_trace('https://www.example.com/')
r['hops']     # [{'url': 'https://www.example.com/', 'code': 301, 'location': 'https://example.com/'},
              #  {'url': 'https://example.com/', 'code': 200, 'location': ''}]
r['final']    # the last URL — the last entry of `hops`
r['code']     # its status
r['cross']    # 'domain', 'scheme', or ''
```

Every address that was requested becomes its own hop entry, so the final URL is in `hops` too. A
relative `location` is joined against the address it came from, so the chain stays absolute.
`http_hops_trace` makes at most seven requests (six allowed transitions, `max_hops`); a chain that
keeps redirecting past that stops with `error: 'more than 6 hops'`, and the last redirect's code
stands in `code`. A failure to connect or an unsupported scheme comes back as an empty chain whose
`error` is the exception's class name and nothing more — the reason has to be looked up
separately, and `hops` is empty only when the very first request failed.
`ok` is a bool: it is true when the walk finished without an `error`, false on a loop past the
ceiling or a failed request.

## 4. As a matrix

```python
from clacoto_tools.http_.http_hops import http_hops_matrix

r = http_hops_matrix(['https://a.example/', 'http://b.example/'])
r['summary']  # {'to_apex': n, 'to_www': n, 'same_form': n, 'cross_domain': n, 'dead': n}
```

The matrix runs the traces concurrently (twelve workers) and counts each outcome. `dead` means the
trace failed or the last answer was 400 or worse — a chain that ran into the hop ceiling lands here
too, because its trace came back with an error. A row that crosses to another domain is counted
both in `cross_domain` and in its form bucket, so the buckets are not a partition of the rows.

## 5. Worked example

Compare the http and https forms of one host:

```python
from clacoto_tools.http_.http_hops import http_hops_matrix

result = http_hops_matrix(['http://example.com/', 'https://example.com/'], method='GET')
print(result['summary'])
```

If both forms end on the same canonical URL, the host is consistent. If http returns 200 without
a redirect, HSTS may still be absent; make the canonical verdict from an http and https pair, not
from one form.

## 6. Pitfalls

- Many servers give HEAD a 405 where GET is alive. The chain is not empty then — it is one hop with
  `code: 405`, which is the signal to rerun with `method='GET'`.
- A 200 on http without a redirect is not "works as is"; it may mean HSTS is absent.
- The summary counts outcomes; a single dead URL needs its own trace to see the failing hop.
- The scheme is part of the input. A bare domain is not a URL: the answer is an empty chain with
  `error: 'UnsupportedProtocol'`, not a guess at `https://`.
- A redirect that carries no `Location` ends the walk where it stands: the chain is one hop, the
  code is 3xx, `error` is empty — so the row is not `dead` in the summary although the final
  address is a redirect, not a page. A chain that ran out of hops, by contrast, is `dead`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3fc7f284
http_hops     d0f8b486
-->
