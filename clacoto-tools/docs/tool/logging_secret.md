# Logging secret — remove credentials from text before it reaches a log

> One shared scrubber for queries, response bodies, and settings: replace only the value beside a known secret key, connection string password, or authorization header.

Search: scrub secrets from log text, password in a log line, mask authorization header, redact connection string password, clean sql values for journal

## 1. What it is for

`logging_secret_clean(text)` removes secret values from readable text. It recognizes a JSON
key from its list, a password inside a connection string, and the value of a secret header —
`authorization`, `proxy-authorization`, `cookie`, `set-cookie`, `x-api-key`, `x-auth-token`,
`api-key` or `proxy` (a leading scheme word such as `Bearer` stays). The value is replaced with
`•••`, so the line keeps its structure and the place of the secret.

This is the shared rule set used by the query journal and other outward text. It is content
based, not a guess by length or entropy.

## 2. How to call

```python
from clacoto_tools.logging_.logging_secret import logging_secret_clean

safe = logging_secret_clean('{"api_password": "1234", "url": "socks5://u:p@host"}')
```

The function returns the cleaned text. It is a plain string-to-string call with no connection
and no configuration.

## 3. Worked example

Clean a settings payload before printing it in a diagnostic:

```python
from clacoto_tools.logging_.logging_secret import logging_secret_clean

raw = '{"api_password": "1234", "name": "demo"}'
print(logging_secret_clean(raw))
```

The output keeps `name` and shows `"api_password": "•••"`. A connection string such as
`socks5://user:pass@host` becomes `socks5://user:•••@host`.

## 4. Known problems

- The scrubber knows a fixed list of key names. A secret under an unknown key, or a bare token
  with no key beside it, is not removed. Do not pass raw credentials just because the helper
  exists.
- A long random string can be a key or an identifier. The module does not guess by length; it
  cuts by the name next to the value.
- The mark is `•••`, not asterisks. Asterisks may occur in real values.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2edccb6a
logging_secret ba6e4869
-->
