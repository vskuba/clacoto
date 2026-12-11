"""Формы живого Chrome: прочитать поля открытой вкладки и заполнить их, не уходя со страницы.

Случай, ради которого модуль: человек сам вошёл в Upwork / Toptal / Lemon.io / LinkedIn
(Chrome с `--remote-debugging-port`, профиль `~/.freelanceai-chrome`), и нужно посмотреть
или заполнить форму на JS-странице. Обычный `page.goto` сюда не годится: переход сбрасывает
форму и иногда зовёт повторную проверку входа. Здесь — один target одной вкладки, голый
CDP по websocket (тот же путь, что `browser_tab_read`), без Playwright.

Что было задокументировано живой практикой и учито здесь:

* подписи полей приходилось каждый раз вытаскивать ad-hoc JS — теперь порядок разбора
  зашит (`<label for>` → обёртка → aria → заголовок рядом → placeholder);
* отмеченный radio читался из текста страницы неверно: пометка шла раньше подписи, —
  теперь radio-группа отдаётся ОДНОЙ строкой с явным `(•)` у выбранного;
* поля с денежной маской игнорируют установку `value` — после несовпадения чтения поле
  очищают и печатают посимвольно настоящими клавиатурными событиями;
* combobox с автоподсказками: напечатать текст, дождаться видимого варианта, кликнуть;
* визуально скрытые radio/checkbox: клик по самому input не действует, действует клик
  по его `label` — клики идут по label настоящими мышиными событиями;
* липкие шапки перехватывают клик: перед событием проверяется `elementFromPoint`, при
  перехвате — запасной клик в JS;
* «Отправить» не нажимается никогда: денежных полей форма отдаёт список отдельно,
    отправляет человек.

```bash
PYTHONPATH=.clacoto/core python -m browser_.browser_tab form upwork
PYTHONPATH=.clacoto/core python -m browser_.browser_tab fill upwork "Hourly rate=25" \
    --json '{"Client": {"type": "Acme", "pick": "Acme Inc"}}'
```
"""
import itertools
import json
import re
import time

from adb_.adb_ws import adb_ws_open
from browser_.browser_tab import (BROWSER_TAB_CDP, BROWSER_TAB_TIMEOUT, _call,
                                  browser_tab_find)

# Разбор формы внутри страницы: Python не видит, что из разметки реально на экране.
# Каждый найденный контроль получает index; сами элементы остаются в `window.__DSH_TAB_FORM`
# — по ним дальше бьют точечные вызовы `BROWSER_TAB_FIELD_JS`.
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

  // Подпись варианта radio/checkbox: label, aria, а на кастомных виджетах — текст
  // рядом с input (там label без for и aria ничего не обещают).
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

  // combobox: роль на обёртке, редактируемый input внутри — работать надо с input'ом.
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
      // Подпись группы — вопрос («Pizza Size»), а не первый вариант («Small»): legend
      // fieldset'а или подпись [role=radiogroup]; без них — что нашёл labelOf.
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
    // Поле не видно — но скрытый radio/checkbox с видимым label остаётся: именно так
    // устроены кастомные переключатели, и именно их клик по input не берёт.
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

# Точечное действие с полем по индексу из разбора. Элементы берутся из `window.__DSH_TAB_FORM`:
# повторный обход DOM мог бы разъехаться с index'ами, а ссылка на узел — нет.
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
    // Цель клика — label, а не input: скрытые radio/checkbox на клик по себе не
    // реагируют вовсе (так устроены кастомные виджеты).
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
    tgt.click();  // перехватили (липкая шапка, дубликат) — клик в JS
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
      if (area < bestArea) { best = o; bestArea = area; }  // берём самый мелкий — внутренний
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

# Знаки денежных полей: подписи и значения, которые стоит перечитать человеку
# перед отправкой. Слова латиницей намеренно — формы этих сайтов по-английски.
BROWSER_TAB_FORM_MONEY = re.compile(r'[$€]|\b(connects?|rate|bid|price|amount|budget)\b', re.I)

