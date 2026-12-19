"""The shared building blocks of the stats report: text helpers, cwd attribution, the verdict threshold.

Search: stats shared helpers, query text normalization, cwd project attribution, quantile helper,
confident score threshold, day project bucket slot, stats collection root, event project label.

The stats report hub (`tool_stats`) and its section collectors (`tool_stats_recipes`,
`tool_stats_tests`) share a handful of small private helpers and one threshold constant. They live
here — a leaf that imports nothing from the report — so the collectors take them at module level
without pulling the hub back in: the hub imports the collectors, the collectors import only this
leaf, and the import graph stays one-way.

What lives here:

* text helpers — `_tool_stats_norm` (the grouping key of a query), `_tool_stats_words` /
  `_tool_stats_top_words` (the privacy-safe label of a text), `_tool_stats_anon_key` (a stable
  short hash of a normalized text);
* `_tool_stats_project_for_cwd` — one cwd → its project name (the git MAIN repo), with the
  synthetic-cwd check (`_tool_stats_cwd_synthetic`) and the per-cwd answer cache;
* `_tool_stats_tool_label` — the readable tool label (consecutive duplicate path segments collapse);
* `_tool_stats_quantile` — the nearest-rank quantile the Tests section's JS mirror follows;
* `_tool_stats_known_roots` — the repositories the stats knows (coverage counts over their files);
* `TOOL_STATS_SEARCH_CONFIDENT_SCORE` — the score at or above which a find is "confident";
* `_tool_stats_root` / `_tool_stats_slot` — the collection root of a run, one day×project bucket;
* `_tool_stats_event_project` / `_tool_stats_session_cwds` — the project label of one event (the
  resolved cwd wins, the journal label is the fallback) and the session→folder map behind it.

The two journal reads the session map needs (the recipe journal, the transcript slug) stand as
this leaf's own module-level imports — read-only helpers outside the report family — and
`tool_stats_memory` and `tool_stats_retro` collect from here at module level too, never the hub.

Every name here is private to the report family (the constant is the documented verdict
threshold); the public API of the report stays in `tool_stats`.
"""
import hashlib
import math
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_cwd
from clacoto.tool_.tool_find_journal import tool_find_journal_load

# The search-log verdict marks mirror the PostToolUse show hook: a confident exact match is a green
# ✓, a found-but-not-confident hit a yellow ?, a miss pale-pink "nothing found". The find.show event
# carries a `verdict` (confident/weak/none) once the search writes it; older events are classified by
# their stored top score, and a scoreless old event stays '?' (unknown) — never a confident ✓.
TOOL_STATS_SEARCH_CONFIDENT_SCORE = 0.75

# The per-cwd answer cache of `_tool_stats_project_for_cwd` (a git call per distinct cwd is
# wasteful; the answer is stable for the life of the process).
_tool_stats_cwd_project_cache: dict = {}


def _tool_stats_norm(text) -> str:
    """Text norm for query grouping: case, spaces, trailing punctuation."""
    return ' '.join(str(text or '').lower().split()).rstrip('.!?«»"\'')


def _tool_stats_words(text) -> list:
    """The shareable words of a text: letter tokens of length >= 4, lowercased (no full query)."""
    return re.findall(r'[^\W\d_]{4,}', str(text or '').lower())


def _tool_stats_top_words(text, n: int = 3) -> str:
    """Up to n top words of a text (by frequency, then first appearance) — a privacy-safe label."""
    words = _tool_stats_words(text)
    if not words:
        return ''
    counts = Counter(words)
    order = {w: i for i, w in enumerate(words)}
    top = sorted(counts, key=lambda w: (-counts[w], order[w]))[:n]
    return ' '.join(top)


def _tool_stats_anon_key(norm: str) -> str:
    """A stable short hash of a normalized text — group identity without leaking the text itself."""
    return hashlib.sha1(str(norm or '').encode('utf-8')).hexdigest()[:10]


