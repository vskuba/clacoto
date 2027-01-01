"""
A "request → response" HTTP call card as a PNG image — for a ticket or a report.

Search: api request and response as a png card, show the api call in a jira ticket, http exchange screenshot
Documentation: http_shot

Born on the task "show in Jira that the API works": not everyone has a Postman
screenshot, and nobody reads raw JSON in a comment. The card is — method and
address, the authorization header (masked), the request body on the left, the code
and the response body on the right, a caption below. The render is headless Chromium
via Playwright, without a server.

## ⚠ Secrets

Keys from `HTTP_SHOT_MASK` (case-insensitive on both sides — in the data and in the
passed set, — at any depth) are replaced with `••••••`: passwords, tokens, secrets,
CVV. A card number by itself is **not** masked — for payment tests it is a public
test card, and it is shown on purpose; put no production numbers into the card. To
add keys — `--mask` or `keys=HTTP_SHOT_MASK | HTTP_SHOT_PII` (client PII: name,
phone, address, card). Whatever stayed unmasked — the `http_shot_leaks` check over
the raw values.

Long arrays and dictionaries in the response collapse by `--collapse KEY` into `[…]`
/ `{…}` — the screen matters more than completeness; the full answer is in the file,
not in the picture.

CLI (the bodies are JSON files; the response may be `{"status": 200, "body": {...}}`):

    python -m http_.http_shot --title 'Payout methods' --method POST \\
        --url https://api.example.com/v1/payout/methods \\
        --request req.json --response resp.json --note 'caption' \\
        --collapse apms --out shot.png

A browser redirect (the brand's return link and the like) — `http_shot_redirect_html`:
it has no body and no authorization, the card is a chain of addresses and the
parameters of the final link with highlighting.

Marks by JSON path (`$.fiat_data.amount`) and the spec file as a whole — see
`http_card` (`media_/http_/http_card.py`): it is the same card for reports, where frames on
concrete fields matter.
"""
import argparse
import html
import json
import urllib.parse

HTTP_SHOT_MASK = {'password', 'passwd', 'secret', 'token', 'access_token', 'refresh_token',
                  'api_key', 'apikey', 'authorization', 'cvv', 'cvc', 'checksum',
                  # signature and encryption keys from the callback loops: a signature is
                  # forged by value, it has no business in the frame
                  'x-api-key', 'api_token', 'encryption_key', 'signature'}
# the client's personal data — a separate preset: you cannot put a client's phone into a
# card for a developer, and the body may hold no secrets at all
HTTP_SHOT_PII = {'firstName', 'lastName', 'cardHolderName', 'email', 'phone', 'phoneNumber',
                 'address', 'street', 'city', 'zip', 'dateOfBirth', 'ip', 'ipAddress',
                 'userTokenId', 'cardNumber'}
HTTP_SHOT_WIDTH = 1548

_CSS = """
body{margin:0;background:#f3f4f6;font:14px -apple-system,Segoe UI,Roboto,sans-serif;color:#111827}
.wrap{padding:24px} h1{font-size:20px;margin:0 0 12px}
.bar{display:flex;gap:10px;align-items:center;background:#fff;border:1px solid #d1d5db;
 border-radius:8px;padding:10px 14px;margin-bottom:14px}
.m{background:#f59e0b;color:#fff;font-weight:700;border-radius:4px;padding:2px 8px}
.u{font-family:ui-monospace,Menlo,monospace}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.card{background:#fff;border:1px solid #d1d5db;border-radius:8px;overflow:hidden}
.h{background:#e5e7eb;padding:8px 12px;font-weight:600;display:flex;justify-content:space-between}
pre{margin:0;padding:12px;font:12.5px/1.45 ui-monospace,Menlo,monospace;white-space:pre-wrap;
 word-break:break-all;background:#0f172a;color:#e2e8f0}
.ok{color:#16a34a} .bad{color:#dc2626} .note{margin-top:12px;color:#4b5563}
"""


