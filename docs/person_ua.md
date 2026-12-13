# Person UA — Ukrainian first and last names as they are written in orders

> Lists gathered from someone else's sources are half-filled with names by first names:
> nicks (`A.V.PRTT`), initials (`S·Z`), foreign alphabets, just `@`. An order to
> a Ukrainian store never has such, and there is nothing to fix this with by cleaning: a last name in
> the source is most often absent at all.

## 1. Why

The module answers exactly the question "what is the name": a first and a last name, agreeing
in gender, from a directory of live Ukrainian names. It does not touch a phone, an address and the
rest — neighboring data stays whatever it was.

`email_make.md` is built the same way: not "glue a string", but "look like a real one".
The difference is in the price of an error — a list that gives itself away is useless entirely.

## 2. How to call

```bash
PYTHONPATH=.clacoto/core python3 -m person_.person_ua 10 --gender f --seed 7
```

| Function | Contract |
|---------|----------|
| `person_ua_name(gender='', rand=None) -> dict` | `{'first', 'last', 'gender'}`; an empty `gender` — a coin flip |
| `person_ua_surname_female(last) -> str` | a last name's feminine form; an indeclinable one — as is |

```python
from person_.person_ua import person_ua_name

person = person_ua_name()          # {'first': 'Олена', 'last': 'Левицька', 'gender': 'f'}
```

## 3. ⚠⚠ The gender agrees, otherwise it gives itself away at once

"Олена Чорний" is not the generator's slip, but a **sign** of a generator: a person does not
introduce themselves like that, and one such line is enough for a list to stop being counted
as real.

The first names are divided by gender, and a last name with a gender form receives it:

| Ending | Masculine | Feminine |
|-----------|---------|---------|
| `-цький` | Левицький | Левицька |
| `-ський` | Вишневський | Вишневська |
| `-ий` | Чорний | Чорна |
| `-ій` | Крайній | Крайня |

⚠ Last names ending in `-енко`, `-ук`, `-чук`, `-ко` **do not change by gender at all** —
"Коваленко" and "Ковальчук" are identical for a man and a woman. That is a property of the language, not
a simplification of the module: assigning them a feminine ending means making the same error
from the other side.

⚠ The order of rules in `PERSON_UA_FEMALE_RULES` is significant: long endings go
earlier than short ones. Otherwise `-цький` would be caught by the `-ий` rule and give "Левицьа".

## 4. ⚠ The gender comes back as the third field

Not for beauty: by it the caller decides how to address in a letter and what
ending to put in their own form. Deriving the gender back out of a finished name
would mean raising a second directory of names — and diverging from the first.

## 5. Why `rand` is an argument, not a global `random`

Diversity is checked by a count: "out of two hundred names came so many different ones".
Such a check needs a repeatable source of randomness, otherwise the test passes
then does not. You passed `random.Random(42)` — you got the same set; you did not pass one — an ordinary
random. The rule is shared with `email_` (`email_make.md`, §5).

## 6. What is not here

**Patronymics.** An internet order does not ask for one: the platform's form asks for a first and a
last name, and a third field would produce filling of the wrong form.

**Other languages.** The module is named `person_ua` exactly for this reason: a directory of names is
knowledge about a country, and hiding it behind an "universal" name means promising what
does not exist. Should a neighboring country be needed — `person_pl.py` will lie nearby, not
a `locale` parameter of this one.

**Links with a phone and an email.** A name does not know whose it is: a number arrives from its own
source, an email address is built by `email_make` out of this very name. Each answers for
its own, and any of the three can be substituted separately.