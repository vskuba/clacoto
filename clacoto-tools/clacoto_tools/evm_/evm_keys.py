"""secp256k1 key and signature without eth libraries: address, digest signing, recovery.

Search: secp256k1 keys without eth libraries, wallet address and digest signing in pure python, eip 55 address from a private key
Documentation: evm_signing

Project wallets sometimes live in a venv with no crypto stack at all, and an
EIP-712 digest for a foreign escrow API is needed today. Hence pure secp256k1:
point arithmetic on cryptography, keccak on pycryptodome, RFC6979 signing and
key recovery from a signature — all with a self-check on every call.

Rakes this code has already stepped on:

- point doubling: the slope is `3·x²`, not `3x` — a wrong term gives a point off
  the curve and "Point is not on the curve" at key validation;
- recovery: `u1 = −z·r⁻¹`; without the minus the recovered key matches with
  probability ½ and the signature passes for the wrong key;
- the public key is derived from the private one by multiplying with G, not taken
  from the tutor source's memory;
- the signature is normalized to low-s (Ethereum contracts), v = recovery + 27.
"""

EVM_KEYS_P = 2**256 - 2**32 - 977          # curve field p
EVM_KEYS_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141  # order n
EVM_KEYS_G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
              0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def evm_keys_address(priv) -> str:
    """The wallet's EIP-55 address from a private key — no web3, no eth_account.

    Search: wallet address from private key, eip 55 checksum address without web3, what address is this key

    Args:
        priv: the private key: int or a hex string with 0x.
    """
    return _evm_keys_eip55(_mul(int(priv, 16) if isinstance(priv, str) else priv, EVM_KEYS_G))


def evm_keys_sign(priv, digest) -> dict:
    """Sign a digest with secp256k1 — a signature with a key check and recovery.

    Search: sign a digest with secp256k1, signature with recovery id from a key, sign without eth account

    Args:
        priv: the private key, int or a hex string.
        digest: bytes or a hex string — signed as is, with no re-hash.

    Returns:
        {'r','s','v','signer','recovered'}: v is already 27/28, signer is the
        signer's address (EIP-55), recovered is the one recovered from the signature.

    ⚠ If the addresses disagree — ValueError with both: signing with a wrong digest
    being quieter here does not mean right; the self-check is mandatory.
    """
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import (
        decode_dss_signature, Prehashed)
    from cryptography.hazmat.primitives import hashes
    if isinstance(digest, str):
        digest = bytes.fromhex(digest.removeprefix('0x'))
    priv = int(priv, 16) if isinstance(priv, str) else priv
    key = _evm_keys_priv_ec(priv)
    der = key.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))
    r, s = decode_dss_signature(der)
    if s > EVM_KEYS_N // 2:                       # low-s, as Ethereum requires
        s = EVM_KEYS_N - s
    z = int.from_bytes(digest, 'big')
    pub = _mul(priv, EVM_KEYS_G)
    rec = next((g for g in range(4) if _recover(z, s, r, g) == pub), None)
    if rec is None:
        raise ValueError(f'the signature does not recover the key: signer={_evm_keys_eip55(pub)}')
    return {'r': hex(r), 's': hex(s), 'v': 27 + rec,
            'signer': _evm_keys_eip55(pub), 'recovered': _evm_keys_eip55(_recover(z, s, r, rec))}


# ─── private ────────────────────────────────────────────────────────────────

def _k(data: bytes) -> bytes:
    from Crypto.Hash import keccak
    h = keccak.new(digest_bits=256)
    h.update(data)
    return h.digest()


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2:
        return None if (y1 + y2) % EVM_KEYS_P == 0 else _double(p1)
    lam = (y2 - y1) * pow((x2 - x1) % EVM_KEYS_P, EVM_KEYS_P - 2, EVM_KEYS_P) % EVM_KEYS_P
    x = (lam * lam - x1 - x2) % EVM_KEYS_P
    return (x, (lam * (x1 - x) - y1) % EVM_KEYS_P)


def _double(p):
    x, y = p
    lam = (3 * x * x % EVM_KEYS_P) * pow(2 * y, EVM_KEYS_P - 2, EVM_KEYS_P) % EVM_KEYS_P
    x3 = (lam * lam - 2 * x) % EVM_KEYS_P
    return (x3, (lam * (x - x3) - y) % EVM_KEYS_P)


def _mul(k: int, p):
    """Point multiplication by double-and-add; the point at infinity is None."""
    r = None
    for bit in bin(k)[2:]:
        if r is not None:
            r = _double(r)
        if bit == '1':
            r = p if r is None else _add(r, p)
    return r


def _y_of_x(x: int, parity: bool) -> int:
    y = pow((x**3 + 7) % EVM_KEYS_P, (EVM_KEYS_P + 1) // 4, EVM_KEYS_P)
    return y if (y % 2 == 1) == parity else (EVM_KEYS_P - y) % EVM_KEYS_P


def _recover(z: int, s: int, r: int, rec: int):
    """Q = r⁻¹(s·R − z·G): without the minus on z the key would "match" twice as often.

    rec in 0..3: bit 0 is the parity of R's y, bit 1 is x = r + n (rare).
    Four candidates are tried, not two, otherwise the signature "does not recover"
    on digests with true rec=0 and odd y.
    """
    ri = pow(r, EVM_KEYS_N - 2, EVM_KEYS_N)
    x = (r + (EVM_KEYS_N if rec & 2 else 0)) % EVM_KEYS_P
    return _add(_mul((-z * ri) % EVM_KEYS_N, EVM_KEYS_G),
                _mul((s * ri) % EVM_KEYS_N, (x, _y_of_x(x, bool(rec & 1)))))


def _evm_keys_priv_ec(priv: int):
    from cryptography.hazmat.primitives.asymmetric.ec import (
        EllipticCurvePrivateNumbers, EllipticCurvePublicNumbers, SECP256K1)
    px, py = _mul(priv, EVM_KEYS_G)
    return EllipticCurvePrivateNumbers(
        priv, EllipticCurvePublicNumbers(px, py, SECP256K1())).private_key()


def _evm_keys_eip55(pub) -> str:
    body = (_k(pub[0].to_bytes(32, 'big') + pub[1].to_bytes(32, 'big'))[-20:]).hex()
    mix = _k(body.encode()).hex()
    return '0x' + ''.join(c.upper() if int(mix[i], 16) >= 8 else c for i, c in enumerate(body))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='address from key and digest signature'
                                              "' with self-check: evm_keys address|sign")
    ap.add_argument('cmd', choices=['address', 'sign'])
    ap.add_argument('priv', help='the private key, hex')
    ap.add_argument('--digest', help='digest hex for sign')
    ns = ap.parse_args()
    print(evm_keys_address(ns.priv) if ns.cmd == 'address'
          else evm_keys_sign(ns.priv, ns.digest))
