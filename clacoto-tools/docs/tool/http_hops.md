# Redirect chains in batches: the build's canonical seam is visible as a matrix

> "Where a domain actually leads" by hand — `curl -IL` for every URL, and
> each batch is assembled anew. Here the walk is without `follow_redirects`, hop by
> hop, and the batch in parallel — the canonical behavior is visible in a summary.

## 1. One chain

```python
from http_.http_hops import http_hops_trace

r = http_hops_trace('https://www.example.com/')
r['hops']     # [{'url': 'https://www…/', 'code': 301, 'location': 'https://…/'}]
r['final']; r['cross']   # 'to_apex'/'to_www'/'same', 'domain'/'scheme'/''
```

## 2. As a matrix

```python
from http_.http_hops import http_hops_matrix

r = http_hops_matrix(['https://a.test/', 'http://b.test/'])
r['summary']  # {'to_apex': n, 'to_www': n, 'same_form': n, 'cross_domain': n, 'dead': n}
```

```bash
PYTHONPATH=. python3 -m clacoto_tools.http_.http_hops https://www.example.com/ --method HEAD
```

⚠ Many give HEAD a 405 where GET is alive: with an empty chain look at
`method='GET'`. ⚠ 200 without a redirect on http is not "works as is" but
the absence of HSTS; make the canonical verdict from an http+https pair.