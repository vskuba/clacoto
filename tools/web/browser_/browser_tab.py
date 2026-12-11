"""Уже открытая вкладка живого Chrome: найти по адресу, прочитать текст, снять кадр — не трогая её.

Случай, ради которого модуль: человек **сам вошёл** на сайт (банк, Payoneer, почта —
там, где вход с паролем, SMS и секретными вопросами агенту не доверяют) в Chrome,
запущенном с `--remote-debugging-port`, и просит «посмотри». Остальные инструменты
слоя открывают страницу заново (`page.goto`): для такого сайта это лишний переход,
иногда — повторная проверка входа, а форма, которую человек заполнил, пропадает.
Здесь — только чтение того, что уже на экране.

Почему не Playwright, а голый CDP по websocket одной вкладки: `connect_over_cdp`
опрашивает **все** вкладки, и одна зависшая вешает подключение целиком (подробно —
`browser_cdp_unstick`). Здесь соединение идёт к одной нужной вкладке, остальные не
трогаются вовсе.

Текст — тем же разбором, что `browser_read_page` (`BROWSER_READ_JS`): видимое, со
структурой, без скрытых шаблонов.

Кроме чтения вкладка умеет жить своей жизнью: `browser_tab_open` открывает адрес,
дочитывается до стабильного текста и закрывает вкладку (тот же цикл «открыл — прочитал
— закрыл», который раньше писали заново на каждый сайт); `browser_tab_chrome` поднимает
сам Chrome так, чтобы он пережил окончание сессии агента (логин не теряется); формы —
в `browser_tab_form` (читать `form`, заполнять `fill`): по одной вкладке, без
Playwright и без нажатия «Отправить».

```bash
PYTHONPATH=.clacoto/core python -m browser_.browser_tab list
PYTHONPATH=.clacoto/core python -m browser_.browser_tab read payoneer --shot /tmp/p.png
PYTHONPATH=.clacoto/core python -m browser_.browser_tab chrome
PYTHONPATH=.clacoto/core python -m browser_.browser_tab form upwork
PYTHONPATH=.clacoto/core python -m browser_.browser_tab fill upwork "Hourly rate=25"
PYTHONPATH=.clacoto/core python -m browser_.browser_tab open https://www.upwork.com
```

⚠ Чтение вкладку не меняет; `fill` меняет поля, но кнопок не нажимает. ⚠ Текст
таких страниц — личные данные: в память и внешние сервисы его не отправлять.
"""
import argparse
import base64
import json
import os
import socket
import subprocess
import time
import urllib.request
from urllib.parse import quote, urlsplit

from adb_.adb_ws import adb_ws_open, adb_ws_recv, adb_ws_send
from browser_.browser_read import (BROWSER_READ_JS, BROWSER_READ_LINK_LIMIT,
                                   BROWSER_READ_LINK_TEXT_LIMIT, BROWSER_READ_TEXT_LIMIT,
                                   browser_read_squeeze)

BROWSER_TAB_CDP = 'http://127.0.0.1:9223'
BROWSER_TAB_TIMEOUT = 20.0

# Профиль, в котором человек держит живые входы; запуск без него — чистый Chrome
# без cookies, и смысл всего модуля теряется.
BROWSER_TAB_CHROME_PROFILE = '~/.freelanceai-chrome'
BROWSER_TAB_CHROME_BIN = 'google-chrome'
BROWSER_TAB_CHROME_WAIT = 20.0    # секунд, сколько ждём, пока Chrome поднимет DevTools
BROWSER_TAB_OPEN_TIMEOUT = 30.0   # секунд на document.readyState == 'complete'
BROWSER_TAB_STABLE = 1.5          # знаков текст не растёт — страница догрузилась

# Состояние загрузки одним вызовом: адрес, готовность и сколько знаков видно — по ним
# видно, что SPA дорисовалась, не читая каждый раз страницу целиком.
BROWSER_TAB_PROGRESS_JS = r"""
([selector]) => {
  const el = document.querySelector(selector) || document.body;
  return {ready: document.readyState, href: location.href, title: document.title,
          chars: el ? String(el.innerText || '').length : 0};
}
"""


