"""
Log in through a form and shoot PNGs of several pages — with one command.

Search: shoot several pages after logging in through a form, screenshot pages behind a login in one command, capture the pages after the form
Documentation: browser_login

Born on the task "attach dashboard screenshots to the ticket": login, a context
switcher (brand, project, tenant), and three or four pages. By hand this is a
`clacoto_tools.browser` scenario plus combing through the tape every time, and the tape is not it: JPEGs
window-sized, and identical consecutive frames do not make it in. Here the frame is taken straight
from the session page, PNG, at full height if wanted.

## How it is built

1. The `browser_scenario_run` scenario: `goto` the form, `fill` fields with values from
   `secrets` (`{{name}}`, they never reach the trace or the journal), `click` the button.
2. Clicks after login (`clicks`) — the same scenario, the same session.
3. Each page: `goto`, pause, page clicks (`page_clicks` — open a card, expand a row),
   `page.screenshot` into a file.
4. Marks (`marks`): selector → `bounding_box` in the browser → an arrow with a label
   over the PNG (`image_arrows`). Coordinates come from the browser, not by eye; for a
   full-height shot the scroll offset is added to them.
5. Frames for documents: `crop` cuts the shot along an element (a card without the header
   and menu), `blur` blurs selectors with PII (`image_fix_blur`) — the frame's
   layout stays readable, the value — does not.
6. PII scan: each page's `document.body.innerText` runs through
   `browser_login_shots_pii`; what is found (email/IP/PAN, values no longer
   than 10 characters) lands in `pii-report.md` next to the shots — a check that
   `blur` covered everything, readable in one line rather than nine frames.

Creds are never passed as arguments: the arguments carry **key names** (`selector=KEY`),
the values are read by `config_env` from `.env`/`.env.local` of the `--root` directory. Otherwise the password
settles into the shell history and into `ps` output.

## ⚠ Rakes

* **Context from the URL ≠ session context.** An SPA often draws what is in the
  address into the header (`/wc1/...`), but loads data by the context stored on the server,
  which switches through a separate call *after* rendering. The result — a "WC1" header, another
  brand's table, and the shot lies. Switch context by a click in the switcher
  (`clicks`), not by address; verify by the frame's contents.
* A MUI `Select` opens by a click on `[role=combobox]`, items are `li[role=option]`;
  exact text match — `:text-is("WC1")`.
* The pause after `goto` (`wait_ms`) is not cosmetics: SPA tables finish loading after
  `domcontentloaded`; without the pause you shoot an empty grid.
* A selector from `blur` found no element — the shot is **not taken**: a frame with
  unblurred PII never goes out, and a failure is more honest than a silent leak.
  Same when a PII window fell outside the frame (say, the crop cut off the header with
  the address): the frame is edited in a temp file and moved into place only
  after a successful blur.
* The PII scan is a report, not a lock: it sees a value in the page text but does not
  know whether it got into the frame and whether `blur` covered it. The report is read
  together with the frames.
* Marks, crop, and blur on a window shot share one scroll: the frame will stay where
  the scrollable block scrolled to during box collection — the argument order
  matters; for long pages `--full` is more reliable.

CLI:

    python -m clacoto_tools.browser.browser_login_shots --base https://stage.example.com \\
        --root /path/to/project \\
        --field 'input[name=email]=UI_EMAIL' --field 'input[name=password]=UI_PASSWORD' \\
        --click 'header [role=combobox] >> nth=0' --click 'li[role=option]:text-is("WC1")' \\
        --page '/wc1/settings/cascading=cascading.png' --out /tmp/shots [--full] \\
        --page-click 'payouts.png|tr:has-text("a54422b0")' \\
        --mark 'cascading.png|tr:has-text("Payco")|Payco payout in cascading' \\
        --blur 'header .user-email' --blur '03-payouts.png|td:nth-child(3)' \\
        --crop '08-card.png|div.MuiDialog-container' --pii 'cid=\\bcid\\b\\s*\\d+'
"""
import argparse
import asyncio
import os
import re
import sys

from clacoto_tools.config_.config_ import config_env

from clacoto_tools.browser.browser_pool import (
    browser_pool_session_close,
    browser_pool_session_get,
    browser_pool_session_open,
    browser_pool_start,
    browser_pool_stop,
)
from clacoto_tools.browser.scenario.browser_scenario import BrowserScenario, BrowserScenarioStep
from clacoto_tools.function_.function_lazy_importer import function_lazy_importer
from clacoto_tools.image_.image_arrow import image_arrows
from clacoto_tools.image_.image_fix import image_fix_blur