def _tool_stats_quantile(values: list, q: float) -> float:
    """Nearest-rank quantile (q in 0..1) of a list of numbers; the JS `quantile` mirrors this."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, math.ceil(q * len(ordered)) - 1)
    return float(ordered[idx])


def _tool_stats_cwd_synthetic(cwd: str) -> bool:
    """Whether a cwd is a synthetic temp folder: /tmp, /var/tmp or a pytest temp tree."""
    if cwd in ('/tmp', '/var/tmp', '/private/tmp'):
        return True
    if cwd.startswith(('/tmp/', '/var/tmp/', '/private/tmp/')):
        return True
    return 'pytest-of-' in cwd or bool(re.search(r'/pytest-\d+/', cwd))


def _tool_stats_project_for_cwd(cwd: str, root: str = '') -> str | None:
    """One cwd → its project name: the git MAIN repo (a linked worktree maps to its common dir).

    Search: resolve cwd to project, git toplevel project attribution, worktree to main repo.

    A linked worktree (`.claude/worktrees/*`, an `*-integrate` checkout) resolves through
    `git rev-parse --git-common-dir` to the main repository, so its runs count under the project,
    not the card folder. A subfolder of a repo (`src`, `tools`, `.clacoto`) resolves to the repo
    top-level, not its own basename. Synthetic temp cwds (/tmp, pytest) outside the collection
    root return None — the caller drops the record entirely. A folder git cannot answer falls
    back to the worktree path cut, then the basename (the documented old-record limitation).
    The answer is cached per cwd (`_tool_stats_cwd_project_cache`).

    Args:
        cwd: the event's working folder.
        root: the collection root — a cwd inside it is never dropped as synthetic (a test
            collects over its own tmp root; the report's subject is not junk).

    Returns:
        str|None: the project name; '' — no folder answer (the caller falls back to the label);
        None — a synthetic temp folder, drop the record.
    """
    cwd = str(cwd or '')
    if not cwd:
        return ''
    root = str(root or '').rstrip(os.sep)
    inside_root = bool(root) and (cwd == root or cwd.startswith(root + os.sep))
    if not inside_root and _tool_stats_cwd_synthetic(cwd):
        return None
    if cwd in _tool_stats_cwd_project_cache:
        return _tool_stats_cwd_project_cache[cwd]
    name = ''
    if os.path.isdir(cwd):
        try:
            out = subprocess.run(['git', '-C', cwd, 'rev-parse', '--path-format=absolute',
                                  '--show-toplevel', '--git-common-dir'],
                                 capture_output=True, text=True, timeout=5)
            lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
            if out.returncode == 0 and len(lines) >= 2:
                top, common = lines[0], lines[1]
                # A linked worktree's common dir is the MAIN repo's .git — its parent is the
                # project; the main repo itself answers the same way. A bare/unusual layout
                # falls back to the worktree top-level.
                main = os.path.dirname(common) if os.path.basename(common) == '.git' else top
                name = os.path.basename(main.rstrip(os.sep)) if main else ''
        except (OSError, subprocess.SubprocessError):
            pass
    if not name:
        parts = cwd.split(os.sep)
        if '.claude' in parts and 'worktrees' in parts:
            cut = max(i for i, p in enumerate(parts) if p == '.claude')
            name = os.path.basename(os.sep.join(parts[:cut]).rstrip(os.sep))
        if not name:
            name = os.path.basename(cwd.rstrip(os.sep))
    _tool_stats_cwd_project_cache[cwd] = name
    return name


def _tool_stats_tool_label(key: str) -> str:
    """The readable tool label: consecutive duplicate path segments collapse (`logs_.logs_` → `logs_`).

    Search: readable tool label, dedup module path segments, tool short label.

    The full id stays the item key (the table/bar tooltip carries it); only the display label
    shortens. A key without a repeated segment is returned unchanged.
    """
    parts = []
    for piece in str(key or '').split('.'):
        if not parts or parts[-1] != piece:
            parts.append(piece)
    return '.'.join(parts)


def _tool_stats_known_roots(root: str = '') -> list:
    """The repositories the stats knows: the collection root's main checkout, the layer
    checkout and the installed extensions' tool roots — deduped by resolved main root.

    Search: roots the stats collection knows, coverage roots, layer and project roots.

    The Tests page counts tool-file coverage over these repos. Read by the hub and by
    `tool_stats_memory`; the Development page that also read them is gone (owner 19.12).
    """
    from clacoto.config_.config_root import (config_root_layer_checkout,  # noqa: PLC0415
                                             config_root_main_root)
    bases = [Path(root) if root else Path.cwd()]
    layer = config_root_layer_checkout(__file__)
    if layer is not None:
        bases.append(layer)
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions_tool_roots  # noqa: PLC0415
        from clacoto.clacoto.clacoto_stats_sections import (clacoto_stats_plugin_tool_roots,  # noqa: PLC0415
                                                            clacoto_stats_sidecar_tool_roots)
        bases.extend(Path(one) for one in clacoto_extensions_tool_roots())
        bases.extend(Path(one) for one in clacoto_stats_plugin_tool_roots())
        bases.extend(Path(one) for one in clacoto_stats_sidecar_tool_roots())
    except Exception:                    # noqa: BLE001 — discovery is optional context, never fatal
        pass
    out, seen = [], set()
    for base in bases:
        try:
            main = config_root_main_root(base.resolve())
        except Exception:                # noqa: BLE001 — a bad root just stays out
            continue
        key = str(main)
        if key not in seen and main.is_dir():
            seen.add(key)
            out.append(main)
    return out
def _tool_stats_root(root: str = '', project: str = '') -> str:
    """Project root: explicit, or the git top of the current folder; a worktree climbs to the main folder."""
    if root:
        return os.path.realpath(os.path.expanduser(root))
    if project and (os.sep in project or os.path.isdir(os.path.expanduser(project))):
        return os.path.realpath(os.path.expanduser(project))
    cwd = os.getcwd()
    try:
        top = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        if top and os.path.isdir(top):
            cwd = top
    except (OSError, subprocess.SubprocessError):
        pass
    parts = cwd.split(os.sep)  # worktree: …/<project>/.claude/worktrees/<name> → …/<project>
    if '.claude' in parts and 'worktrees' in parts:
        cut = max(i for i, p in enumerate(parts) if p == '.claude')
        cwd = os.sep.join(parts[:cut]) or os.sep
    return os.path.realpath(cwd)


def _tool_stats_slot(data: dict, day: str, proj: str) -> dict:
    """One day×project bucket of a section, created on first touch."""
    return data.setdefault(day, {}).setdefault(proj, {})


def _tool_stats_session_cwds(event, recipes_path: str = '') -> dict:
    """
    A session→working folder map: the recipe journal (background sessions write their folder there),
    for the rest — the Claude Code transcript slug. The map for the whole window is built once.

    Args:
        event: one journal event — missing map entries are filled by its `session`.
        recipes_path: the recipe journal file; empty — the default from the environment.

    Returns:
        dict: `{session: cwd}`; sessions without a folder are absent from the map.
    """
    global _tool_stats_session_cache
    key = recipes_path
    if key not in _tool_stats_session_cache:
        cwds = {}
        for rec in tool_find_journal_load(recipes_path):
            session, cwd = str(rec.get('session') or ''), str(rec.get('cwd') or '')
            if session and cwd:
                cwds.setdefault(session, cwd)
        _tool_stats_session_cache[key] = cwds
    cwds = _tool_stats_session_cache[key]
    session = str(event.get('session') or '')
    if session and session not in cwds:
        try:
            cwds[session] = claude_session_transcript_cwd(session)
        except Exception:  # a slug failure must not drop the statistics: the session just has no folder
            cwds[session] = ''
    return cwds


_tool_stats_session_cache: dict = {}  # {recipes_path: {session: cwd}} — between collect calls


def _tool_stats_event_project(event: dict, recipes_path: str = '', root: str = '',
                              aliases: dict | None = None) -> str | None:
    """The project label of one event: the resolved cwd (git main repo) wins, the label is the fallback.

    None — a synthetic temp cwd: the caller drops the record. A record without any folder answer
    consults the learned session alias (another record of the same session resolved to a project)
    before falling back to its journal label — a legacy label like 'cai' is an alias of the project
    its own session worked in, never a hard-coded name. With no alias it keeps the label.
    """
    cwd = str(event.get('cwd') or '')
    if not cwd:
        cwd = _tool_stats_session_cwds(event, recipes_path).get(str(event.get('session') or ''), '')
    if cwd:
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj is None or proj:
            return proj
    if aliases:
        alias = aliases.get(str(event.get('session') or ''))
        if alias:
            return alias
    return str(event.get('project') or '') or '(unknown)'
