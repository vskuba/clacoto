"""A stable element selector — one algorithm for three consumers.

Search: stable element selector one algorithm for three consumers, build a durable css selector, reliable element locator
Documentation: browser_probe

Three different places compute a selector for a scenario step: the page snapshot for an LLM
(`browser_snapshot`), action recording behind a human (`browser_record`), and the live
window inspector (`browser_inspect`). Show a person one selector, write another
into the scenario, and offer the model a third — that is the sure way to make fixing a scenario
blind: a step written one way fails, and eyes look at what was
computed another way.

That is why the algorithm here is one, as a JavaScript string, and it runs **inside the
page**. It cannot be moved to Python: checking "how many elements matched this
selector" is `document.querySelectorAll`, and each candidate would cost a
separate trip into the browser.

The order of preference — from the longest-lived to the most fragile: `id`,
`data-testid`, `name`, `aria-label`, `placeholder`, other `data-*`, a class without
digits and without state classes, and only at the end — the tag. A selector with an index
(`div:nth-child(3)`) is never issued: it breaks from any insertion above in
the tree, and a scenario on it silently starts clicking the wrong thing — which is worse than an honest
failure.
"""

# A selector of one element: a function `(el) => 'css'`. An empty string — not a single candidate
# matched exactly one element of the page was found.
#
# As a string, not a file alongside: it is inserted inside other scripts by substitution
# (`browser_record`, `browser_inspect` build their listeners from it), and a separate
# file would have to be read from disk at the moment the page is already waiting for the script.
BROWSER_SELECTOR_ONE_JS = """
(el) => {
  const esc = (v) => (window.CSS && CSS.escape) ? CSS.escape(v) : String(v).replace(/(["\\\\])/g, '\\\\$1');
  const quote = (v) => '"' + String(v).replace(/(["\\\\])/g, '\\\\$1') + '"';
  const unique = (css) => { try { return document.querySelectorAll(css).length === 1; } catch (e) { return false; } };

  if (!el || !el.tagName) return '';
  const tag = el.tagName.toLowerCase();
  const attr = (n) => (el.getAttribute(n) || '').trim();
  const candidates = [];

  if (/^[A-Za-z][\\w-]*$/.test(attr('id'))) candidates.push('#' + esc(attr('id')));
  const DATA_KNOWN = ['data-testid', 'data-test', 'data-qa'];
  for (const name of DATA_KNOWN) {
    if (attr(name)) candidates.push('[' + name + '=' + quote(attr(name)) + ']');
  }
  if (attr('name')) candidates.push(tag + '[name=' + quote(attr('name')) + ']');
  if (attr('aria-label')) candidates.push(tag + '[aria-label=' + quote(attr('aria-label')) + ']');
  if (attr('placeholder')) candidates.push(tag + '[placeholder=' + quote(attr('placeholder')) + ']');
  if (tag === 'input' && attr('type')) candidates.push('input[type=' + quote(attr('type')) + ']');

  // Other `data-*` — before classes: the markup marks meaning with them
  // (`data-tab="development"`), and such a mark survives a style edit.
  // Numeric values are skipped: `data-id="53"` is unique exactly until
  // the same data row is on the page.
  for (const a of Array.from(el.attributes || [])) {
    const n = a.name.toLowerCase();
    if (!n.startsWith('data-') || DATA_KNOWN.includes(n)) continue;
    const v = (a.value || '').trim();
    if (!v || v.length > 60 || /^\\d+$/.test(v)) continue;
    candidates.push(tag + '[' + n + '=' + quote(v) + ']');
  }

  // State classes are dropped: `button.page-tab.active` will stop matching
  // as soon as the tab is switched — while the element stays the very same.
  const STATE = ['active', 'selected', 'current', 'open', 'show', 'hidden', 'disabled', 'checked', 'error'];
  const classes = attr('class').split(/\\s+/)
    .filter((c) => c && !/\\d/.test(c) && !STATE.includes(c.toLowerCase()))
    .slice(0, 3);
  if (classes.length) candidates.push(tag + '.' + classes.map(esc).join('.'));
  candidates.push(tag);

  for (const css of candidates) { if (unique(css)) return css; }
  return '';
}
"""

# The same algorithm in a batch: `(elements) => ['css', …]`. The page snapshot needs it —
# a hundred separate `evaluate`s per element would cost a hundred trips to the browser
# instead of one.
BROWSER_SELECTOR_ALL_JS = (
    '(elements) => { const one = ' + BROWSER_SELECTOR_ONE_JS +
    '; return elements.map((el) => one(el)); }'
)
