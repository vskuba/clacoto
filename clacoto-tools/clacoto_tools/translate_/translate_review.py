"""Semantic proofreading of a translation by a model: fix candidates {from, to, why}, not rewritten text.

Search: semantic proofreading of a translation, fix candidates by meaning not by dictionary, the model reads the translation for sense errors
Documentation: translate_proofread

The dictionary (`translate_falsefriend`) catches known errors, LanguageTool —
spelling. What remains is visible only by meaning: «студія названа ім’ям
господині» about a man, «зібрані одним канатом тим», «Кожна працює без
будь-якої теми» instead of «незалежно від». That is an editor's job, and here a
model does it — but under a guard: it does not rewrite text, it offers pinpoint
replacements, and each passes a check before entering the list.

```bash
export LLM_LARGE_API_URL=...  LLM_API_KEY=...  # address and key of the local model
.venv/bin/python -m translate_.translate_review site/index.html --out review.json
python -m translate_.translate_review site/index.html --lines 600-900 --model local/qwen-large
python -m translate_.translate_fixes merge review.json --file site/index.html --out ok.json
```

## Environment

The model call goes through the provider registry (`ai/provider`), which pulls
`pydantic_ai` — absent from the system Python. Run it from `clacoto/.venv`.

## Guard

- `from` must sit **verbatim** in the chunk the model saw — otherwise it is an
  invention, dropped;
- digits, latin, domains, IPs must match between `from` and `to` (`translate_fixes_guard`);
- verbatim quotes («…») the model is asked not to touch, but there is no
  guarantee — a human or a second agent reviews the output.

The text is cut into ~2500-char chunks along HTML block boundaries (the same
spots as `text_grammar`: nodes, attributes, JS literals), each chunk a separate
request, `--workers` at a time.

## ⚠ What this module does NOT do

**It does not apply.** The result is JSON for `translate_fixes merge` →
`text_grammar apply`. The model makes mistakes (a local Qwen at Q4 — visibly),
so a human or an agent reads the list; the module only cuts the reading from
170 thousand characters down to a hundred candidates.

**It knows no default language pair beyond ru→uk.** `--src`/`--dst` change the
model's hint; the false-friend dictionary lives in `translate_falsefriend`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import httpx

from clacoto_tools.text_.text_grammar import text_grammar_blocks
from clacoto_tools.translate_.translate_fixes import translate_fixes_guard

TRANSLATE_REVIEW_MODEL = 'local/qwen-large'
TRANSLATE_REVIEW_CHUNK = 2500

TRANSLATE_REVIEW_PROMPT = """You are a native {dst} copy editor. The text below was translated from {src} to {dst} and still contains translation errors.
Find ONLY real errors: {src} words or forms, false friends (word exists in {dst} but means something else here), calques, wrong case/gender agreement, garbled phrases that make no sense.
Do NOT touch: names of people, brands, domains, IPs, numbers, Latin words, deliberate IT jargon, and text inside «…» quotes that quote a source verbatim.
Do NOT restyle correct text. Minimal edits.
Return ONLY a JSON array, no prose: [{{"from": "exact substring copied from the text (3-8 words of context)", "to": "corrected substring", "why": "short reason in English"}}]
If nothing is wrong, return [].

