"""Recording a scenario behind a human: they work in a live window, we collect the steps.

Search: record a scenario behind a human, they work we collect steps, record browser actions into a scenario
Documentation: browser_view

The author-agent writes a scenario from a goal, and here is the reverse path: a person shows
with their hands what to do and gets a ready draft. This is the cheapest way
to describe a walkthrough that is hard to explain in words — an inconspicuous button, the order
of fields, an intermediate page.

The listeners live on the page itself (`add_init_script` + `expose_binding`): only
there one can see which element took the click and what ended up in the field. Neither can
be derived from a CDP mouse event — that one has coordinates only.

Playwright can remove neither the binding nor the init script. So they are installed
once per session, and a Python-side flag decides "recording or not": the page
sends events always, we simply drop the extra ones.

The selector is computed by the same code as the snapshot's (`browser_selector`): a step
recorded behind a human and a step written by an agent from a snapshot must address
the element identically — otherwise one scenario would be fixed two ways.
"""

import asyncio
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_api import browser_api_auth
from clacoto_tools.browser.browser_pool import browser_pool_pages, browser_pool_session_get
from clacoto_tools.browser.scenario.browser_scenario import BROWSER_SCENARIO_STEP_LIMIT
from clacoto_tools.browser.browser_selector import BROWSER_SELECTOR_ONE_JS

router = APIRouter()

BROWSER_RECORD_BINDING = '__browserRecordEmit'
BROWSER_RECORD_SELECTOR_LIMIT = 500
BROWSER_RECORD_VALUE_LIMIT = 2000
BROWSER_RECORD_KEY_LIMIT = 50

# A password does not get into the scenario: scenarios lie in the database and are visible in the admin.
# A substitution takes its place — the value is substituted at the run from the key list.
BROWSER_RECORD_SECRET_VALUE = '{{password}}'

BROWSER_RECORD_ACTIONS = ('click', 'fill', 'select', 'press', 'goto')

# It is installed on every document of the session — including navigations and child windows.
BROWSER_RECORD_JS = """
(() => {
  // The flag is on the document, not on the window: a popup's `window` survives
  // navigation, a `document` does not. With the flag on `window` the script considered the window
  // armed and exited, while the listeners had stayed on the previous document
  // (usually on `about:blank`, where a popup starts) — and clicks in the child
  // tab were not recorded at all.
  if (document.__browserRecordOn) return;
  document.__browserRecordOn = true;

  const selectorOf = __SELECTOR_ONE__;

  // A click almost always lands on the innards of a button (span, svg, text), and the
  // scenario needs the control organ itself — from it the selector will also survive a markup edit.
  const INTERACTIVE = 'a,button,input,select,textarea,label,[role="button"],[role="link"],'
    + '[role="tab"],[role="menuitem"],[role="checkbox"],[role="radio"],[onclick]';

  // Checkboxes and buttons are not in this list: what changes for them is not the
  // value but the state, and it is exactly the click that repeats it, not a value substitution.
  const SKIP_TYPES = ['hidden', 'file', 'checkbox', 'radio', 'button', 'submit', 'reset', 'image'];
  const KEYS = ['Enter', 'Escape'];

  const last = new Map();
  const send = (step) => { try { window.__browserRecordEmit(step); } catch (e) {} };

  const fieldOf = (el) => {
    if (!el || !el.tagName) return null;
    const tag = el.tagName.toLowerCase();
    if (tag === 'textarea') return el;
    if (tag === 'input' && !SKIP_TYPES.includes((el.type || '').toLowerCase())) return el;
    return null;
  };

  const fillSend = (el) => {
    const sel = selectorOf(el);
    if (!sel) return;
    const value = el.value == null ? '' : String(el.value);
    if (last.get(sel) === value) return;
    last.set(sel, value);
    const secret = (el.type || '').toLowerCase() === 'password';
    send({action: 'fill', selector: sel, value: secret ? '__SECRET__' : value});
  };

  // Capture at the sinking phase: a page can stop the bubbling with its own handler,
  // and then the event would never reach us at all.
  document.addEventListener('click', (event) => {
    // `isTrusted` cuts off clicks the page made itself: a click on a label
    // substitutes a second click on the field, and an extra step would get into the scenario.
    if (!event.isTrusted) return;
    const target = event.target;
    if (!target || !target.closest) return;
    const sel = selectorOf(target.closest(INTERACTIVE) || target);
    // `detail` is the mouse click counter; for a click the browser made itself in response
    // to a key it equals zero. Python tells a form submission with Enter apart by it.
    if (sel) send({action: 'click', selector: sel, detail: event.detail});
  }, true);

  document.addEventListener('change', (event) => {
    const el = event.target;
    if (!el || !el.tagName) return;
    if (el.tagName.toLowerCase() === 'select') {
      const sel = selectorOf(el);
      if (sel) send({action: 'select', selector: sel, value: el.value == null ? '' : String(el.value)});
      return;
    }
    const field = fieldOf(el);
    if (field) fillSend(field);
  }, true);

  document.addEventListener('keydown', (event) => {
    if (!event.isTrusted || !KEYS.includes(event.key)) return;
    // Enter submits the form, and the `change` of the typed field will come only
    // after the press — and may not come at all if the page manages to leave. So the
    // field must be recorded right now, before the key step.
    const field = fieldOf(document.activeElement);
    if (field) fillSend(field);
    send({action: 'press', key: event.key});
  }, true);
})();
""".replace('__SELECTOR_ONE__', BROWSER_SELECTOR_ONE_JS).replace(
    '__SECRET__', BROWSER_RECORD_SECRET_VALUE)