def http_shot_mask(data, keys: set = HTTP_SHOT_MASK, collapse: set | None = None):
    """Mask the secrets (password, token, CVV) in the request/response JSON before the screenshot; collapse `collapse`.

    Search: mask secrets in api json before the shot, hide password token cvv in the payload, which secrets stay in the card

    Key comparison is case-insensitive **on both sides**: the `keys` and `collapse`
    sets are normalized here, so `keys={'merchantId'}` works against `MerchantID` in
    the data too.
    """
    # we normalize the case exactly here: the caller passes `merchantId`, and in the data
    # the keys come in the backend's case — earlier only the data was compared
    keys = {str(k).lower() for k in keys}
    collapse = {str(k).lower() for k in collapse or ()}
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            if str(k).lower() in keys and v not in (None, ''):
                out[k] = '••••••'
            elif str(k).lower() in collapse:
                out[k] = '[…]' if isinstance(v, list) else '{…}' if isinstance(v, dict) else v
            else:
                out[k] = http_shot_mask(v, keys, collapse)
        return out
    if isinstance(data, list):
        return [http_shot_mask(v, keys, collapse) for v in data]
    return data


def http_shot_leaks(masked, needles) -> list:
    """Which of the raw `needles` values stayed visible in the masked JSON (insurance after `http_shot_mask`).

    Search: which raw values stayed visible, secret leak insurance after masking, did any token survive the mask

    An empty list — there is nothing left to hide; a non-empty one — the secret key set
    was picked wrong (the secret left under another name) and the picture is not let out.
    """
    dump = json.dumps(masked, ensure_ascii=False)
    return [n for n in needles if n and str(n) in dump]


def http_shot_html(title: str, method: str, url: str, request, status, response,
                   note: str = '', auth: str = 'Bearer') -> str:
    """HTML card of the "request and response of the API" for a screenshot; the bodies are already masked (`http_shot_mask`).

    Search: html card of request and response, api exchange markup for the screenshot, build the card html
    """
    dump = lambda o: html.escape(json.dumps(o, indent=2, ensure_ascii=False)) if o is not None else '—'
    cls = 'ok' if str(status).startswith('2') else 'bad'
    auth_line = f'Authorization: {html.escape(auth)} •••••••• · ' if auth else ''
    return (f'<!doctype html><html><head><meta charset=utf-8><style>{_CSS}</style></head><body>'
            f'<div class=wrap><h1>{html.escape(title)}</h1>'
            f'<div class=bar><span class=m>{html.escape(method)}</span><span class=u>{html.escape(url)}</span></div>'
            f'<div class=bar><span class=u>{auth_line}Content-Type: application/json</span></div>'
            f'<div class=cols><div class=card><div class=h>Request body</div><pre>{dump(request)}</pre></div>'
            f'<div class=card><div class=h>Response <span class={cls}>{html.escape(str(status))}</span></div>'
            f'<pre>{dump(response)}</pre></div></div>'
            f'<div class=note>{html.escape(note)}</div></div></body></html>')


