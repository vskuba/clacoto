"""
Rewrite AI-written text into lively, plain language — for reports and summaries.

Search: rewrite AI text into plain lively language, remove officialese and padding, humanize a report.
Documentation: text_humanize

Model text is recognizable by officialese and padding: "is an important
aspect", "carry out interaction", "it is worth noting that", "in conclusion",
ladders of three identical bullets, an em-dash every other word. This module
rewrites such text with a local model (`ai_local_bin()`) — in the same
language, in short sentences, without padding, **without changing facts**. It
is a style edit, not a translation: translating an HTML report is the job of
`html_translate`, a tool that graduated into an extension plugin
(`docs/rule/ecosystem.md`).

The guard is the same as in report translation: the rewrite is not taken on
word. Text/markdown: code blocks, `inline` code and URLs go into placeholders
and come back in place; a placeholder that did not come back, or numbers,
PASS/FAIL, heading and bullet counts that disagree — one retry, then refusal.
HTML: the same split by `<h2>` and the same tag check as in report translation,
with its own system prompt.

The language is told by the script of the text (`TEXT_HUMANIZE_SCRIPTS`), and every
language has a pack (`TEXT_HUMANIZE_PACKS`) of its own: the filler idioms that may be
cut without loss of meaning and the wording of the retry request. A language outside
the table gets the default pack — fewer exemptions, nothing breaks.

CLI:

    python -m text_.text_humanize report.md                # → report.human.md
    python -m text_.text_humanize report.html --keep HeroPayments
    cat draft.txt | python -m text_.text_humanize - --tone friendly
"""
import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from clacoto_tools.ai_.ai_local import ai_local_bin
from clacoto_tools.text_.text_cyrillic import TEXT_CYRILLIC_RE

TEXT_HUMANIZE_BIN = ai_local_bin()
TEXT_HUMANIZE_TOKENS = 6000
TEXT_HUMANIZE_TIMEOUT = 600
TEXT_HUMANIZE_CHUNK = 3000   # characters per request: more and the model starts "summarizing"
TEXT_HUMANIZE_TEMP = '0.5'   # at 0.2 officialese gets rewritten with the same words
TEXT_HUMANIZE_TONES = {
    'plain': 'neutral and plain, like a competent colleague writing to a colleague',
    'friendly': 'warm and conversational, but still precise',
    'formal': 'calm and businesslike, without bureaucratic phrases',
}
# Language packs: everything about the edit that is not language-neutral.
# `fillers` — the filler idioms of that language: cutting them out is the point of the
# edit, so a clause that is only a filler never counts as a lost meaning. A tuple of
# patterns, empty while no real text of the language has been processed. `retry_note` —
# the wording of the retry request, naming the language it talks about. A language outside
# the table gets `TEXT_HUMANIZE_DEFAULT_PACK`: fewer filler exemptions, nothing breaks.
# Adding a language is one entry here plus one row in `TEXT_HUMANIZE_SCRIPTS`.
TEXT_HUMANIZE_PACKS = {
    'en': {
        'name': 'English',
        'fillers': (
            re.compile(
                r'it\s+is\s+(?:important|worth|noted)|in\s+conclusion|overall|needless\s+to\s+say|'
                r'plays\s+a\s+key\s+role|is\s+an\s+important\s+aspect', re.I),
        ),
        'retry_note': 'Your previous answer was rejected: {notes}. These notes say what was lost or '
                      'changed in the English snippets. Rewrite those snippets again and keep every '
                      'dropped clause or idea.',
    },
    'ru': {
        'name': 'Russian',
        'fillers': (
            re.compile(
                r'(?:стоит|следует|важно|необходимо|нужно|можно|надо)\s+(?:отметить|подчеркнуть|сказать|заметить)|'
                r'в\s+заключение|в\s+целом|таким\s+образом|как\s+известно|в\s+связи\s+с\s+этим', re.I),
        ),
        'retry_note': 'Your previous answer was rejected: {notes}. These notes say what was lost or '
                      'changed in the Russian snippets. Rewrite those snippets again and keep every '
                      'dropped clause or idea.',
    },
    'uk': {
        'name': 'Ukrainian',
        # No data yet: fill from real Ukrainian texts the tool has processed — one pattern
        # per filler idiom, added when the texts show it. Empty means no exemption: every
        # clause of a Ukrainian text is checked for a lost idea, which is the safe side.
        'fillers': (),
        'retry_note': 'Your previous answer was rejected: {notes}. These notes say what was lost or '
                      'changed in the Ukrainian snippets. Rewrite those snippets again and keep every '
                      'dropped clause or idea.',
    },
}
TEXT_HUMANIZE_DEFAULT_PACK = 'en'
TEXT_HUMANIZE_LANGS = {code: pack['name'] for code, pack in TEXT_HUMANIZE_PACKS.items()}

