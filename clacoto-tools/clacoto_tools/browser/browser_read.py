"""Readable page text: what a person sees — in the form an LLM will understand.

Search: readable page text for an llm, what a person sees in clean form, page text an llm understands
Documentation: browser_page

Three ways to hand a page to the model, and two of them are bad. **HTML** is hundreds
of kilobytes of markup of which a dozen and a half lines matter; it does not fit into a request,
and if it fits — half of the model's attention goes to classes and `<div>`s. **The accessibility
tree snapshot** (`browser_snapshot`) answers a different question: it has roles, labels and
selectors, i.e. "what can be clicked here", not "what is written here" — by it you cannot
read a letter, an announcement, or an article.

Hence the third: **visible text with structure kept.** Headings stay headings
(`##`), list items — items (`- `), form fields show their value. The invisible is thrown
out: `display: none`, `aria-hidden`, scripts and styles. This is
cheaper than HTML by tens of times and the model reads it without explanations — the same thing it sees in
an ordinary message.

⚠ **The hidden is thrown out on purpose, and it is no trifle.** A page keeps in its markup
templates of future messages, modal-window blanks, and menus that are not on screen.
Let them into the text, and the model would answer to what a person never saw.
"""

from clacoto_tools.logging_.logging_ import logger_info

# How many text characters we hand out. Twenty thousand is ~5 thousand tokens: that is
# what a page costs in a model request, and more does not fit into a reasonable request. The cut
# goes top to bottom, and the text stays meaningful: the page's beginning is almost always
# more important than its footer.
BROWSER_READ_TEXT_LIMIT = 20000

# How many links we hand out. Links are needed so the model can say "go here"; a footer
# can hold hundreds of them, and their value falls off after the first dozen.
BROWSER_READ_LINK_LIMIT = 200

BROWSER_READ_LINK_TEXT_LIMIT = 120

# The parse runs **inside the page**, not over its HTML in Python: only the browser
# knows an element's visibility (`getComputedStyle`), and the markup has it in no form.
# A manual walk, not `innerText`, for the sake of structure: `innerText` hands out a flat
# sheet in which a heading is indistinguishable from a paragraph, and a form field from a label.
BROWSER_READ_JS = """
([selector, limit, wantLinks, linkLimit, linkTextLimit]) => {
  const root = document.querySelector(selector) || document.body;
  if (!root) return {text: '', links: [], truncated: false};

  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'IFRAME', 'CANVAS',
                        'SVG', 'VIDEO', 'AUDIO', 'OBJECT', 'EMBED', 'MAP']);
  const HEAD = {H1: '# ', H2: '## ', H3: '### ', H4: '#### ', H5: '##### ', H6: '###### '};
  const BLOCK = new Set(['ADDRESS', 'ARTICLE', 'ASIDE', 'BLOCKQUOTE', 'DD', 'DETAILS',
                         'DIV', 'DL', 'DT', 'FIELDSET', 'FIGCAPTION', 'FIGURE', 'FOOTER',
                         'FORM', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'HEADER', 'LI',
                         'MAIN', 'NAV', 'OL', 'P', 'PRE', 'SECTION', 'SUMMARY', 'TABLE',
                         'TD', 'TH', 'TR', 'UL', 'LABEL', 'BUTTON', 'OPTION']);

  const parts = [];
  let chars = 0;
  let truncated = false;

  const push = (text) => {
    if (!text) return;
    if (chars >= limit) { truncated = true; return; }
    parts.push(text);
    chars += text.length;
  };
  const newline = () => {
    if (parts.length && parts[parts.length - 1] !== '\\n') parts.push('\\n');
  };

  const invisible = (el) => {
    if (el.getAttribute('aria-hidden') === 'true') return true;
    const style = window.getComputedStyle(el);
    return style.display === 'none' || style.visibility === 'hidden';
  };

  // A form field shows its value: without it a profile page looks like
  // a set of labels with no answers, and the answers are exactly what gets asked.
  const fieldText = (el) => {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const label = (el.getAttribute('placeholder') || el.getAttribute('aria-label')
                   || el.getAttribute('name') || type || tag).trim();
    if (type === 'checkbox' || type === 'radio') {
      return '[' + label + ': ' + (el.checked ? 'yes' : 'no') + ']';
    }
    // We do not show a password even here: the page text leaves into a model request and
    // into the journal, and what was typed into a password field must never get there.
    if (type === 'password') return '[' + label + ': ***]';
    const value = el.value == null ? '' : String(el.value).slice(0, 200);
    return '[' + label + (value ? ': ' + value : ': empty') + ']';
  };

  const walk = (node) => {
    if (truncated) return;
    if (node.nodeType === 3) {
      push((node.textContent || '').replace(/\\s+/g, ' '));
      return;
    }
    if (node.nodeType !== 1) return;

    const tag = node.tagName;
    if (SKIP.has(tag) || invisible(node)) return;

    if (tag === 'BR' || tag === 'HR') { newline(); return; }
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
      push(' ' + fieldText(node) + ' ');
      return;
    }
    if (tag === 'IMG') {
      const alt = (node.getAttribute('alt') || '').trim();
      if (alt) push(' ![' + alt + '] ');
      return;
    }

    const block = BLOCK.has(tag);
    if (block) newline();
    if (HEAD[tag]) push(HEAD[tag]);
    if (tag === 'LI') push('- ');

    for (const child of node.childNodes) walk(child);
    if (block) newline();
  };

  walk(root);

  const links = [];
  if (wantLinks) {
    const seen = new Set();
    for (const a of root.querySelectorAll('a[href]')) {
      if (links.length >= linkLimit) break;
      const href = a.href || '';
      if (!href || href.startsWith('javascript:') || seen.has(href)) continue;
      if (invisible(a)) continue;
      seen.add(href);
      const text = (a.innerText || a.textContent || '').replace(/\\s+/g, ' ').trim();
      links.push({text: text.slice(0, linkTextLimit), href: href});
    }
  }

  return {text: parts.join(''), links: links, truncated: truncated};
}
"""


