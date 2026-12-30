"""Checks for auth_signed: sign-verify round trips, tamper and expiry verdicts, the FastAPI guard."""
import time

import pytest

from clacoto_tools.auth_.auth_signed import (AUTH_SIGNED_PARAMS, auth_signed_guard,
                                           auth_signed_sign, auth_signed_verify)

SECRET = 'deployment-secret'


def test_sign_appends_exp_and_sig_covering_the_query():
    """A signed url keeps its own parameters and gains exactly the two this module owns."""
    signed = auth_signed_sign('http://h/files/a.pdf?att=1', SECRET, ttl_seconds=60)

    assert 'att=1' in signed
    verdict = auth_signed_verify(signed, SECRET)
    assert verdict['status'] == 'ok'
    assert verdict['params'] == {'att': '1'}
    assert set(dict(p.split('=') for p in signed.split('?')[1].split('&'))) >= set(AUTH_SIGNED_PARAMS)


def test_round_trip_of_an_existing_signed_url_does_not_stack_params():
    """Signing twice replaces, never appends: a re-sign cannot double the parameters."""
    once = auth_signed_sign('http://h/f.txt', SECRET, ttl_seconds=60)
    twice = auth_signed_sign(once, SECRET, ttl_seconds=60)

    assert twice.count('exp=') == 1 and twice.count('sig=') == 1
    assert auth_signed_verify(twice, SECRET)['status'] == 'ok'


def test_tampering_any_part_says_invalid():
    """Changing path, a parameter or the signature itself — the digest disagrees everywhere."""
    signed = auth_signed_sign('http://h/files/a.pdf?att=1', SECRET, ttl_seconds=60)

    for poke in (lambda u: u.replace('att=1', 'att=2'),
                 lambda u: u.replace('/files/', '/etc/'),
                 lambda u: u[:-1] + ('0' if u[-1] != '0' else '1')):
        assert auth_signed_verify(poke(signed), SECRET)['status'] == 'invalid'


def test_foreign_secret_and_missing_params_say_so():
    """A link signed by another deployment and a link without params both fail closed."""
    signed = auth_signed_sign('http://h/f', SECRET, ttl_seconds=60)

    assert auth_signed_verify(signed, 'other-secret')['status'] == 'invalid'
    assert auth_signed_verify('http://h/f', SECRET)['status'] == 'missing'


def test_expiry_is_a_verdict_of_its_own():
    """One second past `exp` the answer is `expired`, not `invalid` — the client asks for a new link."""
    signed = auth_signed_sign('http://h/f', SECRET, ttl_seconds=60, now=1000.0)

    assert auth_signed_verify(signed, SECRET, now=1061.0)['status'] == 'expired'
    assert auth_signed_verify(signed, SECRET, now=1059.0)['status'] == 'ok'


def test_guard_passes_a_valid_link_and_maps_the_rest_to_http():
    """The request helper: ok through, 403 for forged or missing, 410 for old."""
    from fastapi import HTTPException

    class _Url:
        def __init__(self, raw):
            self._raw = raw

        def __str__(self):
            return self._raw

    class _Request:
        def __init__(self, raw):
            self.url = _Url(raw)

    signed = auth_signed_sign('http://h/files/a.pdf', SECRET, ttl_seconds=60)
    assert auth_signed_guard(_Request(signed), SECRET) == '/files/a.pdf'
    forged = signed[:-1] + ('0' if signed[-1] != '0' else '1')
    with pytest.raises(HTTPException) as forbidden:
        auth_signed_guard(_Request(forged), SECRET)
    with pytest.raises(HTTPException) as gone:
        auth_signed_guard(_Request('http://h/files/a.pdf'), SECRET)
    with pytest.raises(HTTPException) as old:
        auth_signed_guard(_Request(auth_signed_sign('http://h/f', SECRET, ttl_seconds=1, now=0)),
                          SECRET, now=time.time())

    assert (forbidden.value.status_code, gone.value.status_code, old.value.status_code) == (403, 403, 410)


def test_guard_keeps_paths_inside_the_root():
    """A signed `..` walk must not read outside: the root check answers 403, signature or not."""
    from fastapi import HTTPException
    root = '/srv/downloads'
    escape = auth_signed_sign('http://h/../../etc/passwd', SECRET, ttl_seconds=60)

    class _Url:
        def __str__(self):
            return escape

    class _Request:
        url = _Url()

    with pytest.raises(HTTPException) as refused:
        auth_signed_guard(_Request(), SECRET, root=root)

    assert refused.value.status_code == 403
