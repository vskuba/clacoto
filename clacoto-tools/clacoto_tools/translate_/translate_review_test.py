"""Tests for `translate_review`: answer parsing, chunking, candidate guard, raw request, CLI — offline.

The model is never called: `_ask` is substituted with an answer function, and `_ask` itself is
checked with a stand-in registry (`ai.provider.ai_provider_registry` in sys.modules, no
`pydantic_ai` loaded) and a stand-in httpx. What gets checked decides the proofread's outcome:
whether a candidate is taken from the text or invented, which line its spot is, what landed in
JSON, and what is printed when a chunk goes unread."""
import json
import sys
import types

import pytest

import clacoto_tools.translate_.translate_review as review
from clacoto_tools.translate_.translate_review import _chunks, _parse, main, translate_review_chunk, translate_review_file


# ————— parsing the model's answer —————

def test_parse_reads_array_wrapped_in_prose():
    """The model added prose around the array — candidates still read, `why` is optional."""
    assert _parse('Вот находки: [{"from": "а", "to": "б", "why": "у"}, {"from": "в", "to": "г"}]') == \
        [{'from': 'а', 'to': 'б', 'why': 'у'}, {'from': 'в', 'to': 'г'}]


def test_parse_ignores_junk_and_candidates_without_replacement():
    """Strings instead of objects and a candidate without `to` — not a fix, they never reach the list."""
    assert _parse('[{"from": "а", "to": "б"}, "текст", 7, {"from": "в"}]') == [{'from': 'а', 'to': 'б'}]


def test_parse_returns_empty_when_answer_is_not_an_array():
    """No array and no empty `[]` in the answer — empty, not half a line turned into a fix."""
    assert _parse('Ошибок нет, текст хороший') == []
    assert _parse('') == []
    assert _parse('{"from": "а", "to": "б"}') == []
    assert _parse('мусор [] хвост') == []


# ————— cutting into chunks —————

def test_chunks_prefix_every_block_with_its_line():
    """Every block in a chunk starts with `[line]` — by these marks a candidate gets its line."""
    [chunk] = _chunks([{'line': 3, 'text': ' перший блок '}, {'line': 7, 'text': 'другий блок'}], 2500)
    assert chunk == {'line': 3, 'text': '[3] перший блок\n[7] другий блок'}


def test_chunks_cut_at_block_boundary_before_size():
    """A chunk is cut at a block boundary before exceeding `size`, not mid-phrase."""
    blocks = [{'line': 1, 'text': 'а' * 100}, {'line': 5, 'text': 'б' * 100}, {'line': 9, 'text': 'в' * 100}]
    chunks = _chunks(blocks, 250)
    assert [c['line'] for c in chunks] == [1, 9]
    assert '[5]' in chunks[0]['text'] and '[9]' not in chunks[0]['text']
    assert chunks[1]['text'].startswith('[9] ')


# ————— one chunk: the candidate guard —————

def test_chunk_accepts_candidate_and_marks_line_of_its_block(monkeypatch):
    """The candidate sits verbatim in the chunk — accepted; the line is the mark of the block it was found in."""
    _answer(monkeypatch, [{'from': 'Зібрані одним канатом', 'to': 'Зібрані в один канат', 'why': 'калька'}])
    chunk = {'line': 7, 'text': '[7] Студію названо ім’ям господині.\n[12] Зібрані одним канатом тим.'}
    ok, bad = translate_review_chunk(chunk)
    assert ok == [{'from': 'Зібрані одним канатом', 'to': 'Зібрані в один канат', 'why': 'калька', 'line': 12}]
    assert bad == []


def test_chunk_drops_candidate_model_invented(monkeypatch):
    """`from` absent from the chunk text — a model invention, dropped with a named reason."""
    _answer(monkeypatch, [{'from': 'видуманий рядок', 'to': 'інший', 'why': 'x'}])
    ok, bad = translate_review_chunk({'line': 4, 'text': '[4] Тут узагалі інший текст.'})
    assert ok == []
    assert bad == [{'from': 'видуманий рядок', 'to': 'інший', 'why': 'x', 'reason': 'not in text (model invention)'}]


def test_chunk_drops_candidate_touching_numbers(monkeypatch):
    """A candidate changing a digit is removed by the `translate_fixes` guard: the text is its own, but it edits a fact."""
    _answer(monkeypatch, [{'from': 'Версія 2.0 вийшла', 'to': 'Версія 2 вийшла', 'why': 'стиль'}])
    ok, bad = translate_review_chunk({'line': 2, 'text': '[2] Версія 2.0 вийшла виходом.'})
    assert ok == [] and [b['reason'] for b in bad] == ['changes digits/latin']


