"""`image_sbi_test`: reverse image search without accounts — offline.

The browser container and the file host are doubles: what is checked is the
logic visible in the result, not the network. That is the three engine
addresses (with `url=` escaping), the different `blocked` and `nothing`
verdicts, the `## ` recognition heading, the social filter with a cap,
multipart upload and CLI parsing. Nothing leaves the process.
"""
import sys
import urllib.parse
import urllib.request
from pathlib import Path

# pytest slips this file's directory into sys.path; expand paths the way the layer's
# modules do, so `clacoto.*` resolves the way the root conftest lays it out.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import clacoto_path  # noqa: F401,E402  — spreads hooks/, scripts/ and src/ onto the path itself

import pytest

import clacoto.media_.image_.image_sbi as mod

_DEFAULT = object()  # "the page was never set" — unlike a passed None


# ————— engine addresses —————


def test_bing_sends_picture_through_query(monkeypatch):
    """Bing takes the link as `q=imgurl:` without escaping — that is how its input box works."""
    calls = _wire(monkeypatch)
    mod._engine('bing', 'http://h/a.png?x=1', '')
    (_, addr), = calls['goto']
    assert addr.startswith('https://www.bing.com/images/search?')
    assert 'q=imgurl:http://h/a.png?x=1' in addr


@pytest.mark.parametrize('engine,base', [
    ('yandex', 'https://yandex.com/images/search?rpt=imageview&url='),
    ('lens', 'https://lens.google.com/uploadbyurl?url='),
])
def test_yandex_and_lens_pass_url_only_quoted(monkeypatch, engine, base):
    """The picture's own parameters must not leak into the engine query: `url=` goes fully percent-encoded."""
    calls = _wire(monkeypatch)
    mod._engine(engine, 'https://catbox.moe/a.png?x=1&y=2', '')
    (_, addr), = calls['goto']
    assert addr == base + 'https%3A%2F%2Fcatbox.moe%2Fa.png%3Fx%3D1%26y%3D2'


def test_session_named_by_engine_and_goes_to_given_container(monkeypatch):
    """The session name says which engine sits in it; the container address comes from the argument."""
    calls = _wire(monkeypatch)
    mod._engine('lens', 'http://x/a.png', 'http://browser:9222')
    (name, base), = calls['open']
    assert name.startswith('sbi-lens-')
    assert base == 'http://browser:9222'
    assert calls['sid'][-1].endswith(name)  # goto/close go into the same session


def test_sessions_of_repeated_checks_do_not_collide(monkeypatch):
    """The name carries a token: without it two runs would sit in one tab and mix the results."""
    calls = _wire(monkeypatch)
    mod._engine('bing', 'http://x/a.png', '')
    mod._engine('bing', 'http://x/a.png', '')
    assert len(set(calls['names'])) == 2


# ————— verdict from the results —————


@pytest.mark.parametrize('signal,marker', [
    ('CAPTCHA required', 'captcha'),
    ('https://www.google.com/sorry/index', '/sorry'),
    ('our systems detected unusual traffic', 'unusual traffic'),
])
def test_captcha_words_are_blocked(monkeypatch, signal, marker):
    """A captcha is not confused with empty results: the direction is alive, the exit address must change."""
    got = _verdict(monkeypatch, signal + ' — но ничего не найдено')  # emptiness is in the text too
    assert got['status'] == 'blocked' and got['note'] == marker
    assert got['links'] == []  # links from a page that did not load are not an answer


def test_yandex_captcha_marker_survives_lowering(monkeypatch):
    got = _verdict(monkeypatch, 'Подтвердите, что запросы отправляли вы, а не робот.')
    assert got['status'] == 'blocked' and got['note'].lower() == 'подтвердите, что запросы'


@pytest.mark.parametrize('phrase', ['No results found', 'Find an image: пусто',
                                    'не удалось найти', 'did not match any files'])
def test_engines_silence_is_named_nothing(monkeypatch, phrase):
    """The engine's own words about emptiness — a `nothing` verdict, case does not matter."""
    got = _verdict(monkeypatch, phrase.upper())
    assert got['status'] == 'nothing' and got['note'] in mod.IMAGE_SBI_EMPTY


def test_empty_word_with_links_is_still_ok(monkeypatch):
    """Social links outweigh the word "пусто": results exist, since there is something to show."""
    got = _verdict(monkeypatch, 'no results', links=[{'href': 'https://x.com/user'}])
    assert got['status'] == 'ok' and got['links'] == ['https://x.com/user']


def test_recognition_heading_outranks_empty_words(monkeypatch):
    """The recognition heading IS the answer of anonymous results — it matters more than the formal emptiness of links."""
    got = _verdict(monkeypatch, 'no results\n## Фильм «Зеркало», 1979')
    assert got['status'] == 'ok' and got['note'] == 'Фильм «Зеркало», 1979'


def test_image_appears_heading_is_not_topic(monkeypatch):
    """A description of looks is not recognition: with an empty verdict it stays an empty verdict."""
    got = _verdict(monkeypatch, 'no results\n## Image appears to contain: cat')
    assert got['status'] == 'nothing'


