"""A Ukrainian first and last name — the way people write them in orders.

Search: plausible ukrainian first and last name, generate a name agreeing in gender, order needs a real looking name
Documentation: person_ua

Lists gathered from other people's sources (Telegram, dumps, parsing) are half-filled
with names: there are nicknames (`A.V.PRTT`), initials (`S·Z`), foreign alphabets and
plain `@`. An order to a Ukrainian shop never looks like that — there it is
"Олександр Коваленко" — and cleaning cannot fix it: the source most often has no
surname at all.

The module gives a first and last name agreeing in gender, from a reference of live
Ukrainian names. It does not touch phone, address or anything else: it answers exactly
the question "what is the name", and the neighbouring data stays as it was.

## ⚠⚠ Gender agrees, otherwise it gives itself away at once

"Олена Чорний" is not a generator typo but a generator tell. First names are split by
gender, and a surname that has a gendered form (`-ський`, `-ий`) gets it
(`person_ua_surname_female`). Surnames on `-енко`, `-ук`, `-чук` do not change by
gender at all — that is a property of the language, not a shortcut.

## ⚠ Why `rand` is an argument, not a global `random`

Variety is checked by counting: "over two hundred names came out with so-many
different ones". Such a check needs a repeatable source of randomness, or the test
passes and fails by luck. Pass `random.Random(42)` — get the same set; pass nothing —
the ordinary case. The same rule as in `email_` (`clacoto-tools/docs/tool/email_address.md`).

## What is not here

The patronymic. An online order never asks for it: the platform's form wants a first
and a last name, and a third field would mean filling the wrong form.
"""
import argparse
import random

# Male first names. ⚠ Ukrainian forms, not Russian: the shop is Ukrainian, and
# «Алексей» among «Олексій» reads as a foreign line in the list. The order is
# arbitrary, no weights — no name differs in frequency enough to be worth faking.
PERSON_UA_FIRST_M = (
    'Олександр', 'Андрій', 'Сергій', 'Володимир', 'Дмитро', 'Максим',
    'Віталій', 'Юрій', 'Роман', 'Богдан', 'Артем', 'Ігор', 'Олег', 'Микола',
    'Віктор', 'Павло', 'Денис', 'Євген', 'Тарас', 'Василь', 'Руслан',
    'Станіслав', 'Антон', 'Валерій', 'Назар', 'Ярослав', 'Вадим',
    'Костянтин', 'Анатолій', 'Петро', 'Іван', 'Михайло', 'Степан',
    'Григорій', 'Леонід', 'Едуард', 'Святослав', 'Ростислав', 'Данило',
    'Марк', 'Арсен', 'Остап', 'Тимофій', 'Борис', 'Олексій', 'Віталь',
    'Мирослав', 'Любомир', 'Захар', 'Матвій', 'Платон', 'Роберт', 'Ілля',
    'Гліб', 'Марко', 'Юліан', 'Лев', 'Давид', 'Валентин', 'Герман',
)

# Female first names.
PERSON_UA_FIRST_F = (
    'Олена', 'Наталія', 'Тетяна', 'Ірина', 'Оксана', 'Марія', 'Анна', 'Юлія',
    'Світлана', 'Катерина', 'Вікторія', 'Людмила', 'Галина', 'Валентина',
    'Надія', 'Ольга', 'Інна', 'Алла', 'Лариса', 'Марина', 'Анастасія',
    'Дарина', 'Софія', 'Христина', 'Яна', 'Аліна', 'Богдана', 'Злата',
    'Віра', 'Любов', 'Зоя', 'Емілія', 'Мирослава', 'Соломія', 'Уляна',
    'Ліна', 'Руслана', 'Діана', 'Карина', 'Еліна', 'Олеся', 'Леся',
    'Вероніка', 'Поліна', 'Аліса', 'Маргарита', 'Юліана', 'Ніна', 'Раїса',
    'Лідія', 'Антоніна', 'Ганна', 'Жанна', 'Елеонора', 'Таїсія', 'Ярослава',
    'Мілана', 'Єлизавета', 'Варвара', 'Станіслава',
)

