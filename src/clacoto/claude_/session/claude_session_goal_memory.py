"""The memory of agents between goals: facts and lessons, so as not to step on the same rake twice.

Long goals (Goal) cross: a retrospective holds one goal from repeats, but at a wider radius another
goal steps on the same rake — "bounty site X is fake, no payouts" took one agent an hour to find out,
the next one goes there too. The memory is shared across all goals, projects and subagents of this machine.

It is stored in one SQLite file (`CLAUDE_SESSION_GOAL_MEMORY_DB`), not in `~/.cache` — a cache is
disposable, memory is precious. An entry is the key of an entity (a domain, a platform; it may be
empty), a kind, a text, tags, the source goal, a usefulness counter and a **meaning vector**. The search is mixed:

* **key** — an exact check of the entity: "bounty.example" before any action with the site;
* **meaning** — the cosine of vectors of a multilingual model (the same MiniLM as in Qdrant RhapsodyAi):
  the same trap in other words and in another language is found;
* **words** — FTS5, an addition to the score when words match.

⚠ No Qdrant server is needed: hundreds to thousands of entries, walking vectors in memory takes
milliseconds, and the memory does not depend on whether the RhapsodyAi stack is up.
⚠ The system Python has no model: the command restarts itself in its own environment
(`CLAUDE_SESSION_GOAL_MEMORY_VENV`, fastembed); the weights are local (`…_MODELS`), without the network.
⚠ Duplicates: an entry close to an existing one (the same key, or a meaning above
`CLAUDE_SESSION_GOAL_MEMORY_SAME`) does not multiply — the old one updates, its counter grows.

⚠ English only and in lower case: the text, tags, key and queries are lowercased, Cyrillic is rejected.
One language — the model distinguishes better, words match regardless of case, the entries of different agents stay comparable.

The kinds: `fact` (a fact about an entity), `dead_end` (a dead end and why), `lesson` (a generalised
lesson), `works` (what worked), `resource` (a platform, a tool), `answer` (the answer of a human —
another goal will not ask again).

```bash
M="python3 -m claude_.session.claude_session_goal_memory"
$M check  bounty.example                       # everything about the entity, exactly by key
$M search "bounty platforms registration" [--kind answer] [--limit 5]
$M add bounty.example fact "fake bounty site: no payouts, no point registering" \\
       --tags bounty,scam --goal "earn 5 usd"
$M add - lesson "microtask platforms require kyc: impossible without the human's passport" --tags kyc
$M forget <number>     ·     $M recent [--limit 20]
```
"""
import os
import re
import sqlite3
import sys
import time

# Where the memory lives and what computes the vectors.
CLAUDE_SESSION_GOAL_MEMORY_HOME = '~/.local/share/claude-goal'
CLAUDE_SESSION_GOAL_MEMORY_DB = f'{CLAUDE_SESSION_GOAL_MEMORY_HOME}/memory.sqlite'
CLAUDE_SESSION_GOAL_MEMORY_VENV = f'{CLAUDE_SESSION_GOAL_MEMORY_HOME}/venv/bin/python'
CLAUDE_SESSION_GOAL_MEMORY_MODELS = f'{CLAUDE_SESSION_GOAL_MEMORY_HOME}/models'
CLAUDE_SESSION_GOAL_MEMORY_MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
CLAUDE_SESSION_GOAL_MEMORY_KINDS = ('fact', 'dead_end', 'lesson', 'works', 'resource', 'answer')
# Cyrillic in an entry or a query — a refusal: the memory is English only.
CLAUDE_SESSION_GOAL_MEMORY_FOREIGN = re.compile(r'[а-яёіїєґ]', re.IGNORECASE)
# The threshold of issuing. MiniLM distinguishes weakly (on Russian paraphrases the lesson about KYC
# is 0.29, garbage — 0.25; English is better). Missing a rake costs more than an extra line (the agent
# drops it itself, the score is visible), so the threshold is low and words plus the key add to the score.
CLAUDE_SESSION_GOAL_MEMORY_MIN = 0.27
# Above it — the same entry: update it, do not multiply.
CLAUDE_SESSION_GOAL_MEMORY_SAME = 0.85
# Additions to the score: a word match (FTS5, by the beginning of a word — "registering" = "registration")
# and the key of an entity mentioned in the query.
CLAUDE_SESSION_GOAL_MEMORY_STEM = 6
CLAUDE_SESSION_GOAL_MEMORY_WORDS = 0.10
CLAUDE_SESSION_GOAL_MEMORY_KEYED = 0.30

