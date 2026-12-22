# Browser Scenario — a scenario over a page and its run

> A sequence of deterministic steps: enter, fill, click, wait,
> take. No step "looks for something similar": a selector must match exactly one
> element, the wait is set explicitly, every step has its own timeout. A scenario that
> worked by accident is worse than a fallen one.

The service's layout — `tool/browser_control.md`, questions about a live page —
`tool/browser_page.md`. The steps schema lives in the common layer and **pulls in neither Playwright nor a database**:
it is read by both sides — the one that performs the steps, and the one that stores them and checks them at
save time. Two copies of one schema would diverge at the first edit.

## 1. Actions

| Group | Actions |
|--------|----------|
| navigation | `goto`, `wait_url` |
| input | `click`, `hover`, `fill`, `type`, `press`, `select` |
| waiting | `wait_for`, `wait_ms`, `wait_stable`, `wait_text` |
| scrolling | `scroll` |
| files | `upload`, `download` |
| data collection | `extract`, `extract_rows`, `read_text` |
| checks | `assert_text` |
| observation | `net_watch` / `net_dump`, `console_watch` / `console_dump` |

The list is closed: what is not in it the scenario cannot do, and the author will see a schema
refusal, not a silently skipped step. Which fields are mandatory for an action is known to the same schema
— the reference for the editor's form and for the authoring model's prompt is taken from it, not from a
second list that would diverge from it.

A step has `timeout_ms` and `optional` — a step that may not fire: a consent banner
is either there or not, and its absence is not a failure.

A step also has `submit` — the marker of the **last, irreversible** step: pressing "Place
order", "Submit", "Pay". By it `browser_scenario_split` divides the steps into "before
the submit" and "the submit itself" — the rehearsal ("fill the form, take a frame and do not click") and
the submit stay **one scenario**, not two diverging ones: two would have diverged at the
first selector edit, and the rehearsal would check not what goes out to the platform. Split at the FIRST `submit` — everything after it is also submit. The field is read by the project's
executor, the container knows nothing about it: the rehearsal is simply a run without the tail.

**The first fallen step stops the run.** The following steps assume the previous
one worked; continuing means getting a landslide of errors instead of one real one.

### Click at a point inside the element: what the selector does not see

`click` with `value="x,y"` hits not the element but a **point inside it**: the coordinates are
pixels from the block's top-left corner, signs are allowed. Before the hit the point is checked against
the viewport, if needed the element is pulled in by scrolling, and the step's trace shows
the final hit coordinates.

The point is that which a locator cannot do: a page hides part of the interface behind a closed shadow
or a foreign frame — so the Cloudflare Turnstile checkbox lives, for example. No
selector of the main frame sees it, and an ordinary click on it is powerless. A point, however, passes
through: the browser itself decides which document and which shadow sit under the cursor — and the event
reaches the widget as a real mouse click. A selector here is needed only as an anchor — for the block,
in which the widget lies (`iframe` for a widget inserted by a script; `.cf-turnstile` for a
declarative one), — and we hit by coordinates inside it.

## ⚠⚠ Pace: the site sees the rhythm

A browser without pauses does a dozen actions per second. A human does not work like that, and for
defense this is a sign more visible than any header: a fingerprint is faked with
headers, an inhuman rhythm — not. The defenses look exactly here, because
such a rhythm does not arise by accident.

`browser_scenario_pace(steps, low, high)` returns the same steps with inserted
`wait_ms` of random duration between them.

```python
from browser_.scenario.browser_scenario import browser_scenario_pace

steps = browser_scenario_pace(steps, 400, 1800)   # the layer's defaults
```

⚠⚠ **Pauses are inserted as steps, not as waiting inside the executor.** Three
reasons, and each matters more than convenience:

* `wait_ms` is understood by **any** container version — and it may be foreign and
  updated not on our schedule (a live case: a neighbor's container keeps
  its own copy of the layer, and an edit in its executor would arrive only after
  the neighbor updates);
* a pause is visible in the run's trace — a human sees that it was there;
* splitting the scenario into stages (`browser_scenario_stages`) keeps working:
  pauses travel together with their steps.

⚠ The spread is mandatory. Even 800 ms between every step is as much a mark of
a machine as their absence: a living rhythm is uneven.

⚠ Before the first step there is no pause: the page is not open yet, there is nothing to wait for there.

