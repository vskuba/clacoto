# HTTP no-redirect opener — a 302 comes back, headers stay home

> A private `urllib` opener that returns a 3xx response instead of following it, so a
> request's `Authorization` never rides to another origin and the process-wide opener is
> never changed.

Search: urllib opener no redirect, http request without following redirects, keep authorization on redirect, private opener stops at 302

## 1. Purpose

`http_no_redirect_opener` builds a fresh `urllib` opener whose `redirect_request`
returns `None`. A redirect is an answer, not a hop: the caller gets the 3xx itself
(an `HTTPError`, as usual for a non-2xx status) and decides what `Location` means.

## 2. How to run

There is no CLI; the function is a library call.

```python
from clacoto_tools.http_.http_no_redirect import http_no_redirect_opener

with http_no_redirect_opener().open(request, timeout=10) as resp:
    body = resp.read()
```

Every call builds a new opener, and nothing here calls `urllib.request.install_opener`,
so importing the module does not change redirects anywhere else in the process — only
calls that use the opener stop at the 3xx.

## 3. How it works

The opener carries one handler, `_NoRedirectHandler`, whose `redirect_request` returns
`None`; `urllib` then hands the 3xx response back instead of opening the next URL with
the same headers. The `mcp_client` and `mcp_publish` modules use it through a private
`_open` seam, so their tests patch one place and real callers get the same behaviour.

## 4. Known problems

- The opener is not installed globally: code using plain `urllib.request.urlopen`
  still follows redirects. That is deliberate — a header belongs to the endpoint that
  was asked, not to whatever it points at.
- Only 3xx handling changes; other handlers (proxies, cookies) come from the default
  `urllib.request.build_opener` set.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f32fed03
http_no_redirect ff4d2fb0  unverified
-->
