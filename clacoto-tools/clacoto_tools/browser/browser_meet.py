"""Google Meet from your own Chrome: join silently, turn captions on, read them into a file, write into the chat.

Search: google meet from your own chrome, join silently read captions write chat, drive a meet tab
Documentation: browser_meet

Ladder rung "step 1": microphone and camera off, no sound. We listen to Meet's captions —
they arrive in the page as growing "speaker + text" blocks, and the same block
repeats many times across snapshots while the phrase is being finished. `browser_meet_merge` folds
snapshots into a transcript: a growing block of the same speaker replaces the old one, a new one — gets appended.

⚠ **Meet's selectors are undocumented and change** — reconnaissance on a live meeting:
`python -m clacoto_tools.browser.browser_meet dump <url>` saves the captions region HTML, and by it
you fix `BROWSER_MEET_JS_ROWS` and the join buttons. Meet's captions get terms and
accents wrong; more accurate is your own audio transcription (step 2, not done here).

⚠ **Ethics and rules:** an AI assistant's presence on a client meeting — only with the client's
knowledge. Covert recording may violate the platform's rules and the law.

Launch (Chrome already up with `--remote-debugging-port=9223`, signed in to Google):

    PYTHONPATH=. python3 -m clacoto_tools.browser.browser_meet listen <url> --out meet.txt --minutes 30
    PYTHONPATH=. python3 -m clacoto_tools.browser.browser_meet say <url> "chat text"
"""
import argparse
import sys
import time

BROWSER_MEET_CDP = 'http://127.0.0.1:9223'

# Caption blocks: Meet puts a region with aria-label "Captions"/«Субтитры»; inside it each
# speaker is a separate block, with the name and the text inside. The structure inside is not
# guaranteed, so we take the block's lines: the first is the name, the rest — the text.
BROWSER_MEET_JS_ROWS = """() => {
  const region = document.querySelector(
    '[role="region"][aria-label*="aption"], [role="region"][aria-label*="убтитр"]');
  if (!region) return null;
  const rows = [];
  for (const block of region.children) {
    const lines = (block.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
    if (lines.length >= 2) rows.push([lines[0], lines.slice(1).join(' ')]);
    else if (lines.length === 1) rows.push(['', lines[0]]);
  }
  return rows;
}"""


def browser_meet_merge(transcript: list, rows: list) -> list:
    """
    Fold a captions snapshot into the transcript.

    Search: fold a captions snapshot into the transcript, merge meet captions, append captions to the transcript

    Args:
        transcript: what has accumulated, `[[speaker, text], …]`; changed in place.
        rows: the current snapshot, `[[speaker, text], …]` in on-screen order.

    Returns:
        list: new and changed entries `[(speaker, text)]` — what is worth showing.
        A block of the same speaker whose text grew (or was rephrased by Meet
        at the phrase's end) replaces the last entry instead of duplicating it.
    """
    changed = []
    for speaker, text in rows:
        text = text.strip()
        if not text:
            continue
        last = transcript[-1] if transcript else None
        if last and last[0] == speaker and (text.startswith(last[1]) or last[1].startswith(text)
                                            or _close(last[1], text)):
            if text != last[1] and len(text) >= len(last[1]):
                last[1] = text
                changed.append((speaker, text))
        elif not any(r[0] == speaker and r[1] == text for r in transcript[-5:]):
            transcript.append([speaker, text])
            changed.append((speaker, text))
    return changed


def browser_meet_format(transcript: list) -> str:
    """The transcript as text: one "Name: phrase" per line.

    Search: transcript as name phrase lines, format the meet transcript, render captions as text
    """
    return '\n'.join(f'{s or "?"}: {t}' for s, t in transcript) + '\n'


def browser_meet_join(page, name: str = '') -> str:
    """
    Join the call silently: microphone and camera off, captions on.

    Search: join google meet and turn on captions; enter a meeting with the microphone
    off; connect to chrome over cdp and join meet.

    Returns:
        str: what was pressed to join — "Join now" / "Ask to join" and the like; empty if the
        buttons were not found (then finishing the join is on human hands).
    """
    page.bring_to_front()
    page.wait_for_timeout(3000)
    name_input = page.locator('input[aria-label*="name" i], input[placeholder*="name" i]').first
    if name and name_input.count() and name_input.is_visible():
        name_input.fill(name)
    for device in ('mic', 'cam'):
        browser_meet_off(page, device)
    joined = _click_any(page, ['Join now', 'Ask to join', 'Приєднатися', 'Попросити',
                               'Присоединиться', 'Попросить'])
    page.wait_for_timeout(4000)
    browser_meet_captions(page)
    return joined


# While the device is ON, the button's label starts with the verb "turn off".
BROWSER_MEET_ON_PREFIX = ('turn off', 'вимкнути', 'выключить', 'отключить')


BROWSER_MEET_DEVICE_WORDS = {'mic': ('мікрофон', 'микрофон', 'microphone'),
                             'cam': ('камеру', 'камеру', 'camera')}


