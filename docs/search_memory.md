# Search Memory — how a search learns its outcome

> After each `cct find` the layer watches what actually solved the task, drafts an outcome, and
> promotes it to a trusted record by confirmation or repetition. The record is the OUTCOME pattern
> (`outcome_pattern.md`), stored per project; the search output does not change yet.

This is the owner-approved design in short. M1 (the record, its render and lint, the per-project
store) and M2 (the draft lifecycle, the Stop-hook capture and confirmation gate, promotion/demotion,
`--note`/`skip`, the retro bridge) are implemented. Ranking, caching and display of learned outcomes
in the `find` output are later milestones — deliberately not here, so the search behaviour stays
unchanged.

## 1. The intent

A search intent is the query normalized by `tool_find`'s own rules (`outcome_query_norm`: lowercase,
fold the Russian yo to ye, drop filler and short words, strip endings). Its stable hash is the intent id
(`outcome_intent_id`). Many wordings of one task — "Resend callbacks", "resend callback" — land on
one record. The record keeps the wordings as `queries` match keys (level 2 of the match); the
normalized id is level 1.

## 2. The window

The outcome of a find is what solved the task NEXT in the same session, from the find until the
window closes. The window closes at the next find of the session, a new user prompt, or 15 minutes
(`tool_find_outcome`, the classifier's own gap). The classifier is the one source of truth for the
kind:

| Classifier kind | Record kind | Verified? |
|-----------------|-------------|-----------|
| `used` (a found tool ran) | `tool` | yes — the run is journaled |
| `other` (a different same-namespace tool ran soon) | `other-tool` | inferred — never a green check |
| `own_code` / `shell` / `web` / `subagent` / `answer` | the matching words kind | from the transcript |
| `unclear` / `nothing` | — | no draft |

`tool_find_outcome_actions` reads the window's tool_use actions (name + input) in memory only — the
raw material the draft masks into Do (the run argv) and Look (paths read). Nothing raw is persisted.

## 3. The draft lifecycle

The cheap Stop-hook record check (`claude_hook_outcome_draft`, kind `record`) calls
`outcome_draft_refresh` incrementally from a per-session watermark: heavy transcript parsing only
for the finds the watermark has not closed. It builds a DRAFT — Do (argv masked to placeholders),
Look (paths read), worked (rc 0) — and writes it to the project's local store. A new find of the same
intent resets the open window but keeps the repetition count.

Trust (design P2):

- **confirmation** — `cct find --note "<query>" "<Field>: ..."` (a bare text is `Outcome:`) merges
  the fields over the draft, lints, and writes the trusted record; a STOP prints why, writes nothing.
  `cct find --note "<query>" skip` dismisses a draft: marked seen, never trusted;
- **repetition** — two identical successful drafts of one intent (`OUTCOME_DRAFT_PROMOTE`) promote
  automatically, but only after the lint passes.

Demotion (design P3): a trusted record is dropped when the last three finalized drafts all differ
from it (drift). The lifecycle journals `memory.draft` / `memory.trusted` / `memory.demoted`.

## 4. The confirmation gate

A Stop hook's `systemMessage` reaches the HUMAN only — the agent never sees it, so a show cannot close
the confirmation loop (design §8.3, "asked to the agent"). The Stop check is therefore a GATE
(`claude_hook_gate_outcome`, kind `gate`, valve `CLAUDE_GATE_OUTCOME_PASS`): with new unconfirmed
drafts it answers `{'decision': 'block', 'reason': ...}`, and Claude Code hands the reason to the agent
as an instruction. The reason (`outcome_draft_block`) carries ONE line per new search whose draft is
neither a used tool nor nothing and not yet trusted — the draft summary plus the exact `--note`
command — never more than three per Stop, then: confirm or correct each in one line, or answer `skip`
— then stop. A shown draft is marked before the reason returns, so each draft blocks once only.

Silent (the turn ends): on `stop_hook_active` (the gate can never re-trigger itself); in a DSH
subagent/card session, where the retro block already carries the outcome — detected the same way the
journal marks DSH shells (`tool_usage`'s synthetic origin: a `continuous-` board session, a
`.claude/worktrees/dsh-*` worktree, or `DSH_SHELL=1` without a Claude Code console); outside a
`.clacoto/` project; under `TOOL_USAGE_OFF=1`; and under its valve. An explicit draft with no session
(a retro statement) is project-wide and always eligible.

## 5. The retro bridge

A subagent answer carries a `retro` block (`searched_not_found`, `hand_written`).
`outcome_from_retro(project, retro_dict)` records explicit drafts from it: a searched-not-found
entry becomes an `own-code` draft (or `answer-only` when nothing was done instead), a hand-written
entry an `own-code` draft with the helper's place as a Look reference. These are explicit drafts —
they still earn trust by repetition or `--note`, never a green check on an inference. Wiring the
retro reader into the agent host is a later card; this is the function it will call.

## 6. Storage and safety

Per project (`outcome_pattern.md` §5): trusted records committed in `.clacoto/memory/`, machine-local
drafts/counters gitignored in `.clacoto/memory/local/`. The root is the MAIN checkout — a worktree
writes the main store. No `.clacoto/` — a no-op. Writes are atomic; the local counters ride under an
exclusive file lock (parallel subagents share one store); every write is failure-soft.

Safety (design P6): values are placeholders, the masker runs before storage, a Do step is never
executed, and an inferred outcome is never shown as a verified green check. `TOOL_USAGE_OFF=1` turns
the automatic capture and the confirmation gate off (the usage journal's own switch); an explicit
`--note` or retro statement still writes.

## 7. What is not here yet

- ranking, caching and display of learned outcomes in the `find` output (the search behaviour is
  unchanged in M1/M2);
- the retro reader wired into the agent host (the bridge function exists, the caller is a later card);
- wiring `outcome_lint` into the deploy precheck as a gate (the lint exists and guards every trusted
  write; a repo-wide gate is a later step).

## Rakes

1. **Learning from a single success** — one lucky run becomes a trusted rule. Trust needs a
   confirmation or two identical successes, and drift demotes; an inference is never a green check.
2. **A heavy Stop hook** — parsing every transcript on every Stop holds the turn. The record check is
   incremental from a watermark, within the record budget, and failure-soft; the gate blocks with ≤ 3
   draft lines and is never budget-cut (a gate is not cut).
3. **A confirmation the agent never sees** — a Stop hook's `systemMessage` reaches the human only, so
   a show leaves the loop open: nobody answers `--note`. The check is a gate (`decision: block`), whose
   reason Claude Code hands to the agent as an instruction.
4. **A confirmation that re-triggers itself** — the block fires another Stop, which blocks again.
   `stop_hook_active` silence and the once-only shown mark break the loop; a DSH card stays silent
   (its retro block already carries the outcome).
5. **Raw values or command bodies in the store** — a secret in git, a command body mistaken for a
   words step. The masker plus placeholders run before storage; the lint stops what slips through.
6. **Memory fragmented per worktree or per session** — the knowledge does not compound. One store at
   the main checkout, one intent id across wordings, parallel writers under one lock.