def test_chunk_prompt_names_languages_and_carries_block_text(monkeypatch):
    """The prompt: the language pair substituted, the chunk text inside, the answer asked for as a JSON array only."""
    calls = _answer(monkeypatch, [])
    translate_review_chunk({'line': 1, 'text': '[1] Кожна працює без будь-якої теми'}, src='Russian', dst='Ukrainian')
    prompt = calls[0]['prompt']
    assert 'Russian words' in prompt and 'native Ukrainian copy editor' in prompt
    assert '[1] Кожна працює без будь-якої теми' in prompt
    assert 'Return ONLY a JSON array' in prompt


# ————— the file as a whole —————

def test_file_asks_per_chunk_and_returns_candidates(tmp_path, monkeypatch):
    """The file: blocks go into chunks, candidates collect with a line number from the file."""
    page = _page(tmp_path, '<html>\n<body>\n<div>Кожна працює без будь-якої теми</div>\n'
                          '<p>Студія названа ім’ям господині</p>\n</body>\n</html>\n')
    calls = _answer(monkeypatch, [{'from': 'Студія названа', 'to': 'Студію названо', 'why': 'рід'}])
    ok, bad = translate_review_file(str(page), workers=1)
    assert ok == [{'from': 'Студія названа', 'to': 'Студію названо', 'why': 'рід', 'line': 4}]
    assert bad == [] and len(calls) == 1
    assert 'Кожна працює' in calls[0]['prompt']


def test_file_lines_filter_asks_only_that_range(tmp_path, monkeypatch):
    """`--lines 3-3`: the model sees only the blocks of that line range, no extra chunks are sent."""
    page = _page(tmp_path, '<html>\n<body>\n<div>Перший блок сторінки</div>\n'
                          '<p>Другий блок сторінки</p>\n</body>\n</html>\n')
    calls = _answer(monkeypatch, [])
    translate_review_file(str(page), lines=(3, 3), workers=1)
    assert len(calls) == 1
    assert 'Перший блок' in calls[0]['prompt'] and 'Другий блок' not in calls[0]['prompt']


def test_file_skips_blocks_shorter_than_a_word(tmp_path, monkeypatch):
    """A paragraph shorter than three characters is not run through the model: an extra request is extra money."""
    page = tmp_path / 'notes.txt'
    page.write_text('абв гд еж\n\nйк\n', encoding='utf-8')
    calls = _answer(monkeypatch, [])
    translate_review_file(str(page), workers=1)
    assert len(calls) == 1 and 'абв' in calls[0]['prompt']


def test_file_reports_dead_chunk_instead_of_clean_zero(tmp_path, monkeypatch):
    """A chunk fell over — that is not "no errors": the drop names the crash reason and the line number."""
    page = _page(tmp_path, '<html>\n<body>\n<div>Трохи тексту для одного куска</div>\n</body>\n</html>\n')
    _answer(monkeypatch, RuntimeError('мертва модель'))
    ok, bad = translate_review_file(str(page), workers=2)
    assert ok == []
    assert [b['reason'] for b in bad] == ['chunk from line 3: мертва модель']


def test_file_progress_counts_chunks(tmp_path, monkeypatch):
    """Progress is called per chunk with the running candidate count — by it the CLI goes silent and prints."""
    page = _page(tmp_path, '<html>\n<body>\n<div>' + 'а' * 3000 + ' абвг</div>\n<div>' + 'б' * 3000 +
                          ' абвг</div>\n</body>\n</html>\n')
    _answer(monkeypatch, [{'from': 'абвг', 'to': 'гдежз', 'why': 'w'}])
    seen = []
    translate_review_file(str(page), size=3050, workers=1, progress=lambda i, n, k: seen.append((i, n, k)))
    assert seen == [(1, 2, 1), (2, 2, 2)]


# ————— the raw request to the model —————

def test_ask_builds_chat_request_from_provider_strategy(monkeypatch):
    """The request: address from the strategy, model name from `raw_model` (not the registry tail), key in Bearer, timeout as asked."""
    sent = _provider(monkeypatch, ('https://gx.internal/v1/', 'sekret'), 'QwenLocal',
                     {'chat_template_kwargs': {'enable_thinking': False}}, answer='[]')
    assert review._ask('local/qwen-large', 'PROMPT', 30) == '[]'
    assert sent['url'] == 'https://gx.internal/v1/chat/completions'
    assert sent['headers'] == {'Authorization': 'Bearer sekret'} and sent['timeout'] == 30
    assert sent['json']['model'] == 'QwenLocal'
    assert sent['json']['messages'] == [{'role': 'user', 'content': 'PROMPT'}]
    assert sent['json']['chat_template_kwargs'] == {'enable_thinking': False}, 'thinking must be muted'


def test_ask_says_so_when_model_is_not_in_registry(monkeypatch):
    """An unknown model name — refusal naming it, not a request into the void."""
    _provider(monkeypatch, ('https://gx.internal/v1/', 'sekret'), 'QwenLocal', {}, provider=None)
    with pytest.raises(ValueError, match='not found in the provider registry'):
        review._ask('vx/yx', 'PROMPT', 1)


