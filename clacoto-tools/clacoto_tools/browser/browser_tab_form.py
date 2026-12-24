"""Live Chrome forms: read the fields of an open tab and fill them without leaving the page.

Search: live chrome forms read fields and fill them, fill an open tab without leaving, read and fill chrome form fields
Documentation: browser_tab

The case the module exists for: a person logged into Upwork / Toptal / Lemon.io / LinkedIn
themselves (Chrome with `--remote-debugging-port`, profile `~/.app-chrome`), and one needs to look at
or fill a form on a JS page. An ordinary `page.goto` is no good here: navigating resets
the form and sometimes calls a re-login check. Here — one target of one tab, bare
CDP over websocket (the same path as `browser_tab_read`), no Playwright.

What living practice documented and is accounted for here:

* field labels had to be pulled out ad-hoc every time — now the parsing order
  is baked in (`<label for>` → wrapper → aria → heading nearby → placeholder);
* a marked radio read wrong from page text: the mark came before the label —
  now a radio group is handed as ONE line with an explicit `(•)` at the chosen one;
* fields with a money mask ignore setting `value` — after a read mismatch the field
  is cleared and typed character by character with real keyboard events;
* a combobox with autosuggestions: type the text, wait for a visible option, click;
* visually hidden radio/checkbox: clicking the input itself does nothing, clicking
  its `label` does — clicks go to the label with real mouse events;
* sticky headers intercept the click: `elementFromPoint` is checked before the event, and on
  interception — a fallback click in JS;
* "Submit" is never pressed: the form hands out money fields as a separate list,
    a person submits.

```bash
PYTHONPATH=.clacoto/core python -m clacoto_tools.browser.browser_tab form upwork
PYTHONPATH=.clacoto/core python -m clacoto_tools.browser.browser_tab fill upwork "Hourly rate=25" \
    --json '{"Client": {"type": "Acme", "pick": "Acme Inc"}}'
```
"""
import itertools
import json
import re
import time

from clacoto_tools.adb_.adb_ws import adb_ws_open
# The CDP primitives come from the leaf `browser_tab_cdp`, not from `browser_tab`: its CLI
# imports THIS module late, so reaching for it back would close the ring.
from clacoto_tools.browser.browser_tab_cdp import (BROWSER_TAB_CDP, BROWSER_TAB_TIMEOUT, _call,
                                             browser_tab_cdp_find as browser_tab_find)

