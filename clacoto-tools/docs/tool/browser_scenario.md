# browser_scenario — deterministic steps, stored runs and their trace

> A scenario is a sequence of deterministic actions on a page. Every selector matches exactly one element, waits have explicit signs, and the run returns a trace even when a step fails.

Search: define a browser scenario, run stored scenario steps, edit scenario steps by number, read a scenario run trace, collect rows from a page

## 1. Purpose

`browser_scenario` is the schema and the runner. `browser_scenario` defines steps and variable substitution, `browser_scenario_step` performs one action, `browser_scenario_run` executes in the container, `browser_scenario_store` saves scenarios and their journal, `browser_scenario_edit` edits steps by number, `browser_scenario_rows` collects list rows, `browser_scenario_trace` renders a run and `browser_scenario_mask` hides secrets in everything that leaves.

Use it for a run that must be repeated, reviewed and compared. A one-off redirect check belongs to `browser_flow`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.scenario.browser_scenario_edit 42 --show
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.scenario.browser_scenario_edit 42 --set 3 '{"selector":"#checkout"}'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.scenario.browser_scenario_trace 128
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.scenario.browser_scenario_trace --scenario 42 --json
```

`--insert N JSON`, `--rm N` and `--move N TO` edit the list; step numbers start at one. The trace CLI takes a run id or `--scenario` for its last run.

From Python:

```python
from browser_.scenario.browser_scenario_run import browser_scenario_run
from browser_.scenario.browser_scenario import BrowserScenario, browser_scenario_pace

