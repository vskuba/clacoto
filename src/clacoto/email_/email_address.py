"""A mail address from a person's name — the way people actually create them.

Search: email address from a person's name, mail addresses that do not look generated, name shapes for mailbox local part

The task looks like "glue a name to a domain", and in that form it is one line.
The trouble is that one line gives **sameness**, and sameness shows at once: five
hundred addresses like `ivan.petrov7@gmail.com` differ only in a digit and read
like a list made by a script.

People create mail differently: some with one name, some with a dot, some with
an initial, some add a year, some do not. This module uses exactly the shapes
that occur in the wild and mixes them at random.

## ⚠⚠ A trailing underscore in the package name is mandatory

`email` is **a standard-library module**. A package without the underscore would
override it for the whole process: `import email.mime` after such neighbors
lands somewhere else, and it breaks not here but at whoever sends mail. Same rule
as `queue_` and `mysql_` (`code_rules.md`, §1).

## ⚠ Why `rand` is an argument, not the global `random`

Variety is checked by counting: "a hundred names produced so many distinct
shapes". Such a check needs a reproducible randomness source, otherwise the test
passes and fails by turn. Pass `random.Random(42)` — get the same set; pass
nothing — plain randomness.

## What is not here

Checking that an address **exists**. The module is about how an address looks,
not about whether mail arrives: delivery is the business of `mail_box.py` and
the mail server.
"""
import argparse
import random
import re

from clacoto.i18n_.i18n_ import i18n_translit_cyr

# Local-part shapes — what sits left of the at sign. Shares are tuned to how
# live lists look: name-dot-surname is the commonest, "surname first" clearly
# rarer.
#
# ⚠ The single-name shape (`ivan`) is needed but rare: short addresses were taken
# long ago, and a person creating mail today almost always adds something to the
# name. Rate it like the rest and the list starts looking old.
EMAIL_ADDRESS_SHAPES = (
    ('first.last', 22), ('firstlast', 16), ('first_last', 10),
    ('flast', 10), ('f.last', 9), ('first', 8), ('last.first', 6),
    ('lastfirst', 5), ('first-last', 4), ('first.l', 4), ('lastf', 3),
)

# How digits get added to a name. Empty means none at all; that is the commonest
# case for live addresses with a surname, and it is exactly what generators forget.
EMAIL_ADDRESS_TAILS = (
    ('', 34), ('digits', 26), ('year', 22), ('year2', 10), ('number', 8),
)

# The same without the empty variant — for a single-name address (see
# `email_address_local`). Built from the main table rather than a second weight set: two
# tables would drift at the first edit of shares.
EMAIL_ADDRESS_TAILS_FORCED = tuple((kind, weight) for kind, weight in EMAIL_ADDRESS_TAILS if kind)

# The separator before digits: usually there is none.
EMAIL_ADDRESS_TAIL_SEPARATORS = (('', 74), ('.', 13), ('_', 13))

# Birth years of an adult buyer. Not "any year": `ivan1932` looks like an error,
# not mail.
EMAIL_ADDRESS_YEAR_FROM = 1972
EMAIL_ADDRESS_YEAR_TO = 2006

# The local-part ceiling. RFC formally allows 64, but people never have addresses
# longer than thirty characters — generators do.
EMAIL_ADDRESS_LOCAL_MAX = 30