def test_plain_results_are_ok_without_notes(monkeypatch):
    """No emptiness, no recognition, no social links — ordinary results, `ok` without notes."""
    got = _verdict(monkeypatch, 'similar images from 12 sites')
    assert got['status'] == 'ok' and got['note'] == 'results present' and got['links'] == []


def test_note_never_exceeds_hundred_chars(monkeypatch):
    """The note is on the procrustean bed: table printing does not splay with length."""
    got = _verdict(monkeypatch, '## ' + 'x' * 300)
    assert got['status'] == 'ok' and len(got['note']) == 100


def test_only_social_links_reach_answer(monkeypatch):
    """Only social networks are taken from the results — aggregator junk does not help the solution."""
    links = [{'href': 'https://vk.com/id1'},
             {'href': 'https://agg0.aggregator.ru/probnoe'},
             {'href': 'https://twitter.com/i/photo'},
             {'href': 'https://x.com/user'},
             {'href': 'https://example.com/page'}]
    got = _verdict(monkeypatch, 'results', links=links)
    assert got['links'] == ['https://vk.com/id1', 'https://twitter.com/i/photo',
                            'https://x.com/user']


def test_links_capped_at_twenty(monkeypatch):
    """Twenty is the ceiling: the table does not turn into a scroll."""
    links = [{'href': f'https://ok.ru/{i}'} for i in range(25)]
    got = _verdict(monkeypatch, 'results', links=links)
    assert len(got['links']) == 20


def test_page_without_text_is_error_not_empty(monkeypatch):
    """The container's empty answer is a broken read, not "the engine said empty"."""
    _wire(monkeypatch, page={})
    got = mod._engine('bing', 'http://x/a.png', '')
    assert got['status'] == 'error' and got['note'] == 'the page did not read'


def test_crash_inside_engine_is_error_and_session_extinguished(monkeypatch):
    """A crash mid-run — `error` with a trimmed note; the session is extinguished either way."""
    calls = _wire(monkeypatch, fail_on='goto', fail_text='E' * 300)
    got = mod._engine('bing', 'http://x/a.png', '')
    assert got == {'status': 'error', 'note': 'E' * 120, 'links': []}
    assert len(calls['close']) == 1


def test_engine_without_page_is_error(monkeypatch):
    """The double returned None instead of a page — that is also `error`, not a traceback outward."""
    _wire(monkeypatch, page=None)
    got = mod._engine('bing', 'http://x/a.png', '')
    assert got['status'] == 'error' and len(got['note']) <= 120


def test_session_open_failure_becomes_error_status(monkeypatch):
    _wire(monkeypatch, fail_on='open')
    got = mod._engine('bing', 'http://x/a.png', '')
    assert got['status'] == 'error'


# ————— spread across engines —————


def test_ready_link_not_reuploaded(monkeypatch):
    """A link on input — we ask the engines right away, the host has nothing to do."""
    seen = _ask(monkeypatch)
    res = mod.image_sbi_search('https://host/a.png')
    assert seen['host'] == []
    assert list(res) == list(mod.IMAGE_SBI_ENGINES)  # the output order is the default engine order
    assert [u for _, u, _ in seen['engine']] == ['https://host/a.png'] * 3


def test_file_goes_to_host_once(monkeypatch):
    """The file is uploaded exactly once, all engines look at the same link."""
    seen = _ask(monkeypatch)
    mod.image_sbi_search('/tmp/pic.png', engines=('bing', 'lens'))
    assert seen['host'] == ['/tmp/pic.png']
    assert [u for _, u, _ in seen['engine']] == ['http://upload/a.png'] * 2


def test_silent_host_means_error_everywhere(monkeypatch):
    """The host is silent — nothing to ask: every engine gets `error`, no browser opened."""
    seen = _ask(monkeypatch, host='')
    res = mod.image_sbi_search('/tmp/pic.png')
    assert seen['engine'] == []
    assert all(r['status'] == 'error' and 'upload' in r['note'] for r in res.values())


def test_silent_host_result_keeps_links_key(monkeypatch):
    seen = _ask(monkeypatch, host='')
    res = mod.image_sbi_search('/tmp/pic.png')
    assert all(r['links'] == [] for r in res.values())


def test_engine_subset_and_browser_forwarded(monkeypatch):
    """The engine list and the container address reach the request without losses."""
    seen = _ask(monkeypatch)
    res = mod.image_sbi_search('http://h/a.png', engines=('lens',), browser='http://b:1')
    assert list(res) == ['lens']
    assert seen['engine'] == [('lens', 'http://h/a.png', 'http://b:1')]


# ————— upload to the host —————


