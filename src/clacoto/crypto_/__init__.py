"""Cryptographic primitives outside any specific protocol: Ed25519, proof-of-work.

evm_ is about the EVM and its signatures; here is what belongs to no chain:
Ed25519 keys/signatures (DID, Solana, EdDSA headers) and a hashcash-like
proof-of-work over strings. Heavy imports are lazy inside functions.
"""
