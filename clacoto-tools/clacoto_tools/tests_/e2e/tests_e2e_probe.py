"""One probe per page: steps, area rects and content checks at once.

Search: one probe per page collecting everything, steps rects and content checks together, e2e page measurement probe
Documentation: tests_e2e

The probe goes in **one** `web_drive_eval` call, not a call per area. The reason
is not speed: each call raises its own Chrome and opens the page anew,
that is, it would measure a DIFFERENT state of it. Two areas measured separately may not
agree with each other — and afterwards the layout will be investigated, not the measurement.

Order inside the probe: first steps (click a tab, wait), then measurements.
A step brings the page into the state the case is about; without it
the tab the page opened on would be checked.

There are four steps: `click`, `set`, `wait_for`, `wait`.

⚠⚠ `set` is about **forms**, and without it half the panel pages are unreachable:
selection there lives in `<select>`, and clicking the list does not change the value. The field
gets `input` and `change` as bubbles, because pages listen to different things:
one hangs a handler on `change`, the neighbour on `input`, and a step sending one
event would work every other time — every other page.

⚠ `set` has three kinds, and the choice between them is about what can be written
in the case honestly:

| Kind | When | Example |
|-----|-------|--------|
| `value` | the value is stable and explains itself | `value: mail` |
| `label` | the value is technical, the label human | `label: Acme` |
| `index` | order matters, not a specific option | `index: 0` |

`label` searches for an **occurrence**, not an exact match: labels carry counters and
badges ("Acme · 42"), and exact comparison would break on every digit.

⚠⚠ **`label` works even where there is no `<select>` anymore.** Selection in panels
moved from a dropdown to a tab strip: the node stayed the same and with the same
name, but inside it there are buttons, not `<option>`. `set` tells this apart itself —
no `options` means the choice is made by a **click** on the descendant with the needed label,
and `input`/`change` events are not sent then: the click pulls the page handler
itself, and an extra `change` on the container would find no listeners.

The price of the omission was measured 31.10.2026: two of three cases hung to timeout and
answered "the selector found no node" — about a card the run never reached,
because its own first step fell. A hundred and two seconds per case, and
not a word about the real cause.
`index` is needed for server lists — conversation, profile, node: there `value` holds
row numbers, and the case cannot know them; `index: 0` reads as "the first of
what came".

⚠⚠ There are two wait steps, and they are **not** the same. `wait_for` polls a condition
until it occurs — that is the one to use; `wait` just sleeps. Waiting
by time gives a floating test: on a busy machine the feed does not arrive in time, and
"no records" reads as "no errors" — a green test on an unchecked
page. And a floating test is worse than an absent one: it teaches not to look at
red. `wait` is left only for pauses with no observable sign
(animation), and there should be almost none of it in cases.

⚠ The probe catches its own falls and returns them in the `error` field of an area or
check. An exception from inside `Runtime.evaluate` would zero the whole answer, and
a single dead selector would erase the measurements of all other areas.
"""

import json

from clacoto_tools.web_.web_drive import web_drive_eval

# Budget reserve beyond what the case asks with its steps: for measurements, the frame and
# for the panel page fetching data by requests.
#
# ⚠⚠ This is a RESERVE, not a ceiling. The ceiling is computed by `tests_e2e_probe_budget` —
# the sum of all step `timeout`s plus this reserve. While it was fixed, a case
# with a 30 s wait was cut at the 25th second: the probe did not manage to answer, and
# the row got `error` instead of a verdict. From outside it looked like a browser
# failure, not like "the case asks more than it was given".
TESTS_E2E_PROBE_WAIT = 20000


