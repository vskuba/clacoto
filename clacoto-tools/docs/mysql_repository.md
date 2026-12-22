# Mysql repository — base class to find one or many table rows by criteria

> `clacoto_tools/mysql_/mysql_repository.py`: `MysqlRepository` is the base class a
> table repository subclasses. Name the table (`table_name_get`) and inherit the row
> operations — `find`, `find_one_by`, `find_by`, `count_by`, `add`, `add_many`,
> `update`, `delete`, `delete_by`, `empty` — each reading through the layer's
> `mysql_get_db_async`/`mysql_get_db`. Formerly
> `mysql_.repository.abstract_repository.AbstractRepository`; the old class and module
> address keep answering through the alias registry.

    from mysql_.mysql_repository import MysqlRepository

    class UserRepository(MysqlRepository):
        def table_name_get(self) -> str:
            return 'user'

    repo = UserRepository()
    row = await repo.find_one_by({'email': 'a@b.c'})     # one row by criteria
    rows = await repo.find_by({'active': 1}, order_by='id')  # many rows by criteria

The base only assembles SQL and decides the empty/error branches; the connection is
the layer's. A subclass adds its own queries on top. See `mysql_remote` for a one-off
query without a repository, and `mysql_schema` for the table shape.
