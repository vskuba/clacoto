"""Эмуляция Apple Pay в Chromium: нажать кнопку на тестовой странице оплаты без Safari и без телефона.

Настоящий Apple Pay живёт только в Safari с картой в Wallet: страница оплаты проверяет
`window.ApplePaySession` и без него кнопку не рисует. Здесь до скриптов страницы
подкладывается подставной `ApplePaySession`: кнопка появляется, нажатие проходит весь путь
(проверка продавца → «палец приложен» → токен → `completePayment`), и видно, что сделает
страница и сервер. Токен выдуманный, подписи Apple в нём нет.

    python3 -m browser_.browser_apple_pay URL --host sandbox.example.com --out /tmp/ap
    python3 -m browser_.browser_apple_pay URL --host sandbox.example.com --no-pay     # только: есть ли кнопка
    python3 -m browser_.browser_apple_pay URL --host sandbox.example.com --finish Finish

⚠ **Только песочницы.** Хост страницы называют явно (`--host`), на чужом прогон не начнётся.
Боевой провайдер выдуманный токен отвергнет, а попытку запишет.

⚠ **Это не проверка Apple.** Домен продавца, сертификат и расшифровку токена эмуляция не
проверяет: песочница, принявшая выдуманный токен, ничего не говорит о живом телефоне.

⚠ **Кнопка может прятаться в iframe** — тогда ищут её, открыв страницу верхним окном; поиск
здесь обходит и вложенные кадры.

Ищут словами: эмуляция Apple Pay; проверить Apple Pay без Safari; нажать кнопку Apple Pay;
подменить ApplePaySession; тестовая оплата кошельком.
"""
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from tool_.tool_cli import ToolArgumentParser

# Кнопка: веб-компонент Apple и класс, которым её рисуют сами страницы оплаты.
BROWSER_APPLE_PAY_BUTTON = 'apple-pay-button, .apple-pay-btn, .apple-pay-button'

# Чем страница говорит, что деньги приняты; у каждой своё — меняют флагом.
BROWSER_APPLE_PAY_SUCCESS = r'payment (was )?success|successful|approved|thank you'

BROWSER_APPLE_PAY_TIMEOUT_MS = 60000
BROWSER_APPLE_PAY_BUTTON_MS = 30000
BROWSER_APPLE_PAY_RESULT_MS = 45000
BROWSER_APPLE_PAY_POLL_MS = 500
BROWSER_APPLE_PAY_VIEWPORT = {'width': 1200, 'height': 900}
BROWSER_APPLE_PAY_MARK = '[apple-pay]'

# Страницы решают, рисовать ли кнопку, ещё и по имени браузера.
BROWSER_APPLE_PAY_AGENT = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 '
                           '(KHTML, like Gecko) Version/18.3 Safari/605.1.15')

# В журнал идут шаги, а не содержимое: сессия продавца и токен — чужие секреты.
BROWSER_APPLE_PAY_JS = r"""
(() => {
  const token = __TOKEN__;
  const say = (step, info) => console.log('__MARK__ ' + step + (info ? ' ' + info : ''));
  class Session extends EventTarget {
    constructor(version, request) { super(); say('new', request && request.total ? request.total.amount + ' ' + request.currencyCode : ''); }
    static supportsVersion() { return true; }
    static canMakePayments() { return true; }
    static canMakePaymentsWithActiveCard() { return Promise.resolve(true); }
    static openPaymentSetup() { return Promise.resolve(true); }
    static applePayCapabilities() { return Promise.resolve({paymentCredentialStatus: 'paymentCredentialsAvailable'}); }
    fire(name, props) {
      const event = Object.assign(new Event(name), props);
      if (typeof this['on' + name] === 'function') this['on' + name](event);
      this.dispatchEvent(event);
    }
    begin() {
      say('begin');
      setTimeout(() => this.fire('validatemerchant', {validationURL: 'https://apple-pay-gateway-cert.apple.com/paymentservices/startSession'}), 300);
    }
    completeMerchantValidation(session) {
      say('merchant', session && session.domainName);
      setTimeout(() => this.fire('paymentauthorized', {payment: {token: token, shippingContact: {}, billingContact: {
        givenName: 'John', familyName: 'Doe', countryCode: 'US', locality: 'New York', postalCode: '10001', addressLines: ['350 Fifth Avenue']}}}), 500);
    }
    completePayment(result) { say('complete', String(result && typeof result === 'object' ? result.status : result)); }
    completePaymentMethodSelection() {} completeShippingContactSelection() {} completeShippingMethodSelection() {}
    abort() { say('abort'); }
  }
  Session.STATUS_SUCCESS = 0; Session.STATUS_FAILURE = 1;
  Object.defineProperty(window, 'ApplePaySession', {value: Session, writable: false, configurable: false});
})();
"""


def browser_apple_pay_token(network: str = 'Visa', last4: str = '1111') -> dict:
    """Выдуманный токен Apple Pay: форма настоящая, содержимое — нет."""
    fake = 'dGVzdA=='
    return {'transactionIdentifier': '0' * 64,
            'paymentMethod': {'displayName': f'{network} {last4}', 'network': network, 'type': 'debit'},
            'paymentData': {'version': 'EC_v1', 'data': fake, 'signature': fake,
                            'header': {'ephemeralPublicKey': fake, 'publicKeyHash': fake,
                                       'transactionId': '0' * 64}}}


def browser_apple_pay_script(token: dict | None = None) -> str:
    """Скрипт для `add_init_script`: подставной `ApplePaySession` с токеном внутри."""
    return (BROWSER_APPLE_PAY_JS.replace('__MARK__', BROWSER_APPLE_PAY_MARK)
            .replace('__TOKEN__', json.dumps(token or browser_apple_pay_token())))


