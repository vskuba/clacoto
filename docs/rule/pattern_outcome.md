# Outcome Pattern — the record shape of a learned search outcome

> One outcome is one learned answer to a search intent: `Outcome / Kind / Do / Look / Avoid / Guard`.
> The record is English, values are `<snake_case>` placeholders, and a trusted record stores the
> pattern only — no timestamps, sessions or counters.

Search: outcome record shape, learned search outcome, outcome kinds, outcome placeholder, outcome file, outcome_lint

The search memory (`guide/search_memory.md`) stores what actually solved a task after a `cct find`.
A learned outcome and a stored recipe are one format — this pattern. The record lives in
`tool_/outcome/outcome.py` (`OutcomeRecord`), its text block is `outcome_render`, and its validator
is `outcome_base_lint` (exported as `outcome_lint`), with STOP/LOOK levels like `code_lint`.

## 1. What it is for

After a search the solver knows which step actually worked; the next solver should not rediscover it.
A free-text note cannot be linted, matched by intent or promoted, so the learned answer is a record
with machine-checkable fields. One pattern makes the memory searchable, safe to commit and safe to
repeat; an unknown tool step or a raw value is a wall before anything is trusted.

## 2. What counts as one

One outcome is one intent: a trusted record for the normalized query, carrying the six pattern fields
and the query wordings that led to it.

| Field | Required | Rule |
|-------|----------|------|
| `Outcome` | yes | one English imperative line, ≤ 80 chars — what the outcome achieves |
| `Kind` | yes | one of the seven kinds below |
| `Do` | yes (except `answer-only`) | 1–3 ordered steps; a tool step names a real catalog tool |
| `Look` | no | ≤ 3 references that exist — paths read while solving |
| `Avoid` | no | the tool the search offered but the solver did not use, and why |
| `Guard` | no | the condition that makes the step safe (an env, a flag) |
| `queries` | machine | the wordings that led to this intent — match keys, never rendered |

| Kind | Meaning | Do step |
|------|---------|---------|
| `tool` | a found catalog tool ran and solved it | `cct <pkg.module> subcommand <value>` |
| `other-tool` | a different catalog tool solved it (a ranking miss) | the same, plus `Avoid` |
| `own-code` | the solver wrote code by hand | words only — no command body |
| `shell` | a shell command solved it | words only |
| `web` | the web answered | words only |
| `subagent` | a subagent took the task | words only |
| `answer-only` | the answer itself was the outcome | no Do steps |

A `tool`/`other-tool` Do step names a module the catalog of this project's roots (plus the shared
layer) resolves — the lint stops a step that names no real tool. The other kinds describe the action
in words; a command body in a words-only step is a STOP. A bare value where a placeholder belongs is
a STOP, and a secret the masker still sees is a STOP.

## 3. Where it lives

| Half | Place | In git | Contents |
|------|-------|--------|----------|
| trusted | `<project>/.clacoto/memory/<intent-id>.json` | committed | the pattern + `queries` only |
| local | `<project>/.clacoto/memory/local/` | gitignored | drafts, counters, evidence, timestamps, marks |

The project root is the MAIN checkout: a linked worktree resolves through the git common dir, so every
worktree writes one store. No `.clacoto/` — a no-op. The trusted file is sorted-keys JSON with stable
formatting (no timestamps, sessions or counters); the local half is machine state. The local directory
ignores itself — the first local write puts a `.gitignore` with `*` inside it (the pattern
pip/venv/pytest caches use), so a draft never dirties the project's git. `cct_setup` may also carry
the dir mark in the project's own `.gitignore`, once, during setup; runtime code never edits it.

The intent id is a stable hash of the query normalized by `tool_find`'s token/stem rules
(`outcome_intent_id`): "Resend callbacks" and "resend callback" are one intent. The local half also
carries the mark `redundant` (the used tool now ranks confident for the record's queries by itself,
so the learned entry fades). A trusted record whose Do tool goes stale is forgotten with its local
half, not kept as a mark. An `Avoid` line that names a tool
keys it as `<module> — <why>` (`outcome_avoid_tool` parses the token before the dash); that tool
earns a small bounded ranking penalty for the intent, never a hide.

## 4. The shape

A complete record, rendered by `outcome_render`:

```
Outcome: Check a module against the tool pattern
Kind:    tool
Do:      cct code_.code_lint src
Look:    docs/rule/pattern_tool.md
Avoid:   cct code_.code_dead — finds unused code, not pattern violations
Guard:   only on the repository root
```

