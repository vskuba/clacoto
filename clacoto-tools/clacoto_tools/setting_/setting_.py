"""Settings in the database: read, write and delete in general, user or node scope.

Search: read a setting from the database, setting in user or node scope, write a setting to the database
Documentation: setting_scopes

`setting_get`, `setting_set` and `setting_delete` each take the pair `(user_id,
node_id)`; empty means `IS NULL` — the general row, not "any row". Values are stored
by `str(value)`, so a number or a boolean comes back as a string.
"""
from typing import Any

from clacoto_tools.mysql_.mysql_ import mysql_get_db_async


async def setting_get(
        key: str,
        default: Any | None = None,
        user_id: int | None = None,
        node_id: int | None = None
) -> Any | None:
    """Read a setting from the database — in its own scope: general, user or node.

    Search: read a setting from the database, setting in user or node scope, config value with a default

    Args:
        key: setting name.
        default: what to answer when the row is missing.
        user_id: user scope; empty — a general setting.
        node_id: node scope; empty — a general setting.

    Returns:
        The value as it lies in the database, otherwise `default`.

    ⚠ The scope is set by the pair `(user_id, node_id)`, and an empty value here means
    `IS NULL`, not "any": a general setting and a user one are different rows, and a
    query without `user_id` will not find the user one.

    ⚠ Values are stored as strings (`setting_set` does `str(value)`): a number and a
    boolean come back as `'1'`, not as `1` or `True`.
    """
    async with mysql_get_db_async() as db:
        condition, params = _scope_condition(user_id, node_id)
        await db.execute(
            f"SELECT value FROM setting WHERE `key` = %s AND {condition}",
            [key, *params]
        )
        result = await db.fetchone()

        if result:
            return result['value'] if isinstance(result, dict) else result[0]

        return default


async def setting_set(
        key: str,
        value,
        user_id: int | None = None,
        node_id: int | None = None,
        dynamic: int = 0,
) -> bool:
    """Write a setting — update an existing one or create a new one.

    Search: write a setting to the database, save a config value for a user or a node, update or create a setting row

    Args:
        key: setting name.
        value: the value; converted to a string.
        user_id: user scope; empty — a general setting.
        node_id: node scope; empty — a general setting.
        dynamic: the mark "the value is driven by a program, not a human" — see `setting_state`.

    Returns:
        bool: always `True`; failure arrives as an exception.

    ⚠ The upsert is assembled by hand: the unique index does not catch duplicates when
    the scope columns hold `NULL`. Hence the order "UPDATE → check presence → INSERT",
    and under a race of two processes the row can still double.
    """
    async with mysql_get_db_async() as db:
        # The unique index does not catch duplicates with NULL in the scope columns — own upsert
        condition, params = _scope_condition(user_id, node_id)
        await db.execute(
            f"UPDATE setting SET value = %s, dynamic = %s WHERE `key` = %s AND {condition}",
            [str(value), dynamic, key, *params]
        )
        if not db.rowcount:
            # rowcount is 0 also when the value did not change — check the row's presence
            await db.execute(
                f"SELECT id FROM setting WHERE `key` = %s AND {condition}",
                [key, *params]
            )
            if not await db.fetchone():
                await db.execute(
                    "INSERT INTO setting (`key`, value, user_id, node_id, dynamic) VALUES (%s, %s, %s, %s, %s)",
                    (key, str(value), user_id, node_id, dynamic)
                )
        await db.connection.commit()
    return True


async def setting_delete(
        key: str,
        user_id: int | None = None,
        node_id: int | None = None
) -> bool:
    """Delete a setting in its own scope — general, user or node.

    Search: delete a setting row, remove a config value in its scope, forget a stored setting for a user

    Args:
        key: setting name.
        user_id: user scope; empty — a general setting.
        node_id: node scope; empty — a general setting.

    Returns:
        bool: always `True`, including when there was nothing to delete.

    ⚠ Empty `user_id`/`node_id` mean `IS NULL`, not "any": a call without them
    removes the general setting and does not touch user ones.
    """
    async with mysql_get_db_async() as db:
        condition, params = _scope_condition(user_id, node_id)
        await db.execute(
            f"DELETE FROM setting WHERE `key` = %s AND {condition}",
            [key, *params]
        )
        await db.connection.commit()
    return True


def _scope_condition(user_id: int | None, node_id: int | None) -> tuple[str, list]:
    """Setting scope condition: the pair (user_id, node_id), where None means IS NULL."""
    conditions = []
    params: list = []

    if user_id is None:
        conditions.append("user_id IS NULL")
    else:
        conditions.append("user_id = %s")
        params.append(user_id)

    if node_id is None:
        conditions.append("node_id IS NULL")
    else:
        conditions.append("node_id = %s")
        params.append(node_id)

    return " AND ".join(conditions), params
