"""`i18n__test`: the translation resolver, the language list and two transliterations — pure logic, offline.

No network, no devices: the KMU No. 55 table and the "all Cyrillic" one are checked
with live examples from the law itself and golden alphabet strings (stability is
`i18n_translit_cyr`'s contract); translation JSON dictionaries — with text values
from the DB.
"""
import runpy
import sys
from pathlib import Path

# pytest slips this file's directory into sys.path, and `import i18n_` trips over
# the neighbouring `i18n_.py`; we lay the paths out the way the layer's own modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.i18n_.i18n_ as mod
from clacoto.i18n_.i18n_ import i18n_languages_parse, i18n_text_resolve, i18n_translit, i18n_translit_cyr


# ————— the multilingual-value resolver —————

def test_resolve_plain_values_pass_through():
    """A non-string and a string without JSON — the value as is; transliteration lives elsewhere."""
    for value in (None, 5, ['a'], {'en': 'x'}):
        assert i18n_text_resolve(value, 'ru') is value
    for text in ('Привет', 'plain {braces} text', 'a {"ru": "x"} b', '{broken json}'):
        assert i18n_text_resolve(text, 'ru') == text


def test_resolve_picks_requested_language():
    """A translation JSON dictionary — the requested language's translation, not the whole string."""
    value = '{"ru": "Привет", "en": "Hello", "tr": "Merhaba"}'
    assert i18n_text_resolve(value, 'en') == 'Hello'
    assert i18n_text_resolve(value, 'tr') == 'Merhaba'


def test_resolve_missing_language_takes_first():
    """Language absent from the dictionary — the fallback is the insert's first language, not an empty string."""
    value = '{"ru": "Привет", "en": "Hello"}'
    assert i18n_text_resolve(value, 'de') == 'Привет'
    assert i18n_text_resolve(value, None) == 'Привет'


def test_resolve_tolerates_surrounding_whitespace():
    """A DB value may carry newlines — recognition by the brackets after strip."""
    assert i18n_text_resolve(' {"ru": "а", "en": "b"} \n', 'en') == 'b'


@pytest.mark.parametrize('text', [
    '[1,2]',            # JSON, but not a dictionary
    '{}',               # an empty dictionary — not a translation
    '{"user_id": 5}',   # a filter value: the key is not a language code
    '{"a": 1}',         # even less so: a one-letter key
])
def test_resolve_json_that_is_not_translation_returned_as_is(text):
    """Ordinary JSON values do not qualify as a "translation dictionary" — the whole string stands."""
    assert i18n_text_resolve(text, 'ru') == text


def test_resolve_region_codes_count_as_languages():
    """`uk-UA` — a regional language code: both as a key and as a requested language."""
    value = '{"uk-UA": "x", "ru": "y"}'
    assert i18n_text_resolve(value, 'uk-UA') == 'x'
    assert i18n_text_resolve(value, 'en') == 'x'  # miss — the fallback is the first one


def test_resolve_non_string_translation_returned():
    """Any JSON-typed value resolves, not only a string."""
    assert i18n_text_resolve('{"ru": 5}', 'ru') == 5


def test_resolve_two_letter_filter_key_swallowed():
    """The price of the heuristic: any two-letter lowercase key is a "language code", `id` too.

    Not a bug but the cost of the "all keys are language codes" rule: the filter
    `{"id": 5}` inside a text value is indistinguishable from a translation
    dictionary. We pin it as is.
    """
    assert i18n_text_resolve('{"id": 5}', 'ru') == 5


# ————— the language list —————

def test_languages_split_strip_lowercase():
    """`'ru,EN '` → `['ru', 'en']`; order is kept, duplicates too."""
    assert i18n_languages_parse('ru,EN ') == ['ru', 'en']
    assert i18n_languages_parse('uk, en, ru') == ['uk', 'en', 'ru']
    assert i18n_languages_parse('ru,ru') == ['ru', 'ru']


@pytest.mark.parametrize('languages', ['', ' , ', None, '  '])
def test_languages_empty_falls_to_russian(languages):
    """Empty — `['ru']`: the resolver must get at least one language."""
    assert i18n_languages_parse(languages) == ['ru']


# ————— KMU No. 55 transliteration —————

@pytest.mark.parametrize('cyrl,latin', [
    ('Єнакієве', 'Yenakiieve'),      # live examples of the KMU No. 55 resolution
    ('Гаєвич', 'Haievych'),
    ('Кадиївка', 'Kadyivka'),
    ('Знам\'янка', 'Znamianka'),
    ('Гетьман Сагайдачний', 'Hetman Sahaidachnyi'),
    ('Київ', 'Kyiv'),
])
def test_translit_kmu55_official_examples(cyrl, latin):
    """Letter for letter per the law's table: digraphs, two forms, a dropped sign."""
    assert i18n_translit(cyrl) == latin


@pytest.mark.parametrize('cyrl,latin', [
    ('Ялта', 'Yalta'),               # the initial form — only at a word's start
    ('Йога', 'Yoha'),
    ('Їжа', 'Yizha'),
    ('Єдність', 'Yednist'),          # ь after a digraph? simply dropped
    ('Південно-Європейський', 'Pivdenno-Yevropeiskyi'),   # a hyphen starts a word
    ('ю я', 'yu ya'),                # a space is a boundary too, lowercase stays lowercase
    ('1ю', '1yu'),                   # a digit is a boundary, not a letter
])
def test_translit_initial_form_only_at_word_start(cyrl, latin):
    """Є/Ї/Й/Ю/Я → Ye/Yi/Y/Yu/Ya at a word's start and after separators."""
    assert i18n_translit(cyrl) == latin


