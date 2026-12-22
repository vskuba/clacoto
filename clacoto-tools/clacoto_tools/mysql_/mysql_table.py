"""Table metadata: column descriptions with their parsed comments.

Search: table column descriptions, column comments as metadata, describe a mysql table.
Documentation: mysql_query
"""
from clacoto_tools.mysql_.mysql_ import mysql_get_db_async


async def mysql_table_metadata_get(table_name: str) -> dict:
    """
    Gets the table column descriptions, parses the comments, and returns a
    dictionary with metadata for each column.

    Search: column descriptions of a table parsed from comments, table metadata with comments parsed, human description of table columns

    """
    result = {}
    query = f"SHOW FULL COLUMNS FROM `{table_name}`"

    try:
        async with mysql_get_db_async() as db:
            await db.execute(query)
            columns = await db.fetchall()

            for col in columns:
                field_name = col.get('Field')
                raw_comment = col.get('Comment') or ""

                # Parsing metadata from the comment string
                metadata = {}
                if raw_comment:
                    # Split by '|', then by ':'
                    parts = raw_comment.split('|')
                    for part in parts:
                        if ':' in part:
                            key, val = part.split(':', 1)
                            metadata[key.strip()] = val.strip()

                result[field_name] = {
                    "comment": raw_comment,
                    "comment_metadata": metadata
                }
    except Exception as e:
        print(f"Error getting the structure of table {table_name}: {e}")
        return {}

    return result
