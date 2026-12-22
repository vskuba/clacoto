# Mysql repository — base class to find one or many table rows by criteria

> A table repository names its table and inherits row operations; the connection comes from the layer's async or sync database helper.

Search: table repository base class, find rows by criteria, insert update delete table row, mysql repository subclass, one or many rows by where

## 1. What it is for

`MysqlRepository` is the base class a table repository subclasses. A subclass implements
`table_name_get()` and inherits `find`, `find_one_by`, `find_by`, `count_by`, `add`, `add_many`,
`update`, `delete`, `delete_by`, and `empty`. Each operation reads through the layer's
`mysql_get_db_async` or `mysql_get_db` connection; the read operations also have synchronous
twins `find_one_by_non_async` and `find_by_non_async`.

The base assembles SQL and handles empty and error branches. A subclass adds its own queries.
Formerly `mysql_.repository.abstract_repository.AbstractRepository`; the old class and module
address still resolve through the alias registry.

## 2. How to call

```python
from clacoto_tools.mysql_.mysql_repository import MysqlRepository

class UserRepository(MysqlRepository):
    def table_name_get(self) -> str:
        return 'user'

repo = UserRepository()
row = await repo.find_one_by({'email': 'a@example.com'})
rows = await repo.find_by({'active': 1}, order_by='id')
```

`find_one_by` returns one row or nothing; `find_by` returns a list. `order_by` names a column.
The repository does not open its own connection.

## 3. Worked example

Add a row and read it back by its natural criterion:

```python
repo = UserRepository()
new_id = await repo.add({'email': 'a@example.com', 'active': 1})
row = await repo.find_one_by({'id': new_id})
count = await repo.count_by({'active': 1})
```

Use `add_many` for a batch, `update` for a changed row, and `delete_by` for a criterion. The
caller owns validation and the transaction; the async pool is autocommit, so each query commits
on its own.

## 4. Known problems

- The base uses the layer's connection. A process without a configured database fails at the
  first call, not at import.
- `table_name_get` is interpolated into SQL. It must be a fixed table name from code, not user
  input.
- A criterion dictionary is built into a `WHERE` clause. Values are bound; column names still
  need to be trusted.
- `find_one_by` returns no row rather than raising. Decide whether absence is an error in the
  caller.
- For a one-off query use `mysql_query` locally or `mysql_remote` on production; for table shape
  use `mysql_schema`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c0452d40
mysql_repository 27a673e7
-->
