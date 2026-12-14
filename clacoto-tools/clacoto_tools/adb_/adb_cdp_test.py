"""Tests for the WebView shell of the application: transport, target pick, waits, navigation,
geometry and frame files — offline.

What is alive here is the parsing of `Runtime.evaluate` answers, the navigation rule by the final
address, the double serialization of localStorage, the CSS-to-screen pixel conversion and the
file naming. HTTP and external commands are substituted; time is a fake clock.
"""
import base64
import contextlib
import io
import json
import re
import time
from types import SimpleNamespace

import pytest
from PIL import Image

import clacoto.adb_.adb_cdp as cdp
from clacoto.adb_.adb_cdp import (_eval_value, _pick_target, _shot_path, _storage_js, _cli_out)


# ————— stand-ins —————

def _sock(url='ws://fake'):
    """Socket stand-in: remembers the sent frames and the closing."""
    s = SimpleNamespace(url=url, sent=[], closed=False, settimeout=lambda sec=None: None)
    s.close = lambda: setattr(s, 'closed', True)
    return s


def _clock(monkeypatch, now=None):
    """Clock: sleep moves monotonic — the waits pass without real seconds."""
    now = now if now is not None else [0.0]
    monkeypatch.setattr(time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(time, 'sleep', lambda s: now.__setitem__(0, now[0] + s))
    return now


def _patch_answers(monkeypatch, replies):
    """Transport answers by method: a single value or a queue (the last one repeats)."""
    calls = []
    monkeypatch.setattr(cdp, '_cdp_call', lambda s, i, m, p, t: (
        calls.append((m, i, p)),
        (v := replies.get(m, {})),
        (v := v.pop(0) if isinstance(v, list) and v[1:] else (v[0] if isinstance(v, list) else v)),
        (v if not isinstance(v, BaseException) else (_ for _ in ()).throw(v)))[-1])
    return calls


def _pages(*urls):
    return [{'title': '', 'url': u, 'ws': f'ws://target/{i}'} for i, u in enumerate(urls)]


def _patch_transport(monkeypatch):
    """Socket stand-in + list of targets: extra HTTP is not needed."""
    sock = _sock()
    monkeypatch.setattr(cdp, 'adb_ws_open', lambda url, timeout=5.0: sock)
    monkeypatch.setattr(cdp, 'adb_cdp_pages', lambda port=9222: _pages('https://localhost/menu.html'))
    return sock


# ————— one call through the transport —————

def test_call_skips_events_and_maps_errors(monkeypatch):
    """Events on the way are skipped; an error frame and a receive timeout become named errors."""
    got = ['{"method": "Page.loadEventFired", "params": {}}', '{"id": 7, "result": {"ok": 1}}']
    sock = _sock()
    monkeypatch.setattr(cdp, 'adb_ws_send', lambda s, payload: s.sent.append(json.loads(payload)))
    monkeypatch.setattr(cdp, 'adb_ws_recv', lambda s: got.pop(0))
    assert cdp._cdp_call(sock, 7, 'Page.enable', {'a': 1}, 5) == {'ok': 1}
    assert sock.sent == [{'id': 7, 'method': 'Page.enable', 'params': {'a': 1}}]

    monkeypatch.setattr(cdp, 'adb_ws_recv',
                        lambda s: '{"id": 1, "error": {"code": -32000, "message": "Not found"}}')
    with pytest.raises(RuntimeError, match='Runtime.evaluate: Not found'):
        cdp._cdp_call(_sock(), 1, 'Runtime.evaluate', {}, 5)

    monkeypatch.setattr(cdp, 'adb_ws_recv',
                        lambda s: (_ for _ in ()).throw(TimeoutError('timed out')))
    with pytest.raises(TimeoutError, match='the DevTools did not answer within 3 s'):
        cdp._cdp_call(_sock(), 2, 'Page.navigate', {}, 3)


# ————— eval: value, exceptions, target pick —————

def test_eval_returns_value_and_ends_the_socket(monkeypatch):
    """The value arrives, the socket is closed; the script exception is a RuntimeError; the target address is set by a substring."""
    sock = _patch_transport(monkeypatch)
    calls = []
    monkeypatch.setattr(cdp, '_cdp_call', lambda s, i, m, p, t: (
        calls.append((m, p)), {'result': {'value': {'a': 1}}})[1])
    assert cdp.adb_cdp_eval('document.title') == {'a': 1}
    assert calls[0][0] == 'Runtime.evaluate'
    assert calls[0][1]['returnByValue'] and calls[0][1]['awaitPromise']
    assert sock.closed, 'the socket is closed even on success'

    sock2 = _patch_transport(monkeypatch)
    monkeypatch.setattr(cdp, '_cdp_call', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no')))
    with pytest.raises(RuntimeError):
        cdp.adb_cdp_eval('1')
    assert sock2.closed

    with pytest.raises(RuntimeError, match='TypeError: nope'):
        _eval_value({'exceptionDetails': {'exception': {'description': 'TypeError: nope'}}})
    assert _eval_value({'result': {'value': 42}}) == 42
    assert _eval_value({}) is None

    monkeypatch.setattr(cdp, 'adb_cdp_pages', lambda port=9222: _pages(
        'https://localhost/evod_pdf.html', 'https://localhost/reserve.html'))
    opened = []
    monkeypatch.setattr(cdp, 'adb_ws_open', lambda url, timeout=5.0: opened.append(url) or _sock(url))
    monkeypatch.setattr(cdp, '_cdp_call', lambda *a, **k: {'result': {'value': 'ok'}})
    assert cdp.adb_cdp_eval('1', url_part='reserve') == 'ok'
    assert opened == ['ws://target/1']


# ————— the target list and the HTTP around it —————

def test_targets_are_filtered_and_picked_unambiguously(monkeypatch):
    """The target list is filtered by type; the target — only the unambiguous hit with ws; the HTTP answer is parsed, the refusal explains forward."""
    seen = []
    real_http = cdp._http_json   # will come in handy when we already check its body
    monkeypatch.setattr(cdp, '_http_json', lambda port, path: (
        seen.append(path),
        [{'type': 'page', 'title': 'BookingApp', 'url': 'https://localhost/reserve.html',
          'webSocketDebuggerUrl': 'ws://x/1'},
         {'type': 'other', 'url': 'ws://service'}])[-1])
    assert cdp.adb_cdp_pages() == [{'title': 'BookingApp', 'url': 'https://localhost/reserve.html',
                                    'ws': 'ws://x/1'}]
    assert seen == ['/json']

    pages = [{'url': 'https://localhost/reserve.html', 'ws': 'ws://1'},
             {'url': 'https://localhost/reserve_pdf.html', 'ws': 'ws://2'},
             {'url': 'https://localhost/menu.html', 'ws': ''}]
    assert _pick_target(pages, 'reserve_pdf')['ws'] == 'ws://2'
    with pytest.raises(RuntimeError, match='ambiguous'):
        _pick_target(pages, 'reserve')
    with pytest.raises(RuntimeError, match=r'reserve\.html'):   # the available are listed
        _pick_target(pages, 'absent')
    with pytest.raises(RuntimeError):   # a target without ws cannot be
        _pick_target(pages, 'menu')

    monkeypatch.setattr(cdp, 'adb_cdp_pages', lambda port=9222: [{'url': 'u', 'ws': ''}])
    with pytest.raises(RuntimeError, match='dead'):
        cdp._socket_target(9222)

    monkeypatch.setattr(cdp, '_http_json', real_http)   # further an honest parsing of the body and the refusal
    monkeypatch.setattr(cdp.urllib.request, 'urlopen',
                        lambda request, timeout=None: contextlib.closing(
                            io.BytesIO(b'[{"type": "page"}]')))
    assert cdp._http_json(9222, '/json') == [{'type': 'page'}]

    monkeypatch.setattr(cdp.urllib.request, 'urlopen',
                        lambda request, timeout=None: (_ for _ in ()).throw(
                            OSError(111, 'Connection refused')))
    with pytest.raises(RuntimeError, match='9222 does not answer'):
        cdp._http_json(9222, '/json')


# ————— forward and the application lifecycle —————

def test_forward_and_restart_run_app_lifecycle(monkeypatch):
    """pidof → forward → target list; the dead application is named, the silence is explained by the flag; restart is not endless."""
    seen = []
    monkeypatch.setattr(cdp, 'adb_run', lambda *a, **k: (
        seen.append(a), '31337 31338\n' if 'pidof' in a else '')[1])
    monkeypatch.setattr(cdp, 'adb_cdp_pages', lambda port=9222: [])
    got = cdp.adb_cdp_connect('com.x.app')
    assert got['pid'] == 31337
    assert ('forward', 'tcp:9222', 'localabstract:webview_devtools_remote_31337') in seen

    monkeypatch.setattr(cdp, 'adb_run', lambda *a, **k: '\n')
    with pytest.raises(RuntimeError, match='is not running'):
        cdp.adb_cdp_connect('com.x.app')

    monkeypatch.setattr(cdp, 'adb_run', lambda *a, **k: '111\n')
    monkeypatch.setattr(cdp, 'adb_cdp_pages', lambda port=9222: (_ for _ in ()).throw(
        RuntimeError('DevTools on port 9222 does not answer: refused')))
    with pytest.raises(RuntimeError, match='debuggable.*refused'):
        cdp.adb_cdp_connect('com.x.app')

    order = []
    monkeypatch.setattr(cdp, 'adb_app_stop', lambda p, **k: order.append('stop'))
    monkeypatch.setattr(cdp, 'adb_app_start', lambda p, **k: order.append('start'))
    monkeypatch.setattr(cdp, 'adb_app_wait', lambda p, **k: order.append('wait'))
    tries = []
    monkeypatch.setattr(cdp, 'adb_cdp_connect', lambda package, **k: (
        tries.append(1), {'pid': 7, 'port': 9222, 'pages': []} if len(tries) >= 3
        else (_ for _ in ()).throw(RuntimeError('does not answer')))[1])
    _clock(monkeypatch)
    assert cdp.adb_cdp_restart('com.x')['pid'] == 7
    assert order == ['stop', 'start', 'wait'] and len(tries) == 3

    monkeypatch.setattr(cdp, 'adb_cdp_connect',
                        lambda package, **k: (_ for _ in ()).throw(RuntimeError('dead')))
    _clock(monkeypatch)
    with pytest.raises(RuntimeError, match='did not answer within 3 s after the restart'):
        cdp.adb_cdp_restart('com.x', timeout=3)


# ————— storage: double serialization —————

def test_storage_js_double_encodes_and_seeds_back(monkeypatch):
    """The values are serialized twice, suspicious strings are refused before the first request; reload goes after the snapshot of the values."""
    js = _storage_js({'diaData': {'name': 'SCUBA'}})
    key, value = re.findall(r'localStorage\.setItem\(("(?:[^"\\]|\\.)*"), '
                            r'"((?:[^"\\]|\\.)*)"\)', js)[0]
    assert json.loads(key) == 'diaData'
    assert json.loads(json.loads('"' + value + '"')) == {'name': 'SCUBA'}

    touched = []
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda *a, **k: touched.append(a))
    for bad in ('{"a": 1}', ' [1, 2]'):
        with pytest.raises(ValueError, match='looks like ready JSON'):
            cdp.adb_cdp_storage({'key': bad})
    assert touched == []

    store = {}
    # the stand-in stores exactly the strings setItem passed — there is no double decoding
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda expr, **k: (
        [store.__setitem__(json.loads(k1), json.loads('"' + v1 + '"'))
         for k1, v1 in re.findall(r'localStorage\.setItem\(("(?:[^"\\]|\\.)*"), '
                                  r'"((?:[^"\\]|\\.)*)"\)', expr)],
        json.dumps({k2: store.get(k2) for k2 in json.loads(
            expr[expr.index('([') + 1:expr.index('.map')])})
        if expr.startswith('JSON.stringify(Object.fromEntries(') else None)[-1])
    got = cdp.adb_cdp_storage({'diaData': {'name': 'SCUBA'}, 'flag': True})
    assert got['seeded'] == ['diaData', 'flag']
    assert got['values'] == {'diaData': '{"name": "SCUBA"}', 'flag': 'true'}
    assert json.loads(store['diaData']) == {'name': 'SCUBA'}

    exprs = []
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda expr, **k: (
        exprs.append(expr), expr.startswith('JSON') and '{}' or None)[-1])
    now = _clock(monkeypatch)
    got = cdp.adb_cdp_storage({'k': 1}, reload=True)
    assert exprs[-1] == 'location.reload()' and now[0] > 0
    assert got['seeded'] == ['k']


