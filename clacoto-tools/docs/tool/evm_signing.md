# EVM signing without eth-libraries — keys, typed data, EIP-3009

> The project's wallet without web3/eth_account: an address from a key, signing an EIP-712 digest,
> EIP-3009 authorizations for gasless escrow. Clean secp256k1 on cryptography
> + keccak on pycryptodome; lazy imports — without the packages the import passes,
> the call — does not.

Search: sign evm typed data, eip 712 digest, eip 3009 usdc authorization, secp256k1 key without web3

## 1. Purpose

Derive an EVM address, sign EIP-712 typed data and build EIP-3009 authorizations without web3 libraries.

## 2. Commands

```python
from clacoto_tools.evm_.evm_keys import evm_keys_address, evm_keys_sign

address = evm_keys_address(priv)         # EIP-55 address from the private key
sig = evm_keys_sign(priv, digest)        # over a ready digest, the caller prepars it
```

## 3. How it works

### 3.1 How it is arranged

- `evm_keys` — point arithmetic (add/double/mul double-and-add), the EIP-55 address
  from pub = priv·G, a signature `ec.ECDSA(Prehashed(SHA256))` over a ready digest,
  recovery by trying four candidates (`rec&1` — y parity, `rec&2` — x=r+n).
- `evm_typed` — canonical EIP-712: typeHash from the type string, structHash from the fields in
  the string's order, digest `0x1901‖domain‖struct`. The field order is dictated by the type
  string, not by the caller's dict — the fields do not drift apart.
- `evm_eip3009` — Receive/TransferWithAuthorization on top of typed: the fields are taken
  from the canonical type, the signer must match the key's address (otherwise ValueError).
  There also `EVM_EIP3009_FUNCS` and `evm_eip3009_calldata` — the contract call
  under the same type string (fields + `v,r,s`), so calldata and digest cannot diverge.

## 4. Known problems

- `3·x²` in doubling, `u1 = −z·r⁻¹` in recovery, pub from priv·G — three mistakes,
  each of which yields a "valid" signature with probability ~½; the self-check
  signer==recovered on every call is not decoration but the only guard.
- value for a 6-digit token — whole units; the scale is not guessed here.
- v is already `27+rec_id` (27..30), not 0/1.
- the field order is dictated by the contract: FiatToken's (`circlefin/stablecoin-evm`,
  `contracts/v2/EIP3009.sol`) structure goes `from,to,value,validAfter,
  validBefore,nonce` — nonce last, `maxFee` is not in the type at all. A string with
  `maxFee` and `nonce` in the middle gave a signature that recovered into
  nobody; it is exactly `evm_typed_type_hash` that checks the typeHash.
- the function selector — keccak over the types **without parameter names**: with names you get
  a foreign selector (`transferWithAuthorization` 0xe3ee160e, not 0x8e502a32).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          395ddb95
evm_eip3009   7282f539  unverified
evm_keys      b50492b5  unverified
evm_typed     91802811  unverified
-->
