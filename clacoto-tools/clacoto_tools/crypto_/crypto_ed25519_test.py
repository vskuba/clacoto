"""Tests for `crypto_ed25519`: keys and signatures as raw bytes — offline, against RFC 8032 vectors.

Everything is computed locally, no network. The yardstick is the RFC 8032 vectors
(§7.1), not "as the code itself counted": the signature and the public key are
compared byte for byte with the reference. The CLI runs as a subprocess on this
tree, and base58/base64url there are checked against independent reference
encodings from the end of the file.
"""
import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.crypto_.crypto_ed25519 import crypto_ed25519_pair, crypto_ed25519_sign, crypto_ed25519_verify

REPO = Path(__file__).resolve().parents[2]

# RFC 8032 §7.1, vectors 1 and 2: seed -> pub -> signature, taken from the standard.
RFC_SEED_1 = bytes.fromhex('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60')
RFC_PUB_1 = bytes.fromhex('d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a')
RFC_SIG_1 = bytes.fromhex(
    'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e'
    '39701cf9b46bd25bf5f0595bbe24655141438e7a100b')
RFC_SEED_2 = bytes.fromhex('4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb')
RFC_PUB_2 = bytes.fromhex('3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c')
RFC_MSG_2 = b'r'
RFC_SIG_2 = bytes.fromhex(
    '92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f'
    '3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00')


# ————— key pair —————

def test_pair_with_seed_matches_rfc8032():
    """An RFC seed -> exactly the private and public bytes the standard names."""
    priv, pub = crypto_ed25519_pair(RFC_SEED_1)
    assert priv == RFC_SEED_1 and pub == RFC_PUB_1
    priv, pub = crypto_ed25519_pair(RFC_SEED_2)
    assert priv == RFC_SEED_2 and pub == RFC_PUB_2


def test_pair_random_differs_and_roundtrips():
    """seed=None — a random 32+32-byte pair; two in a row differ, each signature fits its own key."""
    priv_a, pub_a = crypto_ed25519_pair()
    priv_b, pub_b = crypto_ed25519_pair()
    assert len(priv_a) == 32 and len(pub_a) == 32
    assert (priv_a, pub_a) != (priv_b, pub_b)
    assert crypto_ed25519_verify(pub_a, 'm', crypto_ed25519_sign(priv_a, 'm'))
    assert not crypto_ed25519_verify(pub_b, 'm', crypto_ed25519_sign(priv_a, 'm'))


def test_pair_rejects_seed_of_wrong_length():
    """Seed — exactly 32 bytes; 31 and 0 — ValueError with 32 in the text."""
    for bad in (b'', b'x' * 31, b'x' * 33):
        with pytest.raises(ValueError) as err:
            crypto_ed25519_pair(bad)
        assert '32' in str(err.value), bad


# ————— signing —————

def test_sign_matches_rfc8032():
    """The signature is byte-for-byte as in RFC 8032; an empty message is a vector too."""
    assert crypto_ed25519_sign(RFC_SEED_1, b'') == RFC_SIG_1
    assert crypto_ed25519_sign(RFC_SEED_2, RFC_MSG_2) == RFC_SIG_2


def test_sign_encodes_str_message_as_utf8():
    """A string and its utf-8 bytes sign identically — no newlines and no strip."""
    assert crypto_ed25519_sign(RFC_SEED_2, 'r') == crypto_ed25519_sign(RFC_SEED_2, b'r')
    assert crypto_ed25519_sign(RFC_SEED_2, 'hello') == crypto_ed25519_sign(
        RFC_SEED_2, 'hello'.encode())


def test_sign_accepts_key_object_like_raw_bytes():
    """The cryptographic key object and its 32 bytes give the same signature."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.from_private_bytes(RFC_SEED_2)
    assert crypto_ed25519_sign(key, RFC_MSG_2) == RFC_SIG_2


def test_sign_rejects_key_of_wrong_length():
    """A key of not 32 bytes — ValueError from the loader, not a signature made of garbage."""
    with pytest.raises(ValueError):
        crypto_ed25519_sign(b'x' * 31, 'm')


# ————— verification —————

def test_verify_accepts_rfc8032_vectors():
    """Reference signatures verify with reference keys — both as bytes and as a message string."""
    assert crypto_ed25519_verify(RFC_PUB_1, b'', RFC_SIG_1) is True
    assert crypto_ed25519_verify(RFC_PUB_2, 'r', RFC_SIG_2) is True


def test_verify_rejects_tampered_message_signature_and_key():
    """Message, signature or key tampered with — False, not an exception."""
    sig = crypto_ed25519_sign(RFC_SEED_2, 'r')
    assert crypto_ed25519_verify(RFC_PUB_2, 'R', sig) is False
    assert crypto_ed25519_verify(RFC_PUB_2, 'r', bytes(sig)[:-1] + bytes([sig[-1] ^ 1])) is False
    assert crypto_ed25519_verify(RFC_PUB_1, 'r', sig) is False


def test_verify_returns_false_on_garbage_instead_of_raising():
    """Garbage instead of the key/signature — False; no exception escapes."""
    assert crypto_ed25519_verify(b'short', 'm', b'x' * 64) is False
    assert crypto_ed25519_verify(RFC_PUB_2, 'm', b'x' * 64) is False
    assert crypto_ed25519_verify(RFC_PUB_2, 'm', b'to-short') is False


def test_verify_accepts_public_key_object():
    """The isinstance branch: a public key as an object verifies too."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    pub_key = Ed25519PublicKey.from_public_bytes(RFC_PUB_2)
    assert crypto_ed25519_verify(pub_key, 'r', RFC_SIG_2) is True