def browser_tab_list(cdp: str = BROWSER_TAB_CDP) -> list:
    """
    Открытые вкладки живого Chrome: `[{id, url, title}]`.

    Ищут словами: какие вкладки открыты в chrome; список вкладок браузера по cdp;
    найти открытую вкладку по адресу.
    """
    with urllib.request.urlopen(f"{cdp.rstrip('/')}/json", timeout=5) as answer:
        targets = json.load(answer)
    return [{'id': t['id'], 'url': t.get('url', ''), 'title': t.get('title', ''),
             'ws': t.get('webSocketDebuggerUrl', '')}
            for t in targets if t.get('type') == 'page']


def browser_tab_find(match: str, cdp: str = BROWSER_TAB_CDP) -> dict:
    """
    Вкладка, у которой в адресе или заголовке есть `match` (без учёта регистра).

    Несколько подходящих — берётся первая в списке Chrome, то есть **последняя
    активная**. Не нашлось — `LookupError` со списком того, что открыто.
    """
    tabs = browser_tab_list(cdp)
    needle = match.lower()
    for tab in tabs:
        if needle in tab['url'].lower() or needle in tab['title'].lower():
            return tab
    raise LookupError(f'вкладки с «{match}» нет; открыты: '
                      + '; '.join(t['url'][:80] for t in tabs))


def browser_tab_read(match: str, cdp: str = BROWSER_TAB_CDP, selector: str = 'body',
                     shot: str = '', full: bool = True,
                     limit: int = BROWSER_READ_TEXT_LIMIT) -> dict:
    """
    Прочитать уже открытую вкладку: видимый текст со структурой и, по желанию, кадр.

    Ищут словами: прочитать открытую вкладку chrome; посмотреть страницу, где
    человек уже залогинен; текст текущей вкладки без перехода; скриншот открытой
    вкладки через cdp; посмотри в хроме, я залогинился.

    Args:
        match: кусок адреса или заголовка вкладки (`payoneer`, `mail.google`).
        cdp: адрес отладочного порта Chrome.
        selector: корень чтения (`main` — без меню и подвала).
        shot: путь PNG для кадра; пусто — без кадра.
        full: кадр всей страницы, а не только видимой части.
        limit: предел знаков текста.

    Returns:
        dict: `url`, `title`, `text`, `chars`, `truncated`, `shot`.
    """
    tab = browser_tab_find(match, cdp)
    sock = adb_ws_open(tab['ws'], timeout=BROWSER_TAB_TIMEOUT)
    try:
        value = _call(sock, 1, 'Runtime.evaluate', {
            'expression': _read_expr(selector, limit),
            'returnByValue': True})
        result = (value.get('result') or {}).get('value') or {}
        if shot:
            params = {'format': 'png'}
            if full:
                params['captureBeyondViewport'] = True
                size = _call(sock, 2, 'Page.getLayoutMetrics', {})
                content = size.get('cssContentSize') or size.get('contentSize') or {}
                if content.get('width') and content.get('height'):
                    params['clip'] = {'x': 0, 'y': 0, 'width': content['width'],
                                      'height': content['height'], 'scale': 1}
            data = _call(sock, 3, 'Page.captureScreenshot', params).get('data', '')
            with open(shot, 'wb') as fh:
                fh.write(base64.b64decode(data))
    finally:
        sock.close()

    text = browser_read_squeeze(str(result.get('text') or ''))[:limit]
    return {'url': tab['url'], 'title': tab['title'], 'text': text, 'chars': len(text),
            'truncated': bool(result.get('truncated')) or len(text) >= limit, 'shot': shot}


