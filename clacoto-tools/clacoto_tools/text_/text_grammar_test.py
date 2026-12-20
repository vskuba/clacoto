"""Tests for `text_grammar`: text places in HTML, markup-safe fixing, chunking — offline.

LanguageTool is never started: `_lt_request`/`urllib` are substituted, files are
built in `tmp_path`. What gets checked is the module's own decisions: what
counts as visible text, where a replacement must miss, how offsets map back
into the source file, and how the fix escapes by place.
"""
import io
import json
import urllib.error
import urllib.parse

import pytest

import clacoto_tools.text_.text_grammar as g
from clacoto_tools.text_.text_grammar import (
    main, text_grammar_apply, text_grammar_blocks, text_grammar_check,
    text_grammar_file, text_grammar_regions, text_grammar_server,
    _escape_for, _js_literals, _lt_alive, _lt_request, _visible,
)


# ————— what counts as visible text —————

def test_regions_text_outside_tags_is_judged():
    """Text nodes outside markup are `text` regions; the slice is the text itself."""
    raw = '<p>Клікни</p> спраўці'
    slices = [raw[r['start']:r['end']] for r in text_grammar_regions(raw) if r['kind'] == 'text']
    assert 'Клікни' in slices and ' спраўці' in slices


def test_regions_skip_style_and_pre():
    """Inside `<style>`/`<pre>` there is no text: no region, no slice."""
    raw = '<style>.x{content:"дзіва"}</style><pre>код 漢</pre><p>текст</p>'
    pieces = [raw[r['start']:r['end']] for r in text_grammar_regions(raw)]
    assert all('дзіва' not in p and 'код' not in p for p in pieces)
    assert any('текст' in p for p in pieces)


def test_regions_comments_are_not_text():
    """An HTML comment is not visible text."""
    raw = '<!-- правь human -->'
    assert [r for r in text_grammar_regions(raw) if raw[r['start']:r['end']].strip()] == []


def test_regions_text_attrs_only_and_their_quotes():
    """title/alt with Cyrillic are judged; src with Cyrillic is not: it does not reach the eye."""
    raw = '<img alt="Підпис" src="/x?q=вопрос" title=\'Загаловак\'>'
    regions = {raw[r['start']:r['end']]: r for r in text_grammar_regions(raw) if r['kind'] == 'attr'}
    assert set(regions) == {'Підпис', 'Загаловак'}
    assert regions['Підпис']['quote'] == '"' and regions['Загаловак']['quote'] == "'"


def test_regions_js_literals_with_cyrillic_only_comments_skipped():
    """In `<script>` — only literals with Cyrillic; a string in a comment is not a target."""
    raw = "<script>var a=1; // коментар \"щось\"\nvar b='привіт';</script>"
    regions = [r for r in text_grammar_regions(raw) if r['kind'] == 'js']
    assert [raw[r['start']:r['end']] for r in regions] == ['привіт']
    assert regions[0]['quote'] == "'"


def test_js_literals_escapes_and_backticks():
    """An escaped apostrophe does not close the literal; a backtick is a literal too."""
    src = "s='a\\'b'; t=`кіль`;"
    spans = [(src[s:e], q) for s, e, q in _js_literals(src, 0)]
    assert spans == [("a\\'b", "'"), ('кіль', '`')]


def test_visible_js_flattens_and_text_unescapes():
    """The JS phrase for checking: tags, `${…}` and `\n` collapsed; html entities expanded."""
    assert _visible('Клікни <b>по</b> ${x} &amp; кінь', 'js') == 'Клікни по   & кінь'
    assert _visible('П&amp;Д', 'text') == 'П&Д'


# ————— blocks: inline tags do not break a phrase —————

def test_blocks_inline_tag_merges_and_cyrillic_filter():
    """`<b>` does not break a phrase; a block without Cyrillic does not go to the check."""
    blocks = text_grammar_blocks('<p>Клікни <b>по</b> спраўці</p><p>ok plain</p>')
    assert [(b['text'], b['line'], b['kind']) for b in blocks] == \
        [('Клікни по спраўці', 1, 'text')]


