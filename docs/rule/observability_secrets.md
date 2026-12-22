# Observability Secrets — no secrets in the log

> The log travels beyond the machine: a secret that got into it is considered revealed.
> The SQL query log masks secrets by column name and by content; everything else goes
> through the same cleaner.

Search: no secrets in the log, sql query log masks values, logging_secret_clean, secret column list

## 1. No secrets in the log — neither in the trace nor in the query log

> The log travels beyond the machine: it is read in the console, copied into
> correspondence, handed to support and stored for months. **A secret that got into the
> log is considered revealed** — rotating it is cheaper than proving the opposite.

The most dangerous is not the trace but the **SQL query log**: it prints every query with
its values (`| Args: (...)`), and through them leaves everything the machine authorizes
with — an account password on a foreign site, a set of cookies after sign-in, a password
inside JSON settings, a connection string to a proxy.

`clacoto_tools/mysql_/mysql_log.py` takes care of this, and it is enabled in both cursors
of `mysql_.py` — calling it separately is not needed. The secret is recognized two ways at
once:

| Way | What it catches | Example |
|--------|-----------|--------|
| by column name | the value entirely | `SET password = %s`, `storage_state`, `proxy_url`, `token` |
| by content | a secret inside a non-secret | `"api_password": "…"` in JSON settings, a password in `scheme://user:pass@host` |

⚠ **The values stay.** Replacing the whole argument string with a label would make the
log useless: "UPDATE … WHERE id = %s" without values answers none of the debugging
questions. Only what is recognized as a secret is hidden.

⚠ **An empty value stays empty, it does not turn into a label.** "The password did not
arrive" — the most common trouble in these places, and it must be told apart at one
glance. The length is not shown: it is itself a hint to the one guessing.

⚠ **The query parsing is not complete, and that is deliberate.** An unfamiliar form — the
value is printed as is: the log must not go silent where the parsing tripped. This does not
weaken the protection, content secrets are caught anyway.

⚠ **The trimming rules live apart from the database log** — in
`clacoto_tools/logging_/logging_secret.py`, and they can be called from anywhere. It is
done this way because text goes outward not only from it: the body of a foreign site's
refusal also goes into the log and can also carry a password (the "Requests" tab). A second
copy of these regular expressions would diverge from the first on the very first day the
key list is extended — and would diverge **silently**: the log would look cleaned.

For your own log — one line:

```python
from logging_.logging_secret import logging_secret_clean

logger_info(f'site response: {logging_secret_clean(body)}')
```

⚠ **Guessing "looks like a token" is deliberately absent.** A forty-character string can be
both a key and a message identifier; cutting it out, we would lose exactly what the log is
read for. A secret is recognized **by the name next to it**.

What to do with a new secret column: add the name to `MYSQL_LOG_SECRET_COLUMNS` (or the key
to `MYSQL_LOG_SECRET_KEYS`). The comparison goes **by containment**, so `api_password`,
`password_hash`, and `user_token` fit under the already listed ones.

The same rule for the trace and for any of your `logger_info`: the **name** of the key and
the fact of the access go into the log, not the value. An access to the password — a
separate event ("someone pressed show"), and this is valuable; the password itself is not
needed there.

## 2. Why

The log is copied and stored outside the machine; one secret in it is already revealed.

## 3. Example

❌ Logging a raw query with a password literal.
✅ Run the query through the secret cleaner; the log shows the masked value.
