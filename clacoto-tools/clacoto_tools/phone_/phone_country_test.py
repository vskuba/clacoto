"""Tests for `phone_country`: number canon, operator code, a plausible UA-number generator, CLI — offline.

All logic here is pure: parsing a string into a canon and issuing a number. No
network, database, or phone is needed — only seeded randomness for generator
reproducibility and runpy to run the CLI as `__main__`.
"""
import json
import random
import re
import runpy
import sys

import pytest

import clacoto_tools.phone_.phone_country as pc
from clacoto_tools.phone_.phone_country import PHONE_UA_OPERATORS, phone_parse, phone_ua_make

# canonical mobile: +380, a real code from the table (no leading 0), 7 subscriber digits
UA_SHAPE = re.compile(r'^\+380(' + '|'.join(c[1:] for c in PHONE_UA_OPERATORS) + r')\d{7}$')


# ————— parsing into canon —————

def test_parse_canonical_ua_number_stays_whole():
    """A ready canon passes through unchanged, the operator code extracted."""
    assert phone_parse('+380671234567') == {
        'phone': '+380671234567', 'operator_code': '067', 'valid': True}


def test_parse_local_ua_form_gets_country_code():
    """The local form `0XX…` (10 digits) expands to +380 without losing digits."""
    assert phone_parse('0671234567')['phone'] == '+380671234567'
    got = phone_parse('050 123 45 67')
    assert got == {'phone': '+380501234567', 'operator_code': '050', 'valid': True}


def test_parse_strips_separators_and_tel_prefix():
    """Spaces, dashes, parentheses and `tel:` are noise: only digits remain."""
    assert phone_parse('(067) 123-45-67')['phone'] == '+380671234567'
    assert phone_parse('380-67-123-45-67')['phone'] == '+380671234567'
    assert phone_parse('tel:+380671234567') == {
        'phone': '+380671234567', 'operator_code': '067', 'valid': True}


def test_parse_without_plus_is_still_canonical():
    """`380…` without the plus — the same digits, the same canon."""
    assert phone_parse('380671234567')['phone'] == '+380671234567'


@pytest.mark.parametrize('raw, canonical', [
    ('+4712345678', '+4712345678'),        # Norwegian
    ('+998 90 123 45 67', '+998901234567'),  # Uzbek
    ('+1 234 567 890', '+1234567890'),      # with another country
])
def test_parse_foreign_number_canonical_but_not_ua(raw, canonical):
    """A foreign country gets a canon, but no code from the Ukrainian table and no `valid`."""
    got = phone_parse(raw)
    assert got['phone'] == canonical
    assert got['operator_code'] == '' and got['valid'] is False


@pytest.mark.parametrize('raw', ['', 'not a number', 'abcd'])
def test_parse_without_digits_is_empty_no_raise(raw):
    """A digit-free string yields nothing squeezed out: an empty canon, not an exception."""
    assert phone_parse(raw) == {'phone': '', 'operator_code': '', 'valid': False}


def test_parse_short_ua_fragment_canonical_but_invalid():
    """The stub `38067` gets canonized (same digits) but is not considered a number."""
    got = phone_parse('38067')
    assert got == {'phone': '+38067', 'operator_code': '', 'valid': False}


def test_parse_landline_shape_valid_by_documented_rule():
    """`valid` is about form (exactly +380 and 12 digits), not membership in the mobile
    table: the Kyiv area code `044…` passes as a valid UA number — documented as such."""
    got = phone_parse('0441234567')
    assert got == {'phone': '+380441234567', 'operator_code': '044', 'valid': True}


def test_parse_long_leading_zero_is_not_rewritten():
    """13+ digits with a zero (`00380…`) is not the local 10-digit form: the 380 expansion does not fire."""
    got = phone_parse('00380671234567')
    assert got == {'phone': '+00380671234567', 'operator_code': '', 'valid': False}


# ————— the plausible-number generator —————

def test_make_number_matches_canonical_and_real_codes():
    """A generated number is a canonical mobile: the form plus a code from the numbering plan."""
    for seed in range(50):
        made = phone_ua_make(random.Random(seed))
        assert UA_SHAPE.match(made), (seed, made)
        got = phone_parse(made)
        assert got['valid'] is True and got['phone'] == made
        assert got['operator_code'] in PHONE_UA_OPERATORS, made


def test_make_never_emits_landline_or_service_codes():
    """Landline (`044`, `056`) and service (`0800`) codes never appear in generator output."""
    codes = {phone_ua_make(random.Random(s))[4:6] for s in range(300)}
    assert codes <= {c[1:] for c in PHONE_UA_OPERATORS}
    assert {'44', '56'} & codes == set()


def test_make_reproducible_with_seeded_rand():
    """Own `rand` with the same seed — the same number; two runs in a row — different ones."""
    assert phone_ua_make(random.Random(7)) == phone_ua_make(random.Random(7))
    rand = random.Random(7)
    assert phone_ua_make(rand) != phone_ua_make(rand)


def test_make_without_rand_is_valid_ua_number():
    """Without its own `rand` the generator uses the shared `random` — same form."""
    for _ in range(20):
        assert phone_parse(phone_ua_make())['valid'] is True


def test_cli_parse_mode_prints_canonical_json(monkeypatch, capsys):
    """CLI parsing: a canon object per input, garbage — an empty canon."""
    out = _cli(monkeypatch, capsys, ['+380671234567', '050 123 45 67', 'hello'])
    assert out[0] == {'phone': '+380671234567', 'operator_code': '067', 'valid': True}
    assert out[1] == {'phone': '+380501234567', 'operator_code': '050', 'valid': True}
    assert out[2] == {'phone': '', 'operator_code': '', 'valid': False}


def test_cli_make_mode_prints_n_numbers(monkeypatch, capsys):
    """`--make 3` — a list of three canonical mobiles, not parsing emptiness."""
    out = _cli(monkeypatch, capsys, ['--make', '3'])
    assert len(out) == 3 and all(UA_SHAPE.match(n) for n in out)


def test_cli_no_args_prints_empty_list(monkeypatch, capsys):
    """No arguments and no `--make` — an empty list, exit code 0, not an error."""
    assert _cli(monkeypatch, capsys, []) == []


def test_module_keeps_one_country_and_full_mobile_table():
    """Constants — the load-bearing part for parsing and generation: country 380, a table of 18 codes 0XX."""
    assert pc.PHONE_UA_COUNTRY == '380'
    assert len(PHONE_UA_OPERATORS) == 18
    assert all(re.fullmatch(r'0\d{2}', c) for c in PHONE_UA_OPERATORS)
    assert len(set(PHONE_UA_OPERATORS)) == 18


# ————— CLI —————

def _cli(monkeypatch, capsys, argv):
    """Running the module as `__main__` (like the project wrapper via runpy); stdout — JSON out.

    `phone_country`'s main does not call `sys.exit` — a successful run just returns,
    so SystemExit is not expected here: its absence is the exit code 0.
    """
    sys.modules.pop('clacoto_tools.phone_.phone_country', None)
    monkeypatch.setattr(sys, 'argv', ['phone_country', *argv])
    runpy.run_module('clacoto_tools.phone_.phone_country', run_name='__main__')
    return json.loads(capsys.readouterr().out)