# The form parse inside the page: Python cannot see what of the markup is really on screen.
# Each found control gets an index; the elements themselves stay in `window.__DSH_TAB_FORM`
# — pinpoint calls of `BROWSER_TAB_FIELD_JS` hit them by index further on.
BROWSER_TAB_FORM_JS = r"""
([rootSel]) => {
  const root = document.querySelector(rootSel) || document.body;
  if (!root) return {url: location.href, title: document.title, fields: [], buttons: []};
  const entries = [];
  window.__DSH_TAB_FORM = entries;
  const txt = (s) => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
  const clip = (s, n) => txt(s).slice(0, n || 140);

  const inert = (el) => {
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      const st = window.getComputedStyle(n);
      if (st.display === 'none' || st.visibility === 'hidden') return true;
    }
    return false;
  };
  const shown = (el) => {
    if (!el || inert(el)) return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };

  const labelEl = (el) => {
    if (el.labels) for (const l of el.labels) if (txt(l.textContent)) return l;
    const w = el.closest('label');
    return w && txt(w.textContent) ? w : null;
  };

  const headingNear = (el) => {
    for (let node = el, guard = 0; node && node !== root && guard++ < 14; node = node.parentElement) {
      for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling) {
        const head = sib.matches('legend,h1,h2,h3,h4,h5,h6,th,summary,caption') ? sib
          : sib.querySelector('legend,h1,h2,h3,h4,h5,h6,th,summary');
        const t = clip(head ? head.textContent : sib.textContent, 90);
        if (t && (head || shown(sib))) return t;
      }
      const par = node.parentElement;
      if (par && par.matches('legend,h1,h2,h3,h4,h5,h6,th,caption')) return clip(par.textContent, 90);
    }
    return '';
  };

  const labelOf = (el) => {
    const l = labelEl(el);
    if (l) return clip(l.textContent);
    const aria = clip(el.getAttribute('aria-label'));
    if (aria) return aria;
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = clip(lb.split(/\s+/).map((id) => {
        const box = document.getElementById(id);
        return box ? box.textContent : '';
      }).join(' '));
      if (t) return t;
    }
    const near = headingNear(el);
    if (near) return near;
    return clip(el.getAttribute('placeholder'));
  };

  // The label of a radio/checkbox option: label, aria, and on custom widgets — text
  // next to the input (there a label without for and aria promise nothing).
  const choiceLabel = (el) => {
    const l = labelEl(el);
    if (l) return clip(l.textContent, 90);
    const aria = clip(el.getAttribute('aria-label'));
    if (aria) return aria;
    for (let n = el.nextSibling, guard = 0; n && guard++ < 4; n = n.nextSibling) {
      if (n.nodeType === 3 && txt(n.textContent)) return txt(n.textContent).slice(0, 90);
      if (n.nodeType === 1 && txt(n.textContent)) return clip(n.textContent, 90);
    }
    const p = el.parentElement;
    return p ? clip(p.textContent, 90) : '';
  };

  const errorOf = (el) => {
    let box = el.parentElement;
    for (let up = 0; box && up < 4; up++) {
      if (box.matches('fieldset, li, td, [class*="form-group"], [class*="form-field"], [class*="form-item"], [class*="field"]')) break;
      box = box.parentElement;
    }
    if (!box) return '';
    for (const cand of box.querySelectorAll('[role="alert"], [class*="error" i], [class*="invalid" i]')) {
      if (cand === el || cand.contains(el) || el.contains(cand) || !shown(cand)) continue;
      const t = clip(cand.textContent, 160);
      if (t) return t;
    }
    return el.getAttribute('aria-invalid') === 'true' ? '(aria-invalid)' : '';
  };

  // combobox: the role is on the wrapper, the editable input inside — one must work with the input.
  const resolve = (el) => {
    if (el.matches('[role="combobox"]') && !(el.matches('input, textarea') || el.isContentEditable)) {
      return el.querySelector('input, textarea, [contenteditable="true"]') || el;
    }
    return el;
  };
  const isCombo = (el) => !!(el.matches('[role="combobox"]') || el.closest('[role="combobox"]')
    || el.hasAttribute('aria-autocomplete') || (el.tagName === 'INPUT' && el.hasAttribute('list')));

  const raw = [];
  for (let el of root.querySelectorAll('input, select, textarea, [contenteditable="true"], [role="combobox"]')) {
    if ((el.getAttribute('type') || '').toLowerCase() === 'hidden') continue;
    el = resolve(el);
    if (raw.indexOf(el) >= 0) continue;
    raw.push(el);
  }

  const fields = [];
  const push = (rec, els, choiceEls) => {
    rec.index = fields.length;
    entries[rec.index] = {els: els, choiceEls: choiceEls || null};
    fields.push(rec);
  };

  const base = (el, tag, type) => ({
    index: -1, tag: tag, type: type, name: el.getAttribute('name') || '', id: el.id || '',
    label: labelOf(el), ph: clip(el.getAttribute('placeholder'), 80),
    aria: clip(el.getAttribute('aria-label'), 80),
    value: '', checked: null, options: null, choices: null,
    required: el.required === true || el.getAttribute('aria-required') === 'true',
    disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',
    error: errorOf(el), combo: isCombo(el)
  });

  const grouped = new Set();
  for (const el of raw) {
    const isRadio = el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'radio';
    if (isRadio && el.name) {
      const key = (el.form ? 'F' : 'D') + '\u0000' + el.name;
      if (grouped.has(key)) continue;
      grouped.add(key);
      const members = raw.filter((x) => x.tagName === 'INPUT'
        && (x.type || '').toLowerCase() === 'radio' && x.name === el.name && x.form === el.form);
      if (!members.some((m) => shown(m) || shown(labelEl(m)))) continue;
      const chosen = members.find((m) => m.checked) || null;
      const rec = base(el, 'input', 'radio-group');
      // The group's label is the question («Pizza Size»), not the first option («Small»): legend
      // of the fieldset or the label of [role=radiogroup]; without them — whatever labelOf found.
      const fs = el.closest('fieldset');
      const legend = fs && fs.querySelector('legend');
      const rg = el.closest('[role="radiogroup"]');
      const rgLabel = rg && (rg.getAttribute('aria-label')
        || (rg.getAttribute('aria-labelledby') && (document.getElementById(rg.getAttribute('aria-labelledby')) || {}).textContent));
      const groupLabel = clip((legend && legend.textContent) || rgLabel || '', 120);
      if (groupLabel) rec.label = groupLabel;
      rec.value = chosen ? clip(choiceLabel(chosen)) : '';
      rec.required = members.some((m) => m.required);
      rec.disabled = members.every((m) => m.disabled);
      rec.choices = members.map((m) => ({label: clip(choiceLabel(m), 90), checked: !!m.checked, value: m.value}));
      push(rec, members, members.map((m) => ({el: m, label: clip(choiceLabel(m), 90)})));
      continue;
    }
    const tag = el.tagName.toLowerCase();
    const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : tag;
    // The field is not visible — but a hidden radio/checkbox with a visible label remains: that is how
    // custom switches are built, and it is exactly them that a click on the input does not take.
    const switchy = type === 'radio' || type === 'checkbox';
    if (!shown(el) && !(switchy && shown(labelEl(el)))) continue;
    const rec = base(el, tag, type);
    if (tag === 'select') {
      rec.options = Array.from(el.options).slice(0, 60).map((o) => ({text: clip(o.text, 80), value: o.value}));
      rec.value = el.selectedIndex >= 0 ? clip(el.options[el.selectedIndex].text) : '';
    } else if (type === 'password') {
      rec.value = '***';
    } else if (switchy) {
      rec.checked = !!el.checked;
      rec.value = el.checked ? 'on' : '';
    } else if (tag === 'input' || tag === 'textarea') {
      rec.value = String(el.value == null ? '' : el.value).slice(0, 300);
    } else {
      rec.value = txt(el.textContent).slice(0, 300);
    }
    push(rec, [el]);
  }

  const buttons = [];
  for (const b of root.querySelectorAll('button, input[type="submit"], input[type="button"], [role="button"]')) {
    if (!shown(b) || buttons.length >= 60) continue;
    const t = clip(b.value || b.textContent || b.getAttribute('aria-label') || b.getAttribute('title'), 60);
    if (t) buttons.push({text: t, submit: (b.tagName === 'BUTTON' && !b.getAttribute('type')) || (b.getAttribute('type') || '') === 'submit'});
  }

  return {url: location.href, title: document.title, fields: fields, buttons: buttons};
}
"""

