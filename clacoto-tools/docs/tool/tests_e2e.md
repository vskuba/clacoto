# Tests e2e — declarative page cases, one probe, rules, a run, and marked frames

> Describe one page in YAML, measure all areas in one browser probe, turn measurements into numbered verdicts, and draw the checked areas over the shot.

Search: declarative browser acceptance case, e2e page yaml case, area rules visible inside whole, e2e probe steps and checks, marked screenshot of checked areas

## 1. What it is for

Five modules implement the browser acceptance loop. `tests_e2e_case` reads and validates YAML
cases from the project. `tests_e2e_probe` runs steps and collects area rects and content checks
in one browser call. `tests_e2e_rule` turns measurements into verdicts with numbers.
`tests_e2e_run` runs a case at a width and returns a dict. `tests_e2e_shot` draws checked area
frames over a plain screenshot.

A case describes one page: steps, widths, areas with layout rules, and content checks.

## 2. How to call

```python
from clacoto_tools.tests_.e2e.tests_e2e_case import tests_e2e_case_load
from clacoto_tools.tests_.e2e.tests_e2e_run import tests_e2e_run_case

case = tests_e2e_case_load('/app/tests_e2e/page.yaml')
result = tests_e2e_run_case(case, width=1440, folder='/app/data/e2e/run', base=base_url)
```

The run function is synchronous. From async code, call it through `asyncio.to_thread`; inside
it launches Chrome through subprocess. Without `widths`, a case uses 360, 768, and 1440; the
viewport heights are 800, 1024, and 900.

## 3. Worked example

A minimal case checks that an errors tab shows zero rows and that the feed area is inside the
viewport:

```yaml
name: Traces — no errors for today
page: /admin/workflow_trace
widths: [1440]
steps:
  - click: '.status-tab[data-status="error"]'
  - wait_for: "return !!document.querySelector('.run-card')"
areas:
  - name: Run feed
    selector: '#runsList'
    rules: [visible, inside]
checks:
  - name: errors for today
    expect: 0
    js: |
      return document.querySelectorAll('.run-card .run-meta').length;
```

`wait_for` is a JS body with `return`, polled until truthy, with `timeout` milliseconds
(15000 by default); `wait` is only for pauses with no observable sign. `set` writes forms and
handles both selects and tab strips.

## 4. Known problems

- An area rule is about layout; a content check is about what the page shows. Both are needed.
- A rule verdict must carry a number, such as "right edge 1147 at viewport 360". A boolean loses
  the miss size.
- A dead selector gives a failure with its own text, not zero. Check the selector before
  blaming the page.
- `tests_e2e_run_case` is synchronous. Calling it directly from async code blocks the loop.
- A run that cannot open the page returns status `error` instead of raising; a failed step
  becomes a `Steps before measurement` area with its own failure.
- The panel page is behind login. `tests_e2e_run_case` goes through `uvicorn_mirror` with the
  given credentials; pass the panel base and an automation account, not a raw page URL.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f1382a0c
tests_e2e_case 43a05bca
tests_e2e_probe 9ef85867
tests_e2e_rule 1520e78e
tests_e2e_run 39e38dac
tests_e2e_shot 769cda45
-->
