# phone_country — a phone number to its canon and operator code

> Numbers arrive with spaces, dashes, a local prefix or a foreign country. `phone_country` turns them into one canonical form, extracts the Ukrainian operator code and can generate plausible Ukrainian numbers.

Search: phone number canonical form, operator code from a number, plausible ukrainian mobile generation, normalize phone from contact

## 1. Purpose

`phone_parse(raw)` returns `{phone, operator_code, valid}`: the `+...` canon, the `0XX` operator code for a Ukrainian mobile, and whether the number is a valid Ukrainian mobile. A foreign number gets a canon without a code. `phone_ua_make(rand)` generates a plausible Ukrainian mobile with a real operator code. The CLI parses the given numbers or generates with `--make N`.

Use it wherever numbers are stored: a Telegram subscriber, an order card, a table export. One canon and one operator table for the whole project.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.phone_.phone_country +380671234567 0671234567 +998901234567
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.phone_.phone_country --make 5
```

The positional numbers are parsed as they are; `--make N` prints N generated Ukrainian numbers instead. From Python, `phone_parse` and `phone_ua_make` return the same shapes.

## 3. How it works

`phone_parse` keeps the digits, turns a local ten-digit `0XX...` into `380XX...`, and builds `+<digits>`. A Ukrainian mobile is exactly `+380` plus nine digits; its operator code is `0` plus the two digits after `380`. A foreign number keeps its digits and canon but has an empty operator code and `valid=False`. An empty input gives an empty `phone`. `phone_ua_make` picks a real operator code from the numbering-plan table and appends seven random digits.

The parser raises nothing: a string with no digit is an empty canon, not an exception. Whether to store a foreign number is the caller's call; the module only describes it.

## 4. Known problems

- **A foreign number is not “invalid” in a general sense.** It is canonical but `valid=False` because `valid` means a Ukrainian mobile; store it if the caller needs it.
- **A number with an extension keeps its digits.** The parser has no extension concept; an extra digit makes the number fail the exact length.
- **The operator code is a table, not a live lookup.** A ported number keeps its original code; the code does not prove the current operator.
- **Uniqueness is the caller's job.** `phone_ua_make` can repeat at large counts; deduplicate on insert.
- **A generated number is plausible, not real.** Do not use it as a verified contact.
- **The canon has no formatting.** A display format is a separate concern; the stored value is `+...`.
- **Only Ukraine has an operator code.** Other countries get a canon without a code.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0013418e
phone_country da75aa65  unverified
-->