# A pinpoint action on a field by its index from the parse. Elements are taken from `window.__DSH_TAB_FORM`:
# a repeated DOM walk could drift from the indexes, a reference to a node — not.
BROWSER_TAB_FIELD_JS = r"""
([index, mode, payload]) => {
  const e = (window.__DSH_TAB_FORM || [])[index];
  if (!e || !e.els || !e.els.length) return {found: false};
  const el = e.els[0];
  if (!document.contains(el)) return {found: false};
  const txt = (s) => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
  const lower = (s) => txt(s).toLowerCase();
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };

  if (mode === 'state') {
    const out = {found: true, tag: el.tagName.toLowerCase(), value: '', checked: null, choices: null};
    if (e.choiceEls) {
      out.choices = e.choiceEls.map((c) => ({label: c.label, checked: !!c.el.checked}));
      const sel = e.choiceEls.find((c) => c.el.checked);
      out.value = sel ? sel.label : '';
      out.checked = !!sel;
    } else if (el.matches('input') && ['checkbox', 'radio'].includes((el.type || '').toLowerCase())) {
      out.checked = !!el.checked;
    } else if (el.matches('select')) {
      out.value = el.selectedIndex >= 0 ? txt(el.options[el.selectedIndex].text) : '';
    } else if (el.matches('input, textarea')) {
      out.value = el.value == null ? '' : String(el.value);
    } else {
      out.value = txt(el.textContent);
    }
    return out;
  }

  if (mode === 'prep') {
    el.scrollIntoView({block: 'center', inline: 'nearest'});
    el.focus({preventScroll: true});
    try {
      if (el.matches('input, textarea')) el.select();
      else if (el.isContentEditable) {
        const rng = document.createRange();
        rng.selectNodeContents(el);
        const s = window.getSelection();
        s.removeAllRanges();
        s.addRange(rng);
      }
    } catch (err) {}
    return {found: true, focused: document.activeElement === el};
  }

  if (mode === 'clear') {
    el.focus({preventScroll: true});
    if (el.matches('input, textarea')) { el.value = ''; }
    else if (el.isContentEditable) { el.textContent = ''; }
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    return {found: true, value: el.matches('input, textarea') ? String(el.value) : txt(el.textContent)};
  }

  if (mode === 'click') {
    // The click target is the label, not the input: hidden radio/checkbox do not
    // react to a click on themselves at all (that is how custom widgets are built).
    const inp = (payload.choice != null && e.choiceEls) ? (e.choiceEls[payload.choice] || {}).el : el;
    if (!inp || !document.contains(inp)) return {found: false};
    let tgt = inp;
    if (['radio', 'checkbox'].includes((inp.type || '').toLowerCase())) {
      const l = (inp.labels && inp.labels[0]) || inp.closest('label');
      if (l) tgt = l;
    }
    tgt.scrollIntoView({block: 'center', inline: 'nearest'});
    const r = tgt.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    const p = document.elementFromPoint(x, y);
    const covered = p && (p === tgt || tgt.contains(p) || p.contains(tgt) ||
      (inp.labels && Array.prototype.indexOf.call(inp.labels, p) >= 0) ||
      (tgt.labels && Array.prototype.indexOf.call(tgt.labels, inp) >= 0));
    if (covered && r.width > 1 && r.height > 1) return {found: true, real: true, x: x, y: y};
    tgt.click();  // intercepted (sticky header, duplicate) — a click in JS
    return {found: true, real: false, x: x, y: y};
  }

  if (mode === 'select_set') {
    const want = lower(payload.v);
    let pick = -1;
    for (let i = 0; i < el.options.length; i++) {
      const o = el.options[i];
      if (lower(o.value) === want || lower(o.text) === want) { pick = i; break; }
    }
    if (pick < 0) for (let i = 0; i < el.options.length; i++) {
      const o = el.options[i];
      if (lower(o.text).includes(want) || (want.length > 3 && want.includes(lower(o.text)))) { pick = i; break; }
    }
    if (pick < 0) return {found: true, ok: false, got: '',
                          options: Array.from(el.options).slice(0, 30).map((o) => txt(o.text))};
    el.selectedIndex = pick;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    return {found: true, ok: true, got: txt(el.options[pick].text)};
  }

  if (mode === 'option') {
    const want = lower(payload.pick);
    const cand = Array.from(document.querySelectorAll('[role="option"], [role="listbox"] li, .ui-menu-item, .dropdown-item'));
    if (!cand.length) {
      cand.push(...document.querySelectorAll('li, [class*="option" i], [class*="suggestion" i], [class*="item" i]'));
    }
    let best = null, bestArea = 1e18;
    for (const o of cand) {
      const t = lower(o.textContent);
      if (!t || !t.includes(want) || !shown(o)) continue;
      const st = window.getComputedStyle(o);
      if (st.display === 'none' || st.visibility === 'hidden') continue;
      const r = o.getBoundingClientRect();
      const area = r.width * r.height;
      if (area < bestArea) { best = o; bestArea = area; }  // we take the smallest — the inner one
    }
    if (!best) return {found: true, hit: false};
    best.scrollIntoView({block: 'nearest'});
    const r = best.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    const p = document.elementFromPoint(x, y);
    if (!(p && (p === best || best.contains(p) || p.contains(best)))) {
      best.click();
      return {found: true, hit: true, real: false, x: x, y: y};
    }
    return {found: true, hit: true, real: true, x: x, y: y};
  }

  if (mode === 'chips') {
    const want = lower(payload.pick);
    for (const c of document.querySelectorAll('[class*="chip" i], [class*="tag" i], [class*="pill" i], [class*="token" i], [class*="badge" i], [role="button"]')) {
      if (!lower(c.textContent).includes(want) || !shown(c)) continue;
      if (c === el || el.contains(c) || c.contains(el)) continue;
      return {found: true, hit: true, text: txt(c.textContent).slice(0, 90)};
    }
    return {found: true, hit: false};
  }

  return {found: false};
}
"""

