"""The page as a human sees it: login from `.env`, the embedded module, waiting with a baseline.

Search: run a script on a live page without login boilerplate, login from env then your script, page module for browser scripts
Documentation: web_drive

`web_drive_eval` executes JS, but every script anew carried the same four lines: the
login, pulling the embedded module out of the page's HTML, calling its initialization, and
its own `wait`. Each boilerplate had its own rakes:

* the password was substituted into the script with `sed`: an empty variable at the moment
  of substitution — and the login answers 422 "login" instead of the page's answer; here
  the password is read from `.env` (`config`) at the moment of the call, not at the moment
  of composing the script;
* the embedded import sat in double quotes in one template and in single quotes in another
  — a regex with one kind of quotes meets a page with the other and gives `reading '1' of
  null`; here the names and the argument are pulled from the HTML without guessing quotes;
  and where there is nothing to guess — `init=` carries the module and the call directly
  (the autodetect stayed a fallback: on a page with two modules it tends to initialize the
  wrong one);
* a `wait` without a baseline settled for the OLD table: the row already stood in the DOM
  from a previous render, the condition "the row appeared" was true at once, and the script
  left to read the previous numbers while the page was still redrawing the new ones; here
  the third argument `wait(fn, ms, base)` waits for a CHANGE from the baseline.

What is left to the script is the actual business: fill a field, click, return a number.
"""
import json

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.web_.web_drive import web_drive_eval

# The page's SHELL: the login (optional), the page under its own URL, its own module and
# its initialization, a `wait` with a baseline. All of it — the body of one async function,
# as `web_drive_eval` likes.
_BOOT = """
const wait = async (fn, ms = 9000, base) => { const t0 = Date.now();
    while (Date.now() - t0 < ms) { const v = fn && fn();
        const hit = base === undefined ? !!v
            : v != null && JSON.stringify(v) !== JSON.stringify(base);
        if (hit) return v; await new Promise(z => setTimeout(z, 120)); }
    return null; };
%(login)s
const pg = await (await fetch(%(url)s, {credentials: 'same-origin'})).text();
%(scan)s
const doc = new DOMParser().parseFromString(pg, 'text/html');
// the page's styles travel into the shell's head, otherwise a bare body is drawn without
// them and misleads: a modal without the [hidden] rule seems open.
document.head.append(...doc.head.querySelectorAll('style, link[rel=stylesheet]'));
document.body.innerHTML = doc.body.innerHTML;
const mod = await import(src);
await mod[nm](ia);
"""

# The fallback path when `init` is not passed: the initialization module is guessed by the
# markup. ⚠ the templates call both `api.js` and the page's module, and `notification.js`;
# usually the right one is not the first — which is why guessing is only a fallback, `init`
# is more exact.
#
# ⚠⚠ **The module's path is a group without the quote, and that used to be a bug.** The
# regex was written as `(["'])(([^"']+)\\2)`, that is, the third group included the
# **closing quote**: `import(...)` got `/static/js/api.js'` and fell with "Failed to fetch
# dynamically imported module" — with a quote at the end of the address. It is only visible
# on a page without an explicit `init`, which is why it lived on: whoever passed `init`
# never touched the fallback path.
_SCAN = """
const imps = [...pg.matchAll(/import\\s*\\{([^}]+)\\}\\s*from\\s*(["'])([^"']+)\\2/g)];
let src = '', nm = '', ia;
for (const m of imps) {
    for (const n of m[1].split(',').map(s => s.trim()).filter(Boolean)) {
        const c = pg.match(new RegExp(n + '\\\\s*\\\\(\\\\s*(["\\'])((.|\\\\n)*?)\\\\1'));
        if (c) { src = m[3]; nm = n; ia = c[2]; break; }
    }
    if (nm) break;
}
if (!nm) return {err: 'the page has no initialization call to attach — nothing ' +
                     'to import (say `init` for what to import)'};
"""

_LOGIN = """
const l = await fetch(%(url)s, {method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(%(body)s), credentials: 'same-origin'});
if (!l.ok) return {err: 'login', status: l.status};
"""