# ————— waitfor —————

def test_waitfor_returns_first_truthy_and_rides_out_blip(monkeypatch):
    """The first truthy value is returned; a blinking target is ridden out, not a failure."""
    values = ['', '', 'ok']
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda expr, **k: values.pop(0))
    _clock(monkeypatch)
    assert cdp.adb_cdp_waitfor('window.ready') == 'ok'

    outcomes = [RuntimeError('target not found'), 5]
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda expr, **k: (
        outcomes.pop(0) if not isinstance(outcomes[0], BaseException)
        else (_ for _ in ()).throw(outcomes.pop(0))))
    _clock(monkeypatch)
    assert cdp.adb_cdp_waitfor('x', timeout=5) == 5


def test_waitfor_timeout_names_last_state(monkeypatch):
    """On timeout the last value is quoted; the eval diagnosis is kept."""
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda expr, **k: '')
    _clock(monkeypatch)
    with pytest.raises(TimeoutError, match="the last value is ''"):
        cdp.adb_cdp_waitfor('window.ready', timeout=1)

    monkeypatch.setattr(cdp, 'adb_cdp_eval',
                        lambda expr, **k: (_ for _ in ()).throw(RuntimeError('no target')))
    _clock(monkeypatch)
    with pytest.raises(TimeoutError, match='eval error'):
        cdp.adb_cdp_waitfor('x', timeout=1)


