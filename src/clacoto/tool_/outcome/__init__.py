"""Search memory: the learned outcome of a search intent — record, store, drafts.

An outcome is how a task was actually solved after a `cct find` (the OUTCOME pattern,
`docs/rule/pattern_outcome.md`). The record shape, its render and lint live in `outcome.py`;
the per-project store (trusted records in `.clacoto/memory/`, machine-local drafts and
counters in `.clacoto/memory/local/`) in `outcome_store.py`; the draft lifecycle —
auto-capture after a find, promotion by repetition or `--note`, demotion on drift —
in `outcome_draft.py`; the matching by meaning — the one embedding matcher shared with the
decisions merge, the `memory.similarity` setting and the universal-outcome pool — in
`outcome_match.py`. The design in short: `docs/guide/search_memory.md`.
"""
