# Hook budget — choosing `budget_ms` for a hook

> A hook is paid on every tool call, so its budget is a ruler the live check measures against, not a
> safety cushion. The honest number is about twice the measured median, minimum 100 ms; over one
> second the card must say why in `budget_why`.

Search: choose hook budget, hook timing budget, measured median budget, deploy hook budget, budget_why sentence

The card key is documented with the hook shape on [`pattern_hook.md`](pattern_hook.md); the live
check is the `hooks` line of `deploy_precheck`, described on `docs/tool/deploy_precheck.md` § 5.

## 1. What it is for

A hook runs on every tool call, so a budget that is a guess either waves a regression through or
holds a healthy deploy. The number must come from a measurement of the hook's own start, and the
live check must use the same measurement to judge it.

## 2. What counts as one

The `budget_ms` key of a hook's `HOOK` card: a positive integer in milliseconds. The live check
starts the checked hook cold, three times, each in a fresh process and a temporary `HOME`, and takes
the **median** as the everyday number. A budget over 1 s additionally needs a non-empty
`budget_why` sentence in the card (`hook_budget`).

## 3. Where it lives

The number is in the `HOOK` card of the hook module. The measurement and its verdicts are in
`src/clacoto/deploy_/deploy_hooks.py` (`DEPLOY_HOOKS_LOAD_PER_CPU = 0.5`); the declaration is read
statically from the card by `code_lint` and by the live check. The surrounding pattern is
[`pattern_hook.md`](pattern_hook.md); the protocol is `docs/tool/claude_hook_protocol.md`.

## 4. The shape

1. Measure the hook as the live check does:

   ```bash
   PYTHONPATH=src:. python -m clacoto.deploy_.deploy_hooks .
   ```

   The check starts the hook three times cold and names the measured median next to the budget in
   every timing finding. Run it a few times by hand from a cold start if you want the spread.
2. Set `budget_ms` to about twice that median, never below 100 ms. Twice, because a process start
   wobbles with the weather; the floor, because below it the number measures the interpreter.
3. If the result is over 1 s, add the `budget_why` string saying why this hook may take that long;
   the number stands on the sentence, and the live check still measures it.
4. Run the live check again. A measured median over the budget is `look`; a budget more than 5x the
   median is a `look` naming the median as `budget too loose to detect regressions`; only the fastest
   of five cold runs past twice the budget, on a machine whose load per CPU is under 0.5, makes a
   `stop`. A verdict containing such a timing stop is never cached.

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `hook_budget` | stop | lint | a `budget_ms` above 1 s has a non-empty `budget_why` in the card | a hook runs on every tool call, so a long budget needs its reason written down |

## 6. Exceptions

- A hook that genuinely needs more than 1 s may keep the budget when `budget_why` says why; the live
  check still measures it.
- Past twice the median the live check asks the machine first: load per CPU over 0.5 makes the
  finding a `look` naming the load.
- On a quiet machine it runs two more cold starts; only the fastest of five past twice the budget is
  a `stop`. A slow moment the fastest run denies stays a `look` (`not reproducible`).
- A budget left untouched is debt at `look`; a changed card is judged at `stop`.

## 7. Moving old ones

Take an old hook's budget when the hook is moved to the shape: measure its cold start, replace the
guess with the measured number, add `budget_why` if it exceeds 1 s, and run `deploy_hooks` to see
whether the median, the spread or the load still disagrees. The old number is not trusted; the
measurement is taken on the current machine, not copied from the old card.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0ae24b39
-->