# ————— navigate: the needle by the final address —————

def test_navigate_waits_for_final_url(monkeypatch):
    """Navigation waits for the final address; the needle is compared already after the redirect."""
    _clock(monkeypatch)
    sock = _patch_transport(monkeypatch)
    calls = _patch_answers(monkeypatch, {'Runtime.evaluate': [
        {'result': {'value': 'https://localhost/loading.html'}},
        {'result': {'value': 'https://localhost/menu.html'}}]})
    url = 'https://localhost/menu.html'
    assert cdp.adb_cdp_navigate(url) == url
    assert [c[0] for c in calls][:2] == ['Page.enable', 'Page.navigate']
    assert calls[1][2] == {'url': url}
    assert sock.closed

    _clock(monkeypatch)
    _patch_transport(monkeypatch)
    _patch_answers(monkeypatch, {'Runtime.evaluate':
                                 [{'result': {'value': 'https://localhost/menu.html'}},
                                  {'result': {'value': 'https://localhost/reserve.html'}}]})
    assert cdp.adb_cdp_navigate('https://localhost/auth.html', url_part='reserve') == \
        'https://localhost/reserve.html'


def test_navigate_short_circuits_timeout_and_condition(monkeypatch):
    """The same address — success at once; timeout tells about the redirects; the condition waits on arrival."""
    _clock(monkeypatch)
    _patch_transport(monkeypatch)
    _patch_answers(monkeypatch, {'Runtime.evaluate':
                                 {'result': {'value': 'https://localhost/menu.html'}}})
    assert cdp.adb_cdp_navigate('https://localhost/menu.html',
                                url_part='no-such-needle') == 'https://localhost/menu.html'

    _clock(monkeypatch)
    _patch_transport(monkeypatch)
    _patch_answers(monkeypatch, {'Runtime.evaluate':
                                 {'result': {'value': 'https://localhost/login.html'}}})
    with pytest.raises(TimeoutError, match='reserve'):
        cdp.adb_cdp_navigate('https://localhost/reserve.html', timeout=1)

    _clock(monkeypatch)
    _patch_transport(monkeypatch)
    _patch_answers(monkeypatch, {'Runtime.evaluate':
                                 {'result': {'value': 'https://localhost/menu.html'}}})
    seen = []
    monkeypatch.setattr(cdp, 'adb_cdp_waitfor',
                        lambda expr, **k: seen.append((expr, k.get('url_part'))))
    cdp.adb_cdp_navigate('https://localhost/menu.html', waitfor='window.ready')
    assert seen == [('window.ready', 'https://localhost/menu.html')]