def test_blocks_line_numbers_count_from_raw():
    """The line number follows the raw file; bare text outside tags is a block too."""
    blocks = text_grammar_blocks('заголовок\n<p>текст</p>')
    assert [(b['text'].strip(), b['line']) for b in blocks] == [('заголовок', 1), ('текст', 2)]


# ————— escaping the replacement by place —————

def test_escape_for_js_region():
    """Replacement inside a JS literal: backslash doubles, the quote is escaped."""
    assert _escape_for({'kind': 'js', 'quote': "'"}, "зв'язок") == "зв\\'язок"
    assert _escape_for({'kind': 'js', 'quote': "`"}, 'x ${a}') == 'x \\${a}'


def test_escape_for_attr_region():
    """An attribute quote must not close it: double — `&quot;`, apostrophe — `&#39;`."""
    assert _escape_for({'kind': 'attr', 'quote': '"'}, 'A & "B"') == 'A &amp; &quot;B&quot;'
    assert _escape_for({'kind': 'attr', "quote": "'"}, "O'k <b>") == 'O&#39;k &lt;b>'


def test_escape_for_text_html_vs_plain():
    """In html text — `<`/`&`; in a plain file — no escaping at all."""
    assert _escape_for({'kind': 'text'}, 'a < b & c "d"') == 'a &lt; b &amp; c "d"'
    assert _escape_for({'kind': 'text', 'html': False}, 'a < b & c') == 'a < b & c'


# ————— checking: chunk offsets and response parsing —————

def test_check_remaps_offsets_across_chunks(monkeypatch):
    """A chunk boundary falls on a paragraph; the finding's offset maps back into the source text."""
    chunks = []

    def fake(chunk, lang, url, disabled):
        chunks.append(chunk)
        return [{'offset': 4, 'length': 3, 'message': '', 'replacements': []}] if chunk == 'cdefghij' else []

    monkeypatch.setattr(g, '_lt_request', fake)
    monkeypatch.setattr(g, 'CHUNK_CHARS', 8)
    text = 'ab\n\ncdefghijklmnop'
    [hit] = text_grammar_check(text)
    assert chunks == ['ab\n\n', 'cdefghij', 'klmnop']
    assert hit['offset'] == 8 and hit['word'] == 'ghi'      # 4 (before the chunk) + 4 (inside it)


def test_check_extracts_fields_and_caps_replacements(monkeypatch):
    """rule/category are taken from the LT answer, no more than five suggestions."""
    def fake(chunk, lang, url, disabled):
        return [{'offset': 0, 'length': 4,
                 'message': 'русизм', 'replacements': [{'value': str(i)} for i in range(7)],
                 'rule': {'id': 'UK_RUSISMS', 'category': {'id': 'grammar'}}}]

    monkeypatch.setattr(g, '_lt_request', fake)
    [hit] = text_grammar_check('питаня тут')
    assert hit['rule'] == 'UK_RUSISMS' and hit['category'] == 'grammar'
    assert hit['replacements'] == ['0', '1', '2', '3', '4'] and hit['message'] == 'русизм'


def test_check_empty_match_gives_empty_fields(monkeypatch):
    """A bare match without rule/message — empty fields, not a KeyError."""
    monkeypatch.setattr(g, '_lt_request', lambda *_, **__: [{'offset': 0, 'length': 1}])
    [hit] = text_grammar_check('а')
    assert hit['rule'] == '' and hit['message'] == '' and hit['replacements'] == []


def test_check_passes_lang_url_and_disabled(monkeypatch):
    """Language, address and disabled rules reach the request as they are."""
    seen = {}

    def fake(chunk, lang, url, disabled):
        seen.update(lang=lang, url=url, disabled=disabled)
        return []

    monkeypatch.setattr(g, '_lt_request', fake)
    text_grammar_check('текст', lang='uk', url='http://lt:9', disabled=('R1', 'R2'))
    assert seen == {'lang': 'uk', 'url': 'http://lt:9', 'disabled': ('R1', 'R2')}


