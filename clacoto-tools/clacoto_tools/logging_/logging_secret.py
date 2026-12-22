"""Cutting secrets out of text that goes into the log.

Search: cut secrets out of log text, password never into the log, scrub tokens from a logged query
Documentation: logging_secret

One set of rules for everyone who writes readable text outwards: a database query
(`mysql_/mysql_log.py`), the body of another site's response, the content of settings. The rules
here are **one set**, because a second copy drifts from the first on the very first day
when the list is extended — and drifts silently: the log looks cleaned.

## What counts as a secret

Three signs, and all by content, not by origin:

| Sign | Example |
|---------|--------|
| a JSON key from the list | `{"api_password": "1234"}` → `{"api_password": "•••"}` |
| a password in a connection string | `socks5://user:pass@host` → `socks5://user:•••@host` |
| a header with a secret value | `Authorization: Bearer abc` → `Authorization: Bearer •••` |

⚠ **We replace the value, not the whole line.** A struck-out line says
nothing; a line with `•••` in the password's place shows both the structure and the place
where the secret was — from it you can see exactly what was cut.

⚠ **The mark is three dots, not asterisks.** Asterisks appear in the values
themselves, and `***` in the log would be read as part of the data.

## What is not here

No guessing "looks like a token". A string of forty characters can be a key and a
message identifier alike; cutting it out, we would lose exactly what the log is
read for. A secret is recognized **by the name next to it**, and the list of names is kept by hand.
"""

import re

# What we replace the secret with.
LOGGING_SECRET_MARK = '•••'

# Keys whose value is secret. Substring matching, so
# both `companion_password` and `api_password` fit.
LOGGING_SECRET_KEYS = ('password', 'passwd', 'secret', 'token', 'api_key',
                       'apikey', 'private_key', 'cookie')

# A "key: value" pair in JSON. ⚠ Quotes can be escaped — when the JSON itself
# lies as a string inside another JSON — hence `\\?` in three places. The value is
# different in these contexts: in a JSON string the quotes are escaped and inside the value there are none,
# while in plain JSON the value can hold \" — the tail after it is secret too.
# The branch is chosen by the lookbehind on the opening quote: \" is the JSON-string context.
_JSON_PAIR = re.compile(
    r'(\\?"[^"\\]*(?:' + '|'.join(LOGGING_SECRET_KEYS) + r')[^"\\]*\\?"\s*:\s*\\?")'
    r'(?:(?<=\\")[^"\\]+(\\?")'
    r'|(?:\\.|[^"\\])+(?<!\\)("))', re.IGNORECASE)

# Password in a connection string: `scheme://user:pass@host`.
_URL_AUTH = re.compile(r'(://[^\s/@:]+:)([^\s/@]+)(@)')

# Header names with a secret value — both in a JSON pair and in plain text `Name: value`.
# The value is cut whole, but if a scheme word stands at the start (`Bearer`, `Basic`…), it
# stays: the scheme says what kind of authorization it is, and the secret is in the rest. The names from
# LOGGING_SECRET_KEYS are not added: there the scheme would be replaced together with the value. The order of
# alternatives does not matter — on a failure the regex falls back to the next one. An array value
# (`"authorization": ["Bearer …"]`, the way Symfony writes headers) is cut by its first element.
_HEADER_VALUE = re.compile(
    r'(?i)(\b(?:proxy-authorization|authorization|set-cookie|cookie|x-api-key'
    r'|x-auth-token|api-key|proxy)\\?["\']?\s*[:=]\s*(?:\[\s*)?\\?["\']?)'
    r'((?:[^\\\n"\\]|\\(?!"))+)')

# The scheme word at the start of a header value (`Bearer `, `Basic `…) — stays before the mark.
_HEADER_SCHEME = re.compile(r'[A-Za-z][A-Za-z0-9+.\-]{0,20}\s+(?=\S)')


def logging_secret_clean(text: str) -> str:
    """Text without secrets: JSON pairs, the connection-string password, and the values of secret
    headers replaced with the mark.

    Search: text without secrets, replace password pairs and connection string passwords, strip secret header values from log text

    Args:
        text: any text going into the log.

    Returns:
        str: the same with the values cut out. A non-string is returned as is:
        calling this on a number or `None` is legal for a caller who does not know
        in advance what it was given.
    """
    if not isinstance(text, str) or not text:
        return text

    text = _HEADER_VALUE.sub(_header_value_mask, text)
    text = _JSON_PAIR.sub(lambda m: m.group(1) + LOGGING_SECRET_MARK + (m.group(2) or m.group(3)), text)

    return _URL_AUTH.sub(lambda m: m.group(1) + LOGGING_SECRET_MARK + m.group(3), text)


def _header_value_mask(m: re.Match) -> str:
    """`Name: value` → `Name: <scheme >•••`: the name and separator stay, the value is cut."""
    scheme = _HEADER_SCHEME.match(m.group(2))
    return m.group(1) + (scheme.group(0) if scheme else '') + LOGGING_SECRET_MARK