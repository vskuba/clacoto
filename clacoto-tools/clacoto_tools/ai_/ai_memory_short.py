"""The agent's short memory: the latest replies of a dialog, kept in a local sqlite file.

Search: append a reply to short memory, the agent last replies for a prompt, short memory of a user in order
Documentation: ai_llm

A process-wide sqlite connection (`check_same_thread=False`) opens at import under
`DATA_DIR`/`SQLITE3_DIR`; writing and reading create the `messages` table on their own.
Formerly `sqllite3/sqllite3_llm_short_memory.py` — the memory belongs with the ai_ layer,
not the foreign-file sqlite reader.
"""
import os
import sqlite3

from clacoto_tools.config_.config_ import config_get

# SQLITE3_DIR first, the legacy SQLLITE3_DIR after it — the old .env label still answers.
# The pair is registered in config_env (SQLLITE3_DIR replaces=SQLITE3_DIR) and the alias
# registry; the fallback is silent here because a service module does not reach into the
# core `clacoto_alias` warn (the layer boundary) — the warn lives at the core/adapter seams.
_sqlite3_dir = config_get('sqlite3_dir') or config_get('sqllite3_dir')

db_path = os.path.join(
    config_get('data_dir'),
    _sqlite3_dir,
    'llm_short_memory.db'
)

os.makedirs(os.path.dirname(db_path), exist_ok=True)

conn = sqlite3.connect(db_path, check_same_thread=False)


def ai_memory_short_init():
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


def ai_memory_short_message_add(user_id, role, agent, content):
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
    ai_memory_short_init()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO messages (user_id, role, agent, content)
        VALUES (?, ?, ?, ?)
    ''', (user_id, role, agent, content))
    conn.commit()


def ai_memory_short_messages(user_id, agent, limit=50) -> list:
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
    ai_memory_short_init()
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


# Deprecated aliases of the `sqllite3_llm_short_memory` names — the module moved to ai_ and
# the names took the ai_memory_short prefix; the old ones keep answering
# (registry: clacoto/clacoto_alias.py).
sqllite3_llm_short_memory_init = ai_memory_short_init
sqllite3_llm_short_memory_message_add = ai_memory_short_message_add
sqllite3_llm_short_memory_messages = ai_memory_short_messages