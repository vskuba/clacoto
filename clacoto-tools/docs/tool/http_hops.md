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
one-hop chain.

## 3. One chain

```python
from clacoto_tools.http_.http_hops import http_hops_trace

r = http_hops_trace('https://www.example.com/')
r['hops']     # [{'url': 'https://www.example.com/', 'code': 301, 'location': 'https://example.com/'}]
r['final']    # the last URL
r['cross']    # 'domain', 'scheme', or ''
```

`http_hops_trace` returns the chain, the final URL, and whether the domain or scheme changed.

## 4. As a matrix

```python
from clacoto_tools.http_.http_hops import http_hops_matrix

r = http_hops_matrix(['https://a.example/', 'http://b.example/'])
r['summary']  # {'to_apex': n, 'to_www': n, 'same_form': n, 'cross_domain': n, 'dead': n}
```

The matrix runs the traces concurrently and counts each outcome. `dead` means the request failed
or returned an error after the allowed hops.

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

- Many servers give HEAD a 405 where GET is alive. With an empty chain, try `method='GET'`.
- A 200 on http without a redirect is not "works as is"; it may mean HSTS is absent.
- The summary counts outcomes; a single dead URL needs its own trace to see the failing hop.
- The scheme is part of the input. A bare domain is not a URL.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7171b195
http_hops     d0f8b486  unverified
-->
