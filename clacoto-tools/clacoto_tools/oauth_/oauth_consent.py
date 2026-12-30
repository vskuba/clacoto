"""The consent screen: who is logged in, which client, which redirect host, which scopes.

Search: oauth consent page, authorization consent form csrf, allow client access scopes
Documentation: oauth

A minimal, overridable page. GET renders the form only for a logged-in user
(anonymous visits go to `login_url?next=<this URL>`); POST checks the CSRF token
hidden in the form, pops the pending authorization, and redirects to the client
with a code (approve) or `access_denied` (deny). Everything client-controlled is
HTML-escaped; the page is a plain form, so a product can restyle it by swapping
`oauth_consent_render` or serving its own page that POSTs to the same endpoint.
"""
from __future__ import annotations

import html
from urllib.parse import quote, urlencode, urlparse

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

from mcp.server.auth.provider import AuthorizeError


def oauth_consent_headers() -> dict[str, str]:
    """Anti-clickjacking / no-store headers for every consent response.

    Search: consent response security headers, no store frame ancestors
    """
    # same-origin, not no-referrer: a no-referrer form POST sends `Origin: null`,
    # which the consent Origin check would refuse in a real browser.
    return {'Content-Security-Policy': "frame-ancestors 'none'",
            'X-Frame-Options': 'DENY',
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'same-origin'}


def oauth_consent_render(pending: dict, client, user: dict, *, action: str,
                         csrf_token: str) -> str:
    """The consent page HTML for a pending authorization.

    Search: render oauth consent html, consent page client scopes redirect host

    Args:
        pending: the provider's pending record (`csrf_secret`, `params`).
        client: the `OAuthClientInformationFull` being authorized.
        user: the logged-in user dict, for display only.
        action: the POST URL for the form (the consent endpoint).
        csrf_token: the user-bound token from `provider.consent_token_for` — the
            pending record's raw secret is never rendered.
    """
    params = pending['params']
    client_name = html.escape(str(getattr(client, 'client_name', None) or client.client_id))
    redirect_host = html.escape(urlparse(params['redirect_uri']).hostname or params['redirect_uri'])
    scopes = params.get('scopes') or []
    scope_items = ''.join(f'<li>{html.escape(str(scope))}</li>' for scope in scopes) or '<li>(none)</li>'
    user_label = html.escape(str(user.get('id') or user.get('name') or user.get('email') or 'signed-in user'))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Allow access</title></head>
<body><main>
<h1>Allow {client_name} to access your account?</h1>
<p>Signed in as <strong>{user_label}</strong>. This will send the result to
<strong>{redirect_host}</strong>.</p>
<p>Requested permissions:</p><ul>{scope_items}</ul>
<form method="post" action="{html.escape(action, quote=True)}">
<input type="hidden" name="pending" value="{html.escape(pending['pending_id'], quote=True)}">
<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">
<button type="submit" name="decision" value="approve">Allow</button>
<button type="submit" name="decision" value="deny">Deny</button>
</form></main></body></html>"""


async def oauth_consent_get(provider, request: Request) -> HTMLResponse | RedirectResponse | JSONResponse:
    """GET the consent screen: anonymous -> login hand-off, logged-in -> the form.

    Search: oauth consent get, consent screen login hand-off
    """
    pending_id = request.query_params.get('pending', '')
    pending = await provider.load_pending(pending_id)
    if pending is None:
        return JSONResponse({'error': 'invalid_request', 'error_description': 'Authorization request expired'},
                            status_code=400, headers=oauth_consent_headers())
    user = await provider.resolve_user(request)
    if user is None:
        if provider.login_url:
            # Build `next` from the issuer, never from the request Host header.
            next_url = f'{provider.issuer_url}{provider.consent_path}?pending={quote(pending_id)}'
            return RedirectResponse(f'{provider.login_url}?{urlencode({"next": next_url})}', status_code=302,
                                    headers=oauth_consent_headers())
        return JSONResponse({'error': 'invalid_request', 'error_description': 'No user is signed in'},
                            status_code=401, headers=oauth_consent_headers())
    csrf_token = provider.consent_token_for(pending, user)
    if csrf_token is None:
        return JSONResponse({'error': 'invalid_request', 'error_description': 'User has no stable subject'},
                            status_code=401, headers=oauth_consent_headers())
    client = await provider.get_client(pending['client_id'])
    if client is None:
        return JSONResponse({'error': 'invalid_request', 'error_description': 'Unknown client'},
                            status_code=400, headers=oauth_consent_headers())
    # Form action from the issuer, never request.url: behind a TLS proxy the
    # request URL is http://, and the POST would leave the secure origin.
    return HTMLResponse(oauth_consent_render(
        pending, client, user,
        action=f'{provider.issuer_url}{provider.consent_path}',
        csrf_token=csrf_token), status_code=200, headers=oauth_consent_headers())


async def oauth_consent_post(provider, request: Request) -> RedirectResponse | JSONResponse:
    """POST the consent decision: CSRF check, then code (approve) or `access_denied` (deny).

    Search: oauth consent post approve deny csrf
    """
    form = await request.form()
    pending_id = str(form.get('pending') or '')
    if not await provider.load_pending(pending_id):
        return JSONResponse({'error': 'invalid_request', 'error_description': 'Authorization request expired'},
                            status_code=400, headers=oauth_consent_headers())
    user = await provider.resolve_user(request)
    if user is None:
        return JSONResponse({'error': 'invalid_request', 'error_description': 'No user is signed in'},
                            status_code=401, headers=oauth_consent_headers())
    origin = request.headers.get('origin')
    if origin and origin != _issuer_origin(provider):
        return JSONResponse({'error': 'invalid_request', 'error_description': 'Origin does not match the issuer'},
                            status_code=400, headers=oauth_consent_headers())
    try:
        return RedirectResponse(
            await provider.complete_authorization(pending_id, str(form.get('csrf_token') or ''),
                                                  user, str(form.get('decision') or 'deny')),
            status_code=302, headers=oauth_consent_headers())
    except AuthorizeError as err:
        return JSONResponse({'error': err.error, 'error_description': err.error_description},
                            status_code=400, headers=oauth_consent_headers())


def _issuer_origin(provider) -> str:
    """The issuer's `scheme://host[:port]` — the only Origin a consent POST may carry."""
    parsed = urlparse(provider.issuer_url)
    return f'{parsed.scheme}://{parsed.netloc}'