async def browser_read_page(page, selector: str = 'body', links: bool = False,
                            limit: int = BROWSER_READ_TEXT_LIMIT) -> dict:
    """
    The page's visible text (or of its part) with structure kept.

    Search: read the page; read the page contents; reading the page text; read pages
    without markup; what is written on the page; the page's visible text without markup.

    Args:
        page: a Playwright page.
        selector: the reading root. `body` — the whole page; `main`, `.chat` — its part,
            and this is the main way to cut the text meaningfully, not by a character-count
            chop: the model needs the site footer in no volume.
        links: gather links along the way — "where one can go from this page".
        limit: a cap on text characters.

    Returns:
        dict: `title`, `url`, `text`, `chars`, `truncated`, `links`.

    ⚠ **A read failure — empty text, not an exception.** The page may go to
    another one right during the walk (`Execution context was destroyed`), and dropping the whole
    answer because of it is pointless: the reason leaves into `error`, and the caller
    decides whether to retry.
    """
    try:
        result = await page.evaluate(BROWSER_READ_JS,
                                     [selector or 'body', int(limit), bool(links),
                                      BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])
    except Exception as e:
        logger_info(f'[browser] page text did not read: {str(e).splitlines()[0]}')
        return {'title': '', 'url': _url(page), 'text': '', 'chars': 0,
                'truncated': False, 'links': [], 'error': str(e).splitlines()[0][:200]}

    text = browser_read_squeeze(str(result.get('text') or ''))[:limit]

    return {
        'title': await _title(page),
        'url': _url(page),
        'text': text,
        'chars': len(text),
        'truncated': bool(result.get('truncated')) or len(text) >= limit,
        'links': result.get('links') or [],
        'error': '',
    }


def browser_read_squeeze(text: str) -> str:
    """
    Brings the assembled text to a readable look: empty lines, indents, repeats.

    Search: bring assembled text to a readable look, clean empty lines indents repeats, squeeze the page text

    The walk gives much emptiness: every `div` wrapper asks for a newline, and on a
    typical layout there are a dozen of them per paragraph. Separately thrown out are **consecutive
    identical lines** — that is how a menu drawn twice (for a wide
    screen and for a narrow one) looks, and a model seeing it twice honestly
    decides the page has two menus.
    """
    lines = []
    for raw in str(text or '').split('\n'):
        line = ' '.join(raw.split())
        if not line:
            # We do not hoard empty lines: one separates paragraphs, ten add
            # nothing, and they cost the same room in a model request.
            if lines and lines[-1] != '':
                lines.append('')
            continue
        # A lonely bullet marker is left by a list whose text is in a child
        # block: a "- " line below its own content confuses.
        if line == '-':
            continue
        if lines and lines[-1] == line:
            continue
        lines.append(line)

    return '\n'.join(lines).strip()


def _url(page) -> str:
    """The page address. A property, not a request into the browser: a page busy
    with its own JavaScript must not delay the answer."""
    try:
        return page.url
    except Exception:
        return ''


async def _title(page) -> str:
    """The page title. Unlike the address this is a call into the page, so a
    failure here is ordinary: an empty string is fairer than an exception."""
    try:
        return await page.title()
    except Exception:
        return ''
