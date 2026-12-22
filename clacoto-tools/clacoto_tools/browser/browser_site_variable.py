"""Site variables for runs: `{{login}}`, `{{password}}`, the cabinet address.

Search: site variables for runs login password cabinet, variables a scenario substitutes, manage site run variables
Documentation: browser_login

Scenarios refer to variables by name, and the value is needed once per site, not
in every scenario. Hence two words on the storage form: secret values are encrypted
in the database (`browser_secret`), the key is in the project environment. In a list a secret is
never handed out: the raw value is a separate project action, and access to it
shows in the request journal as an event, not dissolving into an ordinary page view.

The module knows nothing about rights and pages: the list, saving, values for a
run, and deletion — the project's entry point wraps them with its own rights.
"""

import re

from clacoto_tools.browser.browser_secret import browser_secret_decrypt, browser_secret_encrypt
from clacoto_tools.mysql_.mysql_ import mysql_get_db_async

# What closes a secret value in the list. Not an empty string: an empty field reads
# as "the variable is unfilled", and a person would create it anew over an intact one.
BROWSER_SITE_VARIABLE_MASK = '••••••••'

# The variable name — what stands inside `{{…}}`: exactly what the scenario
# substitution parses. A space or a bracket in the name would give a variable one cannot
# refer to.
BROWSER_SITE_VARIABLE_NAME_RE = re.compile(r'^[A-Za-z0-9_-]+$')


async def browser_site_variable_list(site_id: int) -> list:
    """Site variables in display order; secret values — under a mask, always.

    Search: site variables in display order secrets masked, list site variables, show variables with secrets hidden

    Nobody shows the raw value here: the list is drawn on every site switch, and
    handing passwords out in a batch into an answer that will settle in a proxy journal and in
    the browser history is pointless. Whether the secrets key is ready —
    `browser_secret_ready()` will say: without it a secret cannot be created, and a person should
    see the reason, not a refusal without an explanation.
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT id, site_id, name, value, is_secret, description, position, updated_at '
            '  FROM browser_site_variable WHERE site_id = %s ORDER BY position, id',
            (int(site_id),))
        rows = await db.fetchall() or []

    items = []
    for row in rows:
        row = dict(row)
        row['is_secret'] = bool(row.get('is_secret'))
        # A plain value goes through the same parsing: without the `enc:v1:` marker
        # decryption returns the string as is, and with a foreign marker it will honestly say
        # that it does not read.
        row['value'] = (BROWSER_SITE_VARIABLE_MASK if row['is_secret']
                        else browser_secret_decrypt(row.get('value')))
        items.append(row)

    return items


async def browser_site_variable_values(site_id: int) -> tuple:
    """Site variables for a run: `(plain, secret)` — both decrypted.

    Search: site variables for a run both decrypted, variable values for execution, plain and secret values

    Two bags, not one with a flag: the consumer must not get the chance to log
    everything in a heap. Plain ones land in the run journal as is, secret ones are smeared
    in the trace and in error text (`browser_scenario_mask`).
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT name, value, is_secret FROM browser_site_variable '
            ' WHERE site_id = %s ORDER BY position, id', (int(site_id),))
        rows = await db.fetchall() or []

    plain, secret = {}, {}
    for row in rows:
        target = secret if row.get('is_secret') else plain
        target[row['name']] = browser_secret_decrypt(row.get('value'))

    return plain, secret


async def browser_site_variable_save(variable_id: int, site_id: int, name: str,
                                    value: str = '', is_secret: bool = False,
                                    description: str = '') -> int:
    """Create or rewrite a site variable; returns the row id.

    Search: create or rewrite a site variable, save a site variable, upsert a run variable

    An empty `value` on an edit means "do not touch the value": the secret field on
    the page is shown masked, and if we sent it as is, a line of dots would become the
    password. Truly clearing a value — deleting the variable.

    Changing `is_secret` rewrites the value whole (a plain value turned secret
    is encrypted anew), otherwise the database would keep a string whose look does not match
    the mark, and deciding "encrypt or not" would come down to guessing by content.

    Raises:
        ValueError: the name is unlike a scenario substitution, the secrets key is unset,
            or the site already has such a name.
        KeyError: an edit of a variable that does not exist — otherwise it would silently do nothing.
    """
    name = str(name or '').strip().strip('{}').strip()
    if not BROWSER_SITE_VARIABLE_NAME_RE.match(name):
        raise ValueError('a variable name — letters, digits, `_` and `-` only '
                         '(no curly braces)')

    row = None
    if variable_id:
        async with mysql_get_db_async() as db:
            await db.execute('SELECT * FROM browser_site_variable WHERE id = %s',
                             (int(variable_id),))
            row = await db.fetchone()
            if not row:
                raise KeyError('variable not found')
            await _name_free(db, site_id, name, skip_id=int(variable_id))
            if value:
                stored = _value_store(value, is_secret)
            elif bool(is_secret) == bool(row.get('is_secret')):
                # The mark did not change and no new value was sent — we keep the previous one.
                stored = row.get('value') or ''
            else:
                # The mark changed — we re-lay the previous one: decrypt and,
                # if needed, encrypt back.
                stored = _value_store(browser_secret_decrypt(row.get('value')), is_secret)
            await db.execute(
                'UPDATE browser_site_variable'
                '   SET site_id = %s, name = %s, value = %s, is_secret = %s, description = %s '
                ' WHERE id = %s',
                (site_id, name, stored, int(is_secret), description, int(variable_id)))

            return int(variable_id)

    async with mysql_get_db_async() as db:
        await _name_free(db, site_id, name)
        await db.execute(
            'SELECT COALESCE(MAX(position), -1) + 1 AS next FROM browser_site_variable '
            ' WHERE site_id = %s', (site_id,))
        position = int((await db.fetchone() or {}).get('next') or 0)
        await db.execute(
            'INSERT INTO browser_site_variable '
            '(site_id, name, value, is_secret, description, position) '
            'VALUES (%s, %s, %s, %s, %s, %s)',
            (site_id, name, _value_store(value, is_secret), int(is_secret),
             description, position))

        return int(db.lastrowid)


async def browser_site_variable_remove(variable_id: int) -> None:
    """Remove a variable. A nonexistent one — also success: the result is the same.

    Search: remove a variable idempotently, delete a site variable, drop a run variable
    """
    async with mysql_get_db_async() as db:
        await db.execute('DELETE FROM browser_site_variable WHERE id = %s', (int(variable_id),))


async def _name_free(db, site_id: int, name: str, skip_id: int = 0) -> None:
    """The name is unique within the site — a twin would give a second bag under the same `{{name}}`."""
    await db.execute(
        'SELECT 1 FROM browser_site_variable '
        ' WHERE site_id = %s AND name = %s AND id <> %s LIMIT 1',
        (site_id, name, int(skip_id)))
    if await db.fetchone():
        raise ValueError(f'variable "{name}" already exists for the site')


def _value_store(value: str, is_secret: bool) -> str:
    """The value in the form it lands in the database with: a secret — ciphertext with the marker.

    The key's refusal — a ValueError, not a server breakage: this is an unfinished installation setup,
    and a person needs to be told exactly what is missing.
    """
    if not is_secret:
        return str(value or '')
    try:
        return browser_secret_encrypt(value)
    except RuntimeError as error:
        raise ValueError(str(error))
