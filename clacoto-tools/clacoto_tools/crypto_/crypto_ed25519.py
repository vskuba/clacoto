"""Ed25519 keys and signatures as raw bytes: DID registrations, Solana, EdDSA.

Search: ed25519 keys and signatures as raw bytes, sign a challenge with a private key, verify a signature by public key, signing key for did registration
Documentation: crypto_primitives

Keys and signatures are returned as raw bytes — the caller picks the encoding
(base58 for Solana, base64url for DID services, hex everywhere): each platform has
its own requirements and guessing them for the caller is not allowed.
"""

from __future__ import annotations


def crypto_ed25519_pair(seed: bytes | None = None) -> tuple[bytes, bytes]:
    """Generate an Ed25519 (priv, pub) pair; seed=None — a random key.

    Search: generate an ed25519 key pair, public and private key from a seed, random signing key

    ⚠ seed is exactly 32 bytes, not "a favorite string": text seeds belong to the
    CLI (`--seed-text`), which hashes them with sha256 first; otherwise the key
    depends on the text encoding and does not reproduce.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if seed is None:
        k = Ed25519PrivateKey.generate()
    else:
        if len(seed) != 32:
            raise ValueError(f"seed must be exactly 32 bytes, not {len(seed)}")
        k = Ed25519PrivateKey.from_private_bytes(seed)
    return k.private_bytes_raw(), k.public_key().public_bytes_raw()


def crypto_ed25519_sign(priv: bytes | Ed25519PrivateKey, message: str | bytes) -> bytes:
    """Sign a message (a string means utf-8) with the private key, return the signature.

    Search: sign a message with an ed25519 private key, signature over the exact challenge string, produce an eddsa signature from bytes

    ⚠ message is the "exact challenge string" as given: no strip, no newlines from
    JSON dumping; the service compares the signature byte by byte.
    """
    priv = _crypto_ed25519_load(priv)
    return priv.sign(message.encode() if isinstance(message, str) else message)


def crypto_ed25519_verify(pub: bytes, message: str | bytes, signature: bytes) -> bool:
    """Verify a signature with the public key; True/False instead of an exception.

    Search: verify an ed25519 signature, check a signature with the public key, signature check true or false without exception
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        pub_key = pub if isinstance(pub, Ed25519PublicKey) else Ed25519PublicKey.from_public_bytes(pub)
        pub_key.verify(signature, message.encode() if isinstance(message, str) else message)
        return True
    except Exception:
        return False


# ─── private ────────────────────────────────────────────────────────────────

def _crypto_ed25519_load(priv):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return priv if isinstance(priv, Ed25519PrivateKey) else Ed25519PrivateKey.from_private_bytes(priv)


if __name__ == '__main__':
    import argparse
    import base64
    import hashlib

    ap = argparse.ArgumentParser(
        description='Ed25519 by hand: key pair, challenge signature, check. '
                    'The encoding is chosen by a flag — platforms differ.',
        epilog="pair --seed-text my-phrase --encoding base58 | "
               "sign KEY 'exact challenge' | verify PUB 'challenge' SIG")
    ap.add_argument('command', choices=['pair', 'sign', 'verify'])
    ap.add_argument('args', nargs='*', help='key, message, signature — per command')
    ap.add_argument('--seed-text', default='',
                    help='a phrase instead of a random key: seed = sha256(phrase), '
                         'exactly 32 bytes (a bare phrase will not do — see ⚠ under pair)')
    ap.add_argument('--encoding', default='hex', choices=['hex', 'base64url', 'base58'],
                    help='how to print and how to read keys/signature')
    ns = ap.parse_args()

    def _enc(raw: bytes) -> str:
        if ns.encoding == 'hex':
            return raw.hex()
        if ns.encoding == 'base64url':
            return base64.urlsafe_b64encode(raw).decode().rstrip('=')
        # ⚠ A leading zero byte in base58 is the '1' character in the prefix, and
        # it alone: an "empty -> '1'" safety net would double it on a key starting
        # with zero (1 key in 256), yielding somebody else's Solana address.
        alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
        number = int.from_bytes(raw, 'big')
        out = ''
        while number:
            number, rest = divmod(number, 58)
            out = alphabet[rest] + out
        return '1' * (len(raw) - len(raw.lstrip(b'\0'))) + out

    def _dec(text: str) -> bytes:
        if ns.encoding == 'hex':
            return bytes.fromhex(text.removeprefix('0x'))
        if ns.encoding == 'base64url':
            return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))
        alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
        number = 0
        for ch in text:
            number = number * 58 + alphabet.index(ch)
        body = number.to_bytes((number.bit_length() + 7) // 8, 'big')
        return b'\0' * (len(text) - len(text.lstrip('1'))) + body

    try:
        if ns.command == 'pair':
            seed = hashlib.sha256(ns.seed_text.encode()).digest() if ns.seed_text else None
            priv, pub = crypto_ed25519_pair(seed)
            print(f'priv {_enc(priv)}\npub  {_enc(pub)}')
        elif ns.command == 'sign':
            # Self-check on every call — like `evm_keys sign`: a signature its own
            # public key does not accept never goes out.
            priv = _dec(ns.args[0])
            _, pub = crypto_ed25519_pair(priv)
            signature = crypto_ed25519_sign(priv, ns.args[1])
            if not crypto_ed25519_verify(pub, ns.args[1], signature):
                raise SystemExit('error: the signature failed against its own public key')
            print(_enc(signature))
        else:
            ok = crypto_ed25519_verify(_dec(ns.args[0]), ns.args[1], _dec(ns.args[2]))
            print('signature is valid' if ok else 'SIGNATURE MISMATCH')
            raise SystemExit(0 if ok else 1)
    except IndexError:
        raise SystemExit(f'error: too few arguments for "{ns.command}"')
    except ValueError as err:
        raise SystemExit(f'error: could not parse as {ns.encoding}: {err}')