# Signs of money fields: labels and values worth re-reading by a person
# before submitting. The Latin words are deliberate — these sites' forms are in English.
BROWSER_TAB_FORM_MONEY = re.compile(r'[$€]|\b(connects?|rate|bid|price|amount|budget)\b', re.I)

BROWSER_TAB_FORM_COMBOWAIT = 3.0    # seconds for an autocomplete option to surface
BROWSER_TAB_FORM_POLL = 0.2


def browser_tab_form(match: str, cdp: str = BROWSER_TAB_CDP, root: str = 'body') -> dict:
    """
    Read the form of an open tab: fields with labels, values, radio groups, buttons.

    Search: look at the form fields in an open chrome tab; read the form
    on a page where I am logged in; which radios are chosen in the form; find form inputs
    via cdp; what fields are on the upwork page.

    One `Runtime.evaluate`: only the browser knows visibility and labels. Radios of one
    group fold into ONE line `type='radio-group'` with `choices` — by page text
    the marked option read wrong (the mark came before the label).
    Money fields (`BROWSER_TAB_FORM_MONEY` in the label/value) are returned separately
    in `money_fields`: a person checks them, submitting is by hand.

    Args:
        match: a piece of the tab's address or title.
        cdp: the address of Chrome's debug port.
        root: the parse root (`main` — without menus and footer).

    Returns:
        dict: `url`, `title`, `fields` [{index, tag, type, name, id, label, value,
        checked, options, choices, required, disabled, error, combo}], `buttons`,
        `money_fields`.
    """
    tab = browser_tab_find(match, cdp)
    sock = adb_ws_open(tab['ws'], timeout=BROWSER_TAB_TIMEOUT)
    try:
        report = _js(sock, 1, BROWSER_TAB_FORM_JS, [root or 'body'])
    finally:
        sock.close()

    fields = report.get('fields') or []
    money = [{'label': fld.get('label') or fld.get('name') or '?',
              'value': fld.get('value') if not isinstance(fld.get('value'), bool) else fld['value']}
             for fld in fields
             if BROWSER_TAB_FORM_MONEY.search(' '.join([str(fld.get(k) or '') for k in ('label', 'name', 'ph', 'value')]))]
    return {'url': report.get('url') or tab['url'], 'title': report.get('title') or tab['title'],
            'fields': fields, 'buttons': report.get('buttons') or [], 'money_fields': money}


