# crypto_ — primitives outside chains: Ed25519, proof-of-work

> Ed25519 and proof-of-work live outside any chain: raw keys, signatures and nonce search, with the encoding left to the caller.

Search: ed25519 keys and signatures, proof of work nonce, did registration signature, hashcash leading zero bits

## 1. Purpose

Build Ed25519 keys and signatures and search proof-of-work nonces outside any chain.

## 2. Commands

```bash
python3 -m clacoto_tools.crypto_.crypto_pow SEED --bits 18` —
```

## 3. How it works

### 3.1 Why the namespace

DID registrations (Ed25519 + PoW-challenge), Solana/x402 wrapping, EdDSA headers —
the same two primitives are needed everywhere, but no chain "owns" them: `evm_` is
the wrong address for them. Hence a separate folder: bare key/signature bytes and
nonce search, the encoding is chosen by the caller.

### 3.2 What is here

| Module | What it does |
|--------|-----------|
| `crypto_ed25519.py` | a key pair (from a seed or random), sign/verify a message |
| `crypto_pow.py` | `sha256(seed + nonce)` with ≥ N leading zero bits; search and check |

### 3.3 Checking the edit

One import is little (the crypto packages are lazy): run `crypto_ed25519` through the full
round pair→sign→verify and `python3 -m clacoto_tools.crypto_.crypto_pow SEED --bits 18` —
the nonce and the number of zeros must match.

## 4. Known problems

- **the seed is exactly 32 bytes.** A string used as a seed is hashed first (sha256), otherwise
  the key depends on the text encoding and does not reproduce on another machine.
- **the message is signed byte by byte "as in the challenge"** — no strip, no
  line breaks from JSON; the service checks the signature byte-for-byte.
- **encodings differ per platform**: MolTrust expects the public key in hex and the signature in
  base64url without padding; Solana — base58; a guessed encoding gives "signature
  does not verify" for a correctly signed message.
- **PoW concat — as strings**: the seed as given + `str(i)`; hex-decoding the seed is another
  task. Expect ~2**bits attempts: bits=18 — fractions of a second, bits>24 — a timeout
  in the caller.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bb9b0f8d
crypto_ed25519 2530d375  unverified
crypto_pow    8dbcb95d  unverified
-->