# Script → language, the first matching row wins — a cheap tell by the alphabet, not a
# language ID. A row is a compiled pattern and a language code; a new language is a new row.
TEXT_HUMANIZE_SCRIPTS = (
    (re.compile('[іїєґЇЄҐ]'), 'uk'),   # letters the Russian alphabet does not use
    (TEXT_CYRILLIC_RE, 'ru'),          # any other Cyrillic — Russian by default
    (re.compile('[A-Za-z]'), 'en'),    # Latin — English
)
TEXT_HUMANIZE_LANG_FALLBACK = 'en'     # no script matched at all (digits, emoji, empty text)

TEXT_HUMANIZE_SYSTEM = """You rewrite text that sounds machine-written into clear human prose. \
Write in {lang}, the same language as the input. Tone: {tone}. \
Rules: keep EVERY fact, number, name, reason, example, condition and conclusion; add nothing new. \
You may shorten the wording, but never delete a clause or an idea: if the input has three reasons, \
the output has the same three; "X — through Y and Z" must keep Y and Z. \
Do not replace a specific term by a vaguer word. \
Use short direct sentences and concrete words. Cut filler: "it is important to note", \
"in conclusion", "plays a key role", "is an important aspect", chains of three parallel items \
made for rhythm, repeated restating of the same point, empty openers and closers. \
Replace bureaucratic noun phrases with verbs ("perform analysis" -> "analyse"). \
Avoid em-dashes, rhetorical questions and emoji unless the input has them. \
Keep the structure: same headings, same list items in the same order. \
Tokens like §1§ are placeholders: copy each one exactly once, unchanged. \
Never translate or alter code, JSON, URLs, ids, uuids, numbers, field names, PASS and FAIL. \
{keep}{glossary}Output ONLY the rewritten text, no comments, no markdown fences around it."""

TEXT_HUMANIZE_HTML_NOTE = """ The input is a list of HTML snippets, each starts with a marker like @@7@@. \
Return EVERY snippet under the same marker, in the same order, one marker per snippet. \
Keep inline tags (<b>, <i>, <a href=…>, <code>, <span>) and their attributes exactly, around the same words. \
Never add or remove a tag."""
TEXT_HUMANIZE_MIN_RATIO = 0.6  # a rewrite shorter than 60% of the original — likely an idea was dropped
TEXT_HUMANIZE_MAX_RATIO = 1.6  # one and a half times longer — the model added its own
TEXT_HUMANIZE_MIN_CLAUSE = 2   # a clause of this many significant words is checked for loss
TEXT_HUMANIZE_WORKERS = 4      # model requests at once: on a local GPU four threads gave ×2.6 (measured)
TEXT_HUMANIZE_MIN_ITEM = 40    # shorter — a label or heading, nothing to rewrite
TEXT_HUMANIZE_BATCH = 2500     # characters of text per request in html mode
_BLOCKS = frozenset('p li td th summary figcaption dd dt h1 h2 h3 h4 h5 h6 blockquote'.split())
_CONTAINERS = frozenset("""div section article aside header footer main nav ul ol table thead tbody tr
details figure pre svg script style""".split())

_HTML_HINT = re.compile(r'<(?:/?(?:p|div|h[1-6]|ul|ol|li|table|body|html|section))\b', re.I)
_PLACEHOLDER = re.compile(r'§(\d+)§')
_PROTECT = re.compile(r'```.*?```|`[^`\n]+`|https?://[^\s)>\]]*[^\s)>\].,;:!?]', re.S)
_NUMBER = re.compile(r'\d+(?:[.,]\d+)?')
_WORDS_KEEP = re.compile(r'\b(?:PASS|FAIL)\b')
_LIST_ITEM = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s', re.M)
_HEADING = re.compile(r'^#{1,6}\s', re.M)