# ————— CLI —————

def test_cli_pair_is_deterministic_and_encodings_agree():
    """One --seed-text — one key; hex/base64url/base58 print the same bytes differently."""
    one = _cli('pair', '--seed-text', 'my-phrase')
    two = _cli('pair', '--seed-text', 'my-phrase')
    assert one.stdout == two.stdout, 'the key from the seed is not deterministic'
    raw = {enc: _cli('pair', '--seed-text', 'my-phrase', '--encoding', enc).stdout
           for enc in ('hex', 'base64url', 'base58')}
    priv_hex, pub_hex = _pair_lines(raw['hex'])
    b64_priv, b64_pub = _pair_lines(raw['base64url'])
    assert _b64url_decode(b64_priv) == bytes.fromhex(priv_hex)
    assert _b64url_decode(b64_pub) == bytes.fromhex(pub_hex)
    b58_priv, b58_pub = _pair_lines(raw['base58'])
    assert _b58_decode(b58_priv) == bytes.fromhex(priv_hex)
    assert _b58_decode(b58_pub) == bytes.fromhex(pub_hex)


def test_cli_sign_prints_rfc8032_signature_in_hex():
    """CLI sign on an RFC key prints exactly the reference signature (hex, no 0x)."""
    proc = _cli('sign', RFC_SEED_2.hex(), 'r')
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == RFC_SIG_2.hex()


def test_cli_verify_roundtrip_and_mismatch_exit_codes():
    """A private pair->sign->verify chain: 0 and "signature is valid"; a foreign message — exit code 1."""
    priv, pub = _pair_lines(_cli('pair', '--seed-text', 'cli-check').stdout)
    sig = _cli('sign', priv, 'exact challenge').stdout.strip()
    ok = _cli('verify', pub, 'exact challenge', sig)
    assert ok.returncode == 0 and 'signature is valid' in ok.stdout
    bad = _cli('verify', pub, 'exact Challenge', sig)
    assert bad.returncode == 1 and 'SIGNATURE MISMATCH' in bad.stdout


def test_cli_verify_base58_with_leading_zero_pub():
    """A leading zero of the public key — exactly one '1' in base58; parsed crookedly — exit code 1.

    The key is picked in advance: pub = 00542b…, i.e. base58 starts with a single '1'.
    An "empty -> 1" safety net would add a second zero on input — the signature would
    stop verifying and the CLI would return exit code 1.
    """
    pub = _b58_encode(bytes.fromhex('00542b15edd87af4aa4f06d47150601ba6e428a96218386e47'
                                    'd05b6b7068b9f3'))
    sig = _b58_encode(bytes.fromhex('ee51e17c85c788ebd42f60f9c9f31804238cc8a8b7a8c3e867b1d0a2'
                                    '4942aa58fc7304f169f499df7832959163982e415828d983559c708b'
                                    'ae05d1985dcf8306'))
    assert pub.startswith('1') and not pub.startswith('11')
    proc = _cli('--encoding', 'base58', 'verify', pub, 'challenge', sig)
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_cli_missing_args_says_which_command():
    """Sign without a signature — a legible error about the command, not an IndexError traceback."""
    proc = _cli('sign', RFC_SEED_1.hex())
    assert proc.returncode != 0
    assert 'too few arguments' in proc.stderr and 'sign' in proc.stderr


def test_cli_unparsable_key_names_the_encoding():
    """A key that parses in no encoding names the encoding from the flag."""
    proc = _cli('--encoding', 'base58', 'sign', '0O0l', 'msg')
    assert proc.returncode != 0
    assert 'could not parse as base58' in proc.stderr


# ————— stand-ins and references —————


def _cli(*args) -> subprocess.CompletedProcess:
    """The module's CLI as a subprocess on this same tree — no network, no external files."""
    return subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.crypto_.crypto_ed25519', *args],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)


def _pair_lines(out: str) -> tuple[str, str]:
    """The pair print's `priv …`/`pub  …` lines -> (key, key) in the chosen encoding."""
    priv, pub = out.strip().splitlines()
    return priv.split()[1], pub.split()[1]


def _b64url_decode(text: str) -> bytes:
    """base64url without "=" — reference decoding with the padding glued back."""
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def _b58_encode(raw: bytes) -> str:
    """base58 in the Bitcoin alphabet — independent of the CLI, including a "1" per leading zero."""
    alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    number = int.from_bytes(raw, 'big')
    out = ''
    while number:
        number, rest = divmod(number, 58)
        out = alphabet[rest] + out
    return '1' * (len(raw) - len(raw.lstrip(b'\0'))) + out


def _b58_decode(text: str) -> bytes:
    """The reverse reference operation: leading "1"s are the bytes' leading zeros."""
    alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    number = 0
    for ch in text:
        number = number * 58 + alphabet.index(ch)
    body = number.to_bytes((number.bit_length() + 7) // 8, 'big')
    return b'\0' * (len(text) - len(text.lstrip('1'))) + body
