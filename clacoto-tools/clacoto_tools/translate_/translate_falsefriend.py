"""False friends and ru→uk translation calques: a dictionary scan for what LanguageTool does not see.

Search: false friends ru to uk translation, calques dictionary scan, meaning errors LanguageTool does not see.
Documentation: translate_proofread

LanguageTool (`text_/text_grammar.py`) catches words missing from its
dictionary and agreement errors. But translation from Russian breaks
differently: the word exists in Ukrainian, it just means something else.
«Лист» is a letter, not a spreadsheet tab; «маєток» is an estate, not an
analytics property; «сварка» is a quarrel, not зварювання; «контактне
обличчя» is a face as a body part. Such words pass the dictionary, the meaning
does not. This module hunts these places with rules — regexes with a
text.

```bash
python -m translate_.translate_falsefriend scan site/index.html site/warning.html
python -m translate_.translate_falsefriend scan site/index.html --fixes auto.json   # unambiguous fixes
python -m translate_.translate_falsefriend scan --text "Правило листа"
```

## Rules are data, not code

`translate_falsefriend_ru_uk.json` sits alongside: `[{re, why, to, hint}]`. If
`to` is set the fix is unambiguous and `--fixes` writes it out ready for
`text_grammar apply`; with `to: null` the spot is only shown with the `hint`,
and the reader decides («ні одного» has a dozen forms, «по + давальний» is
legal in half the cases). A new false friend is a line in the JSON, no code
edit; `--rules` substitutes your own dictionary (another language pair).

The HTML text extraction is the same as `text_grammar`'s: nodes, `title`/`alt`
attributes, JS literals with Cyrillic — a rule never sees markup or code.

## ⚠ What this module does NOT do

**It does not tell a quote from the author's text.** «Звоните» inside a quoted
ad is right, in the author's own text it is not. A rule reports both; skipping
«…» quotes is on whoever reads the report.

**It does not find new things.** It catches only what the dictionary already
lists. `translate_review` (the model) hunts unknown meaning errors; the
recurring ones it finds — bring them here as a rule.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from clacoto_tools.text_.text_grammar import text_grammar_blocks
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

TRANSLATE_FALSEFRIEND_RULES = os.path.join(os.path.dirname(__file__), 'translate_falsefriend_ru_uk.json')


def translate_falsefriend_rules(path: str = TRANSLATE_FALSEFRIEND_RULES) -> list[dict]:
    """Read the rule dictionary and compile the regexes; a broken rule refuses with its number.

    Search: load false friend rules with compiled regexes, the dictionary of translation traps, rule file check with number of the broken rule
    """
    rules = json.load(open(path, encoding='utf-8'))
    for i, r in enumerate(rules):
        try:
            r['_re'] = re.compile(r['re'])
        except re.error as e:
            raise ValueError(f"rule #{i} ({r['re']!r}): {e}") from e
    return rules


def translate_falsefriend_scan_text(text: str, rules: list[dict], line: int = 1,
                                    file: str = '<text>') -> list[dict]:
    """Find rule hits in one text: [{file, line, word, why, to, hint, context}].

    Search: false friend hits in one text, why this word is a translation trap, find mistranslated words in text
    """
    out = []
    for r in rules:
        for m in r['_re'].finditer(text):
            s, e = m.span()
            out.append({'file': file, 'line': line, 'word': m.group(0), 'why': r['why'],
                        'to': r.get('to'), 'hint': r.get('hint', ''),
                        'context': text[max(0, s - 50):s] + '⟦' + m.group(0) + '⟧' + text[e:e + 50]})
    return out


def translate_falsefriend_scan(path: str, rules: list[dict] | None = None) -> list[dict]:
    """Run the file's visible text (.html — nodes, attributes, JS literals) through the rule dictionary.

    Search: scan a file for false friends, visible html text through the rule dictionary, which words in the file are wrong translations
    """
    rules = rules or translate_falsefriend_rules()
    raw = open(path, encoding='utf-8').read()
    blocks = text_grammar_blocks(raw) if path.endswith(('.html', '.htm')) else \
        [{'text': raw, 'line': 1}]
    found = []
    for b in blocks:
        found += translate_falsefriend_scan_text(b['text'], rules, b['line'], path)
    return found


def translate_falsefriend_fixes(found: list[dict]) -> list[dict]:
    """Unambiguous fixes (the rule sets `to`) — in `text_grammar apply` format.

    Search: unambiguous false friend fixes, rules with to as apply candidates, translation corrections ready for apply
    """
    seen, out = set(), []
    for f in found:
        if f['to'] and f['word'] not in seen:
            seen.add(f['word'])
            to = f['to']
            # the replacement's start follows the word: «Очки»→«Окуляри», but a
            # lowercase word mid-line must not swell to «Правило аркуша»
            if f['word'][:1].isupper() and to[:1].islower():
                to = to[:1].upper() + to[1:]
            elif f['word'][:1].islower() and to[:1].isupper():
                to = to[:1].lower() + to[1:]
            out.append({'from': f['word'], 'to': to, 'why': f['why']})
    return out


def main(argv: list[str] | None = None) -> int:
    """CLI: python -m translate_.translate_falsefriend scan — files or --text through the rule dictionary.

    Search: false friend scan from the command line, find mistranslations in files as cli, run the translation trap check
    """
    ap = ToolArgumentParser(prog='python -m translate_.translate_falsefriend',
                                 description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    sc = sub.add_parser('scan', help='find false friends and calques')
    sc.add_argument('files', nargs='*')
    sc.add_argument('--text')
    sc.add_argument('--rules', default=TRANSLATE_FALSEFRIEND_RULES, help='your own JSON dictionary')
    sc.add_argument('--json', help='all findings — to a file')
    sc.add_argument('--fixes', help='unambiguous fixes — to a file for text_grammar apply')
    a = ap.parse_args(argv)

    rules = translate_falsefriend_rules(a.rules)
    found = []
    if a.text:
        found += translate_falsefriend_scan_text(a.text, rules)
    for p in a.files:
        found += translate_falsefriend_scan(p, rules)
    for f in found:
        tail = f"→ {f['to']}" if f['to'] else f"(hint: {f['hint']})"
        print(f"{f['file']}:{f['line']}: {f['context']}\n    {f['why']} {tail}")
    auto = translate_falsefriend_fixes(found)
    print(f"\nfindings {len(found)}, of them unambiguous fixes {len(auto)}")
    if a.json:
        json.dump(found, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if a.fixes:
        json.dump(auto, open(a.fixes, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
