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

`--insert N JSON`, `--rm N` and `--move N TO` edit the list; step numbers start at one. Operations apply in a fixed order — all `--set`, then all `--insert`, then `--rm`, then `--move` — not in the order typed on the command line. `--set` merges the given fields into step N, it does not replace the step, and it refuses a field the step shape does not have; `--insert` needs a whole step with a registered `action`. `--show` prints the table and writes nothing; not a single operation exits with 2. The trace CLI takes a run id or `--scenario` for its last run, and raises `KeyError` when there is no such run.

From Python:

```python
from clacoto_tools.browser.scenario.browser_scenario_run import browser_scenario_run
from clacoto_tools.browser.scenario.browser_scenario import BrowserScenario, browser_scenario_pace

scenario = BrowserScenario(name='checkout', steps=steps)
result = await browser_scenario_run(scenario, session_id='', variables={}, secrets={})
paced = browser_scenario_pace(steps, 400, 1800)
```

## 3. How it works

A step has `action`, `selector`, `value`, `timeout_ms` (default 10 s), `optional`, `submit`, `shot`, `shot_selector` and `fields`; the action list is closed: navigation (`goto`, `wait_url`), input (`click`, `hover`, `fill`, `type`, `press`, `select`), waiting (`wait_for`, `wait_ms`, `wait_stable`, `wait_text`, `wait_turnstile`), scrolling (`scroll`), files (`upload`, `download`), collection (`extract`, `extract_rows`, `read_text`), checks (`assert_text`) and observation (`net_watch`, `net_dump`, `console_watch`, `console_dump`). A step also has `submit`, the marker of the last irreversible action. The first failed step stops the run unless the step is `optional` — and an `optional` step that failed still reads `ok: true` in the trace, with its `error` filled. A scenario is 1 to 100 steps, a step timeout is 100 ms to 120 s, a variable name is letters, digits and an underscore. The schema also refuses a non-numeric `value` at `wait_ms` and `scroll` (a leading minus is allowed), a non-numeric `wait_stable` value, `fields` on any action but `extract_rows`, and field nesting deeper than three levels. `device` — `any`, `desktop` or `mobile` — says whom to give the scenario to and steers nothing: the container executes what it is given in whatever window.

`click` with `value="x,y"` hits a point inside the element by real mouse coordinates, which reaches a control in a cross-domain frame or shadow root that a selector click cannot; the coordinates are pixels from the element's top-left corner and may be negative. The point is checked against the viewport, the element is scrolled into view if needed, and the trace records the final hit coordinates; a cookie banner over the widget will take that click. `submit` marks the irreversible step; `browser_scenario_split` divides the steps at the FIRST `submit` (everything after it is also submit) while keeping one scenario. `browser_scenario_stages` divides by `shot`: each stage is `(steps, signature, selector)`, the selector is what to shoot in the frame (empty means the whole page), and a scenario without `shot` is one stage with an empty signature. The rehearsal is the scenario without its submit tail.

`browser_scenario_pace` inserts randomized `wait_ms` steps between actions. The spread is mandatory: an even 800 ms rhythm is as visible as no pause. There is no pause before the first step. A pause is not inserted before or after a step whose action is in `BROWSER_SCENARIO_PACE_SKIP` (`wait_ms`, `wait_for`, `wait_stable`); `wait_url` and `wait_text` are not in the list and keep their human delay. Inserted pauses are marked `optional`. Both limits at zero mean no pauses, which is right for debugging and reconnaissance. Pauses are steps rather than executor sleep because every container version understands `wait_ms`, the trace shows them, and stage splitting keeps them with their steps.

Waits are by sign, not by clock: `wait_for` waits for a selector — for the node to be attached to the DOM, not to be visible, which is why it catches a hidden input, `wait_stable` counts DOM changes over the whole document through a mutation observer polled every 50 ms and ends after `quiet_ms` (500 ms by default), `wait_text` waits for a substring under an optional `selector`. There is no network-idle step: `browser_wait_network_idle` is a helper for the code around a scenario, not an action, so inside a scenario the sign is a selector, a calm DOM, a text or a URL. Failing to reach quiet is not a step failure: a page with an animation never calms, and the trace records what the wait saw. `wait_ms` runs as `min(value, timeout_ms)`, so a 30 s pause on a step with the default 10 s timeout sleeps 10 s, and `wait_url` matches a URL glob, not a substring. `wait_text` matches a substring, so `total` also matches `subtotal` and `100` matches `1000`; wait for a complete phrase or an order number. `wait_for` is the main way to wait for a block.

`read_text` takes `selector` and `name`; it returns the page's visible text (form fields as bracketed values, password masked) under that name, capped at 8000 characters. `extract` takes `selector`, `name` and an optional `value`; it returns the text of every match joined by newlines, or an attribute when `value` starts with `@` (`@value` reads a field's current value, not the markup attribute). `extract_rows` takes `selector` and `name` plus `fields`, a list of field specs with a relative `selector`, optional `attribute`, `mandatory` and nested `fields`; it returns one dict per row. A missing field becomes an empty string and the row remains unless the field is `mandatory`. Rows keep DOM order, so sort by a value from the row when the page sorts itself. The collect waits for the first row with the step's timeout and for nothing inside a row — a field is read under a fixed 1 s deadline, because a wait per field multiplies by the row count. At most 500 rows are read, and nested lists go three levels deep.

