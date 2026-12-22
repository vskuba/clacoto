"""Readable-page-text tests — offline: the page is substituted, no browser needed.

Both layers get checked. From the Python side — the answer packaging of `browser_read_page`
(the cut, the character counter, the truncation flag, the failure behavior) on a stand-in
page. From the JavaScript side — the DOM walk itself: the stand-in DOM is assembled in
Node, which the system has; the walk itself is taken verbatim from the module, so the
working code gets checked, not its retelling.
"""
import asyncio
import json
import shutil
import subprocess

import pytest

from clacoto_tools.browser.browser_read import (
    BROWSER_READ_JS,
    BROWSER_READ_LINK_LIMIT,
    BROWSER_READ_LINK_TEXT_LIMIT,
    BROWSER_READ_TEXT_LIMIT,
    _url,
    browser_read_page,
    browser_read_squeeze,
)

NODE = shutil.which('node')


def test_read_page_returns_the_declared_shape():
    page = _Page(result={'text': 'First\n\n\nsecond', 'links': [{'text': 'Next', 'href': '/x'}]})

    out = asyncio.run(browser_read_page(page))

    assert out == {'title': 'Page', 'url': 'https://site.test/a', 'text': 'First\n\nsecond',
                   'chars': 13, 'truncated': False,
                   'links': [{'text': 'Next', 'href': '/x'}], 'error': ''}


def test_read_page_args_go_to_the_page_script():
    page = _Page()

    asyncio.run(browser_read_page(page, selector='', links=True, limit=500))

    script, args = page.calls[0]
    assert script is BROWSER_READ_JS
    assert args == ['body', 500, True, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT]


def test_read_page_selector_and_flags_pass_through():
    page = _Page()

    asyncio.run(browser_read_page(page, selector='main', links=False, limit=BROWSER_READ_TEXT_LIMIT))

    assert page.calls[0][1] == ['main', BROWSER_READ_TEXT_LIMIT, False,
                                BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT]


def test_read_page_counts_and_flags_the_cut_text():
    page = _Page(result={'text': 'x' * 50})

    out = asyncio.run(browser_read_page(page, limit=20))

    assert out['text'] == 'x' * 20 and out['chars'] == 20
    assert out['truncated'] is True


def test_read_page_keeps_the_page_truncation_flag():
    page = _Page(result={'text': 'short', 'truncated': True})

    out = asyncio.run(browser_read_page(page, limit=1000))

    assert out['truncated'] is True and out['chars'] == 5


def test_read_page_of_empty_result_is_empty_but_clean():
    page = _Page(result={})

    out = asyncio.run(browser_read_page(page))

    assert out['text'] == '' and out['chars'] == 0 and out['links'] == [] and out['error'] == ''


def test_read_page_failure_comes_back_as_error_not_exception():
    # The page could have gone to another address mid-walk — the answer must stay whole.
    page = _Page(boom='Execution context was destroyed\nsecond line of stack')

    out = asyncio.run(browser_read_page(page))

    assert out['text'] == '' and out['chars'] == 0 and out['truncated'] is False
    assert out['url'] == 'https://site.test/a'
    assert out['error'] == 'Execution context was destroyed'


def test_read_page_error_line_is_cut_to_two_hundred():
    page = _Page(boom='x' * 500)

    out = asyncio.run(browser_read_page(page))

    assert out['error'] == 'x' * 200


def test_read_page_survives_broken_title_and_address():
    page = _UrlOnlyBrokenPage(result={'text': 'text'}, title=None)

    out = asyncio.run(browser_read_page(page))

    assert out['title'] == '' and out['url'] == '' and out['error'] == ''
    assert out['text'] == 'text'


def test_url_helper_is_silent_about_a_closed_page():
    assert _url(_Page(url='https://site.test/b')) == 'https://site.test/b'
    assert _url(_UrlOnlyBrokenPage()) == ''


# ── Python layer: text squeezing ─────────────────────────────────────────────


def test_squeeze_collapses_blank_runs():
    # One empty line stays: it separates paragraphs, ten is excess.
    assert browser_read_squeeze('a\n\n\n\n\nb') == 'a\n\nb'


def test_squeeze_trims_line_whitespace_and_edges():
    assert browser_read_squeeze('   a   b  \n\n   c   ') == 'a b\n\nc'


def test_squeeze_drops_repeated_menu():
    # The same menu drawn for a wide and a narrow screen is not two menus.
    assert browser_read_squeeze('Menu\nItem\nItem\nItem\nFooter') == 'Menu\nItem\nFooter'