# browser_scenario_run builds a fastapi router at import (~60 MB RSS, logfire and requests
# behind it) — at call time, not here: every pytest worker collects every test file. The
# test's monkeypatch of `browser_scenario_run` is kept: ensure never replaces a cached name.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'browser_scenario_run': ('clacoto_tools.browser.scenario.browser_scenario_run', 'browser_scenario_run'),
})

BROWSER_LOGIN_SHOTS_WAIT_MS = 6000
BROWSER_LOGIN_SHOTS_VIEWPORT = {'width': 1600, 'height': 900}
BROWSER_LOGIN_SHOTS_BLUR_RADIUS = 9   # the same σ as IMAGE_FIX_BLUR_RADIUS
# What we look for in the page text. A value leaves into the report as a prefix ≤10 characters
# (the data_mask rule: only the imprint goes out). IPv4 also catches version numbers —
# the report is for a human to sort through, not a verdict.
BROWSER_LOGIN_SHOTS_PII = {
    'email': r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}',
    'ipv4': r'\b(?:\d{1,3}\.){3}\d{1,3}\b',
    'pan': (r'(?<!\d)(?:4\d{12,18}|5[1-5]\d{14}|6(?:011|5\d{1,3})\d{8,11}|3[47]\d{13})'
            r'(?!\d)'),
    'masked_pan': r'\b\d{4,8}\*{4,12}\d{1,4}\b',
}
BROWSER_LOGIN_SHOTS_PII_PREFIX = 10