TEXT (each block starts with its line number):
{text}"""


def translate_review_chunk(chunk: dict, model: str = TRANSLATE_REVIEW_MODEL, src: str = 'Russian',
                           dst: str = 'Ukrainian', timeout: float = 600) -> tuple[list[dict], list[dict]]:
    """One chunk — one request: (accepted candidates, dropped ones with a `reason`).

    Search: one chunk one model request, accepted and dropped translation candidates, model proofread of a text chunk
    """
    prompt = TRANSLATE_REVIEW_PROMPT.format(src=src, dst=dst, text=chunk['text'])
    ok, bad = [], []
    for c in _parse(_ask(model, prompt, timeout)):
        c = {'from': str(c['from']), 'to': str(c['to']), 'why': str(c.get('why', ''))}
        if c['from'] not in chunk['text']:
            bad.append(dict(c, reason='not in text (model invention)'))
            continue
        reason = translate_fixes_guard(c)
        if reason:
            bad.append(dict(c, reason=reason))
            continue
        pos = chunk['text'].find(c['from'])
        line = re.findall(r'^\[(\d+)\]', chunk['text'][:pos], re.M)
        ok.append(dict(c, line=int(line[-1]) if line else chunk['line']))
    return ok, bad


def translate_review_file(path: str, model: str = TRANSLATE_REVIEW_MODEL, lines: tuple[int, int] | None = None,
                          workers: int = 2, src: str = 'Russian', dst: str = 'Ukrainian',
                          size: int = TRANSLATE_REVIEW_CHUNK, progress=None) -> tuple[list[dict], list[dict]]:
    """Proofread the file's visible text with the model: (fix candidates, ones dropped by the guard).

    Search: proofread a file translation with the model, visible text sense check candidates, semantic review of the translated file
    """
    raw = open(path, encoding='utf-8').read()
    blocks = text_grammar_blocks(raw) if path.endswith(('.html', '.htm')) else [{'text': p, 'line': i + 1}
                                                                   for i, p in enumerate(raw.split('\n\n'))]
    if lines:
        blocks = [b for b in blocks if lines[0] <= b['line'] <= lines[1]]
    blocks = [b for b in blocks if len(b['text'].strip()) > 2]
    chunks = _chunks(blocks, size)
    ok, bad = [], []

    def run(ch):
        try:
            return translate_review_chunk(ch, model, src, dst)
        except Exception as e:  # one chunk failed — the rest are not lost
            return [], [{'from': '', 'to': '', 'reason': f"chunk from line {ch['line']}: {e}"}]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (o, b) in enumerate(pool.map(run, chunks), 1):
            ok += o
            bad += b
            if progress:
                progress(i, len(chunks), len(ok))
    return ok, bad


def main(argv: list[str] | None = None) -> int:
    """CLI: python -m translate_.translate_review <file> --out — model proofread of the translation.

    Search: semantic translation review from the command line, proofread translation by model as cli, fix candidates for translated text from the shell
    """
    ap = argparse.ArgumentParser(prog='python -m translate_.translate_review', description=__doc__.split('\n')[0])
    ap.add_argument('file')
    ap.add_argument('--out', required=True, help='fix candidates JSON')
    ap.add_argument('--model', default=TRANSLATE_REVIEW_MODEL)
    ap.add_argument('--lines', help='line range of the file: 600-900')
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--src', default='Russian')
    ap.add_argument('--dst', default='Ukrainian')
    a = ap.parse_args(argv)
    rng = tuple(map(int, a.lines.split('-'))) if a.lines else None
    ok, bad = translate_review_file(a.file, a.model, rng, a.workers, a.src, a.dst,
                                    progress=lambda i, n, k: print(f"  chunk {i}/{n}, candidates {k}",
                                                                   file=sys.stderr, flush=True))
    json.dump(ok, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for c in ok:
        print(f"{a.file}:{c['line']}: {c['from']} → {c['to']}   ({c['why']})")
    print(f"\ncandidates {len(ok)}, dropped by guard {len(bad)} → {a.out}")
    for b in bad[:20]:
        print(f"  ✗ {b['reason']}: {b.get('from')} → {b.get('to')}")
    failed = sum(1 for b in bad if b['reason'].startswith('chunk '))
    if failed:
        # A failed chunk is not "no errors": a silent zero candidates looks like clean text.
        print(f"⚠ chunks unread: {failed} — the list is incomplete", file=sys.stderr)
    return 1 if failed else 0


def _chunks(blocks: list[dict], size: int) -> list[dict]:
    out, cur, first = [], [], None
    for b in blocks:
        t = f"[{b['line']}] {b['text'].strip()}"
        if cur and sum(len(x) for x in cur) + len(t) > size:
            out.append({'line': first, 'text': '\n'.join(cur)})
            cur, first = [], None
        cur.append(t)
        first = first or b['line']
    if cur:
        out.append({'line': first, 'text': '\n'.join(cur)})
    return out


def _ask(model: str, prompt: str, timeout: float) -> str:
    from clacoto_tools.ai_.provider.ai_provider_registry import ai_provider_registry_get
    provider = ai_provider_registry_get(model)
    if not provider:
        raise ValueError(f"model '{model}' not found in the provider registry")
    clean = model.partition('/')[2]
    base, key = provider.raw_endpoint(clean)
    if not base:
        raise ValueError(f"no address for '{model}' — set LLM_<SIZE>_API_URL and LLM_API_KEY")
    # The strategy puts the name in the body: vLLM only knows the name it served the
    # model under (`LLM_MODEL` in the environment) and answers 404 to the registry tail.
    body = {'model': provider.raw_model(clean), 'temperature': 0.1, 'max_tokens': 4000,
            'messages': [{'role': 'user', 'content': prompt}]}
    body.update(provider.raw_body_no_thinking())
    r = httpx.post(f"{base.rstrip('/')}/chat/completions", json=body,
                   headers={'Authorization': f'Bearer {key}'}, timeout=timeout)
    r.raise_for_status()
    return ((r.json().get('choices') or [{}])[0].get('message') or {}).get('content') or ''


def _parse(answer: str) -> list[dict]:
    m = re.search(r'\[.*\]', answer, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [d for d in data if isinstance(d, dict) and 'from' in d and 'to' in d]


if __name__ == '__main__':
    sys.exit(main())