def test_squeeze_keeps_repeats_divided_by_a_blank_line():
    assert browser_read_squeeze('Menu\n\nMenu') == 'Menu\n\nMenu'


def test_squeeze_drops_lone_list_marker():
    assert browser_read_squeeze('- \nlist text') == 'list text'
    assert browser_read_squeeze('a\n-\nb') == 'a\nb'


def test_squeeze_of_nothing_is_empty():
    assert browser_read_squeeze('') == ''
    assert browser_read_squeeze('\n\n  \n') == ''
    assert browser_read_squeeze(None) == ''


def test_squeeze_leaves_single_newline_structure():
    assert browser_read_squeeze('# Heading\n\n- one\n- two\n\nFooter') == '# Heading\n\n- one\n- two\n\nFooter'


# ── JavaScript layer: the DOM walk on a stand-in tree ────────────────────────

HARNESS = r"""
const fs = require('fs');

class Text {
  constructor(value) { this.nodeType = 3; this._t = value; }
  get textContent() { return this._t; }
}

class El {
  constructor(tag, attrs, kids, props) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._attrs = attrs || {};
    this.childNodes = kids || [];
    Object.assign(this, props || {});
    if (this.value === undefined) this.value = null;
    if (this.checked === undefined) this.checked = false;
    if (this.style === undefined) this.style = {};
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this._attrs, name) ? this._attrs[name] : null;
  }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(''); }
  get innerText() { return this.textContent; }
  get href() { return this.getAttribute('href') || ''; }
  querySelectorAll(selector) { return findAll(this, selector.replace('[href]', ''), []); }
}

const T = (value) => new Text(value);
const E = (tag, attrs, kids, props) => new El(tag, attrs, kids, props);

function findAll(node, tag, out) {
  for (const kid of node.childNodes) {
    if (kid.nodeType === 1) {
      if (kid.tagName === tag.toUpperCase()) out.push(kid);
      findAll(kid, tag, out);
    }
  }
  return out;
}

const body = E('BODY', {}, [
  E('H1', {}, [T('Quarter   Report')]),
  E('SCRIPT', {}, [T('var secret = 1;')]),
  E('STYLE', {}, [T('body { color: red }')]),
  E('DIV', {}, [T('future message template')], {style: {display: 'none'}}),
  E('DIV', {'aria-hidden': 'true'}, [T('modal window blank')]),
  E('SPAN', {}, [T('collapsed menu')], {style: {visibility: 'hidden'}}),
  E('P', {}, [T('First   paragraph'), E('BR'), T('second line')]),
  E('UL', {}, [E('LI', {}, [T('item one')]), E('LI', {}, [T('   ')])]),
  E('H2', {}, [T('Profile')]),
  E('FORM', {}, [
    E('INPUT', {type: 'text', name: 'login'}, [], {value: 'ivan'}),
    E('INPUT', {type: 'password', name: 'pass'}, [], {value: 'secret'}),
    E('INPUT', {type: 'checkbox', name: 'agree'}, [], {checked: true}),
    E('INPUT', {type: 'text', name: 'nick'}),
    E('TEXTAREA', {placeholder: 'Comment'}, [], {value: 'ordinary text'}),
    E('SELECT', {name: 'city'}, [E('OPTION', {}, [T('Moscow')])], {value: 'Moscow'}),
  ]),
  E('IMG', {alt: 'Logo'}),
  E('A', {href: '/one'}, [T('First')]),
  E('A', {href: '/one'}, [T('Duplicate')]),
  E('A', {href: 'javascript:void(0)'}, [T('Button')]),
  E('A', {}, [T('No address')]),
  E('A', {href: '/hidden'}, [T('Hidden link')], {style: {display: 'none'}}),
]);

const pick = (selector) => {
  if (!selector || selector === 'body') return body;
  if (selector.startsWith('.')) {
    const all = findAll(body, '*', []);
    return all.find((el) => (el.getAttribute('class') || '').split(' ').includes(selector.slice(1))) || null;
  }
  const found = findAll(body, selector, []);
  return found.length ? found[0] : null;
};

global.document = {
  body: body,
  querySelector: (selector) => pick(selector),
  querySelectorAll: (selector) => findAll(body, selector.replace('[href]', ''), []),
};
global.window = {getComputedStyle: (el) => ({display: el.style.display || 'block',
                                           visibility: el.style.visibility || 'visible'})};

const read = require(process.argv[2]);
console.log(JSON.stringify(read(JSON.parse(process.argv[3]))));
"""


