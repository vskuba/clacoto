"""The base MySQL repository: find, add, update and delete rows of one table by criteria.

Search: repository base find rows by criteria, mysql table repository find_one_by find_by, base class for a mysql table
Documentation: mysql_repository

A subclass names its table (`table_name_get`) and inherits the row operations: `find`,
`find_one_by`, `find_by`, `count_by`, `add`, `add_many`, `update`, `delete`, `delete_by`,
`empty` — each with an async and a plain variant where it reads. Formerly
`mysql_.repository.abstract_repository.AbstractRepository`.
"""
from abc import ABC, abstractmethod

from clacoto_tools.mysql_.mysql_ import mysql_get_db, mysql_get_db_async


class MysqlRepository(ABC):
    def __init__(self):
        self.table_name = self.table_name_get()

    @abstractmethod
    def table_name_get(self) -> str:
        pass

    async def find(self, id: int):
        sql = f"SELECT * FROM `{self.table_name}` WHERE id = %s"
        async with mysql_get_db_async() as db:
            await db.execute(sql, id)
            return await db.fetchone()

    async def find_one_by(self, criteria: dict, order_by: str = None):
        clause = " AND ".join([f"`{k}` = %s" for k in criteria.keys()])
        values = tuple(criteria.values())

        order_by_clause = ''
        if order_by:
            order_by_clause = f" ORDER BY {order_by}"

        sql = f"SELECT * FROM `{self.table_name}` WHERE {clause}{order_by_clause} LIMIT 1"

        async with mysql_get_db_async() as db:
            await db.execute(sql, values)
            return await db.fetchone()

    def find_one_by_non_async(self, criteria: dict, order_by: str = None):
        clause = " AND ".join([f"`{k}` = %s" for k in criteria.keys()])
        values = tuple(criteria.values())

        order_by_clause = ''
        if order_by:
            order_by_clause = f" ORDER BY {order_by}"

        sql = f"SELECT * FROM `{self.table_name}` WHERE {clause}{order_by_clause} LIMIT 1"

        with next(mysql_get_db()) as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, values)
                return cursor.fetchone()

    async def find_by(self, criteria: dict, order_by: str = None):
        order_by_clause = ''
        if order_by:
            order_by_clause = f" ORDER BY {order_by}"

        if not criteria:
            sql = f"SELECT * FROM `{self.table_name}`{order_by_clause}"
            values = ()
        else:
            clause = " AND ".join([f"`{k}` = %s" for k in criteria.keys()])
            values = tuple(criteria.values())
            sql = f"SELECT * FROM `{self.table_name}` WHERE {clause}{order_by_clause}"

        async with mysql_get_db_async() as db:
            await db.execute(sql, values)
            result = await db.fetchall()
            return result

    def find_by_non_async(self, criteria: dict, order_by: str = None):
        order_by_clause = ''
        if order_by:
            order_by_clause = f" ORDER BY {order_by}"

        if not criteria:
            sql = f"SELECT * FROM `{self.table_name}`{order_by_clause}"
            values = ()
        else:
            clause = " AND ".join([f"`{k}` = %s" for k in criteria.keys()])
            values = tuple(criteria.values())
            sql = f"SELECT * FROM `{self.table_name}` WHERE {clause}{order_by_clause}"

        with next(mysql_get_db()) as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, values)
                return cursor.fetchall()

    async def count_by(self, criteria: dict) -> int:
        if not criteria:
            sql = f"SELECT COUNT(*) as cnt FROM `{self.table_name}`"
            values = ()
        else:
            clause = " AND ".join([f"`{k}` = %s" for k in criteria.keys()])
            values = tuple(criteria.values())
            sql = f"SELECT COUNT(*) as cnt FROM `{self.table_name}` WHERE {clause}"

        async with mysql_get_db_async() as db:
            await db.execute(sql, values)
            result = await db.fetchone()

            # Extract the number correctly depending on the answer format (dict or tuple)
            if not result:
                return 0
            if isinstance(result, dict):
                return result.get('cnt', 0)
            return result[0]

    async def add(self, data: dict) -> int:
        """
        Creates a new record in the table.
        :param data: a dict {'column': 'value'}
        :return: the ID of the created record
        """
        if not data:
            raise ValueError("Data for creating a record are empty")

        # 1. Build the column list: "`col1`, `col2`"
        columns = ", ".join([f"`{k}`" for k in data.keys()])

        # 2. Build the placeholders: "%s, %s"
        placeholders = ", ".join(["%s"] * len(data))

        # 3. Assemble the final SQL
        sql = f"INSERT INTO `{self.table_name}` ({columns}) VALUES ({placeholders})"

        # 4. Take the tuple of values
        values = tuple(data.values())

        async with mysql_get_db_async() as db:
            await db.execute(sql, values)
            return db.lastrowid

    async def add_many(self, data: list[dict]) -> int:
        """
        Bulk insert of data into the table.
        :param data: a list of dicts [{}, {}, ...]
        :return: the number of inserted rows
        """
        if not data:
            return 0

        # 1. Take the keys from the first dict (assume all share the same structure)
        keys = data[0].keys()
        columns = ", ".join([f"`{k}`" for k in keys])
        placeholders = ", ".join(["%s"] * len(keys))

        # 2. Build the list of value tuples for all records
        # It matters to keep the field order as in the columns variable
        values = [tuple(item[k] for k in keys) for item in data]

        # 3. Assemble the SQL
        sql = f"INSERT INTO `{self.table_name}` ({columns}) VALUES ({placeholders})"

        async with mysql_get_db_async() as db:
            await db.executemany(sql, values)
            return db.rowcount

    async def delete(self, id: int) -> bool:
        """
        Deletes a record by ID.
        """
        sql = f"DELETE FROM `{self.table_name}` WHERE id = %s"
        async with mysql_get_db_async() as db:
            await db.execute(sql, id)
            return db.rowcount > 0

    async def delete_by(self, criteria: dict):
        """
        Deletes records by the given criteria.
        :param criteria: a dict {'column': 'value'}
        :return: the number of deleted rows
        """
        if not criteria:
            raise ValueError("Deletion criteria cannot be empty")

        clause = " AND ".join([f"`{k}` = %s" for k in criteria.keys()])
        values = tuple(criteria.values())
        sql = f"DELETE FROM `{self.table_name}` WHERE {clause}"

        async with mysql_get_db_async() as db:
            await db.execute(sql, values)
            return db.rowcount

    async def update(self, id: int, data: dict) -> bool:
        """
        Updates a record by ID.
        :param id: the record ID
        :param data: a dict with the data to update
        :return: True if the record was updated
        """
        if not data:
            return False

        # Build the SET clause: `col1` = %s, `col2` = %s
        set_clause = ", ".join([f"`{k}` = %s" for k in data.keys()])
        values = tuple(data.values()) + (id,)
        sql = f"UPDATE `{self.table_name}` SET {set_clause} WHERE id = %s"

        async with mysql_get_db_async() as db:
            await db.execute(sql, values)
            return db.rowcount > 0

    async def empty(self):
        """
        Empties the table completely, without checking criteria.
        """
        sql = f"DELETE FROM `{self.table_name}`"
        async with mysql_get_db_async() as db:
            await db.execute(sql)
            return db.rowcount


# Deprecated alias of the `abstract_repository` class — the module moved to mysql_repository
# and the class took the mysql_ name; the old one keeps answering (registry: clacoto/clacoto_alias.py).
AbstractRepository = MysqlRepository