def http_shot_redirect_html(title: str, url: str, highlight=(), hops=(), note: str = '',
                            keys: set = HTTP_SHOT_MASK) -> str:
    """
    HTML card of a browser redirect: the chain of hops and the final link, broken into parameters.

    Search: html card of a redirect chain, hops and final link broken apart, redirect picture for a ticket

    For what not the server but the browser sees — for example, the brand's return link
    after 3DS: such a hop has no body and no authorization header, and a "request →
    response" card would have drawn them invented (APP-2098). Here — addresses only: the
    previous hops as a line, the final link — the address without the query and a table
    of parameters, the rows from `highlight` are lit up.

    Args:
        title: the card's title.
        url: the redirect's final link with parameters.
        highlight: the parameter names to highlight (the thing the frame was made for).
        hops: the previous hops in order — `{'url', 'label'?, 'status'?}`; `status` is the
            code the browser left this address with (302 and the like).
        note: the caption below.
        keys: the parameter names whose values to mask (case-insensitive) — in all addresses.

    Returns:
        The HTML of the page for `http_shot_render`.
    """
    lower = {k.lower() for k in keys}
    marked = set(highlight)
    boxes = []
    for number, hop in enumerate(hops, 1):
        label = html.escape(hop.get('label') or f'Step {number}')
        boxes.append(f'<div class=bar style="display:block"><div class=lbl>{label}</div>'
                     f'<span class=u>{html.escape(_shot_url_masked(hop["url"], lower))}</span></div>'
                     f'<div class=arr>▼ {html.escape(str(hop.get("status") or ""))}</div>')
    parts = urllib.parse.urlsplit(url)
    rows = ''.join(
        f'<tr class="{"hit" if name in marked else ""}"><td>{html.escape(name)}</td>'
        f'<td>{html.escape("••••••" if name.lower() in lower else value)}</td></tr>'
        for name, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    base = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))
    css = _CSS + ('.lbl{color:#6b7280;font-size:13px;margin-bottom:6px} .arr{color:#6b7280;margin:-8px 0 6px 10px}'
                  ' table{border-collapse:collapse;width:100%;font:15px ui-monospace,Menlo,monospace}'
                  ' td{border-top:1px solid #e5e7eb;padding:7px 12px;word-break:break-all}'
                  ' td:first-child{width:220px;color:#374151} tr.hit td{background:#fef3c7;font-weight:700}'
                  ' tr.hit td:last-child{color:#b91c1c}')
    return (f'<!doctype html><html><head><meta charset=utf-8><style>{css}</style></head><body>'
            f'<div class=wrap><h1>{html.escape(title)}</h1>{"".join(boxes)}'
            f'<div class=bar><span class=m>GET</span><span class=u>{html.escape(base)}</span></div>'
            f'<div class=card><div class=h>Query parameters</div><table>{rows}</table></div>'
            f'<div class=note>{html.escape(note)}</div></div></body></html>')


def http_shot_render(page_html: str, out: str, width: int = HTTP_SHOT_WIDTH) -> str:
    """A screenshot of the request-and-response card into PNG for a ticket (Playwright); return the path.

    Search: screenshot the api card into png, playwright render of the card html, final picture for the ticket, render html containing svg to a png screenshot, render html markup to a png picture, take a png screenshot of html markup
    """
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': width, 'height': 800})
        page.set_content(page_html)
        page.screenshot(path=out, full_page=True)
        browser.close()
    return out


def _shot_url_masked(url: str, lower: set) -> str:
    """The address with masked parameter values from `lower` (the names are already lowercase).

    The mask is inserted as is: `urlencode` would have encoded `•` into `%E2%80%A2` even
    with `safe`.
    """
    parts = urllib.parse.urlsplit(url)
    query = '&'.join(f'{k}=••••••' if k.lower() in lower else urllib.parse.urlencode({k: v})
                     for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    return urllib.parse.urlunsplit(parts._replace(query=query))


def _load(path: str):
    if not path:
        return None, None
    with open(path) as fh:
        data = json.load(fh)
    if isinstance(data, dict) and set(data) == {'status', 'body'}:
        return data['status'], data['body']
    return None, data


def _cli(argv=None):
    ap = argparse.ArgumentParser(description='An "request → response" HTTP call card in PNG.')
    ap.add_argument('--title', required=True)
    ap.add_argument('--method', default='POST')
    ap.add_argument('--url', required=True)
    ap.add_argument('--request', default='', help='the request body JSON')
    ap.add_argument('--response', required=True, help='the response JSON or {"status":…, "body":…}')
    ap.add_argument('--status', default='', help='the response code, if the file has none')
    ap.add_argument('--note', default='')
    ap.add_argument('--auth', default='Bearer', help="the scheme in the Authorization line; '' — do not show")
    ap.add_argument('--mask', action='append', default=[], help='one more key to mask')
    ap.add_argument('--collapse', action='append', default=[], help='a key to collapse into […]/{…}')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)

    keys = HTTP_SHOT_MASK | set(a.mask)  # http_shot_mask fixes the case on both sides
    _, request = _load(a.request)
    status, response = _load(a.response)
    status = a.status or status or 200
    page_html = http_shot_html(a.title, a.method, a.url, http_shot_mask(request, keys),
                               status, http_shot_mask(response, keys, set(a.collapse)), a.note, a.auth)
    print(http_shot_render(page_html, a.out))


if __name__ == '__main__':
    _cli()