`upload` takes `selector` and `value` (a path, or a comma-separated list of paths), and the file is read inside the browser container; a path from the person's machine does not exist there. Use a path inside the container, a `data:` URI in `value`, or a public URL. `download` clicks `selector`, saves the file under `BROWSER_FILE_DIR` (default `/tmp/browser_download`) and returns a trace string with the container path and size; pass that path to `upload`. `scroll` takes a signed pixel count in `value` and wheels the page by that amount (positive down, negative up); it has no direction or selector. `select` matches the option `value` first, then visible text; wait for a JS-loaded list before selecting. `press` takes a key name (`Enter`, `Tab`, `Escape`, `ArrowDown`, `Control+a`, `Space`) or a single character such as `a` or `1`. `type` fires a handler on every keystroke, which a masked field needs; `fill` sets the value at once.

`net_watch` records requests from the moment it is enabled, per session, and resets the capture; `net_dump` returns the rows with an optional URL filter and does not clear them. A record is `{method, url, kind, headers, body, status, answer}`: at most 200 requests, bodies cut to 4000 characters, and of the request headers only `content-type`, `x-requested-with`, `accept`, `origin` and `referer` are kept — `cookie` and `authorization` are dropped on purpose, so a captured request is safe to hand to a model. The answer is appended to the same record, looked up from the end so repeated addresses still pair correctly; `status: null` means the request never got an answer, and a response body is read only for `json`, `text` and `xml` types. `console_watch` and `console_dump` follow the same rule: watching resets, dumping does not. Watch before `goto` or the document and first resources are missed. `assert_text` checks that `value` is a substring of the selected element's text and fails the step with what was expected and what is there; because the run stops, the following steps do not run. `goto` requires a URL in `url`; the address is passed as written, with no scheme added.

`browser_scenario_run` returns `{'frames', 'frame_steps', 'status', 'session_id', 'session_kept', 'url', 'step_no', 'error', 'steps', 'extract', 'duration_ms'}`. Frames are `data:` strings and `frame_steps` names the step of each; the steps list carries one record per step with `index`, `action`, `target`, `name`, `ok`, `optional`, `error`, `value`, `data` and `ms` (the duration of that step). A list result prints in `value` as `records: N` while the records themselves go to `extract` under the step's `name`; an error text is cut to 500 characters. Frames are capped at 24 per run, shot full-page as JPEG at quality 55, and one identical to the previous is dropped — a frame after a failed step is taken too. Over HTTP the run answers 404 for a lost session, 422 for missing variables and 409 when the page died mid-run. `user_agent`, `extra_headers` and `proxy` reach only a session the run opens itself. The watchers ride in the session but belong to the run: its `finally` closes them even when a step failed. The whole run is `duration_ms`; a leader that runs a scenario in several trips records the whole work with `browser_scenario_total(run_id, total_ms)` without touching `duration_ms`. `wait_ms` is an ordinary step: it appears in the trace, counts in the timeout and the pace marks it `optional` so a pause never drops the run; a `wait_ms` above 10 s is a sign that a sign-based wait is needed. The schema is shared and pulls in neither Playwright nor a database; the executor and the save-time checker read the same copy.

`browser_scenario_rows_collect` ties each field to its row by markup, not by parallel lists. `browser_scenario_save` checks the steps against the shared schema — a name already taken is a `ValueError`, an id given updates that row — and drops the find cache, which lives 600 s by name for the executor; `browser_scenario_find` refuses a scenario belonging to another site, and `browser_scenario_execute` stacks three value layers (the site's variables, the scenario's defaults, what was passed at launch) where an empty passed value erases nothing. The run's row is written by the store, which adds `run_id` to the answer and flips the scenario status — `broken` after a failed run, `active` after a good one. A film is `<run id>.gif` under `data/browser/film`, made from two frames or more, each signed “Step N”; the journal list filters runs with a film in the query itself, because a long scenario leaves one journal row per trip. Pace bounds are stored per scenario and capped at 60 000 ms, inverted ones are straightened, and both unset means the layer default. Every trace, error and collected value passes `browser_scenario_mask`: a secret shorter than four characters is left alone, and long values are replaced first, so a login inside a password cannot leave a tail of it in the journal.

## 4. Known problems

- **A selector must match one element.** Strict mode treats two matches as an error; Playwright would click the first and the scenario would work by accident. An index selector is fragile and is never generated.
- **A wait for “finished” lies.** Use `wait_stable`, `wait_text` or `wait_url`; a fixed `wait_ms` is wrong on both fast and slow pages. `wait_stable` watches the whole document and never calms on a page with a live clock or continuous animation; a timeout is not a step failure, and the trace records what it saw.
- **A `{{variable}}` inside an `extract_rows` field selector is substituted like the step's own.** Values reach `selector`, `url`, `value`, `key` and every field selector, nested lists included; a missing one is reported before the first step, and the scenario keeps the braces for the journal.
- **Editing steps from the shell does not reach the next run.** The executor keeps a found scenario for 600 s; restart the worker or wait the cache out.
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
page          62c4d480
browser_scenario 7fb18f27
browser_scenario_edit b813c8c5
browser_scenario_mask aaafb7bf
browser_scenario_rows 817912bd
browser_scenario_run fbfdfaa3
browser_scenario_step 79d5fc28
browser_scenario_store 0fd61f61
browser_scenario_trace 99c767c0
-->
