# clacoto_retro — the one contract for the fenced retro block

> The sender and the receiver of a subagent's retro block share one module: the instruction
> appended to the task, the parser that reads the answer, and the canonical hash that
> deduplicates a repeated delivery. A retro block is decision **signal**, never a trusted
> committed record.

Search: retro block contract, parse fenced retro answer, retro instruction for subagent, retro content hash, retro channel rows

## 1. What it is for

Take this when a subagent answer should carry evidence the main agent can use to spot missing
tools and friction, or when you ingest such a block. The block has five keys:
`searched_not_found`, `hand_written`, `gate_blocks`, `time_sinks`, `suggestions`. The
record shape and the decision loop are described once in
[../reference/project_usage_contract.md](../reference/project_usage_contract.md) §3 and
[tool_report.md](tool_report.md). Retro records themselves are read from the core store, not
from a plugin-side collect.

## 2. Commands

| Task | Command |
|---|---|
| print the instruction appended to a task | `PYTHONPATH=src:. python -c "from clacoto.clacoto.clacoto_retro import CLACOTO_RETRO_ASK; print(CLACOTO_RETRO_ASK)"` |
| the instruction from a shell channel | `clacoto_retro_out_instruction()` (reads `CLACOTO_RETRO_OUT`) |
| parse an answer | `clacoto_retro_parse(text)` |
| extract only the block | `clacoto_retro_extract(text)` |
| normalize block text | `clacoto_retro_normalize(block_text)` |
| the dedupe key | `clacoto_retro_hash(normalized)` |
| the effective channel rows | `_clacoto_retro_channels_get()` (internal; the owner rows alone come from `config_retro_channels_get()`) |

There is no standalone CLI: the instruction and parser are called by the sender and the
ingesting hook. A quick parse from Python:

```python
from clacoto.clacoto.clacoto_retro import clacoto_retro_parse, clacoto_retro_hash
text = 'answer\n```retro\n{"searched_not_found": [{"query": "x"}]}\n```'
parsed = clacoto_retro_parse(text)
print(clacoto_retro_hash(parsed))
```

## 3. How it works

`clacoto_retro_extract` finds the first fenced block labelled exactly `retro`; a truncated
answer with an opening fence and no close is tolerated, and `retrospective` does not match.
`clacoto_retro_normalize` coerces the fixed schema: a missing key becomes an empty list, a
wrong type is coerced, an empty object `{}` is valid. The optional `proposed` object on a
missing-tool entry keeps `{name, namespace, scope}` when a name is given. `clacoto_retro_hash`
hashes the canonical JSON with sorted keys and compact separators. Channels: the owner's
`retro.channels` setting rows come first, then extension rows from `clacoto.extensions` and
the plugin sidecar; an extension row with a duplicate name loses. Resolution is memoized for
about a minute, keyed by the settings and registry stamps.

## 4. Known problems

1. **The block is not found** — the fence label must be exactly `retro`, not `retrospective`
   or `json`; the parser reads the first matching block. Check the answer's fence.
2. **A missing key does not fail** — by design: it becomes an empty list. Validate the
   consumer's expectations, not the parser's.
3. **A repeated delivery is ingested twice** — deduplicate by `clacoto_retro_hash(normalized)`;
   the hash is stable across whitespace and key order because it hashes the normalized object.
4. **A channel row is ignored** — the owner's row with the same name wins; extension rows
   are appended only when their name is new. Check the owner's `retro.channels` first.
5. **The instruction is missing from a shell-dispatched task** — the shell channel cannot
   rewrite the task; the hook puts the contract in `CLACOTO_RETRO_OUT` and the receiving
   program appends `clacoto_retro_out_instruction()`. An empty answer means the variable was
   not set.
6. **A retro block is treated as a committed record** — it is signal material. The receiver
   stores it as a signal record; decisions and the retro page read the core store.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          00a43df9
clacoto_retro 01b75bf2
-->