# ————— geometry —————

def test_geometry_from_window_dump(monkeypatch):
    """The status bar height from the window dump; the WebView origin — by its biggest window."""
    monkeypatch.setattr(cdp, 'adb_run', lambda *a, **k:
                        '    mAttrs={(0,0)(fillx91) gr=TOP ds=NONE appop=NONE ty=STATUS_BAR '
                        'fmt=IMMERSIVE_STICKY}')
    assert cdp._status_bar_height('') == 91
    monkeypatch.setattr(cdp, 'adb_run', lambda *a, **k: '')
    assert cdp._status_bar_height('') == 0

    monkeypatch.setattr(cdp, 'adb_ui_nodes', lambda **k: [
        {'class': 'android.webkit.WebView', 'bounds': (0, 100, 540, 700)},
        {'class': 'android.webkit.WebView', 'bounds': (0, 90, 1080, 2310)},
        {'class': 'android.widget.FrameLayout', 'bounds': (0, 0, 1080, 2400)},
    ])
    assert cdp._webview_origin('') == (0, 90)

    monkeypatch.setattr(cdp, 'adb_ui_nodes',
                        lambda **k: [{'class': 'android.widget.Button', 'bounds': (0, 0, 1, 1)}])
    with pytest.raises(RuntimeError, match='WebView'):
        cdp._webview_origin('')


