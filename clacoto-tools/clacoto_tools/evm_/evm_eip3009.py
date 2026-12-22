"""EIP-3009 FiatToken (USDC/EURC) authorizations: signature + calldata + self-check.

Search: eip 3009 usdc authorization signing, gasless transfer with authorization, fiat token authorize withdraw and reveal
Documentation: evm_signing

The gasless escrow path (a funding authorization for a foreign submit,
reveal-preimage, withdrawing funds to the recipient's wallet) requires signing
ReceiveWithAuthorization/TransferWithAuthorization with the exact field set. Both
kinds go in one call here: fields come from the canonical type, and the signer is
checked against the key's address — a silent field swap is visible at once, not
on someone else's 400.

Rakes this code has already stepped on:

- the contract dictates field order, not readability: in FiatToken
  (circlefin/stablecoin-evm, contracts/v2/EIP3009.sol) the struct goes
  `from,to,value,validAfter,validBefore,nonce` — nonce LAST, and the type has no
  maxFee field at all. The previously signed struct with `nonce` in the middle
  gave a signature that recovered to nobody;
- the typeHash from the result is checked against the contract's constant — the
  only way to see a field swap BEFORE sending;
- value is whole token units (USDC has 6 digits: $2.80 = 2800000); no scale is
  trusted here, values pass as given;
- the signature packs as `abi.encodePacked(r, s, v)`: v last, v = 27 + rec_id.
"""

from clacoto_tools.evm_.evm_typed import (evm_typed_type_hash, evm_typed_domain, evm_typed_digest,
                            _encode as _evm_field)
from clacoto_tools.evm_.evm_keys import evm_keys_sign, evm_keys_address

# Canonical FiatToken structs. Check the typeHashes against the contract's constant:
# transfer 0x7c7c6cdb67a18743f49ec6fa9b35f50d52ed05cbed4cc592e13b44501c1a2267,
# receive  0xd099cc98ef71107a616c4f0f941f04c322d8e254fe26b3c6668db87aae413de8.
EVM_EIP3009_TYPES = {
    'receive': 'ReceiveWithAuthorization(address from,address to,uint256 value,'
               'uint256 validAfter,uint256 validBefore,bytes32 nonce)',
    'transfer': 'TransferWithAuthorization(address from,address to,uint256 value,'
                'uint256 validAfter,uint256 validBefore,bytes32 nonce)',
}

# The same contract's external functions: the same fields in the same order + v,r,s at the end.
EVM_EIP3009_FUNCS = {
    kind: name[0].lower() + name[1:] + head + ',uint8 v,bytes32 r,bytes32 s)'
    for kind, sig in EVM_EIP3009_TYPES.items()
    for name, head in [(sig[:sig.index('(')], sig[sig.index('('):-1])]
}


def evm_eip3009_authorize(priv, token: dict, chain_id: int, to: str, value: int,
                          nonce: str, valid_before: int, valid_after: int = 0,
                          kind: str = 'receive', max_fee: int = 0) -> dict:
    """Sign an EIP-3009 authorization and return {'r','s','v','signer','recovered','type_hash','digest','authorization'}.

    Search: sign an eip 3009 authorization, r s v and recovered signer of the authorization, usdc permit style signature

    Args:
        priv: the signer's private key (the same address as `from`).
        token: {'name','version','contract'} — the token domain (USDC on Base:
            name='USD Coin', version='2').
        to: the recipient; value: whole token units (USDC has 6 digits!);
        nonce: bytes32 hex; valid_before/valid_after: unix seconds;
        kind: 'receive' | 'transfer'; max_fee — only for contracts whose struct
            has this field (FiatToken does not).

    Returns:
        the signature with a signer==recovered self-check, the struct's typeHash
        (check it against the contract's constant), the digest and the authorization fields.

    ⚠ If the addresses disagree — ValueError with both: signing with a wrong
        structure is quieter than doing it right, so there is no error — there is a failure.
    """
    priv_i = int(priv, 16) if isinstance(priv, str) else priv
    type_sig = EVM_EIP3009_TYPES[kind]
    f = {'from': evm_keys_address(priv_i), 'to': to, 'value': value, 'nonce': nonce,
         'validAfter': valid_after, 'validBefore': valid_before, 'maxFee': max_fee}
    order = _evm_eip3009_order(type_sig)
    fields = {n: f[n] for n in order}
    domain = evm_typed_domain(token['name'], token['version'], chain_id, token['contract'])
    digest = evm_typed_digest(type_sig, fields, domain)
    sig = evm_keys_sign(priv_i, digest)
    sig['type_hash'] = evm_typed_type_hash(type_sig)
    sig['digest'] = digest
    sig['authorization'] = {n: f[n] for n in order} | {'kind': kind}
    return sig


