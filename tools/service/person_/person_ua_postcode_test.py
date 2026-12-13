"""Tests for `person_ua_postcode`: the code by city name, noise stripping, apostrophe variants (offline).

The directory is module data and makes no outbound requests: what is checked is
name parsing, normalization, and the promise "an unknown city — an empty string,
not an invented code".
"""
import re
import sys

import pytest

import person_.person_ua_postcode as postcode_module
from person_.person_ua_postcode import PERSON_UA_POSTCODES, person_ua_postcode


# ————— directory lookup —————

def test_known_cities_return_main_post_office():
    """Major cities get their five digits, including a two-word name and an apostrophe key."""
    for city, code in (('Київ', '01001'), ('Львів', '79000'), ('Харків', '61000'),
                       ('Кривий Ріг', '50000'), ("Кам'янець-Подільський", '32300'),
                       ('Буча', '08292')):
        assert person_ua_postcode(city) == code, city


def test_case_and_surrounding_spaces_do_not_matter():
    """Case and surrounding spaces — the same five digits; Latin script is foreign — empty."""
    assert person_ua_postcode('київ') == '01001'
    assert person_ua_postcode('  КРИВИЙ РІГ  ') == '50000'
    assert person_ua_postcode('Kyiv') == ''


def test_city_prefix_words_are_stripped():
    """«м.», «смт», «с.», «сел.» are noise that does not affect the code lookup."""
    for city, code in (('м. Львів', '79000'), ('м.Львів', '79000'), ('м. Київ', '01001'),
                       ('смт Бровари', '07400'), ('смт. Бровари', '07400'),
                       ('с. Рівне', '33000'), ('сел. Луцьк', '43000')):
        assert person_ua_postcode(city) == code, city


def test_parenthetical_district_is_dropped():
    """A trailing parenthesized district is noise too; with a prefix it still returns the code."""
    assert person_ua_postcode('Київ (центр)') == '01001'
    assert person_ua_postcode('Львів (Шевченківський р-н)') == '79000'
    assert person_ua_postcode('м. Київ (Оболонський)') == '01001'


def test_apostrophe_variants_are_unified():
    """`'`, `’`, `ʼ` and backtick are the same name: «Кам'янське» is always found."""
    for apostrophe in ("'", '\u2019', '\u02BC', '`'):
        assert person_ua_postcode(f'Кам{apostrophe}янське') == '51900', apostrophe


def test_unknown_or_blank_city_returns_empty_string():
    """An unknown city, an empty string and None — empty, not an invented code."""
    assert person_ua_postcode('Мала Вільшанка') == ''
    assert person_ua_postcode('') == ''
    assert person_ua_postcode(None) == ''
    assert person_ua_postcode('12345') == ''


def test_reference_table_is_five_digit_and_normalized():
    """Directory data: every value is five digits, every key lowercase and unframed."""
    assert len(PERSON_UA_POSTCODES) >= 50
    assert all(re.fullmatch(r'\d{5}', code) for code in PERSON_UA_POSTCODES.values())
    assert all(key == key.strip() == key.lower() for key in PERSON_UA_POSTCODES)


def test_every_reference_city_round_trips_with_and_without_prefix():
    """Every directory key is found plain and with «м.» — the noise stripping breaks none."""
    for city, code in PERSON_UA_POSTCODES.items():
        assert person_ua_postcode(city) == code, city
        assert person_ua_postcode(f'м. {city}') == code, city


def test_uppercase_prefix_word_is_stripped_too():
    """«М. Львів» is the same Львів as «м. Львів»: uppercase exports are common."""
    assert person_ua_postcode('М. Львів') == '79000'


# ————— CLI —————

def test_cli_prints_code_or_unknown_word(monkeypatch, capsys):
    """CLI per city: "city: code" or "city: unknown", exit code 0."""
    monkeypatch.setattr(sys, 'argv', ['person_.person_ua_postcode', 'Київ', 'Мала Вільшанка'])
    assert postcode_module._main() == 0
    assert capsys.readouterr().out.splitlines() == \
        ['Київ: 01001', 'Мала Вільшанка: unknown']
