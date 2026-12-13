"""Ukrainian first and last names — as people write them in orders.

Lists collected from foreign sources (Telegram, exports, parsing) are only half
filled with names: there are nicknames (`A.V.PRTT`), initials (`S·Z`), foreign
alphabets and plain `@`. An order to a Ukrainian shop never looks like that —
there it is "Олександр Коваленко" — and cleaning cannot fix it: the source
usually has no surname at all.

The module gives a gender-consistent first and last name from a directory of
living Ukrainian names. It touches no phone, address or anything else: it answers
exactly the question "what is the name", and neighboring data stays as it was.

## ⚠⚠ Gender is made consistent, or the generator gives itself away

"Олена Чорний" is not a generator typo but a generator signature. First names
are split by gender, and a surname with a gendered form (`-ський`, `-ий`) takes it
(`person_ua_surname_female`). Surnames on `-енко`, `-ук`, `-чук` do not change by
gender at all — that is a property of the language, not a simplification.

## ⚠ Why `rand` is an argument, not the global `random`

Variety is checked by counting: "two hundred names produced this many distinct
ones". Such a check needs a reproducible randomness source, otherwise the test
passes and fails by turn. Pass `random.Random(42)` — get the same set; pass
nothing — plain randomness. Same rule as in `email_` (`email_make.md`).

## What is not here

Patronymics. Online orders do not ask for one: the shop form wants a first and a
last name, and a third field would mean filling the wrong blank.
"""
import argparse
import random

# Male names. ⚠ Ukrainian forms, not Russian ones: the shop is Ukrainian, and
# «Алексей» among «Олексій» reads as a foreign line in the list. Order is
# arbitrary, no weights — names do not differ in frequency enough to depict it.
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

# Female names.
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

# Surnames. Stored in the male form; the female one comes from a rule (see the
# header). ⚠ The tilt toward `-енко` and `-ук` is deliberate: these are the
# commonest Ukrainian endings, and a list of rare ones would look invented.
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

# How the male surname form becomes female: ending -> ending.
# ⚠ Order matters — long endings are tried before short ones, or `-цький` would
# be caught by the `-ий` rule and produce nonsense out of «Левицький».
PERSON_UA_FEMALE_RULES = (
    ('цький', 'цька'), ('ський', 'ська'), ('зький', 'зька'),
    ('ий', 'а'), ('ій', 'я'),
)


def person_ua_name(gender: str = '', rand: random.Random = None) -> dict:
    """First name, last name and gender: `{'first': …, 'last': …, 'gender': 'm'|'f'}`.

    Args:
        gender: `'m'`, `'f'` or empty — then gender is a coin flip.
        rand: the randomness source; tests pass their own (see the header).

    ⚠ Gender comes back as a third field not for looks: the caller decides with it
    how to address the letter and which ending to use in its own form. Deriving it
    back from the name would mean keeping a second name directory.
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
    """The female form of a surname; ones that do not decline by gender come back as is.

    «Коваленко», «Ковальчук», «Мороз» are the same for men and women — a property
    of the language, not a gap. Only adjectival forms change: «Левицький» →
    «Левицька», «Чорний» → «Чорна».
    """
    clean = str(last or '').strip()
    for male, female in PERSON_UA_FEMALE_RULES:
        if clean.endswith(male):
            return clean[:-len(male)] + female

    return clean


def _main() -> int:
    parser = argparse.ArgumentParser(
        prog='python -m person_.person_ua',
        description='Gender-consistent Ukrainian first and last names.')
    parser.add_argument('count', nargs='?', type=int, default=10,
                        help='how many names to print')
    parser.add_argument('--gender', choices=('m', 'f'), default='',
                        help='male or female names only')
    parser.add_argument('--seed', type=int, default=0,
                        help='reproducible set')
    args = parser.parse_args()

    rand = random.Random(args.seed) if args.seed else None
    for _ in range(max(1, args.count)):
        person = person_ua_name(args.gender, rand)
        print(f'{person["first"]} {person["last"]}  ({person["gender"]})')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