def evm_eip3009_calldata(sig: dict) -> str:
    """Calldata for the token's external function (…WithAuthorization(…nonce,v,r,s)) for a sig from evm_eip3009_authorize.

    Search: calldata for transfer with authorization, call data of the authorize function, calldata built from the signature

    The call parameters come from the same type string as the signed struct, plus
    v,r,s — so the calldata and the digest cannot drift apart. The v word is uint8,
    r and s are the same bytes32 authorize returned.

    Returns:
        '0x…' — the selector + argument words, ready for eth_call / eth_sendRawTransaction.
    """
    kind = sig['authorization']['kind']
    ts = EVM_EIP3009_FUNCS[kind]
    order = _evm_eip3009_order(ts)
    types = [p.strip().rsplit(' ', 1)[0] for p in ts[ts.index('(') + 1:-1].split(',')]
    a = dict(sig['authorization'], v=sig['v'], r=sig['r'], s=sig['s'])
    words = b''.join(_evm_field(t, a[n]) for t, n in zip(types, order))   # all fields are static
    # the selector goes over types WITHOUT parameter names: with names keccak gives a foreign selector
    canon = ts[:ts.index('(')] + '(' + ','.join(types) + ')'
    return '0x' + _evm_eip3009_keccak(canon.encode())[:4].hex() + words.hex()


# ─── private ────────────────────────────────────────────────────────────────

def _evm_eip3009_keccak(data: bytes) -> bytes:
    from Crypto.Hash import keccak
    h = keccak.new(digest_bits=256)
    h.update(data)
    return h.digest()


def _evm_eip3009_order(type_signature: str) -> list:
    body = type_signature[type_signature.index('(') + 1:-1]
    return [p.strip().rsplit(' ', 1)[1] for p in body.split(',')]


if __name__ == '__main__':
    import argparse
    import json

    ap = argparse.ArgumentParser(
        description='An EIP-3009 authorization in one command: sign a token '
                    'transfer the recipient will execute. The signature comes with a '
                    'signer==recovered self-check and the typeHash — checking it '
                    'against the contract constant is cheaper than catching someone\'s 400.',
        epilog="KEY --token '{\"name\":\"USD Coin\",\"version\":\"2\",\"contract\":\"0x…\"}' "
               "--chain 8453 --to 0x… --value 2800000 --nonce 0x… --before 1893456000 "
               "[--calldata]")
    ap.add_argument('priv', help='the signer\'s private key (hex)')
    ap.add_argument('--token', required=True,
                    help='the token domain as JSON: {"name","version","contract"}')
    ap.add_argument('--chain', type=int, required=True, help='chain id (Base = 8453)')
    ap.add_argument('--to', required=True, help='the recipient')
    ap.add_argument('--value', type=int, required=True,
                    help='whole token units (USDC has 6 digits: 1 USDC = 1000000)')
    ap.add_argument('--nonce', required=True, help='bytes32 hex')
    ap.add_argument('--before', type=int, required=True, help='validBefore, unix seconds')
    ap.add_argument('--after', type=int, default=0, help='validAfter, unix seconds')
    ap.add_argument('--kind', default='receive', choices=['receive', 'transfer'])
    ap.add_argument('--max-fee', type=int, default=0,
                    help='only for contracts whose struct has a maxFee field; '
                         'FiatToken (USDC/EURC) does not')
    ap.add_argument('--calldata', action='store_true',
                    help='append ready calldata for the token\'s external function')
    ns = ap.parse_args()

    try:
        out = evm_eip3009_authorize(
            ns.priv, json.loads(ns.token), ns.chain, ns.to, ns.value, ns.nonce,
            ns.before, valid_after=ns.after, kind=ns.kind, max_fee=ns.max_fee)
    except (KeyError, ValueError) as err:
        raise SystemExit(f'error: {err}')
    # The self-check is part of the answer: a signature recovering to a different
    # address never goes out (see `clacoto-tools/docs/tool/evm_signing.md`).
    if out['signer'].lower() != out['recovered'].lower():
        raise SystemExit(f"error: signer {out['signer']} != recovered {out['recovered']}")
    if ns.calldata:
        out['calldata'] = evm_eip3009_calldata(out)
    print(json.dumps(out, ensure_ascii=False, indent=1))
