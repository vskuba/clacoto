"""
Translating an HTML report between languages with a local model, section by section.

A report built by `html_report`/`pdf_report` cannot be machine-translated whole:
`<code>`, JSON fragments, URLs, uuids, field and product names live in its
body — a translator that reaches them breaks both the text and the markup. Here
a local model translates (`ai_local_bin()` talks to it: material via stdin, instruction
as an argument), but in pieces and under guard: `<head>` with styles is never
touched, `<body>` is cut before every `<h2>` (section = piece = request), and
after each piece the tag multiset and the `<img>` count are reconciled against
the original — mismatched, one retry, mismatched again, a failure listing the
differences. A silently mistranslated report is worse than a failed one.

Terms that must not be translated, or must be translated fixedly, are set from
outside: `keep` — a list of product names, `glossary` — a couple
"term = translation" via a file (`--glossary terms.txt`: a JSON object or
line-by-line `term = translation`).

CLI:

    python -m html_.html_translate report.html --lang ru
    python -m html_.html_translate report.html --out report.ru.html --lang ru \\
        --glossary terms.txt --keep HeroPayments --keep "Brand Settings"
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter

from clacoto.ai_.ai_local import ai_local_bin

HTML_TRANSLATE_BIN = ai_local_bin()
HTML_TRANSLATE_LANGS = {'ru': 'Russian', 'en': 'English', 'uk': 'Ukrainian',
                        'de': 'German', 'fr': 'French', 'es': 'Spanish', 'pl': 'Polish'}
HTML_TRANSLATE_TOKENS = 6000   # a report section with a table does not fit the default 4000
HTML_TRANSLATE_TIMEOUT = 600   # seconds per piece: the local model is slow but faithful
# The cut point: before each section heading; `[\s>]` so `<h2x>` is not cut.
HTML_TRANSLATE_SPLIT = re.compile(r'(?=<h2[\s>])', flags=re.I)
# Tag multiset: `div` and `/div` count separately — a closing tag cannot stand in
# for a missing opening one.
HTML_TRANSLATE_TAG = re.compile(r'</?[a-zA-Z][a-zA-Z0-9]*')

HTML_TRANSLATE_SYSTEM = """You translate HTML fragments of a {src} test report into {dst}. \
Translate ONLY human-readable text. Keep EVERY HTML tag, attribute, class, src, href exactly as is. \
Do NOT translate or change anything inside <code>…</code>, JSON, URLs, file names, uuids, ids, \
numbers, currency codes, field names, commit hashes, branch names, and the words PASS / FAIL. \
{keep}{glossary}\
Use natural technical {dst}. Output ONLY the translated HTML fragment, no explanations, no markdown fences."""


def html_translate_html(html_text: str, lang: str = 'ru', call=None, glossary=(),
                        keep=(), src: str = 'en', system: str = '') -> dict:
    """Translate an HTML report piece by piece; return {'html', 'chunks', 'retried'}.

    A piece is a part of `<body>` from one `<h2>` to the next (the head with
    styles and the tail after `</body>` never participate). `call(text, system)`
    is the translator: `html_translate_local` by default; swapped out in tests.
    After each piece — a reconciliation of the tag multiset and the `<img>`
    count; no match — the piece is requested again, no match even then — a
    RuntimeError listing the differences (a report with silently lost markup is
    never handed over).

    Args:
        html_text: the source HTML whole.
        lang: the target language (`HTML_TRANSLATE_LANGS`, or a code passes as is).
        call: `fn(text, system) -> str`; translates one piece.
        glossary: {'term': 'translation'} or ['term = translation'] — fixed correspondences.
        keep: words that must not be translated (product names).
        src: the source language in the model's hint.
        system: a ready system prompt instead of the translating one — that way
            the same cutting and the same markup reconciliation serve a
            different edit of the piece (`text_humanize`).
    """
    call = call or html_translate_local
    system = system or _system(lang, glossary, keep, src)
    head, _, rest = html_text.partition('<body')
    if not rest:
        raise ValueError('the source has no <body> — nothing to cut by sections')
    open_attr, gt, body_tail = rest.partition('>')
    body, closed, tail = body_tail.rpartition('</body>')
    if not closed:  # no closing tag — the body is everything to end of file
        body, tail = body_tail, ''
    chunks = HTML_TRANSLATE_SPLIT.split(body)
    done, retried = [], []
    for i, chunk in enumerate(chunks, 1):
        if not chunk.strip():
            done.append(chunk)
            continue
        out = call(chunk, system)
        for attempt in (1, 2):
            diffs = _diff(chunk, out)
            if not diffs:
                break
            if attempt == 1:
                retried.append(i)
                out = call(chunk, system)
        if diffs:
            raise RuntimeError(f'chunk {i}/{len(chunks)} translated with a markup loss: '
                               + '; '.join(diffs))
        done.append(out)
    return {'html': (_set_lang(head, lang) + '<body' + open_attr + gt + ''.join(done)
                     + ('</body>' if closed else '') + tail),
            'chunks': len(chunks), 'retried': retried}


def html_translate(src_file: str, out_file: str = '', lang: str = 'ru', glossary_file: str = '',
                   keep=(), src: str = 'en', call=None) -> dict:
    """An HTML report file → the same file translated (`--out`, default `<name>.<lang>.html`)."""
    out_file = out_file or (os.path.splitext(src_file)[0] + f'.{lang}.html')
    glossary = _read_glossary(glossary_file) if glossary_file else ()
    with open(src_file, encoding='utf-8') as fh:
        html_text = fh.read()
    got = html_translate_html(html_text, lang=lang, call=call, glossary=glossary, keep=keep, src=src)
    with open(out_file, 'w', encoding='utf-8') as fh:
        fh.write(got['html'])
    return {**got, 'out': out_file}


def html_translate_local(text: str, system: str, bin_path: str = HTML_TRANSLATE_BIN,
                        timeout: float = HTML_TRANSLATE_TIMEOUT) -> str:
    """One piece through the local model: the material in stdin, the instruction as an argument; answer without a code fence."""
    instruction = 'Translate this HTML fragment following the rules. Keep every tag and attribute.'
    try:
        proc = subprocess.run([bin_path, '-s', system, '-t', str(HTML_TRANSLATE_TOKENS),
                               '--timeout', str(int(timeout)), instruction],
                              input=text, capture_output=True, text=True, timeout=timeout + 60)
    except FileNotFoundError:
        raise RuntimeError(f'no model binary: {bin_path} (LLM_LOCAL_BIN?)') from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'the model stays silent longer than {timeout} s — raise the timeout') from None
    answer = re.sub(r'^```(?:html)?\s*|\s*```\s*$', '', proc.stdout.strip())
    if not answer:
        raise RuntimeError(f'empty model answer: {proc.stderr[-300:]}')
    return answer


# ── private ──


def _system(lang: str, glossary, keep, src: str) -> str:
    dst = HTML_TRANSLATE_LANGS.get(lang, lang)
    src_name = HTML_TRANSLATE_LANGS.get(src, src)
    keep_part = (f'Product names must stay exactly as listed: {", ".join(keep)}. ' if keep else '')
    if glossary:
        pairs = glossary if isinstance(glossary, str) else _glossary_lines(glossary)
        glossary_part = ('Fixed terms — render exactly as given: ' + '; '.join(pairs) + '. ')
    else:
        glossary_part = ''
    return (HTML_TRANSLATE_SYSTEM.format(dst=dst, src=src_name, keep=keep_part,
                                         glossary=glossary_part))


def _glossary_lines(glossary) -> list:
    if isinstance(glossary, dict):
        return [f'{k} = {v}' for k, v in glossary.items()]
    return [str(one) for one in glossary]


def _read_glossary(path: str) -> dict:
    """A dictionary of fixed correspondences: a JSON object or line-by-line `term = translation`."""
    text = open(path, encoding='utf-8').read()
    try:
        got = json.loads(text)
        if isinstance(got, dict):
            return {str(k): str(v) for k, v in got.items()}
        return {str(one): '' for one in got}  # an array — just a "do not touch" list
    except ValueError:
        pass
    pairs = {}
    for line in text.splitlines():
        term, eq, value = line.partition('=')
        if eq and term.strip():
            pairs[term.strip()] = value.strip()
    return pairs


def _tag_multiset(text: str) -> Counter:
    return Counter(HTML_TRANSLATE_TAG.findall(text))


def _diff(src: str, out: str) -> list:
    """How the translated piece differs from the original in markup: empty — whole."""
    diffs = []
    src_tags, out_tags = _tag_multiset(src), _tag_multiset(out)
    for tag in sorted(set(src_tags) | set(out_tags)):
        if src_tags[tag] != out_tags[tag]:
            diffs.append(f'<{tag}>: was {src_tags[tag]}, became {out_tags[tag]}')
    if src.lower().count('<img') != out.lower().count('<img'):
        diffs.append(f'<img>: was {src.lower().count("<img")}, became {out.lower().count("<img")}')
    return diffs


def _set_lang(head: str, lang: str) -> str:
    """the lang attribute of <html> — to the target language; no tag — we do not invent one."""
    def fix(match):
        attrs = re.sub(r'\slang\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', '', match.group(1))
        return f'<html{attrs} lang="{lang}">'
    return re.sub(r'<html\b([^>]*)>', fix, head, count=1, flags=re.I)


def _cli(argv=None):
    ap = argparse.ArgumentParser(prog='python -m html_.html_translate',
                                 description='translate an HTML report with a local model, section by section')
    ap.add_argument('src', help='the HTML report file')
    ap.add_argument('--out', default='', help='where the translation lands; default <name>.<lang>.html')
    ap.add_argument('--lang', default='ru', help='target language (ru, en, uk, …)')
    ap.add_argument('--src-lang', default='en', help="source language in the model's hint")
    ap.add_argument('--glossary', default='', metavar='FILE',
                    help='fixed correspondences: a JSON object or line-by-line "term = translation"')
    ap.add_argument('--keep', action='append', default=[],
                    help='a word that must not be translated (a product name); repeatable')
    ns = ap.parse_args(argv)
    try:
        got = html_translate(ns.src, ns.out, lang=ns.lang, glossary_file=ns.glossary,
                             keep=ns.keep, src=ns.src_lang)
    except (RuntimeError, ValueError, OSError) as exc:  # a refusal is a line, not a traceback
        print(f'refused: {exc}', file=sys.stderr)
        return 1
    print(f"{got['out']}: chunks {got['chunks']}, retries {len(got['retried'])}")
    return 0


if __name__ == '__main__':
    sys.exit(_cli())
