"""Tests for the live-window inspector — offline: no Chromium is started, the script runs in Node.

The inspector lives on two banks. The Python bank — the queue of what was picked, the order
of installing onto a session, and the subscription to popups; it is checked on stand-in
pages. The JavaScript bank — parsing a clicked element into selectors; retelling
it in Python is pointless, one would be checking the retelling, so a stand-in DOM is built
in Node (it is on the system), and the script is taken **verbatim from the module**: this checks both the parsing
itself and the placeholder substitution, and that the script calls exactly the binding
Python declared.
"""
import asyncio
import json
import shutil
import subprocess

import pytest

import clacoto_tools.browser.browser_inspect as insp

NODE = shutil.which('node')


# ————— the queue of what was picked —————

def test_inspect_queue_lives_in_the_session_and_holds_a_handful():
    """One queue per session: the live window reads from it instead of starting its own."""
    entry = _entry()

    queue = insp.browser_inspect_queue(entry)

    assert entry['inspect_queue'] is queue
    assert insp.browser_inspect_queue(entry) is queue
    assert queue.maxsize == 8


def test_inspect_pick_puts_one_plain_message():
    entry = _entry()

    insp._pick_put(entry, {'selector': '[data-testid="checkout"]',
                           'selectors': [{'label': 'stable',
                                          'value': '[data-testid="checkout"]', 'count': 1}],
                           'html': '<button data-testid="checkout">Checkout</button>',
                           'tag': 'BUTTON'})

    assert insp.browser_inspect_queue(entry).get_nowait() == {
        'type': 'inspect',
        'selector': '[data-testid="checkout"]',
        'selectors': [{'label': 'stable', 'value': '[data-testid="checkout"]', 'count': 1}],
        'html': '<button data-testid="checkout">Checkout</button>',
        'tag': 'BUTTON'}


def test_inspect_pick_cuts_every_field_to_its_limit():
    """A popup in the window corner, not an editor: a sheet of markup would crowd the pick out entirely."""
    entry = _entry()

    insp._pick_put(entry, {'selector': 'x' * 900, 'html': '<i>' + 'y' * 5000,
                           'tag': 't' * 90, 'selectors': 'not a list'})

    message = insp.browser_inspect_queue(entry).get_nowait()

    assert len(message['selector']) == insp.BROWSER_INSPECT_SELECTOR_LIMIT
    assert len(message['html']) == insp.BROWSER_INSPECT_HTML_LIMIT
    assert len(message['tag']) == 50
    assert message['selectors'] == []


def test_inspect_pick_survives_a_payload_that_is_not_a_dict():
    """The binding comes from the page: anything at all can be there instead of an object."""
    entry = _entry()

    insp._pick_put(entry, 'junk')

    assert insp.browser_inspect_queue(entry).get_nowait() == {
        'type': 'inspect', 'selector': '', 'selectors': [], 'html': '', 'tag': ''}


def test_inspect_pick_drops_the_oldest_when_the_queue_is_full():
    """People look at the last poked element; held-back frames would only lag behind the cursor."""
    entry = _entry()

    for at in range(10):
        insp._pick_put(entry, {'tag': str(at)})

    left = [insp.browser_inspect_queue(entry).get_nowait()['tag'] for _ in range(8)]

    assert left == ['2', '3', '4', '5', '6', '7', '8', '9']


# ————— selector variants —————

def test_inspect_variants_come_out_in_one_shape():
    variants = insp._variants([{'label': 'stable', 'value': '#buy', 'count': 1},
                               {'label': 'by text', 'value': 'button:has-text("Buy")'}])

    assert variants == [{'label': 'stable', 'value': '#buy', 'count': 1},
                        {'label': 'by text', 'value': 'button:has-text("Buy")', 'count': -1}]


def test_inspect_variants_trim_and_cut_the_fields():
    variants = insp._variants([{'label': 'x' * 60, 'value': '  ' + 'v' * 600 + '  '}])

    assert len(variants[0]['label']) == 40
    assert len(variants[0]['value']) == insp.BROWSER_INSPECT_SELECTOR_LIMIT


def test_inspect_variants_skip_rows_without_a_selector():
    """An empty selector is not a variant: nothing to show, nothing to put into a scenario."""
    assert insp._variants(['string', 7, {'label': 'empty', 'value': '   '},
                           {'value': None}, {'value': '  #ok  '}]) == [
        {'label': '', 'value': '#ok', 'count': -1}]


