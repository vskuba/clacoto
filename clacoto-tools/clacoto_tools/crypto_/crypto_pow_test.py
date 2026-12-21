"""Tests for `crypto_pow`: counting sha256 leading zero bits and solving a nonce — offline.

sha256 is computed locally, no network. Numbers are held by independent methods,
not "as the module counted": hardcoded measurements for specific strings and a
digest parsed into a bit string. Solving is checked against reference nonces (a
deterministic brute force) and a hash recomputed in the test.
"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.crypto_.crypto_pow as pow_mod
from clacoto_tools.crypto_.crypto_pow import crypto_pow_leading_zero_bits, crypto_pow_solve

REPO = Path(__file__).resolve().parents[2]


# ————— bit counting —————

def test_leading_zero_bits_pinned_payloads():
    """A measurement fixed beforehand for specific strings: 0, 1, 2 leading zeros — counted outside the test."""
    assert crypto_pow_leading_zero_bits('a') == 0
    assert crypto_pow_leading_zero_bits('ab') == 0
    assert crypto_pow_leading_zero_bits('DidIssuance1nonce') == 1
    assert crypto_pow_leading_zero_bits('hello') == 2


def test_leading_zero_bits_counts_bits_not_whole_bytes():
    """Digest `00c7…` (of payload `lead-439`) — exactly 8 bits, not 8-plus something."""
    assert crypto_pow_leading_zero_bits('lead-439') == 8


def test_leading_zero_bits_matches_bitstring_recount():
    """The count matches parsing sha256 directly into a 256-bit string over a pile of payloads."""
    for payload in ('', 'x', 'seed123', 'seed0', 'seed' * 10, 'Hello'):
        bits = '{:0256b}'.format(int.from_bytes(
            hashlib.sha256(payload.encode()).digest(), 'big'))
        assert crypto_pow_leading_zero_bits(payload) == len(bits) - len(bits.lstrip('0')), payload


def test_leading_zero_bits_all_zero_digest_counts_256(monkeypatch):
    """The "all-zero digest" branch: 256, not 0 — otherwise a challenge would always pass."""
    class _ZeroSha:
        @staticmethod
        def sha256(_data):
            return type('_D', (), {'digest': lambda self: b'\0' * 32})()

    monkeypatch.setattr(pow_mod, 'hashlib', _ZeroSha)
    assert crypto_pow_leading_zero_bits('anything') == 256


# ————— solving the nonce —————

def test_solve_matches_pinned_nonces():
    """The brute force is deterministic: for seed `x` the reference nonces are known beforehand."""
    assert crypto_pow_solve('x', 1) == '4'
    assert crypto_pow_solve('x', 10) == '1363'


def test_solve_with_zero_bits_returns_first_nonce():
    """bits=0 — the very first try satisfies the threshold — nonce `0`."""
    assert crypto_pow_solve('any seed', 0) == '0'


def test_solve_nonce_satisfies_independent_recount():
    """The solved nonce holds the threshold under a hash recomputed in the test, not by the same code."""
    for seed, bits in (('did:example:123', 9), ('qwe', 11)):
        nonce = crypto_pow_solve(seed, bits)
        digest = hashlib.sha256((seed + nonce).encode()).digest()
        value = int.from_bytes(digest, 'big')
        assert (256 - value.bit_length()) >= bits, (seed, bits, nonce)


def test_solve_concatenates_strings_not_bytes():
    """The challenge rule: sha256(seed + str(nonce)); a hex-decoded seed would give a different hash."""
    seed = '1234'
    nonce = crypto_pow_solve(seed, 8)
    wrong = hashlib.sha256(bytes.fromhex(seed) + nonce.encode()).digest()
    right = hashlib.sha256((seed + nonce).encode()).digest()
    assert crypto_pow_leading_zero_bits(seed + nonce) >= 8
    # had the glue been byte-wise, it would be `wrong`, not `right`, holding the threshold:
    assert (256 - int.from_bytes(right, 'big').bit_length()) >= 8


def test_solve_raises_when_tries_exhausted():
    """A threshold knowingly unreachable within the limit — RuntimeError with the try count in the text."""
    with pytest.raises(RuntimeError) as err:
        crypto_pow_solve('seed', 64, max_tries=100)
    assert '100' in str(err.value)


# ————— CLI —————

def test_cli_solve_then_check_agree():
    """CLI: solving prints the reference nonce and bits >= the threshold; --check the same number."""
    main = _cli('x', '--bits', '10')
    nonce, bits = main.stdout.split()
    assert main.returncode == 0 and nonce == '1363' and int(bits) >= 10
    check = _cli('x', '--check', nonce)
    assert check.returncode == 0 and check.stdout.strip() == bits


# ————— stand-ins —————


def _cli(*args) -> subprocess.CompletedProcess:
    """The module's CLI as a subprocess on this same tree — no network, no external files."""
    return subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.crypto_.crypto_pow', *args],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