BROWSER_TAB_FORM_COMBOWAIT = 3.0    # секунд на всплывание варианта в autocomplete
BROWSER_TAB_FORM_POLL = 0.2


class _Lost(Exception):
    """Поле пропало со страницы между разбором и действием — нужен переразбор."""


def browser_tab_form(match: str, cdp: str = BROWSER_TAB_CDP, root: str = 'body') -> dict:
    """
    Прочитать форму открытой вкладки: поля с подписями, значения, radio-группы, кнопки.

    Ищут словами: посмотреть поля формы в открытой вкладке chrome; прочитать форму
    на странице где я залогинен; какие radio выбраны в форме; найти input'ы формы
    через cdp; что за поля на странице апворка.

    Один `Runtime.evaluate`: видимость и подписи знает только браузер. Radio одной
    группы складываются в ОДНУ строку `type='radio-group'` с `choices` — по тексту
    страницы отмеченный вариант читался неверно (пометка шла раньше подписи).
    Денежные поля (`BROWSER_TAB_FORM_MONEY` в подписи/значении) возвращаются отдельно
    в `money_fields`: их сверяет человек, отправка его руками.

    Args:
        match: кусок адреса или заголовка вкладки.
        cdp: адрес отладочного порта Chrome.
        root: корень разбора (`main` — без меню и подвала).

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
    Заполнить форму в открытой вкладке живого Chrome; «Отправить» не нажимает никогда.

    Ищут словами: заполнить форму в открытой вкладке chrome; ввести текст в поле
    формы через cdp; выбрать вариант radio в открытой вкладке; заполнить поле с
    денежной маской; выбрать значение в combobox с автоподсказками на js-странице;
    поставить галочку в форме логина.

    Ключи `values` — подписи полей (регистронезависимое подстроковое совпадение с
    label, name, placeholder или aria-label); не нашлось или неоднозначно — `ok=False`
    со списком кандидатов, угадывать нечем. Стратегия по типу поля: текстовые —
    focus + выделение + `Input.insertText`, а если чтение не совпало (маски ввода) —
    очистка и посимвольный набор настоящими клавиатурными событиями, затем Tab;
    select — установка по тексту/значению варианта с событиями input/change; radio —
    клик настоящими мышью по label варианта; checkbox — клик, только если состояние
    отличается; combobox (или значение `{'type': ..., 'pick': ...}`) — напечатать,
    дождаться видимого варианта (до 3 с), кликнуть, проверить значение или чип.

    ⚠ Кнопок не нажимает вовсе: проверка и отправка — человек.

    Args:
        match: кусок адреса или заголовка вкладки.
        values: {подпись: значение}; для comboboxа — {'type': 'печатать', 'pick': 'выбрать'}.
        cdp: адрес отладочного порта Chrome.

    Returns:
        list: по одному `{'key', 'label', 'wanted', 'got', 'ok', 'method'}` на поле
        (плюс `error` и `candidates` при промахе поиска поля).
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
                # Переразбор: страница перерисовала поле (SPA), ссылки протухли.
                fields = _scan(sock, cid)
                try:
                    results.append(_fill_one(sock, cid, fields, key, want))
                except _Lost:
                    results.append({'key': key, 'label': '', 'wanted': _display(want),
                                    'got': '', 'ok': False, 'method': '',
                                    'error': 'поле исчезло со страницы'})
        return results
    finally:
        sock.close()


def _js(sock, call_id: int, js: str, args: list) -> dict:
    """JS-функция в странице; значение целиком. Без `found` в ответе поле потеряно."""
    value = _call(sock, call_id, 'Runtime.evaluate', {
        'expression': f'({js})({json.dumps(args)})', 'returnByValue': True})
    return (value.get('result') or {}).get('value') or {}


def _scan(sock, cid) -> list:
    """Разбор формы; заодно наполняет `window.__DSH_TAB_FORM` для точечных действий."""
    return _js(sock, next(cid), BROWSER_TAB_FORM_JS, ['body']).get('fields') or []


def _field(sock, cid, index: int, mode: str, payload: dict = None) -> dict:
    out = _js(sock, next(cid), BROWSER_TAB_FIELD_JS, [index, mode, payload or {}])
    if not out.get('found'):
        raise _Lost(f'поле {index} пропало')
    return out


def _fill_one(sock, cid, fields: list, key: str, want) -> dict:
    res = {'key': key, 'label': '', 'wanted': _display(want), 'got': '', 'ok': False, 'method': ''}
    hits = _match(fields, key)
    if len(hits) != 1:
        res['error'] = ('неоднозначно: ' if len(hits) > 1 else 'не найдено поля; ')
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
    """Поля, чьи label/name/ph/aria содержат ключ (регистронезависимо); точное совпадение — в приоритет."""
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
        # Маска ввода (деньги, карты): вставленный текст она перевирает, посимвольный
        # набор с keydown/keyup проходит — браузер видит обычную печать.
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
        res['error'] = 'нет такого варианта'
        res['candidates'] = out.get('options') or []


def _do_radio(sock, cid, fld: dict, want, res: dict) -> None:
    choices = fld.get('choices') or []
    needle = str(want).strip().lower()
    j = next((i for i, c in enumerate(choices)
              if needle and (needle in c['label'].lower() or c['label'].lower() in needle)), None)
    if j is None:
        res['error'] = 'нет такого варианта'
        res['candidates'] = [c['label'] for c in choices]
        return
    if choices[j].get('checked'):
        res.update(got=choices[j]['label'], ok=True, method='already')
        return
    # Клик идёт по label варианта: скрытый input на клик по себе не реагирует.
    res['method'] = _click(sock, cid, fld['index'], {'choice': j})
    after = _field(sock, cid, fld['index'], 'state')
    chosen = next((c['label'] for c in after.get('choices') or [] if c['checked']), '')
    res['got'] = chosen
    res['ok'] = chosen.lower() == choices[j]['label'].lower()


def _do_check(sock, cid, fld: dict, want, res: dict) -> None:
    want_checked = _as_bool(want)
    index = fld['index']
    if bool(_field(sock, cid, index, 'state').get('checked')) == want_checked:
        res.update(got='да' if want_checked else 'нет', ok=True, method='already')
        return
    res['method'] = _click(sock, cid, index, {})
    after = bool(_field(sock, cid, index, 'state').get('checked'))
    res.update(got='да' if after else 'нет', ok=after == want_checked, method=res['method'])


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
    """Клик по полю/варианту: настоящая мышь, а при перехвате (липкая шапка,
    дубликат поверх) — запасной `element.click()` в JS. Метод — в ответ."""
    out = _field(sock, cid, index, 'click', payload)
    if out.get('real'):
        _mouse(sock, cid, out['x'], out['y'])
        return 'mouse'
    return 'js-click'


def _mouse(sock, cid, x: float, y: float) -> None:
    """Настоящая мышь: наведение, нажатие, отпускание — так реагируют обработчики,
    которым мало программно-посланного события."""
    for p in ({'type': 'mouseMoved', 'x': x, 'y': y},
              {'type': 'mousePressed', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1},
              {'type': 'mouseReleased', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1}):
        _call(sock, next(cid), 'Input.dispatchMouseEvent', p)


def _type_chars(sock, cid, text: str) -> None:
    """Посимвольный набор: keyDown/char/keyUp на знак. Маски слушают keydown и
    печатают по одному знаку — вставка целиком им не по зубам."""
    for ch in str(text):
        _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'keyDown', 'key': ch})
        _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'char', 'text': ch})
        _call(sock, next(cid), 'Input.dispatchKeyEvent', {'type': 'keyUp', 'key': ch})


def _blur(sock, cid) -> None:
    """Tab — фокус уходит, поле форматирует себя как при настоящом уходе из него."""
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