def email_address_from_name(first: str = '', last: str = '', domains=(), taken=(),
                            rand: random.Random = None) -> str:
    """Build a mail address from a first and last name.

    Search: build an email address from first and last name, address with a domain avoiding collisions, plausible mailbox for a person

    Args:
        first: the first name — Cyrillic or Latin, any case.
        last: the surname; when empty the address is built from the first name alone.
        domains: the domains. A mapping `{domain: weight}` — the weight sets the
            share of output; a plain list — all equal. When empty an empty string
            comes back: the module will not invent a domain for the caller.
        taken: addresses already taken. A collision is rebuilt with different
            digits — up to ten tries, then handed back as is.
        rand: the randomness source; tests pass their own (see the header).

    Returns:
        The address as a string, or an **empty string** if the name yielded no
        Latin letter at all (emoji, only punctuation) or no domains were given.

    ⚠ An empty string is not a refusal but an answer: names in collected bases
    can be anything, and a whole run must not crash on them. The caller counts
    the skips and reports them as a number.
    """
    rand = rand or random
    weighted = _domains_weighted(domains)
    if not weighted:
        return ''

    name, surname = email_address_latin(first), email_address_latin(last)
    if not name and not surname:
        return ''

    busy = set(taken or ())
    for _ in range(10):
        local = email_address_local(name, surname, rand)
        if not local:
            return ''
        domain = _pick(weighted, rand)
        address = f'{local}@{domain}'
        if address not in busy:
            return address

    return address


def email_address_local(first: str, last: str = '', rand: random.Random = None) -> str:
    """The left side of the address: a name shape plus, sometimes, digits.

    Search: local part of an address from a name, name shape with digits without domain, mailbox left side only

    The name and surname are expected **already Latin** (`email_address_latin`): a
    separate function so the caller can take just the shape, without a domain.

    ⚠ With no surname the shapes holding it drop out on their own: `flast` without
    a surname would give one letter, `last.first` — a name with a stray leading
    dot. Symmetric for an empty first name: the bare `first` shape would yield an
    empty local part.
    """
    rand = rand or random
    shapes = EMAIL_ADDRESS_SHAPES if last else (('first', 1),)
    if not first:
        # The same logic as for "no surname", only mirrored: a shape that lives on
        # the first name alone is empty without it — dropped before the draw.
        shapes = tuple(shape for shape in shapes if shape[0] != 'first')
        if not shapes:
            return ''
    local = _shape_apply(_pick(shapes, rand), first, last)
    if not local:
        return ''

    # ⚠⚠ A bare name without a distinguisher is never taken — it is SOMEONE
    # ELSE'S. `sergey@example.com` and `anton@example.net` were claimed two decades ago,
    # and a person creating a box today cannot get either on any big domain. So a
    # single-name shape must have a tail: its empty `EMAIL_ADDRESS_TAILS` variant is dropped.
    #
    # ⚠ The tell is the match with the name itself, not the shape drawn: `first`
    # arrives both from the shape list and from the "no surname" branch, so what
    # is checked is the result, not the road to it.
    tails = EMAIL_ADDRESS_TAILS if local != first else EMAIL_ADDRESS_TAILS_FORCED
    tail = _tail_make(_pick(tails, rand), rand)
    if tail:
        local += _pick(EMAIL_ADDRESS_TAIL_SEPARATORS, rand) + tail

    # Two separators in a row and separators at the edges never occur in live
    # boxes, yet they can be built: `v..petrov` out of an empty surname and a dot.
    local = re.sub(r'[._-]{2,}', lambda m: m.group(0)[0], local).strip('._-')

    return local[:EMAIL_ADDRESS_LOCAL_MAX].strip('._-')


def email_address_latin(text: str) -> str:
    """The name fit for an address: lowercase Latin, nothing else.

    Search: transliterate a name to latin for an address, lowercase latin name, drop emoji and cyrillic from name

    Cyrillic goes through the common-layer transliteration (`i18n_translit_cyr` —
    letter for letter, exactly what an identifier needs). Anything that is not a
    Latin letter is dropped: collected bases hold names with emoji, dots and
    brackets, and none of that may ride into the address.

    ⚠ Digits are dropped too, although the address allows them: `anna95` in the
    "name" field is not part of a name but the tail of someone's nickname, and
    repeating it in the address would betray the source.
    """
    latin = i18n_translit_cyr(str(text or '')).lower()

    return re.sub(r'[^a-z]', '', latin)


