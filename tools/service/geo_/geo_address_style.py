"""One-line addresses — the way a person writes them in an order form.

The task looks like "glue street, house and flat together", and in that form
it is solved in one line. The trouble is the mail one again (`email_make.md`):
one line gives **uniformity**, and uniformity shows at once. Five hundred
orders like `вул. Теремська, 12, кв. 45` differ only in digits and read like
a list made by a script.

Living people write differently — each in their own way:

```
вул. Теремська, 12, кв. 45      ← the most common form
Теремська 12/45
вулиця Теремська, буд. 12, кв. 45
м. Київ, вул. Теремська 12, кв 45
вул.Теремська, 12, кв.45
Теремська, 12, кв. 45
```

The module uses exactly the forms met in the wild and mixes them at random.
What changes in them:

| What | Variants |
|-----|----------|
| street type | `вул.` · `вулиця` · `вул` · dropped entirely |
| comma after the street | yes · no |
| word before the house | none · `буд.` · `б.` |
| flat | `кв. 45` · `кв.45` · `кв 45` · `/45` · `, 45` · `квартира 45` |
| city at the start | none · `Київ, ` · `м. Київ, ` |
| space after the dot | `вул. Х` · `вул.Х` |

## ⚠⚠ The shares are not uniform, and that is the point

A uniform pick of six forms is as much a generator tell as a single form: in
a live feed "вул. Теремська, 12, кв. 45" shows up ten times as often as
"Теремська 12/45". The table weights are tuned to this and must not be evened.

## ⚠⚠ The city in the line — RARELY

The shop form has a separate "Місто" field, and a city in the address line
duplicates it. People still write it sometimes — hence the small share
(`GEO_ADDRESS_STYLE_CITY`), neither zero nor a third.

## ⚠ Streets with the type at the end are left alone

"Андріївський узвіз", "Паркова алея" — the type stands after the name there,
and it must not be moved (`geo_osm_address_street` knows the same rule). Such
streets go as they are; only the rest changes.

## ⚠ Why `rand` is an argument, not a global `random`

Diversity is checked by counting: "two hundred addresses gave so many
different forms". Such a check needs repeatable randomness, or the test
passes and fails by turns. The same rule as in `email_` and `person_ua`.
"""

import random
import re

# How a person writes the street type. ⚠ Shares are not uniform: the dotted
# abbreviation is what half of browsers fill in from autocomplete.
GEO_ADDRESS_STYLE_KINDS = (
    ('short', 58),    # вул. Теремська
    ('none', 20),     # Теремська
    ('long', 14),     # вулиця Теремська
    ('bare', 8),      # вул Теремська
)

# The full form of each abbreviation — for the `long` variant.
# cyrillic-key: street-type abbreviations are language data, not code names
GEO_ADDRESS_STYLE_LONG = {
    'вул.': 'вулиця', 'просп.': 'проспект', 'пров.': 'провулок',
    'бульв.': 'бульвар', 'пл.': 'площа', 'наб.': 'набережна',
    'туп.': 'тупик',
}

# Types that stand AFTER the name in Ukrainian: do not move them.
GEO_ADDRESS_STYLE_TAIL_KINDS = ('узвіз', 'алея', 'дорога', 'шосе')

# What separates the street from the house.
GEO_ADDRESS_STYLE_HOUSE = (
    (', ', 72),       # вул. Теремська, 12
    (' ', 28),        # вул. Теремська 12
)

# A word before the house number. Empty is the usual case.
GEO_ADDRESS_STYLE_HOUSE_WORD = (
    ('', 86), ('буд. ', 9), ('б. ', 5),
)

# How the flat is written. ⚠ `/45` and `, 45` are wordless forms: written
# when there is one field and little room.
GEO_ADDRESS_STYLE_FLAT = (
    (', кв. {flat}', 54),
    (', кв.{flat}', 14),
    (', кв {flat}', 11),
    ('/{flat}', 8),
    (', {flat}', 7),
    (', квартира {flat}', 4),
    (' кв. {flat}', 2),
)

# How the city is written, when it is written. See the header — rare.
GEO_ADDRESS_STYLE_CITY_FORMS = (
    ('{city}, ', 62), ('м. {city}, ', 38),
)