def test_ask_says_so_when_provider_has_no_address(monkeypatch):
    """The registry exists, the address does not — the refusal names the reason and the environment variable."""
    _provider(monkeypatch, ('', ''), 'QwenLocal', {})
    with pytest.raises(ValueError, match='no address'):
        review._ask('local/qwen-large', 'PROMPT', 1)


def test_ask_returns_empty_answer_when_payload_has_no_choices(monkeypatch):
    """An answer without `choices` (the gateway returned an error body) — an empty string, `_parse` turns it into an empty list."""
    _provider(monkeypatch, ('https://gx.internal/v1/', 'k'), 'QwenLocal', {}, payload={'detail': 'bad'})
    assert review._ask('local/qwen-large', 'PROMPT', 1) == ''
    assert _parse(review._ask('local/qwen-large', 'PROMPT', 1)) == []


def test_ask_propagates_http_error(monkeypatch):
    """HTTP 5xx — the exception goes out: the chunk guard sees the fallen chunk, not a silent zero."""
    _provider(monkeypatch, ('https://gx.internal/v1/', 'k'), 'QwenLocal', {}, status=503)
    with pytest.raises(RuntimeError, match='503'):
        review._ask('local/qwen-large', 'PROMPT', 1)


# ————— CLI —————

def test_main_writes_candidates_and_prints_them(tmp_path, monkeypatch, capsys):
    """CLI: candidates in `--out` and to stdout as a `file:line` address, a counter below."""
    page = _page(tmp_path, '<html>\n<body>\n<div>Студія названа ім’ям господині</div>\n</body>\n</html>\n')
    out = tmp_path / 'review.json'
    _answer(monkeypatch, [{'from': 'Студія названа', 'to': 'Студію названо', 'why': 'рід'}])
    rc = main([str(page), '--out', str(out), '--model', 'local/other'])
    printed = capsys.readouterr().out
    assert rc == 0
    assert json.loads(out.read_text(encoding='utf-8')) == [
        {'from': 'Студія названа', 'to': 'Студію названо', 'why': 'рід', 'line': 3}]
    assert f'{page}:3: Студія названа → Студію названо' in printed
    assert 'candidates 1, dropped by guard 0' in printed


def test_main_flags_unread_chunks_and_exits_one(tmp_path, monkeypatch, capsys):
    """An unread chunk — code 1 and a warning in stderr: a silent list would look like clean text."""
    page = _page(tmp_path, '<html>\n<body>\n<div>Текст, который модель не прочитала</div>\n</body>\n</html>\n')
    out = tmp_path / 'review.json'
    _answer(monkeypatch, RuntimeError('мертва модель'))
    rc = main([str(page), '--out', str(out)])
    captured = capsys.readouterr()
    assert rc == 1 and '⚠ chunks unread: 1' in captured.err
    assert 'candidates 0, dropped by guard 1' in captured.out
    assert json.loads(out.read_text(encoding='utf-8')) == []


# ————— stand-ins —————


def _answer(monkeypatch, payload):
    """An `_ask` fake: for any prompt it returns `payload` — a candidate list or a ready exception."""
    calls = []

    def ask(model, prompt, timeout):
        calls.append({'model': model, 'prompt': prompt, 'timeout': timeout})
        if isinstance(payload, Exception):
            raise payload
        return payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)

    monkeypatch.setattr(review, '_ask', ask)
    return calls


class _Resp:
    """The gateway's answer: `payload` is the response body, `status` the code the gateway replies with instead."""

    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status != 200:
            raise RuntimeError(f'HTTP {self.status}')

    def json(self):
        return self.payload


def _provider(monkeypatch, endpoint, body_model, no_thinking, provider='self', payload=None, answer='[]', status=200):
    """Registry and httpx under a stand-in: `_ask` assembles without `pydantic_ai` and without the network."""
    stub = types.SimpleNamespace(raw_endpoint=lambda name: endpoint, raw_model=lambda name: body_model,
                                 raw_body_no_thinking=lambda: no_thinking)
    registry = types.ModuleType('clacoto_tools.ai_.provider.ai_provider_registry')
    registry.ai_provider_registry_get = lambda name: stub if provider else None
    monkeypatch.setitem(sys.modules, 'clacoto_tools.ai_.provider.ai_provider_registry', registry)
    sent = {}

    def post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, json=json, headers=headers, timeout=timeout)
        return _Resp(payload if payload is not None else {'choices': [{'message': {'content': answer}}]}, status)

    monkeypatch.setattr(review, 'httpx', types.SimpleNamespace(post=post))
    return sent


def _page(tmp_path, html):
    page = tmp_path / 'index.html'
    page.write_text(html, encoding='utf-8')
    return page