# Surnames. Stored in the male form; the female one comes from a rule (see the header).
# ⚠ The skew toward `-енко` and `-ук` is deliberate: these are the most frequent
# Ukrainian surname endings, and a list of only rare ones would look invented.
PERSON_UA_LAST = (
    'Шевченко', 'Коваленко', 'Бондаренко', 'Ткаченко', 'Кравченко', 'Олійник',
    'Шевчук', 'Поліщук', 'Бойко', 'Ковальчук', 'Коваль', 'Кравчук', 'Мельник',
    'Руденко', 'Марченко', 'Савченко', 'Петренко', 'Левченко', 'Мороз',
    'Лисенко', 'Сидоренко', 'Клименко', 'Романенко', 'Гончаренко',
    'Пономаренко', 'Василенко', 'Павленко', 'Ткачук', 'Козак', 'Мазур',
    'Гриценко', 'Литвиненко', 'Карпенко', 'Яковенко', 'Степаненко',
    'Гаврилюк', 'Захарченко', 'Іванченко', 'Білик', 'Зінченко', 'Корнієнко',
    'Лещенко', 'Науменко', 'Остапенко', 'Прокопенко', 'Радченко',
    'Тимошенко', 'Федоренко', 'Харченко', 'Юрченко', 'Яценко', 'Дорошенко',
    'Демченко', 'Власенко', 'Борисенко', 'Антоненко', 'Головко', 'Гуменюк',
    'Дяченко', 'Жук', 'Калініченко', 'Литвин', 'Макаренко', 'Назаренко',
    'Онищенко', 'Панченко', 'Савчук', 'Тарасенко', 'Фоменко', 'Хоменко',
    'Цимбал', 'Шульга', 'Щербак', 'Юрчук', 'Ященко', 'Бабенко', 'Вовк',
    'Горбач', 'Данилюк', 'Єременко', 'Журавель', 'Зубенко', 'Кулик',
    'Лукашенко', 'Міщенко', 'Нестеренко', 'Опанасенко', 'Пилипенко',
    'Рибак', 'Сорока', 'Тищенко', 'Ульянченко', 'Філоненко', 'Худенко',
    'Чумак', 'Шаповал', 'Щербина', 'Ющенко', 'Ярошенко', 'Безверхий',
    'Великий', 'Гладкий', 'Довгий', 'Кучерявий', 'Малий', 'Рудий', 'Сірий',
    'Тихий', 'Чорний', 'Білий', 'Бондаревський', 'Вишневський', 'Грушевський',
    'Зелінський', 'Калиновський', 'Левицький', 'Малиновський', 'Ольшанський',
    'Петровський', 'Садовський', 'Терлецький', 'Яворівський',
)

# How a male surname form becomes female: ending → ending.
# ⚠ The order matters — longer endings are checked before shorter ones, or `-цький`
# would be caught by the `-ий` rule and give «Левицька» out of «Левицьй».
PERSON_UA_FEMALE_RULES = (
    ('цький', 'цька'), ('ський', 'ська'), ('зький', 'зька'),
    ('ий', 'а'), ('ій', 'я'),
)


def person_ua_name(gender: str = '', rand: random.Random = None) -> dict:
    """A first name, a surname and a gender: `{'first': …, 'last': …, 'gender': 'm'|'f'}`.

    Search: random ukrainian name for an order, first name and surname by gender, plausible person name generator

    Args:
        gender: `'m'`, `'f'` or empty — then the gender is decided by a coin flip.
        rand: the source of randomness; tests need their own (see the header).

    ⚠ Gender comes back as a third field not for beauty: by it the caller decides how
    to address the person in a letter and which ending to put in its own form. Deriving
    it back from the name would mean keeping a second name reference.
    """
    rand = rand or random
    gender = gender if gender in ('m', 'f') else rand.choice(('m', 'f'))
    first = rand.choice(
        PERSON_UA_FIRST_M if gender == 'm' else PERSON_UA_FIRST_F)
    last = rand.choice(PERSON_UA_LAST)

    return {'first': first,
            'last': last if gender == 'm' else person_ua_surname_female(last),
            'gender': gender}


def person_ua_surname_female(last: str) -> str:
    """The female form of a surname; one that does not decline by gender returns as is.

    Search: female form of a ukrainian surname, decline a surname for a woman, surnames that do not decline

    «Коваленко», «Ковальчук», «Мороз» are the same for a man and a woman — that is a
    property of the language, not a shortfall. Only adjective forms change:
    «Левицький» → «Левицька», «Чорний» → «Чорна».
    """
    clean = str(last or '').strip()
    for male, female in PERSON_UA_FEMALE_RULES:
        if clean.endswith(male):
            return clean[:-len(male)] + female

    return clean


def _main() -> int:
    parser = argparse.ArgumentParser(
        prog='python -m person_.person_ua',
        description='Ukrainian first and last name, agreeing in gender.')
    parser.add_argument('count', nargs='?', type=int, default=10,
                        help='how many names to print')
    parser.add_argument('--gender', choices=('m', 'f'), default='',
                        help='male names only or female names only')
    parser.add_argument('--seed', type=int, default=0,
                        help='repeatable set')
    args = parser.parse_args()

    rand = random.Random(args.seed) if args.seed else None
    for _ in range(max(1, args.count)):
        person = person_ua_name(args.gender, rand)
        print(f'{person["first"]} {person["last"]}  ({person["gender"]})')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
