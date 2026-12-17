"""Tests for `email_.email_address`: name -> address — offline, on a seeded random.

There is no mail or network here: name shapes, tails, domain weights — pure
logic. Randomness is passed as an argument (`rand=Random(seed)`) — answers are
reproducible, and the output does not depend on what the global `random` says.
"""
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto.email_.email_address as mod
from clacoto.email_.email_address import (
    EMAIL_ADDRESS_TAILS, EMAIL_ADDRESS_TAILS_FORCED, EMAIL_ADDRESS_YEAR_FROM,
    EMAIL_ADDRESS_YEAR_TO, email_address_latin, email_address_local, email_address_from_name,
)

REPO = Path(__file__).resolve().parents[3]

# The tail: one separator (usually empty) and up to four digits — the year is the longest.
TAIL = r'(?:[._-]?\d{1,4})?'


# ————— name transliteration —————

def test_latin_keeps_letters_and_drops_the_rest():
    """Lowercase, Latin; spaces, brackets and digits from the "name" field — out."""
    assert email_address_latin('Anna 95 :)') == 'anna'
    assert email_address_latin('anna95') == 'anna'      # digits are not part of a name but the tail of someone's nickname
    assert email_address_latin('IVAN') == 'ivan'
    assert email_address_latin('') == '' and email_address_latin(None) == '' and email_address_latin(2007) == ''


def test_cyrillic_goes_through_common_table():
    """Cyrillic goes through the common-layer transliteration, letter for letter (table `i18n_translit_cyr`).."""
    assert email_address_latin('Василь') == 'vasil'     # ь is dropped
    assert email_address_latin('Пупкин') == 'pupkin'
    assert email_address_latin('Юрій') == 'yuriy'       # Ukrainian і/й
    assert email_address_latin('Хвиля') == 'khvilya'
    assert email_address_latin('Щука') == 'shchuka'
    assert email_address_latin('Ёлка') == 'yolka'       # Russian ё


# ————— the left side of the address —————

def test_local_shape_stays_a_clean_address():
    """Any shape: only `[a-z0-9._-]`, never empty, no two separators in a row."""
    for seed in range(150):
        local = email_address_local('ivan', 'petrov', random.Random(seed))
        assert local and local == local.lower()
        assert re.fullmatch(r'[a-z0-9]([a-z0-9._-]*[a-z0-9])?', local), local
        assert not re.search(r'[._-]{2}', local), local            # `v..petrov` does not occur among people
        assert len(local) <= mod.EMAIL_ADDRESS_LOCAL_MAX, local


def test_all_declared_shapes_show_up_and_only_them():
    """Over 200 draws nearly all shapes are covered, and none falls out of the list."""
    families = _families('ivan', 'petrov')
    seen = _seen_families((email_address_local('ivan', 'petrov', random.Random(seed))
                           for seed in range(200)), families)
    assert len(seen) >= 8, seen   # the weights are such that two or three could miss 200 draws


def test_bare_first_name_always_gets_a_tail():
    """⚠ A bare name without a distinguisher is not an address but someone else's box: a tail is always mandatory."""
    for seed in range(200):
        local = email_address_local('sergey', '', random.Random(seed))
        assert local != 'sergey', seed
        assert re.fullmatch(r'sergey[._-]?\d{1,4}', local), local


def test_bare_shape_from_the_full_list_gets_a_tail_too():
    """The `first` shape from the full list — same case: the tell is "matched the name", not the road."""
    for seed in range(200):
        assert email_address_local('ivan', 'petrov', random.Random(seed)) != 'ivan', seed


def test_local_is_truncated_at_the_cap():
    """A name past the ceiling is cut at `EMAIL_ADDRESS_LOCAL_MAX` — and without a trailing separator."""
    for seed in range(20):
        assert email_address_local('a' * 40, '', random.Random(seed)) == 'a' * 30


def test_empty_names_give_empty_local():
    assert email_address_local('', '') == ''
    assert email_address_local(email_address_latin('🔥'), email_address_latin('💧')) == ''


def test_shape_apply_maps_every_declared_shape():
    """Every shape in `EMAIL_ADDRESS_SHAPES` builds by its own pattern; an unknown one — the bare name."""
    got = {shape: mod._shape_apply(shape, 'ivan', 'petrov') for shape, _ in mod.EMAIL_ADDRESS_SHAPES}
    assert got == {
        'first': 'ivan', 'first.last': 'ivan.petrov', 'firstlast': 'ivanpetrov',
        'first_last': 'ivan_petrov', 'flast': 'ipetrov', 'f.last': 'i.petrov',
        'last.first': 'petrov.ivan', 'lastfirst': 'petrovivan', 'first-last': 'ivan-petrov',
        'first.l': 'ivan.p', 'lastf': 'petrovi',
    }
    assert mod._shape_apply('who-knows', 'ivan', 'petrov') == 'ivan'


