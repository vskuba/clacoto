"""EIP-712 typed data: domainSeparator, structHash, digest — without eth_account.

Search: eip 712 typed data digest, domain separator and struct hash by hand, what digest does the escrow api expect
Documentation: evm_signing

Foreign escrow APIs accept a signature over an EIP-712 digest, and the typed
structures had to be assembled by hand every time. Here is the canon: typeHash =
keccak(type string), structHash = keccak(typeHash ‖ fields), digest =
keccak(0x1901 ‖ domain ‖ struct). Field types are parsed straight from the type
string — field order and types are not kept as a second list and cannot drift.
"""

from clacoto_tools.evm_.evm_keys import _k as _keccak  # the same keccak, not written twice


def evm_typed_domain(name: str, version: str, chain_id: int, verifying_contract: str) -> str:
    """The domainSeparator (hex) — an EIP-712 domain: token name, version, chain, contract.

    Search: domain separator of eip 712, token name version chain contract hashed, the domain part of the digest

    Returns:
        '0x…' — keccak of the domain hash with the four standard fields.
    """
    sig = 'EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)'
    return '0x' + _domain_hash(name, version, chain_id, verifying_contract).hex()


def evm_typed_digest(type_signature: str, fields: dict, domain: str) -> str:
    """The EIP-712 digest to sign: 0x1901 ‖ domain ‖ struct — exactly what gets signed.

    Search: eip 712 digest to sign, zero x one nine zero one domain struct, the exact bytes a signature covers

    Args:
        type_signature: the canonical type with fields, e.g.
            'ReceiveWithAuthorization(address from,address to,uint256 value,…)'.
        fields: {field name: value} — the order comes from type_signature, not from here.
        domain: the domainSeparator from evm_typed_domain.

    ⚠ A field missing from fields — KeyError with its name: signing an incomplete
    structure is quieter than doing it wrong, so there is no error — there is a failure.
    """
    body = type_signature[type_signature.index('(') + 1:-1]
    pairs = [p.strip().rsplit(' ', 1) for p in body.split(',')]
    th = _keccak(type_signature.encode())
    parts = [th]
    for t, n in pairs:
        if n not in fields:
            raise KeyError(f'field {n!r} has no value in fields')
        parts.append(_encode(t, fields[n]))
    sh = _keccak(b''.join(parts))
    return '0x' + _keccak(b'\x19\x01' + bytes.fromhex(domain[2:]) + sh).hex()


def evm_typed_type_hash(type_signature: str) -> str:
    """The struct's typeHash (keccak of the canonical type string) — for checking against a foreign SDK.

    Search: type hash of a struct, keccak of the canonical type string, check a type hash against a foreign sdk
    """
    return '0x' + _keccak(type_signature.encode()).hex()


# ─── private ────────────────────────────────────────────────────────────────

def _domain_hash(name, version, chain_id, verifying_contract) -> bytes:
    sig = 'EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)'
    return _keccak(b''.join([
        _keccak(sig.encode()), _enc_string(name), _enc_string(version),
        chain_id.to_bytes(32, 'big'), int(verifying_contract, 16).to_bytes(32, 'big')]))


def _enc_string(v: str) -> bytes:
    return _keccak(v.encode()) if isinstance(v, str) else v


def _encode(t: str, v) -> bytes:
    if t == 'address':
        return int(v, 16).to_bytes(32, 'big')
    if t == 'bytes32':
        # the value is a word padded with zeros on the LEFT (EIP-712): hex without
        # leading zeros is the same value, not a shortened one (r/s from hex() are exactly so)
        h = v[2:] if isinstance(v, str) else bytes(v).decode('ascii')
        h = h.rjust(len(h) + len(h) % 2, '0')          # odd-length hex — bring it to even
        raw = bytes.fromhex(h)
        if len(raw) > 32:
            raise ValueError(f'bytes32 value longer than 32 bytes: {len(raw)}')
        return raw.rjust(32, b'\x00')
    if t == 'bool':
        return (1 if v else 0).to_bytes(32, 'big')
    if t.startswith(('uint', 'int')):
        # a negative intNNN — two's complement as a word, hence signed=True
        return int(v).to_bytes(32, 'big', signed=t.startswith('int'))
    if t == 'string':
        return _enc_string(v)
    if t == 'bytes':
        # a bytes field is hashed by value (EIP-712), not laid raw into the word
        return _enc_string(v) if isinstance(v, str) else _keccak(bytes(v))
    raise ValueError(f'type {t!r} is not supported: extend _encode')


if __name__ == '__main__':
    import argparse
    import json

    ap = argparse.ArgumentParser(
        description='EIP-712 by hand: domain, typeHash, digest to sign. '
                    'Useful exactly because it cross-checks our digest with a foreign '
                    'SDK before the signature travels to someone\'s API.',
        epilog="domain 'USD Coin' 2 8453 0xA0b8… | "
               "typehash 'Permit(address owner,uint256 value)' | "
               "digest 'Permit(address owner,uint256 value)' "
               "--fields '{\"owner\":\"0x…\",\"value\":1}' --domain 0x…")
    ap.add_argument('command', choices=['domain', 'typehash', 'digest'])
    ap.add_argument('args', nargs='*',
                    help='domain: name version chain_id contract; '
                         'typehash/digest: the canonical type string')
    ap.add_argument('--fields', default='{}', help='field values as JSON (digest)')
    ap.add_argument('--domain', default='',
                    help='a ready domainSeparator (digest); empty — built from '
                         '--name/--version/--chain/--contract')
    ap.add_argument('--name', default='')
    ap.add_argument('--version', default='')
    ap.add_argument('--chain', type=int, default=0)
    ap.add_argument('--contract', default='')
    ns = ap.parse_args()

    try:
        if ns.command == 'domain':
            print(evm_typed_domain(ns.args[0], ns.args[1], int(ns.args[2]), ns.args[3]))
        elif ns.command == 'typehash':
            print(evm_typed_type_hash(ns.args[0]))
        else:
            sep = ns.domain or evm_typed_domain(ns.name, ns.version, ns.chain, ns.contract)
            print(evm_typed_digest(ns.args[0], json.loads(ns.fields), sep))
    except IndexError:
        raise SystemExit(f'error: too few arguments for "{ns.command}"')
    except (KeyError, ValueError) as err:
        raise SystemExit(f'error: {err}')