def test_inspect_variants_offer_no_more_than_the_declared_maximum():
    raw = [{'value': f'.c{at}'} for at in range(12)]

    assert len(insp._variants(raw)) == insp.BROWSER_INSPECT_SELECTOR_VARIANTS


def test_inspect_variants_count_is_a_number_even_when_the_page_sent_a_string():
    """A string in the "how many matched" field would read as ambiguity where there is one."""
    assert insp._variants([{'value': '#a', 'count': '4'}])[0]['count'] == 4


def test_inspect_variants_mark_what_the_browser_cannot_parse():
    for count in ('-1', '-x', None, 1.5, 'many'):
        assert insp._variants([{'value': '#a', 'count': count}])[0]['count'] == -1


def test_inspect_variants_of_nothing_is_an_empty_list():
    assert insp._variants(None) == [] and insp._variants({'a': 1}) == []


def test_inspect_variants_keep_a_selector_that_matched_nothing():
    assert insp._variants([{'label': 'in parent', 'value': 'li a:first-child',
                            'count': 0}])[0]['count'] == 0


# ————— turning the mode on for a session —————

def test_inspect_set_switches_every_page_of_the_session():
    """The site opens child windows, and a person is already looking at them: one page is not a mode."""
    first, second = _Page(), _Page()
    entry = _entry(first, second)

    asyncio.run(insp.browser_inspect_set(entry, True))

    assert _switch_calls(first) == [True] and _switch_calls(second) == [True]
    assert entry['inspect'] is True


def test_inspect_set_arms_the_script_once_and_the_mode_every_time():
    """The binding and the init script — once per session: Playwright cannot remove an init script."""
    page = _Page()
    entry = _entry(page)

    asyncio.run(insp.browser_inspect_set(entry, True))
    asyncio.run(insp.browser_inspect_set(entry, False))

    assert entry['context'].exposed == [insp.BROWSER_INSPECT_BINDING]
    assert entry['context'].scripts == [insp.BROWSER_INSPECT_JS]
    assert _switch_calls(page) == [True, False]
    assert entry['inspect_installed'] is True


def test_inspect_set_gives_the_script_to_pages_that_are_already_open():
    """The init script only catches up with the following navigations: without this the mode would start from the second visit."""
    page = _Page()
    entry = _entry(page)

    asyncio.run(insp.browser_inspect_set(entry, True))

    assert insp.BROWSER_INSPECT_JS in [script for script, _ in page.calls]


def test_inspect_set_survives_a_page_that_died_on_the_way():
    """A window could close between listing pages and evaluate: that must not turn the mode off."""
    alive, dead = _Page(), _Page(broken=True)
    entry = _entry(alive, dead)

    asyncio.run(insp.browser_inspect_set(entry, True))

    assert entry['inspect'] is True and _switch_calls(alive) == [True]


def test_inspect_new_window_gets_the_mode_when_it_is_on():
    """The flag lives in Python: a foreign window does not inherit the parent's `sessionStorage`."""
    entry = _entry(_Page())

    async def scenario():
        await insp.browser_inspect_set(entry, True)
        popup = _Page()
        entry['context'].handlers['page'][0](popup)
        for _ in range(6):
            await asyncio.sleep(0)

        return popup

    popup = asyncio.run(scenario())

    assert insp.BROWSER_INSPECT_JS in [script for script, _ in popup.calls]
    assert _switch_calls(popup) == [True]
    assert popup.waited == ['domcontentloaded']


def test_inspect_new_window_is_left_alone_when_the_mode_is_off():
    entry = _entry(_Page())

    async def scenario():
        await insp.browser_inspect_set(entry, False)
        popup = _Page()
        entry['context'].handlers['page'][0](popup)
        for _ in range(6):
            await asyncio.sleep(0)

        return popup

    popup = asyncio.run(scenario())

    assert popup.calls == []


def test_inspect_closed_page_is_not_fed_the_script():
    """`_page_evaluate` checks `is_closed`: evaluate on a dead page is an error in the journal."""
    page = _Page(closed=True)

    asyncio.run(insp._page_evaluate(page, insp.BROWSER_INSPECT_JS))

    assert page.calls == []


# ————— script: assembly —————

