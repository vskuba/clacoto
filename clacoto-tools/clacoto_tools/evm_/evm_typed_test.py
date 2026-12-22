"""Tests for `evm_typed`: EIP-712 without eth_account — typeHash, domain, digest, encode (offline).

Constants are checked against primary sources: the domain typeHash against the
EIP-712 specification, the struct typeHashes against Circle's contract
(contracts/v2/EIP3009.sol), the domainSeparator against the "Ether Mail" example
of that same specification. The digest is reassembled in the test with an
independent keccak in the canonical field order: a swapped order or a wrong
0x1901 prefix shows at once.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from Crypto.Hash import keccak

from clacoto_tools.evm_.evm_typed import (_encode, evm_typed_digest, evm_typed_domain,
                            evm_typed_type_hash)

REPO = Path(__file__).resolve().parents[2]

# From the EIP-712 spec (the domainSeparator section) and from Circle's EIP3009.sol.
EIP712_DOMAIN_TYPEHASH = '0x8b73c3c69bb8fe3d512ecc4cf759cc79239f7b179b0ffacaa9a75d522b39400f'
ETHER_MAIL_SEPARATOR = '0xf2cee375fa42b42143804025fc449deafd50cc031ca257e0b194a650a912090f'
RECEIVE_TYPEHASH = '0xd099cc98ef71107a616c4f0f941f04c322d8e254fe26b3c6668db87aae413de8'
TRANSFER_TYPEHASH = '0x7c7c6cdb67a18743f49ec6fa9b35f50d52ed05cbed4cc592e13b44501c1a2267'
DOMAIN_SIG = 'EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)'
RECEIVE_TYPE = ('ReceiveWithAuthorization(address from,address to,uint256 value,'
                'uint256 validAfter,uint256 validBefore,bytes32 nonce)')
PAYMENT_TYPE = 'Payment(address payer,address payee,uint256 amount,bytes32 ref,bool memo)'


# ————— typeHash —————

def test_type_hash_matches_eip712_spec_constant():
    """The domain typeHash is byte-for-byte as in the EIP-712 spec: keccak of the canonical string."""
    assert evm_typed_type_hash(DOMAIN_SIG) == EIP712_DOMAIN_TYPEHASH


def test_type_hash_matches_circle_contract_constants():
    """The Receive/TransferWithAuthorization typeHashes equal the constants from Circle's EIP3009.sol."""
    assert evm_typed_type_hash(RECEIVE_TYPE) == RECEIVE_TYPEHASH
    assert evm_typed_type_hash(
        RECEIVE_TYPE.replace('Receive', 'Transfer')) == TRANSFER_TYPEHASH


# ————— domainSeparator —————

def test_domain_separator_matches_spec_example():
    """The "Ether Mail" example domain from EIP-712 — a known domainSeparator, not self-confirmation."""
    sep = evm_typed_domain('Ether Mail', '1', 1,
                           '0xCcCCccccCCCCcCCCCCCcCcCccCcCCCcCcccccccC')
    assert sep == ETHER_MAIL_SEPARATOR


def test_domain_separator_changes_with_chain_and_contract():
    """Changing chainId or the contract must move the domain — otherwise the signature would travel in the wrong domain."""
    base = evm_typed_domain('USD Coin', '2', 8453,
                            '0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48')
    assert evm_typed_domain('USD Coin', '2', 1,
                            '0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48') != base
    assert evm_typed_domain('USD Coin', '2', 8453,
                            '0x' + 'ab' * 20) != base
    assert base == evm_typed_domain('USD Coin', '2', 8453,
                                    '0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48')  # determinism


# ————— digest —————

def test_digest_rebuilds_1901_prefix_and_canonical_field_order():
    """Digest = keccak(0x1901 ‖ domain ‖ keccak(typeHash ‖ field words)); rebuilt with our own keccak."""
    fields = {'amount': 2800000,            # dict insertion order — deliberately not the type's
              'ref': '0x' + 'ab' * 32,
              'memo': True,
              'payer': '0x2c7536E3605D9C16a7a3D7b1898e529396a65c23',
              'payee': '0x356b4D2c8F3B9e2d1e1A0eF0c8b5cB1aE6F0d123'}
    got = evm_typed_digest(PAYMENT_TYPE, fields, ETHER_MAIL_SEPARATOR)
    assert got == _ref_digest(PAYMENT_TYPE, [
        ('address', fields['payer']), ('address', fields['payee']),
        ('uint256', fields['amount']), ('bytes32', fields['ref']),
        ('bool', fields['memo'])], ETHER_MAIL_SEPARATOR)