def browser_tab_open(url: str, cdp: str = BROWSER_TAB_CDP, read: bool = True,
                     close: bool = True, wait: float = 8.0,
                     selector: str = 'body') -> dict:
    """
    Открыть адрес во временной вкладке, дождаться загрузки, прочитать и закрыть вкладку.

    Ищут словами: открыть ссылку и прочитать страницу не трогая свои вкладки; открыть
    закрыть вкладку chrome по cdp; быстрый текст страницы без playwright; открыть url
    подождать пока дорисуется и вернуть текст.

    Цикл «открыл — подождал — прочитал — закрыл» вместо `page.goto`: свои вкладки и
    входы не трогаются вовсе. Ждём два слоя: `document.readyState == 'complete'`, а
    внутри него — пока видимый текст перестанет расти (SPA дорисовывается и после
    readyState); расти перестал на `BROWSER_TAB_STABLE` секунд — хватит.

    Args:
        url: адрес страницы.
        cdp: адрес отладочного порта Chrome.
        read: прочитать страницу (`False` — просто открыть, например чтобы прогреть вход).
        close: закрыть вкладку после чтения; `False` — оставить открытой.
        wait: секунд, сколько максимум ждём дорисовку контента после readyState.
        selector: корень чтения.

    Returns:
        dict: то же, что `browser_tab_read`, плюс `id` вкладки.
    """
    target = _http_json('PUT', f"{cdp.rstrip('/')}/json/new?{quote(url, safe='')}")
    page = {'id': target.get('id', ''), 'url': target.get('url', '') or url,
            'title': target.get('title', ''), 'text': '', 'chars': 0,
            'truncated': False, 'shot': ''}
    try:
        sock = adb_ws_open(target['webSocketDebuggerUrl'], timeout=BROWSER_TAB_TIMEOUT)
        try:
            cid = 0
            deadline = time.monotonic() + BROWSER_TAB_OPEN_TIMEOUT
            prog = {}
            while time.monotonic() < deadline:
                cid += 1
                prog = _js_eval(sock, cid, BROWSER_TAB_PROGRESS_JS, [selector])
                if prog.get('ready') == 'complete':
                    break
                time.sleep(0.3)
            # Контент: ждём, пока счётчик знаков замрёт; «ноль знаков» не считаем
            # замранием — пустой текст страницы ещё может доехать.
            stop, last, steady = time.monotonic() + max(wait, 0.0), -1, time.monotonic()
            while time.monotonic() < stop:
                time.sleep(0.3)
                cid += 1
                prog = _js_eval(sock, cid, BROWSER_TAB_PROGRESS_JS, [selector])
                chars = int(prog.get('chars') or 0)
                if chars != last:
                    last, steady = chars, time.monotonic()
                elif chars > 0 and time.monotonic() - steady >= BROWSER_TAB_STABLE:
                    break
            if read:
                cid += 1
                value = _call(sock, cid, 'Runtime.evaluate', {
                    'expression': _read_expr(selector, BROWSER_READ_TEXT_LIMIT),
                    'returnByValue': True})
                result = (value.get('result') or {}).get('value') or {}
                text = browser_read_squeeze(str(result.get('text') or ''))[:BROWSER_READ_TEXT_LIMIT]
                page['text'] = text
                page['chars'] = len(text)
                page['truncated'] = bool(result.get('truncated')) or len(text) >= BROWSER_READ_TEXT_LIMIT
        finally:
            sock.close()
    finally:
        if close and page['id']:
            _http_json('PUT', f"{cdp.rstrip('/')}/json/close/{page['id']}", quiet=True)

    page['url'] = prog.get('href') or page['url']
    page['title'] = prog.get('title') or page['title']
    return page


def browser_tab_open_many(urls: list, cdp: str = BROWSER_TAB_CDP, read: bool = True,
                          close: bool = True, wait: float = 8.0,
                          selector: str = 'body') -> list:
    """
    Открыть и прочитать несколько адресов подряд, по одной вкладке за раз.

    Ищут словами: открыть список ссылок и прочитать каждую; обойти пачку url по очереди
    без playwright.

    Последовательно, параллельности нет: Chrome на одной машине тянет страницу
    медленно, а десять вкладок ещё и мешают друг другу грузиться.
    """
    return [browser_tab_open(url, cdp, read, close, wait, selector) for url in urls]