The trusted JSON keeps the lowercase keys of the same record plus the query match keys:

```json
{"outcome": "Check a module against the tool pattern",
 "kind": "tool",
 "do": ["cct code_.code_lint src"],
 "look": ["docs/rule/pattern_tool.md"],
 "avoid": "cct code_.code_dead — finds unused code, not pattern violations",
 "guard": "only on the repository root",
 "queries": ["lint a module against the pattern"]}
```

Every rendered line is ≤ 200 chars. Empty optional fields leave no line; several Do/Look steps ride
on aligned continuation lines. The `queries` keys are not rendered. `outcome_lint(record, root,
roots)` returns findings in the `code_lint` shape (`{where, line, name, kind, what, level}`); STOP
blocks a trusted write, LOOK is advice. A trusted record is written only after the lint passes —
`cct find --note` prints the STOP reasons and writes nothing when the record is not clean.

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `outcome_missing` | stop | lint | the `Outcome` phrase is present | the phrase is the learned answer; no phrase, nothing to match |
| `outcome_long` | stop | lint | the phrase is one imperative line of at most 80 chars | the record is read in one glance inside a search answer |
| `kind_unknown` | stop | lint | `Kind` is one of the seven kinds | the kind decides what the reader does next; an unknown one decides nothing |
| `do_answer` | look | lint | an `answer-only` record has no Do steps | an answer with steps is another kind of record |
| `do_missing` | stop | lint | every kind except `answer-only` has at least one Do step | a record without a step does not tell the next session what to run |
| `do_count` | stop | lint | a record has at most three ordered Do steps | a longer chain is a tool that nobody has written yet |
| `do_tool` | stop | lint | a `tool`/`other-tool` step names `cct <pkg.module>` or `python -m <pkg.module>` | the step is copied and run as it stands |
| `do_unknown` | stop | lint | the named module resolves to a catalog tool of the project's roots or the layer | a Do step naming a tool that does not exist teaches a command that fails |
| `do_value` | stop | lint | a tool step's values are `<snake_case>` placeholders | a raw value committed in a Do step puts a token, card number or customer id in git history |
| `do_body` | stop | lint | a words-only kind has no command body in a Do step | a words-only kind describes the action as knowledge, not a script |
| `look_count` | stop | lint | at most three Look references | a long list of references is a search again, not an answer |
| `look_path` | stop | lint | a Look reference that contains `/` or `.` exists under the project root | a reference to a missing file sends the reader nowhere |
| `look_name` | look | lint | a Look reference is a path, not a bare name | a bare name has to be searched for; a path is opened |
| `english` | stop | lint | the Outcome, Avoid, Guard, Do and Look lines are English (queries may be Russian) | one language keeps the records searchable by one set of words |
| `line_long` | stop | lint | every rendered line is at most 200 chars | the record is printed in a terminal and a wrapped line hides its end |
| `placeholder` | stop | lint | every placeholder token is `<snake_case>` | a placeholder keeps the record shareable without exposing the value |
| `secret` | stop | lint | the masker sees no sensitive value in the rendered record | a secret committed in the record is in git history |

## 6. Exceptions

- A trusted write is allowed only after a clean lint; a STOP keeps the draft and writes nothing.
- `do_answer` and `look_name` are advice, not walls. A bare Look name is a table or dashboard, not a
  filesystem path; a Do on an `answer-only` record is reported but not fatal.
- The local half carries drafts, counters, evidence and timestamps; the trusted file carries none of
  them. That split is deliberate: one session must not rewrite the committed knowledge.
- `redundant` is a machine-local mark, not a pattern field; a stale record is forgotten rather
  than marked. An `Avoid` line can lower a tool's rank for this intent, never hide the tool.
- No `.clacoto/` means no store; the memory is a no-op there. A linked worktree writes the main
  checkout's store, not its own.

## 7. Moving old ones

The old `<project>/.recipe/*.jsonl` recipes read as outcome records (`outcome_store_migrate`): the
task becomes the Outcome, each `path.py:name` step a `cct <pkg.module> <name>` Do line, the phrases plus
the task become the query keys. This only reads — no rewrite; the trusted store is the new home.
A free-text learned note is not an outcome and is not promoted; it must be written as fields on the
record. History is in git: old recipe names and old storage paths are not repeated as facts here.
