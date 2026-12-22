# Transliteration and multilingual values — KMU 55 for documents, a stable table for identifiers

> `i18n_translit` follows Cabinet of Ministers resolution No. 55 for Ukrainian names in documents;
> `i18n_translit_cyr` is a position-independent table for all Cyrillic that must never change;
> `i18n_text_resolve` picks a language from a JSON dictionary of translations.

Search: transliterate Ukrainian to Latin by KMU 55, multilingual value by language, simple Cyrillic transliteration for identifiers, parse a language list

## 1. Purpose

`i18n_translit` produces the official Ukrainian transliteration for names in documents.
`i18n_translit_cyr` produces a stable identifier from any Cyrillic text, including Russian letters.
`i18n_text_resolve` reads a stored JSON dictionary keyed by language codes and returns one
translation. `i18n_languages_parse` turns a comma-separated list into codes.

## 2. How to run

```bash
python3 -m clacoto_tools.i18n_.i18n_ 'Гетьман Сагайдачний'
python3 -m clacoto_tools.i18n_.i18n_ --cyr 'Гетьман Сагайдачний'
```

```python
from clacoto_tools.i18n_.i18n_ import (
    i18n_translit, i18n_translit_cyr, i18n_text_resolve, i18n_languages_parse)

i18n_translit('Юрій')                 # Yurii
i18n_translit_cyr('Юрій')             # Yuriy
i18n_text_resolve('{"ru": "привет", "en": "hello"}', 'en')
i18n_languages_parse('ru, en')        # ['ru', 'en']
```

## 3. How it works

- **KMU 55.** Letters map one to one; `є`, `ї`, `й`, `ю`, `я` have an initial form (`Ye`, `Yi`,
  `Y`, `Yu`, `Ya`) and a joined form (`ie`, `i`, `i`, `iu`, `ia`). A word is a run of letters: a
  non-transliterable symbol starts a new word, while the soft sign and the apostrophe are dropped
  without breaking it. Case is kept; `МІСТО` becomes `MISTO`.
- **Simple table.** A position-independent table for all Cyrillic, including `ы`, `э`, `ъ`, `ё`;
  signs are dropped, the first letter's case is kept, non-Cyrillic passes through. It is used for
  identifiers, slugs and keys.
- **Multilingual value.** If the value is a string holding a JSON object whose keys all look like
  language codes (`ru`, `en`, `uk`, `en-US`), the requested language is returned, falling back to
  the first value. Any other value is returned as is.
- **Language list.** Comma-separated codes are trimmed and lowercased; an empty list becomes
  `['ru']`.

## 4. Known problems

1. **`i18n_translit` is not `i18n_translit_cyr`.** They differ on ordinary words (`Юрій` is
   `Yurii` vs `Yuriy`); the first is for documents, the second for stable identifiers.
2. **The simple table must not change.** Records were created from its output and are looked up by
   name; changing a letter creates a second record next to the old one.
3. **`i18n_translit` does not cover Russian letters** (`ы`, `э`, `ъ`, `ё`); use the simple table.
4. **A JSON object that is not a translation map** (keys are not language codes) is returned
   unchanged, not resolved.
5. **The CLI defaults to KMU**; pass `--cyr` for the identifier table.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          03d5d659
i18n          05847fbb  unverified
-->
