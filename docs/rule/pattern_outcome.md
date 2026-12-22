# Outcome Pattern — the record shape of a learned search outcome

> One outcome is one learned answer to a search intent: `Outcome / Kind / Do / Look / Avoid / Guard`.
> The record is English, values are `<snake_case>` placeholders, and a trusted record stores the
> pattern only — no timestamps, sessions or counters.

The search memory (`guide/search_memory.md`) stores what actually solved a task after a `cct find`.
A learned outcome and a stored recipe are ONE format — this pattern. The record lives in
`tool_/outcome/outcome.py` (`OutcomeRecord`), its text block is `outcome_render`, its validator is
`outcome_lint` (STOP/LOOK levels, the same discipline as `code_lint`).

## 1. The fields

| Field | Required | Rule |
|-------|----------|------|
| `Outcome` | yes | one English imperative line, ≤ 80 chars — what the outcome achieves |
| `Kind` | yes | one of the seven kinds (§2) |
| `Do` | yes (except `answer-only`) | 1–3 ordered steps; a tool step names a real catalog tool |
| `Look` | no | ≤ 3 references that exist — paths read while solving |
| `Avoid` | no | the tool the search offered but the solver did not use, and why |
| `Guard` | no | the condition that makes the step safe (an env, a flag) |
| `queries` | machine | the wordings that led to this intent — match keys, never rendered |

`queries` are the only machine field on a trusted record: they let many wordings of one task find
the same record. Everything else is the pattern a human reads.

## 2. The kinds

| Kind | Meaning | Do step |
|------|---------|---------|
| `tool` | a found catalog tool ran and solved it | `cct pkg.module subcommand <value>` |
| `other-tool` | a different catalog tool solved it (a ranking miss) | the same, plus `Avoid` |
| `own-code` | the solver wrote code by hand | words only — no command body |
| `shell` | a shell command solved it | words only |
| `web` | the web answered | words only |
| `subagent` | a subagent took the task | words only |
| `answer-only` | the answer itself was the outcome | no Do steps |

A `tool`/`other-tool` Do step names a module the catalog of THIS project's roots (plus the shared
layer) resolves — `outcome_lint` stops a step that names no real tool. The other kinds describe the
action in words; a command body in a words-only step is a STOP.

## 3. Values are placeholders

A Do step keeps the module address, the flags and the subcommand words; every value becomes a
`<snake_case>` placeholder. The layer masker (`data_.data_mask`) runs first, then value patterns:

```
❌ cct billing_.billing_resend resend 550e8400-e29b-41d4-a716-446655440000 --env stage
✅ cct billing_.billing_resend resend <uuid> --env stage
```

`<uuid> <url> <email> <ip> <date> <hash> <id> <token> <text> <path> <value>` are the placeholders.
A bare value where a placeholder belongs is a STOP; a secret the masker still sees is a STOP.
Nothing in the record is ever executed — it is knowledge, not a script.

## 4. The text block

`outcome_render` prints the pattern; empty optional fields leave no line, extra steps align:

```
Outcome: Resend a billing callback for a payment
Kind:    other-tool
Do:      cct billing_.billing_resend resend <uuid> --env stage
Look:    docs/billing.md
Avoid:   notify_.notify_send — sends chat messages, not billing callbacks
Guard:   prod only with --allow-prod
```

Every rendered line is ≤ 200 chars. The `queries` keys are not rendered.

## 5. Storage (per project)

| Half | Place | In git | Contents |
|------|-------|--------|----------|
| trusted | `<project>/.clacoto/memory/<intent-id>.json` | committed | the pattern + `queries` only |
| local | `<project>/.clacoto/memory/local/` | gitignored | drafts, counters, evidence, timestamps |

The project root is the MAIN checkout: a linked worktree resolves through the git common dir, so
every worktree writes one store. No `.clacoto/` — a no-op. The trusted file is sorted-keys JSON with
stable formatting (no timestamps, sessions or counters); the local half is machine state. The local
directory ignores itself — the first local write puts a `.gitignore` with `*` inside it (the pattern
pip/venv/pytest caches use), so a draft never dirties the project's git. `cct_setup` may also carry
the dir mark in the project's own `.gitignore`, once, during setup; runtime code never edits it.

The intent id is a stable hash of the query normalized by `tool_find`'s own token/stem rules
(`outcome_intent_id`): "Resend callbacks" and "resend callback" are one intent.

The local half also carries the M5 machine marks: `redundant` (the used tool now ranks confident for the
record's queries by itself, so the learned entry fades — `guide/search_memory.md` §9) and `relearn` (a Do tool
went stale). An `Avoid` line that names a tool keys it as `<module> — <why>` (`outcome_avoid_tool` parses
the token before the dash); that tool earns a small bounded ranking penalty for the intent, never a hide.

## 6. The lint

`outcome_lint(record, root, roots)` returns findings in the `code_lint` shape
(`{where, line, name, kind, what, level}`). STOP blocks a trusted write; LOOK is advice.

| Level | Examples |
|-------|----------|
| STOP | missing/overlong/non-English Outcome; unknown Kind; missing/over-count Do; an unresolved tool module; a bare value; a command body in a words step; a missing Look path; > 3 Look; a secret; an overlong line; a non-`<snake_case>` placeholder |
| LOOK | a bare-name Look reference (a table/dashboard, not a path); a Do on an `answer-only` record |

A trusted record is written only after the lint passes — `cct find --note` prints the STOP reasons
and writes nothing when the record is not clean.

## 7. Migrate-read

The old `<project>/.recipe/*.jsonl` recipes read as outcome records (`outcome_store_migrate`): the
task becomes the Outcome, each `path.py:name` step a `cct pkg.module name` Do line, the phrases plus
the task the query keys. This only reads — no rewrite; the trusted store is the new home.

## Rakes

1. **A learned outcome stored as a free-text note** — it cannot be linted, matched by intent, or
   promoted by repetition. One pattern with machine-checkable fields is what makes the memory safe.
2. **A raw value committed in a Do step** — a token, a card number, a customer id in git history.
   Placeholders plus the masker keep the record shareable; the lint stops what slips through.
3. **A trusted record carrying timestamps or counters** — every session rewrites it, the diff noise
   hides the knowledge, and merge conflicts follow. The pattern is committed; the machine state is
   local and gitignored.
4. **A Do step naming a tool that does not exist** — the record teaches a command that fails. The
   lint resolves the module against the project's own catalog before anything is trusted.
5. **A worktree writing its own memory** — the knowledge fragments per checkout. The store resolves
   to the main checkout, so every worktree of a project shares one memory.
