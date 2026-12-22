# Person UA — a Ukrainian first name and surname, the way they are written in orders

> Lists gathered from outside sources are only half-filled with names: nicknames
> (`A.V.PRTT`), initials (`S·Z`), foreign alphabets, just `@`. An order for a Ukrainian
> shop never has this, and fixing it with cleaning has no lever: the surname in the
> source is most often missing altogether.

Search: plausible ukrainian name, first and last name by gender, ukrainian city postcode, name for an order form

<!-- pattern_lint: allow cyrillic — Ukrainian name and surname samples are the tool's data -->

## 1. Purpose

Generate or normalize Ukrainian first names and surnames the way orders write them. When a shop
form demands a postcode the address has none of, `person_ua_postcode` answers by city name from a
reference table — it stays silent rather than invents, because a made-up postcode is worse than
an empty field.

## 2. Commands

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.person.person_ua 10 --gender f --seed 7
```

## 3. How it works

### 3.1 Why

The module answers exactly the question "what is the name": a first name and surname,
agreed by gender, from a reference of living Ukrainian names. The phone, the address, and
the rest it does not touch — the neighboring data stays as it was.

`tool/email_address.md` is built the same way: not "glue a string", but "look like the real
thing". The difference is in the price of an error — a list that gives itself away is
useless entirely.

### 3.2 How to call it

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.person.person_ua 10 --gender f --seed 7
```

| Function | Contract |
|---------|----------|
| `person_ua_name(gender='', rand=None) -> dict` | `{'first', 'last', 'gender'}`; an empty `gender` — a coin toss |
| `person_ua_surname_female(last) -> str` | the feminine form of the surname; an indeclinable one — as is |

```python
from person_.person_ua import person_ua_name

person = person_ua_name()          # {'first': 'Олена', 'last': 'Левицька', 'gender': 'f'}
```

### 3.3 ⚠⚠ The gender is agreed, otherwise it gives itself away at once

"Олена Чорний" ("Olena Chornyi") is not a generator typo, it is a **sign** of a
generator: a person does not introduce themselves like that, and one such line is enough
for the list to stop being counted as real.

The names are split by gender, a surname with a gender form gets its:

| Ending | Masculine | Feminine |
|-----------|---------|---------|
| `-цький` | Левицький | Левицька |
| `-ський` | Вишневський | Вишневська |
| `-ий` | Чорний | Чорна |
| `-ій` | Крайній | Крайня |

⚠ Surnames on `-енко`, `-ук`, `-чук`, `-ко` **do not change by gender at all** — "Коваленко"
and "Ковальчук" are the same for a man and a woman. This is a property of the language, not
a simplification of the module: attaching a feminine ending to them would mean making the same
error from the other side.

⚠ The order of the rules in `PERSON_UA_FEMALE_RULES` matters: the long endings come before
the short ones. Otherwise `-цький` would be caught by the `-ий` rule and would give "Левицьа".

### 3.4 ⚠ The gender comes back as a third field

Not for beauty: by it the caller decides how to address the person in a letter and what
ending to set in its own form. Deriving the gender back from the finished name would mean
keeping a second reference of names — and diverging from the first.

### 3.5 Why `rand` is an argument, not a global `random`

The variety is checked by count: "on two hundred names that many distinct ones came out".
Such a check needs a repeatable source of randomness, otherwise the test passes sometimes and
fails sometimes. Passed `random.Random(42)` — got the same set; did not pass — an ordinary
random one. The rule is shared with `email_` (`tool/email_address.md`, §5).

### 3.6 What is not here

**The patronymic.** In an internet order it is not asked: the site's form asks for a first
name and surname, and a third field would give the filling of the wrong form.

**Other languages.** The module is named `person_ua` exactly for this: the name reference is
knowledge about a country, and hiding it behind a "universal" name means promising what is
not there. A neighboring country will be needed — `person_pl.py` will lie alongside, not a
`locale` parameter on this one.

**The link to the phone and the email.** The name does not know whose it is: the number comes
from its own source, the email address is built by `email_address_from_name` from this name. Each is
responsible for its own, and any of the three can be substituted separately.

## 4. Known problems

1. **The gender must be agreed.** "Олена Чорний" gives a generator away at once; the surname
   takes its feminine form.
2. **Surnames on `-енко`, `-ук`, `-чук`, `-ко` do not change by gender.**
3. **There is no patronymic** and no other language; the module is Ukrainian by name and by data.
4. **Pass `rand` for a repeatable check**; a global random makes a test pass sometimes.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1575fee9
person_ua     479e0e10  unverified
person_ua_postcode 15b0b148  unverified
-->
