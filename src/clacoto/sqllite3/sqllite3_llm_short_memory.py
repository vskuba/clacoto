import os
import sqlite3

from clacoto.config_.config_ import config_get

db_path = os.path.join(
    config_get('data_dir'),
    config_get('sqllite3_dir'),
    'llm_short_memory.db'
)

os.makedirs(os.path.dirname(db_path), exist_ok=True)

conn = sqlite3.connect(db_path, check_same_thread=False)


def sqllite3_llm_short_memory_init():
    """Create the short-messages table if it does not exist yet.

    Search: create the short memory table, prepare the messages table of the bot, sqlite schema for recent replies

    No need to call it separately: writing and reading start from it on their own.

    ⚠ The connection opens **at module import**, with `check_same_thread=False` —
    one per process and shared by all threads. The DB file is placed by `data_dir` from
    the settings, the directory is created by the same import.
    """
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            role TEXT,
            agent TEXT,
            content TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()


def sqllite3_llm_short_memory_message_add(user_id, role, agent, content):
    """Append a reply to the agent's short memory.

    Search: append a reply to short memory, save the last messages of the agent, store a dialog turn by user

    Args:
        user_id: who the conversation is with.
        role: whose reply — the role in the model's terms.
        agent: which agent remembers; each has its own memory.
        content: the reply text in full.

    ⚠ Old entries are not evicted: the table grows without limit, only the reading
    trims it with its own `limit`.
    """
    sqllite3_llm_short_memory_init()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO messages (user_id, role, agent, content)
        VALUES (?, ?, ?, ?)
    ''', (user_id, role, agent, content))
    conn.commit()


def sqllite3_llm_short_memory_messages(user_id, agent, limit=50) -> list:
    """The agent's latest replies — from old to new, ready to be substituted into a prompt.

    Search: the agent last replies for a prompt, short memory of a user in order, recent dialog messages from sqlite

    Args:
        user_id: who the conversation is with.
        agent: whose memory we read.
        limit: how many latest replies to take.

    Returns:
        list: reply texts — **only `content`**, without roles and times.

    ⚠ The last `limit` records are selected, after which the order is reversed:
    the outside sees chronology, not the query's `ORDER BY id DESC`.
    """
    sqllite3_llm_short_memory_init()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT content FROM messages 
        WHERE user_id = ? AND agent = ? 
        ORDER BY id DESC 
        LIMIT ?
    ''', (user_id, agent, limit))

    # Reverse so the history goes from old to new
    rows = cursor.fetchall()

    # List generator: take msg[0] from each row
    history = [row[0] for row in reversed(rows)]

    return history