def test_viewport_and_tap_map_css_to_screen(monkeypatch):
    """The viewport folds css and screen; the event goes by CSS coordinates, the answer — screen pixels."""
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda js, **k: {'dpr': 3, 'w': 360, 'h': 780})
    monkeypatch.setattr(cdp, 'adb_screen_size', lambda serial='': (1080, 2400))
    monkeypatch.setattr(cdp, '_webview_origin', lambda serial: (0, 90))
    assert cdp.adb_cdp_viewport() == {'dpr': 3.0, 'css_w': 360.0, 'css_h': 780.0,
                                      'screen_w': 1080, 'screen_h': 2400, 'x0': 0, 'y0': 90}

    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda js, **k: None)
    with pytest.raises(RuntimeError, match='geometry'):
        cdp.adb_cdp_viewport()

    seen = []
    monkeypatch.setattr(cdp, 'adb_cdp_eval',
                        lambda js, **k: {'x': 100.0, 'y': 20.0, 'w': 50.0, 'h': 10.0})
    monkeypatch.setattr(cdp, 'adb_cdp_viewport', lambda **k: {'x0': 0, 'y0': 66, 'dpr': 3.0})
    monkeypatch.setattr(cdp, '_cdp_touch', lambda port, url_part, x, y: seen.append((x, y)))
    assert cdp.adb_cdp_tap('#go') == (300, 126)
    assert seen == [(100.0, 20.0)]

    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda js, **k: None)
    with pytest.raises(RuntimeError, match='was not found'):
        cdp.adb_cdp_tap('#ghost')

    monkeypatch.setattr(cdp, 'adb_cdp_eval',
                        lambda js, **k: {'x': 0.0, 'y': 0.0, 'w': 0.0, 'h': 0.0})
    with pytest.raises(RuntimeError, match='invisible'):
        cdp.adb_cdp_tap('#hidden')


def test_element_rect_maps_items_to_screen_pixels(monkeypatch):
    """dpr=0 counts as one; the screen offset — by the status bar."""
    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda js, **k: {
        'count': 1, 'dpr': 2,
        'items': [{'tag': 'div', 'cls': 'cover', 'text': 'x',
                   'css': {'x': 10.0, 'y': 20.0, 'w': 30.0, 'h': 40.0}}]})
    monkeypatch.setattr(cdp, '_status_bar_height', lambda serial: 66)
    got = cdp.adb_cdp_element_rect('.cover')
    assert got['items'][0]['screen'] == {'x': 20, 'y': 106, 'w': 60, 'h': 80}
    assert got['selector'] == '.cover' and got['origin'] == {'x': 0, 'y': 66}

    monkeypatch.setattr(cdp, 'adb_cdp_eval', lambda js, **k: {
        'count': 1, 'dpr': 0,
        'items': [{'tag': 'i', 'cls': '', 'text': '',
                   'css': {'x': 10.0, 'y': 20.5, 'w': 30.0, 'h': 40.0}}]})
    monkeypatch.setattr(cdp, '_status_bar_height', lambda serial: 0)
    assert cdp.adb_cdp_element_rect('i')['items'][0]['screen'] == {'x': 10, 'y': 20, 'w': 30, 'h': 40}


# ————— element shot and the frame batch —————