def browser_tab_fill(match: str, values: dict, cdp: str = BROWSER_TAB_CDP) -> list:
    """
    Fill a form in an open tab of live Chrome; never presses "Submit".

    Search: fill a form in an open chrome tab; enter text into a form
    field via cdp; pick a radio option in an open tab; fill a field with
    a money mask; pick a value in a combobox with autosuggestions on a js page;
    tick a checkbox in a login form.

    The `values` keys are field labels (case-insensitive substring match against
    label, name, placeholder or aria-label); not found or ambiguous — `ok=False`
    with a list of candidates, there is nothing to guess with. The strategy is by field type: text —
    focus + select-all + `Input.insertText`, and if the read does not match (input masks) —
    clearing and character-by-character typing with real keyboard events, then Tab;
    select — setting by option text/value with input/change events; radio —
    a real mouse click on the option's label; checkbox — a click, only if the state
    differs; combobox (or a value `{'type': ..., 'pick': ...}`) — type,
    wait for a visible option (up to 3 s), click, check the value or the chip.

    ⚠ It presses no buttons at all: checking and submitting are the person's.

    Args:
        match: a piece of the tab's address or title.
        values: {label: value}; for a combobox — {'type': 'type', 'pick': 'pick'}.
        cdp: the address of Chrome's debug port.

    Returns:
        list: one `{'key', 'label', 'wanted', 'got', 'ok', 'method'}` per field
        (plus `error` and `candidates` when the field search misses).
    """
    tab = browser_tab_find(match, cdp)
    sock = adb_ws_open(tab['ws'], timeout=BROWSER_TAB_TIMEOUT)
    try:
        cid = itertools.count(1)
        fields = _scan(sock, cid)
        results = []
        for key, want in values.items():
            try:
                results.append(_fill_one(sock, cid, fields, key, want))
            except _Lost:
                # Re-parse: the page redrew the field (SPA), the references went stale.
                fields = _scan(sock, cid)
                try:
                    results.append(_fill_one(sock, cid, fields, key, want))
                except _Lost:
                    results.append({'key': key, 'label': '', 'wanted': _display(want),
                                    'got': '', 'ok': False, 'method': '',
                                    'error': 'the field vanished from the page'})
        return results
    finally:
        sock.close()