def text_humanize(text: str, lang: str = '', fmt: str = 'auto', tone: str = 'plain',
                  keep=(), glossary=(), call=None, workers: int = TEXT_HUMANIZE_WORKERS) -> dict:
    """Rewrite AI text in plain human language; return {'text', 'fmt', 'chunks', 'retried'}.

    Search: report in plain words; rewrite a report in lively plain language;
    humanize an AI report in plain words, rewrite bureaucratic text in plain words.

    The language does not change: `lang` only hints to the model, empty — detected by the
    script (`TEXT_HUMANIZE_SCRIPTS`). `fmt`: `text`/`md` (line by line, placeholders for code
    and links) or `html` (split by `<h2>`, tags verified); `auto` — by the look of the text.
    `call(text, system) -> str` replaces the model — tests live without the binary.
    The language picks the pack (`TEXT_HUMANIZE_PACKS`): its filler idioms and its retry wording.

    Args:
        workers: model requests at once (chunks are independent; order and verification are the same).
            ⚠ Only speeds things up if the model server serves several requests at once;
            otherwise they just queue and there is no gain.
        tone: `plain` (default), `friendly`, `formal`.
        keep: words that must not be touched (product names).
        glossary: {'term': 'how to write it'} or a list of "term = how to write it".

    ⚠ Numbers, PASS/FAIL, headings or items that disagree — one retry, then
    RuntimeError: a silently "improved" report with different figures is worse than a crash.
    ⚠ Edits style, not substance: if the source has an error, it stays.
    """
    call = call or text_humanize_local
    lang = lang or _guess_lang(text)
    fmt = _pick_fmt(text) if fmt == 'auto' else fmt
    system = _system(lang, tone, keep, glossary)
    if fmt == 'html':
        return _humanize_html(text, system + TEXT_HUMANIZE_HTML_NOTE, call, workers, lang)
    return _humanize_plain(text, fmt, system, call, workers, lang)


def text_humanize_file(src_file: str, out_file: str = '', **kwargs) -> dict:
    """Report file → rewritten file (`<name>.human<.ext>` alongside, if `out_file` is empty).

    Search: rewrite a report file in place, humanize a markdown or html file, save a humanized report next to the source.

    `src_file == '-'` reads stdin and writes to stdout (then `out` in the result is empty).
    """
    if src_file == '-':
        got = text_humanize(sys.stdin.read(), **kwargs)
        sys.stdout.write(got['text'])
        return {**got, 'out': ''}
    base, ext = os.path.splitext(src_file)
    out_file = out_file or f'{base}.human{ext}'
    fmt = 'html' if ext in ('.html', '.htm') else kwargs.pop('fmt', 'auto')
    kwargs.pop('fmt', None)
    with open(src_file, encoding='utf-8') as fh:
        got = text_humanize(fh.read(), fmt=fmt, **kwargs)
    with open(out_file, 'w', encoding='utf-8') as fh:
        fh.write(got['text'])
    return {**got, 'out': out_file}


def text_humanize_leaves(html_text: str) -> list:
    """Where paragraph, item and cell text lives in HTML: list of (start, end) inner spans.

    Search: find the editable text spans of an html page, list leaf block positions in html.

    The source and the rewrite have identical markup, so the k-th element of one is the k-th of the other.
    """
    return _leaf_spans(html_text)


