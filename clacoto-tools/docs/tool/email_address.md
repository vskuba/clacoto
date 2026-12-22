# Email address — a mail address from a name, the way people create them

> Gluing a name to a domain is one line. The trouble is that one line gives uniformity,
> and it is visible at once: five hundred addresses like `ivan.petrov7@gmail.com`
> differ only by a digit and read as a list made by a script.

## 1. Why

The module iterates the forms by which people actually create mail: one name, the name with
a surname joined by a dot, joined, with an initial, surname first — and adds digits **not
always**. The shares are tuned so the finished list does not give itself away.

⚠⚠ **A bare name must have a distinguisher.** `sergey@example.com` and `anton@example.net`
were taken apart two decades ago: nobody registers such a mailbox today, you inherit it. The
one-name form has an empty tail dropped for this reason (`EMAIL_ADDRESS_TAILS_FORCED`) — on
live domains a distinguisher is always there. Forms with a surname may still have no
digits: `o.petrova@example.net` may still be free.

⚠⚠ **The trailing underscore in the package name is mandatory.** `email` is a standard
library module, and a package without the underscore would shadow it for the whole
process: after such neighbors `import email.mime` leads somewhere else, and
it breaks for whoever sends mail. The rule — `docs/rule/naming.md`, §1.

## 2. How to call

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.email_.email_address Иван Петров \
    --domains "gmail.com:100,ukr.net:45,i.ua:25" -n 10 --seed 7
```

| Function | Contract |
|---------|----------|
| `email_address_from_name(first, last='', domains=(), taken=(), rand=None) -> str` | the whole address; `''` — the name yielded no Latin or no domains were given |
| `email_address_local(first, last='', rand=None) -> str` | only the left part: the name form and, sometimes, digits |
| `email_address_latin(text) -> str` | a name in address form: transliteration, lowercase, only `a-z` |

`domains` — a mapping `{domain: weight}` (the weight sets the share in the output) or a plain
list (all equal). `taken` — already taken addresses: a colliding one is rebuilt
with other digits.

## 3. ⚠ An empty string is an answer, not a refusal

Names in collected databases come as anything: emoji, punctuation only, `S·Z`.
You cannot drop the whole run on them, so `email_address_from_name` returns `''`, and the
caller counts the skips and shows their number. On a live base of 503 collected
buyers the skips turned out to be about a tenth.

## 4. ⚠ `rand` is an argument, not a global `random`

Variety is checked by counting: "on four hundred names this many forms came out".
Such a check needs a reproducible source of randomness, otherwise the test passes
sometimes and fails other times. Pass `random.Random(42)` — get the same set.

## 5. What comes out

Measurement on four hundred distinct names (`seed=3`):

| Feature | Share |
|---------|------|
| without digits | 35% |
| with a dot | 44% |
| with an underscore | 22% |
| joined, no separators | 33% |
| left-part length | 4–22 characters, on average 12 |

⚠ The "without digits" share drops when **there are few names and many addresses are
needed**: the short forms run out, the duplicate guard fires, and digits appear where they
were not planned. This is not the weights failing but their collision with uniqueness — on
four hundred distinct names the share matches the stated one.

## 6. What is not here

A check that the address **exists**. The module is about how an address looks, not
about whether mail arrives: delivery is `mail_box.py`'s and the mail server's business.