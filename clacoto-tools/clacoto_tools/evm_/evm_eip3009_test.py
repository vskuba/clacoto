"""Tests for `evm_eip3009`: USDC/EURC authorizations — fields, digest, calldata (offline).

We check the contract's canon: the typeHashes equal Circle's constants
(contracts/v2/EIP3009.sol), the selectors are the ones live USDC carries
(0xef55bec6 / 0xe3ee160e), the field order in the digest and calldata follows the
type string (nonce last, validBefore after validAfter). The digest is reassembled
in the test with an independent keccak. No network: the signer is a public test
key, no transactions are sent.
"""
import functools
import os
import subprocess
import sys
from pathlib import Path

import pytest
from Crypto.Hash import keccak

from clacoto_tools.evm_.evm_eip3009 import (EVM_EIP3009_FUNCS, EVM_EIP3009_TYPES,
                              evm_eip3009_authorize, evm_eip3009_calldata)
from clacoto_tools.evm_.evm_keys import evm_keys_address

REPO = Path(__file__).resolve().parents[2]

PRIV = 0x4c0883a69102937d6231471b5dbb6204fe5129617082792ae468d01a3f362318
ADDR = '0x2c7536E3605D9C16a7a3D7b1898e529396a65c23'
TOKEN = {'name': 'USD Coin', 'version': '2',
         'contract': '0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48'}
CHAIN, TO, VALUE = 8453, '0x356b4D2c8F3B9e2d1e1A0eF0c8b5cB1aE6F0d123', 2800000
NONCE, BEFORE, AFTER = '0x' + '11' * 32, 1893456000, 100
RECEIVE_TYPEHASH = '0xd099cc98ef71107a616c4f0f941f04c322d8e254fe26b3c6668db87aae413de8'
TRANSFER_TYPEHASH = '0x7c7c6cdb67a18743f49ec6fa9b35f50d52ed05cbed4cc592e13b44501c1a2267'
# Selectors of functions(address,address,uint256,uint256,uint256,bytes32,uint8,bytes32,bytes32):
# USDC on Base (sourcify) and DFNS's ERC-3009 documentation.
SELECTOR = {'receive': '0xef55bec6', 'transfer': '0xe3ee160e'}


# ————— authorization signing —————

def test_authorization_signs_to_the_key_address():
    """The signer is the key's address; the signer==recovered self-check is built into the answer."""
    out = _signed()
    assert out['signer'] == ADDR == evm_keys_address(PRIV)
    assert out['recovered'].lower() == out['signer'].lower()
    assert out['type_hash'] == RECEIVE_TYPEHASH


def test_transfer_kind_uses_transfer_typehash_and_kind_tag():
    """kind='transfer' — the Transfer* struct's typeHash and the same tag in the authorization."""
    out = _signed(kind='transfer')
    assert out['type_hash'] == TRANSFER_TYPEHASH
    assert out['authorization']['kind'] == 'transfer'


def test_authorization_fields_follow_contract_order():
    """The contract dictates field order: from,to,value,validAfter,validBefore,nonce — nonce last."""
    auth = _signed()['authorization']
    assert list(auth) == ['from', 'to', 'value', 'validAfter', 'validBefore', 'nonce', 'kind']
    assert auth['from'] == ADDR and auth['to'] == TO
    assert auth['value'] == VALUE and auth['nonce'] == NONCE
    assert auth['validAfter'] == AFTER and auth['validBefore'] == BEFORE


def test_max_fee_not_part_of_fiat_token_struct():
    """FiatToken's struct has no maxFee field: max_fee does not enter the authorization and does not move the digest."""
    plain, mfee = _signed(), _signed(max_fee=99)
    assert 'maxFee' not in plain['authorization']
    assert plain['digest'] == mfee['digest']


def test_hex_string_priv_gives_same_digest_and_signer():
    """A hex key string is equivalent to int: digest and signer do not drift apart."""
    out = _signed(priv_hex=True)
    assert out['authorization']['from'] == ADDR
    assert out['digest'] == _signed()['digest']


def test_digest_matches_independently_built_chain():
    """Digest = keccak(0x1901 ‖ domain ‖ struct) — rebuilt with our keccak in the contract's order."""
    assert _signed()['digest'] == _ref_digest()


def test_unknown_kind_raises_keyerror():
    """A kind missing from the registry — KeyError: signing a "nearly the same" struct silently is not allowed."""
    with pytest.raises(KeyError):
        evm_eip3009_authorize(PRIV, TOKEN, CHAIN, TO, VALUE, NONCE, BEFORE, kind='cancel')


def test_function_signatures_extend_struct_signatures():
    """FUNCS = TYPES + ',uint8 v,bytes32 r,bytes32 s)': calldata and digest come from one type string."""
    for kind, ts in EVM_EIP3009_TYPES.items():
        head, body = ts[:ts.index('(')], ts[ts.index('('):-1]
        assert EVM_EIP3009_FUNCS[kind] == (head[0].lower() + head[1:] + body
                                           + ',uint8 v,bytes32 r,bytes32 s)')


# ————— calldata —————

