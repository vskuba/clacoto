# browser_scenario_net — capture what a scenario sends and receives

> A scenario clicks a button; the network listener records the request that left and the answer that came back, so the run can later be replaced with one HTTP call.

Search: capture network requests during a scenario run, see what a scenario posts, record request and response pairs, replace a browser scenario with an http request

## 1. Purpose

`browser_scenario_net` is the run's network capture. It is started by the scenario run, attached to the page, and stopped in the run's `finally`; the trace contains the requests and their answers. `browser_scenario_net_new` creates the state, `browser_scenario_net_start` installs the listener, `browser_scenario_net_stop` removes it and `browser_scenario_net_dump` returns the rows.

Use it to learn the request behind a UI action before replacing the scenario with a cheaper HTTP call, or to explain a failed step.

## 2. Commands

```python
from browser_.scenario.browser_scenario_net import (
    browser_scenario_net_new, browser_scenario_net_start,
    browser_scenario_net_stop, browser_scenario_net_dump,
)

net = browser_scenario_net_new()
line = browser_scenario_net_start(page, net, url_filter='')
# ... the scenario steps ...
rows = browser_scenario_net_dump(net, url_filter='/api/order')
browser_scenario_net_stop(page, net)
```

`url_filter` selects requests by URL substring at start and again at dump; an empty filter takes everything.

## 3. How it works

The state is per run, not per page. A session can be reused (`keep_session=True`, a person's live window), so a listener left behind would feed the next run and grow forever; the run creates the state and removes the listener in its own `finally`.

Both requests and responses are written. The answer is appended to the same record, not stored as a second row, because the pair is read together; stitching by URL later would mispair repeated addresses. The trace line names what was recorded; `browser_scenario_net_dump` returns the list for the trace or a report.

## 4. Known problems

- **The listener must be removed.** Call `browser_scenario_net_stop` in a `finally`; a session that outlives the run otherwise keeps collecting.
- **A response can arrive after the dump.** A long request may be recorded without a status at the moment of the dump; wait for the step or read again.
- **The filter is a substring, not a regex.** Use a path fragment; an empty filter includes images, fonts and analytics.
- **A request body can contain secrets.** The run masks known secrets before the trace leaves, but review the output before sharing.
- **The capture does not replay.** It only records; the HTTP replacement is a separate client with the saved cookie header.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c90beecc
browser_scenario_net cabb5371  unverified
-->