# ── deprecated names — the old `email_.email_` API answers here, warn-once ──────
# CyberAi and other consumers still import `email_make`/`email_local`/`email_latin` and the
# `EMAIL_*` constants from `email_.email_`; the module path folds to `email_.email_address`
# and these rebinds keep the old names working. Registered in clacoto_alias.CLACOTO_ALIASES.

email_make = email_address_from_name
email_local = email_address_local
email_latin = email_address_latin
EMAIL_SHAPES = EMAIL_ADDRESS_SHAPES
EMAIL_TAILS = EMAIL_ADDRESS_TAILS
EMAIL_TAILS_FORCED = EMAIL_ADDRESS_TAILS_FORCED
EMAIL_TAIL_SEPARATORS = EMAIL_ADDRESS_TAIL_SEPARATORS
EMAIL_YEAR_FROM = EMAIL_ADDRESS_YEAR_FROM
EMAIL_YEAR_TO = EMAIL_ADDRESS_YEAR_TO
EMAIL_LOCAL_MAX = EMAIL_ADDRESS_LOCAL_MAX


# ── implementation details ────────────────────────────────────────────────────

def _domains_weighted(domains) -> tuple:
    """Domains to the common shape `((domain, weight), …)`; empty gives an empty tuple."""
    if not domains:
        return ()
    if isinstance(domains, dict):
        return tuple((str(name), max(1, int(weight)))
                     for name, weight in domains.items() if name)

    return tuple((str(name), 1) for name in domains if name)


def _pick(weighted, rand: random.Random):
    """A random element of `((value, weight), …)`, honoring the weights."""
    values = [value for value, _ in weighted]
    weights = [weight for _, weight in weighted]

    return rand.choices(values, weights=weights, k=1)[0]


def _shape_apply(shape: str, first: str, last: str) -> str:
    """The local-part shape by its name — no digits and no domain."""
    parts = {
        'first': first,
        'first.last': f'{first}.{last}',
        'firstlast': f'{first}{last}',
        'first_last': f'{first}_{last}',
        'first-last': f'{first}-{last}',
        'flast': f'{first[:1]}{last}',
        'f.last': f'{first[:1]}.{last}',
        'first.l': f'{first}.{last[:1]}',
        'lastf': f'{last}{first[:1]}',
        'last.first': f'{last}.{first}',
        'lastfirst': f'{last}{first}',
    }

    return parts.get(shape, first)


def _tail_make(kind: str, rand: random.Random) -> str:
    """The digit tail of the chosen kind; `''` — no tail."""
    if kind == 'digits':
        return str(rand.randint(1, 999))
    if kind == 'year':
        return str(rand.randint(EMAIL_ADDRESS_YEAR_FROM, EMAIL_ADDRESS_YEAR_TO))
    if kind == 'year2':
        return f'{rand.randint(EMAIL_ADDRESS_YEAR_FROM, EMAIL_ADDRESS_YEAR_TO) % 100:02d}'
    if kind == 'number':
        return str(rand.randint(1, 9))

    return ''


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        prog='python3 -m email_.email_address',
        description='Mail address from a name: shapes and domains mixed.')
    parser.add_argument('first', help='the name (Cyrillic or Latin)')
    parser.add_argument('last', nargs='?', default='', help='the surname')
    parser.add_argument('--domains', default='gmail.com,ukr.net,i.ua',
                        help='domains comma-separated; "domain:weight" sets the share')
    parser.add_argument('-n', '--count', type=int, default=1,
                        help='how many addresses to show')
    parser.add_argument('--seed', type=int, default=0,
                        help='randomness seed for a reproducible answer')
    args = parser.parse_args()

    shelf = {}
    for item in args.domains.split(','):
        name, _, weight = item.strip().partition(':')
        if name:
            shelf[name] = int(weight) if weight.isdigit() else 1

    dice = random.Random(args.seed) if args.seed else random
    made = []
    for _ in range(max(1, args.count)):
        made.append(email_address_from_name(args.first, args.last, shelf, made, dice))
    print('\n'.join(made))