def test_forced_tails_drop_only_the_empty_variant():
    """The "tail forced" table derives from the main one — weights cannot drift apart."""
    assert tuple(k for k, _ in EMAIL_ADDRESS_TAILS_FORCED) == tuple(k for k, _ in EMAIL_ADDRESS_TAILS if k)


# ————— digit tails —————

def test_tail_kinds_stay_in_declared_bands():
    """The year comes from adult years, `year2` is always exactly two digits (leading zero kept), the rest by range."""
    for seed in range(60):
        dice = random.Random(seed)
        assert EMAIL_ADDRESS_YEAR_FROM <= int(mod._tail_make('year', dice)) <= EMAIL_ADDRESS_YEAR_TO
        assert re.fullmatch(r'\d{2}', mod._tail_make('year2', dice))
        assert 1 <= int(mod._tail_make('digits', dice)) <= 999
        assert 1 <= int(mod._tail_make('number', dice)) <= 9
        assert mod._tail_make('', dice) == ''


def test_year_two_keeps_the_leading_zero():
    """2000 -> `00`, not `0`: two characters — and the bucket reads `ivan00@`."""
    assert mod._tail_make('year2', _Fixed(2000)) == '00'
    assert mod._tail_make('year', _Fixed(2000)) == '2000'


# ————— the whole address —————

def test_make_composes_local_and_domain():
    """Right — a domain from those given, left — a shape from the list; nothing foreign."""
    fam = _families('ivan', 'petrov')
    pattern = '|'.join(f'(?:{p}@gmail\\.com|{p}@ukr\\.net)' for p in fam.values())
    for seed in range(60):
        address = email_address_from_name('ivan', 'petrov', {'gmail.com': 2, 'ukr.net': 1},
                             [], random.Random(seed))
        assert re.fullmatch(pattern, address), address


def test_make_without_domains_is_empty():
    """Domains are never invented: empty input — empty output."""
    assert email_address_from_name('ivan', 'petrov', [], rand=random.Random(1)) == ''
    assert email_address_from_name('ivan', 'petrov', {'': 3}, rand=random.Random(1)) == ''


def test_make_with_untransliterable_name_is_empty():
    """A name without a single Latin letter yields no address — and that is an answer, not a refusal."""
    assert email_address_from_name('🔥💧', '', ['gmail.com'], rand=random.Random(3)) == ''


def test_make_is_repeatable_with_a_seed():
    """The same seed — the same set; different seeds — not one address for all."""
    one = [email_address_from_name('иван', 'петров', {'gmail.com': 2, 'ukr.net': 1},
                      [], random.Random(7)) for _ in range(4)]
    assert one[0] == one[1] == one[2] == one[3]
    spread = {email_address_from_name('иван', 'петров', ['gmail.com', 'ukr.net'], [], random.Random(s))
              for s in range(40)}
    assert len(spread) >= 2


def test_domain_weights_shift_the_share():
    """A dict `{domain: weight}` sets the share of output; a list — equal shares (see `email_address_from_name`).."""
    counts = {'bulk.com': 0, 'rare.com': 0}
    for seed in range(400):
        _, _, domain = email_address_from_name('bob', 'ross', {'bulk.com': 19, 'rare.com': 1},
                                 [], random.Random(seed)).partition('@')
        counts[domain] += 1
    assert counts['bulk.com'] >= counts['rare.com'] * 5 and counts['rare.com'] >= 1


def test_domains_weighted_normalizes_input():
    """Empty domain names are out, weight is never below one; a list — all at weight 1."""
    assert mod._domains_weighted({'': 5, 'a.com': 0}) == (('a.com', 1),)
    assert mod._domains_weighted(['x.com', '']) == (('x.com', 1),)
    assert mod._domains_weighted({}) == () and mod._domains_weighted([]) == ()


def test_cyrillic_input_arrives_transliterated():
    """"Вася Пупкин" gives an address from the `vasya`/`pupkin` shapes, not the source letters."""
    fam = _families('vasya', 'pupkin')
    _seen_families((email_address_from_name('Вася', 'Пупкин', ['gmail.com'], [], random.Random(seed))
                    .partition('@')[0] for seed in range(120)), fam)


