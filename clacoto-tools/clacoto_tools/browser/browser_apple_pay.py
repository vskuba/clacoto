"""Apple Pay emulation in Chromium: press the button on a test payment page without Safari and without a phone.

Real Apple Pay lives only in Safari with a card in Wallet: the payment page checks
`window.ApplePaySession` and without it doesn't draw the button. Here a stand-in
`ApplePaySession` is laid in before the page's scripts: the button appears, the press walks the whole
path (merchant validation → "finger presented" → token → `completePayment`), and you see what the
page and the server will do. The token is invented, it carries no Apple signature.

    python3 -m clacoto_tools.browser.browser_apple_pay URL --host sandbox.example.com --out /tmp/ap
    python3 -m clacoto_tools.browser.browser_apple_pay URL --host sandbox.example.com --no-pay     # just: is there a button
    python3 -m clacoto_tools.browser.browser_apple_pay URL --host sandbox.example.com --finish Finish

⚠ **Sandboxes only.** The page's host is named explicitly (`--host`); on a foreign one the run won't start.
A production provider will reject an invented token, but will log the attempt.

⚠ **This is not an Apple check.** The emulation verifies neither the merchant domain, nor the
certificate, nor the token decryption: a sandbox that accepted an invented token says nothing about a live phone.

⚠ **The button can hide in an iframe** — then you look for it with the page opened as the top window; the search
here walks nested frames too.

Search: Apple Pay emulation; test Apple Pay without Safari; press the Apple Pay button;
Documentation: browser_apple_pay
substitute ApplePaySession; test wallet payment.
"""
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# The button: Apple's web component and the class payment pages themselves draw it with.
BROWSER_APPLE_PAY_BUTTON = 'apple-pay-button, .apple-pay-btn, .apple-pay-button'

# How the page says the money was taken; each has its own — change with a flag.
BROWSER_APPLE_PAY_SUCCESS = r'payment (was )?success|successful|approved|thank you'

BROWSER_APPLE_PAY_TIMEOUT_MS = 60000
BROWSER_APPLE_PAY_BUTTON_MS = 30000
BROWSER_APPLE_PAY_RESULT_MS = 45000
BROWSER_APPLE_PAY_POLL_MS = 500
BROWSER_APPLE_PAY_VIEWPORT = {'width': 1200, 'height': 900}
BROWSER_APPLE_PAY_MARK = '[apple-pay]'

# Pages also decide whether to draw the button by the browser's name.
BROWSER_APPLE_PAY_AGENT = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 '
                           '(KHTML, like Gecko) Version/18.3 Safari/605.1.15')

# The journal gets steps, not contents: the merchant session and the token are someone else's secrets.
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
    """An invented Apple Pay token: the shape is real, the contents aren't.

    Search: invented apple pay token with real shape, fake apple pay token for tests, stand in payment token
    """
    fake = 'dGVzdA=='
    return {'transactionIdentifier': '0' * 64,
            'paymentMethod': {'displayName': f'{network} {last4}', 'network': network, 'type': 'debit'},
            'paymentData': {'version': 'EC_v1', 'data': fake, 'signature': fake,
                            'header': {'ephemeralPublicKey': fake, 'publicKeyHash': fake,
                                       'transactionId': '0' * 64}}}


def browser_apple_pay_script(token: dict | None = None) -> str:
    """A script for `add_init_script`: a stand-in `ApplePaySession` with the token inside.

    Search: init script with a stand in apple pay session, inject a fake applepay session, apple pay test script
    """
    return (BROWSER_APPLE_PAY_JS.replace('__MARK__', BROWSER_APPLE_PAY_MARK)
            .replace('__TOKEN__', json.dumps(token or browser_apple_pay_token())))


def browser_apple_pay_host_check(url: str, hosts) -> str:
    """The page's host, if it is named in `hosts`; otherwise ValueError — we don't touch foreign pages.

    Search: check the page host is allowed, only touch named hosts, apple pay host guard
    """
    host = (urlsplit(url).hostname or '').lower()
    if not host or host not in {str(h).lower() for h in hosts}:
        raise ValueError(f'host "{host}" is not named as a sandbox (--host): Apple Pay '
                         'emulation does not run just anywhere')
    return host


def browser_apple_pay_button(page, selector: str = BROWSER_APPLE_PAY_BUTTON):
    """A visible Apple Pay button in any frame of the page, or None.

    Search: find a visible apple pay button in any frame, locate the apple pay button, is there an apple pay button
    """
    for frame in page.frames:
        try:
            found = frame.locator(selector).filter(visible=True)
            if found.count():
                return found.last
        except Exception:
            continue  # the frame left while we were asking
    return None


def browser_apple_pay_run(url: str, hosts, out_dir: str, pay: bool = True, finish: str = '',
                          success: str = BROWSER_APPLE_PAY_SUCCESS, *,
                          selector: str = BROWSER_APPLE_PAY_BUTTON,
                          button_ms: int = BROWSER_APPLE_PAY_BUTTON_MS,
                          result_ms: int = BROWSER_APPLE_PAY_RESULT_MS) -> dict:
    """
    Walk a test Apple Pay payment on page `url`; frames go to `out_dir`.

    Search: walk a test apple pay payment, run the apple pay flow with frames, test apple pay on a page

    Args:
        hosts: sandbox hosts the run is allowed on (see `browser_apple_pay_host_check`).
        pay: False — just look whether the button exists.
        finish: text of the back-to-store button; empty — don't go back (the client closed the page).
        success: a regex for "paid" in the page text.

    Returns:
        `{'button', 'paid', 'finished', 'url', 'events', 'shots'}`; `events` — steps of the
        Apple Pay session (`new 100.00 USD`, `begin`, `merchant …`, `complete 0`), `url` — without the query.

    Raises:
        ValueError: the host is not named as a sandbox.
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


# ------------------------------------------------------------------- private functions

def _wait(page, ready, limit_ms: int):
    """Poll `ready` until it answers with something non-empty or the term runs out."""
    deadline = time.monotonic() + limit_ms / 1000
    while True:
        value = ready()
        if value or time.monotonic() > deadline:
            return value
        page.wait_for_timeout(BROWSER_APPLE_PAY_POLL_MS)


def _text_has(page, pattern: str) -> bool:
    """Whether `pattern` is in the text of any frame (case-insensitive)."""
    for frame in page.frames:
        try:
            if re.search(pattern, frame.inner_text('body', timeout=2000), re.IGNORECASE):
                return True
        except Exception:
            continue
    return False


def _finish(page, text: str) -> bool:
    """Press the back-to-store button and wait for the page to be left."""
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
    ap = ToolArgumentParser(description='Apple Pay emulation on a test payment page')
    ap.add_argument('url')
    ap.add_argument('--host', action='append', default=[], required=True,
                    help='sandbox host the run may use; repeatable')
    ap.add_argument('--out', default='apple_pay', help='frame output directory')
    ap.add_argument('--no-pay', action='store_true', help='only check whether the button exists')
    ap.add_argument('--finish', default='', help='text of the back-to-store button')
    ap.add_argument('--success', default=BROWSER_APPLE_PAY_SUCCESS, help='regex for "paid"')
    args = ap.parse_args(argv)
    try:
        got = browser_apple_pay_run(args.url, args.host, args.out, pay=not args.no_pay,
                                    finish=args.finish, success=args.success)
    except ValueError as err:
        print(f'error: {err}', file=sys.stderr)
        return 2
    print(json.dumps(got, ensure_ascii=False, indent=2))
    return 0 if got['button'] and (args.no_pay or got['paid']) else 1


if __name__ == '__main__':
    sys.exit(_main())