_model = None


def claude_session_goal_memory_key(value: str) -> str:
    """The key of an entity: a domain without the scheme, `www.` and the path, in lower case; not an address — as is, compressed."""
    value = (value or '').strip().lower()
    if value in ('', '-'):
        return ''
    match = re.match(r'^(?:[a-z]+://)?(?:www\.)?([^/\s?#]+\.[a-z]{2,})(?:[/?#].*)?$', value)
    return match.group(1) if match else ' '.join(value.split())


def claude_session_goal_memory_add(key: str, kind: str, text: str, tags: str = '', goal: str = '',
                                   session: str = '') -> dict:
    """Record a fact or a lesson; close to an existing one — update it. `{id, state: new|merged}`."""
    if kind not in CLAUDE_SESSION_GOAL_MEMORY_KINDS:
        raise ValueError(f'kind {kind}: one of {", ".join(CLAUDE_SESSION_GOAL_MEMORY_KINDS)}')
    text = _claude_session_goal_memory_english(text, 'text')
    if not text:
        raise ValueError('empty text')
    goal = _claude_session_goal_memory_english(goal, 'goal')
    key = claude_session_goal_memory_key(_claude_session_goal_memory_english(key, 'key'))
    tags = ','.join(tag.strip() for tag in _claude_session_goal_memory_english(tags, 'tags').split(',') if tag.strip())
    vector = _claude_session_goal_memory_embed([f'{key} {text} {tags}'])[0]
    now = time.time()
    with _claude_session_goal_memory_db() as db:
        same = _claude_session_goal_memory_same(db, key, vector)
        if same:
            # The text and the kind are new (fresher knowledge), the source goal stays if there is no new one; the tags merge.
            old = db.execute('SELECT tags, goal, session FROM memory WHERE id=?', (same,)).fetchone()
            tags = ','.join(dict.fromkeys([tag for tag in (old['tags'] or '').split(',') + tags.split(',') if tag]))
            db.execute('UPDATE memory SET kind=?, text=?, tags=?, goal=?, session=?, at=?, hits=hits+1, vec=? '
                       'WHERE id=?', (kind, text, tags, goal or old['goal'], session or old['session'], now,
                                      vector.tobytes(), same))
            db.execute('DELETE FROM memory_fts WHERE rowid=?', (same,))
            db.execute('INSERT INTO memory_fts(rowid, key, text, tags) VALUES (?, ?, ?, ?)', (same, key, text, tags))
            return {'id': same, 'state': 'merged'}
        cursor = db.execute('INSERT INTO memory(key, kind, text, tags, goal, session, at, hits, used_at, vec) '
                            'VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?)',
                            (key, kind, text, tags, goal, session, now, vector.tobytes()))
        db.execute('INSERT INTO memory_fts(rowid, key, text, tags) VALUES (?, ?, ?, ?)',
                   (cursor.lastrowid, key, text, tags))
        return {'id': cursor.lastrowid, 'state': 'new'}


def claude_session_goal_memory_check(key: str) -> list:
    """Everything about an entity — exactly by key (`bounty.example`, `https://www.bounty.example/join` are one)."""
    key = claude_session_goal_memory_key(key)
    if not key:
        return []
    with _claude_session_goal_memory_db() as db:
        rows = [dict(row) for row in db.execute(
            'SELECT id, key, kind, text, tags, goal, at, hits FROM memory WHERE key=? ORDER BY at DESC', (key,))]
        _claude_session_goal_memory_used(db, [row['id'] for row in rows])
    return rows


