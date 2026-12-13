"""A Ukrainian city's postal code — a directory, not an invention.

The question is narrow: the shop form wants a postal code and the address has
none. A map has it for not every building (`addr:postcode` in OSM is set for one
in thirty), and asking there is futile — it answers rarely.

## ⚠⚠ An invented postal code is worse than an empty field

`12345` does not exist at all, and `01001` in Kharkiv means Kyiv — both look
filled in, so neither raises a question until the parcel goes to the wrong
place. An unknown city returns an **empty string**: let whoever knows the
region decide.

## ⚠ There are no streets here deliberately

A street generator used to live here and was removed: an invented street gives
itself away with one glance at a map — it is not in the city, or it is but has no
such house number, or the house is there but it is a school. Real addresses come from
OpenStreetMap (`geo_/geo_osm_address.py`); what remains here is exactly the
piece the map does not give.
"""

import argparse
import re

# City post codes. ⚠⚠ The city's main post office, not "any from the city": this
# is the code a person writes when they do not remember their exact one, and it is
# also in half of live orders.
#
# cyrillic-key: city names are directory data, not code identifiers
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

# ⚠ What to strip from the name before looking: «м.», «смт», parenthesized
# districts. The directory does not grow from it, but hits rise noticeably. The
# prefix strips case-insensitively: uppercase exports («М. Львів») are common.
PERSON_UA_POSTCODE_NOISE = re.compile(
    r'^\s*(?:м\.|смт\.?|с\.|сел\.)\s*|\s*\(.*?\)\s*$', re.IGNORECASE)


def person_ua_postcode(city: str) -> str:
    """The city's postal code; an unknown city — an empty string.

    Args:
        city: the name however it came: «Київ», «м. Київ», «київ», «Київ (центр)».

    Returns:
        Five digits as a string, or `''`.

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
        description='A Ukrainian city postal code.')
    parser.add_argument('city', nargs='+', help='the city (several allowed)')
    args = parser.parse_args()

    for city in args.city:
        print(f'{city}: {person_ua_postcode(city) or "unknown"}')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