# The share of addresses where the city was written in the line anyway.
GEO_ADDRESS_STYLE_CITY = 0.12

# The share where the space after the abbreviation is forgotten: «вул.Теремська».
GEO_ADDRESS_STYLE_TIGHT = 0.09


def geo_address_style(street: str, house: str, flat: str = '', city: str = '',
                      rand: random.Random = None) -> str:
    """Build the address in one line — in one of the living written forms.

    Args:
        street: the street in canonical form, as the
            `geo_osm_address_street` returns it: "вул. Теремська".
        house: the house number — "12", "6-В", "53/80".
        flat: the flat number; empty — a private house, no flat at all.
        city: the city; lands in the line rarely (see the header) — empty
            means "never write it".
        rand: `random.Random` for repeatability; `None` — plain chance.

    Returns:
        The finished line for the "Адреса 1" field. An empty street or house
        — an empty line: nothing to build from.

    ⚠⚠ Called ONCE per card, and the result is recorded. Call it twice on
    the same house and you get two different lines — and the person would
    see one thing in the report and another in the shop.

    ⚠ The examples below set a seed, so the written form is predictable.
    Without it the same house gives different lines — that is the point.

    >>> geo_address_style('вул. Теремська', '12', '45', 'Київ',
    ...                   random.Random(3))
    'Київ, вул. Теремська, 12, кв.45'
    >>> geo_address_style('вул. Миру', '7', '', '', random.Random(11))
    'вул. Миру 7'
    >>> geo_address_style('вул. Теремська', '12', '45', '', random.Random(2))
    'вул Теремська 12, кв. 45'
    >>> geo_address_style('', '12', '45')
    ''
    """
    rand = rand or random
    street, house = str(street or '').strip(), str(house or '').strip()
    if not street or not house:
        return ''

    whole = _style_street(street, rand)
    whole += _pick(GEO_ADDRESS_STYLE_HOUSE, rand)
    whole += _pick(GEO_ADDRESS_STYLE_HOUSE_WORD, rand) + house

    if flat:
        # ⚠⚠ The slash form ("12/45") does not suit a house whose number
        # already has a slash: "53/80" is a building number, and "53/80/45"
        # reads as a typo, not a flat. Such houses get worded forms.
        forms = GEO_ADDRESS_STYLE_FLAT
        if '/' in house:
            forms = tuple((one, weight) for one, weight in forms
                          if not one.startswith('/'))

        whole += _pick(forms, rand).format(flat=flat)

    if city and rand.random() < GEO_ADDRESS_STYLE_CITY:
        whole = _pick(GEO_ADDRESS_STYLE_CITY_FORMS, rand).format(city=city) \
            + whole

    return whole


# ── implementation details ──────────────────────────────────────────────────────

def _style_street(street: str, rand: random.Random) -> str:
    """The street in one of the written forms: with type, without, in full word.

    ⚠ A street whose type stands at the end ("Андріївський узвіз") comes back
    as is: moving it ruins it, dropping the type turns it into a surname.
    """
    low = street.lower()
    if any(mark in low for mark in GEO_ADDRESS_STYLE_TAIL_KINDS):
        return street

    found = re.match(r'^([а-яіїєґ]+\.)\s*(.+)$', street, re.IGNORECASE)
    if not found:
        return street

    short, name = found.group(1), found.group(2).strip()
    shape = _pick(GEO_ADDRESS_STYLE_KINDS, rand)

    if shape == 'none':
        return name
    if shape == 'long':
        return f'{GEO_ADDRESS_STYLE_LONG.get(short, short)} {name}'
    if shape == 'bare':
        return f'{short.rstrip(".")} {name}'

    # ⚠ A missing space is not a code typo but how people type in a hurry.
    gap = '' if rand.random() < GEO_ADDRESS_STYLE_TIGHT else ' '

    return f'{short}{gap}{name}'


def _pick(weighted, rand: random.Random):
    """A random element of `((value, weight), …)` honoring the weights."""
    values = [value for value, _ in weighted]
    weights = [weight for _, weight in weighted]

    return rand.choices(values, weights=weights, k=1)[0]