def text_humanize_local(text: str, system: str, bin_path: str = TEXT_HUMANIZE_BIN,
                       timeout: float = TEXT_HUMANIZE_TIMEOUT,
                       instruction: str = 'Rewrite this text following the rules. Output only the rewritten text.',
                       tokens: int = 0) -> str:
    """One chunk through the local model: material on stdin, rules as the system prompt.

    Search: run one chunk through the local model, local model call with a rules prompt.

    `instruction` and `tokens` — for other jobs on the same model (a code-description
    job, for instance — each with its own task and its own reply limit); by default —
    text rewriting.
    """
    try:
        proc = subprocess.run([bin_path, '-s', system, '-t', str(tokens or TEXT_HUMANIZE_TOKENS),
                               '--temp', TEXT_HUMANIZE_TEMP, '--timeout', str(int(timeout)),
                               instruction],
                              input=text, capture_output=True, text=True, timeout=timeout + 60)
    except FileNotFoundError:
        raise RuntimeError(f'no model binary: {bin_path} (LLM_LOCAL_BIN?)') from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'the model stays silent past {timeout} s') from None
    answer = re.sub(r'^```(?:\w+)?\s*\n|\n\s*```\s*$', '', proc.stdout.strip())
    if not answer:
        raise RuntimeError(f'empty model answer: {proc.stderr[-300:]}')
    return answer


# ── private ──


def _pack(lang: str = '') -> dict:
    """The language pack of the edit: the language of `TEXT_HUMANIZE_PACKS`, else the default one."""
    return TEXT_HUMANIZE_PACKS.get(lang) or TEXT_HUMANIZE_PACKS[TEXT_HUMANIZE_DEFAULT_PACK]


def _humanize_html(html_text: str, system: str, call, workers: int = 1, lang: str = '') -> dict:
    """HTML: the model gets only the paragraph/item/cell text, the page markup is untouched.

    An element that fails verification stays as it was (`kept` in the count); the page does not fail.
    """
    spans = [(a, b) for a, b in _leaf_spans(html_text)
             if len(re.sub(r'<[^>]+>', '', html_text[a:b]).strip()) >= TEXT_HUMANIZE_MIN_ITEM]
    items = {i: re.sub(r'\s+', ' ', html_text[a:b]).strip() for i, (a, b) in enumerate(spans)}
    new, retried, kept = {}, [], 0
    for got_new, got_retried, got_kept in _pmap(lambda batch: _do_batch(batch, system, call, lang),
                                                 list(_batches(items)), workers):
        new.update(got_new)
        retried.extend(got_retried)
        kept += got_kept
    out, pos = [], 0
    for i, (a, b) in enumerate(spans):
        out.append(html_text[pos:a])
        out.append(new.get(i, html_text[a:b]))
        pos = b
    out.append(html_text[pos:])
    return {'text': ''.join(out), 'fmt': 'html', 'chunks': len(items), 'retried': retried,
            'changed': len(new), 'kept': kept}


def _do_batch(batch: dict, system: str, call, lang: str = ''):
    """One batch of items: request, verification, retry with notes; return (accepted, retried, kept)."""
    got = _ask_items(batch, system, call)
    bad = [i for i in batch if i not in got or _item_diff(batch[i], got[i], lang)]
    retried = list(bad)
    if bad:
        notes = '; '.join(f'@@{i}@@ ' + ', '.join(_item_diff(batch[i], got[i], lang) or ['marker missing'])
                          if i in got else f'@@{i}@@ missing' for i in bad)
        again = _ask_items({i: batch[i] for i in bad},
                           system + ' ' + _pack(lang)['retry_note'].format(notes=notes), call)
        got.update({i: again[i] for i in bad if i in again and not _item_diff(batch[i], again[i], lang)})
    new = {i: got[i] for i in batch if i in got and not _item_diff(batch[i], got[i], lang)}
    return new, retried, len(batch) - len(new)


def _pmap(fn, items: list, workers: int) -> list:
    """`map` with results in input order; `workers` threads (1 — no pool)."""
    if workers <= 1 or len(items) <= 1:
        return [fn(one) for one in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, items))


def _ask_items(batch: dict, system: str, call) -> dict:
    payload = '\n'.join(f'@@{i}@@ {t}' for i, t in batch.items())
    answer = call(payload, system)
    parts = re.split(r'^@@(\d+)@@[ \t]*', answer, flags=re.M)
    return {int(parts[k]): parts[k + 1].strip() for k in range(1, len(parts) - 1, 2)
            if int(parts[k]) in batch}


def _batches(items: dict):
    cur, size = {}, 0
    for i, t in items.items():
        if cur and size + len(t) > TEXT_HUMANIZE_BATCH:
            yield cur
            cur, size = {}, 0
        cur[i] = t
        size += len(t)
    if cur:
        yield cur


