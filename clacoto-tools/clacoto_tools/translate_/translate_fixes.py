"""Merge translation fix lists into one — without conflicts, misses, or damage to digits and latin.

Search: merge translation fix lists, fix conflicts and order longest first, combine grammar dictionary model fixes.
Documentation: translate_proofread

Fixes come from several hands: `text_grammar` (LanguageTool),
`translate_falsefriend` (dictionary), `translate_review` (the model),
subagents per page chunk. Before `text_grammar apply` they must be merged, and
the same rake shows up every time — this module closes them:

- **order**: a short fix («Кіев→Київ») applied before a longer one
  («Кіев, тел.→Київ, тел.») makes the long one a miss. Sorting — from the
  longest `from` to the shortest;
- **conflicts**: the same `from` with different `to` — reported, the first wins;
- **apostrophe**: a straight `'` between letters — turned into a typographic
  `’` (Ukrainian text looks right that way, and a `'` in a JS literal does not
  break the script);
- **guard**: a fix that changes digits, latin, an IP or a domain is dropped:
  translation does not touch facts, and the model sometimes "fixes" those too;
- **hits**: with `--file` every fix is tried with `apply --dry-run`; zero hits —
  dropped with a note.

```bash
python -m translate_.translate_fixes merge a.json b.json --file site/index.html --out merged.json
python -m text_.text_grammar apply site/index.html --fixes merged.json
```

Input — JSON lists `[{from, to, ...}]`; extra fields (`why`, `line`) travel on.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile

from clacoto_tools.text_.text_grammar import text_grammar_apply
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

_APOS = re.compile(r"(?<=[Ѐ-ӿ])'(?=[Ѐ-ӿ])")
_FACT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*")


def translate_fixes_guard(fix: dict) -> str:
    """The refusal reason for a fix ('' — usable): empty, no change, or it touches digits/latin.

    Search: refusal reason for a fix, the fix touching digits or latin is dropped, is this translation fix safe
    """
    a, b = fix.get('from', ''), fix.get('to', '')
    # an empty replacement is not a fix but deleting `from` from the text; the same reason catches it
    if not a.strip() or not isinstance(b, str) or not b.strip():
        return 'empty fix'
    if a == b:
        return 'from == to'
    if sorted(_FACT.findall(a)) != sorted(_FACT.findall(b)):
        return 'changes digits/latin'
    if len(b) > 3 * len(a) + 20:
        return 'replacement disproportionately longer'
    if len(a) > 160:
        # The model sometimes returns a whole paragraph "fixed": such a fix cannot
        # be eyeballed or applied precisely — let it name the spot itself.
        return 'from longer than 160 chars'
    return ''


def translate_fixes_merge(lists: list[list[dict]], file: str | None = None) -> tuple[list[dict], list[dict]]:
    """Merge fix lists: (usable ones — long to short, dropped ones — with a `reason`).

    Search: merge fix lists usable and dropped, sort fixes long to short with reasons, combine candidate fixes from passes
    """
    kept: dict[str, dict] = {}
    dropped: list[dict] = []
    for fixes in lists:
        for f in fixes:
            f = dict(f)
            # the apostrophe is fixed in strings only: `to: None` must not collapse
            # to '' — the guard would then miss the absent replacement and let a word deletion through
            if isinstance(f.get('to'), str):
                f['to'] = _APOS.sub('’', f['to'])
            reason = translate_fixes_guard(f)
            if reason:
                dropped.append(dict(f, reason=reason))
            elif f['from'] in kept:
                if kept[f['from']]['to'] != f['to']:
                    dropped.append(dict(f, reason=f"conflict: already → {kept[f['from']]['to']}"))
            else:
                kept[f['from']] = f
    out = sorted(kept.values(), key=lambda x: -len(x['from']))
    if file:
        with tempfile.NamedTemporaryFile(suffix='.' + file.rsplit('.', 1)[-1], delete=False) as tmp:
            pass
        shutil.copy(file, tmp.name)
        hits = text_grammar_apply(tmp.name, out, dry_run=True)
        good = []
        for f, h in zip(out, hits):
            if h['hits']:
                good.append(dict(f, hits=h['hits']))
            else:
                dropped.append(dict(f, reason='not in text'))
        out = good
    return out, dropped


def main(argv: list[str] | None = None) -> int:
    """CLI: python -m translate_.translate_fixes merge — fix lists in, one usable list out.

    Search: merge translation fix lists from the command line, combine grammar fixes as cli, drop unsafe fixes with reasons
    """
    ap = ToolArgumentParser(prog='python -m translate_.translate_fixes', description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    mg = sub.add_parser('merge', help='merge fix lists')
    mg.add_argument('inputs', nargs='+')
    mg.add_argument('--file', help='check hits against this file (dry-run)')
    mg.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    lists = [json.load(open(p, encoding='utf-8')) for p in a.inputs]
    good, dropped = translate_fixes_merge(lists, a.file)
    json.dump(good, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for d in dropped:
        print(f"  ✗ {d['reason']}: {d.get('from')} → {d.get('to')}")
    print(f"fixes {sum(map(len, lists))} → usable {len(good)}, dropped {len(dropped)} → {a.out}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