def test_element_shot_writes_clip_and_names_it(tmp_path, monkeypatch):
    """The clip by css sizes, the file is named by the selector, the rectangle is taken from the IHDR of the frame."""
    buf = io.BytesIO()
    Image.new('RGB', (37, 23), 0).save(buf, format='PNG')
    b64, png = base64.b64encode(buf.getvalue()).decode(), buf.getvalue()
    monkeypatch.setattr(cdp, 'adb_cdp_element_rect', lambda selector, **k: {
        'count': 1, 'dpr': 3,
        'items': [{'css': {'x': 8.5, 'y': 12.0, 'w': 12.3, 'h': 7.6},
                   'screen': {'x': 26, 'y': 102, 'w': 37, 'h': 23}}]})
    sock = _sock()
    monkeypatch.setattr(cdp, 'adb_ws_open', lambda url, timeout=5.0: sock)
    monkeypatch.setattr(cdp, 'adb_cdp_pages', lambda port=9222: _pages('https://localhost/menu.html'))
    calls = _patch_answers(monkeypatch, {'Page.captureScreenshot': {'data': b64}})
    out = tmp_path / 'shots'
    got = cdp.adb_cdp_element_shot('.card-cover', str(out) + '/')
    assert (out / 'card-cover.png').read_bytes() == png
    assert got['rect'] == {'x': 26, 'y': 102, 'w': 37, 'h': 23}, \
        'the rectangle describes the written frame (IHDR), not the css×dpr theory'
    assert calls[0][2]['clip'] == {'x': 8.5, 'y': 12.0, 'width': 12.3, 'height': 7.6, 'scale': 1.0}
    assert sock.closed

    monkeypatch.setattr(cdp, 'adb_cdp_element_rect', lambda selector, **k: {
        'count': 1, 'dpr': 3,
        'items': [{'css': {'x': 0, 'y': 0, 'w': 1, 'h': 1},
                   'screen': {'x': 0, 'y': 0, 'w': 3, 'h': 3}}]})
    monkeypatch.setattr(cdp, 'adb_ws_open', lambda url, timeout=5.0: _sock())
    _patch_answers(monkeypatch, {'Page.captureScreenshot': {'data': ''}})
    with pytest.raises(RuntimeError, match='empty frame'):
        cdp.adb_cdp_element_shot('.x', str(tmp_path / 'a.png'))

    monkeypatch.setattr(cdp, 'adb_cdp_element_rect',
                        lambda selector, **k: {'count': 0, 'dpr': 1, 'items': []})
    with pytest.raises(RuntimeError, match='found nothing'):
        cdp.adb_cdp_element_shot('.ghost', str(tmp_path / 'a.png'))


def test_capture_all_survives_one_bad_url(tmp_path, monkeypatch):
    """One broken link does not drop the batch; the call to the application is single."""
    calls = []
    monkeypatch.setattr(cdp, 'adb_cdp_connect', lambda *a, **k: calls.append('connect') or {'pages': []})
    monkeypatch.setattr(cdp, 'adb_cdp_navigate', lambda url, **k: (
        calls.append(url), None if 'bad' not in url
        else (_ for _ in ()).throw(TimeoutError('navigate: the href did not change')))[1])
    monkeypatch.setattr(cdp, '_screencap_png_raw', lambda serial: b'\x89PNG-raw')
    _clock(monkeypatch)
    out = tmp_path / 'shots'
    rows = cdp.adb_cdp_capture_all('com.x', ['https://localhost/menu.html',
                                             'https://localhost/bad.html'], str(out))
    assert (out / 'menu.png').read_bytes() == b'\x89PNG-raw'
    assert rows[0]['file'].endswith('menu.png') and 'error' not in rows[0]
    assert rows[1]['error'].startswith('navigate')
    assert calls.count('connect') == 1


def test_shot_path_names_file_and_output_form(tmp_path):
    """The file name by the link path, collisions are numbered; the CLI output — in JSON form."""
    got = _shot_path(tmp_path, 'https://localhost/menu.html')
    assert got == tmp_path / 'menu.png'
    got.touch()
    assert _shot_path(tmp_path, 'https://localhost/menu.html') == tmp_path / 'menu-1.png'
    assert _shot_path(tmp_path, 'https://localhost/a b.html') == tmp_path / 'a-b.png'
    assert _shot_path(tmp_path, 'https://localhost/') == tmp_path / 'page.png'

    assert _cli_out(True, as_json=True) == 'true'
    assert _cli_out(None, as_json=True) == 'null'
    assert _cli_out('hello', as_json=True) == '"hello"'
    assert _cli_out(True, as_json=False) == 'True'