def claude_session_goal_memory_search(query: str, kind: str = '', limit: int = 5) -> list:
    """A search by meaning, words and key at once: `[{id, key, kind, text, tags, goal, at, hits, score}]`."""
    import numpy
    query = _claude_session_goal_memory_english(query, 'query')
    with _claude_session_goal_memory_db() as db:
        rows = [dict(row) for row in db.execute(
            'SELECT id, key, kind, text, tags, goal, at, hits, vec FROM memory' + (' WHERE kind=?' if kind else ''),
            (kind,) if kind else ())]
        if not rows:
            return []
        words = _claude_session_goal_memory_words(db, query)
        target = _claude_session_goal_memory_embed([query])[0]
        for row in rows:
            row['score'] = float(numpy.frombuffer(row.pop('vec'), dtype=numpy.float32) @ target)
            row['score'] += CLAUDE_SESSION_GOAL_MEMORY_WORDS if row['id'] in words else 0
            row['score'] += CLAUDE_SESSION_GOAL_MEMORY_KEYED if row['key'] and row['key'] in query else 0
        found = sorted((row for row in rows if row['score'] >= CLAUDE_SESSION_GOAL_MEMORY_MIN),
                       key=lambda row: (-row['score'], -row['hits']))[:limit]
        _claude_session_goal_memory_used(db, [row['id'] for row in found])
    return found


def claude_session_goal_memory_recent(limit: int = 20) -> list:
    """The last entries — to see what the memory knows."""
    with _claude_session_goal_memory_db() as db:
        return [dict(row) for row in db.execute(
            'SELECT id, key, kind, text, tags, goal, at, hits FROM memory ORDER BY at DESC LIMIT ?', (limit,))]


def claude_session_goal_memory_forget(number: int) -> bool:
    """Remove an entry (a wrong fact). There was none — False."""
    with _claude_session_goal_memory_db() as db:
        gone = db.execute('DELETE FROM memory WHERE id=?', (number,)).rowcount
        db.execute('DELETE FROM memory_fts WHERE rowid=?', (number,))
    return bool(gone)


def _claude_session_goal_memory_english(value: str, what: str) -> str:
    # Lower case, spaces compressed; Cyrillic — a refusal with a hint.
    value = ' '.join((value or '').split()).lower()
    if CLAUDE_SESSION_GOAL_MEMORY_FOREIGN.search(value):
        raise ValueError(f'{what} — English only (the memory is English): {value[:60]}')
    return value


def _claude_session_goal_memory_db() -> sqlite3.Connection:
    path = os.path.expanduser(CLAUDE_SESSION_GOAL_MEMORY_DB)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS memory (id INTEGER PRIMARY KEY, key TEXT, kind TEXT, text TEXT, '
               'tags TEXT, goal TEXT, session TEXT, at REAL, hits INTEGER, used_at REAL, vec BLOB)')
    db.execute('CREATE INDEX IF NOT EXISTS memory_key ON memory(key)')
    db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(key, text, tags, tokenize="unicode61")')
    return db


def _claude_session_goal_memory_embed(texts: list) -> list:
    # The vectors are unit length: the cosine is a plain dot product.
    global _model
    import numpy
    from fastembed import TextEmbedding
    if _model is None:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            _model = TextEmbedding(CLAUDE_SESSION_GOAL_MEMORY_MODEL, local_files_only=True,
                                   cache_dir=os.path.expanduser(CLAUDE_SESSION_GOAL_MEMORY_MODELS))
    vectors = []
    for vector in _model.embed(texts):
        vector = numpy.asarray(vector, dtype=numpy.float32)
        vectors.append(vector / (numpy.linalg.norm(vector) or 1.0))
    return vectors


