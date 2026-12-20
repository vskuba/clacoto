"""Stable-selector tests — offline: the algorithm lives in JavaScript, that is what we run.

The string `BROWSER_SELECTOR_ONE_JS` computes the selector inside a page, and retelling it
in Python means checking your own retelling. So the test assembles a stand-in DOM in
Node (the system has one), feeds it **the verbatim algorithm text from the module** and
checks the output. The stand-in `querySelectorAll` understands only the syntax the
algorithm itself can issue: `#id`, `tag[attr="value"]`, `tag.class`,
`tag`.
"""
import json
import shutil
import subprocess

import pytest
from clacoto_tools.browser.browser_selector import BROWSER_SELECTOR_ALL_JS, BROWSER_SELECTOR_ONE_JS

NODE = shutil.which('node')


def E(tag, attrs=None, kids=()):
    """A node of the stand-in DOM."""
    node = {'t': tag, 'a': dict(attrs or {})}
    if kids:
        node['c'] = list(kids)
    return node


def W(node):
    """Marks the element a selector is being sought for."""
    node['want'] = True
    return node


# Each case has its own tree: uniqueness is counted over the whole document,
# so the cases must not see neighbors' elements.
CASES = {
    'id_beats_the_familiar_ones': {
        'tree': W(E('DIV', {'id': 'save-btn', 'data-testid': 'order', 'name': 'save',
                            'class': 'btn btn-lg'}))},

    'non_unique_id_falls_to_testid': {
        'tree': E('BODY', {}, [W(E('DIV', {'id': 'dup', 'data-testid': 'order-row'})),
                               E('DIV', {'id': 'dup'})])},

    'id_starting_with_a_digit_is_not_a_candidate': {
        'tree': W(E('DIV', {'id': '1bad', 'class': 'card'}))},

    'data_markers_come_before_name': {
        'tree': W(E('DIV', {'data-testid': 'order-row', 'name': 'row', 'class': 'row'}))},

    'data_test': {
        'tree': W(E('SECTION', {'data-test': 'cart'}))},

    'name': {
        'tree': E('FORM', {}, [W(E('INPUT', {'name': 'login', 'type': 'text'})),
                               E('INPUT', {'name': 'pass', 'type': 'password'})])},

    'aria_label': {
        'tree': E('DIV', {}, [W(E('BUTTON', {'aria-label': 'Save report'})), E('SPAN', {})])},

    'placeholder_beats_type': {
        'tree': E('FORM', {}, [W(E('INPUT', {'placeholder': 'Email', 'type': 'text'})),
                               E('INPUT', {'type': 'text'})])},

    'type_when_it_is_the_only_one': {
        'tree': E('FORM', {}, [W(E('INPUT', {'type': 'checkbox'})), E('INPUT', {'type': 'text'})])},

    'other_data_beats_classes': {
        'tree': W(E('DIV', {'data-tab': 'development', 'class': 'card tab2 active'}))},

    'numeric_data_value_is_skipped': {
        'tree': W(E('DIV', {'data-id': '53', 'class': 'card'}))},

    'long_data_value_is_skipped': {
        'tree': W(E('DIV', {'data-note': 'n' * 61, 'class': 'note'}))},

    'state_classes_are_dropped': {
        'tree': W(E('BUTTON', {'class': 'page-tab active b1'}))},

    'no_more_than_three_classes': {
        'tree': W(E('DIV', {'class': 'a-x b-y c-z d-w'}))},

    'class_with_a_digit_is_dropped': {
        'tree': W(E('DIV', {'class': 'col-md-4 wide'}))},

    'quote_in_value_is_escaped': {
        'tree': W(E('DIV', {'data-role': 'say "hi"'}))},

    'tag_alone_when_nothing_else': {
        'tree': E('DIV', {}, [E('DIV', {'id': 'intro'}), W(E('P', {}))])},

    'no_selector_when_even_the_tag_matches_many': {
        'tree': E('DIV', {}, [E('SPAN', {}), W(E('SPAN', {}))])},

    'absent_element': {'tree': E('BODY', {})},

    'batch_of_two_elements': {
        'tree': E('BODY', {}, [W(E('BUTTON', {'data-testid': 'go'})), E('INPUT', {'name': 'q'})]),
        'all': True},
}


HARNESS = r"""
class El {
  constructor(tag, attrs, kids) {
    this.tagName = tag.toUpperCase();
    this._attrs = {};
    for (const name of Object.keys(attrs)) this._attrs[name.toLowerCase()] = String(attrs[name]);
    this.childNodes = kids || [];
    this.attributes = Object.keys(this._attrs).map((name) => ({name: name, value: this._attrs[name]}));
  }
  getAttribute(name) {
    const key = String(name).toLowerCase();
    return Object.prototype.hasOwnProperty.call(this._attrs, key) ? this._attrs[key] : null;
  }
}

// Undoes the escaping put in by `quote` and `esc`.
const unesc = (value) => value.replace(/\\(.)/g, '$1');

function parse(selector) {
  const out = {tag: '*', id: null, classes: [], attrs: []};
  let rest = selector;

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
    return null;  // syntax the algorithm must never hand out
  }
  return out;
}

function matches(el, parsed) {
  if (parsed.tag !== '*' && el.tagName.toLowerCase() !== parsed.tag) return false;
  if (parsed.id !== null && el.getAttribute('id') !== parsed.id) return false;
  const classes = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  for (const cls of parsed.classes) { if (!classes.includes(cls)) return false; }
  for (const [name, value] of parsed.attrs) {
    if ((el.getAttribute(name) || '') !== value) return false;
  }
  return true;
}

function collect(el, out) {
  for (const kid of el.childNodes) {
    out.push(kid);
    collect(kid, out);
  }
  return out;
}

let ROOT = null;
let WANTS = null;

function build(spec) {
  const el = new El(spec.t, spec.a, (spec.c || []).map((kid) => build(kid)));
  if (spec.want) WANTS.push(el);
  return el;
}

global.document = {
  querySelectorAll: (selector) => {
    const parsed = parse(selector);
    if (!parsed) throw new Error('bad selector: ' + selector);
    return collect(ROOT, [ROOT]).filter((el) => matches(el, parsed));
  },
};
global.window = {};

const solve = require(process.argv[2]);
const cases = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));

const out = {};
for (const name of Object.keys(cases)) {
  WANTS = [];
  ROOT = build(cases[name].tree);
  out[name] = solve(cases[name].all ? WANTS : WANTS[0]);
}
console.log(JSON.stringify(out, null, 1));
"""