def test_inspect_script_has_no_placeholders_left():
    assert '__SELECTOR_ONE__' not in insp.BROWSER_INSPECT_JS
    assert '__LIMIT__' not in insp.BROWSER_INSPECT_JS
    assert '__HTML_LIMIT__' not in insp.BROWSER_INSPECT_JS
    assert f'out.slice(0, {insp.BROWSER_INSPECT_SELECTOR_VARIANTS})' in insp.BROWSER_INSPECT_JS
    assert f'slice(0, {insp.BROWSER_INSPECT_HTML_LIMIT})' in insp.BROWSER_INSPECT_JS


def test_inspect_script_calls_the_binding_python_declares():
    """Rename one side — a click will silently stop reaching Python."""
    assert insp.BROWSER_INSPECT_BINDING in insp.BROWSER_INSPECT_JS


def test_inspect_script_is_valid_javascript(tmp_path):
    script = tmp_path / 'inspect.js'
    script.write_text(insp.BROWSER_INSPECT_JS, encoding='utf-8')

    proc = subprocess.run([_node(), '--check', str(script)], capture_output=True,
                          text=True, timeout=30)

    assert proc.returncode == 0, proc.stderr


# ————— script: parsing a clicked element —————

# The stand-in DOM understands exactly the syntax the inspector itself emits:
# `#id`, `tag[attr="value"]`, `tag.class`, `tag`, and chains through a space and `>`.
# Playwright pseudoclasses (`:has-text`, `>> nth=-1`) throw — exactly like a real
# browser: that is precisely how a person should see them as -1.
HARNESS = r"""
const fs = require('fs');

class El {
  constructor(spec, parent) {
    this.tagName = String(spec.t).toUpperCase();
    this._attrs = {};
    for (const name of Object.keys(spec.a || {})) this._attrs[name] = String(spec.a[name]);
    this.parentElement = parent || null;
    this.childNodes = (spec.c || []).map((kid) => new El(kid, this));
    this.id = this._attrs.id || '';
    this.attributes = Object.keys(this._attrs).map((name) => ({name: name, value: this._attrs[name]}));
    this.style = {cssText: '', display: '', left: '', top: '', width: '', height: ''};
    this._text = spec.text || '';
    if (spec.want) WANTS.push(this);
  }
  get children() { return this.childNodes; }
  get textContent() {
    return (this._text + ' ' + this.childNodes.map((kid) => kid.textContent).join(' ')).trim();
  }
  get outerHTML() {
    const attrs = Object.keys(this._attrs).map((name) => name + '="' + this._attrs[name] + '"').join(' ');
    const tag = this.tagName.toLowerCase();

    return '<' + tag + (attrs ? ' ' + attrs : '') + '>' + this.textContent + '</' + tag + '>';
  }
  getAttribute(name) {
    const key = String(name).toLowerCase();

    return Object.prototype.hasOwnProperty.call(this._attrs, key) ? this._attrs[key] : null;
  }
  getBoundingClientRect() { return {left: 10, top: 20, width: 120, height: 40}; }
  appendChild(node) { node.parentElement = this; this.childNodes.push(node); return node; }
  remove() { this.style.display = 'none'; }
}

const unesc = (value) => value.replace(/\\(.)/g, '$1');

function parseSimple(token) {
  const out = {tag: '*', id: null, classes: [], attrs: []};
  let rest = token;
  const tag = /^[a-zA-Z][\w-]*/.exec(rest);
  if (tag) { out.tag = tag[0].toLowerCase(); rest = rest.slice(tag[0].length); }
  while (rest.length) {
    const id = /^#([\w-]+)/.exec(rest);
    if (id) { out.id = unesc(id[1]); rest = rest.slice(id[0].length); continue; }
    const cls = /^\.([\w-]+)/.exec(rest);
    if (cls) { out.classes.push(unesc(cls[1])); rest = rest.slice(cls[0].length); continue; }
    const attr = /^\[([\w-]+)=(?:"((?:[^"\\]|\\.)*)"|([\w-]+))\]/.exec(rest);
    if (attr) {
      out.attrs.push([attr[1].toLowerCase(), unesc(attr[2] === undefined ? attr[3] : attr[2])]);
      rest = rest.slice(attr[0].length);
      continue;
    }
    throw new Error('cannot parse: ' + rest);
  }

  return out;
}

function matchesSimple(el, simple) {
  if (simple.tag !== '*' && el.tagName.toLowerCase() !== simple.tag) return false;
  if (simple.id !== null && el.getAttribute('id') !== simple.id) return false;
  const classes = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  for (const cls of simple.classes) { if (!classes.includes(cls)) return false; }
  for (const pair of simple.attrs) {
    if ((el.getAttribute(pair[0]) || '') !== pair[1]) return false;
  }

  return true;
}

function collect(el, out) {
  for (const kid of el.childNodes) { out.push(kid); collect(kid, out); }

  return out;
}

let ROOT = null;
let WANTS = [];
const LISTENERS = {};
const PICKS = [];

function queryAll(selector) {
  const chain = [];
  let direct = false;
  for (const token of String(selector).trim().split(/\s+/)) {
    if (token === '>') { direct = true; continue; }
    chain.push({simple: parseSimple(token), direct: direct});
    direct = false;
  }
  const last = chain[chain.length - 1];

  return collect(ROOT, [ROOT]).filter((el) => {
    if (!matchesSimple(el, last.simple)) return false;
    let node = el.parentElement;
    for (let at = chain.length - 2; at >= 0; at--) {
      if (chain[at + 1].direct) {
        if (!node || !matchesSimple(node, chain[at].simple)) return false;
        node = node.parentElement;
        continue;
      }
      let found = null;
      while (node) {
        if (matchesSimple(node, chain[at].simple)) { found = node; break; }
        node = node.parentElement;
      }
      if (!found) return false;
      node = found.parentElement;
    }

    return true;
  });
}

global.document = {
  get documentElement() { return ROOT; },
  get body() { return ROOT; },
  createElement: (tag) => new El({t: tag}, null),
  addEventListener: (type, handler) => { LISTENERS[type] = handler; LOG.push(type); },
  removeEventListener: (type) => { delete LISTENERS[type]; LOG.push('-' + type); },
  querySelectorAll: (selector) => queryAll(selector),
  getElementsByTagName: (tag) => collect(ROOT, [ROOT])
    .filter((el) => el.tagName === String(tag).toUpperCase()),
};
global.window = {};
global.sessionStorage = {
  store: {},
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.store, key) ? this.store[key] : null; },
  setItem(key, value) { this.store[key] = String(value); },
  removeItem(key) { delete this.store[key]; },
};
const LOG = [];

const code = fs.readFileSync(process.argv[2], 'utf8');
const cases = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const out = {};
for (const name of Object.keys(cases)) {
  WANTS = [];
  PICKS.length = 0;
  LOG.length = 0;
  for (const key of Object.keys(LISTENERS)) delete LISTENERS[key];
  for (const key of Object.keys(global.sessionStorage.store)) delete global.sessionStorage.store[key];
  ROOT = new El(cases[name].tree, null);
  global.document.__browserInspectOn = false;
  global.window = {};
  global.window.__browserInspectPick = (payload) => PICKS.push(payload);

  // The script is installed the same way as `add_init_script`: verbatim and into the global scope.
  (0, eval)(code);
  if (cases[name].again) (0, eval)(code);

  const got = {api: typeof global.window.__browserInspect === 'object'};
  global.window.__browserInspect.on();
  for (const at of (cases[name].click || [0])) {
    LISTENERS.click({target: WANTS[at], preventDefault() {}, stopPropagation() {}});
  }
  if (cases[name].off) global.window.__browserInspect.off();
  if (cases[name].after_off) {
    if (LISTENERS.click) LISTENERS.click({target: WANTS[0], preventDefault() {}, stopPropagation() {}});
  }
  got.pick = PICKS[0] || null;
  got.count = PICKS.length;
  got.log = LOG.slice();
  out[name] = got;
}
console.log(JSON.stringify(out));
"""