def _claude_session_goal_memory_same(db: sqlite3.Connection, key: str, vector) -> int:
    # The same entry: the same key (or both without a key) and a meaning above the threshold.
    import numpy
    best, found = CLAUDE_SESSION_GOAL_MEMORY_SAME, 0
    for row in db.execute('SELECT id, vec FROM memory WHERE key=?', (key,)):
        score = float(numpy.frombuffer(row['vec'], dtype=numpy.float32) @ vector)
        if score >= best:
            best, found = score, row['id']
    return found


def _claude_session_goal_memory_words(db: sqlite3.Connection, query: str) -> set:
    # The numbers of entries holding the words of the query (any of them, from 3 letters).
    terms = [term for term in re.findall(r'\w+', query) if len(term) >= 3]
    if not terms:
        return set()
    match = ' OR '.join(f'"{term[:CLAUDE_SESSION_GOAL_MEMORY_STEM]}"*' for term in terms)
    try:
        return {row[0] for row in db.execute('SELECT rowid FROM memory_fts WHERE memory_fts MATCH ?', (match,))}
    except sqlite3.OperationalError:
        return set()


def _claude_session_goal_memory_used(db: sqlite3.Connection, numbers: list) -> None:
    if numbers:
        db.executemany('UPDATE memory SET used_at=? WHERE id=?', [(time.time(), number) for number in numbers])


def _claude_session_goal_memory_print(rows: list) -> None:
    if not rows:
        print('nothing')
    for row in rows:
        score = f" · {row['score']:.2f}" if 'score' in row else ''
        when = time.strftime('%d.%m.%Y', time.localtime(row['at']))
        print(f"[{row['id']}] {row['kind']} {row['key'] or '—'}: {row['text']}  "
              f"({row['tags'] or '—'}; {row['goal'] or '—'}; {when}; ×{row['hits']}{score})")


def _claude_session_goal_memory_option(args: list, name: str, default: str = '') -> str:
    if name in args:
        at = args.index(name)
        value = args[at + 1] if at + 1 < len(args) else default
        del args[at:at + 2]
        return value
    return default


if __name__ == '__main__':
    try:
        import fastembed  # noqa: F401
    except ImportError:
        # The system Python has no model — restart in its own environment, the same PYTHONPATH.
        venv = os.path.expanduser(CLAUDE_SESSION_GOAL_MEMORY_VENV)
        if not os.path.exists(venv):
            sys.exit(f'there is no memory environment {venv}: see docs/claude_session_switch.md, "Goal memory"')
        os.execv(venv, [venv, '-m', 'clacoto.claude_.session.claude_session_goal_memory', *sys.argv[1:]])
    args = sys.argv[1:]
    command = args.pop(0) if args else ''
    try:
        if command == 'check' and args:
            _claude_session_goal_memory_print(claude_session_goal_memory_check(args[0]))
        elif command == 'search' and args:
            kind = _claude_session_goal_memory_option(args, '--kind')
            limit = int(_claude_session_goal_memory_option(args, '--limit', '5'))
            _claude_session_goal_memory_print(claude_session_goal_memory_search(' '.join(args), kind, limit))
        elif command == 'add' and len(args) >= 3:
            tags = _claude_session_goal_memory_option(args, '--tags')
            goal = _claude_session_goal_memory_option(args, '--goal')
            session = _claude_session_goal_memory_option(args, '--session')
            result = claude_session_goal_memory_add(args[0], args[1], ' '.join(args[2:]), tags, goal, session)
            print(f"[{result['id']}] {'recorded' if result['state'] == 'new' else 'a similar entry was updated'}")
        elif command == 'recent':
            _claude_session_goal_memory_print(
                claude_session_goal_memory_recent(int(_claude_session_goal_memory_option(args, '--limit', '20'))))
        elif command == 'forget' and args:
            print('removed' if claude_session_goal_memory_forget(int(args[0])) else 'there is no such entry')
        else:
            print(__doc__)
            sys.exit(2)
    except ValueError as error:
        sys.exit(f'error: {error}')
