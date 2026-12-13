"""Tests for `geo_address_style`: one-line addresses — form variety, shares, exceptions.

Randomness is fed through `rand=random.Random(seed)`: the assertions hold
forever and do not depend on luck. No network, no files — pure line assembly.
"""
import collections
import random

from geo_.geo_address_style import geo_address_style


def _many(seeds, street='вул. Теремська', house='12', flat='45', city=''):
    """A line per seed — the same house, a different hand writing it."""
    return [geo_address_style(street, house, flat, city, random.Random(s))
            for s in range(seeds)]


# ————— empty arguments —————

def test_empty_street_or_house_gives_empty_line():
    """Nothing to build from — an empty line, not "вул. , 12" and no exception."""
    for street, house in (('', '12'), ('вул. Миру', ''), (None, '12'),
                          ('  ', '12'), ('вул. Миру', None)):
        assert geo_address_style(street, house, '45', 'Київ') == '', (street, house)


# ————— invariant parts of the line —————

def test_line_always_holds_name_and_number():
    """However the form changes, the street name and house stay in the line."""
    for line in _many(300, city='Київ'):
        assert 'Теремська' in line and '12' in line, line
        assert not line.startswith(',') and '  ' not in line, line


def test_flat_absent_when_not_given():
    """An empty flat — a private house: no "кв." and no flat number in the line."""
    for line in _many(200, 'вул. Миру', '7', ''):
        assert line.endswith('7'), line
        assert 'кв' not in line and '45' not in line, line


def test_house_with_slash_never_gets_slash_flat():
    """For house "53/80" the "/45" form is forbidden: "53/80/45" reads as a typo."""
    lines = _many(2000, 'вул. Кирилівська', '53/80', '45')
    assert all('53/80' in line for line in lines)
    assert not any('/45' in line for line in lines), 'the slash form when the house has a slash'
    assert all('45' in line for line in lines), 'the flat is still named'


# ————— streets with the type at the end —————

def test_tail_kind_street_is_not_touched():
    """"Андріївський узвіз" goes as is: the type after the name is not moved."""
    for street in ('Андріївський узвіз', 'Паркова алея', 'Поліська дорога'):
        for line in _many(60, street, '20', ''):
            assert line.startswith(street), (street, line)
            assert 'вул' not in line, (street, line)


# ————— variety and shares —————

def test_variety_on_many_addresses():
    """One house over 2000 seeds gives dozens of lines; the common form leads."""
    counter = collections.Counter(_many(2000))
    assert len(counter) >= 40, len(counter)
    assert counter.most_common(1)[0][0] == 'вул. Теремська, 12, кв. 45'
    # the rarest form cannot be common — else this is five equal shares, not a live spread
    assert counter.most_common(1)[0][1] > 2 * counter.most_common(2)[1][1]


def test_all_street_shapes_appear():
    """All four ways to write the street type appear in the stream."""
    lines = _many(2000)
    assert any(line.startswith('вул. Теремська') for line in lines)   # short
    assert any(line.startswith('вулиця Теремська') for line in lines)  # long
    assert any(line.startswith('вул Теремська') for line in lines)    # bare
    assert any(line.startswith('Теремська') for line in lines)        # none
    assert any('вул.Теремська' in line for line in lines)             # forgotten space


def test_long_shape_expands_abbreviation():
    """The `long` variant expands the abbreviation fully, not leaves it as is."""
    lines = _many(3000, 'просп. Перемоги', '9', '')
    assert any('проспект Перемоги' in line for line in lines)


def test_city_is_rare_but_both_forms_appear():
    """A city in the line is rare (neither zero nor a third); both forms appear."""
    lines = _many(2000, city='Київ')
    with_city = [line for line in lines if line.startswith(('Київ, ', 'м. Київ, '))]
    assert 0.03 < len(with_city) / len(lines) < 0.30, len(with_city) / len(lines)
    assert any(line.startswith('Київ, ') for line in with_city)
    assert any(line.startswith('м. Київ, ') for line in with_city)


def test_city_never_appears_when_not_given():
    """An empty city — "never write it": no city in the line under any seed."""
    for line in _many(500, city=''):
        assert 'Київ' not in line, line


# ————— repeatability —————

def test_same_seed_repeats_same_line():
    """`rand` is an argument for repeatability exactly: same seed, same line."""
    first = geo_address_style('вул. Теремська', '12', '45', 'Київ', random.Random(7))
    second = geo_address_style('вул. Теремська', '12', '45', 'Київ', random.Random(7))
    assert first == second


def test_docstring_examples_hold():
    """The docstring examples are a live contract: these seeds give these lines."""
    assert geo_address_style('вул. Теремська', '12', '45', 'Київ',
                             random.Random(3)) == 'Київ, вул. Теремська, 12, кв.45'
    assert geo_address_style('вул. Миру', '7', '', '',
                             random.Random(11)) == 'вул. Миру 7'
    assert geo_address_style('вул. Теремська', '12', '45', '',
                             random.Random(2)) == 'вул Теремська 12, кв. 45'