def browser_tab_chrome(cdp: str = BROWSER_TAB_CDP, profile: str = BROWSER_TAB_CHROME_PROFILE,
                       url: str = '') -> dict:
    """
    Живой Chrome с портом отладки: если не поднят — поднять отвязанно, чтобы пережил
    окончание сессии агента.

    Ищут словами: поднять хром с профилем и портом отладки; запустить гугл-хром чтобы
    не умер вместе с сессией агента; хром с remote-debugging-port и профилем;
    перезапустить chrome не теряя логины.

    Профиль — тот же, где человек держит входы (`BROWSER_TAB_CHROME_PROFILE`), поэтому
    cookies и сессии сохраняются между запусками. `start_new_session=True` — процесс
    уходит из группы запускающих: конец сессии (или терминала) его не убивает, и логины
    не теряются. Если Chrome уже отвечает на `cdp` — ничего не запускаем.

    Args:
        cdp: адрес отладочного порта; порт из него уходит в аргументы Chrome.
        profile: user-data-dir, `~` раскрывается.
        url: адрес первой вкладки; пусто — обычная новая вкладка.

    Returns:
        dict: `started` (запускали ли), `browser` (строка версии), `ws`, при запуске — `pid`.
    """
    version = _chrome_version(cdp)
    if version:
        return {'started': False, **version}

    port = urlsplit(cdp).port or 9223
    argv = [BROWSER_TAB_CHROME_BIN, f'--user-data-dir={os.path.expanduser(profile)}',
            f'--remote-debugging-port={port}', '--no-first-run'] + ([url] if url else [])
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)

    version, deadline = {}, time.monotonic() + BROWSER_TAB_CHROME_WAIT
    while not version and time.monotonic() < deadline:
        time.sleep(0.5)
        version = _chrome_version(cdp)
    if not version:
        version = {'browser': '', 'ws': '',
                   'error': f'chrome поднялся (pid {proc.pid}), но DevTools не отвечает'}
    return {'started': True, 'pid': proc.pid, 'argv': argv, **version}


def _call(sock: socket.socket, call_id: int, method: str, params: dict) -> dict:
    """Один вызов CDP: ждём ответ со своим `id`, события по дороге пропускаем."""
    adb_ws_send(sock, json.dumps({'id': call_id, 'method': method, 'params': params}))
    while True:
        message = json.loads(adb_ws_recv(sock))
        if message.get('id') != call_id:
            continue
        if 'error' in message:
            raise RuntimeError(f"{method}: {message['error'].get('message')}")
        return message.get('result') or {}


def _read_expr(selector: str, limit: int) -> str:
    """Выражение чтения страницы — общее у `browser_tab_read` и `browser_tab_open`."""
    return (f'({BROWSER_READ_JS})('
            f'{json.dumps([selector or "body", int(limit), False, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])})')


def _js_eval(sock: socket.socket, call_id: int, js: str, args: list) -> dict:
    """Вызвать JS-функцию в странице и вернуть её значение целиком."""
    value = _call(sock, call_id, 'Runtime.evaluate', {
        'expression': f'({js})({json.dumps(args)})', 'returnByValue': True})
    return (value.get('result') or {}).get('value') or {}


def _http_json(method: str, url: str, quiet: bool = False):
    """Один HTTP-запрос к DevTools (список, new, close) и разобранный JSON.

    `quiet` — сбой не важен: закрытие вкладки не должно ронять уже готовый ответ.
    """
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=10) as answer:
            return json.load(answer)
    except Exception:
        if quiet:
            return {}
        raise


def _chrome_version(cdp: str) -> dict:
    """Версия Chrome с порта отладки; пусто — на порту никого нет."""
    try:
        with urllib.request.urlopen(f"{cdp.rstrip('/')}/json/version", timeout=2) as answer:
            data = json.load(answer)
        return {'browser': data.get('Browser', ''),
                'ws': data.get('webSocketDebuggerUrl', '')}
    except Exception:
        return {}