### ⚠⚠ A own pause is not put next to a foreign wait

A scenario is written with its own waits ("after the navigation wait 4 s, until
it renders"), and a pace inserted mechanically before every step surrounded them with
its own. The trace went:

```
step 2 of 43: pause 0.9s — a human behaves like this
step 3 of 43: pause 4.0s — a human behaves like this
step 4 of 43: pause 1.6s — a human behaves like this
step 5 of 43: click · #button-cart
```

Three lines where one makes sense. Measurement on a live scenario: **40 steps
turned into 79**, and 25 of them were pauses right next to pauses; after
the fix — 54, no chains at all.

The price is not only in reading. A long scenario is run **one step per trip** to
the container (`_run_steps` in the consuming project) — every extra pause is an
extra HTTP request and an extra record in the run journal.

The neighborhood is checked from **both** sides: a pause is not needed before a step
that is itself a wait, nor after such a step. The list of such actions —
`BROWSER_SCENARIO_PACE_SKIP`: `wait_ms`, `wait_for`, `wait_stable`.

⚠ `wait_url` and `wait_text` are NOT in it: they wait for an event that may
not happen instantly, and a human delay before them is meaningful.

⚠ The rhythm does not suffer: a foreign pause is a pause, the site sees it the same way. The delay
between two actions always remains — only a second one is not added to an already
existing one.

⚠ The inserted pauses are marked `optional`: a pause is a rhythm decoration, not work,
and its refusal is no reason not to place the order.

⚠ Both limits at zero — no pauses at all. This is a legitimate value: this is how a scenario is debugged
and this is how reconnaissance walks, which needs no plausibility.


## 2. Waiting by a sign, not by the clock

A pause in milliseconds is always wrong: on a fast page it wastes time, on a
slow one it does not wait — and it falls a day after the scenario was checked.

| End sign | Wait by | When |
|---------------|-----------|-------|
| element appeared | `wait_for` (and the `locator` of any step) | the ordinary case |
| DOM stopped changing | `wait_stable` | a single-page application: the load is long over, but the list is still empty |
| network went quiet | network idle wait | rendering is continuous (animation, timer), DOM quiet will never come |
| text appeared | `wait_text` | it is known what we wait for: "Saved", the logged-in name, a number |

The trick is the same as for measuring a phone screen's quiet (`tool/adb_step.md`): they wait not for an event but for
**quiet windows** — so many milliseconds in which nothing happened. The event
"loading finished" lies, a quiet window does not.

⚠ **Failing to reach quiet is not a step failure.** A page with an animation will never calm down, and
falling on it would mean forbidding scenarios on half of the sites. The trace keeps what
the wait ended with.

## 3. Page steps do not share state

`browser_scenario_page` takes `steps` and `base_url` in the request and returns `frames` and `page_text`.
Two consequences that are not visible from the signature but are visible from a live run:

* **The steps run on one page.** `upload` and `download` see each other, a `wait_for`
  waits for what the previous step has already opened — a chain of steps is a single session, not a set of
  independent requests.
* **The page is closed before the answer goes out.** The caller gets a picture and text, but no longer
  a live tab: a scenario that "just looked at" the page should not leave a tab to eat pool places.

❌ Counting on a module-level variable between calls — the next call will not see it;
✅ all state of a step is in the previous step's result and in the page itself.

## 4. ⚠⚠ Frames are waited for by the document, not by time

The answer of `browser_scenario_frames` returns two fields: `frames` and `page_text`. Both are
collected **on a live page**, therefore the question of when the page is ready comes up — and "wait a second" is not an answer here:
on a fast server the pause is wasted, on a slow one the shot is taken too early.

The pause after `goto` is a floor, not the criterion. The main criterion is the **document**:

| Sign | What it guarantees |
|------|-------------|
| `document.readyState == 'complete'` | the DOM is assembled, but images, web fonts and JS modules may still be loading |
| `performance.getEntriesByType('resource')` is non-empty | something was pulled after the document, and the page is still drawing |

`_wait_frames_ready` waits for a document ready state of `complete` and
a short quiet after the last resource. The floor after navigation stays
(`BROWSER_FRAMES_SETTLE_MS`, 700 ms by default) — it covers the gap between the ready state and the first draw.

⚠ **A still page gives one frame and goes silent.** The stream comes from a CDP screencast
(§6 of `tool/browser_control.md`), and Chromium sends a JPEG only when the picture changed: a static page — exactly
one frame, and then nothing. Therefore "three frames" is not a criterion for a static page: the wait for them
would go until the timeout. The check is made in both directions — the floor has passed and the document is ready.

❌ Waiting a fixed number of seconds "for the picture to draw" — a shot of a half-drawn page;
✅ waiting for a ready document and quiet after the last resource.

⚠ The same applies to `browser_capture`: a shot by selector costs a full render, and on a page with
JS rendering the shot will be taken before the block arrives — `tool/browser_page.md` §2.

## 5. ⚠⚠ `read_text` answers with `value` for a field, not with its `textContent`

`read_text` takes `selector` and `attr`. Without `attr` — the text inside the element, with `attr` —
the attribute. For `<input>` and `<textarea>` the text inside is empty: what a human reads there is the `value`,
and a scenario without this answer comes back empty where the page obviously shows a value.

`_read_text_value` therefore returns `value` for these two tags and `textContent` for everyone else.
❌ `read_text` without `attr` for an input "because the text should be there" — an empty string in the answer;
✅ the default behavior, and `attr` when a specific attribute is needed (`placeholder`, `type`).

## 6. `wait_text` waits for a substring, not for a whole node

`wait_text` takes `text` and `root`. It waits until **some** element under `root` contains the line
— not until an exact node appears.

⚠ **The whole line, not a word**: a match is a substring of the text, therefore `total`
would also match `subtotal` and `100` would match `1000`. What is waited for — a complete sign,
the number of an order, the name of a product.

❌ `wait_text` for a single word ("Save") on a page where this word is in a dozen places — it matches immediately;
✅ `wait_text` for a phrase or a number that appears exactly once.

## 7. `extract` returns `found` and `value`, not a value

`extract` takes `selector` and `attr` and answers `{'found': bool, 'value': str}`. The `found` flag
is there so the caller can tell "there is no such element" from "the element is there but empty": both
cases look the same in `value`.

`_extract` returns `found: False` when the selector did not match, and `found: True` with an empty `value`
when the element matched but the attribute or text is empty.

❌ Checking `if value:` and losing the difference between absence and emptiness;
✅ checking `found` first, and `value` after.

⚠ For an `<input>` — the same rule as in `read_text` (§5): `value` by default.

## 8. `extract_rows` walks a list, not a page

`extract_rows` takes `row_selector` and `fields` (a dict of `name → selector`) and returns a list
of dicts — one per row.

⚠ **A missing field in one row is not a failure of the whole extraction**: the field gets an empty string,
and the row remains in the answer. A scenario that loses a whole list because of one broken row is worse than
one that returns a list with a hole.

⚠ The row order is the order in the DOM. If the page sorts the list itself (by date, by price), the scenario
gets the sorted order — and a check by index will break on the next refresh.

❌ Counting on a stable order without a sort sign in the row;
✅ taking a number or a date along with the rest and sorting on your own.

## 9. ⚠⚠ `upload` takes a path from the browser process, not from the human's machine

`upload` takes `selector` and `path`. The file is read **inside the browser process**
(`browser_` service), therefore a path like `/home/user/photo.jpg` will not be found: there is no such file
in the container.

Three ways to give a file to a scenario:

| Way | When |
|-----|------|
| a path inside the container (`/tmp/…`) | the file is already there (download, generation) |
| `data:`-URI in `value` | a small picture or a generated document |
| a public URL | the file is in the cloud and the page can pull it |

⚠ A downloaded file is placed by `download` in the `out_dir` of the session; the path to it is returned
in the answer — pass it to `upload` in the next step of the same scenario.

❌ A path from the human's machine "because it is on my disk";
✅ a path inside the container, a `data:`-URI or a URL.

## 10. `scroll` moves the page, not the element

`scroll` takes `direction` (`up`/`down`/`top`/`bottom`) and `amount`. It scrolls the **page**
by `amount` pixels (or to the edge for `top`/`bottom`).

⚠ To scroll a specific block, take `direction` with the block's `selector` — the scroll goes to that element
(`scrollIntoView`-like), and the page around it does not move.

⚠ After scrolling, wait for stability before the shot or `extract`: the page is still moving,
and the frame will catch a half-scrolled state.

## 11. ⚠⚠ `select` takes a `value`, not a visible text

`select` takes `selector` and `value`. The `value` is the `value` attribute of the `<option>`,
**not** what is shown in the dropdown: a scenario that passes "Black" will not match `<option value="bk">Black</option>`.

`_select_option` therefore matches on `value` first, and only then on the visible text — so both work, but the
reliable way is by `value`.

⚠ If the list is loaded by JS after the page opened, wait for the element with `wait_for` before `select`.

## 12. ⚠ `press` takes a key name, not a character

`press` takes `key`: `Enter`, `Tab`, `Escape`, `ArrowDown`, `Control+a`. A single character is passed as
itself — `a`, `1`, `F5`.

⚠ A combination is passed with a `+`: `Control+Enter`. A space — `Space`.

## 13. ⚠⚠ `net_watch` records from the moment it is enabled, not from the beginning of the session

`net_watch` takes `session_id` and returns records of requests that happened **after** enabling.
Everything the page pulled before `net_watch` will not be in the answer.

Therefore the order of steps matters: **`net_watch` before `goto`**, otherwise the main document
and the first resources will be missed.

⚠ Records are collected **per session**: two `net_watch` on one session see the same stream; on two sessions —
each its own.

⚠ `net_dump` takes the collected records and **clears** them: the next `net_watch` starts fresh.
This is so that a scenario that watches behind two stages does not get a mixed stream.

❌ `net_watch` after `goto` "because the page has already opened";
✅ `net_watch` before `goto` and `net_dump` at the end of the stage.

## 14. ⚠ `console_watch` has the same rule as `net_watch`

`console_watch` takes `session_id` and returns console records from the moment of enabling.
`console_dump` takes them and clears them.

⚠ The console is collected **per session**, like the network: a session with two tabs — one stream.

## 15. ⚠⚠ `assert_text` fails the step, not the scenario

`assert_text` takes `text` and `root` and checks that the substring is on the page. If not —
the step falls with a clear message (what was expected and what is there).

⚠ This is a **checking** step: it does not change the page, and its refusal is an answer to the question
"did the page render correctly".

⚠ After a failed `assert_text` the run stops (§1): the following steps assume the page is in the expected state.

## 16. `wait_stable` counts DOM changes, not time

`wait_stable` takes `timeout_ms` and waits until the DOM stops changing for `quiet_ms`
(300 ms by default). The DOM was quiet — the answer came back.

⚠ On a page with a continuous animation `wait_stable` will never be quiet: it returns what it saw
when the timeout ran out. The trace keeps the number of changes.

❌ `wait_stable` on a page with a live clock in the header — the clock changes the DOM every second;
✅ `wait_stable` with a narrow `root` behind the block that is actually loading.

## 17. ⚠ `wait_for` takes a selector, not a text

`wait_for` takes `selector` (and optionally `root`) and waits until the element appears.
It is the main way to wait for a block: a selector is more precise than a text, and the text changes with every localization.

⚠ `wait_for` without a `root` waits for the element anywhere on the page; with a `root` — inside it.

## 18. ⚠⚠ `type` types slowly, `fill` sets at once

`type` presses characters one at a time — a page with a handler on every keystroke (a search with a suggestion,
a form with a mask) will see the whole input. `fill` sets the value at once — faster, but a handler on a keystroke
will fire only once.

❌ `fill` for a field with a mask "because it is faster" — the mask will not be applied;
✅ `type` for a masked field, `fill` for an ordinary one.

## 19. `click` by selector waits for the element itself

A `click` with a `selector` does not check whether the element is there: Playwright's `locator`
waits for it by itself (up to the step's `timeout_ms`). An extra `wait_for` before a `click` is
not needed — but it is not harmful either, and sometimes makes the trace clearer.

⚠ An element that is there but not visible (covered by a banner, behind a shadow) will not be clicked:
`click` waits for visibility. A click at a point (§1) goes through regardless.

## 20. ⚠⚠ Steps of a scenario are run one by one, and the state lives in the page

The chain is a session: a step sees what the previous one did. But the executor does not keep
state between calls — the next call starts from the page as it is.

Therefore:

* a scenario is written as a list of steps **in order**, without counting on hidden state;
* a step that needs the result of the previous one takes it from the page (`read_text`, `extract`);
* a failed step stops the run, and the answer carries `page_text` of the state at the moment of the fall.

## 21. `goto` without an address is a refusal, not a blank page

`goto` takes `url`. Without an address the step falls with a clear message: an empty `goto` would open
a blank page, and the next step would fail with a confusing "element not found".

⚠ The address is taken as it is, without a scheme — the pool adds `https://` itself (§5 of `tool/browser_control.md`).

## 22. ⚠ `download` returns a path inside the container

`download` takes `url` (or takes the page's current address) and saves the file
inside the browser process. The answer carries the path — pass it to `upload` or take by `extract`.

⚠ The file is not accessible from the human's machine: the browser process is a container. If the file is needed
on the disk — download it separately (`tool/http_heartbeat.md`) or by a `data:`-URI.

## 23. ⚠⚠ The stage split is done by `submit`, not by a number of steps

`browser_scenario_stages` divides the steps into stages by the first `submit` (§1). Everything before it —
rehearsal, everything after — the submit.

⚠ A scenario without a `submit` is one stage: the split is not done, and the whole run is a rehearsal.

⚠ Two `submit` — the split is still by the first: the second is already a submit, and the stages do not multiply.

## 24. ⚠ `wait_ms` is a step, not a service pause

A pace (§1) inserts `wait_ms` as steps, and the executor sees them as ordinary steps:
they go into the trace, they count in the timeout, they can fall (if `optional` is not set — but the pace
sets it).

⚠ A long `wait_ms` (more than 10 s) is a sign that the wait should be by a sign (§2), not by the clock.

## 25. ⚠⚠ The answer of a run is a dict, not a list of steps

`browser_scenario_run` returns `{'steps': [...], 'frames': [...], 'page_text': ..., 'error': ...}`.
The `steps` list carries the result of every step (action, locator, status, duration), `frames` — pictures,
`page_text` — the text of the page at the end, `error` — why the run fell, if it fell.

❌ Counting on the answer being a list — the fields are inside the dict;
✅ taking `steps` for the trace and `error` for the reason of a fall.

## 26. ⚠ `duration_ms` is the duration of one step, not of the whole run

Every step carries `duration_ms` — how long that step worked. The full duration of the run
is not the sum of them: between the steps there are pauses, shots and HTTP overhead (§1, §4).

⚠ To measure the whole run — wall-clock time of the run (`browser_scenario_total`);
the leading one measures the work by the clock | `duration_ms` of a stage — milliseconds of one step |

The price of skipping is measured: the history showed for an order **"0 s"** while working for
a minute — the last stage's `duration_ms` held 357 ms and 122 ms.

⚠ `duration_ms` at the same time **is not touched**: by it one looks for a slow step, and
rewritten by the sum it would show an innocent one as the culprit. The full duration
lives in a separate column `total_ms`; a zero in it means "the run was single",
and the display takes `duration_ms` then.

⚠ Measure by wall clock, not by the sum of stages' `duration_ms`: the sum loses
pauses between trips, frame shooting and HTTP overhead — over seventy steps this is
seconds. For a one-off run (`film=True`) calling `browser_scenario_total` is not needed:
the work is it itself.

## Pitfalls

1. **`wait_ms` instead of a sign** — on a slow network it does not wait, on a fast one it spends
   time
2. **A `click` on a selector that matches several elements** — Playwright clicks the first, and the scenario
   works by accident
3. **A `read_text` for an input without `attr`** — an empty string instead of the value
4. **An `extract` without a check of `found`** — an empty value looks like absence; the number of
   trips to the page multiplies
   by the number of matches; the step goes for minutes
5. **A second `net_watch` without taking the first** — the records of two observations are mixed
6. **A own copy of the "what an action returns" table** — a new data collection does not
   appear in the model that the clients read
7. **A wait inside a list row** — a missing field × number of rows = a step of hours
8. **A path to a file from the human's machine** — the browser process has no such file
9. **A stage duration shown as a work duration** — "0 s" for
   a minute; the full one is brought by the leader (`browser_scenario_total`)
10. **A pace on top of the scenario's own waits** — three pauses in a row in the trace
    and twice as many trips to the container; next to a `wait_*` a own one is not put
11. **A click at a point over an overlay** — the hit reaches what is under the cursor, not
    what is intended: a cookies banner placed over the widget will take the click on itself