# email_address — a mail address from a name, the way people create them

> Gluing a name to a domain gives a uniform list that reads as script-made. `email_address` mixes the shapes people actually use, with a domain share and an optional digit tail.

Search: email address from a person's name, mail addresses that do not look generated, name shapes for mailbox local part, plausible address with domain weights

## 1. Purpose

`email_address_from_name(first, last, domains, taken, rand)` builds an address from a name, a weighted domain map and a set of taken addresses. `email_address_local(first, last, rand)` returns only the left side; `email_address_latin(text)` transliterates and keeps Latin letters. The CLI takes a first name, an optional surname, `--domains`, `-n/--count` and `--seed`.

Use it to create a plausible mailbox for a person. It does not check that the address exists or that mail is delivered.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.email_.email_address Ivan Petrov --domains gmail.com,ukr.net:2 -n 5 --seed 42
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.email_.email_address Anna --domains example.com
```

`first` is a name (Cyrillic or Latin); `last` is optional; `--domains` is a comma-separated list, `domain:weight` sets the share; `-n` is how many addresses; `--seed` makes the output repeatable. From Python, `domains` is a mapping `{domain: weight}` or a plain list with equal weights, and `email_address_from_name` returns an empty string when no domain is given or the name has no Latin letter.

## 3. How it works

`email_address_latin` transliterates Cyrillic letter for letter, lowercases and drops everything that is not a Latin letter (digits, emoji, punctuation). The local part is built from a weighted shape list: first name, first.last, firstlast, first_last, first-last, initial plus surname, surname plus initial, and similar. A surname-less name uses only the `first` shape; an empty first name drops the shapes that need it. A bare first name always gets a tail, because a bare name is usually already taken: `EMAIL_ADDRESS_TAILS_FORCED` drops the empty-tail variant whenever the local part equals the bare first name (also when the `first` shape is chosen with a surname), while a form with a surname may have no digits (`o.petrova@example.net` may still be free). The tail is a number, a year, a two-digit year or a single digit; separators are mixed.

A tail is added sometimes, not always. The tail weights are 34% without digits, 26% with digits, 22% with a year, 10% with a two-digit year and 8% with a single digit; the separator before digits is none in 74% of cases, a dot in 13% and an underscore in 13%. Left parts are capped at 30 characters. With few names and many addresses the short forms run out, the duplicate guard fires and digits appear where they were not planned — the shares collide with uniqueness. Consecutive separators and separators at the edges are collapsed. The address is capped at the local-part length limit. The domain is picked by weight. A collision with `taken` rebuilds up to ten times, then returns the last address as is. `rand` is an argument so a test can pass `random.Random(42)`.

## 4. Known problems

- **The address is not checked for existence.** Delivery is a separate concern; use `mail_box` for a real inbox.
- **An empty string is a valid answer.** No domain or no Latin letter in the name returns `''`; the caller counts skips. On a collected list of 503 buyers the skips were about a tenth.
- **A trailing underscore in the package name is deliberate.** Without it the package would shadow the standard-library `email`, and `import email.mime` would resolve elsewhere for the whole process; the rule is in `docs/rule/naming.md` §1.
- **A fixed seed repeats the set.** Use a fresh random source for real guests; pass a seeded one only for a reproducible test.
- **A collision after ten tries is returned anyway.** `taken` is best-effort, not a uniqueness guarantee.
- **The domain share is a weight, not a quota.** A small batch can be unbalanced.
- **A Cyrillic name is transliterated letter for letter.** It is not a spelling dictionary; unusual names may produce odd Latin forms.
- **Digits in the name are dropped.** A nickname tail does not carry into the address.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b59270a6
email_address d5e8c3d9
-->