def test_lt_request_builds_form_and_sends_to_v2_check(monkeypatch):
    """The `text`/`language`/`disabledRules` form to `/v2/check` — the LanguageTool API contract."""
    sent = {}

    def fake(req, timeout=None):
        sent['url'] = req.full_url
        sent['form'] = urllib.parse.parse_qs(req.data.decode())
        return _Resp(json.dumps({'matches': [{'offset': 0, 'length': 1}]}))

    monkeypatch.setattr(g.urllib.request, 'urlopen', fake)
    assert _lt_request('привіт', 'uk', 'http://x/', ('R1', 'R2')) == [{'offset': 0, 'length': 1}]
    assert sent['url'] == 'http://x/v2/check'
    assert sent['form']['text'] == ['привіт'] and sent['form']['language'] == ['uk']
    assert sent['form']['disabledRules'] == ['R1,R2']


def test_lt_request_retries_429_then_succeeds(monkeypatch):
    """Over the limit — a pause and a retry; the second attempt answers."""
    sleeps = []
    monkeypatch.setattr(g.time, 'sleep', sleeps.append)
    boom = urllib.error.HTTPError('http://x', 429, 'too many', {}, None)
    replies = [boom, _Resp(json.dumps({'matches': []}))]

    def fake(req, timeout=None):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(g.urllib.request, 'urlopen', fake)
    assert _lt_request('t', 'uk', 'http://x', ()) == []
    assert sleeps == [15]                                   # 15 * (attempt+1), one pause


def test_lt_request_429_forever_raises(monkeypatch):
    """Four 429s in a row — not an infinite loop: the fourth raises outward."""
    monkeypatch.setattr(g.time, 'sleep', lambda _s: None)

    def fake(req, timeout=None):
        raise urllib.error.HTTPError('http://x', 429, 'too many', {}, None)

    monkeypatch.setattr(g.urllib.request, 'urlopen', fake)
    with pytest.raises(urllib.error.HTTPError):
        _lt_request('t', 'uk', 'http://x', ())


def test_lt_request_network_error_retries_three_times(monkeypatch):
    """Network down — three 3 s pauses, the fourth attempt decides."""
    sleeps = []
    monkeypatch.setattr(g.time, 'sleep', sleeps.append)
    state = {'n': 0}

    def fake(req, timeout=None):
        state['n'] += 1
        if state['n'] <= 3:
            raise urllib.error.URLError('no connection')
        return _Resp(json.dumps({'matches': ['ok']}))

    monkeypatch.setattr(g.urllib.request, 'urlopen', fake)
    assert _lt_request('t', 'uk', 'http://x', ()) == ['ok']
    assert sleeps == [3, 3, 3]


def test_server_alive_answers_are_enough(monkeypatch):
    """It answers — no docker at all: the address is returned, the container untouched."""
    monkeypatch.setattr(g, '_lt_alive', lambda url: True)
    monkeypatch.setattr(g.subprocess, 'run', _boom_run)
    assert text_grammar_server('http://example:8010') == 'http://example:8010'


def test_server_dead_remote_url_raises_without_docker(monkeypatch):
    """A foreign address is silent — not ours to bring up: an exception, no docker call."""
    monkeypatch.setattr(g, '_lt_alive', lambda url: False)
    monkeypatch.setattr(g.subprocess, 'run', _boom_run)
    with pytest.raises(RuntimeError):
        text_grammar_server('http://api.example')


def test_server_starts_existing_container(monkeypatch):
    """Local one silent, container exists — `docker start`, not a from-scratch `run`."""
    cmds = []
    alive = iter((False, True))
    monkeypatch.setattr(g, '_lt_alive', lambda url: next(alive))
    monkeypatch.setattr(g.subprocess, 'run',
                        lambda cmd, **kw: (cmds.append(cmd), type('R', (), {'stdout': 'languagetool'}))[1]())
    assert text_grammar_server('http://localhost:8010') == 'http://localhost:8010'
    assert ['docker', 'start', 'languagetool'] in cmds
    assert not any(cmd[:2] == ['docker', 'run'] for cmd in cmds)