def web_drive_page(url, script, *, login=None, login_url='/auth/login',
                   wait_ms=20000, chrome='', init=None, shot='',
                   size=()) -> dict:
    """Run a script on a live page without the login and markup boilerplate.

    Search: script on a live page with login handled, login from env and run the script, page run without the four setup lines

    Before the `script` body the shell does its part: logs in (the account is taken from
    `.env` — `ADMIN_USERNAME`/`ADMIN_PASSWORD` — if `login` is not passed), opens the page,
    pulls its embedded ES module and the call of its initialization out of the page's HTML
    (quotes in the template may be any), puts the page's markup into the DOM and imports
    the module. The script can use `mod` (the imported page module), `pg` (its HTML) and
    `wait(fn, ms, base)` — with a baseline: it waits and returns a value once `fn()`
    DIFFERS from `base` (or becomes truthy, without `base`).

    Args:
        url: the address of the panel's live page (not a local file: the page is the one
            that lives under the account).
        script: the body of an async function — the actual business; `return <value>`.
        login: {'username','password','url'} or None — then from `.env`; False — a page
            without a login.
        login_url: the address of the panel's login handler.
        wait_ms: the waiting ceiling inside web_drive_eval.
        chrome: the path to the browser binary.
        init: {'file': 'the module url', 'name': 'function', 'argument': ...} — the module
            and the initialization call explicitly; without it the module is guessed by the
            markup (see the ⚠ in the header), and on a page with two modules it guesses
            wrong.
        shot: where to put the page's PNG after the run; empty — do not shoot.

    Returns:
        as `web_drive_eval`: {'value', 'console', 'storage', 'shot'}.
    """
    if login is None:
        login = {'username': config_get('ADMIN_USERNAME', ''),
                 'password': config_get('ADMIN_PASSWORD', '')}
    login_js = ''
    if login:
        body = json.dumps({'username': login.get('username', ''),
                           'password': login.get('password', '')})
        login_js = _LOGIN % {'url': json.dumps(login.get('url', login_url)),
                             'body': body}
    if init:
        arg = ('undefined' if 'argument' not in init
               else json.dumps(init['argument'], ensure_ascii=False))
        scan = (f"const src = {json.dumps(init['file'])}, "
                f"nm = {json.dumps(init['name'], ensure_ascii=False)}, ia = {arg};")
    else:
        scan = _SCAN
    full = _BOOT % {'login': login_js,
                    'url': json.dumps(url, ensure_ascii=False), 'scan': scan}
    # ⚠ We seat the browser on the START page, not on the target one: without a session the
    # target goes away by redirect to `/login?next=…`, and the DevTools target is then
    # searched by a foreign URL already. Under the account the start page is the login
    # handler itself: the shell then opens the target through `fetch` by itself (see
    # `_BOOT`).
    from urllib.parse import urlsplit
    p = urlsplit(url)
    start = f'{p.scheme}://{p.netloc}{login_url}' if login else url
    return web_drive_eval(start, full + script, wait_ms=wait_ms, chrome=chrome,
                          shot=shot, size=size or (1080, 2400))


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='A script on a live page without boilerplate: the shell logs in (the '
                    'account from .env), imports the page module, wait with a baseline.')
    ap.add_argument('url', help="the live page's address")
    ap.add_argument('-e', '--js', required=True,
                    help='the body of an async function — the actual business (with a return)')
    ap.add_argument('--wait-ms', type=int, default=20000)
    ap.add_argument('--init', default='',
                    help='the initialization module explicitly: "file|name|argument" '
                         '(the third part is text, not JSON; empty — autodetect)')
    ns = ap.parse_args()
    init = None
    if ns.init:
        mod_file, mod_fn, *mod_arg = ns.init.split('|', 2)
        init = {'file': mod_file, 'name': mod_fn,
                **({'argument': mod_arg[0]} if mod_arg else {})}
    res = web_drive_page(ns.url, ns.js, wait_ms=ns.wait_ms, init=init)
    print(json.dumps(res['value'], ensure_ascii=False))