scenario = BrowserScenario(name='checkout', steps=steps)
result = await browser_scenario_run(scenario, session_id='', variables={}, secrets={})
paced = browser_scenario_pace(steps, 400, 1800)
```

## 3. How it works

A step has `action`, `selector`, `value`, `timeout_ms` (default 10 s), `optional`, `submit`, `shot`, `shot_selector` and `fields`; the action list is closed: navigation (`goto`, `wait_url`), input (`click`, `hover`, `fill`, `type`, `press`, `select`), waiting (`wait_for`, `wait_ms`, `wait_stable`, `wait_text`, `wait_turnstile`), scrolling (`scroll`), files (`upload`, `download`), collection (`extract`, `extract_rows`, `read_text`), checks (`assert_text`) and observation (`net_watch`, `net_dump`, `console_watch`, `console_dump`). A step also has `submit`, the marker of the last irreversible action. The first failed step stops the run unless the step is `optional`.

`click` with `value="x,y"` hits a point inside the element by real mouse coordinates, which reaches a control in a cross-domain frame or shadow root that a selector click cannot; the coordinates are pixels from the element's top-left corner and may be negative. The point is checked against the viewport, the element is scrolled into view if needed, and the trace records the final hit coordinates; a cookie banner over the widget will take that click. `submit` marks the irreversible step; `browser_scenario_split` divides the steps at the FIRST `submit` (everything after it is also submit) while keeping one scenario. `browser_scenario_stages` divides by `shot`: each stage is `(steps, signature, selector)`, the selector is what to shoot in the frame (empty means the whole page), and a scenario without `shot` is one stage with an empty signature. The rehearsal is the scenario without its submit tail.

`browser_scenario_pace` inserts randomized `wait_ms` steps between actions. The spread is mandatory: an even 800 ms rhythm is as visible as no pause. There is no pause before the first step. A pause is not inserted before or after a step whose action is in `BROWSER_SCENARIO_PACE_SKIP` (`wait_ms`, `wait_for`, `wait_stable`); `wait_url` and `wait_text` are not in the list and keep their human delay. Inserted pauses are marked `optional`. Both limits at zero mean no pauses, which is right for debugging and reconnaissance. Pauses are steps rather than executor sleep because every container version understands `wait_ms`, the trace shows them, and stage splitting keeps them with their steps.

Waits are by sign, not by clock: `wait_for` waits for a selector, `wait_stable` counts DOM changes over the whole document and ends after `quiet_ms` (500 ms by default), `wait_text` waits for a substring under an optional `selector`, and network idle covers a continuously rendering page. Failing to reach quiet is not a step failure: a page with an animation never calms, and the trace records what the wait saw. `wait_text` matches a substring, so `total` also matches `subtotal` and `100` matches `1000`; wait for a complete phrase or an order number. `wait_for` is the main way to wait for a block.

`read_text` takes `selector` and `name`; it returns the page's visible text (form fields as bracketed values, password masked) under that name, capped at 8000 characters. `extract` takes `selector`, `name` and an optional `value`; it returns the text of every match joined by newlines, or an attribute when `value` starts with `@` (`@value` reads a field's current value, not the markup attribute). `extract_rows` takes `selector` and `name` plus `fields`, a list of field specs with a relative `selector`, optional `attribute`, `mandatory` and nested `fields`; it returns one dict per row. A missing field becomes an empty string and the row remains unless the field is `mandatory`. Rows keep DOM order, so sort by a value from the row when the page sorts itself.

`upload` takes `selector` and `value` (a path, or a comma-separated list of paths), and the file is read inside the browser container; a path from the person's machine does not exist there. Use a path inside the container, a `data:` URI in `value`, or a public URL. `download` clicks `selector`, saves the file under `BROWSER_FILE_DIR` (default `/tmp/browser_download`) and returns a trace string with the container path and size; pass that path to `upload`. `scroll` takes a signed pixel count in `value` and wheels the page by that amount (positive down, negative up); it has no direction or selector. `select` matches the option `value` first, then visible text; wait for a JS-loaded list before selecting. `press` takes a key name (`Enter`, `Tab`, `Escape`, `ArrowDown`, `Control+a`, `Space`) or a single character such as `a` or `1`. `type` fires a handler on every keystroke, which a masked field needs; `fill` sets the value at once.

`net_watch` records requests from the moment it is enabled, per session, and resets the capture; `net_dump` returns the rows with an optional URL filter and does not clear them. `console_watch` and `console_dump` follow the same rule: watching resets, dumping does not. Watch before `goto` or the document and first resources are missed. `assert_text` checks that `value` is a substring of the selected element's text and fails the step with what was expected and what is there; because the run stops, the following steps do not run. `goto` requires a URL in `url`; the address is passed as written, with no scheme added.

`browser_scenario_run` returns `{'frames', 'frame_steps', 'status', 'session_id', 'session_kept', 'url', 'step_no', 'error', 'steps', 'extract', 'duration_ms'}`. Frames are `data:` strings and `frame_steps` names the step of each; the steps list carries one record per step with `index`, `action`, `target`, `name`, `ok`, `optional`, `error`, `value`, `data` and `ms` (the duration of that step). The whole run is `duration_ms`; a leader that runs a scenario in several trips records the whole work with `browser_scenario_total(run_id, total_ms)` without touching `duration_ms`. `wait_ms` is an ordinary step: it appears in the trace, counts in the timeout and the pace marks it `optional` so a pause never drops the run; a `wait_ms` above 10 s is a sign that a sign-based wait is needed. The schema is shared and pulls in neither Playwright nor a database; the executor and the save-time checker read the same copy.

`browser_scenario_rows_collect` ties each field to its row by markup, not by parallel lists. `browser_scenario_save` checks the steps against the shared schema; `browser_scenario_run` returns the trace to the caller, and `browser_scenario_store` writes the journal and film. Every trace, error and collected value passes `browser_scenario_mask`.

## 4. Known problems

- **A selector must match one element.** Strict mode treats two matches as an error; Playwright would click the first and the scenario would work by accident. An index selector is fragile and is never generated.
- **A wait for “finished” lies.** Use `wait_stable`, network idle or `wait_text`; a fixed `wait_ms` is wrong on both fast and slow pages. `wait_stable` watches the whole document and never calms on a page with a live clock or continuous animation; a timeout is not a step failure, and the trace records what it saw.
- **`extract` returns a string, not a found/value pair.** A missing element gives an empty string, so a caller that must tell absence from emptiness uses `extract_rows` with `mandatory` or checks the selector separately.
- **`extract_rows` keeps a row with a missing field as an empty string.** A field marked `mandatory` drops the row instead. Do not rely on a stable row order; sort by a value from the row. A wait inside a row multiplies by the number of rows.
- **`upload` reads a path inside the browser container.** A file from the person's machine must be a container path, a `data:` URI or a URL; `download` returns a container path under `BROWSER_FILE_DIR`.
- **`read_text` returns the visible page text.** It takes no attribute; for an attribute use `extract` with a `value` starting with `@`.
- **A password must not be stored in the scenario.** Pass it in `secrets`; the step is journaled before substitution as `{{password}}`.
- **An inserted pause is a step.** It is visible in the trace and costs a trip when a project runs one step per request; use `browser_scenario_pace` instead of hand-written pauses. A pace on top of a scenario's own waits creates chains of pauses.
- **A run is not a session keeper.** `keep_session=False` closes the temporary session; an open session must be closed by the caller.
- **The container does not store scenarios.** The database and the journal live in the project; the container only executes and returns the trace.
- **A click at a point reaches what is under the cursor.** A cookie banner or overlay placed over the widget takes the hit, not the widget; check the trace coordinates.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          29264ccf
browser_scenario 7fb18f27  unverified
browser_scenario_edit b813c8c5  unverified
browser_scenario_mask aaafb7bf  unverified
browser_scenario_rows 817912bd  unverified
browser_scenario_run fbfdfaa3  unverified
browser_scenario_step 79d5fc28  unverified
browser_scenario_store 0fd61f61  unverified
browser_scenario_trace 99c767c0  unverified
-->
