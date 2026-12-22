"""Encrypting values that are dangerous to keep in the database in plain text.

Search: encrypt values dangerous to keep in plain text, protect secrets in the database, encrypt and decrypt stored values
Documentation: browser_login

**Why encryption, not a hash.** A hash is a one-way function, the original value
cannot be extracted from it at all; it answers "is this the same value?"
(that is how a login password is checked), but not "what was the value there". We need the
password of someone else's site in full: it is substituted into a form field and shown to a person in the
cabinet. So a reversible transformation is needed — encryption with a key.

**What it protects from.** The key lives in the environment (`.env`), not in the database, and does not
travel with it. A database dump, a backup file, an open DB web console, an SQL injection, a stolen
data volume — all of these hand the attacker ciphertext from which, without the key, nothing
follows. This is exactly the case closed here: full database backups are taken
regularly, and without encryption the password of someone else's site would lie in every one of them in plain
text.

**What it does not protect from, and it matters to understand this.** The application must be able to decrypt
— otherwise the value cannot be substituted into a form. So anyone who got both the code on the server and
`.env` also gets the values. Likewise encryption gives nothing against someone who
has access to the cabinet itself: there the value is shown raw, and that is why it is
stored that way. Encryption separates two different things — "reached the database" and "reached the
application" — and makes the first useless without the second.

**Format.** `enc:v1:<ciphertext>`. The prefix is needed to tell encrypted from
plain: one column holds both plain values (a stand's address, a login, a version
number) and closed ones. Without a marker one would have to guess by the string's look. The version number —
so that an algorithm change does not require guessing what an old record was encrypted with.

Fernet (AES-128-CBC + HMAC-SHA256) is taken from `cryptography`: it verifies the signature on
decrypt and does not let you silently get junk out of a substituted string. A homemade
bicycle with AES here would be exactly the place where people make mistakes.
"""

import os

from clacoto_tools.logging_.logging_ import logger_info

# The environment variable holding the key. The key is 32 bytes in base64, as
# `Fernet.generate_key()` issues them; the repository has none and cannot, `.env.dist`
# holds an empty value with an explanation, to production it travels as a CI secret.
BROWSER_SECRET_ENV_KEY = 'BROWSER_SECRET_KEY'

# The marker of an encrypted value. A version in the prefix: if the algorithm changes — it
# becomes `v2`, and old records stay readable until they are rewritten.
BROWSER_SECRET_PREFIX = 'enc:v1:'

# What we show instead of the value if there is no key or it is the wrong one. Silently handing out an empty
# string is not on: a person would decide the variable is unfilled and create it anew
# over an intact record.
BROWSER_SECRET_UNREADABLE = '<cannot decrypt: check BROWSER_SECRET_KEY>'


def browser_secret_ready() -> bool:
    """Whether there is a working key. By it the page decides whether secrets can be created.

    Search: is there a working encryption key, can secrets be created, secret key availability
    """
    return _fernet() is not None


def browser_secret_is_encrypted(value: str) -> bool:
    """The value is already encrypted — by the marker, not by the string's look.

    Search: is the value already encrypted by marker, detect an encrypted value, is this secret ciphertext
    """
    return str(value or '').startswith(BROWSER_SECRET_PREFIX)


def browser_secret_encrypt(value: str) -> str:
    """
    Encrypt a value. Returns: `enc:v1:<ciphertext>`.

    Search: encrypt a value with a marker, encrypt a secret for storage, protect a value

    Raises:
        RuntimeError: no key. Exactly an exception, not a silent save in plain
            text: a person marked the value secret and is entitled to consider it
            secret and stored so. A silent substitution of behavior here is the worst outcome
            possible, because it would be discovered at a leak.

    We do not encrypt an already encrypted value again: editing a neighbor field of the string must not
    wind up layers — such a thing could be decrypted only the same number of times in a row.
    """
    value = str(value or '')
    if browser_secret_is_encrypted(value):
        return value

    fernet = _fernet()
    if fernet is None:
        raise RuntimeError(
            f'{BROWSER_SECRET_ENV_KEY} is unset — there is nowhere to store a secret value')

    return BROWSER_SECRET_PREFIX + fernet.encrypt(value.encode()).decode()


def browser_secret_decrypt(value: str) -> str:
    """
    Decrypt a value. Not marked with the label — return as is.

    Search: decrypt a value or return as is, decrypt a stored secret, read an encrypted value

    Not marked — means it lay plain: an ordinary variable or a record created
    before encryption appeared. Such a thing we return unchanged, otherwise the page would
    stop showing everything created earlier.

    A decrypt failure does not crash the request: a broken or foreign string is one
    variable, and the list is drawn whole. Instead of the value goes `BROWSER_SECRET_
    UNREADABLE`, and a person sees that the record exists but the key does not fit it.
    """
    value = str(value or '')
    if not browser_secret_is_encrypted(value):
        return value

    fernet = _fernet()
    if fernet is None:
        return BROWSER_SECRET_UNREADABLE

    try:
        return fernet.decrypt(value[len(BROWSER_SECRET_PREFIX):].encode()).decode()
    except Exception as error:
        logger_info(f'browser_secret: value not decrypted: {type(error).__name__}: {error}')

        return BROWSER_SECRET_UNREADABLE


def _fernet():
    """
    The cipher by the key from the environment, or `None` if there is no key or it is unfit.

    We do not cache: `Fernet` is cheap to create, and a cache would outlive a `.env` edit and
    force restarting the process just to change the key. We read the environment every time so that
    the key delivered by deploy is picked up by a container restart and only by it.

    The import is inside the function: the library is needed only by those who work with secrets, and
    the module is also read in schema tests, where its presence must not be a condition.
    """
    key = str(os.getenv(BROWSER_SECRET_ENV_KEY) or '').strip()
    if not key:
        return None

    try:
        from cryptography.fernet import Fernet

        return Fernet(key.encode())
    except Exception as error:
        logger_info(f'browser_secret: key {BROWSER_SECRET_ENV_KEY} is unfit: '
                    f'{type(error).__name__}: {error}')

        return None