def test_js_is_valid_javascript(tmp_path):
    if not NODE:
        pytest.skip('node is needed to check the walk syntax')
    script = tmp_path / 'read.js'
    script.write_text('module.exports = ' + BROWSER_READ_JS + ';\n', encoding='utf-8')

    proc = subprocess.run([NODE, '--check', str(script)], capture_output=True, text=True, timeout=30)

    assert proc.returncode == 0, proc.stderr


def test_js_keeps_structure_and_drops_the_invisible(tmp_path):
    out = _run_js(tmp_path, ['body', 20000, False, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])
    text = out['text']

    assert '# Quarter Report' in text
    assert '## Profile' in text
    assert '- item one' in text
    assert 'First paragraph' in text
    assert 'future message template' not in text
    assert 'modal window blank' not in text
    assert 'collapsed menu' not in text
    assert 'var secret = 1;' not in text
    assert 'color: red' not in text
    assert out['links'] == []


def test_js_shows_field_values_but_never_a_password(tmp_path):
    out = _run_js(tmp_path, ['body', 20000, False, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])
    text = out['text']

    assert '[login: ivan]' in text
    assert '[nick: empty]' in text
    assert '[agree: yes]' in text
    assert '[Comment: ordinary text]' in text
    assert '[city: Moscow]' in text
    assert 'secret' not in text
    assert '[pass: ***]' in text


def test_js_shows_alt_of_image(tmp_path):
    out = _run_js(tmp_path, ['body', 20000, False, 200, 120])

    assert '![Logo]' in out['text']


def test_js_collects_unique_visible_links(tmp_path):
    out = _run_js(tmp_path, ['body', 20000, True, BROWSER_READ_LINK_LIMIT, BROWSER_READ_LINK_TEXT_LIMIT])

    assert [link['href'] for link in out['links']] == ['/one']
    assert out['links'][0]['text'] == 'First'


def test_js_respects_the_link_limit(tmp_path):
    out = _run_js(tmp_path, ['body', 20000, True, 1, BROWSER_READ_LINK_TEXT_LIMIT])

    assert [link['href'] for link in out['links']] == ['/one']


def test_js_stops_at_the_sign_limit_and_says_so(tmp_path):
    whole = _run_js(tmp_path, ['body', 20000, False, 200, 120])['text']

    out = _run_js(tmp_path, ['body', 8, False, 200, 120])

    assert out['truncated'] is True
    assert 0 < len(out['text']) < len(whole)


def test_js_reads_only_the_requested_part(tmp_path):
    out = _run_js(tmp_path, ['h2', 20000, False, 200, 120])

    assert out['text'].strip() == '## Profile'


def test_js_of_unknown_selector_falls_back_to_body(tmp_path):
    out = _run_js(tmp_path, ['.no-such-class', 20000, False, 200, 120])

    assert '# Quarter Report' in out['text']


# ── Python layer: answer packaging ─────────────────────────────────────────


class _Page:
    """A Playwright page: only evaluate, title, and the address — the rest is not needed."""

    def __init__(self, result=None, url='https://site.test/a', title='Page', boom=''):
        self._result = result if result is not None else {'text': 'Hello', 'links': []}
        self._title = title
        self._boom = boom
        self._url = url
        self.calls = []

    @property
    def url(self):
        return self._url

    async def evaluate(self, script, args):
        self.calls.append((script, args))
        if self._boom:
            raise RuntimeError(self._boom)
        return self._result

    async def title(self):
        if self._title is None:
            raise RuntimeError('page context destroyed')
        return self._title


class _UrlOnlyBrokenPage(_Page):
    """A page whose address can no longer be read — it is closed."""

    @property
    def url(self):
        raise RuntimeError('page is closed')


def _run_js(tmp_path, args):
    """Assemble the walk module verbatim from `BROWSER_READ_JS` and run it on a stand-in DOM."""
    if not NODE:
        pytest.skip('node is needed to check the DOM walk')
    module = tmp_path / 'read.js'
    module.write_text('module.exports = ' + BROWSER_READ_JS + ';\n', encoding='utf-8')
    harness = tmp_path / 'harness.js'
    harness.write_text(HARNESS, encoding='utf-8')

    proc = subprocess.run([NODE, str(harness), str(module), json.dumps(list(args))],
                          capture_output=True, text=True, timeout=30)

    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)
