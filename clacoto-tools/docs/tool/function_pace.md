# Function pace — a batch that waits out rate limits and resumes from a checkpoint

> Run a function over many items with pacing, 429 detection, retry after a delay, and a JSON checkpoint.

Search: batch without hitting rate limit, retry with checkpoint resume, throttle a loop over items, back off on 429, resume batch from last item

## 1. What it is for

`function_pace_run` calls a function for each item, waits between items, recognizes a rate limit
in a return value or an exception, waits out `Retry-After` or an exponential delay, and stores
progress in a JSON checkpoint. A later run continues from the same item. `function_pace_rate`
classifies a rate-limit answer and returns the retry delay.

The caller decides what the function does with each item: fetch, post, or open a browser.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.function_.function_pace --every 1.5 --checkpoint /tmp/progress.json https://example.test/item/1
```

The CLI is a small fetch demo: each URL is fetched with GET and a 429 is waited out. The main
API is:

```python
from clacoto_tools.function_.function_pace import function_pace_run

function_pace_run(items, fn, every=1.0, checkpoint='/tmp/progress.json')
```

`function_pace_run` takes `every`, `jitter`, `retry_base`, `retry_cap`, `retries`, and
`checkpoint`. `function_pace_rate` takes a result or exception and returns `(is_rate_limit,
retry_after)`.

## 3. Worked example

Fetch a list of pages and keep progress across a restart:

```python
from clacoto_tools.function_.function_pace import function_pace_run

def fetch(item):
    return client.get(item['url']).json()

function_pace_run(
    items,
    fetch,
    every=1.0,
    checkpoint='/tmp/fetch-progress.json',
)
```

If the process stops after item 40, the next call reads the checkpoint and continues at the
same item. The item that triggered a 429 is retried before moving on.

## 4. Known problems

- A retry sends the same item again. The function must be idempotent or tolerant of a repeated
  create or post.
- A 429 often means the pacing is too aggressive. Lowering `every` further is a way to get an
  account blocked, not a fix.
- A checkpoint is written after every item, including one that failed after its retries. A failed
  item is not retried on the next run. A crash in the middle of a request can repeat that request.
- `function_pace_rate` recognizes a dict with code 429 or `RATE_LIMITED`, or an exception with
  a status or text. A rate limit hidden in another shape is not detected.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bdaf2c9f
function_pace 644b0606  unverified
-->