@pytest.mark.parametrize('cyrl,latin', [
    ('Знання', 'Znannia'),           # я after a consonant — ia
    ('Хвиля', 'Khvylia'),
    ('з\'єднання', 'ziednannia'),    # the apostrophe does not split the word: є stays in the joined form
    ('Об\'єднання', 'Obiednannia'),
    ('Юрій', 'Yurii'),               # й inside a word — i, not y
])
def test_translit_joined_form_inside_word(cyrl, latin):
    """Inside a word the same letters → ie/i/i/iu/ia, regardless of the predecessor."""
    assert i18n_translit(cyrl) == latin


@pytest.mark.parametrize('apostrophe', ['\'', '’', 'ʼ'])
def test_translit_apostrophe_dropped_without_splitting_word(apostrophe):
    """Three kinds of apostrophe: the letter after it is not at a word start (Знам'янка)."""
    assert i18n_translit(f'Знам{apostrophe}янка') == 'Znamianka'


def test_translit_soft_sign_dropped():
    """The soft sign is dropped in Latin and does not split the word."""
    assert i18n_translit('Гетьман') == 'Hetman'
    assert i18n_translit('ь') == ''


def test_translit_digraph_capitals_and_mirror():
    """Digraphs with a leading capital; case is kept; non-Cyrillic is a mirror."""
    assert i18n_translit('Херсон') == 'Kherson'
    assert i18n_translit('Щорс') == 'Shchors'
    assert i18n_translit('Житло') == 'Zhytlo'
    assert i18n_translit('Ґудзик') == 'Gudzyk'   # ґ — g, not h
    assert i18n_translit('МІСТО') == 'MISTO'
    assert i18n_translit('Lviv-123!') == 'Lviv-123!'
    assert i18n_translit('Ы') == 'Ы'              # the KMU table does not cover Russian letters
    assert i18n_translit('') == ''


def test_translit_word_boundaries():
    """A dot and a hyphen start a new word: after them comes the initial form."""
    assert i18n_translit('м.Юрій') == 'm.Yurii'
    assert i18n_translit('А-Ю') == 'A-Yu'


@pytest.mark.parametrize('cyrl,latin', [('ШЕВЧЕНКО', 'SHEVCHENKO'), ('ЖИТО', 'ZHYTO')])
def test_translit_all_caps_keeps_uppercase(cyrl, latin):
    """The docstring promises "upper case is kept" — on digraphs it does not hold."""
    assert i18n_translit(cyrl) == latin


# ————— the all-Cyrillic transliteration —————

def test_cyr_documented_examples_differ_from_kmu():
    """The position-independent table: Юрій→Yuriy, Znannya, Khvilya — not as in KMU."""
    assert i18n_translit_cyr('Юрій') == 'Yuriy'
    assert i18n_translit_cyr('Знання') == 'Znannya'
    assert i18n_translit_cyr('Хвиля') == 'Khvilya'
    assert i18n_translit_cyr('Гетьман Сагайдачний') == 'Getman Sagaydachniy'


def test_cyr_russian_letters_and_dropped_signs():
    """Covers Russian letters too: ё/ы/э/ъ/ь; ъ and ь drop out entirely."""
    assert i18n_translit_cyr('Ёлка') == 'Yolka'
    assert i18n_translit_cyr('объём') == 'obyom'
    assert i18n_translit_cyr('сыграть') == 'sygrat'
    assert i18n_translit_cyr('Эхо') == 'Ekho'   # letter-wise: Э→E + х→k, not English Echo
    assert i18n_translit_cyr('ы') == 'y'


def test_cyr_uppercase_digraphs_are_table_cells():
    """An uppercase digraph is a table cell, not capitalize(): identifier stability."""
    assert i18n_translit_cyr('Щ') == 'Shch'
    assert i18n_translit_cyr('Щука') == 'Shchuka'
    assert i18n_translit_cyr('ОБЪЁМ') == 'OBYoM'   # capitals letter by letter, not Title Case


def test_cyr_alphabets_golden():
    """The "must not change" contract: golden strings of both alphabets."""
    assert i18n_translit_cyr('абвгдеёжзийклмнопрстуфхцчшщъыьэюя') == \
        'abvgdeyozhziyklmnoprstufkhtschshshchyeyuya'
    assert i18n_translit_cyr('АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ') == \
        'ABVGDEYoZhZIYKLMNOPRSTUFKhTsChShShchYEYuYa'


def test_cyr_non_cyrillic_mirror_and_empty():
    """Latin/digits as a mirror; None and empty — an empty string (a slug without a crash)."""
    assert i18n_translit_cyr('abc-123!') == 'abc-123!'
    assert i18n_translit_cyr(None) == ''
    assert i18n_translit_cyr('') == ''


# ————— CLI —————

def test_cli_default_is_kmu_table(monkeypatch, capsys):
    """Without a flag — KMU No. 55: arguments join with a space, г→h, й inside a word→i."""
    monkeypatch.setattr(sys, 'argv', ['i18n_', 'Гетьман', 'Сагайдачний'])
    runpy.run_path(mod.__file__, run_name='__main__')
    assert capsys.readouterr().out.strip() == 'Hetman Sahaidachnyi'


def test_cli_cyr_switches_table(monkeypatch, capsys):
    """`--cyr` — the simple table: г→g and й→y positionally, a different identifier."""
    monkeypatch.setattr(sys, 'argv', ['i18n_', '--cyr', 'Гетьман', 'Сагайдачний'])
    runpy.run_path(mod.__file__, run_name='__main__')
    assert capsys.readouterr().out.strip() == 'Getman Sagaydachniy'
