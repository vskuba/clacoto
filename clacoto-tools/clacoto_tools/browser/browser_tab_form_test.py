"""Live-tab form tests — offline: the tab, CDP, and the page are substituted.

The page is a `_Page`: a mini-model of a form with values, ticks, an input mask, and
click interception. The `Runtime.evaluate` expression gets parsed: the JS constant shows whether
it is a scan or a pinpoint action, and the arguments are the tail of the expression.
"""
import copy
import json

import clacoto_tools.browser.browser_tab_form as form


def test_form_hands_fields_radio_group_buttons_and_money(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    report = form.browser_tab_form('up')
    assert report['url'] == 'https://up.test/jobs'
    types = [f['type'] for f in report['fields']]
    assert types.count('radio-group') == 1, 'radios of one group — one line'
    group = report['fields'][2]
    assert [c['label'] for c in group['choices']] == ['Monthly', 'Yearly']
    assert report['money_fields'] == [{'label': 'Hourly rate', 'value': '$25'}]
    assert [b['text'] for b in report['buttons']] == ['Save', 'Later']
    assert any(form.BROWSER_TAB_FORM_JS in p.get('expression', '')
               for m, p in page.calls if m == 'Runtime.evaluate')


def test_fill_by_label_substring(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'email': 'a@b.co'})[0]
    assert result['ok'] and result['method'] == 'insertText' and result['got'] == 'a@b.co'
    assert page.values[1] == 'a@b.co'


def test_ambiguous_label_lists_candidates(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'name': 'Viktor'})[0]
    assert not result['ok'] and 'ambiguous' in result['error']
    assert set(result['candidates']) == {'Full name', 'Company name'}
    assert page.log == [], 'an ambiguous field is not touched on the page'


def test_missing_field_lists_what_the_page_has(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'telegram': '@viktor'})[0]
    assert not result['ok'] and 'no field found' in result['error']
    assert 'Work email' in result['candidates']


def test_input_mask_is_typed_character_by_character(monkeypatch):
    page = _Page(masked=(6,))
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'hourly rate': '35'})[0]
    assert result['ok'] and result['method'] == 'typeKeys' and result['got'] == '35'
    assert page.values[6] == '35'
    typed = [p for p in page.log if p[0] == 'key' and p[1] == 'char']
    assert [p[2] for p in typed] == ['3', '5']
    assert ('key', 'keyDown', 'Tab') in page.log, 'after typing — blur via Tab'


def test_radio_is_picked_by_click_on_option_and_checked(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'billing': 'Yearly'})[0]
    assert result['ok'] and result['method'] == 'mouse' and result['got'] == 'Yearly'
    assert page.checked[(2, 1)] and not page.checked[(2, 0)]
    assert ('mouse', 'mousePressed') in page.log


def test_when_the_click_is_intercepted_the_js_fallback_click_works(monkeypatch):
    page = _Page(intercepted=True)
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'billing': 'Yearly'})[0]
    assert result['ok'] and result['method'] == 'js-click'
    assert not any(p[0] == 'mouse' for p in page.log), 'the mouse was not used'
    assert page.checked[(2, 1)]


def test_combobox_types_and_picks_the_option(monkeypatch):
    page = _Page(option_hits=1)     # the suggestion list is drawn in from the second poll
    _attach(page, monkeypatch)
    monkeypatch.setattr(form.time, 'sleep', lambda seconds: None)
    result = form.browser_tab_fill('up', {'client': {'type': 'Acme', 'pick': 'Acme Inc'}})[0]
    assert result['ok'] and result['method'] == 'combo:mouse' and result['got'] == 'Acme Inc'
    assert ('insert', 'Acme') in page.log
    assert page.values[4] == 'Acme Inc'


def test_checkbox_is_left_alone_when_state_already_fits(monkeypatch):
    page = _Page(checks={3: True})
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'terms': True})[0]
    assert result['ok'] and result['method'] == 'already'
    assert page.log == []