def browser_apple_pay_host_check(url: str, hosts) -> str:
    """Хост страницы, если он назван в `hosts`; иначе ValueError — чужую страницу не трогаем."""
    host = (urlsplit(url).hostname or '').lower()
    if not host or host not in {str(h).lower() for h in hosts}:
        raise ValueError(f'хост «{host}» не назван песочницей (--host): эмуляция Apple Pay '
                         'не запускается где попало')
    return host


def browser_apple_pay_button(page, selector: str = BROWSER_APPLE_PAY_BUTTON):
    """Видимая кнопка Apple Pay в любом кадре страницы или None."""
    for frame in page.frames:
        try:
            found = frame.locator(selector).filter(visible=True)
            if found.count():
                return found.last
        except Exception:
            continue  # кадр ушёл, пока спрашивали
    return None


def browser_apple_pay_run(url: str, hosts, out_dir: str, pay: bool = True, finish: str = '',
                          success: str = BROWSER_APPLE_PAY_SUCCESS, *,
                          selector: str = BROWSER_APPLE_PAY_BUTTON,
                          button_ms: int = BROWSER_APPLE_PAY_BUTTON_MS,
                          result_ms: int = BROWSER_APPLE_PAY_RESULT_MS) -> dict:
    """
    Пройти тестовую оплату Apple Pay на странице `url`; кадры — в `out_dir`.

    Args:
        hosts: хосты песочниц, на которых можно (см. `browser_apple_pay_host_check`).
        pay: False — только посмотреть, есть ли кнопка.
        finish: текст кнопки возврата в магазин; пусто — не возвращаться (клиент закрыл страницу).
        success: регулярка «оплачено» по тексту страницы.

    Returns:
        `{'button', 'paid', 'finished', 'url', 'events', 'shots'}`; `events` — шаги сессии
        Apple Pay (`new 100.00 USD`, `begin`, `merchant …`, `complete 0`), `url` — без запроса.

    Raises:
        ValueError: хост не назван песочницей.
    """
    browser_apple_pay_host_check(url, hosts)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    got = {'button': False, 'paid': False, 'finished': False, 'url': '', 'events': [], 'shots': []}

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_context(viewport=BROWSER_APPLE_PAY_VIEWPORT,
                                       user_agent=BROWSER_APPLE_PAY_AGENT).new_page()
            page.add_init_script(browser_apple_pay_script())
            page.on('console', lambda m: got['events'].append(
                m.text[len(BROWSER_APPLE_PAY_MARK):].strip()[:200])
                if m.text.startswith(BROWSER_APPLE_PAY_MARK) else None)
            page.goto(url, timeout=BROWSER_APPLE_PAY_TIMEOUT_MS)
            button = _wait(page, lambda: browser_apple_pay_button(page, selector), button_ms)
            got['button'] = button is not None
            _shot(page, out, '01-page', got)
            if button is not None and pay:
                button.click(timeout=BROWSER_APPLE_PAY_TIMEOUT_MS)
                got['paid'] = bool(_wait(page, lambda: _text_has(page, success), result_ms))
                _shot(page, out, '02-paid', got)
                if got['paid'] and finish:
                    got['finished'] = _finish(page, finish)
                    _shot(page, out, '03-finish', got)
            got['url'] = page.url.split('?')[0]
        finally:
            browser.close()
    return got


# ------------------------------------------------------------------- приватные функции

def _wait(page, ready, limit_ms: int):
    """Опрашивать `ready`, пока не ответит чем-то непустым или не кончится срок."""
    deadline = time.monotonic() + limit_ms / 1000
    while True:
        value = ready()
        if value or time.monotonic() > deadline:
            return value
        page.wait_for_timeout(BROWSER_APPLE_PAY_POLL_MS)


def _text_has(page, pattern: str) -> bool:
    """Есть ли `pattern` в тексте любого кадра (без учёта регистра)."""
    for frame in page.frames:
        try:
            if re.search(pattern, frame.inner_text('body', timeout=2000), re.IGNORECASE):
                return True
        except Exception:
            continue
    return False


def _finish(page, text: str) -> bool:
    """Нажать возврат в магазин и дождаться ухода со страницы."""
    host = urlsplit(page.url).hostname
    for frame in page.frames:
        button = frame.get_by_text(text, exact=True).filter(visible=True)
        if button.count():
            button.first.click(timeout=10000)
            return bool(_wait(page, lambda: urlsplit(page.url).hostname != host, 20000))
    return False


def _shot(page, out: Path, name: str, got: dict) -> None:
    path = out / f'{name}.png'
    page.screenshot(path=str(path))
    got['shots'].append(str(path))


def _main(argv=None) -> int:
    ap = ToolArgumentParser(description='эмуляция Apple Pay на тестовой странице оплаты')
    ap.add_argument('url')
    ap.add_argument('--host', action='append', default=[], required=True,
                    help='хост песочницы, на котором можно; повторимо')
    ap.add_argument('--out', default='apple_pay', help='каталог кадров')
    ap.add_argument('--no-pay', action='store_true', help='только проверить, есть ли кнопка')
    ap.add_argument('--finish', default='', help='текст кнопки возврата в магазин')
    ap.add_argument('--success', default=BROWSER_APPLE_PAY_SUCCESS, help='регулярка «оплачено»')
    args = ap.parse_args(argv)
    try:
        got = browser_apple_pay_run(args.url, args.host, args.out, pay=not args.no_pay,
                                    finish=args.finish, success=args.success)
    except ValueError as err:
        print(f'ошибка: {err}', file=sys.stderr)
        return 2
    print(json.dumps(got, ensure_ascii=False, indent=2))
    return 0 if got['button'] and (args.no_pay or got['paid']) else 1


if __name__ == '__main__':
    sys.exit(_main())