class BrowserRecordStart(BaseModel):
    name: str = Field('', max_length=100, description='The future scenario name — for the recording journal')


@router.post('/browser/session/{session_id}/record/start', dependencies=browser_api_auth)
async def browser_record_start_post(session_id: str, data: BrowserRecordStart):
    """Turns action recording on in a session.

    Search: turn action recording on in a session, start recording browser actions, begin scenario recording
    """
    entry = _entry_get(session_id)

    try:
        await _listeners_install(entry)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f'could not turn recording on: {e}')

    entry['record'] = {
        'name': data.name,
        'started_at': time.time(),
        'start_url': entry['page'].url,
        'steps': [],
        'limit_hit': False,
    }
    logger_info(f'[browser] recording started: {session_id} ({data.name or "unnamed"})')

    return {'record': _record_info(entry['record'])}


@router.post('/browser/session/{session_id}/record/stop', dependencies=browser_api_auth)
async def browser_record_stop_post(session_id: str):
    """Stops the recording and hands out the collected steps.

    Search: stop recording and hand out collected steps, end scenario recording, stop and get the steps
    """
    entry = _entry_get(session_id)

    record = entry.pop('record', None)
    if record is None:
        raise HTTPException(status_code=409, detail='no recording was in progress')

    logger_info(f'[browser] recording stopped: {session_id}, steps {len(record["steps"])}')
    return {'record': _record_info(record, steps=True)}


@router.get('/browser/session/{session_id}/record', dependencies=browser_api_auth)
async def browser_record_get(session_id: str):
    """The recording state: whether it runs and how many steps piled up.

    Search: recording state running and step count, is recording on and how many steps, recording status
    """
    entry = _entry_get(session_id)
    record = entry.get('record')

    if record is None:
        return {'record': None}
    return {'record': _record_info(record, steps=True)}


def browser_record_goto(session_id: str, url: str):
    """Notes a navigation typed into the live window's address bar.

    Search: note a navigation typed in the address bar, record a manual navigation, capture a typed url

    Link navigations do not come here: the click already recorded them, and a `goto`
    next to it would only break the scenario — it would lead the page away before the click fired.
    """
    entry = browser_pool_session_get(session_id)
    if entry is None:
        return

    record = entry.get('record')
    if record is not None:
        _step_add(record, {'action': 'goto', 'url': url})


def _entry_get(session_id: str) -> dict:
    entry = browser_pool_session_get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail='session not found')
    return entry


async def _listeners_install(entry: dict):
    """Installs the binding and the init script — once per session.

    An init script reaches only new documents, so pages already opened are
    armed with a separate `evaluate`: recording must start where the person
    stands right now, not from the next navigation. There may be several pages — a
    site opens child windows, and the walkthrough is often shown exactly in them.
    """
    context = entry['context']
    session_id = entry['session_id']

    if not entry.get('record_installed'):
        def emit(source, step):
            _emit(session_id, step)

        await context.expose_binding(BROWSER_RECORD_BINDING, emit)
        await context.add_init_script(BROWSER_RECORD_JS)

        # A popup window does not get by with one init script: before it
        # runs there, the page already manages to accept clicks, and the person's
        # first actions in the new window are lost. The subscription catches the window up and arms it
        # explicitly — the same trick as the inspector's. Nothing can remove it, so it is
        # installed once per session.
        def on_page(page):
            asyncio.create_task(_page_arm(page))

        context.on('page', on_page)
        entry['record_installed'] = True

    # We arm all opened pages, not just the first: by the recording's start the session
    # may already have a popped-up child window, and the person shows the walkthrough exactly in
    # it. New windows will get the init script themselves.
    for page in browser_pool_pages(entry):
        try:
            await page.evaluate(BROWSER_RECORD_JS)
        except Exception as e:
            logger_info(f'[browser] recording: script did not install on page: {e}')