def _item_diff(src: str, out: str, lang: str = '') -> list:
    """The discrepancy of one item: tags, `<code>` contents, numbers, PASS/FAIL."""
    tags = Counter(re.findall(r'</?[a-zA-Z][a-zA-Z0-9]*', src)) != Counter(re.findall(r'</?[a-zA-Z][a-zA-Z0-9]*', out))
    codes = sorted(re.findall(r'<code[^>]*>.*?</code>', src)) != sorted(re.findall(r'<code[^>]*>.*?</code>', out))
    refs = sorted(re.findall(r'(?:href|src)="[^"]*"', src)) != sorted(re.findall(r'(?:href|src)="[^"]*"', out))
    plain = _diff(re.sub(r'<[^>]+>', '', src), re.sub(r'<[^>]+>', '', out), lang)
    return (['tags'] if tags else []) + (['code'] if codes else []) + (['links'] if refs else []) + plain


def _leaf_spans(html_text: str) -> list:
    """The insides of "leaf" blocks (paragraph, item, cell…) as (start, end) pairs in the text."""
    starts = [0]
    for line in html_text.split('\n'):
        starts.append(starts[-1] + len(line) + 1)
    found, stack = [], []   # stack: [tag, inside from, has a nested block]

    class _P(HTMLParser):
        def _off(self):
            line, col = self.getpos()
            return starts[line - 1] + col

        def handle_starttag(self, tag, attrs):
            if tag in _BLOCKS or tag in _CONTAINERS:
                for frame in stack:
                    frame[2] = True
                stack.append([tag, self._off() + len(self.get_starttag_text()), False])

        def handle_endtag(self, tag):
            if (tag in _BLOCKS or tag in _CONTAINERS) and stack and stack[-1][0] == tag:
                frame = stack.pop()
                if tag in _BLOCKS and not frame[2]:
                    found.append((frame[1], self._off()))

    _P(convert_charrefs=False).feed(html_text)
    return found


def _humanize_plain(text: str, fmt: str, system: str, call, workers: int = 1, lang: str = '') -> dict:
    masked, saved = _mask(text)
    chunks = _chunks(masked)

    def one(chunk):
        out = call(chunk, system)
        retried = False
        for attempt in (1, 2):
            diffs = _diff(chunk, out, lang)
            if not diffs:
                return out.strip(), retried
            if attempt == 1:
                retried = True
                out = call(chunk, system)
        raise RuntimeError('chunk rewritten with loss: ' + '; '.join(diffs))
    results = _pmap(one, chunks, workers)
    done = [r[0] for r in results]
    retried = [i for i, r in enumerate(results, 1) if r[1]]
    result = '\n\n'.join(done)
    result = _PLACEHOLDER.sub(lambda m: saved[int(m.group(1))], result)
    return {'text': result + ('\n' if text.endswith('\n') else ''), 'fmt': fmt,
            'chunks': len(chunks), 'retried': retried}


def _mask(text: str):
    """Code and links → `§N§`; return (text with placeholders, list of originals)."""
    saved = []

    def take(match):
        saved.append(match.group(0))
        return f'§{len(saved) - 1}§'
    return _PROTECT.sub(take, text), saved


def _chunks(masked: str) -> list:
    """Paragraphs glued up to `TEXT_HUMANIZE_CHUNK` characters; a paragraph is not cut."""
    out, cur = [], ''
    for para in re.split(r'\n\s*\n', masked.strip()):
        if cur and len(cur) + len(para) > TEXT_HUMANIZE_CHUNK:
            out.append(cur)
            cur = ''
        cur = f'{cur}\n\n{para}' if cur else para
    return out + [cur] if cur else out


def _diff(src: str, out: str, lang: str = '') -> list:
    """What was lost or changed during rewriting: empty — everything is in place."""
    diffs = []
    diffs += _lost_meaning(src, out, lang)
    pairs = (('placeholders', _PLACEHOLDER), ('numbers', _NUMBER), ('PASS/FAIL', _WORDS_KEEP),
             ('headings', _HEADING), ('list items', _LIST_ITEM))
    for name, rx in pairs:
        a, b = sorted(rx.findall(src)), sorted(rx.findall(out))
        if a != b:
            diffs.append(f'{name}: had {len(a)}, now {len(b)}')
    return diffs