def tests_e2e_probe(url: str, case: dict, size: tuple, shot: str = '',
                    chrome: str = '') -> dict:
    """Take from the page everything the case needs: frame, areas and checks.

    Search: take everything the case needs from the page, run the probe in the browser, frame areas and checks of one page

    Args:
        url: live page address (a panel copy — `uvicorn_mirror`).
        case: the case (`tests_e2e_case_load`).
        size: (width, height) of the viewport.
        shot: where to put the frame; empty — no frame taken.
        chrome: browser binary path; empty — `web_shot` search.

    Returns:
        dict: `viewport`, `scroll`, `areas` (by selector), `checks` (by name),
        `steps` (which steps failed), `console` — page console lines.

    Raises:
        RuntimeError: the page did not open or Chrome did not answer — this is
            a run `error`, not a test failure.

    ⚠⚠ The frame is taken HERE, by the same run, not by a separate `web_shot` call.
    A separate call is a second Chrome launch and a second page load, that
    is, a frame of **a different state of it**: the case clicks the "Error" tab, but
    the shot keeps the one the page opened on. Caught by eye on the very first
    real case — the numbers were right then, and the trouble was visible only
    in the frame.
    """
    answer = web_drive_eval(url, tests_e2e_probe_js(case), size=size,
                            wait_ms=tests_e2e_probe_budget(case), shot=shot,
                            chrome=chrome)
    seen = answer.get('value') or {}
    seen['console'] = [str(line) for line in (answer.get('console') or [])]
    return seen


def tests_e2e_probe_budget(case: dict) -> int:
    """How much time to give the probe: the sum of case waits plus reserve.

    Search: time budget for the probe, sum of case waits plus reserve, how long the probe may run

    Args:
        case: the case (or its side) — step `timeout`s are read.

    Returns:
        int: ceiling in milliseconds.

    ⚠⚠ Computed from the case, not taken as a constant. A step has the right to wait as long
    as written — that is its contract with the page; a probe cutting such a wait
    short writes `error` into the row, and from outside it reads as a browser
    failure, not as "given less than asked". Caught in prod: a step with
    `timeout: 30000` was cut at the 25th second of the constant budget.

    ⚠ `wait` (which just sleeps) counts too: it eats time just the same.
    """
    asked = 0
    for step in (case.get('steps') or []):
        if not isinstance(step, dict):
            continue
        if step.get('wait_for'):
            asked += int(step.get('timeout') or 15000)
        if step.get('wait'):
            asked += int(step.get('wait') or 0)

    return int(asked + TESTS_E2E_PROBE_WAIT)


def tests_e2e_probe_js(case: dict) -> str:
    """Probe body for the case: steps, area measurement, content checks.

    Search: probe script body for the case, js that measures areas and checks, assembled probe for the page
    """
    selectors = [area['selector'] for area in case.get('areas') or []]
    checks = [{'name': one['name'], 'js': one['js']}
              for one in (case.get('checks') or []) if one.get('js')]

    return _TESTS_E2E_PROBE_BODY % {
        'steps': json.dumps(case.get('steps') or [], ensure_ascii=False),
        'selectors': json.dumps(selectors, ensure_ascii=False),
        'checks': json.dumps(checks, ensure_ascii=False),
    }