def test_taken_address_is_retried_until_free(monkeypatch):
    """A taken collision retries; the address is handed back once it reaches a free one."""
    gives = iter(['dup', 'dup', 'fresh'])
    monkeypatch.setattr(mod, 'email_address_local', lambda first, last, rand=None: next(gives))

    assert email_address_from_name('ivan', 'petrov', ['x.com'], {'dup@x.com'}, random.Random(0)) == 'fresh@x.com'


def test_taken_exhaustion_returns_the_last_try(monkeypatch):
    """Ten tries and the address goes back as is: a name is never paid for with an empty string."""
    calls = []

    def always(first, last, rand=None):
        calls.append(first)
        return 'same'

    monkeypatch.setattr(mod, 'email_address_local', always)

    assert email_address_from_name('ivan', 'petrov', ['x.com'], {'same@x.com'}, random.Random(0)) == 'same@x.com'
    assert len(calls) == 10   # exactly the promised try ceiling


def test_surname_alone_should_still_build_an_address():
    """The name is garbage, the surname carries the letters: an empty string would break the
    contract ("no Latin letter at all" — they came out of the surname). On some seeds
    the `first` shape over an empty name yields an empty local part, and `email_address_from_name`
    comes back with "" without retries."""
    made = [email_address_from_name('2007', 'Ivanov', ['gmail.com'], [], random.Random(seed))
            for seed in range(60)]
    assert all(made), [s for s, m in enumerate(made) if not m]


# ————— CLI —————

def test_cli_with_seed_repeats_the_same_batch():
    """`--seed` promises a reproducible answer: CLI output matches the same run in-process."""
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto.email_.email_address', 'Вася', 'Пупкин',
         '--domains', 'gmail.com', '-n', '3', '--seed', '5'],
        cwd=REPO, env={'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr

    dice, expected = random.Random(5), []
    for _ in range(3):
        expected.append(email_address_from_name('Вася', 'Пупкин', {'gmail.com': 1}, expected, dice))
    assert proc.stdout.strip().splitlines() == expected


# ————— the deprecated names answer —————


def test_old_email_names_alias_the_new():
    """The old email_.email_ module, functions and constants resolve to the new ones."""
    # COMPAT: the old path is imported on purpose — the alias finder must keep it answering.
    import clacoto.email_.email_ as old
    assert old is mod
    assert old.email_make is mod.email_address_from_name
    assert old.email_local is mod.email_address_local
    assert old.email_latin is mod.email_address_latin
    assert old.EMAIL_SHAPES == mod.EMAIL_ADDRESS_SHAPES
    assert old.EMAIL_TAILS == mod.EMAIL_ADDRESS_TAILS
    assert old.EMAIL_TAILS_FORCED == mod.EMAIL_ADDRESS_TAILS_FORCED
    assert old.EMAIL_TAIL_SEPARATORS == mod.EMAIL_ADDRESS_TAIL_SEPARATORS
    assert old.EMAIL_YEAR_FROM == mod.EMAIL_ADDRESS_YEAR_FROM
    assert old.EMAIL_YEAR_TO == mod.EMAIL_ADDRESS_YEAR_TO
    assert old.EMAIL_LOCAL_MAX == mod.EMAIL_ADDRESS_LOCAL_MAX


# ————— stand-ins —————

def _families(first: str, last: str) -> dict:
    """The local-part shape recognizer: one regex per shape in `EMAIL_ADDRESS_SHAPES`."""
    f, l = re.escape(first), re.escape(last)
    return {
        'first': fr'{f}{TAIL}',
        'first.last': fr'{f}\.{l}{TAIL}',
        'firstlast': fr'{f}{l}{TAIL}',
        'first_last': fr'{f}_{l}{TAIL}',
        'first-last': fr'{f}-{l}{TAIL}',
        'flast': fr'{f[:1]}{l}{TAIL}',
        'f.last': fr'{f[:1]}\.{l}{TAIL}',
        'first.l': fr'{f}\.{l[:1]}{TAIL}',
        'lastf': fr'{l}{f[:1]}{TAIL}',
        'last.first': fr'{l}\.{f}{TAIL}',
        'lastfirst': fr'{l}{f}{TAIL}',
    }


def _seen_families(locals_, families: dict) -> set:
    """Every local part must be recognized by at least one shape; returns the set of shapes."""
    seen = set()
    for local in locals_:
        hit = {name for name, pattern in families.items() if re.fullmatch(pattern, local)}
        assert hit, f'matches no declared shape: {local!r}'
        seen |= hit

    return seen


class _Fixed:
    """Randomness that always answers the same number — for checking the tail format."""

    def __init__(self, value: int):
        self.value = value

    def randint(self, low: int, high: int) -> int:
        return self.value