class _Lost(Exception):
    """A field vanished from the page between the parse and the action — a re-parse is needed."""


def _js(sock, call_id: int, js: str, args: list) -> dict:
    """A JS function in the page; the value whole. Without `found` in the answer the field is lost."""
    value = _call(sock, call_id, 'Runtime.evaluate', {
        'expression': f'({js})({json.dumps(args)})', 'returnByValue': True})
    return (value.get('result') or {}).get('value') or {}


def _scan(sock, cid) -> list:
    """The form parse; also fills `window.__DSH_TAB_FORM` for pinpoint actions."""
    return _js(sock, next(cid), BROWSER_TAB_FORM_JS, ['body']).get('fields') or []


def _field(sock, cid, index: int, mode: str, payload: dict = None) -> dict:
    out = _js(sock, next(cid), BROWSER_TAB_FIELD_JS, [index, mode, payload or {}])
    if not out.get('found'):
        raise _Lost(f'field {index} vanished')
    return out


def _fill_one(sock, cid, fields: list, key: str, want) -> dict:
    res = {'key': key, 'label': '', 'wanted': _display(want), 'got': '', 'ok': False, 'method': ''}
    hits = _match(fields, key)
    if len(hits) != 1:
        res['error'] = ('ambiguous: ' if len(hits) > 1 else 'no field found; ')
        res['candidates'] = [_name(f) for f in (hits or fields)][:15]
        return res

    fld = hits[0]
    res['label'] = _name(fld)
    kind, index = fld.get('type'), fld['index']
    if kind == 'select':
        _do_select(sock, cid, fld, want, res)
    elif kind == 'radio-group':
        _do_radio(sock, cid, fld, want, res)
    elif kind in ('checkbox', 'radio') or isinstance(want, bool):
        _do_check(sock, cid, fld, want, res)
    elif isinstance(want, dict) or fld.get('combo'):
        _do_combo(sock, cid, fld, want, res)
    else:
        _do_text(sock, cid, index, want, res)
    return res


def _match(fields: list, key: str) -> list:
    """Fields whose label/name/ph/aria contain the key (case-insensitive); an exact match — first in line."""
    needle = str(key).strip().lower()
    hits = [f for f in fields if any(needle in str(f.get(k) or '').lower()
                                     for k in ('label', 'name', 'ph', 'aria'))]
    exact = [f for f in hits if needle in (str(f.get('label') or '').strip().lower(),
                                           str(f.get('name') or '').strip().lower())]
    return exact or hits


def _do_text(sock, cid, index: int, want, res: dict) -> None:
    _field(sock, cid, index, 'prep')
    _call(sock, next(cid), 'Input.insertText', {'text': str(want)})
    got = str(_field(sock, cid, index, 'state').get('value') or '')
    res['method'] = 'insertText'
    if got.strip() != str(want).strip():
        # An input mask (money, cards) garbles pasted whole text; character
        # by-character typing with keydown/keyup goes through — the browser sees ordinary typing.
        _field(sock, cid, index, 'clear')
        _type_chars(sock, cid, str(want))
        _blur(sock, cid)
        got = str(_field(sock, cid, index, 'state').get('value') or '')
        res['method'] = 'typeKeys'
    res['got'] = got
    res['ok'] = got.strip() == str(want).strip()


def _do_select(sock, cid, fld: dict, want, res: dict) -> None:
    out = _field(sock, cid, fld['index'], 'select_set', {'v': str(want)})
    res['method'] = 'select'
    res['got'] = out.get('got', '')
    res['ok'] = bool(out.get('ok'))
    if not res['ok']:
        res['error'] = 'no such option'
        res['candidates'] = out.get('options') or []