def test_inspect_click_reports_the_stable_selector(tmp_path):
    """This is exactly what it was all for: a person should see what to call the element by in a scenario."""
    got = _clicks(tmp_path, {'testid': {'tree': _button(**{'data-testid': 'checkout'})}})[
        'testid']['pick']

    assert got['selector'] == '[data-testid="checkout"]'
    assert got['tag'] == 'button'
    assert got['selectors'][0] == {'label': 'stable', 'value': '[data-testid="checkout"]',
                                   'count': 1}


def test_inspect_click_adds_a_variant_by_text(tmp_path):
    """Text survives a markup edit better than a path — but such a selector is too hard a nut for the browser."""
    got = _clicks(tmp_path, {'text': {'tree': _button()}})['text']['pick']

    assert [row for row in got['selectors'] if row['label'] == 'by text'] == [
        {'label': 'by text', 'value': 'button:has-text("Checkout")', 'count': 1}]


def test_inspect_click_counts_a_selector_the_browser_cannot_parse_as_unknown(tmp_path):
    got = _clicks(tmp_path, {'edge': {'tree': {'t': 'ul', 'c': [
        _button('Checkout'), _button('Cancel', want=True)]}}})['edge']['pick']

    edges = {row['value']: row['count'] for row in got['selectors'] if ':first-child' in row['value']}

    assert edges and set(edges.values()) == {-1}


