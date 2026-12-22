"""A Ukrainian city's postcode — a reference, not an invention.

Search: ukrainian city postcode table, postal code by city name, form asks for a postcode and the address has none
Documentation: person_ua

The question is narrow: the shop form demands a postcode, and the address has none. The
map has it for not every house (`addr:postcode` is set on one in thirty in OSM), and
asking there is useless — it answers rarely.

## ⚠⚠ An invented postcode is worse than an empty field

`12345` does not exist at all, and `01001` in Kharkiv means Kyiv — both look filled in,
which is why no one questions them until the parcel goes somewhere else. An unknown
city returns **an empty string**: let whoever knows the region decide.

## ⚠ There are no streets here on purpose

A street generator was here and was removed: an invented street gives itself away with
one glance at the map — it does not exist in this city, or it exists but no house with
that number, or the house exists but it is a school. Real addresses come from
OpenStreetMap (`geo_/geo_osm_address.py`), and what remains here is exactly the piece
the map does not give.
"""

import argparse
import re

# City postcodes. ⚠⚠ The city's main post office, not "any from the city": this is the
# postcode a person writes when they do not remember their exact one, and it sits in
# half of live orders.
#
# cyrillic-key: city names are reference data, not code names
PERSON_UA_POSTCODES = {
    'київ': '01001', 'харків': '61000', 'одеса': '65000', 'дніпро': '49000',
    'донецьк': '83000', 'запоріжжя': '69000', 'львів': '79000',
    'кривий ріг': '50000', 'миколаїв': '54000', 'маріуполь': '87500',
    'луганськ': '91000', 'вінниця': '21000', 'херсон': '73000',
    'полтава': '36000', 'чернігів': '14000', 'черкаси': '18000',
    'житомир': '10000', 'суми': '40000', 'хмельницький': '29000',
    'чернівці': '58000', 'рівне': '33000', 'кропивницький': '25000',
    'івано-франківськ': '76000', 'тернопіль': '46000', 'луцьк': '43000',
    'ужгород': '88000', 'кременчук': '39600', "кам'янське": '51900',
    'біла церква': '09100', 'краматорськ': '84300', 'мелітополь': '72300',
    'нікополь': '53200', 'бердянськ': '71100', 'павлоград': '51400',
    'сєвєродонецьк': '93400', 'лисичанськ': '93100', 'бровари': '07400',
    'мукачево': '89600', 'бердичів': '13300', 'ірпінь': '08200',
    'умань': '20300', 'ковель': '45000', 'дрогобич': '82100',
    'калуш': '77300', 'коломия': '78200', 'стрий': '82400',
    'шостка': '41100', 'конотоп': '41600', 'ніжин': '16600',
    "кам'янець-подільський": '32300', 'новомосковськ': '51200',
    'вишневе': '08132', 'буча': '08292', 'вишгород': '07300',
    'бориспіль': '08300', 'фастів': '08500', 'обухів': '08700',
}

# ⚠ What to strip from the name before looking it up: "м.", "смт", parenthesized
# districts. The reference does not grow from this, yet hits are clearly more. The
# prefix comes off case-insensitively: uppercase dumps ("М. Львів") are not rare.
PERSON_UA_POSTCODE_NOISE = re.compile(
    r'^\s*(?:м\.|смт\.?|с\.|сел\.)\s*|\s*\(.*?\)\s*$', re.IGNORECASE)


def person_ua_postcode(city: str) -> str:
    """The city postcode; an unknown city — an empty string.

    Search: postcode of a ukrainian city, five digit postal code by city, unknown city postcode empty

    Args:
        city: the name in any shape: «Київ», «м. Київ», «київ», «Київ (центр)».

    Returns:
        Five digits as a string, or `''.

    >>> person_ua_postcode('м. Львів')
    '79000'
    >>> person_ua_postcode("Кам'янець-Подільський")
    '32300'
    >>> person_ua_postcode('Мала Вільшанка')
    ''
    """
    name = PERSON_UA_POSTCODE_NOISE.sub('', str(city or '')).strip().lower()
    name = name.replace('’', "'").replace('ʼ', "'").replace('`', "'")

    return PERSON_UA_POSTCODES.get(name, '')


def _main() -> int:
    parser = argparse.ArgumentParser(
        prog='python -m person_.person_ua_postcode',
        description='Postcode of a Ukrainian city.')
    parser.add_argument('city', nargs='+', help='city (several allowed)')
    args = parser.parse_args()

    for city in args.city:
        print(f'{city}: {person_ua_postcode(city) or "unknown"}')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