def _do_radio(sock, cid, fld: dict, want, res: dict) -> None:
    choices = fld.get('choices') or []
    needle = str(want).strip().lower()
    j = next((i for i, c in enumerate(choices)
              if needle and (needle in c['label'].lower() or c['label'].lower() in needle)), None)
    if j is None:
        res['error'] = 'no such option'
        res['candidates'] = [c['label'] for c in choices]
        return
    if choices[j].get('checked'):
        res.update(got=choices[j]['label'], ok=True, method='already')
        return
    # The click goes to the option's label: a hidden input does not react to a click on itself.
    res['method'] = _click(sock, cid, fld['index'], {'choice': j})
    after = _field(sock, cid, fld['index'], 'state')
    chosen = next((c['label'] for c in after.get('choices') or [] if c['checked']), '')
    res['got'] = chosen
    res['ok'] = chosen.lower() == choices[j]['label'].lower()


def _do_check(sock, cid, fld: dict, want, res: dict) -> None:
    want_checked = _as_bool(want)
    index = fld['index']
    if bool(_field(sock, cid, index, 'state').get('checked')) == want_checked:
        res.update(got='yes' if want_checked else 'no', ok=True, method='already')
        return
    res['method'] = _click(sock, cid, index, {})
    after = bool(_field(sock, cid, index, 'state').get('checked'))
    res.update(got='yes' if after else 'no', ok=after == want_checked, method=res['method'])


def _do_combo(sock, cid, fld: dict, want, res: dict) -> None:
    index = fld['index']
    typed = want.get('type', '') if isinstance(want, dict) else str(want)
    pick = (want.get('pick') or want.get('type', '')) if isinstance(want, dict) else str(want)
    _field(sock, cid, index, 'prep')
    _field(sock, cid, index, 'clear')
    _call(sock, next(cid), 'Input.insertText', {'text': str(typed)})
    deadline = time.monotonic() + BROWSER_TAB_FORM_COMBOWAIT
    clicked = ''
    while time.monotonic() < deadline:
        out = _field(sock, cid, index, 'option', {'pick': str(pick)})
        if out.get('hit'):
            clicked = 'mouse' if out.get('real') else 'js-click'
            if out.get('real'):
                _mouse(sock, cid, out['x'], out['y'])
            break
        time.sleep(BROWSER_TAB_FORM_POLL)
    res['method'] = 'combo' + (':' + clicked if clicked else '')
    got = str(_field(sock, cid, index, 'state').get('value') or '')
    res['got'] = got
    res['ok'] = str(pick).lower() in got.lower()
    if not res['ok']:
        chips = _field(sock, cid, index, 'chips', {'pick': str(pick)})
        res['ok'] = bool(chips.get('hit'))
        if res['ok']:
            res['got'] = chips.get('text', '')


def _click(sock, cid, index: int, payload: dict) -> str:
    """A click on a field/option: a real mouse, and on interception (sticky header,
    a duplicate on top) — a fallback `element.click()` in JS. The method — in the answer."""
    out = _field(sock, cid, index, 'click', payload)
    if out.get('real'):
        _mouse(sock, cid, out['x'], out['y'])
        return 'mouse'
    return 'js-click'


def _mouse(sock, cid, x: float, y: float) -> None:
    """A real mouse: move, press, release — that is how handlers react
    to which a programmatically sent event is not enough."""
    for p in ({'type': 'mouseMoved', 'x': x, 'y': y},
              {'type': 'mousePressed', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1},
              {'type': 'mouseReleased', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1}):
        _call(sock, next(cid), 'Input.dispatchMouseEvent', p)


def _type_chars(sock, cid, text: str) -> None:
    """Character-by-character typing: keyDown/char/keyUp per sign. Masks listen to keydown and
    type one sign at a time — whole pasted text is beyond their teeth."""
    for ch in str(text):
        _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'keyDown', 'key': ch})
        _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'char', 'text': ch})
        _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'keyUp', 'key': ch})


def _blur(sock, cid) -> None:
    """Tab — focus leaves, the field formats itself as on a real departure from it."""
    _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'keyDown', 'key': 'Tab', 'code': 'Tab',
                                                      'windowsVirtualKeyCode': 9, 'nativeVirtualKeyCode': 9})
    _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'keyUp', 'key': 'Tab', 'code': 'Tab',
                                                      'windowsVirtualKeyCode': 9, 'nativeVirtualKeyCode': 9})


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ('', '0', 'false', 'no', 'off', 'нет')


def _name(fld: dict) -> str:
    return str(fld.get('label') or fld.get('name') or fld.get('ph') or '?')


def _display(value) -> str:
    if isinstance(value, dict):
        return ', '.join(f'{k}: {v}' for k, v in value.items())
    return str(value)
