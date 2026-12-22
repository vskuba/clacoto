"""Country number: a canon like +380XXXXXXXXX, the operator code in one place,
with a generator of plausible Ukrainian numbers alongside.

Search: phone number canonical form, operator code from a number, plausible ukrainian mobile generation
Documentation: phone_country

Numbers are read everywhere — a Telegram subscriber, an order card, a table
export — and each place needs the same canon and the same operator code. Keeping
the parsing per project means two tables that silently drifted apart within a
month. Here they are one: a project knows WHERE to store the number, and what it
looks like canonically lives here. There is one country for now, Ukraine; foreign
numbers also get a canon, just without a code.
"""
import argparse
import random

from clacoto_tools.json_.json_out import json_out

# Ukrainian mobile: 12 digits with +380, the operator code is digits 3-4.
PHONE_UA_COUNTRY = '380'

# Ukrainian mobile operator codes (the numbering plan). The generator takes them
# only from here: landline (`044` Kyiv, `056` Dnipro) and service (`0800`) numbers
# look alien in a delivery order — they expect a mobile there.
PHONE_UA_OPERATORS = (
    '039', '050', '063', '066', '067', '068', '073', '075', '077', '091',
    '092', '093', '094', '095', '096', '097', '098', '099',
)


def phone_parse(raw: str) -> dict:
    """Normalize a number to canon and extract the operator code; raises nothing.

    Search: normalize a phone number to canon, extract the operator code from a number, parse a phone from a contact or export

    Accepts anything: with spaces and dashes, `+380…` and local `0XX…` — whatever
    digits survive becomes the number. A foreign country also gets a canon
    (`+998…`, `+47…`), but no code from the Ukrainian table.

    Args:
        raw: the number as it arrived — from a contact, a chat, an export.

    Returns:
        {'phone': the '+…' canon; empty when no digit survived, the string was not
        a number; 'operator_code': '0XX' for Ukrainian, empty for foreign
        countries; 'valid': whether this is a Ukrainian mobile (exactly +380 and
        12 digits) — a foreign number is canonical but not valid; whether to store
        it is the caller's call, here it is only described}.
    """
    digits = ''.join(c for c in str(raw) if c.isdigit())
    if len(digits) == 10 and digits.startswith('0'):
        digits = PHONE_UA_COUNTRY + digits[1:]   # local form '067…' -> '38067…'
    ua = digits.startswith(PHONE_UA_COUNTRY) and len(digits) == 12
    return {'phone': f'+{digits}' if digits else '',
            'operator_code': f'0{digits[3:5]}' if ua else '',
            'valid': ua}


def phone_ua_make(rand: random.Random = None) -> str:
    """Generate a plausible Ukrainian mobile — canonical +380… with a real
    operator code.

    Search: generate a plausible ukrainian number, random +380 mobile with a real operator code, fake buyer phone for a test batch

    Needed where the number is not read from a subscriber but created: a buyer
    reserve, a test batch. Same shape `phone_parse` would return for a real
    number: 12 digits, a code from the numbering-plan table, seven random
    subscriber digits.

    ⚠ Uniqueness is the caller's business: the space is 1.8 × 10⁸ numbers, and in
    a batch of thousands a repeat is unlikely but possible. Deduplicate on insert,
    here at the call site, not inside the generator.

    Args:
        rand: the randomness source; tests pass their own for reproducibility.

    Returns:
        str: the number in canon, like '+380671234567'.
    """
    rand = rand or random
    code = rand.choice(PHONE_UA_OPERATORS)
    tail = ''.join(str(rand.randrange(10)) for _ in range(7))

    return f'+{PHONE_UA_COUNTRY}{code[1:]}{tail}'


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Number to canon plus operator code: parses what came in.')
    p.add_argument('phone', nargs='*', help='numbers as-is: +380…, 0…, with dashes')
    p.add_argument('--make', type=int, default=0,
                   help='generate N plausible Ukrainian numbers instead of parsing')
    ns = p.parse_args()

    if ns.make:
        print(json_out([phone_ua_make() for _ in range(ns.make)]))
    else:
        print(json_out([phone_parse(raw) for raw in ns.phone]))
