"""Tests for `person_ua`: gender agreement, the female surname rule, repeatability via rand — offline.

Randomness is replaced with a seeded `random.Random` or a receiver with a fixed surname:
the reference lists are live, and the module needs no network, files or other machinery.
"""
import random
import re
import sys

import clacoto_tools.person.person_ua as ua_module
from clacoto_tools.person.person_ua import (
    PERSON_UA_FIRST_F,
    PERSON_UA_FIRST_M,
    PERSON_UA_LAST,
    person_ua_name,
    person_ua_surname_female,
)

CLI_LINE = re.compile(r'^[А-ЯІЇЄҐ][\w’\']* [А-ЯІЇЄҐ][\w’\']*  \((m|f)\)$')


# ————— gender agreement —————

def test_male_gender_takes_male_names_and_untouched_surname():
    """Male gender: a name from the male list, the surname — as in the reference, unchanged."""
    rand = random.Random(42)
    for _ in range(30):
        person = person_ua_name('m', rand)
        assert person['gender'] == 'm'
        assert person['first'] in PERSON_UA_FIRST_M
        assert person['last'] in PERSON_UA_LAST


def test_female_gender_takes_female_names_and_female_surname():
    """Female gender: a name from the female list, the surname — exactly what the rule gives."""
    rand = random.Random(42)
    for _ in range(30):
        person = person_ua_name('f', rand)
        assert person['gender'] == 'f'
        assert person['first'] in PERSON_UA_FIRST_F
        # the same surname run through the rule once more does not change (the female form is stable)
        assert person_ua_surname_female(person['last']) == person['last']


def test_female_form_applies_to_every_surname_in_reference():
    """For every reference surname the generator yields exactly what the rule gives."""
    for last in PERSON_UA_LAST:
        male = person_ua_name('m', _FixedLastRand(last))
        female = person_ua_name('f', _FixedLastRand(last))
        assert male['last'] == last
        assert female['last'] == person_ua_surname_female(last), last


def test_gender_adjective_surnames_lose_masculine_ending():
    """Gendered surnames for a woman cannot stay on `-ський`, `-цький`, `-ий`."""
    for last in PERSON_UA_LAST:
        if person_ua_surname_female(last) != last:      # only those that have a gendered form
            assert not person_ua_name('f', _FixedLastRand(last))['last'] \
                .endswith(('ський', 'цький', 'зький', 'ий', 'ій')), last


def test_unrecognised_gender_falls_back_to_coin():
    """A gender other than «m»/«f» — a coin flip; over 40 flips both come up."""
    rand = random.Random(42)
    seen = set()
    for _ in range(40):
        person = person_ua_name('ж', rand)
        assert person['gender'] in ('m', 'f')
        assert (person['first'] in PERSON_UA_FIRST_M) == (person['gender'] == 'm')
        seen.add(person['gender'])
    assert seen == {'m', 'f'}


def test_explicit_gender_survives_any_randomness():
    """An explicit gender is not overridden by the coin: 20 flips — still the same sex."""
    rand = random.Random(7)
    assert {person_ua_name('f', rand)['gender'] for _ in range(20)} == {'f'}
    assert {person_ua_name('m', rand)['gender'] for _ in range(20)} == {'m'}


def test_same_seed_replays_the_same_people():
    """Two `Random(7)` give literally the same names — the variety check accounts for this."""
    rand = random.Random(7)
    first = [person_ua_name(rand=rand) for _ in range(10)]
    rand = random.Random(7)
    second = [person_ua_name(rand=rand) for _ in range(10)]
    assert first == second
    assert len({(p['first'], p['last']) for p in first}) > 1


def test_without_rand_returns_a_consistent_person():
    """A call with no arguments at all — the same invariants: sex, name list, surname form."""
    person = person_ua_name()
    assert person['gender'] in ('m', 'f')
    assert person['first'] in (PERSON_UA_FIRST_M if person['gender'] == 'm' else PERSON_UA_FIRST_F)
    assert person_ua_surname_female(person['last']) == person['last'] or person['gender'] == 'm'


# ————— the female surname form —————

def test_adjective_surnames_take_feminine_rule():
    """Every long ending before the short `-ий`: «Левицький» → «Левицька», not «Левицьй»."""
    for male, female in (('Левицький', 'Левицька'), ('Терлецький', 'Терлецька'),
                         ('Бондаревський', 'Бондаревська'), ('Вишневський', 'Вишневська'),
                         ('Козький', 'Козька'), ('Чорний', 'Чорна'),
                         ('Безверхій', 'Безверхя'), ('Малий', 'Мала')):
        assert person_ua_surname_female(male) == female, male


def test_indeclinable_surnames_returned_unchanged():
    """`-енко`, `-ук`, noun surnames do not change by gender — that is a property of the language."""
    for last in ('Шевченко', 'Ковальчук', 'Мороз', 'Гуменюк', 'Жук', 'Цимбал', 'Сорока'):
        assert person_ua_surname_female(last) == last, last


def test_surname_female_tolerates_blanks_and_spaces():
    """Emptiness, None and framing spaces do not break the rule."""
    assert person_ua_surname_female('') == ''
    assert person_ua_surname_female(None) == ''
    assert person_ua_surname_female('  Чорний  ') == 'Чорна'


# ————— the reference lists —————

def test_first_name_lists_are_disjoint_and_well_formed():
    """A name does not live in both genders at once; each entry — "capital + lowercase"."""
    assert len(set(PERSON_UA_FIRST_M)) == len(PERSON_UA_FIRST_M)
    assert len(set(PERSON_UA_FIRST_F)) == len(PERSON_UA_FIRST_F)
    assert not set(PERSON_UA_FIRST_M) & set(PERSON_UA_FIRST_F)
    for name in PERSON_UA_FIRST_M + PERSON_UA_FIRST_F + PERSON_UA_LAST:
        assert name == name.strip() and name[0].isupper() and name[1:].islower(), name


def test_last_names_are_stored_masculine():
    """The reference stores the male form: female endings cannot be in it."""
    assert len(set(PERSON_UA_LAST)) == len(PERSON_UA_LAST)
    assert not [last for last in PERSON_UA_LAST if last.endswith(('ська', 'цька', 'зька'))]


# ————— CLI —————

def test_cli_prints_requested_count_of_names(monkeypatch, capsys):
    """CLI: `count` lines of the form «Ім'я Прізвище  (m|f)», return code 0."""
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.person.person_ua', '5'])
    assert ua_module._main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 5
    for line in lines:
        assert CLI_LINE.match(line), line


def test_cli_zero_count_still_prints_one_name(monkeypatch, capsys):
    """`max(1, count)`: zero — one line, not empty output."""
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.person.person_ua', '0'])
    ua_module._main()
    assert len(capsys.readouterr().out.splitlines()) == 1


def test_cli_gender_flag_and_seed_replay(monkeypatch, capsys):
    """`--gender f --seed …`: female lines only, and the same seed — the same output."""
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.person.person_ua', '4', '--gender', 'f', '--seed', '123'])
    ua_module._main()
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4
    for line in lines:
        assert line.endswith('  (f)'), line
        surname = line.split()[1]
        assert not surname.endswith(('ський', 'цький', 'зький', 'ий', 'ій')), surname
    ua_module._main()
    assert capsys.readouterr().out.splitlines() == lines


# ————— stand-ins —————


class _FixedLastRand:
    """Randomness with a swap: the surname — the given one, the rest — the list's first element."""

    def __init__(self, last):
        self.last = last

    def choice(self, seq):
        return self.last if seq is PERSON_UA_LAST else seq[0]
