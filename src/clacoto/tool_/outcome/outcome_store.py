"""The per-project outcome store: trusted records in git, drafts and counters machine-local.

Search: outcome store per project, trusted memory record, local draft store, the memory
gitignore, migrate-read old recipes, atomic outcome write, the outcome file lock.

Design §6b (owner-approved): everything per project. A trusted record — the OUTCOME pattern
only — lives in `<project>/.clacoto/memory/<intent-id>.json` (committed: one project's knowledge,
sorted keys, stable formatting, no timestamps/sessions/counters). Drafts, counters, evidence and
timestamps live in `<project>/.clacoto/memory/local/` — the directory ignores itself: the first
local write puts a `.gitignore` with `*` inside it (the pattern pip/venv/pytest caches use).
`cct_setup` may also carry the dir mark in the project's own `.gitignore`, once, during setup;
runtime code never edits that tracked file. No `.clacoto/` — a no-op.

The project root is the MAIN checkout of the git repository: a linked worktree resolves through
the git common dir (`tool_recipe_store_root_of`, the recipes' own resolver — superproject →
common-dir → toplevel → cwd), so every worktree writes the main repo's local dir. Writes are
atomic (a temp sibling, then `os.replace`); the local counters ride under an exclusive `fcntl`
file lock (parallel subagents share one store). Every write is failure-soft: a store that cannot
write never breaks the tool or the hook. `TOOL_USAGE_OFF=1` turns the automatic bookkeeping off
(the same switch as the usage journal); an explicit `--note` still writes.

Migrate-read: the old `<project>/.recipe/*.jsonl` recipes are readable as outcome records
(`outcome_store_migrate`) — no rewrite yet; the trusted store is the new home.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path

from clacoto.config_.config_root import CLACOTO_DIR
from clacoto.tool_.outcome.outcome import (OUTCOME_QUERIES_MAX, OutcomeRecord,
                                           outcome_intent_id, outcome_phrase)
from clacoto.tool_.recipe.tool_recipe_store import (TOOL_RECIPE_FOLDER, tool_recipe_split_fn,
                                                    tool_recipe_store_dir_load,
                                                    tool_recipe_store_root_of)

# The memory folder under .clacoto/ and its machine-local half (design §6b).
OUTCOME_STORE_FOLDER = 'memory'
OUTCOME_STORE_LOCAL = 'local'
# The self-ignore of the local dir: a `.gitignore` with this content inside `.clacoto/memory/local/`
# (the pattern pip/venv/pytest caches use). `cct_setup` may also carry the dir mark in the project's
# own `.gitignore` (`PROJECT_TOOLS_GITIGNORE`); runtime code never edits that tracked file.
OUTCOME_STORE_LOCAL_IGNORE = '*'
# The watermark file: per-session cursors of the draft record check (local, never committed).
OUTCOME_STORE_WATERMARK = 'watermark'


def outcome_store_root(start=None) -> Path:
    """The MAIN project root of a directory — a worktree resolves to its main checkout.

    Search: outcome project root, main checkout for memory, worktree memory root.

    The recipes' own resolver (`tool_recipe_store_root_of`): superproject → git common dir →
    toplevel → cwd. Outside git — the directory itself. Read-only, never writes.
    """
    return tool_recipe_store_root_of(Path(start) if start is not None else Path.cwd())


def outcome_store_dirs(start=None):
    """The store's three places `(root, memory, local)` — or None when there is no `.clacoto/`.

    Search: outcome store directories, memory and local dirs, no clacoto no-op.

    No `.clacoto/` at the main root — None (the design's no-op: a directory that is not a
    clacoto project learns nothing). The local dir is not created here — only the writer creates.
    """
    root = outcome_store_root(start)
    if not (root / CLACOTO_DIR).is_dir():
        return None
    memory = root / CLACOTO_DIR / OUTCOME_STORE_FOLDER
    return root, memory, memory / OUTCOME_STORE_LOCAL


def outcome_store_trusted_load(root) -> dict:
    """Every trusted record of a project: `{intent-id: record dict}`; a broken file is skipped.

    Search: load trusted outcomes, read the memory records, trusted outcome store load.
    """
    memory = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER
    out = {}
    try:
        files = sorted(memory.glob('*.json'))
    except OSError:
        return out
    for path in files:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get('outcome'):
            out[path.stem] = data
    return out


def outcome_store_trusted_one(root, intent: str):
    """One trusted record by intent id — its dict, or None when the intent is not trusted yet.

    Search: one trusted outcome, read a memory record by intent, trusted record lookup.
    """
    path = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / f'{intent}.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get('outcome') else None


def outcome_store_trusted_save(root, intent: str, record) -> bool:
    """Write a trusted record — the pattern only, sorted keys, stable formatting, atomic.

    Search: save a trusted outcome, write the memory record, trusted record atomic write.

    No timestamps, sessions or counters ride into the committed file: only the six pattern
    fields and the query match keys. The caller lints first (`outcome_lint`); this writes.
    Failure-soft — False when the write did not land.
    """
    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
    path = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / f'{intent}.json'
    text = json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True, indent=1) + '\n'
    return _outcome_store_atomic(path, text)


def outcome_store_trusted_drop(root, intent: str) -> bool:
    """Remove a trusted record (demotion on drift) — True when a file was really removed.

    Search: drop a trusted outcome, demote a memory record, remove the trusted record.
    """
    path = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / f'{intent}.json'
    try:
        path.unlink()
        return True
    except OSError:
        return False


def outcome_store_local_load(root, intent: str):
    """One local draft state by intent — its dict, or None; a broken/missing file is None.

    Search: load a draft state, local outcome read, the draft counters.
    """
    path = _outcome_store_local_path(root, intent)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def outcome_store_local_save(root, intent: str, state: dict) -> bool:
    """Write a local draft state atomically (the caller holds `outcome_store_lock`).

    Search: save a draft state, local outcome write, draft counters atomic write.
    """
    path = _outcome_store_local_path(root, intent)
    text = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return _outcome_store_atomic(path, text)


def outcome_store_local_list(root) -> dict:
    """Every local draft state of a project: `{intent: state}` (the watermark is not a draft).

    Search: list local drafts, all draft states, the show check's draft source.
    """
    local = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / OUTCOME_STORE_LOCAL
    out = {}
    try:
        files = sorted(local.glob('*.json'))
    except OSError:
        return out
    for path in files:
        if path.stem == OUTCOME_STORE_WATERMARK:
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out[path.stem] = data
    return out


@contextlib.contextmanager
def outcome_store_lock(root, intent: str):
    """The exclusive file lock of one intent's local state — parallel subagents serialize here.

    Search: outcome file lock, lock a draft counter, parallel writers lock.

    A sidecar `<intent>.lock` in the local dir (the state file itself is replaced atomically,
    so the lock cannot ride on it). The first lock creates the local dir with its self-ignore.
    Raises OSError when the place cannot be created — the caller is failure-soft.
    """
    local = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / OUTCOME_STORE_LOCAL
    outcome_store_local_ignore(root)
    fd = os.open(str(local / f'{intent}.lock'), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def outcome_store_watermark_load(root) -> dict:
    """The draft record check's per-session cursors: `{session: last closed find time}`.

    Search: outcome watermark load, the record check cursor, incremental draft watermark.
    """
    path = _outcome_store_local_path(root, OUTCOME_STORE_WATERMARK)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def outcome_store_watermark_save(root, marks: dict) -> bool:
    """Write the per-session cursors atomically (under the watermark lock), self-ignoring dir first.

    Search: outcome watermark save, move the record check cursor, watermark write.
    """
    outcome_store_local_ignore(root)              # the watermark is often the first local write
    path = _outcome_store_local_path(root, OUTCOME_STORE_WATERMARK)
    text = json.dumps(marks, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return _outcome_store_atomic(path, text)


def outcome_store_local_ignore(root) -> bool:
    """Create `.clacoto/memory/local/` so the directory ignores itself — failure-soft.

    Search: memory local gitignore, ignore the draft store, self-ignoring directory.

    The guarantee is INSIDE the directory: a `.gitignore` with `*` in `.clacoto/memory/local/` —
    the pattern pip/venv/pytest caches use — so git skips the dir and everything in it without a
    line in the project's tracked `.gitignore`. `cct_setup` may also carry the dir mark there
    (`PROJECT_TOOLS_GITIGNORE`), once, during setup; runtime code never appends to that file —
    an appended line left every touched repo with an uncommitted tracked change. Idempotent: the
    ignore file already in place — nothing written. True when the file was created.
    """
    local = Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / OUTCOME_STORE_LOCAL
    file = local / '.gitignore'
    try:
        local.mkdir(parents=True, exist_ok=True)
        have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
        if OUTCOME_STORE_LOCAL_IGNORE in have:
            return False
        file.write_text(OUTCOME_STORE_LOCAL_IGNORE + '\n', encoding='utf-8')
        return True
    except OSError:
        return False


def outcome_store_record_from_recipe(recipe) -> OutcomeRecord | None:
    """A legacy recipe as an OUTCOME record — the one recipe→record translation.

    Search: recipe to outcome record, recipe as outcome, translate a recipe to the pattern.

    A recipe's task becomes the Outcome phrase (`outcome_phrase`); each step's `path.py:name`
    reference becomes a Do line (`cct pkg.module name`); its phrases plus the task are the query
    keys. None when the recipe has no task or no resolvable step. Shared by the migrate-read
    (`outcome_store_migrate`) and the recipe writer (`tool_recipe_store_save`) so the translation
    lives in one place — the record is the pattern, nothing of the legacy shape rides into it.
    """
    recipe = recipe if isinstance(recipe, dict) else {}
    task = str(recipe.get('task') or '').strip()
    if not task:
        return None
    do = []
    for step in recipe.get('steps') or []:
        parsed = tool_recipe_split_fn(step.get('fn', '') if isinstance(step, dict) else '')
        if not parsed:
            continue
        where, name = parsed
        module = where[:-3].replace('/', '.') if where.endswith('.py') else where.replace('/', '.')
        do.append(f'cct {module} {name}')
    if not do:
        return None
    queries = list(dict.fromkeys([task] + [str(p) for p in recipe.get('phrases') or []]))
    return OutcomeRecord(outcome=outcome_phrase(task), kind='tool', do=do,
                         queries=queries[:OUTCOME_QUERIES_MAX])


def outcome_store_migrate(root) -> dict:
    """Read the old `.recipe/*.jsonl` recipes as outcome records — no rewrite (migrate-read).

    Search: migrate-read recipes, old recipe as outcome, recipe to outcome record.

    Each recipe translates through `outcome_store_record_from_recipe` (the shared translation);
    the intent id comes from the task. Recipes with no resolvable step are skipped. The trusted
    store is untouched — this only reads (through the recipes' own read-only folder loader).
    """
    folder = Path(root) / TOOL_RECIPE_FOLDER
    out = {}
    for recipe in tool_recipe_store_dir_load(folder, owner=str(root)):
        record = outcome_store_record_from_recipe(recipe)
        if record is None:
            continue
        out[outcome_intent_id(str(recipe.get('task') or ''))] = record.to_dict()
    return out


def _outcome_store_local_path(root, intent: str) -> Path:
    """The local state file of one intent (or the watermark)."""
    return Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / OUTCOME_STORE_LOCAL / f'{intent}.json'


def _outcome_store_atomic(path: Path, text: str) -> bool:
    """Write text atomically: a temp sibling, then os.replace; failure-soft (False on OSError)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)
        return True
    except OSError:
        return False
