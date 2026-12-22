"""
Transliteration and multilingual text values.

Search: transliteration of cyrillic to latin, multilingual text value by language, kmu 55 translit table
Documentation: i18n_text

`i18n_translit` — the table of Cabinet of Ministers resolution No. 55 of
27.01.2010 «Про впорядкування транслітерації українського алфавіту латиницею»
(zakon.rada.gov.ua/laws/show/55-2010-п): mandatory for proper names in
documents, ASCII only without diacritics. The translation resolvers are about
storage: values sit as JSON dictionaries keyed by language codes.
"""
import argparse
import json
import re

# A translation value: a JSON dictionary where ALL keys are language codes ('ru', 'en', 'uk'...).
# Ordinary JSON values (filters like {"user_id": ...}) do not pass this condition.
_LANG_CODE = re.compile(r'^[a-z]{2}(-[a-zA-Z]{2})?$')


def i18n_text_resolve(value, language: str):
    """
    Resolve a multilingual value: if value is a string holding a JSON dictionary of
    translations {"ru": "...", "en": "..."}, return the translation for `language`
    (fallback: the dictionary's first language). Any other value comes back as is.

    Search: pick a translation from a json dict of languages, resolve a multilingual value by language, translate the stored ru and en translations in one value

    """
    if not isinstance(value, str):
        return value

    text = value.strip()
    if not (text.startswith('{') and text.endswith('}')):
        return value

    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return value

    if not isinstance(data, dict) or not data:
        return value

    if not all(isinstance(k, str) and _LANG_CODE.match(k) for k in data.keys()):
        return value

    resolved = data.get(language)
    if resolved is None:
        resolved = next(iter(data.values()))
    return resolved


def i18n_languages_parse(languages: str) -> list[str]:
    """Parse a language list from a comma-separated string: `'ru, en'` → `['ru', 'en']`, empty → `['ru']`.

    Search: parse a comma separated language list, 'ru, en' to a list of codes, default language when the list is empty
    """
    result = [x.strip().lower() for x in str(languages or '').split(',') if x.strip()]
    return result or ['ru']


# The KMU No. 55 table: letter -> Latin. Multi-letter matches
# (ж, х, ц, ч, ш, щ) are fixed digraphs; only the first letter carries case.
I18N_LATIN = {  # cyrillic-key: transliteration table, the key is the letter itself
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'h', 'ґ': 'g', 'д': 'd', 'е': 'e',
    'ж': 'zh', 'з': 'z', 'и': 'y', 'і': 'i', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch',
}

# Є/Ї/Й/Ю/Я: at the start of a word and in other positions the spellings differ
# (Єнакієве — Yenakiieve, Гаєвич — Haievych).
# cyrillic-key: transliteration table, the key is the letter itself
I18N_INITIAL = {'є': 'ye', 'ї': 'yi', 'й': 'y', 'ю': 'yu', 'я': 'ya'}
# cyrillic-key: transliteration table, the key is the letter itself
I18N_JOINED = {'є': 'ie', 'ї': 'i', 'й': 'i', 'ю': 'iu', 'я': 'ia'}

# The soft sign and the apostrophe are dropped in Latin — but they do not break a
# word either: after them comes the joined form (Знам'янка — Znamianka). Three kinds
# of apostrophe: typographic, ASCII and modifier.
I18N_DROPPED = 'ь\'’ʼ'


def i18n_translit(text: str) -> str:
    """
    Transliterate Ukrainian text into Latin per the KMU No. 55 (2010) table.

    Search: transliterate ukrainian to latin by kmu 55, official passport transliteration table, ukrainian name to latin letters

    Letters map one to one; Є/Ї/Й/Ю/Я have two forms: initial (Ye, Yi, Y,
    Yu, Ya) and joined (ie, i, i, iu, ia). A word is a run of letters: any
    non-transliterable symbol starts a new word, the soft sign and the
    apostrophe do not. Latin, digits and punctuation pass through as is, and
    upper case is kept (МІСТО — MISTO).

    Args:
        text: arbitrary text; Ukrainian letters are transliterated, the rest is a mirror.

    Returns:
        A string of pure ASCII wherever there was Cyrillic text.
    """
    out = []
    in_word = False
    for i, ch in enumerate(text):
        low = ch.casefold()
        if low in I18N_DROPPED:
            continue
        if low in I18N_LATIN:
            form = I18N_LATIN[low]
        elif not in_word and low in I18N_INITIAL:
            form = I18N_INITIAL[low]
        elif low in I18N_JOINED:
            form = I18N_JOINED[low]
        else:
            out.append(ch)
            in_word = False
            continue
        if ch.isupper():
            # an uppercase inside ALL CAPS (the next letter is uppercase too) makes the
            # whole digraph uppercase: 'Ш'+'Е' is SH, not Sh; at a normal word's start — only the first
            nxt = text[i + 1:i + 2]
            form = form.upper() if nxt.isupper() else form[:1].upper() + form[1:]
        out.append(form)
        in_word = True
    return ''.join(out)


