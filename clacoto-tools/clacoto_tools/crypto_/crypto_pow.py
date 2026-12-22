"""Proof-of-work over a string: find a nonce for a count of leading zero bits.

Search: proof of work over a string, find a nonce for leading zero bits, sha256 did challenge nonce, hashcash difficulty check
Documentation: crypto_primitives

The canonical rule of DID-service challenges: "sha256(seed + nonce) has at
least N leading zero bits". Counting goes over the hash's big-endian bits,
concatenation goes as strings "as in the rule", not as seed bytes.
"""

from __future__ import annotations

import hashlib


def crypto_pow_solve(seed: str, bits: int, *, max_tries: int = 1 << 22) -> str:
    """Find a nonce: sha256(seed + nonce) yields >= bits leading zero bits.

    Search: solve a proof of work, find a nonce with leading zero bits, sha256 hashcash nonce search

    ⚠ seed and nonce are glued as strings (seed as given, nonce as str(i));
    sha256(bytes(seed)+bytes(nonce)) with a hex-decoded seed would answer differently.
    ⚠ expectation is ~2**bits tries: at bits=18 that is ~260k sha256, fractions of a
    second; at bits>24 put a timeout in the caller.
    """
    for i in range(max_tries):
        nonce = str(i)
        if crypto_pow_leading_zero_bits(seed + nonce) >= bits:
            return nonce
    raise RuntimeError(f"nonce not found in {max_tries} tries — is bits={bits} too high?")


def crypto_pow_leading_zero_bits(payload: str) -> int:
    """How many leading zero bits sha256(payload) has — for checking a nonce.

    Search: count leading zero bits of a sha256 hash, proof of work difficulty of a payload, how hard a nonce hashes
    """
    digest = hashlib.sha256(payload.encode()).digest()
    value = int.from_bytes(digest, "big")
    return 256 - value.bit_length() if value else 256


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description="proof-of-work: seed+nonce -> leading zeros")
    p.add_argument("seed")
    p.add_argument("--bits", type=int, default=18)
    p.add_argument("--check", help="nonce to check instead of solving")
    a = p.parse_args()
    if a.check:
        print(crypto_pow_leading_zero_bits(a.seed + a.check))
    else:
        n = crypto_pow_solve(a.seed, a.bits)
        print(n, crypto_pow_leading_zero_bits(a.seed + n))
