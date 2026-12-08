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

```bash
PYTHONPATH=py_modules python -m browser_.browser_tab list
PYTHONPATH=py_modules python -m browser_.browser_tab read payoneer --shot /tmp/p.png
```

⚠ Вкладку не закрывает, никуда не уводит и ничего на ней не нажимает. ⚠ Текст
таких страниц — личные данные: в память и внешние сервисы его не отправлять.
"""
import argparse
import base64
import json
import socket
import urllib.request

from adb_.adb_ws import adb_ws_open, adb_ws_recv, adb_ws_send
from browser_.browser_read import (BROWSER_READ_JS, BROWSER_READ_LINK_LIMIT,
                                   BROWSER_READ_LINK_TEXT_LIMIT, BROWSER_READ_TEXT_LIMIT,
                                   browser_read_squeeze)

BROWSER_TAB_CDP = 'http://127.0.0.1:9223'
BROWSER_TAB_TIMEOUT = 20.0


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
            'expression': f'({BROWSER_READ_JS})({json.dumps([selector or "body", int(limit), False, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])})',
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


def _main() -> int:
    parser = argparse.ArgumentParser(description='Открытая вкладка живого Chrome: список и чтение.')
    parser.add_argument('--cdp', default=BROWSER_TAB_CDP)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list', help='открытые вкладки')
    read = sub.add_parser('read', help='текст (и кадр) вкладки по куску адреса')
    read.add_argument('match')
    read.add_argument('--selector', default='body')
    read.add_argument('--shot', default='')
    read.add_argument('--viewport', action='store_true', help='кадр только видимой части')
    args = parser.parse_args()

    if args.cmd == 'list':
        for tab in browser_tab_list(args.cdp):
            print(f"{tab['id'][:8]}  {tab['url'][:100]}  | {tab['title'][:60]}")
        return 0
    page = browser_tab_read(args.match, args.cdp, args.selector, args.shot, not args.viewport)
    print(f"URL {page['url']}\nTITLE {page['title']}\n")
    print(page['text'])
    if page['shot']:
        print(f"\nкадр: {page['shot']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