def test_inspect_click_offers_no_duplicate_selectors(tmp_path):
    """Variants differing by nothing are not a choice: showing them means confusing a person."""
    got = _clicks(tmp_path, {'list': {'tree': {'t': 'ul', 'c': [
        _button('Checkout', **{'data-testid': 'checkout'}),
        _button('Cancel', want=True, **{'data-testid': 'cancel'})]}}})['list']['pick']

    values = [row['value'] for row in got['selectors']]

    assert len(values) == len(set(values))
    assert 0 < len(values) <= insp.BROWSER_INSPECT_SELECTOR_VARIANTS


def test_inspect_click_carries_the_markup_but_only_its_beginning(tmp_path):
    got = _clicks(tmp_path, {'long': {'tree': _button(text='x' * 6000)}})['long']['pick']

    assert got['html'].startswith('<button')
    assert len(got['html']) <= insp.BROWSER_INSPECT_HTML_LIMIT


def test_inspect_click_stops_reporting_after_the_mode_is_off(tmp_path):
    """A turned-off inspector does not intercept clicks: `preventDefault` would have stolen the navigation."""
    got = _clicks(tmp_path, {'off': {'tree': _button(**{'data-testid': 'checkout'}),
                                     'off': True, 'after_off': True}})['off']

    assert got['count'] == 1 and got['log'] == ['mousemove', 'click', '-mousemove', '-click']


def test_inspect_script_installs_itself_once_per_document(tmp_path):
    """The flag is on the document: a repeated `evaluate` of the same script must not hang on a second set of listeners."""
    got = _clicks(tmp_path, {'again': {'tree': _button(), 'again': True}})['again']

    assert got['api'] is True and got['log'] == ['mousemove', 'click']


def _node():
    if not NODE:
        pytest.skip('node is needed to check the inspector script')

    return NODE


@pytest.fixture(autouse=True)
def _pages_from_the_entry(monkeypatch):
    """We take session pages from a stand-in entry: no live Chromium pool needed."""
    monkeypatch.setattr(insp, 'browser_pool_pages', lambda entry: entry['pages'])


class _Context:
    """A stand-in Playwright context: remembers the binding, the init script, and subscriptions."""

    def __init__(self):
        self.exposed = []
        self.scripts = []
        self.handlers = {}

    async def expose_binding(self, name, callback):
        self.exposed.append(name)

    async def add_init_script(self, script):
        self.scripts.append(script)

    def on(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)


class _Page:
    """A stand-in page: writes down what was installed on it, and can know it is closed."""

    def __init__(self, closed=False, broken=False):
        self.closed = closed
        self.broken = broken
        self.calls = []
        self.waited = []

    def is_closed(self):
        return self.closed

    async def evaluate(self, script, arg=None):
        self.calls.append((script, arg))
        if self.broken:
            raise RuntimeError('page is closed')

    async def wait_for_load_state(self, state):
        self.waited.append(state)


def _entry(*pages) -> dict:
    return {'session_id': 's1', 'context': _Context(), 'pages': list(pages)}


def _switch_calls(page: _Page) -> list:
    """Mode toggles only: installing the script is an evaluate without an argument."""
    return [arg for script, arg in page.calls if script != insp.BROWSER_INSPECT_JS]


def _clicks(tmp_path, cases: dict) -> dict:
    """Run the inspector script verbatim on a stand-in DOM and return the click parses."""
    script = tmp_path / 'inspect.js'
    script.write_text(insp.BROWSER_INSPECT_JS, encoding='utf-8')
    spec = tmp_path / 'cases.json'
    spec.write_text(json.dumps(cases, ensure_ascii=False), encoding='utf-8')
    harness = tmp_path / 'harness.js'
    harness.write_text(HARNESS, encoding='utf-8')

    proc = subprocess.run([_node(), str(harness), str(script), str(spec)],
                          capture_output=True, text=True, timeout=30)

    assert proc.returncode == 0, proc.stderr

    return json.loads(proc.stdout)


def _button(text='Checkout', want=True, **attrs) -> dict:
    return {'t': 'button', 'a': {'class': 'btn', **attrs}, 'text': text, 'want': want}