async def browser_login_shots(base: str, fields: dict, secrets: dict, pages: list,
                              out_dir: str, login_path: str = '/login',
                              submit: str = 'button[type=submit]', clicks: list | None = None,
                              wait_ms: int = BROWSER_LOGIN_SHOTS_WAIT_MS, full_page: bool = False,
                              viewport: dict | None = None, page_clicks: dict | None = None,
                              marks: dict | None = None, blur: dict | None = None,
                              crop: dict | None = None, pii: dict | None = None,
                              blur_radius: int = BROWSER_LOGIN_SHOTS_BLUR_RADIUS) -> list:
    """Log in by form, do the clicks, shoot the pages; return the PNG paths.

    Search: shoot the pages after the form login, capture pngs of pages behind the login, screenshot several pages after logging in

    Args:
        base: the site root without a trailing `/`.
        fields: {field selector: secret name} — the value is substituted from `secrets`.
        secrets: {name: value}; they never reach the trace and the scenario journal.
        pages: [(path from base, PNG file name)].
        clicks: selectors to click after login (the context switcher).
        page_clicks: {file name: [selector]} — clicks on the page before its shot.
        marks: {file name: [(selector, label)]} — arrows onto elements after the shot.
        blur: {file name | '*': [selector]} — blur these regions on the shot (PII).
        crop: {file name | '*': selector} — crop the shot along an element.
        pii: {file name | '*': {kind: regex}} — extend the standard PII search;
            pages are always scanned, hits go to `pii-report.md` in `out_dir`.
        blur_radius: sigma of the blur gaussian, px.

    Raises:
        RuntimeError: the login or a click did not work — with the step number and the scenario error;
            a mark or PII selector found no element, or a blur window fell outside
            the frame — with the file name and selector, the frame does not stay under the name.
    """
    _lazy('browser_scenario_run')
    step = BrowserScenarioStep
    steps = [step(action='goto', url=base + login_path)]
    steps += [step(action='fill', selector=sel, value='{{%s}}' % name) for sel, name in fields.items()]
    steps += [step(action='click', selector=submit), step(action='wait_ms', value=str(wait_ms))]
    for sel in clicks or []:
        steps += [step(action='click', selector=sel), step(action='wait_ms', value='1000')]
    if clicks:
        steps.append(step(action='wait_ms', value=str(wait_ms)))

    await browser_pool_start()
    session = await browser_pool_session_open(name='login-shots',
                                              viewport=viewport or BROWSER_LOGIN_SHOTS_VIEWPORT)
    sid = session['session_id']
    saved = []
    hits_by_file: dict = {}  # already before try: the report in finally must see even a broken run
    try:
        run = await browser_scenario_run(BrowserScenario(name='login-shots', steps=steps),
                                         session_id=sid, secrets=secrets, film=False)
        if run['status'] != 'ok':
            raise RuntimeError(f"step {run.get('step_no')}: {run.get('error')} (address {run.get('url')})")
        page = browser_pool_session_get(sid)['page']
        os.makedirs(out_dir, exist_ok=True)
        for path, name in pages:
            await page.goto(base + path, wait_until='domcontentloaded')
            await page.wait_for_timeout(wait_ms)
            for sel in (page_clicks or {}).get(name, []):
                await page.locator(sel).first.click()
                await page.wait_for_timeout(wait_ms // 2)
            crop_sel = (crop or {}).get(name) or (crop or {}).get('*')
            blur_sels = [s for k in (name, '*') for s in (blur or {}).get(k, [])]
            # all=True for blur: a column selector (`td:nth-child(3)`) finds
            # every cell — blurring only the first one means handing out the PII of the rest
            specs = ([(crop_sel, '', False)] if crop_sel else []) \
                + [(s, '', True) for s in blur_sels] \
                + [(s, l, False) for s, l in (marks or {}).get(name, [])]
            # a single box collection: marks, crop, and blur see the same
            # scroll — two _boxes calls on a window shot would have drifted apart
            groups = await _boxes(page, specs, name, full_page)
            n_crop = 1 if crop_sel else 0
            crop_box = groups[0][0]['box'] if n_crop else None
            blur_boxes = [b for g in groups[n_crop:n_crop + len(blur_sels)] for b in g]
            mark_boxes = [b for g in groups[n_crop + len(blur_sels):] for b in g]
            text = await page.evaluate('document.body ? document.body.innerText : ""')
            hits_by_file[name] = browser_login_shots_pii(
                text, {**BROWSER_LOGIN_SHOTS_PII, **(pii or {}).get('*', {}),
                       **(pii or {}).get(name, {})})
            # ⚠ The shot is written to a temp file and moved into place
            # after crop and blur: a failed edit must not leave on disk
            # a frame with unblurred PII under the final name.
            target = os.path.join(out_dir, name)
            # ⚠ the temp frame is edited with PIL — the extension must be .png:
            # save() does not guess the format from an unknown suffix and dies
            raw = os.path.join(out_dir, '.' + name + '.tmp.png')
            await page.screenshot(path=raw, full_page=full_page)
            try:
                ox = oy = 0
                if crop_box:
                    ox, oy = int(crop_box[0]), int(crop_box[1])
                    _crop_png(raw, (ox, oy, ox + int(crop_box[2]), oy + int(crop_box[3])))
                if blur_boxes:
                    got = image_fix_blur(raw, raw,
                                         [(m['box'][0] - ox, m['box'][1] - oy,
                                           m['box'][0] + m['box'][2] - ox,
                                           m['box'][1] + m['box'][3] - oy) for m in blur_boxes],
                                         radius=blur_radius)
                    if got['boxes'] < len(blur_boxes):
                        raise RuntimeError(
                            f'{name}: blurred windows {got["boxes"]} of {len(blur_boxes)} — '
                            f'a PII window fell outside the frame (crop?), the frame is not written')
                if mark_boxes:
                    image_arrows(raw, [{'box': (m['box'][0] - ox, m['box'][1] - oy,
                                                m['box'][2], m['box'][3]),
                                        'label': m['label']} for m in mark_boxes])
                os.replace(raw, target)
            except BaseException:
                if os.path.exists(raw):
                    os.remove(raw)
                raise
            saved.append(target)
    finally:
        # the report must catch up even with a broken run: the first pages' frames are
        # already on disk, without the "what is lit up" line they cannot be checked by eye
        if hits_by_file:
            browser_login_shots_pii_report(out_dir, hits_by_file)
        await browser_pool_session_close(sid)
        await browser_pool_stop()
    return saved


def browser_login_shots_pii(text: str, patterns: dict | None = None) -> list:
    """PII in the page text: [{'kind','value'}] — the value truncated to 10 characters.

    Search: pii in the page text truncated, find personal data on the page, detect pii in page text

    A back-office shot is evidence, and evidence with open email addresses
    and client cards does not go out. Before warming up PIL, one must
    learn what exactly is lit up: the page-text scan answers with a list in
    a second, without Playwright and without frames.

    Args:
        text: `document.body.innerText` (or any other text).
        patterns: {kind: regex}; empty — `BROWSER_LOGIN_SHOTS_PII`.

    Returns:
        [{'kind', 'value'}], where value is a prefix ≤10 characters: a full address
        or PAN never makes it into the report.

    ⚠ The regexes look at the page text, not at the frame: a value may be
      in the DOM and not in the shot window (and the reverse — baked into an image
      that is not in the text). The report is a reason to look at the frame, not a replacement
      for looking.
    """
    out = []
    for kind, pat in (patterns or BROWSER_LOGIN_SHOTS_PII).items():
        for m in re.finditer(pat, text):
            out.append({'kind': kind, 'value': m.group(0)[:BROWSER_LOGIN_SHOTS_PII_PREFIX]})
    return out


def browser_login_shots_pii_report(out_dir: str, hits_by_file: dict) -> str:
    """Write what was found into `out_dir/pii-report.md`; return the path ('' — clean).

    Search: write found pii into a report file, pii report markdown, save the pii findings

    The format is a line `file.png: kind "value"` per hit: the file is read by eye
    next to the report, and the "kind" tells which selector to add to --blur.
    """
    if not any(hits_by_file.values()):
        return ''
    report = os.path.join(out_dir, 'pii-report.md')
    with open(report, 'w', encoding='utf-8') as fh:
        fh.write('# PII in the shots\n\n')
        for name, hits in hits_by_file.items():
            for hit in hits:
                fh.write(f'{name}: {hit["kind"]} "{hit["value"]}"\n')
    return report


async def _boxes(page, specs: list, name: str, full_page: bool) -> list:
    """Specs `(selector, label, all)` → a list of box lists, one per spec.

    `all=False` — the first match (the mark's arrow); `all=True` — every found
    element (PII blur: one blurred table row does not cover a column).
    Zero found — RuntimeError; for `all=True` an invisible match (no box)
    is skipped: its pixels are not in the frame anyway.
    """
    if specs:
        # ⚠ SPA tables scroll inside their own container, not the window: a "full height"
        # shot does not reveal them, and a row below the first screen does not reach the frame.
        # Scrolling to the first element moves such a container too.
        # By the center, not "anywhere visible": at the frame edge an arrow and its label have nowhere to stand.
        await page.locator(specs[0][0]).first.evaluate("e => e.scrollIntoView({block: 'center'})")
        await page.wait_for_timeout(500)
    scroll = await page.evaluate('[window.scrollX, window.scrollY]') if full_page else [0, 0]
    height = (await page.evaluate('document.documentElement.scrollHeight') if full_page
              else page.viewport_size['height'])
    groups = []
    for sel, label, every in specs:
        loc = page.locator(sel)
        count = await loc.count()
        if not count:
            raise RuntimeError(f'{name}: selector "{sel}" found nothing')
        group = []
        for j in range(count if every else 1):
            box = await loc.nth(j).bounding_box()
            if not box:
                if every:
                    continue  # in the DOM but not rendered — no pixels in the frame
                raise RuntimeError(f'{name}: selector "{sel}" found no visible element')
            # ⚠ The element is in the DOM but scrolled out of the window (a scrollable modal):
            # the arrow would point into emptiness, and the PII would stay unblurred.
            y = box['y'] + scroll[1]
            if y + box['height'] < 0 or y > height:
                raise RuntimeError(f'{name}: "{sel}" outside the frame (y={int(y)}, frame {height}) — '
                                   f'the element is in another scrollable block or below the fold; '
                                   f'for long pages — --full')
            group.append({'box': (box['x'] + scroll[0], box['y'] + scroll[1],
                                  box['width'], box['height']), 'label': label})
        if not group:
            raise RuntimeError(f'{name}: selector "{sel}" — invisible elements only, '
                               f'nothing to blur, the frame is not written')
        groups.append(group)
    return groups


def _crop_png(path: str, box: tuple) -> None:
    """Crop a PNG by the window (x0, y0, x1, y1) in place."""
    from PIL import Image

    with Image.open(path) as im:
        im.crop(tuple(int(v) for v in box)).save(path)


def _by_file(items: list) -> dict:
    """'FILE.png|VALUE' | 'VALUE' → {FILE | '*': [VALUE]}; the order survives."""
    out = {}
    for item in items:
        name, sep, value = item.partition('|')
        out.setdefault(name if sep else '*', []).append(value if sep else name)
    return out


def _cli(argv=None):
    ap = argparse.ArgumentParser(description='Log in through a form and shoot PNGs of pages.')
    ap.add_argument('--base', required=True)
    ap.add_argument('--login', default='/login', help='the login form path')
    ap.add_argument('--root', default='.', help='project directory with .env/.env.local for the --field keys')
    ap.add_argument('--field', action='append', required=True, metavar='SELECTOR=KEY',
                    help='a form field and the env-file key name holding its value')
    ap.add_argument('--submit', default='button[type=submit]')
    ap.add_argument('--click', action='append', default=[], help='a click after login (in order)')
    ap.add_argument('--page', action='append', required=True, metavar='PATH=FILE.png')
    ap.add_argument('--out', required=True, help='directory for the PNGs')
    ap.add_argument('--wait-ms', type=int, default=BROWSER_LOGIN_SHOTS_WAIT_MS)
    ap.add_argument('--full', action='store_true', help='the whole page, with scrolling')
    ap.add_argument('--width', type=int, default=BROWSER_LOGIN_SHOTS_VIEWPORT['width'])
    ap.add_argument('--height', type=int, default=BROWSER_LOGIN_SHOTS_VIEWPORT['height'],
                    help='window height: a table in an inner container taller than the window will not '
                         'open up, and the last row has nowhere to leave room for an arrow')
    ap.add_argument('--page-click', action='append', default=[], metavar='FILE.png|SELECTOR',
                    help='a click on the page before its shot (in order)')
    ap.add_argument('--mark', action='append', default=[], metavar='FILE.png|SELECTOR|LABEL',
                    help='an arrow with a label onto a page element')
    ap.add_argument('--blur', action='append', default=[], metavar='FILE.png|SELECTOR',
                    help='blur the selector region on the shot (PII); without a file name — on all of them')
    ap.add_argument('--blur-radius', type=int, default=BROWSER_LOGIN_SHOTS_BLUR_RADIUS,
                    help='blur: sigma of the gaussian, px')
    ap.add_argument('--crop', action='append', default=[], metavar='FILE.png|SELECTOR',
                    help='crop the shot along an element (a card without the header and menu)')
    ap.add_argument('--pii', action='append', default=[], metavar='NAME=REGEX',
                    help='add a PII kind to the page-text scan (into the report); '
                         'with | — for one file only')
    a = ap.parse_args(argv)

    env = {**config_env(a.root), **os.environ}
    fields, secrets = {}, {}
    for item in a.field:
        sel, _, key = item.rpartition('=')
        if not env.get(key):
            sys.exit(f'key {key} is empty or not found in {a.root}/.env*')
        name = key.lower()
        fields[sel], secrets[name] = name, env[key]
    pages = [tuple(p.rsplit('=', 1)) for p in a.page]
    page_clicks, marks = {}, {}
    for item in a.page_click:
        name, _, sel = item.partition('|')
        page_clicks.setdefault(name, []).append(sel)
    for item in a.mark:
        name, sel, label = (item.split('|', 2) + ['', ''])[:3]
        marks.setdefault(name, []).append((sel, label))
    blur, crop = _by_file(a.blur), {k: v[-1] for k, v in _by_file(a.crop).items()}
    pii = {}
    for item in a.pii:
        kind, sep, pat = item.partition('=')        # the pattern is everything after the first '='
        if not sep or not pat:
            sys.exit(f'pii {item!r}: expected NAME=REGEX or FILE.png|NAME=REGEX')
        file_, _, kind = kind.rpartition('|')
        if not kind:
            sys.exit(f'pii {item!r}: empty PII kind name')
        file_ = file_ or '*'
        try:
            re.compile(pat)
        except re.error as err:
            sys.exit(f'pii {item!r}: {err}')
        pii.setdefault(file_, {})[kind] = pat
    try:
        for path in asyncio.run(browser_login_shots(
                a.base.rstrip('/'), fields, secrets, pages, a.out, a.login, a.submit,
                a.click, a.wait_ms, a.full, {'width': a.width, 'height': a.height},
                page_clicks, marks, blur, crop, pii, a.blur_radius)):
            print(path)
    except RuntimeError as err:
        sys.exit(f'login-shots: {err}')


if __name__ == '__main__':
    _cli()