def i18n_translit_cyr(text: str) -> str:
    """
    Transliterate Cyrillic into Latin by a simple table: letter for letter.

    Search: transliterate cyrillic letter for letter, simple latin translit of any cyrillic text, russian or ukrainian words in ascii

    ⚠ **This is not `i18n_translit`, and they must not substitute for each other.**
    The difference is not in quality but in purpose, and it shows on ordinary words:

    | Word | `i18n_translit` (KMU) | `i18n_translit_cyr` |
    |------|----------------------|---------------------|
    | Юрій  | Yurii                | Yuriy               |
    | Знання| Znannia              | Znannya             |
    | Хвиля | Khvylia              | Khvilya             |

    `i18n_translit` is the **official Ukrainian** spelling (KMU No. 55): mandatory
    for names in documents, it knows a letter's position in the word and does not
    cover Russian letters at all. Here — a **position-independent table for all of
    Cyrillic**, including the Russian `ы`, `э`, `ъ`, `ё`: it is needed wherever
    text is turned into a **stable identifier** — an agent name, a slug, a key.

    Hence the main property: **this function must not change.** Records are created
    from its output and later looked up by name; changing a letter means failing to
    find the old record and creating a second one next to it. Need another spelling
    — take another function, do not edit this table.

    The soft and hard signs are dropped, the first letter's case is kept, and
    non-Cyrillic passes through as a mirror.
    """
    return str(text or '').translate(_I18N_CYR_MAP)


# A "letter for letter" table for all of Cyrillic: both the Ukrainian і/ї/є/ґ and the
# Russian ы/э/ъ/ё. Uppercase pairs are given explicitly, not via `.capitalize()`: for
# щ→shch an automatic capital would give "SHCH" or "Shch" depending on how you count —
# and already-created identifiers depend on this table.
_I18N_CYR = {  # cyrillic-key: transliteration table, the key is the letter itself
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'zh',
    'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o',
    'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'kh', 'ц': 'ts',
    'ч': 'ch', 'ш': 'sh', 'щ': 'shch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu',
    'я': 'ya',
    'А': 'A', 'Б': 'B', 'В': 'V', 'Г': 'G', 'Д': 'D', 'Е': 'E', 'Ё': 'Yo', 'Ж': 'Zh',
    'З': 'Z', 'И': 'I', 'Й': 'Y', 'К': 'K', 'Л': 'L', 'М': 'M', 'Н': 'N', 'О': 'O',
    'П': 'P', 'Р': 'R', 'С': 'S', 'Т': 'T', 'У': 'U', 'Ф': 'F', 'Х': 'Kh', 'Ц': 'Ts',
    'Ч': 'Ch', 'Ш': 'Sh', 'Щ': 'Shch', 'Ъ': '', 'Ы': 'Y', 'Ь': '', 'Э': 'E', 'Ю': 'Yu',
    'Я': 'Ya',
    'і': 'i', 'І': 'I', 'ї': 'yi', 'Ї': 'Yi', 'є': 'ye', 'Є': 'Ye', 'ґ': 'g', 'Ґ': 'G',
}

_I18N_CYR_MAP = str.maketrans(_I18N_CYR)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Transliterate Cyrillic into Latin.',
        epilog='i18n Гетьман Сагайдачний')
    parser.add_argument('text', nargs='+', help='words to transliterate')
    parser.add_argument('--cyr', action='store_true',
                        help='the simple all-Cyrillic table instead of KMU No. 55 '
                             '(for identifiers, not for documents)')
    args = parser.parse_args()
    text = ' '.join(args.text)
    print(i18n_translit_cyr(text) if args.cyr else i18n_translit(text))