async def _page_arm(page) -> None:
    """Arms a popped-up window: waits for the document and installs the listeners.

    The script is guarded against a repeated run (`document.__browserRecordOn`), so
    colliding with the init script here is not scary — the second time it simply exits.
    """
    try:
        await page.wait_for_load_state('domcontentloaded')
        if not page.is_closed():
            await page.evaluate(BROWSER_RECORD_JS)
    except Exception as e:
        logger_info(f'[browser] recording: popup window did not arm: {e}')


def _emit(session_id: str, step):
    """An event from the page. The session may already be gone — the page lives its own life."""
    entry = browser_pool_session_get(session_id)
    if entry is None:
        return

    record = entry.get('record')
    if record is not None and isinstance(step, dict):
        _step_add(record, step)


def _step_add(record: dict, step: dict):
    """Puts a step into the recording, bringing it to the scenario schema."""
    keyboard_click = step.get('action') == 'click' and not step.get('detail')

    step = _step_clean(step)
    if step is None:
        return

    steps = record['steps']

    # Enter in a form the browser turns into a submit-button press — both the key
    # and the click on the button arrive. At the run that is already two actions: Enter leads
    # the page away, and the button has nowhere to be looked for next. We keep the click — it says
    # what exactly was pressed, and Enter is silent about that.
    if keyboard_click and steps and steps[-1].get('action') == 'press' \
            and steps[-1].get('key') == 'Enter':
        steps[-1] = step
        return

    # A person edits a field letter by letter, and sometimes returns to it: the scenario
    # must keep the final value, not a history of typing.
    if step['action'] == 'fill' and steps and steps[-1].get('action') == 'fill' \
            and steps[-1].get('selector') == step['selector']:
        steps[-1] = step
        return

    if len(steps) >= BROWSER_SCENARIO_STEP_LIMIT:
        record['limit_hit'] = True
        return

    steps.append(step)


def _step_clean(step: dict) -> dict | None:
    """Cuts the junk off the page: foreign fields, empty targets, values that are too long."""
    action = str(step.get('action') or '')
    if action not in BROWSER_RECORD_ACTIONS:
        return None

    clean = {'action': action}

    if action == 'goto':
        url = str(step.get('url') or '').strip()[:1000]
        if not url:
            return None
        clean['url'] = url
        return clean

    if action == 'press':
        key = str(step.get('key') or '').strip()[:BROWSER_RECORD_KEY_LIMIT]
        if not key:
            return None
        clean['key'] = key
        return clean

    selector = str(step.get('selector') or '').strip()[:BROWSER_RECORD_SELECTOR_LIMIT]
    if not selector:
        return None
    clean['selector'] = selector

    if action in ('fill', 'select'):
        # The scenario schema requires a non-empty value, and a field clearing comes
        # here as an empty string. Such a step is thrown out whole: otherwise one accidentally
        # erased field would crash the check and the whole recording with it.
        value = str(step.get('value') or '')[:BROWSER_RECORD_VALUE_LIMIT]
        if not value.strip():
            return None
        clean['value'] = value

    return clean


def _record_info(record: dict, steps: bool = False) -> dict:
    """The recording in a JSON-ready form.

    A navigation to the start address is appended as the first step: scenarios are run on
    a clean session, and without it one would start from about:blank.
    """
    info = {
        'name': record['name'],
        'start_url': record['start_url'],
        'step_count': len(record['steps']),
        'limit_hit': record['limit_hit'],
        'duration_sec': round(time.time() - record['started_at']),
    }

    if steps:
        out = list(record['steps'])
        start_url = record['start_url']
        if start_url.startswith(('http://', 'https://')) and (not out or out[0].get('action') != 'goto'):
            out.insert(0, {'action': 'goto', 'url': start_url})
        info['steps'] = out

    return info