def test_server_run_maps_port_from_url(monkeypatch):
    """No container — `docker run -d` with the port mapped from the address."""
    cmds = []
    alive = iter((False, True))
    monkeypatch.setattr(g, '_lt_alive', lambda url: next(alive))
    monkeypatch.setattr(g.subprocess, 'run',
                        lambda cmd, **kw: (cmds.append(cmd), type('R', (), {'stdout': ''}))[1]())
    assert text_grammar_server('http://localhost:8012') == 'http://localhost:8012'
    run = next(c for c in cmds if c[:2] == ['docker', 'run'])
    assert '-p' in run and '127.0.0.1:8012:8010' in run


def test_server_timeout_raises(monkeypatch):
    """Did not come up in time — RuntimeError with a hint about docker logs."""
    monkeypatch.setattr(g, '_lt_alive', lambda url: False)
    monkeypatch.setattr(g.subprocess, 'run',
                        lambda cmd, **kw: type('R', (), {'stdout': ''})())
    with pytest.raises(RuntimeError, match='docker logs'):
        text_grammar_server('http://localhost:8010', wait_s=0)


def test_lt_alive_true_only_on_status_200(monkeypatch):
    """Alive — 200 only; any other answer and any exception — dead."""
    class _Status:
        def __init__(self, status):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(g.urllib.request, 'urlopen', lambda req, timeout=None: _Status(503))
    assert _lt_alive('http://x') is False
    monkeypatch.setattr(g.urllib.request, 'urlopen', lambda req, timeout=None: _Status(200))
    assert _lt_alive('http://x') is True
    monkeypatch.setattr(g.urllib.request, 'urlopen', lambda req, timeout=None: (_ for _ in ()).throw(TimeoutError))
    assert _lt_alive('http://x') is False


# ————— file: findings with line and context —————

def test_file_plain_text_maps_finding_line_and_context(tmp_path, monkeypatch):
    """In .txt the paragraph join is chunked — the finding's line is computed from the source."""
    def fake(chunk, lang, url, disabled):
        off = chunk.find('другий')
        return [{'offset': off, 'length': 6, 'message': '', 'replacements': []}] if off >= 0 else []

    monkeypatch.setattr(g, '_lt_request', fake)
    (tmp_path / 'a.txt').write_text('абзац перший\nдругий рядок\n\nтретій абзац', encoding='utf-8')
    [hit] = text_grammar_file(str(tmp_path / 'a.txt'))
    assert hit['line'] == 1 and hit['kind'] == 'text'
    assert '⟦другий⟧' in hit['context']


def test_file_html_reports_kind_of_place(tmp_path, monkeypatch):
    """In html the finding names the place: a text node or an attribute."""
    monkeypatch.setattr(g, '_lt_request',
                        lambda chunk, lang, url, disabled:
                        [{'offset': chunk.find('по'), 'length': 2, 'message': '', 'replacements': []}]
                        if 'по' in chunk else [])
    (tmp_path / 'a.html').write_text('шапка\n<img alt="Підпис по кінцем">', encoding='utf-8')
    [hit] = text_grammar_file(str(tmp_path / 'a.html'))
    assert hit['kind'] == 'attr' and hit['line'] == 2 and '⟦по⟧' in hit['context']


# ————— fixing: text only, markup intact —————

def test_apply_replaces_only_visible_text(tmp_path):
    """Visible text — yes; a URL, a class name and a word form — no."""
    path = tmp_path / 'i.html'
    path.write_text('<p>вопрос</p>\n<a href="/x?q=вопрос" class="вопрос-клас">вопроси</a>',
                    encoding='utf-8')
    res = text_grammar_apply(str(path), [{'from': 'вопрос', 'to': 'питаня'}])
    assert res == [{'from': 'вопрос', 'to': 'питаня', 'hits': 1}]
    assert path.read_text(encoding='utf-8') == \
        '<p>питаня</p>\n<a href="/x?q=вопрос" class="вопрос-клас">вопроси</a>'


def test_apply_escapes_by_place(tmp_path):
    """The replacement lives inside its quote: JS — `\\'`, HTML text — `&amp;`."""
    path = tmp_path / 'i.html'
    path.write_text("<script>var s='зачинати';</script>\n<p>A &amp; B</p>", encoding='utf-8')
    res = text_grammar_apply(str(path), [{'from': 'зачинати', 'to': "з'ясувати"},
                                         {'from': 'A & B', 'to': 'X & Y'}])
    assert [r['hits'] for r in res] == [1, 1]                     # 'A & B' was also found inside `&amp;`
    assert path.read_text(encoding='utf-8') == \
        "<script>var s='з\\'ясувати';</script>\n<p>X &amp; Y</p>"