def _main() -> int:
    parser = argparse.ArgumentParser(description='Открытая вкладка живого Chrome: список, чтение, формы.')
    parser.add_argument('--cdp', default=BROWSER_TAB_CDP)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list', help='открытые вкладки')
    read = sub.add_parser('read', help='текст (и кадр) вкладки по куску адреса')
    read.add_argument('match')
    read.add_argument('--selector', default='body')
    read.add_argument('--shot', default='')
    read.add_argument('--viewport', action='store_true', help='кадр только видимой части')
    form = sub.add_parser('form', help='поля формы вкладки: подписи, значения, radio-группы')
    form.add_argument('match')
    form.add_argument('--root', default='body')
    fill = sub.add_parser('fill', help='заполнить поля; «Отправить» не нажимает')
    fill.add_argument('match')
    fill.add_argument('pairs', nargs='*', help='«Подпись=значение»')
    fill.add_argument('--json', dest='values_json', default='', help='значения JSON для сложных полей')
    open_ = sub.add_parser('open', help='открыть адрес, прочитать, закрыть вкладку')
    open_.add_argument('urls', nargs='+')
    open_.add_argument('--keep', action='store_true', help='не закрывать вкладку')
    open_.add_argument('--wait', type=float, default=8.0)
    open_.add_argument('--selector', default='body')
    chrome = sub.add_parser('chrome', help='поднять Chrome с профилем, если не поднят')
    chrome.add_argument('--url', default='')
    args = parser.parse_args()

    if args.cmd == 'list':
        for tab in browser_tab_list(args.cdp):
            print(f"{tab['id'][:8]}  {tab['url'][:100]}  | {tab['title'][:60]}")
        return 0

    if args.cmd == 'chrome':
        state = browser_tab_chrome(args.cdp, url=args.url)
        if state['started']:
            print(f"chrome запущен: pid {state.get('pid')} {state.get('browser', '')}")
        else:
            print(f"chrome уже живёт: {state.get('browser', '')}")
        return 0 if not state.get('error') else 1

    if args.cmd == 'open':
        for page in browser_tab_open_many(args.urls, args.cdp, close=not args.keep,
                                          wait=args.wait, selector=args.selector):
            print(f"URL {page['url']}\nTITLE {page['title']}\n")
            print(page['text'])
            print(f"\nвкладка {page['id'][:8]} " + ('оставлена открытой' if args.keep else 'закрыта') + '\n')
        return 0

    if args.cmd == 'form':
        from browser_.browser_tab_form import browser_tab_form
        report = browser_tab_form(args.match, args.cdp, args.root)
        return _print_form(report)

    if args.cmd == 'fill':
        from browser_.browser_tab_form import browser_tab_fill
        values = _fill_values(args.pairs, args.values_json)
        results = browser_tab_fill(args.match, values, args.cdp)
        for res in results:
            mark = 'OK  ' if res['ok'] else 'FAIL'
            line = f"{mark} {res.get('key')}: ждали «{res['wanted']}», получилось «{res['got']}» ({res['method']})"
            print(line + (f" — {res['error']}" if res.get('error') else ''))
            if res.get('candidates'):
                print('      поля на странице: ' + '; '.join(res['candidates']))
        return 0 if all(r['ok'] for r in results) else 1

    page = browser_tab_read(args.match, args.cdp, args.selector, args.shot, not args.viewport)
    print(f"URL {page['url']}\nTITLE {page['title']}\n")
    print(page['text'])
    if page['shot']:
        print(f"\nкадр: {page['shot']}")
    return 0


def _fill_values(pairs: list, values_json: str) -> dict:
    """«Подпись=значение» из командной строки плюс `--json` для сложных значений."""
    values = {p.split('=', 1)[0]: p.split('=', 1)[1] for p in pairs if '=' in p}
    if values_json:
        values.update(json.loads(values_json))
    if not values:
        raise SystemExit('скажите поля: fill <вкладка> "Подпись=значение" или --json \'{"Поле": "..."}\'')
    return values


def _print_form(report: dict) -> int:
    """Таблица формы для терминала: поля, radio-группы, кнопки и денежные поля."""
    print(f"URL {report['url']}\nTITLE {report['title']}\n")
    print('ПОЛЯ')
    for fld in report['fields']:
        kind = fld['type'] + (' combo' if fld.get('combo') else '')
        if kind == 'radio-group':
            marks = '  '.join(f"({'•' if c['checked'] else ' '}) {c['label']}"
                              for c in fld.get('choices', []))
            print(f"{fld['index']:>3}  {kind:<14} {fld['label']}: {marks}")
            continue
        value = fld.get('value') if not isinstance(fld.get('value'), bool) else ('да' if fld['value'] else 'нет')
        if fld['type'] in ('checkbox', 'radio'):
            value = '[x]' if fld.get('checked') else '[ ]'   # у галочки value — «on», смысл в checked
        extra = ' (обязательно)' if fld.get('required') else ''
        options = '  варианты: ' + ', '.join(o['text'] for o in fld['options'][:12]) if fld.get('options') else ''
        error = f"  ⚠ {fld['error']}" if fld.get('error') else ''
        print(f"{fld['index']:>3}  {kind:<14} {fld['label']:<38} = {value}{extra}{options}{error}")
    print('\nBUTTONS: ' + ' · '.join(b['text'] for b in report['buttons'][:30]))
    if report['money_fields']:
        print('\n⚠ ДЕНЕЖНЫЕ ПОЛЯ (сверьте перед отправкой!):')
        for fld in report['money_fields']:
            print(f"   {fld['label']} = {fld['value']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