def _lost_meaning(src: str, out: str, lang: str = '') -> list:
    """Signs of a dropped idea: an answer too short, or a clause with no word of it left."""
    plain_out = _words_of(out)
    found = []
    bare_src, bare_out = re.sub(r'<[^>]+>', '', src), re.sub(r'<[^>]+>', '', out)
    if len(bare_src) >= 80:
        ratio = len(bare_out) / max(len(bare_src), 1)
        if ratio < TEXT_HUMANIZE_MIN_RATIO:
            found.append(f'{1 / max(ratio, 0.01):.1f}× shorter than the original')
        elif ratio > TEXT_HUMANIZE_MAX_RATIO:
            found.append(f'{ratio:.1f}× longer than the original')
    out_stems = {w[:5] for w in plain_out}
    fillers = _pack(lang)['fillers']
    for clause in re.split(r'[,;:—–.!?()«»]', src):
        if any(one.search(clause) for one in fillers):
            continue
        stems = [w[:5] for w in _words_of(clause)]
        if len(stems) >= TEXT_HUMANIZE_MIN_CLAUSE and not any(st in out_stems for st in stems):
            found.append('lost clause «' + clause.strip()[:60] + '»')
    return found[:3]


def _words_of(text: str) -> list:
    """Significant words (5+ letters, lowercase) without tags and placeholders — the base for meaning checks."""
    return [w.lower() for w in re.findall(r'[^\W\d_]{5,}', re.sub(r'<[^>]+>|§\d+§', ' ', text))]


def _system(lang: str, tone: str, keep, glossary) -> str:
    keep_part = f'Names that must stay exactly as written: {", ".join(keep)}. ' if keep else ''
    if glossary:
        pairs = [f'{k} = {v}' for k, v in glossary.items()] if isinstance(glossary, dict) \
            else [str(one) for one in glossary]
        glossary_part = 'Fixed terms: ' + '; '.join(pairs) + '. '
    else:
        glossary_part = ''
    return TEXT_HUMANIZE_SYSTEM.format(lang=TEXT_HUMANIZE_LANGS.get(lang, lang),
                                       tone=TEXT_HUMANIZE_TONES.get(tone, tone),
                                       keep=keep_part, glossary=glossary_part)


def _guess_lang(text: str) -> str:
    """The language of the text by its script: the first matching row of `TEXT_HUMANIZE_SCRIPTS`."""
    for pattern, lang in TEXT_HUMANIZE_SCRIPTS:
        if pattern.search(text):
            return lang
    return TEXT_HUMANIZE_LANG_FALLBACK


def _pick_fmt(text: str) -> str:
    return 'html' if _HTML_HINT.search(text) else 'md'


def _cli(argv=None):
    ap = argparse.ArgumentParser(prog='python -m text_.text_humanize',
                                 description='rewrite AI text in plain human language')
    ap.add_argument('src', help='file (.md/.txt/.html) or - for stdin')
    ap.add_argument('--out', default='', help='where to write; default <name>.human.<ext>')
    ap.add_argument('--lang', default='', help='text language (ru, en, uk); empty — by the script of the text')
    ap.add_argument('--tone', default='plain', help='plain | friendly | formal | your own phrase')
    ap.add_argument('--workers', type=int, default=TEXT_HUMANIZE_WORKERS,
                    help='model requests at once (measure first that the server handles them)')
    ap.add_argument('--keep', action='append', default=[], help='word to leave alone; repeatable')
    ns = ap.parse_args(argv)
    try:
        got = text_humanize_file(ns.src, ns.out, lang=ns.lang, tone=ns.tone, keep=ns.keep, workers=ns.workers)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f'refused: {exc}', file=sys.stderr)
        return 1
    print(f"{got['out'] or '<stdout>'}: {got['fmt']}, chunks {got['chunks']}, "
          f"retries {len(got['retried'])}" + (f", kept as is {got['kept']}" if got.get('kept') else ''), file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(_cli())