def test_select_is_set_by_option_text(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    result = form.browser_tab_fill('up', {'category': 'Design'})[0]
    assert result['ok'] and result['method'] == 'select'
    assert page.values[5] == 'Design'


def test_js_constants_go_into_the_expression(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    form.browser_tab_fill('up', {'email': 'a@b.co', 'billing': 'Yearly'})
    expressions = [p['expression'] for m, p in page.calls if m == 'Runtime.evaluate']
    assert any(form.BROWSER_TAB_FORM_JS in e for e in expressions)
    assert any(form.BROWSER_TAB_FIELD_JS in e for e in expressions)


def test_fill_never_presses_submit(monkeypatch):
    page = _Page()
    _attach(page, monkeypatch)
    form.browser_tab_fill('up', {'email': 'a@b.co'})
    assert not any(m in ('Page.navigate', 'Input.dispatchKeyEvent') and 'submit' in str(p).lower()
                   for m, p in page.calls), 'fill touches no buttons'


def _fields():
    return [
        {'index': 0, 'tag': 'input', 'type': 'text', 'name': 'fullname', 'id': '', 'label': 'Full name',
         'ph': 'Jane Doe', 'aria': '', 'value': '', 'checked': None, 'options': None, 'choices': None,
         'required': True, 'disabled': False, 'error': '', 'combo': False},
        {'index': 1, 'tag': 'input', 'type': 'email', 'name': 'email', 'id': '', 'label': 'Work email',
         'ph': '', 'aria': '', 'value': '', 'checked': None, 'options': None, 'choices': None,
         'required': False, 'disabled': False, 'error': '', 'combo': False},
        {'index': 2, 'tag': 'input', 'type': 'radio-group', 'name': 'plan', 'id': '', 'label': 'Billing period',
         'ph': '', 'aria': '', 'value': 'Monthly', 'checked': None, 'options': None,
         'choices': [{'label': 'Monthly', 'checked': True, 'value': 'm'},
                     {'label': 'Yearly', 'checked': False, 'value': 'y'}],
         'required': False, 'disabled': False, 'error': '', 'combo': False},
        {'index': 3, 'tag': 'input', 'type': 'checkbox', 'name': 'terms', 'id': '', 'label': 'Accept terms',
         'ph': '', 'aria': '', 'value': '', 'checked': False, 'options': None, 'choices': None,
         'required': False, 'disabled': False, 'error': '', 'combo': False},
        {'index': 4, 'tag': 'input', 'type': 'text', 'name': 'client', 'id': '', 'label': 'Client company',
         'ph': '', 'aria': '', 'value': '', 'checked': None, 'options': None, 'choices': None,
         'required': False, 'disabled': False, 'error': '', 'combo': True},
        {'index': 5, 'tag': 'select', 'type': 'select', 'name': 'cat', 'id': '', 'label': 'Category',
         'ph': '', 'aria': '', 'value': '', 'checked': None,
         'options': [{'text': 'Design', 'value': 'd'}, {'text': 'Dev', 'value': 'v'}], 'choices': None,
         'required': False, 'disabled': False, 'error': '', 'combo': False},
        {'index': 6, 'tag': 'input', 'type': 'text', 'name': 'rate', 'id': '', 'label': 'Hourly rate',
         'ph': 'USD per hour', 'aria': '', 'value': '$25', 'checked': None, 'options': None, 'choices': None,
         'required': False, 'disabled': False, 'error': '', 'combo': False},
        {'index': 7, 'tag': 'input', 'type': 'text', 'name': 'company', 'id': '', 'label': 'Company name',
         'ph': '', 'aria': '', 'value': '', 'checked': None, 'options': None, 'choices': None,
         'required': False, 'disabled': False, 'error': '', 'combo': False},
    ]


class _Sock:
    def close(self):
        pass


class _Page:
    """A mini-model of a form: values, ticks, a mask field, click interception, a mouse queue."""

    def __init__(self, masked=(), intercepted=False, option_hits=0, checks=None):
        self.spec = _fields()
        self.buttons = [{'text': 'Save', 'submit': True}, {'text': 'Later', 'submit': False}]
        self.masked, self.intercepted, self.option_hits = set(masked), intercepted, option_hits
        self.checked, self.checks = {}, dict(checks or {})
        for f in self.spec:
            for j, ch in enumerate(f.get('choices') or []):
                self.checked[(f['index'], j)] = ch['checked']
        self.values = {f['index']: (f.get('value') or '') for f in self.spec if f['type'] not in ('checkbox', 'radio-group')}
        self.focused, self.on_mouse, self.log, self.calls = None, [], [], []

    # -- a broken CDP call ------------------------------------------------------------

    def call(self, sock, call_id, method, params):
        self.calls.append((method, params))
        if method == 'Runtime.evaluate':
            expr = params['expression']
            if form.BROWSER_TAB_FORM_JS in expr:
                return {'result': {'value': {'url': 'https://up.test/jobs', 'title': 'Jobs',
                                            'fields': self.scan(), 'buttons': self.buttons}}}
            if form.BROWSER_TAB_FIELD_JS in expr:
                return {'result': {'value': self.field(*_args(expr))}}
            raise AssertionError('unexpected JS in the call')
        if method == 'Input.insertText':
            self.log.append(('insert', params['text']))
            if self.focused is not None:
                # an input mask garbles text pasted whole — like in life
                self.values[self.focused] = (params['text'] + '*' if self.focused in self.masked else params['text'])
            return {}
        if method == 'Input.dispatchKeyEvent':
            self.log.append(('key', params['type'], params.get('key') or params.get('text')))
            if (params.get('key') or params.get('text')) == 'Tab':
                self.focused = None
            elif params.get('type') == 'char' and self.focused is not None:
                self.values[self.focused] = self.values.get(self.focused, '') + params['text']
            return {}
        if method == 'Input.dispatchMouseEvent':
            self.log.append(('mouse', params['type']))
            if params['type'] == 'mousePressed':
                for act in self.on_mouse:
                    act()
                self.on_mouse = []
            return {}
        return {}

    # -- page behavior -----------------------------------------------------------

    def scan(self):
        out = copy.deepcopy(self.spec)
        for f in out:
            i = f['index']
            if f['type'] == 'radio-group':
                for j, ch in enumerate(f['choices']):
                    ch['checked'] = self.checked[(i, j)]
                f['value'] = next((c['label'] for c in f['choices'] if c['checked']), '')
            elif f['type'] == 'checkbox':
                f['checked'] = f['value'] = bool(self.checks.get(i, False))
            elif i in self.values:
                f['value'] = self.values[i]
        return out

    def field(self, i, mode, payload):
        spec = next(f for f in self.spec if f['index'] == i)
        if mode == 'state':
            if spec['type'] == 'radio-group':
                ch = [{'label': c['label'], 'checked': self.checked[(i, j)]} for j, c in enumerate(spec['choices'])]
                return {'found': True, 'choices': ch, 'value': next((c['label'] for c in ch if c['checked']), ''),
                        'checked': any(c['checked'] for c in ch)}
            if spec['type'] == 'checkbox':
                return {'found': True, 'choices': None, 'value': '', 'checked': bool(self.checks.get(i, False))}
            return {'found': True, 'choices': None, 'value': self.values.get(i, ''), 'checked': None}
        if mode == 'prep':
            self.focused = i
            return {'found': True, 'focused': True}
        if mode == 'clear':
            self.values[i] = ''
            return {'found': True, 'value': ''}
        if mode == 'click':
            def apply():
                if 'choice' in payload:
                    for j in range(len(spec['choices'])):
                        self.checked[(i, j)] = j == payload['choice']
                else:
                    self.checks[i] = not self.checks.get(i, False)
            if self.intercepted:      # elementFromPoint — a foreign element: a click in JS
                apply()
                return {'found': True, 'real': False, 'x': 4, 'y': 8}
            self.on_mouse.append(apply)
            return {'found': True, 'real': True, 'x': 4, 'y': 8}
        if mode == 'select_set':
            hit = next((o for o in spec['options'] if payload['v'].lower() in (o['text'].lower(), o['value'].lower())), None)
            if hit is None:
                return {'found': True, 'ok': False, 'got': '', 'options': [o['text'] for o in spec['options']]}
            self.values[i] = hit['text']
            return {'found': True, 'ok': True, 'got': hit['text']}
        if mode == 'option':
            if self.option_hits > 0:
                self.option_hits -= 1
                return {'found': True, 'hit': False}
            self.on_mouse.append(lambda: self.values.update({i: payload['pick']}))
            return {'found': True, 'hit': True, 'real': True, 'x': 4, 'y': 8}
        if mode == 'chips':
            return {'found': True, 'hit': False}
        raise AssertionError(f'unknown mode {mode}')


def _args(expr: str) -> list:
    """Arguments from the expression tail: `(JS)([args])`."""
    return json.loads(expr.rsplit(')(', 1)[1][:-1])


def _attach(page: _Page, monkeypatch):
    monkeypatch.setattr(form, 'browser_tab_find', lambda match, cdp=None: {
        'id': 'T', 'url': 'https://up.test/jobs', 'title': 'Jobs', 'ws': 'ws://x/T'})
    monkeypatch.setattr(form, 'adb_ws_open', lambda url, timeout: _Sock())
    monkeypatch.setattr(form, '_call', page.call)