def test_host_sends_multipart_and_returns_bare_link(monkeypatch, tmp_path):
    """The cat takes keyless form-data: body, file name, a bare link in the answer."""
    seen = {}

    def fake(req, timeout=0):
        seen.update(url=req.full_url, body=req.data, timeout=timeout,
                    ctype=req.get_header('Content-type'), ua=req.get_header('User-agent'))
        return _Resp(b'\n https://files.catbox.moe/k9x.png \n')

    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    pic = tmp_path / 'a.png'
    pic.write_bytes(b'\x89PNG fake bytes')

    assert mod.image_sbi_host(pic) == 'https://files.catbox.moe/k9x.png'
    assert seen['url'] == mod.IMAGE_SBI_HOST_URL and seen['timeout'] == 60
    body = seen['body']
    assert b'name="reqtype"' in body and b'fileupload' in body
    assert b'name="fileToUpload"; filename="a.png"' in body
    assert b'\x89PNG fake bytes' in body
    assert str(tmp_path).encode() not in body  # the name, not the path with the home directory
    assert seen['ctype'] == 'multipart/form-data; boundary=x' and seen['ua'] == 'Mozilla/5.0'


def test_host_failure_answers_empty_string(monkeypatch, tmp_path):
    """The host fell — the answer is an empty string: by it image_sbi_search marks everyone `error`."""

    def fake(req, timeout=0):
        raise OSError('the host fell')

    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    pic = tmp_path / 'a.png'
    pic.write_bytes(b'x')
    assert mod.image_sbi_host(pic) == ''


# ————— CLI —————


def test_main_host_only_prints_link(monkeypatch, capsys):
    monkeypatch.setattr(mod, 'image_sbi_host', lambda src: 'https://h/a.png')
    assert mod.image_sbi_main(['a.png', '--host-only']) == 0
    assert capsys.readouterr().out.strip() == 'https://h/a.png'


def test_main_host_only_names_silence(monkeypatch, capsys):
    monkeypatch.setattr(mod, 'image_sbi_host', lambda src: '')
    assert mod.image_sbi_main(['a.png', '--host-only']) == 0
    assert 'the host is silent' in capsys.readouterr().out


def test_main_forwards_engines_and_browser(monkeypatch):
    seen = []
    monkeypatch.setattr(mod, 'image_sbi_search',
                        lambda src, engines=(), browser='': seen.append((src, engines, browser)) or {})
    assert mod.image_sbi_main(['a.png', '--engines', 'lens,yandex', '--browser', 'http://b:9']) == 0
    assert seen == [('a.png', ('lens', 'yandex'), 'http://b:9')]


def test_main_prints_table_with_indented_links(monkeypatch, capsys):
    monkeypatch.setattr(mod, 'image_sbi_search', lambda *a: {
        'bing': {'status': 'ok', 'note': 'results present', 'links': ['https://vk.com/id1']},
        'lens': {'status': 'blocked', 'note': 'captcha', 'links': []}})
    assert mod.image_sbi_main(['http://h/a.png']) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ['bing', 'ok', 'results', 'present']
    assert lines[1] != lines[1].lstrip() and lines[1].strip() == 'https://vk.com/id1'
    assert lines[2].split() == ['lens', 'blocked', 'captcha']


def test_main_demands_picture_without_default():
    with pytest.raises(SystemExit) as e:
        mod.image_sbi_main([])
    assert e.value.code == 2


# ————— helpers —————


def _wire(monkeypatch, page=_DEFAULT, fail_on='', fail_text='the container fell'):
    """Replaces the four browser_http_*; `fail_on` is which step falls and with what."""
    calls = {'open': [], 'names': [], 'sid': [], 'goto': [], 'close': []}
    resolved = {'text': 'results present', 'links': []} if page is _DEFAULT else page

    def fake_open(name, proxy='', base=''):
        if fail_on == 'open':
            raise RuntimeError(fail_text)
        calls['open'].append((name, base))
        calls['names'].append(name)
        calls['sid'].append('sid-' + name)
        return calls['sid'][-1]

    def fake_goto(sid, url, wait_until='', timeout_ms=0):
        calls['goto'].append((sid, url))
        if fail_on == 'goto':
            raise RuntimeError(fail_text)

    def fake_wait(sid, contains, tries=0, delay=0):
        if fail_on == 'wait':
            raise RuntimeError(fail_text)
        return resolved

    def fake_close(sid):
        calls['close'].append(sid)

    monkeypatch.setattr(mod, 'browser_http_open', fake_open)
    monkeypatch.setattr(mod, 'browser_http_goto', fake_goto)
    monkeypatch.setattr(mod, 'browser_http_wait', fake_wait)
    monkeypatch.setattr(mod, 'browser_http_close', fake_close)

    return calls


def _verdict(monkeypatch, text, links=None):
    """One `_engine` pass over a page with `text` and `links`."""
    _wire(monkeypatch, page={'text': text, 'links': [] if links is None else links})

    return mod._engine('bing', 'http://x/a.png', '')


def _ask(monkeypatch, host='http://upload/a.png'):
    """Doubles of image_sbi_host and _engine that record where they went and with what."""
    seen = {'host': [], 'engine': []}

    def fake_host(src):
        seen['host'].append(str(src))
        return host

    def fake_engine(engine, url, browser):
        seen['engine'].append((engine, url, browser))
        return {'status': 'ok', 'note': '', 'links': []}

    monkeypatch.setattr(mod, 'image_sbi_host', fake_host)
    monkeypatch.setattr(mod, '_engine', fake_engine)

    return seen


class _Resp:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body