def browser_meet_off(page, device: str) -> bool:
    """
    Turn off the microphone (`'mic'`) or the camera (`'cam'`), only if they are on.

    Search: turn off the microphone or camera, mute mic or cam in meet, switch off a meet device

    ⚠ Meet's keys (`Ctrl+D`, `Ctrl+E`) are toggles: `Ctrl+E` pressed blind on an
    off camera will turn it ON. So we look at the button label, which changes
    with the state («Вимкнути мікрофон» — on, «Увімкнути» — off).
    ⚠ The `(ctrl + d)` hint in the label is visible only on hover — you cannot search by it.

    Returns:
        bool: True — turned off just now; False — already off, or no such button.
    """
    for button in page.locator('button[aria-label]').all():
        label = (button.get_attribute('aria-label') or '').lower()
        if any(w in label for w in BROWSER_MEET_DEVICE_WORDS[device]) and label.startswith(
                BROWSER_MEET_ON_PREFIX):
            button.click()
            return True
    return False


def browser_meet_captions(page) -> bool:
    """Turn captions on if the captions region is not visible yet. True — they are on screen.

    Search: turn captions on if not visible, enable meet captions, are captions on screen
    """
    if page.evaluate(BROWSER_MEET_JS_ROWS) is not None:
        return True
    for label in ('Увімкнути субтитри', 'Turn on captions', 'Включить субтитры'):
        button = page.locator(f'button[aria-label*="{label}"]').first
        if button.count():
            button.click()
            page.wait_for_timeout(2000)
            break
    return page.evaluate(BROWSER_MEET_JS_ROWS) is not None


def browser_meet_listen(page, out: str, minutes: float = 30, poll: float = 1.0) -> list:
    """
    Read captions into the file `out` until the time or the call runs out.

    Search: google meet meeting transcript; read a conversation's captions into
    a file.

    Returns:
        list: the transcript `[[speaker, text], …]`. The file is rewritten in full on
        every change, so it can be read while the meeting is going.
    """
    transcript, end = [], time.time() + minutes * 60
    while time.time() < end:
        rows = page.evaluate(BROWSER_MEET_JS_ROWS)
        if rows and browser_meet_merge(transcript, rows):
            with open(out, 'w', encoding='utf-8') as f:
                f.write(browser_meet_format(transcript))
        if 'meet.google.com' not in page.url or page.locator('text=You left the meeting').count():
            break
        time.sleep(poll)
    return transcript


def browser_meet_say(page, text: str) -> bool:
    """Write into the meeting chat. False — the chat or its field were not found.

    Search: write into the meeting chat, send a meet chat message, say something in the meet
    """
    box = page.locator('textarea[aria-label*="message" i], textarea[placeholder*="message" i]').first
    if not box.count():
        page.keyboard.press('Control+Alt+c')  # open the chat
        page.wait_for_timeout(1500)
    if not box.count():
        return False
    box.fill(text)
    page.keyboard.press('Enter')
    return True


def main(argv=None):
    """CLI: python -m browser.browser_meet join|listen|say|dump URL — drive a Google
    Meet tab from the command line.

    Search: google meet from the command line, join listen or speak in a meet as cli, meet captions and chat in the shell

    """
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('action', choices=['join', 'listen', 'say', 'dump'])
    ap.add_argument('url')
    ap.add_argument('text', nargs='?', default='')
    ap.add_argument('--out', default='meet.txt')
    ap.add_argument('--minutes', type=float, default=30)
    ap.add_argument('--name', default='')
    ap.add_argument('--cdp', default=BROWSER_MEET_CDP)
    args = ap.parse_args(argv)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(args.cdp, timeout=20000)
        try:
            page = _page(browser, args.url)
            page.set_default_timeout(8000)
            if args.action == 'join':
                print('join:', browser_meet_join(page, args.name) or 'button not found')
            elif args.action == 'listen':
                print('join:', browser_meet_join(page, args.name) or 'button not found', file=sys.stderr)
                t = browser_meet_listen(page, args.out, args.minutes)
                print(f'entries: {len(t)} → {args.out}')
            elif args.action == 'say':
                print('sent' if browser_meet_say(page, args.text) else 'chat not found')
            else:
                html = page.evaluate("() => (document.querySelector('[role=\"region\"][aria-label*=\"aption\"], "
                                     "[role=\"region\"][aria-label*=\"убтитр\"]') || document.body).outerHTML")
                open(args.out, 'w', encoding='utf-8').write(html)
                print(f'captions HTML → {args.out} ({len(html)} chars)')
        finally:
            browser.close()


def _close(old: str, new: str) -> bool:
    """Meet edits the end of a phrase: we call it the same block if the beginning (80%) matched."""
    n = int(min(len(old), len(new)) * 0.8)
    return n >= 12 and old[:n] == new[:n]


def _page(browser, url: str):
    code = url.rstrip('/').rsplit('/', 1)[-1].split('?')[0]
    for page in browser.contexts[0].pages:
        if code and code in page.url:
            return page
    page = browser.contexts[0].new_page()
    page.goto(url, wait_until='domcontentloaded')
    return page


def _click_any(page, texts: list, timeout: int = 4000) -> str:
    for text in texts:
        button = page.locator(f'button:has-text("{text}")').first
        try:
            button.wait_for(state='visible', timeout=timeout)
            button.click()
            return text
        except Exception:
            continue
    return ''


if __name__ == '__main__':
    main()