# ⚠ The check runs via `new Function`, not `eval`: the body comes from
# project YAML as **a function body with return**, and `eval` will not accept such text.
# This is not a hole: the case lies in the repository next to the code and is edited like
# code — no foreign text comes here.
_TESTS_E2E_PROBE_BODY = """
const steps = %(steps)s;
const selectors = %(selectors)s;
const checks = %(checks)s;
const out = {viewport: 0, scroll: 0, areas: {}, checks: {}, steps: []};

const nap = ms => new Promise(res => setTimeout(res, ms));

// Wait for a CHANGE, not time: the condition is polled until it becomes true.
const until = async (body, ms) => {
  const fn = new Function('return (async () => {' + body + '})()');
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if (await fn()) return true; } catch (err) { /* the page is still drawing */ }
    await nap(150);
  }
  return false;
};

for (const step of steps) {
  try {
    if (step.click) {
      const node = document.querySelector(step.click);
      if (!node) { out.steps.push({step: 'click ' + step.click, error: 'no node'}); continue; }
      node.click();
      await nap(300);
    }
    if (step.set) {
      const node = document.querySelector(step.set);
      if (!node) { out.steps.push({step: 'set ' + step.set, error: 'no node'}); continue; }

      if (step.label !== undefined && step.label !== null) {
        // Option by LABEL: in `value` such lists carry a technical number
        // (site, row, node id), one per installation, while the label is human
        // and readable in the case. Match by occurrence, not exact: the label
        // carries counters and badges ("Acme · 42").
        const want = String(step.label);
        const options = [...(node.options || [])];

        if (!options.length) {
          // ⚠⚠ The node pretends to be a list but is not: tabs,
          // toggle buttons, tiles. Then the choice is a CLICK on the descendant
          // with the needed label, not `selectedIndex`.
          //
          // The kind order is not accidental: first what is really clicked
          // (`button`, `[role=tab]`, a link, a list row). The container of such
          // a choice usually carries counters and badges as its own nodes, and if they
          // got into the candidate list earlier — the click would go into a badge.
          const kids = [...node.querySelectorAll(
            'button, [role="tab"], a, li')];
          const hit = kids.find(k => (k.textContent || '').includes(want));
          if (!hit) {
            out.steps.push({step: 'set ' + step.set,
                            error: 'label "' + want + '" is neither in the list, '
                                   + 'nor among the node tabs'});
            continue;
          }
          hit.click();
          await nap(300);
          continue;
        }

        const found = options.findIndex(o => (o.textContent || '').includes(want));
        if (found < 0) {
          out.steps.push({step: 'set ' + step.set,
                          error: 'no option with label "' + want + '" in the list'});
          continue;
        }
        node.selectedIndex = found;
      } else if (step.index !== undefined && step.index !== null) {
        // Option by count — for lists that came from the server: their values
        // are row numbers, and the case cannot know them.
        const options = node.options || [];
        if (!options.length) {
          out.steps.push({step: 'set ' + step.set, error: 'the list is empty: nothing to choose from'});
          continue;
        }
        const at = Number(step.index) || 0;
        if (at >= options.length) {
          out.steps.push({step: 'set ' + step.set,
                          error: options.length + ' options, but requesting #' + (at + 1)});
          continue;
        }
        node.selectedIndex = at;
      } else {
        node.value = String(step.value === undefined ? '' : step.value);
        // Set a value absent from the list — the browser silently leaves
        // it empty, and further the case would measure the wrong selection. Say it directly.
        if (node.options && node.selectedIndex < 0) {
          out.steps.push({step: 'set ' + step.set,
                          error: 'no option "' + step.value + '" in the list'});
          continue;
        }
      }

      // Both events and both as bubbles: pages listen to different things — see ⚠⚠ in the header.
      node.dispatchEvent(new Event('input', {bubbles: true}));
      node.dispatchEvent(new Event('change', {bubbles: true}));
      await nap(300);
    }
    if (step.wait_for) {
      const ok = await until(step.wait_for, Number(step.timeout) || 15000);
      if (!ok) out.steps.push({step: 'wait_for', error: 'the condition did not occur within the allotted time'});
    }
    if (step.wait) await nap(Number(step.wait) || 0);
  } catch (err) {
    out.steps.push({step: JSON.stringify(step), error: String(err)});
  }
}

out.viewport = innerWidth;
out.scroll = document.documentElement.scrollWidth;

selectors.forEach(function (sel) {
  try {
    const e = document.querySelector(sel);
    if (!e) { out.areas[sel] = null; return; }
    const r = e.getBoundingClientRect();
    out.areas[sel] = {
      x: Math.round(r.x), y: Math.round(r.y),
      w: Math.round(r.width), h: Math.round(r.height),
      clipped: e.scrollWidth > e.clientWidth + 1,
      over: e.scrollWidth - e.clientWidth,
      text: (e.textContent || '').trim().length
    };
  } catch (err) {
    out.areas[sel] = null;
  }
});

for (const check of checks) {
  try {
    const value = await (new Function('return (async () => {' + check.js + '})()'))();
    out.checks[check.name] = {value: Number(value)};
  } catch (err) {
    out.checks[check.name] = {error: String(err)};
  }
}

return out;
"""
