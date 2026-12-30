"""An opener that does not follow redirects — a redirect is an answer, not a hop.

Search: urllib opener no redirect, http request without following redirects, keep headers on redirect
Documentation: http_no_redirect

`urllib` follows a 302 by default and copies the request headers — including a
caller's `Authorization` — to the next origin. When the headers belong to the
endpoint that was asked, that leak is silent. `http_no_redirect_opener` returns
a private opener whose `redirect_request` returns `None`, so the 302 itself
comes back as the response (an `HTTPError`, as usual for a non-2xx status)
and the caller decides what the `Location` means.

The opener is private: nothing here touches `urllib.request.install_opener`,
so importing this module does not change redirects anywhere else in the
process — only the calls that use the opener.
"""

from __future__ import annotations

import urllib.request


def http_no_redirect_opener() -> urllib.request.OpenerDirector:
    """A fresh opener that returns 3xx responses instead of following them.

    Search: build an opener that stops at redirects, urllib no-follow opener

    Returns:
        A new `OpenerDirector` each call, so one module's opener is never
        shared (or dropped) by another's.
    """
    return urllib.request.build_opener(_NoRedirectHandler())


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """`redirect_request` returning None makes the handler hand the 3xx back."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