def test_scripts_are_valid_javascript(tmp_path):
    for name, script in {'one': BROWSER_SELECTOR_ONE_JS, 'all': BROWSER_SELECTOR_ALL_JS}.items():
        script_file = tmp_path / f'{name}.js'
        script_file.write_text('module.exports = ' + script + ';\n', encoding='utf-8')

        proc = subprocess.run([_node(), '--check', str(script_file)], capture_output=True,
                              text=True, timeout=30)

        assert proc.returncode == 0, f'{name}: {proc.stderr}'


def test_id_is_the_first_choice(tmp_path):
    assert _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)['id_beats_the_familiar_ones'] == '#save-btn'


def test_id_that_matches_more_than_one_element_is_not_a_selector(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['non_unique_id_falls_to_testid'] == '[data-testid="order-row"]'
    assert out['id_starting_with_a_digit_is_not_a_candidate'] == 'div.card'


def test_data_markers_come_before_name_and_classes(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['data_markers_come_before_name'] == '[data-testid="order-row"]'
    assert out['data_test'] == '[data-test="cart"]'
    assert out['other_data_beats_classes'] == 'div[data-tab="development"]'


def test_name_and_aria_label(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['name'] == 'input[name="login"]'
    assert out['aria_label'] == 'button[aria-label="Save report"]'


def test_placeholder_beats_type_and_type_is_used_when_alone(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['placeholder_beats_type'] == 'input[placeholder="Email"]'
    assert out['type_when_it_is_the_only_one'] == 'input[type="checkbox"]'


def test_data_value_that_is_a_number_or_too_long_is_skipped(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['numeric_data_value_is_skipped'] == 'div.card'
    assert out['long_data_value_is_skipped'] == 'div.note'


def test_state_classes_and_classes_with_digits_are_dropped(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['state_classes_are_dropped'] == 'button.page-tab'
    assert out['class_with_a_digit_is_dropped'] == 'div.wide'


def test_no_more_than_three_classes(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['no_more_than_three_classes'] == 'div.a-x.b-y.c-z'


def test_quote_inside_a_value_survives_the_selector(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['quote_in_value_is_escaped'] == 'div[data-role="say \\"hi\\""]'


def test_falls_back_to_tag_then_admits_defeat(tmp_path):
    out = _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS)

    assert out['tag_alone_when_nothing_else'] == 'p'
    assert out['no_selector_when_even_the_tag_matches_many'] == ''
    assert out['absent_element'] == ''


def test_no_generated_selector_uses_a_position(tmp_path):
    # An index by position breaks from any insertion above in the tree: the scenario silently
    # starts clicking the wrong thing, and that is worse than an honest failure.
    for name, selector in _selectors(tmp_path, CASES, BROWSER_SELECTOR_ONE_JS).items():
        assert 'nth-child' not in selector, name


def test_all_js_is_the_same_algorithm_applied_to_a_list(tmp_path):
    cases = {
        'batch_of_two_elements': CASES['batch_of_two_elements'],
        'two_of_a_kind': {'all': True, 'tree': E('BODY', {}, [W(E('BUTTON', {'data-testid': 'go'})),
                                                              W(E('SPAN', {'id': 'hint'}))])},
    }

    out = _selectors(tmp_path, cases, BROWSER_SELECTOR_ALL_JS)

    # The batch is the same algorithm applied by list: an element from a batch
    # gets the same selector as alone.
    assert out['batch_of_two_elements'] == ['[data-testid="go"]']
    assert out['two_of_a_kind'] == ['[data-testid="go"]', '#hint']


def test_all_js_wraps_the_single_element_one(tmp_path):
    assert BROWSER_SELECTOR_ONE_JS in BROWSER_SELECTOR_ALL_JS
    assert 'elements.map' in BROWSER_SELECTOR_ALL_JS


def _node():
    node = shutil.which('node')
    if not node:
        pytest.skip('node is needed to check the selector computation')
    return node


def _selectors(tmp_path, cases, script):
    """Run `script` — the verbatim algorithm text — over the stand-in DOM for all cases."""
    spec = tmp_path / 'cases.json'
    spec.write_text(json.dumps(cases, ensure_ascii=False), encoding='utf-8')
    module = tmp_path / 'selector.js'
    module.write_text('module.exports = ' + script + ';\n', encoding='utf-8')
    harness = tmp_path / 'harness.js'
    harness.write_text(HARNESS, encoding='utf-8')

    proc = subprocess.run([_node(), str(harness), str(module), str(spec)],
                          capture_output=True, text=True, timeout=30)

    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)