def test_digest_field_order_follows_type_signature_not_dict():
    """The type string sets the order: a dict with reverse insertion order gives the same digest, a swap in the type — a different one."""
    fields = {'payer': '0x2c7536E3605D9C16a7a3D7b1898e529396a65c23',
              'payee': '0x356b4D2c8F3B9e2d1e1A0eF0c8b5cB1aE6F0d123',
              'amount': 1, 'ref': '0x' + 'ab' * 32, 'memo': False}
    reversed_dict = {k: fields[k] for k in reversed(list(fields))}
    assert evm_typed_digest(PAYMENT_TYPE, reversed_dict, ETHER_MAIL_SEPARATOR) == \
        evm_typed_digest(PAYMENT_TYPE, fields, ETHER_MAIL_SEPARATOR)
    broken = PAYMENT_TYPE.replace('address payer,address payee',
                                  'address payee,address payer')
    assert evm_typed_digest(broken, fields, ETHER_MAIL_SEPARATOR) != \
        evm_typed_digest(PAYMENT_TYPE, fields, ETHER_MAIL_SEPARATOR)


def test_digest_missing_field_names_the_field():
    """No value for a type field — KeyError with its name: signing incomplete is a failure, not silence."""
    with pytest.raises(KeyError, match='owner'):
        evm_typed_digest('Permit(address owner,uint256 value)', {'value': 1},
                         ETHER_MAIL_SEPARATOR)


# ————— field encoding —————

def test_encode_bool_and_numeric_forms():
    """bool — 0/1 as a word; uint takes both int and a digit string; address — hex into anything."""
    assert _encode('bool', True) == (1).to_bytes(32, 'big')
    assert _encode('bool', 0) == (0).to_bytes(32, 'big')
    assert _encode('uint256', '123') == _encode('uint256', 123)
    assert _encode('uint128', 7) == (7).to_bytes(32, 'big')
    assert _encode('address', '0xAB' + '00' * 19) == (int('0xAB' + '00' * 19, 16)).to_bytes(32, 'big')
    assert _encode('bytes32', '0x' + '11' * 32) == bytes.fromhex('11' * 32)
    assert _encode('bytes32', b'11' * 32) == bytes.fromhex('11' * 32)
    assert _encode('string', 'USD Coin') == _ref_keccak(b'USD Coin')


def test_encode_rejects_unsupported_type():
    """An unknown type — ValueError with the name: silently swallowing a field costs more than falling apart."""
    with pytest.raises(ValueError, match='bytes1'):
        _encode('bytes1', '0x11')


def test_bytes32_hex_must_be_left_padded_to_thirty_two_bytes():
    """bytes32 per EIP-712 — the value padded with zeros on the left; hex without leading zeros is no exception."""
    assert _encode('bytes32', '0x' + 'ab' * 31) == (int('ab' * 31, 16)).to_bytes(32, 'big')
    assert _encode('bytes32', '0xa' + 'ab' * 31) == (int('a' + 'ab' * 31, 16)).to_bytes(32, 'big')


def test_bytes_field_hashes_value_not_stuffs_it_whole():
    """A bytes field is encoded as keccak of the value (EIP-712), not as raw bytes."""
    assert _encode('bytes', b'\x01\x02') == _ref_keccak(b'\x01\x02')


def test_negative_int256_encodes_two_complement():
    """int256 = −1 per EIP-712 — a word of ff; for now — OverflowError."""
    assert _encode('int256', -1) == b'\xff' * 32


# ————— CLI —————

def test_cli_typehash_prints_hash():
    """CLI smoke: `python -m evm_.evm_typed typehash …` prints the same typeHash as the API."""
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.evm_.evm_typed', 'typehash', DOMAIN_SIG],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == EIP712_DOMAIN_TYPEHASH


# ————— stand-ins and references —————

def _ref_keccak(data: bytes) -> bytes:
    h = keccak.new(digest_bits=256)
    h.update(data)
    return h.digest()


def _ref_word(t: str, v) -> bytes:
    if t == 'address':
        return int(v, 16).to_bytes(32, 'big')
    if t == 'bytes32':
        return bytes.fromhex(v[2:]).rjust(32, b'\x00')
    if t == 'bool':
        return (1 if v else 0).to_bytes(32, 'big')
    if t.startswith('uint'):
        return int(v).to_bytes(32, 'big')
    raise AssertionError(f'the reference does not know type {t}')


def _ref_digest(type_sig: str, words: list, domain_sep: str) -> str:
    struct = _ref_keccak(_ref_keccak(type_sig.encode())
                        + b''.join(_ref_word(t, v) for t, v in words))
    return '0x' + _ref_keccak(b'\x19\x01' + bytes.fromhex(domain_sep[2:]) + struct).hex()