def test_calldata_selectors_match_onchain_usdc():
    """The selector is keccak of the signature without parameter names: exactly live USDC's."""
    assert _words_of(_calldata('receive'))[0:4] == bytes.fromhex(SELECTOR['receive'][2:])
    assert _calldata('transfer')[:10] == SELECTOR['transfer']
    # the canon without parameter names, built from the type string independently of the module
    ts = EVM_EIP3009_FUNCS['receive']
    types = [p.rsplit(' ', 1)[0] for p in ts[ts.index('(') + 1:-1].split(',')]
    canon = ts[:ts.index('(')] + '(' + ','.join(types) + ')'
    assert _calldata('receive')[:10] == '0x' + _keccak(canon.encode())[:4].hex()


def test_calldata_words_repeat_signed_fields_in_order():
    """The calldata words — the same fields in the same order + v,r,s; no shuffling between sign and call."""
    sig = _calldata('receive')
    body = bytes.fromhex(sig[10:])
    words = [body[32 * i:32 * (i + 1)] for i in range(9)]
    assert words[0] == int(ADDR, 16).to_bytes(32, 'big')
    assert words[1] == int(TO, 16).to_bytes(32, 'big')
    assert words[2] == VALUE.to_bytes(32, 'big')
    assert words[3] == AFTER.to_bytes(32, 'big')
    assert words[4] == BEFORE.to_bytes(32, 'big')
    assert words[5] == bytes.fromhex(NONCE[2:])
    assert words[6] == (27).to_bytes(32, 'big')
    assert words[7] == bytes.fromhex('ff' * 32) and words[8] == bytes.fromhex('ee' * 32)
    assert len(body) == 9 * 32


def test_calldata_packs_real_signature_r_and_s_at_full_width():
    """r/s from hex() with stripped zeros — the calldata must stay 292 bytes with aligned words."""
    for short_r in ('0x' + 'ab' * 31, '0x' + 'a' + 'ab' * 31):
        sig = _sig(r=short_r)
        data = bytes.fromhex(evm_eip3009_calldata(sig)[2:])
        assert len(data) == 4 + 9 * 32
        assert data[4 + 7 * 32:4 + 8 * 32] == int(short_r, 16).to_bytes(32, 'big')


# ————— CLI —————

def test_cli_signs_authorization_with_selfcheck():
    """CLI smoke: signs an authorization and prints JSON with matching signer/recovered and the typeHash."""
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.evm_.evm_eip3009', hex(PRIV), '--token',
         '{"name": "USD Coin", "version": "2", "contract": "' + TOKEN['contract'] + '"}',
         '--chain', str(CHAIN), '--to', TO, '--value', str(VALUE), '--nonce', NONCE,
         '--before', str(BEFORE)],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert ADDR in proc.stdout and RECEIVE_TYPEHASH in proc.stdout


# ————— stand-ins and references —————

@functools.lru_cache(maxsize=None)
def _signed(kind='receive', max_fee=0, priv_hex=False):
    """Signing the fixture fields once per file: pure secp256k1 arithmetic, not mocks."""
    return evm_eip3009_authorize(hex(PRIV) if priv_hex else PRIV, TOKEN, CHAIN, TO, VALUE,
                                 NONCE, BEFORE, valid_after=AFTER, kind=kind, max_fee=max_fee)


def _sig(kind='receive', r='0x' + 'ff' * 32, s='0x' + 'ee' * 32, v=27):
    """A signature as if after evm_eip3009_authorize, but without real signing: the calldata does not check it."""
    return {'r': r, 's': s, 'v': v,
            'authorization': {'kind': kind, 'from': ADDR, 'to': TO, 'value': VALUE,
                              'validAfter': AFTER, 'validBefore': BEFORE, 'nonce': NONCE}}


def _calldata(kind):
    return evm_eip3009_calldata(_sig(kind))


def _words_of(hex_str):
    return bytes.fromhex(hex_str[2:])


def _keccak(data: bytes) -> bytes:
    h = keccak.new(digest_bits=256)
    h.update(data)
    return h.digest()


def _ref_digest() -> str:
    """A reference EIP-712 digest: our keccak, field order from the contract (nonce last)."""
    domain_th = _keccak(b'EIP712Domain(string name,string version,uint256 chainId,'
                        b'address verifyingContract)')
    sep = _keccak(b''.join([domain_th, _keccak(TOKEN['name'].encode()),
                            _keccak(TOKEN['version'].encode()), CHAIN.to_bytes(32, 'big'),
                            int(TOKEN['contract'], 16).to_bytes(32, 'big')]))
    th = _keccak(EVM_EIP3009_TYPES['receive'].encode())
    struct = _keccak(b''.join([th, int(ADDR, 16).to_bytes(32, 'big'),
                               int(TO, 16).to_bytes(32, 'big'), VALUE.to_bytes(32, 'big'),
                               AFTER.to_bytes(32, 'big'), BEFORE.to_bytes(32, 'big'),
                               bytes.fromhex(NONCE[2:])]))
    return '0x' + _keccak(b'\x19\x01' + sep + struct).hex()