def test_apply_js_comment_and_code_untouched(tmp_path):
    """A word in a JS comment and outside literals is not a fix target."""
    path = tmp_path / 'i.html'
    path.write_text("<script>// зачынати заўвага\nvar зачынати = 'зачынати';</script>", encoding='utf-8')
    res = text_grammar_apply(str(path), [{'from': 'зачынати', 'to': 'пачаць'}])
    assert res[0]['hits'] == 1
    text = path.read_text(encoding='utf-8')
    assert '// зачынати заўвага' in text and 'var зачынати =' in text and "'пачаць'" in text


def test_apply_dry_run_changes_nothing(tmp_path):
    """--dry-run counts hits; the file stays byte for byte the same."""
    path = tmp_path / 'i.html'
    before = '<p>вопрос</p>'
    path.write_text(before, encoding='utf-8')
    res = text_grammar_apply(str(path), [{'from': 'вопрос', 'to': 'питаня'}], dry_run=True)
    assert res[0]['hits'] == 1
    assert path.read_text(encoding='utf-8') == before


def test_apply_plain_file_no_escaping(tmp_path):
    """Outside html there is no HTML escaping: `<`/`&` in the fix go through as is."""
    path = tmp_path / 'note.txt'
    path.write_text('a<b tag', encoding='utf-8')
    res = text_grammar_apply(str(path), [{'from': 'a<b', 'to': 'c&d'}])
    assert res[0]['hits'] == 1 and path.read_text(encoding='utf-8') == 'c&d tag'


def test_apply_non_word_part_untouched_by_default(tmp_path):
    """`word` by default — boundaries aware of Cyrillic: `вопрос` does not touch `вопроси`."""
    path = tmp_path / 'n.txt'
    path.write_text('вопрос и вопроси', encoding='utf-8')
    res = text_grammar_apply(str(path), [{'from': 'вопрос', 'to': 'питаня'}])
    assert res[0]['hits'] == 1 and path.read_text(encoding='utf-8') == 'питаня и вопроси'
    res = text_grammar_apply(str(path), [{'from': 'питаня', 'to': 'вопрос', 'word': False}])
    assert res[0]['hits'] == 1 and path.read_text(encoding='utf-8') == 'вопрос и вопроси'


# ————— CLI: the exit code —————

def test_cli_apply_exit_code_marks_silent_miss(tmp_path, capsys):
    """Zero hits for any fix — exit 1: a silent miss will not pass."""
    path = tmp_path / 'i.html'
    path.write_text('<p>є тілько це</p>', encoding='utf-8')
    fixes = tmp_path / 'f.json'
    fixes.write_text(json.dumps([{'from': 'є', 'to': 'е'},
                                 {'from': 'немає', 'to': 'нема'}]), encoding='utf-8')
    assert main(['apply', str(path), '--fixes', str(fixes)]) == 1
    assert 'fixes, 1 with no hits' in capsys.readouterr().out


def test_cli_check_text_prints_findings(monkeypatch, capsys):
    """`check --text`: the address comes from the server, findings print with a summary."""
    monkeypatch.setattr(g, 'text_grammar_server', lambda url: 'http://lt:1')
    monkeypatch.setattr(g, '_lt_request',
                        lambda chunk, lang, url, disabled:
                        [{'offset': 0, 'length': 6, 'message': 'м', 'replacements': [{'value': 'п'}],
                          'rule': {'id': 'R', 'category': {'id': 'C'}}}])
    assert main(['check', '--text', 'кликни тут']) == 0
    out = capsys.readouterr().out
    assert 'кликни' in out and '1 findings' in out and 'R:' in out


class _Resp(io.StringIO):
    """The urlopen answer: a context manager + a readable JSON body."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ————— server: whether to bring it up —————

def _boom_run(*a, **k):
    raise AssertionError('do not touch docker')
