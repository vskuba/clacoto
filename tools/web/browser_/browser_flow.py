"""Браузерный поток: открыть страницу, прокликать кнопки по тексту, записать редиректы и сеть.

Разведка «куда провайдер уводит и обратно»: hosted page платёжного провайдера
живёт минуты, а вопрос один — по какой цепочке редиректов он возвращает
нас к себе и что при этом уходит в сеть. Руками это три вкладки: DevTools,
вкладка Network и скриншоты через каждое нажатие. Здесь один прогон: шаги
задаются прямо в команде (`--click`, `--wait-url`, `--wait-ms`), а после него
в выходном каталоге лежат `network.jsonl` (каждый запрос с ответом),
`redirects.json` (цепочка заходов главного фрейма) и кадр после каждого шага.

⚠ **Секреты не пишутся наружу.** Каждая строка проходит через
`logging_secret_clean` (пароли в JSON-парах и `user:pass@` в адресах), а
заголовки `Authorization`/`Cookie`/`Set-Cookie` подменяются меткой через
`http_shot_mask` — плёнка с живого входа провайдера иначе уезжает в тикет
готовым ключом сессии.

⚠ **Клик — по видимому тексту, а не по селектору.** Хостед-страницы собраны
чужими скриптами, классы там ничего не обещают; текстовая регулярка
(`--click "Отмена|Cancel"`) попадает и по кнопке в iframe, чего прототип по
селектору не видел.

Ищут словами: клик по кнопке в браузере; цепочка редиректов; сетевой лог
страницы; куда редиректит провайдер; hosted page; записать редиректы и
запросы браузера; браузерный сценарий с логом сети.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

from logging_.logging_secret import LOGGING_SECRET_MARK, logging_secret_clean
from http_.http_shot import HTTP_SHOT_MASK, http_shot_mask
from tool_.tool_cli import ToolArgumentParser

# Тело запроса длиннее этого в журнал не попадает: Форма с base64-картинкой
# делает плёнку нечитаемой, а для разбора редиректа важны первые килобайты.
BROWSER_FLOW_BODY_LIMIT = 4000

# Таймауты перехода и клика, пауза «додумать страницу» после каждого шага и
# потолок ожидания адреса — миллисекунды. Хостед-страница с JS-редиректом
# дорисовывается секундами; меньше — поток встанет на живой, но медленной
# странице, больше — разведка висит на мёртвой.
BROWSER_FLOW_TIMEOUT_MS = 60000
BROWSER_FLOW_SETTLE_MS = 1500
BROWSER_FLOW_WAIT_TIMEOUT_MS = 30000
BROWSER_FLOW_POLL_MS = 250

# Теги-кандидаты клика: ссылка, кнопка, кнопка по роли и кнопки-инпуты.
BROWSER_FLOW_CLICK_TAGS = 'a, button, [role=button], input[type=submit], input[type=button]'

# Заголовки, чьё значение — сама сессия: в журнал уходит метка, а не значение.
# К общему списку `HTTP_SHOT_MASK` — транспортные имена, которых в нём нет.
BROWSER_FLOW_MASK_KEYS = HTTP_SHOT_MASK | {'cookie', 'set-cookie',
                                          'proxy-authorization', 'www-authenticate'}

# Пустой кадр до первого перехода; в цепочку редиректов он не кладётся.
BROWSER_FLOW_BLANK = ('', 'about:blank')


def browser_flow_steps(specs) -> list:
    """Пары `(флаг, значение)` из командной строки → упорядоченные шаги; негодный шаг — ValueError.

    Флаги: `click` (регистронезависимая регулярка по тексту), `wait_url`
    (подстрока адреса), `wait_ms` (пауза). Порядок — порядок аргументов
    команды, а не групп по типу: `--click A --wait-url B --click C` идёт
    именно так, иначе смешанные сценарии нельзя выразить вовсе.
    """
    kinds = {'click': 'click', 'wait_url': 'wait_url', 'wait-url': 'wait_url',
             'wait_ms': 'wait_ms', 'wait-ms': 'wait_ms'}
    steps = []
    for flag, value in specs:
        kind = kinds.get(str(flag).lstrip('-').lower())
        if kind is None:
            raise ValueError(f'неизвестный шаг {flag!r}: ждётся click, wait-url или wait-ms')
        if kind == 'click':
            try:
                re.compile(str(value), re.IGNORECASE)
            except re.error as err:
                raise ValueError(f'--click {value!r}: {err}') from err
        elif kind == 'wait_ms':
            try:
                value = int(str(value))
            except ValueError:
                raise ValueError(f'--wait-ms {value!r}: ждётся целое число миллисекунд') from None
            if value < 0:
                raise ValueError(f'--wait-ms {value}: пауза не может быть отрицательной')
        elif not str(value):
            raise ValueError('--wait-url: пустая подстрока адреса')
        steps.append({'kind': kind, 'value': value})
    return steps


def browser_flow_url_matches(url: str, substring: str) -> bool:
    """Созрел ли адрес: подстрока в нём (пустая подстрока — «уже»)."""
    return not substring or substring in (url or '')


def browser_flow_clean(data):
    """Всё, что уходит из потока наружу: метки вместо секретов, `•••` вместо паролей.

    Ключевые имена (`cookie`, `authorization`, `password`, …) затирает
    `http_shot_mask`, текст — `logging_secret_clean`: вторая копия правил
    расходится с первой молча, поэтому оба — общие.
    """
    return _clean_text(http_shot_mask(data, keys=BROWSER_FLOW_MASK_KEYS))


def browser_flow_redirect_chain(events: list) -> list:
    """Цепочка заходов главного фрейма из записанных событий: `[{url, status, method}]`.

    Заход даёт навигационный запрос (его `status`/`method` — ответ на сам
    адрес) или, если запроса на адрес не было, событие `framenavigated` —
    тогда статус пустой: так выглядят JS-навигация и схлопнутые браузером
    ступени редиректа. `3xx` с `Location` обещает следующий заход; когда он
    случится, обещание подтверждается или остаётся строкой с пустым статусом.
    `about:blank` — не заход, а пустой кадр до перехода.
    """
    chain = []
    for e in events:
        ev = e.get('ev')
        if ev == 'request' and e.get('nav'):
            url = e.get('url') or ''
            if url in BROWSER_FLOW_BLANK:
                continue
            if chain and chain[-1].get('pending') and chain[-1]['url'] == url:
                chain[-1] = {'url': url, 'status': e.get('status'), 'method': e.get('method')}
            else:
                chain.append({'url': url, 'status': e.get('status'), 'method': e.get('method')})
            status, location = e.get('status'), e.get('location')
            if location and isinstance(status, int) and 300 <= status < 400:
                nxt = urljoin(url, location)
                if nxt not in BROWSER_FLOW_BLANK and nxt != url:
                    chain.append({'url': nxt, 'status': None, 'method': None, 'pending': True})
        elif ev == 'nav':
            url = e.get('url') or ''
            if url in BROWSER_FLOW_BLANK:
                continue
            if not any(row['url'] == url for row in chain):
                chain.append({'url': url, 'status': None, 'method': None})
    return [{'url': row['url'], 'status': row.get('status'), 'method': row.get('method')}
            for row in chain]


def browser_flow_chain_table(chain: list) -> str:
    """Цепочка компактной таблицей — ту же смотрят, когда разводят руками."""
    if not chain:
        return 'главный фрейм никуда не заходил'
    lines = [f'  {i:>3}  {str(row.get("status") or "?"):<4} {str(row.get("method") or "?"):<6}{row["url"]}'
             for i, row in enumerate(chain, 1)]
    return '\n'.join(lines)


def browser_flow_click_text(page, pattern: str, timeout_ms: int = BROWSER_FLOW_TIMEOUT_MS) -> dict:
    """Клик по первому видимому элементу с текстом под регуляркой (без учёта регистра).

    Кадры обходятся от главного к вложенным: на хостед-страницах кнопка
    «Отмена» живёт в iframe, и селектор по главному документу её не видит.
    Имя доступно по роли покрывает и `input[type=submit]` (подпись — value).
    """
    rx = re.compile(pattern, re.IGNORECASE)
    errors = []
    for frame in page.frames:
        try:
            (frame.get_by_role('button', name=rx)
                   .or_(frame.get_by_role('link', name=rx))
                   .or_(frame.locator(BROWSER_FLOW_CLICK_TAGS).filter(has_text=rx))
                   .filter(visible=True).first.click(timeout=timeout_ms))
            return {'frame': getattr(frame, 'url', ''), 'matched': pattern}
        except Exception as exc:
            errors.append(str(exc)[:200])
    raise LookupError(f'клик «{pattern}»: видимый элемент не найден'
                      + (f' ({errors[-1]})' if errors else ''))


def browser_flow_wait_url(page, substring: str, timeout_ms: int = BROWSER_FLOW_WAIT_TIMEOUT_MS,
                          poll_ms: int = BROWSER_FLOW_POLL_MS) -> None:
    """Ждать подстроку в адресе вкладки; не дождались за потолок — TimeoutError."""
    deadline = time.monotonic() + timeout_ms / 1000
    while not browser_flow_url_matches(page.url, substring):
        if time.monotonic() > deadline:
            raise TimeoutError(f'адрес так и не содержит «{substring}» (сейчас «{page.url}»)')
        page.wait_for_timeout(poll_ms)


def browser_flow_run(url: str, steps, out_dir: str, headed: bool = False, *,
                     timeout_ms: int = BROWSER_FLOW_TIMEOUT_MS,
                     settle_ms: int = BROWSER_FLOW_SETTLE_MS,
                     wait_timeout_ms: int = BROWSER_FLOW_WAIT_TIMEOUT_MS) -> dict:
    """Прогнать поток и собрать разбор: сеть, цепочку редиректов и кадры.

    Ищут словами: открыть страницу и записать редиректы; куда редиректит
    провайдер после отмены; hosted page с сетевым логом; браузерный поток из CLI.

    Шаги — пары `(флаг, значение)` или готовые словари из `browser_flow_steps`;
    идут по порядку. После перехода и каждого шага — кадр `NN-*.png`
    (`00-open.png` — первое состояние страницы); шаг, который встал, —
    не остановка: остальные доходят, а ошибка ложится в отчёт.

    Args:
        url: стартовый адрес.
        steps: шаги с командной строки (см. `browser_flow_steps`).
        out_dir: каталог разбора; создаётся, `network.jsonl`/`redirects.json`/кадры.
        headed: False — headless; True — окно на экране.
        timeout_ms: потолок перехода и каждого клика.
        settle_ms: пауза «додумать» после перехода и шага.
        wait_timeout_ms: потолок `--wait-url`.

    Returns:
        dict: `{final, chain, ok, errors, files}` — итоговый адрес, цепочка
        заходов, провалились ли шаги, тексты ошибок, записанные файлы.
    """
    from playwright.sync_api import sync_playwright

    steps = browser_flow_steps(steps) if steps and not isinstance(steps[0], dict) else list(steps or [])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    state = {'rows': [], 'by_req': {}}
    errors = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_context().new_page()
        _attach(page, state)
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=timeout_ms)
        except Exception as exc:
            errors.append(f'переход: {str(exc)[:300]}')
        page.wait_for_timeout(settle_ms)
        _shot(page, out / '00-open.png')

        for index, step in enumerate(steps, 1):
            entry = {'ev': 'step', 'step': index, 'kind': step['kind'],
                     'value': browser_flow_clean(step['value']) if step['kind'] != 'wait_ms' else step['value'],
                     'ts': _now_ms()}
            try:
                if step['kind'] == 'click':
                    entry.update(browser_flow_click_text(page, step['value'], timeout_ms))
                elif step['kind'] == 'wait_url':
                    browser_flow_wait_url(page, step['value'], wait_timeout_ms)
                else:
                    page.wait_for_timeout(step['value'])
                entry['ok'] = True
            except Exception as exc:
                entry['ok'] = False
                errors.append(f'шаг {index} {step["kind"]} {step["value"]!r}: {str(exc)[:300]}')
            entry['url'] = browser_flow_clean(page.url)
            state['rows'].append(entry)
            _shot(page, out / f'{index:02d}-{step["kind"]}.png')

        final = browser_flow_clean(page.url)
        browser.close()

    chain = browser_flow_redirect_chain(state['rows'])
    rows = [browser_flow_clean(row) for row in state['rows']]
    files = [str(out / 'network.jsonl'), str(out / 'redirects.json')]
    with open(out / 'network.jsonl', 'w', encoding='utf-8') as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
    with open(out / 'redirects.json', 'w', encoding='utf-8') as fh:
        json.dump({'start': browser_flow_clean(url), 'final': final, 'chain': chain},
                  fh, ensure_ascii=False, indent=1)
    files += sorted(str(p) for p in out.glob('*.png'))
    return {'final': final, 'chain': chain, 'ok': not errors, 'errors': errors, 'files': files}


# ————— детали реализации —————

class _StepAction(argparse.Action):
    """Собирает шаги в общий список порядком аргументов, а не группами по типу."""

    def __call__(self, parser, namespace, value, option_string=None):
        getattr(namespace, self.dest).append((option_string.lstrip('-'), str(value)))


def _now_ms() -> int:
    return int(time.time() * 1000)


def _clean_text(data):
    """Рекурсивно прогнать строки дерева через `logging_secret_clean`."""
    if isinstance(data, str):
        return logging_secret_clean(data)
    if isinstance(data, list):
        return [_clean_text(item) for item in data]
    if isinstance(data, dict):
        return {key: _clean_text(value) for key, value in data.items()}
    return data


def _attach(page, state: dict) -> None:
    """Посадить слушателей на страницу; состояние — на прогон, не на страницу."""

    def on_request(request):
        try:
            post = request.post_data or ''
        except Exception:
            post = ''
        try:
            headers = request.headers
        except Exception:
            headers = {}
        row = {'ev': 'request', 'ts': _now_ms(), 'method': request.method,
               'url': browser_flow_clean(request.url),
               'type': request.resource_type,
               'nav': bool(request.is_navigation_request()),
               'referer': headers.get('referer', ''),
               'post': browser_flow_clean(post)[:BROWSER_FLOW_BODY_LIMIT],
               'status': None, 'location': None}
        state['rows'].append(row)
        state['by_req'][id(request)] = row

    def on_response(response):
        try:
            headers = response.headers
        except Exception:
            headers = {}
        row = state['by_req'].get(id(response.request))
        if row is None:  # ответ без запроса: обрывок, который всё равно показывают
            row = {'ev': 'request', 'ts': _now_ms(), 'method': response.request.method,
                   'url': browser_flow_clean(response.request.url), 'type': '', 'nav': False,
                   'referer': '', 'post': '', 'status': None, 'location': None}
            state['rows'].append(row)
        row['status'] = response.status
        row['ts_resp'] = _now_ms()
        row['location'] = browser_flow_clean(headers.get('location') or '') or None
        row['content_type'] = headers.get('content-type', '')
        if headers.get('set-cookie'):
            row['set_cookie'] = LOGGING_SECRET_MARK

    def on_nav(frame):
        try:
            if frame != page.main_frame:
                return
            url = browser_flow_clean(frame.url)
        except Exception:
            return
        state['rows'].append({'ev': 'nav', 'ts': _now_ms(), 'url': url})

    page.on('request', on_request)
    page.on('response', on_response)
    page.on('framenavigated', on_nav)


def _shot(page, path) -> None:
    """Кадр страницы целиком; сорванный кадр не имеет права ронять поток."""
    try:
        page.screenshot(path=str(path), full_page=True)
    except Exception:
        pass


def _cli(argv=None):
    ap = ToolArgumentParser(description='Открыть страницу, прокликать шаги, записать редиректы и сеть.')
    ap.add_argument('url', help='стартовый адрес')
    ap.add_argument('-o', '--out', required=True, metavar='КАТАЛОГ',
                    help='каталог разбора: network.jsonl, redirects.json, кадры')
    steps = []
    ap.add_argument('--click', dest='flow_steps', action=_StepAction, default=steps, metavar='РЕГУЛЯРКА',
                    help='клик первого видимого элемента с таким текстом, без учёта регистра; повторяемо')
    ap.add_argument('--wait-url', dest='flow_steps', action=_StepAction, default=steps, metavar='ПОДСТРОКА',
                    help='ждать подстроку в адресе; повторяемо')
    ap.add_argument('--wait-ms', dest='flow_steps', action=_StepAction, default=steps, metavar='N',
                    help='пауза в миллисекундах; повторяемо')
    ap.add_argument('--headed', action='store_true', help='показать окно браузера')
    ap.add_argument('--timeout', type=int, default=BROWSER_FLOW_TIMEOUT_MS, metavar='МС',
                    help='потолок перехода и клика')
    ap.add_argument('--settle', type=int, default=BROWSER_FLOW_SETTLE_MS, metavar='МС',
                    help='пауза «додумать» после перехода и каждого шага')
    a = ap.parse_args(argv)
    try:
        report = browser_flow_run(a.url, a.flow_steps, a.out, a.headed,
                                  timeout_ms=a.timeout, settle_ms=a.settle)
    except ValueError as err:
        sys.exit(f'browser_flow: {err}')
    print(browser_flow_chain_table(report['chain']))
    print(f'итог: {report["final"]}')
    for path in report['files']:
        print(path)
    for err in report['errors']:
        print(f'browser_flow: {err}', file=sys.stderr)
    sys.exit(0 if report['ok'] else 1)


if __name__ == '__main__':
    _cli()
