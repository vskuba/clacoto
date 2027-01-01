"""The shared building blocks of the stats report: text helpers, cwd attribution, the verdict threshold.

Search: stats shared helpers, query text normalization, cwd project attribution, quantile helper,
confident score threshold, day project bucket slot, stats collection root, event project bucket,
which checkouts the machine connects to the layer, project selector option list.
Documentation: tool_stats_engine

The stats report hub (`tool_stats`) and its section collectors (`tool_stats_recipes`,
`tool_stats_tests`) share a handful of small private helpers and one threshold constant. They live
here — a leaf that imports nothing from the report — so the collectors take them at module level
without pulling the hub back in: the hub imports the collectors, the collectors import only this
leaf, and the import graph stays one-way.

What lives here:

* text helpers — `_tool_stats_norm` (the grouping key of a query), `_tool_stats_words` /
  `_tool_stats_top_words` (the privacy-safe label of a text), `_tool_stats_anon_key` (a stable
  short hash of a normalized text);
* `_tool_stats_project_for_cwd` — one cwd → its repository name (the git MAIN repo), with the
  synthetic-cwd check (`_tool_stats_cwd_synthetic`) and the per-cwd answer cache;
* THE project rule of an event — `_tool_stats_event_project` is the only writer of a report's
  project bucket, and `_tool_stats_checkout_kind` / `_tool_stats_projects_offered` are the one rule
  behind it: a cwd climbs to its repository's MAIN checkout (a worktree to its repo), that checkout
  is judged by what of the layer it holds (the layer and its plugins → `TOOL_STATS_LAYER_BUCKET`,
  a project running the current layer → its own name, a project carrying only the old submodule →
  `TOOL_STATS_LEGACY_BUCKET`), and a folder that is nobody's checkout is `TOOL_STATS_OTHER_BUCKET`;
* `_tool_stats_tool_label` — the readable tool label (consecutive duplicate path segments collapse);
* `_tool_stats_quantile` — the nearest-rank quantile the Tests section's JS mirror follows;
* `_tool_stats_known_roots` — the repositories the stats knows (coverage counts over their files);
* `_tool_stats_root` / `_tool_stats_slot` — the collection root of a run, one day×project bucket;
* `_tool_stats_event_project` / `_tool_stats_session_cwds` — the project bucket of one event (the
  resolved cwd wins, the journal label is the fallback) and the session→folder map behind it;
* `_tool_stats_layer_state` / `_tool_stats_project_index` / `_tool_stats_projects_offered` — the
  registry behind that bucket: what layout a checkout runs, which checkouts the machine holds, and
  which entries the project selector may offer;
* the ONE bucketing place `tool_stats_base_day_key` / `tool_stats_base_hour_key` / `tool_stats_base_hour_slots` /
  `tool_stats_base_recent_rows` / `TOOL_STATS_HOUR_BUCKETS` — the calendar-day key of an epoch and the
  hour bucket key of the rolling 24 h view (model 23). Every section collector buckets through a
  `bucket_key` callable that defaults to the day key, so an hour-shaped pass reuses the SAME
  bucketing rules: the report model ships hour buckets for the last `TOOL_STATS_HOUR_BUCKETS` h
  (the 24 h window plus its compare twin) beside the day buckets, and a page that draws hours on
  its own (the Time page) buckets events with these same helpers, never a private formula. Hour
  keys ('YYYY-MM-DDTHH', local) live in the same bucket dicts as day keys ('YYYY-MM-DD', local)
  and never collide with them.

The two journal reads the session map needs (the recipe journal, the transcript slug) stand as
this leaf's own module-level imports — read-only helpers outside the report family — and
`tool_stats_memory` and `tool_stats_retro` collect from here at module level too, never the hub.

The bucketing helpers (the day/hour keys and the window cut) are the family's ONE public
exception, re-exported from `tool_stats`: a page that buckets events on its own (the Time page)
takes them from the public API, so hour and day buckets everywhere in Clacoto come from one rule.
Every other name here is private to the report family (the constant is the documented verdict
threshold); the rest of the public API of the report stays in `tool_stats`.
"""
import glob
import hashlib
import math
import os
import re
import subprocess
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_cwd
from clacoto.tool_.tool_find_journal import tool_find_journal_load

# The search-log verdict marks mirror the PostToolUse show hook: a confident exact match is a green
# ✓, a found-but-not-confident hit a yellow ?, a miss pale-pink "nothing found". The one threshold
# is `search.found_min_percent` in `tool_find_score`; this module keeps no second confidence floor —
# an event without an explicit verdict stays '?' (unknown) or weak, never a confident ✓.

# ── the ONE bucketing place (day keys and the rolling-24 h hour keys, model 21) ────────────────
# How long the model ships hour buckets for: the 24 h window plus its compare twin, so the page
# can draw a rolling "24h" window AND its `vs previous interval` deltas from the same collection.
TOOL_STATS_HOUR_BUCKETS = 48


def tool_stats_base_day_key(t: float) -> str:
    """The calendar-day bucket key of an epoch, the reader's local 'YYYY-MM-DD'.

    Search: day bucket key, local date key, epoch to day bucket.
    """
    return datetime.fromtimestamp(float(t or 0)).strftime('%Y-%m-%d')


def tool_stats_base_hour_key(t: float) -> str:
    """The hour bucket key of an epoch, the reader's local 'YYYY-MM-DDTHH'.

    Search: hour bucket key, hourly bucket, rolling 24 h key.

    Sortable like a day key and visually distinct from it ('T' inside), so both shapes ride in the
    same bucket dict without colliding. Collectors take this as their optional `bucket_key`.
    """
    return datetime.fromtimestamp(float(t or 0)).strftime('%Y-%m-%dT%H')


def tool_stats_base_is_hour_key(key) -> bool:
    """Whether a bucket key is an hour key — 'T' inside; a day key never carries it.

    Search: bucket family test, hour or day key, key kind.
    """
    return 'T' in str(key or '')


def tool_stats_base_hour_slots(now: float, count: int = TOOL_STATS_HOUR_BUCKETS) -> list:
    """The `count` hour keys covering the last `count` hours, oldest first, ending with now's hour.

    Search: hour slots list, last 24 hours keys, rolling window hours.

    Stepped in epoch space (one hour apart by timestamp), so every event inside the window lands
    on a listed key; across a DST transition the hour a fold repeats or skips appears once or not
    at all — the honest shape of a local hour list.
    """
    return sorted({tool_stats_base_hour_key(float(now or 0) - i * 3600) for i in range(int(count))})


def tool_stats_base_recent_rows(rows: list, now: float, hours: int = TOOL_STATS_HOUR_BUCKETS) -> list:
    """The rows whose `t` falls inside the last `hours` hours — the input cut of the hour pass.

    Search: recent rows cut, last N hours rows, hour pass input.

    No upper bound: a future-stamped event lands on an hour key outside the slot list and simply
    stays off the drawn window, exactly like a future-dated one stays off the day list.
    """
    since = float(now or 0) - int(hours) * 3600
    return [row for row in rows if float(row.get('t') or 0) >= since]


# The fixed intervals the page offers. The report model publishes one `windows` entry per interval
# from `tool_stats_base_window`; the page and the terminal summary both read the same answer.
TOOL_STATS_WINDOW_INTERVALS = ('24h', '7d', '30d', '180d', 'all')
_WINDOW_ND_RE = re.compile(r'^([1-9][0-9]*)d$')


def tool_stats_base_window(days: list, hours: list, now: float, interval: str = '30d',
                           since: str = '', until: str = '') -> dict:
    """THE interval window: the selected keys plus the immediately preceding equal-length keys.

    Search: interval window helper, rolling 24h keys, previous interval keys, custom range.

    One answer for every consumer — the terminal summary, the report meta the page reads, and
    every section. `24h` selects the last 24 hour slots (falling back to the current day only for
    an old model that ships no hour keys); `Nd` selects exactly N calendar
    days, today among them, and the N days before them, so no day stands in both; `all` selects
    every day bucket with no previous span; `custom` is the exact chosen local-day range
    (inclusive) and the same number of calendar days immediately before it. `since`/`until` are
    the custom local-day strings. The return is `{family: 'hour'|'day', current: [...],
    previous: [...]}`; `previous` is empty for `all`.
    """
    days = [str(d) for d in (days or [])]
    hours = [str(h) for h in (hours or [])]
    name = str(interval or '30d').strip().lower()
    if name == 'today':
        name = '24h'
    if name == 'all':
        return {'family': 'day', 'current': days, 'previous': []}
    if name == '24h':
        if hours:
            current = hours[-24:]
            start = len(hours) - len(current)
            previous = hours[max(0, start - len(current)):start]
            return {'family': 'hour', 'current': current, 'previous': previous}
        # Old saved model without hour bucket keys: the best honest answer is the current day,
        # and its compare twin is the day before the selected current day.
        current = days[-1:]
        start = len(days) - len(current)
        previous = days[max(0, start - len(current)):start]
        return {'family': 'day', 'current': current, 'previous': previous}
    if name == 'custom':
        low = str(since or '')
        high = str(until or '')
        current = [d for d in days
                   if (not low or d >= low) and (not high or d <= high)]
        if current and low and high:
            try:
                first = date.fromisoformat(current[0])
                last = date.fromisoformat(current[-1])
                span = (last - first).days + 1
                prev_low = (first - timedelta(days=span)).isoformat()
                prev_high = (first - timedelta(days=1)).isoformat()
                previous = [d for d in days if prev_low <= d <= prev_high]
                return {'family': 'day', 'current': current, 'previous': previous}
            except ValueError:
                pass
        start = days.index(current[0]) if current and current[0] in days else 0
        previous = days[max(0, start - len(current)):start] if current else []
        return {'family': 'day', 'current': current, 'previous': previous}
    found = _WINDOW_ND_RE.match(name)
    if found:
        return _tool_stats_base_window_nd(days, hours, float(now or 0), int(found.group(1)))
    return _tool_stats_base_window_nd(days, hours, float(now or 0), 30)


def tool_stats_base_previous_keys(all_keys: list, selected: list) -> list:
    """The same-length span immediately before `selected` in an already ordered key list.

    Search: previous interval keys, compare span fallback.

    Used only for a selection the model did not publish (an old saved page or a caller that hands
    an explicit slice), where no interval name is available to reconstruct the exact epoch span.
    """
    keys = list(all_keys or [])
    chosen = list(selected or [])
    if not keys or not chosen:
        return []
    try:
        start = keys.index(chosen[0])
    except ValueError:
        return []
    return keys[max(0, start - len(chosen)):start]


def tool_stats_base_windows(days: list, hours: list, now: float) -> dict:
    """The fixed intervals' windows in one dict, ready for the report model's `meta.windows`.

    Search: fixed interval windows, every interval's current and previous keys, report meta windows.
    """
    return {name: tool_stats_base_window(days, hours, now, name)
            for name in TOOL_STATS_WINDOW_INTERVALS}


# The per-cwd answer cache of `_tool_stats_project_for_cwd` (a git call per distinct cwd is
# wasteful; the answer is stable for the life of the process).
_tool_stats_cwd_project_cache: dict = {}

# --- the ONE project rule: which bucket an event belongs to -------------------------------------
#
# Owner 19.12, the screenshot of the "All projects" selector: the list held `(host)`, `(sessions)`,
# `(unknown)`, the plugin cache's version dirs (`0.1.10 … 0.1.8`), `bs2`, `bookstack` and the nine
# *Ai projects — everything the journals happened to carry, not the projects of the ecosystem. The
# rule those constants encode:
#
# * an event's cwd climbs to its repository's MAIN checkout (a worktree to its repo — the old
#   behaviour, kept);
# * the MAIN checkout of the layer or of one of its plugins — the plugin's checkout, its install
#   under `~/.claude/plugins/`, a version dir inside it — is `TOOL_STATS_LAYER_BUCKET`: the
#   machinery reports as the machinery, never as a version string;
# * a checkout attached to the layer but carrying only the FORMER layout (`.clacoto/core`, the old
#   `clacoto/`/`py_modules/`/`project_ai/` homes, no `.clacoto/tools`) is `TOOL_STATS_LEGACY_BUCKET`:
#   its events are real, they are just not a first-class project until it moves;
# * a checkout attached to the layer but carrying only the FORMER layout is `TOOL_STATS_LEGACY_BUCKET`;
# * a repository the layer never entered is `TOOL_STATS_EXTERNAL_BUCKET` — real work labelled as
#   external/other, never offered as a project filter;
# * anything left over is `TOOL_STATS_OTHER_BUCKET` — a bucket that is counted inside "All
#   projects" and never offered as a project.
TOOL_STATS_LAYER_BUCKET = 'Clacoto (layer & plugins)'
# The machine's own bucket: a parenthesised sentinel, like the older `(sessions)`, so the
# dashboard's project filter keeps it with every project choice.
TOOL_STATS_HOST_BUCKET = '(host)'
TOOL_STATS_LEGACY_BUCKET = 'Legacy (old core)'
TOOL_STATS_EXTERNAL_BUCKET = 'External / other'
TOOL_STATS_OTHER_BUCKET = 'Other'


def tool_stats_base_project_key(label: str) -> tuple:
    """The (key, label) pair of one project bucket: the ONE place a label becomes a filter key.

    Search: project key label, project bucket key, filter key for project label

    Buckets are keyed in the model data by their readable LABEL (`External / other`,
    `Clacoto (layer & plugins)`), so a filter on a label must go through this function to
    get the slug the page filters by — the four shared buckets map to fixed slugs and a
    concrete project name slugifies (lowercase, non-alphanumeric runs to `-`). The label
    comes back untouched, so callers ship both and never re-derive either.
    """
    known = {TOOL_STATS_LAYER_BUCKET: 'layer', TOOL_STATS_LEGACY_BUCKET: 'legacy',
             TOOL_STATS_EXTERNAL_BUCKET: 'external', TOOL_STATS_OTHER_BUCKET: 'other'}
    text = str(label or '').strip()
    if text in known:
        return known[text], text
    key = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')
    # A name without Latin letters has no slug: it stays its own key, never the `other` group's.
    key = key or text.lower() or 'other'
    return key, text


# The cache roots of the plugin installs: `~/.claude/plugins/` (and `CLAUDE_CONFIG_DIR`), the
# former `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/` dirs the report read as
# projects. A path with one of these as a prefix is machinery whatever it is named.
_PLUGIN_DIR_NAME = 'plugins'
_PLUGIN_CONFIG_DIR_NAME = '.claude'

# The layer's own floor inside a project: `<repo>/.clacoto/core` is a checkout of the shared layer,
# so work logged under it is the machinery's, not the project's — and a record of a run inside a
# since-deleted submodule still says so by its path shape.
_LAYER_DIR_NAME = '.clacoto'
_LAYER_CORE_NAME = 'core'
_LAYER_CORE_SEG = os.sep + _LAYER_DIR_NAME + os.sep + _LAYER_CORE_NAME + os.sep

# The layout marker of a plugin's own checkout: a repository declaring a Claude Code plugin is
# part of the machinery, whatever folder it lives in. The layer's current/legacy layout names come
# from `config_root` itself — the rule never restates them here.
_LAYER_PLUGIN_MARK = '.claude-plugin'

# The one-shot caches of the rule: the machinery roots (the registry does not move during a run),
# and the checkout index per collection root — `{name: (bucket, state)}`.
_tool_stats_machinery_cache: set | None = None
_tool_stats_index_cache: dict = {}
_tool_stats_shown_cache: tuple | None = None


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


def _tool_stats_main_root(cwd: str) -> str:
    """One folder → the ABSOLUTE path of its project's MAIN checkout; '' for a gone folder.

    Search: main checkout of a cwd, worktree to its repo, git common dir of a folder, plugin project root.

    A linked worktree (`.claude/worktrees/*`, an integrate checkout) answers with the MAIN
    checkout project, the same climb `_tool_stats_project_for_cwd` documents; a subfolder answers
    with the project that holds it (a plugin in a multi-plugin repository keeps its own package
    root). Nothing is invented for a gone folder: the caller decides whether the path is
    machinery by its place, and everything else is no project. A standing folder outside git
    answers `''` — the contract this helper keeps for the caller.
    The answer is cached per cwd beside the project-name cache.
    """
    cwd = str(cwd or '')
    if not cwd:
        return ''
    key = '\x00' + cwd                      # the path answer lives beside the name answer
    if key in _tool_stats_cwd_project_cache:
        return _tool_stats_cwd_project_cache[key]
    main = ''
    if os.path.isdir(cwd):
        try:
            from clacoto_tools.config_.config_root import config_root_project_main  # noqa: PLC0415
            root = config_root_project_main(cwd)
            main = os.path.realpath(str(root)) if root is not None else ''
        except Exception:                # noqa: BLE001 — a repo fact must not break the report
            main = ''
    _tool_stats_cwd_project_cache[key] = main
    return main


def _tool_stats_plugin_dirs() -> tuple:
    """The plugin homes whose contents are machinery: `<config dir>/plugins` for every config dir.

    Search: plugin install dir machinery, claude config dir plugins, version dir is not a project.

    `~/.claude/plugins` (and `CLAUDE_CONFIG_DIR` when the machine moved it) holds the installs:
    `plugins/cache/<marketplace>/<plugin>/<version>/` — version-named exports, not repositories.
    Failure-soft: an unreadable home simply contributes nothing.
    """
    out = []
    homes = [os.environ.get('CLAUDE_CONFIG_DIR', '').strip()]
    try:
        homes.append(str(Path.home() / _PLUGIN_CONFIG_DIR_NAME))
    except OSError:
        pass
    for one in homes:
        if not one:
            continue
        out.append(os.path.realpath(os.path.join(one, _PLUGIN_DIR_NAME)))
    return tuple(dict.fromkeys(out))


def _tool_stats_under_plugin_dir(cwd: str) -> bool:
    """Whether a path lies inside a plugin home (an install, a cache dir, a version dir)."""
    path = os.path.realpath(str(cwd or ''))
    if not path:
        return False
    for one in _tool_stats_plugin_dirs():
        if path == one or path.startswith(one + os.sep):
            return True
    return False


def _tool_stats_machinery_roots() -> set:
    """The MAIN checkout paths that ARE the layer or one of its installed plugins.

    Search: which checkouts are the layer and its plugins, machinery roots of the report,
    installed extension repo roots.

    Two sources, both discovered and never named: the layer's own checkout (the repository around
    the module this leaf lives in, which a wheel install has not) and the tool roots of the
    installed extensions — the one resolver the search uses, `tool_find_roots_extension_rows`
    (entry-point registrations ∪ the enabled plugins' sidecars) — each resolved to its MAIN
    checkout so a worktree of a plugin counts as the plugin. The collection root is deliberately
    NOT here: the project the report runs for is a project. Failure-soft: a broken registry
    contributes nothing.
    """
    global _tool_stats_machinery_cache
    from clacoto_tools.config_.config_root import (config_root_layer_checkout,  # noqa: PLC0415
                                             config_root_main_root)
    if _tool_stats_machinery_cache is not None:
        return _tool_stats_machinery_cache
    bases = []
    layer = config_root_layer_checkout(__file__)
    if layer is not None:
        bases.append(layer)
    try:
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows  # noqa: PLC0415
        bases.extend(root for root, _name in tool_find_roots_extension_rows())
    except Exception:                    # noqa: BLE001 — discovery is context, never fatal
        pass
    out = set()
    for base in bases:
        try:
            out.add(os.path.realpath(str(config_root_main_root(Path(base).resolve()))))
        except Exception:                # noqa: BLE001 — one unreadable root is not a crash
            continue
    _tool_stats_machinery_cache = out
    return out


def _tool_stats_is_repo(path: str) -> bool:
    """Whether a folder is a git checkout of its own (a main repo, or a linked worktree)."""
    return bool(path) and (os.path.isdir(os.path.join(path, '.git'))
                           or os.path.isfile(os.path.join(path, '.git')))


_PROJECT_SIGNS = ('pyproject.toml', 'setup.py', 'setup.cfg', 'package.json', 'composer.json',
                  'requirements.txt', 'Makefile', 'Cargo.toml', 'go.mod', 'pom.xml',
                  'src', 'app', 'project_ai', '.recipe')


def _tool_stats_looks_like_project(path: str) -> bool:
    """Whether a folder git does not claim still reads as a project rather than a shelf of trees.

    Search: is this folder a project without git, workspace marker files, home dir is not a project.

    A repository is the usual answer (`_tool_stats_is_repo`). The report also runs over folders that
    hold a project without git: a `.clacoto/` of the layer's own files, a directory of sources
    (`src/`, `app/`), a declared Python/JS/PHP/Rust/Go/Java project, a `.recipe` store. A home directory, a filesystem
    root and a plain parent of checkouts carry none of these signs, so events logged there fall to the
    leftover bucket instead of inventing projects named `alice`, `www` or `scratch`.
    """
    from clacoto_tools.config_.config_root import CLACOTO_DIR  # noqa: PLC0415
    base = str(path or '').rstrip(os.sep)
    if not base or base == os.sep:
        return False
    try:
        home = os.path.expanduser('~')
    except OSError:
        return False
    if base in (home, os.path.dirname(home) or os.sep):
        return False                       # the home itself and /home are nobody's project
    if os.path.isdir(os.path.join(base, CLACOTO_DIR)):
        return True                        # the layer keeps its folder here
    return any(os.path.exists(os.path.join(base, one)) for one in _PROJECT_SIGNS)


def _tool_stats_holds_layer(path: str) -> bool:
    """Whether a folder holds a checkout of the layer itself (the submodule, not a homonym)."""
    try:
        from clacoto.project.project import PROJECT_CLACOTO_LAYER_MARKS  # noqa: PLC0415
        marks = PROJECT_CLACOTO_LAYER_MARKS
    except Exception:                    # noqa: BLE001 — outside a layer run the names still answer
        marks = ('src/clacoto', 'project_/project_.py')
    return any(os.path.exists(os.path.join(path, one)) for one in marks)


def _tool_stats_layer_state(main: str) -> str:
    """What layout a MAIN checkout runs: 'machinery' | 'current' | 'legacy' | 'foreign'.

    Search: is this checkout the layer or a plugin, current layer installed in a project,
    old core submodule project, .clacoto/tools marker.

    The markers are the layer's own layout names, never a project's — the answer says what the
    CHECKOUT runs, and no project is ever named by hand:

    * `.claude-plugin/plugin.json` inside it, or a root the extension registry named → 'machinery':
      this IS the layer or one of its plugins;
    * a repository of the machine registry (`project_registry_shown`) → 'current': the plugin works
      there, with the universal tools alone when it has none of its own;
    * a folder that is not a git checkout at all → 'foreign': a scratch directory, a home folder, a
      directory of repositories. It holds work; it is not a project;
    * `.clacoto/tools` (`CLACOTO_TOOLS_DIR`) → 'current': the project's own tools live on the layout
      the layer ships today, which is what "the CURRENT layer is installed" means;
    * a pinned checkout of the layer (`CLACOTO_SUBMODULE_DIRS`, the pre-`.clacoto` `project_ai/`) with
      no current floor → 'legacy': the old core and its legacy checkouts;
    * a git checkout carrying the layer's own `.clacoto/` folder but no pinned submodule → 'current';
    * anything else → 'foreign': a real repository the layer never entered.

    Args:
        main: a MAIN checkout folder, as `_tool_stats_main_root` answers it, or any folder to judge.

    Returns:
        str: 'machinery' | 'current' | 'legacy' | 'foreign'.
    """
    from clacoto_tools.config_.config_root import (CLACOTO_DIR, CLACOTO_LEGACY_DIR,  # noqa: PLC0415
                                             CLACOTO_SUBMODULE_DIRS, CLACOTO_TOOLS_DIR)
    wanted = str(main or '').strip()
    if not wanted:
        return 'foreign'
    base = os.path.realpath(os.path.expanduser(wanted))
    if not os.path.isdir(base):
        return 'foreign'
    if os.path.isfile(os.path.join(base, _LAYER_PLUGIN_MARK, 'plugin.json')):
        return 'machinery'
    if base in _tool_stats_machinery_roots():
        return 'machinery'
    if os.path.isdir(os.path.join(base, CLACOTO_TOOLS_DIR)) or base in _tool_stats_shown_roots():
        return 'current'
    if not _tool_stats_is_repo(base):
        return 'foreign'                 # a folder that merely holds checkouts is no project
    if any(_tool_stats_holds_layer(os.path.join(base, one))
           for one in (*CLACOTO_SUBMODULE_DIRS, CLACOTO_LEGACY_DIR)):
        return 'legacy'
    return 'foreign'                     # a repository the layer never entered


def _tool_stats_folder_checkout(cwd: str) -> str:
    """The checkout a folder belongs to, as far as the disk can say; '' when the folder is gone.

    Search: checkout of a folder, worktree path cut without git, deleted checkout attribution.

    Git answers first (`_tool_stats_main_root`, the precise answer). A path of the shape
    `<repo>/.claude/worktrees/<card>` whose git is gone — a card whose working copy was removed after
    the run — still names the repository that owned it. A folder that stands but belongs to no
    repository answers with itself, so the caller can see it is not one. '' means the folder no
    longer stands: nothing can be judged from it, and only the documented old-record fallback (its
    own basename) is left.
    """
    raw = str(cwd or '').strip()
    if not raw or not raw.startswith(('/', '~')):
        return ''                        # a bare label is a name, not a place: never judged by CWD
    real = os.path.realpath(os.path.expanduser(raw))
    if not real:
        return ''
    main = _tool_stats_main_root(real)
    if main:
        return main
    owner = _tool_stats_path_owner(real)
    if owner:
        return _tool_stats_main_root(owner) or owner
    return real if os.path.isdir(real) else ''


def _tool_stats_path_owner(real: str) -> str:
    """The repository a path names by itself, when git cannot answer for the folder.

    Search: worktree path cut without git, clacoto floor owner, deleted checkout attribution.

    Two shapes tell which repository a folder belonged to even after the folder is gone:
    `<repo>/.claude/worktrees/<card>` (a card's working copy) and `<repo>/.clacoto/<floor>/...` (the
    layer's folder inside a project — its pinned checkout, its tools, its artifacts). The repository
    owning either shape is returned when it still stands; '' when the path says nothing.
    """
    parts = str(real or '').split(os.sep)
    if '.claude' in parts and 'worktrees' in parts:
        cut = max(i for i, one in enumerate(parts) if one == '.claude')
        if cut + 1 < len(parts) and parts[cut + 1] == 'worktrees':
            owner = os.sep.join(parts[:cut]) or os.sep
            if os.path.isdir(owner):
                return owner
    if _LAYER_DIR_NAME in parts:
        cut = max(i for i, one in enumerate(parts) if one == _LAYER_DIR_NAME)
        owner = os.sep.join(parts[:cut]) or os.sep
        if owner and os.path.isdir(owner):
            return owner
    return 


def _tool_stats_cwd_bucket(cwd: str, root: str = '') -> str | None:
    """One folder → the report's project bucket for it; None — a synthetic temp folder, drop.

    Search: resolve cwd to project, git toplevel project attribution, worktree to main repo,
    plugin cache dir is not a project, old core project bucket, scratch folder is not a project.

    The order the rule decides in (owner 19.12: the selector lists projects, not folders):

    * a synthetic temp folder (/tmp, a pytest tree) outside the collection root — None, the caller
      drops the record (the documented behaviour, unchanged);
    * the collection root itself — its own name: it is the subject of the report, and a test collects
      over a plain folder;
    * anything under a plugin home (`~/.claude/plugins/…`: the installs, the marketplace clones, the
      version-named cache dirs), or the MAIN checkout of the layer or of one of its plugins —
      `TOOL_STATS_LAYER_BUCKET`, so a run logged from `…/<plugin>/0.1.14` reports as the
      machinery it was and `0.1.14` never reads as a project;
    * a checkout pinned to the former layout (a submodule of the layer, the pre-`.clacoto`
      `project_ai/`) with no current floor — `TOOL_STATS_LEGACY_BUCKET`: real work of a real project
      that is not first-class until it moves;
    * a checkout running the layer as it runs today (`.clacoto/tools`, or a `.clacoto/` the layer
      writes into with no pinned submodule), and a repository the layer never entered — the
      project's own name: real work in somebody's tree, and the offered list decides which of them
      the report calls a project;
    * a folder that stands but is neither a repository nor a project by its own content (`/home/dev`,
      `/var/www`, a scratch tree) — `TOOL_STATS_OTHER_BUCKET`;
    * a folder that no longer stands — '' : the folder answers nothing, so the caller's turn is the
      record's label, and a label the registry does not confirm is `TOOL_STATS_OTHER_BUCKET` too.

    A linked worktree reaches its MAIN repository through `_tool_stats_main_root`, so its runs count
    under the project, not under the card folder, and a subfolder of a repo resolves to the repo
    top-level, not to its own basename. Answers are cached per cwd (`_tool_stats_cwd_project_cache`).

    Args:
        cwd: the event's working folder.
        root: the collection root — a cwd inside it is never dropped as synthetic and always answers
            as the subject of the report.

    Returns:
        str|None: the project bucket; '' — no folder answer (the caller falls back to the label);
        None — a synthetic temp folder, drop the record.
    """
    cwd = str(cwd or '')
    if not cwd:
        return ''
    root = str(root or '').rstrip(os.sep)
    inside_root = bool(root) and (cwd == root or cwd.startswith(root + os.sep))
    if not inside_root and _tool_stats_cwd_synthetic(cwd):
        return None
    key = (cwd, root)      # the answer depends on the collection root: a cwd inside it is the subject
    if key in _tool_stats_cwd_project_cache:
        return _tool_stats_cwd_project_cache[key]
    if _tool_stats_under_plugin_dir(cwd):
        name = TOOL_STATS_LAYER_BUCKET       # an install, a clone, a version dir: the machinery
    elif _LAYER_CORE_SEG in os.path.realpath(os.path.expanduser(cwd)) + os.sep:
        name = TOOL_STATS_LAYER_BUCKET       # a path inside the layer's own folder in the project
    else:
        main = _tool_stats_folder_checkout(cwd)
        if not main:
            name = ''                      # the folder is gone: no answer, the label decides
        else:
            state = _tool_stats_layer_state(main)
            base = os.path.basename(main.rstrip(os.sep))
            if state == 'machinery':
                name = TOOL_STATS_LAYER_BUCKET
            elif state == 'legacy':
                name = TOOL_STATS_LEGACY_BUCKET
            elif _tool_stats_is_home_label(base) and not _tool_stats_is_repo(main):
                name = TOOL_STATS_OTHER_BUCKET
            elif state == 'current' or main == root:
                name = base      # connected to the current layer, or the report's own subject
            elif _tool_stats_is_repo(main) or _tool_stats_looks_like_project(main):
                name = TOOL_STATS_EXTERNAL_BUCKET  # a real repo outside the Clacoto registry
            else:
                name = TOOL_STATS_OTHER_BUCKET
    if not name and cwd == root:
        # The report's own subject is a project by definition, even when its folder is a plain
        # directory (a test's tmp root) or is gone: the page is ABOUT this project.
        name = os.path.basename(root)
    if not name and inside_root and root and os.path.isdir(os.path.realpath(
            os.path.expanduser(cwd))):
        # A collection rooted in a folder that is no repository (a test's tmp tree, a workspace dir):
        # a folder that stands inside it is the project its own name says.
        name = os.path.basename(os.path.realpath(os.path.expanduser(cwd)).rstrip(os.sep))
    _tool_stats_cwd_project_cache[key] = name
    return name


def _tool_stats_project_for_cwd(cwd: str, root: str = '') -> str | None:
    """One cwd → its project bucket (the rule above); '' — no folder answer, None — drop the record.

    Search: cwd project bucket, project attribution of a folder, worktree to main repo.

    The thin public-facing wrapper of `_tool_stats_cwd_bucket`, kept under the name the report
    family already calls: `tool_stats` buckets every section through it, and a caller that only
    wants to know "does this folder answer at all" tests the value (`is None` / truthy).
    """
    return _tool_stats_cwd_bucket(cwd, root)


def _tool_stats_project_index(root: str = '') -> dict:
    """The machine's checkout index: a folder name the layer knows → (path, layout state).

    Search: which checkouts are projects, the machine project registry, connected projects on disk.

    The registry the selector is built from, read from the disk rather than from the journals — the
    owner's decision of 19.12: a project is a project because of what stands in its checkout, not
    because an event happened to carry its name. The candidates are cheap and bounded: the collection
    root, the roots `_tool_stats_known_roots` already resolves (the collection's main checkout, the
    layer's checkout, the installed extensions' tool roots), one floor of siblings of each, and the
    project homes the transcript reader already globs (`CLAUDE_SESSION_TRANSCRIPT_HOMES`). Each is
    judged by `_tool_stats_layer_state`; built once per process, per root; failure-soft: an
    unreadable folder is skipped, never raised.

    Args:
        root: the collection root whose neighbourhood the registry reads.

    Returns:
        dict: {folder name: (resolved path, state)} where `state` is 'machinery' | 'current' |
        'legacy' | 'foreign'. Of two folders with one name the first checkout answers: an installed
        package (`site-packages/clacoto`) never speaks for the repository it is made from.
    """
    if root in _tool_stats_index_cache:
        return _tool_stats_index_cache[root]
    from clacoto.claude_.session.claude_session_transcript import (  # noqa: PLC0415
        CLAUDE_SESSION_TRANSCRIPT_HOMES)
    candidates = []
    if root:
        candidates.append(Path(root))
    try:
        candidates.extend(_tool_stats_known_roots(root))
    except Exception:                    # noqa: BLE001 — the known roots are context, never fatal
        pass
    anchors = list(candidates)
    for one in anchors:
        try:
            candidates.extend(sorted(one.resolve().parent.iterdir()))
        except OSError:
            continue
    if root:
        # The collection root's own floor: a workspace directory holding several checkouts, and a
        # test's tmp tree, both name their projects from here.
        try:
            candidates.extend(sorted(Path(root).resolve().iterdir()))
        except OSError:
            pass
    for pattern in CLAUDE_SESSION_TRANSCRIPT_HOMES:
        candidates.extend(Path(one) for one in glob.glob(os.path.expanduser(pattern)))
    index = {}
    for one in candidates:
        try:
            if not one.is_dir():
                continue
            path = one.resolve()
        except OSError:
            continue
        if one.name.startswith('.'):
            continue
        known = index.get(one.name)
        if known and (_tool_stats_is_repo(known[0]) or not _tool_stats_is_repo(str(path))):
            continue
        index[one.name] = (str(path), _tool_stats_layer_state(str(path)))
    _tool_stats_index_cache[root] = index
    return index


def _tool_stats_bucket_of_state(name: str, state: str) -> str:
    """A checkout name plus what its folder runs → the report's project bucket.

    Search: bucket of a checkout by layout, machinery and legacy project buckets.

    The single mapping from the registry's state to what the report shows: the layer and its plugins
    answer as one entry, the projects pinned to the old core answer as one entry, a checkout running
    the layer today is the project itself, and a folder that is no repository is not a project at all.
    """
    if state == 'machinery':
        return TOOL_STATS_LAYER_BUCKET
    if state == 'legacy':
        return TOOL_STATS_LEGACY_BUCKET
    if state == 'current':
        return name
    if state == 'foreign':
        return TOOL_STATS_EXTERNAL_BUCKET
    return TOOL_STATS_OTHER_BUCKET


def _tool_stats_not_a_project_name(name: str) -> bool:
    """Whether a bare label has a shape no project directory carries.

    Search: version dir is not a project name, sentinel project label, module label not a project.

    The plugin cache names its installs by version (`0.1.14`), an extension marks host-wide data with
    a parenthesised sentinel (`(host)`, `(sessions)`), a tool logs itself under a module address
    (`clacoto.tool_`): none of those is ever a project folder, so a label of one of these shapes goes
    to 'Other' on sight instead of growing an entry of its own.
    """
    text = str(name or '').strip()
    if not text:
        return True
    if re.fullmatch(r'\d+(?:\.\d+)*', text):
        return True
    if re.fullmatch(r'\(.*\)', text):
        return True
    return '.' in text


def _tool_stats_plugin_name(path: str) -> str:
    """The plugin a path inside the install homes belongs to; '' when the shape does not say.

    Search: plugin name from install path, version dir names the plugin, marketplace clone owner.

    `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/…` and
    `~/.claude/plugins/marketplaces/<marketplace>/…` are the two shapes the installs take; the
    version dir is a release of the plugin, never a repository of its own, so the name the report
    shows is the plugin's. '' — the path is outside the homes or its shape names nothing.
    """
    parts = os.path.realpath(os.path.expanduser(str(path or ''))).split(os.sep)
    for i, one in enumerate(parts):
        if one == 'cache' and i + 2 < len(parts):
            return parts[i + 2]
        if one == 'marketplaces' and i + 1 < len(parts):
            return parts[i + 1]
    return ''


def _tool_stats_other_or_label(text: str, main: str) -> str:
    """A folder that is no repository: its parent checkout's name if there is one, else 'Other'.

    Search: folder that is not a repository name, home dir repo label, scratch tree attribution.
    """
    parent = os.path.dirname(str(main or '').rstrip(os.sep))
    if parent and parent != main and _tool_stats_is_repo(parent):
        return os.path.basename(parent.rstrip(os.sep))
    return TOOL_STATS_OTHER_BUCKET


def _tool_stats_is_home_label(name: str) -> bool:
    """Whether a bare label names the account's HOME folder itself — a shelf, not a project.

    Search: home folder is not a project, home label falls to other bucket, account dir label

    The journals write the folder a command stood in: a run launched from the home directory
    leaves the label that folder's own name carries (`/home/alice` → 'alice'). That name is the
    account's shelf, not a project — home-style labels go to the leftover bucket. A home that
    IS a checkout or reads as a project by its content (a dotfiles repository) keeps answering
    for its work; only the plain shelf denies its name.
    """
    text = str(name or '').strip()
    if not text:
        return False
    try:
        home = os.path.realpath(os.path.expanduser('~')).rstrip(os.sep) or os.sep
    except OSError:
        return False
    if os.path.basename(home) != text:
        return False
    return not (_tool_stats_is_repo(home) or _tool_stats_looks_like_project(home))


def _tool_stats_repo_name(cwd: str = '', repo: str = '', root: str = '') -> str:
    """The repository a record worked in — the same checkout rule, read on the repository axis.

    Search: repository label of an event, version dir repository name, repo label normalization.

    The dev pages (the suite runs, the lint debt, the integrate log) group by REPOSITORY, not by
    project: what they must never show is the install's version dir where a repository name belongs.
    The event's folder answers first — the MAIN checkout, or the plugin a path inside the install
    homes names — then the label the writer recorded, kept when it is not a version-shaped string.
    Nothing answers → `TOOL_STATS_OTHER_BUCKET`. This is one rule read on a second axis, not a second
    rule: the same folder resolution, the same registry, the same 'nobody knows it' answer.
    """
    label = str(repo or '').strip()
    home_label = _tool_stats_is_home_label(label)
    if label and '/' not in label and not _tool_stats_not_a_project_name(label):
        # The writer named the repository it ran in: a name the registry confirms as owned
        # (machinery or a current project) stands; a foreign checkout speaks as the external
        # bucket and an old-core checkout as the legacy bucket; an unknown name keeps its shape.
        found = _tool_stats_project_index(root).get(label)
        if home_label and not (found and _tool_stats_is_repo(found[0])):
            found = None
        if found is None and home_label:
            return TOOL_STATS_OTHER_BUCKET
        if not found:
            return label
        state = found[1]
        if state in ('machinery', 'current'):
            return label
        if state == 'legacy':
            return TOOL_STATS_LEGACY_BUCKET
        if state == 'foreign':
            if _tool_stats_is_repo(found[0]) or _tool_stats_looks_like_project(found[0]):
                home = os.path.realpath(os.path.expanduser('~')).rstrip(os.sep)
                if home_label or label == os.path.basename(home) \
                        or (root and os.path.realpath(found[0]) ==
                            os.path.realpath(os.path.expanduser(root))):
                    return label
                return TOOL_STATS_EXTERNAL_BUCKET
            return TOOL_STATS_OTHER_BUCKET
    for one in (cwd, label):
        text = str(one or '').strip()
        if not text:
            continue
        if _tool_stats_under_plugin_dir(text):
            name = _tool_stats_plugin_name(text)
            if name:
                return name
            continue
        if _LAYER_CORE_SEG in os.path.realpath(os.path.expanduser(text)) + os.sep:
            # A suite run inside the pinned submodule is a run of the layer itself.
            return os.path.basename(text.split(os.sep + _LAYER_DIR_NAME + os.sep)[0].rstrip(os.sep))
        main = _tool_stats_folder_checkout(text)
        if main:
            # A folder that stands but is no repository names no repository: the home directory a
            # command ran in, a scratch tree. The label gets its turn, then 'Other'.
            if not (_tool_stats_is_repo(main) or _tool_stats_looks_like_project(main)):
                return _tool_stats_other_or_label(text, main)
            state = _tool_stats_layer_state(main)
            base = os.path.basename(main.rstrip(os.sep))
            if state in ('machinery', 'current'):
                return base
            if state == 'legacy':
                return TOOL_STATS_LEGACY_BUCKET
            home = os.path.realpath(os.path.expanduser('~')).rstrip(os.sep)
            if os.path.realpath(main) == home or (root and os.path.realpath(main) ==
                                                  os.path.realpath(os.path.expanduser(root))):
                return base
            return TOOL_STATS_EXTERNAL_BUCKET
        if '/' in text:
            # The folder no longer stands (a transcript of a checkout since deleted): the path still
            # names the repository the record was written in — the last answer available.
            tail = os.path.basename(os.path.realpath(os.path.expanduser(text)).rstrip(os.sep))
            if tail and not _tool_stats_not_a_project_name(tail) \
                    and tail not in (_LAYER_DIR_NAME, _LAYER_CORE_NAME):
                return tail
        if '/' not in text and not _tool_stats_not_a_project_name(text) \
                and not _tool_stats_is_home_label(text):
            return text
    return TOOL_STATS_OTHER_BUCKET


def _tool_stats_bucket_for_label(label: str, root: str = '') -> str:
    """A journal's own project label → the report's bucket; what the disk denies is 'Other'.

    Search: project label fallback bucket, legacy label is not a project, unknown project bucket.

    A record with no folder — or with one that no longer stands — is attributed by what its writer
    recorded, but the label is trusted only as far as the registry (`_tool_stats_project_index`)
    confirms it: an old-core checkout joins the legacy bucket; a plugin's name is machinery; a
    project on the current layer stays itself; the collection
    root's own name always answers (the report's subject is a project by definition). Everything the
    disk denies — the search machinery's labels, a card id, a bare version dir, a scratch folder that
    is no repository (`bs2`), an extension's `(host)` sentinel — is `TOOL_STATS_OTHER_BUCKET`: real
    machine work with no project to hang it on, counted inside "All projects", never offered.

    Args:
        label: the record's own `project` field.
        root: the collection root the registry is anchored at.

    Returns:
        str: the bucket label; never '', never None.
    """
    name = str(label or '').strip()
    if not name:
        return TOOL_STATS_OTHER_BUCKET
    if name in (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET, TOOL_STATS_OTHER_BUCKET):
        return name
    if root and name == os.path.basename(str(root).rstrip(os.sep)) \
            and not _tool_stats_is_home_label(name):
        found = _tool_stats_project_index(root).get(name)
        if found and found[1] in ('machinery', 'legacy'):
            return _tool_stats_bucket_of_state(name, found[1])
        return name
    if '/' in name or name.startswith('~'):
        # A path standing in for a project (an extension's retro record names its own root): the
        # folder rule answers; a path that no longer stands still says which folder the work happened
        # in, so its basename gets the label's turn — and what neither confirms is 'Other'.
        resolved = _tool_stats_cwd_bucket(name, root)
        if resolved:
            return resolved
        return _tool_stats_bucket_for_label(
            os.path.basename(os.path.realpath(os.path.expanduser(name)).rstrip(os.sep)), root)
    if _tool_stats_not_a_project_name(name):
        return TOOL_STATS_OTHER_BUCKET
    found = _tool_stats_project_index(root).get(name)
    if not found:
        # No checkout on this machine answers for the name: an old alias, a card id, a scratch
        # folder's basename, a checkout since deleted. The project is not resolvable, so the record
        # joins the one leftover bucket — counted inside "All projects", never named as a project.
        return TOOL_STATS_OTHER_BUCKET
    path, state = found
    if state == 'foreign':
        # A repository the layer never entered speaks as the external/other bucket, never as a
        # project filter; the report's own rooted subject keeps its name (tests and one-off runs).
        if not (_tool_stats_is_repo(path) or _tool_stats_looks_like_project(path)):
            return TOOL_STATS_OTHER_BUCKET
        if root and os.path.realpath(path) == os.path.realpath(os.path.expanduser(root)):
            return name
        return TOOL_STATS_EXTERNAL_BUCKET
    if state == 'machinery' and root and name == os.path.basename(str(root).rstrip(os.sep)):
        return TOOL_STATS_LAYER_BUCKET
    return _tool_stats_bucket_of_state(name, state)


def _tool_stats_projects_offered(root: str = '', names=(), index: dict | None = None) -> list:
    """The selector's options: the registry's projects and the two buckets, never the leftovers.

    Search: selector project list, projects connected to clacoto locally, offered project buckets.

    "All projects" is the client's own first option; beside it the page offers what the rule produced
    and the registry confirms:

    * every bucket the collection actually carries that a project folder may be named like — so a
      repository the events resolved to is selectable, and a connected project whose week was quiet
      stays on the list because the registry says it is installed;
    * the layer/plugins entry and the legacy entry, each ONE option;
    * never `TOOL_STATS_OTHER_BUCKET` (the leftovers: unattributable work, counted inside "All
      projects"), never a label whose shape says it is not a folder — a plugin install's version
      (`0.1.14`), an extension's parenthesised sentinel (`(host)`, `(sessions)`), a module name
      (`tool_find_steps`); never a name the registry resolves to the layer or to the old core, because
      that work already speaks under its bucket.

    Args:
        root: the collection root, the anchor of the registry scan.
        names: the project buckets the collected sections carry.
        index: a ready `_tool_stats_project_index` answer (one scan per collection).

    Returns:
        list[str]: the option labels, sorted; empty when nothing is offerable.
    """
    index = _tool_stats_project_index(root) if index is None else index
    seen = {str(one) for one in names or [] if one}
    bucket_names = (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                    TOOL_STATS_EXTERNAL_BUCKET, TOOL_STATS_OTHER_BUCKET)
    registry_names = _tool_stats_registry_names(index)
    if registry_names is not None:
        # The machine registry answers: names from the file, the buckets from the window.
        projects = sorted(one for one in registry_names if one not in bucket_names)
        buckets = [one for one in (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                                   TOOL_STATS_EXTERNAL_BUCKET) if one in seen]
        return projects + buckets
    out = set()
    for one in seen:
        if one in bucket_names or _tool_stats_not_a_project_name(one):
            continue                      # a bucket, a version, a sentinel: never a project
        found = index.get(one)
        if not found or found[1] != 'current':
            continue                      # only the connected Clacoto projects are offered
        out.add(one)                      # connected to the current layer, quiet window or not
    for name, (path, state) in index.items():
        if state == 'current':
            out.add(name)
    if root:
        short = os.path.basename(str(root).rstrip(os.sep))
        found = index.get(short)
        # The report's own subject is a project, unless it IS the layer / old core — or the owner's
        # home folder (decision 20.12: a machine-wide read rooted in ~ names no project called '~').
        if short in seen and not _tool_stats_is_home_label(short) \
                and (not found or found[1] not in ('machinery', 'legacy')):
            out.add(short)
    out.discard(TOOL_STATS_OTHER_BUCKET)
    projects = sorted(one for one in out if one not in bucket_names)
    # The buckets that stand beside the projects come LAST: what the machinery holds, what the old
    # core holds, and the counted external/other work (never a named external project).
    buckets = [one for one in (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                               TOOL_STATS_EXTERNAL_BUCKET) if one in seen]
    return projects + buckets


def _tool_stats_registry_names(index: dict) -> list | None:
    """The offered project names from the machine registry; None — the glob scan answers.

    Search: registry offered names, fill registry from glob scan once, projects from registry file.

    A registry file that exists answers from `project_registry_shown` (the check
    repeated, so a deleted folder drops out). A missing file is filled once from the
    glob scan: every 'current' checkout is registered, existing installations appear
    by themselves, and later calls read the file. A scan that registers nothing (a
    `.clacoto/tools` floor without init's files) leaves the file missing, so the
    caller keeps the scan's own answer for this collection.
    """
    try:
        from clacoto.project import project_registry  # noqa: PLC0415
    except Exception:                    # noqa: BLE001 — no registry module: the scan answers
        return None
    if project_registry.project_registry_file().exists():
        return [row['name'] for row in project_registry.project_registry_shown()]
    names = []
    for name, (path, state) in (index or {}).items():
        if state == 'current' and project_registry.project_registry_register(path):
            names.append(name)
    return sorted(names) or None


def _tool_stats_project_roots() -> list:
    """The registry's `[{name, root, registered}]` rows for `meta.project_roots`; [] when unreadable.

    Search: meta project roots, registry name to root, project_roots meta.
    """
    try:
        from clacoto.project import project_registry  # noqa: PLC0415
        return project_registry.project_registry_list()
    except Exception:                    # noqa: BLE001 — the report never waits on the registry
        return []


def _tool_stats_shown_roots() -> dict:
    """{root: name} of every project the page shows; read again only when the registry file changed.

    Search: roots of shown projects, registry roots for the stats, projects the plugin works in.
    """
    global _tool_stats_shown_cache
    try:
        from clacoto.project import project_registry  # noqa: PLC0415
        file = project_registry.project_registry_file()
        mark = (str(file), file.stat().st_mtime_ns)
        if _tool_stats_shown_cache is None or _tool_stats_shown_cache[0] != mark:
            _tool_stats_shown_cache = (mark, {row['root']: row['name']
                                              for row in project_registry.project_registry_shown()})
        return _tool_stats_shown_cache[1]
    except Exception:                    # noqa: BLE001 — the report never waits on the registry
        return {}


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
    The extension roots come from the one resolver the search uses
    (`tool_find_roots_extension_rows` — entry points ∪ plugin sidecars).
    """
    from clacoto_tools.config_.config_root import (config_root_layer_checkout,  # noqa: PLC0415
                                             config_root_main_root)
    bases = [Path(root) if root else Path.cwd()]
    layer = config_root_layer_checkout(__file__)
    if layer is not None:
        bases.append(layer)
    try:
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows  # noqa: PLC0415
        bases.extend(root for root, _name in tool_find_roots_extension_rows())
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


def _tool_stats_memory_project_roots(root: str = '') -> list:
    """Configured project checkouts that carry a `.clacoto/memory` store — the memory scope.

    Search: configured project roots with memory, every project memory store, memory report scope

    The registry (`_tool_stats_project_index`) knows the machine's checkouts; this keeps those
    with a memory store (plus an explicit `CLACOTO_PROJECT_ROOT` and the collection root), resolved
    by path so ten worktrees of one repository contribute one store. The collector labels each
    row by its own store project, not by the layer/plugin bucket a plugin checkout may resolve to.
    """
    candidates = []
    override = str(os.environ.get('CLACOTO_PROJECT_ROOT', '')).strip()
    if override:
        candidates.append(Path(override))
    if root:
        candidates.append(Path(root))
    try:
        index = _tool_stats_project_index(root or '')
    except Exception:                      # noqa: BLE001 — discovery is context, never fatal
        index = {}
    candidates.extend(Path(path) for path, _state in index.values())
    from clacoto.tool_.outcome.outcome_store import outcome_store_folder  # noqa: PLC0415
    out, seen = [], set()
    for one in candidates:
        try:
            path = Path(one).expanduser().resolve()
        except OSError:
            continue
        key = str(path)
        if key in seen or not outcome_store_folder(path).is_dir():
            continue
        seen.add(key)
        out.append(path)
    return sorted(out, key=str)


def _tool_stats_store_project_label(owner, root: str = '') -> str:
    """The project bucket of a memory store: the store root's own folder name, never its layout.

    Search: memory row project label, label memory by store project, plugin memory store label

    The universal pool and the layer/plugin bucket are about machinery; a row listed from
    `dashboard/.clacoto/memory` belongs to `dashboard` in the table even though the checkout is a
    plugin (audit item 6). A home folder or an unreadable name falls back to the leftover bucket.
    """
    path = os.path.realpath(os.path.expanduser(str(owner or '').strip()))
    name = os.path.basename(path.rstrip(os.sep))
    if not name or name == os.sep or _tool_stats_is_home_label(name):
        return TOOL_STATS_OTHER_BUCKET
    if os.path.isdir(path):
        found = _tool_stats_project_index(root).get(name)
        state = found[1] if found else _tool_stats_layer_state(path)
        if state in ('machinery', 'current'):
            return name
        if state == 'legacy':
            return TOOL_STATS_LEGACY_BUCKET
        if state == 'foreign' and (_tool_stats_is_repo(path)
                                   or _tool_stats_looks_like_project(path)):
            return TOOL_STATS_EXTERNAL_BUCKET
        if state == 'foreign':
            return TOOL_STATS_OTHER_BUCKET
    return TOOL_STATS_OTHER_BUCKET if os.path.isdir(path) and not _tool_stats_is_repo(path) \
        and not _tool_stats_looks_like_project(path) else name


def _tool_stats_root(root: str = '', project: str = '') -> str:
    """Project root: explicit, the configured project, or the git top of the current folder.

    Search: stats report root, explicit project root env, worktree main folder root.

    A configured `CLACOTO_PROJECT_ROOT` wins over the current folder exactly as an explicit
    `root` argument does, so a service or builder can pin its report scope instead of inheriting
    the cwd of whichever process triggered the refresh. A worktree still climbs to the main
    folder when the root comes from the cwd.
    """
    if root:
        return os.path.realpath(os.path.expanduser(root))
    if project and (os.sep in project or os.path.isdir(os.path.expanduser(project))):
        return os.path.realpath(os.path.expanduser(project))
    configured = str(os.environ.get('CLACOTO_PROJECT_ROOT', '') or '').strip()
    if configured:
        configured = os.path.expanduser(configured)
        if os.path.isabs(configured):
            return os.path.realpath(configured)
    cwd = os.getcwd()
    try:
        from clacoto_tools.config_.config_root import (  # noqa: PLC0415
            config_root_project, config_root_project_main)
        place = config_root_project(cwd)
        if place['project_root'] is not None:
            project = Path(place['project_root'])
            parts = project.parts
            if '.claude' in parts and 'worktrees' in parts:
                main = config_root_project_main(cwd)
                if main is not None and main.is_dir():
                    cwd = str(main)
                elif project.is_dir():
                    cwd = str(project)
            elif project.is_dir():
                cwd = str(project)
    except (OSError, ValueError):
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


def _tool_stats_cwd_worktree(cwd: str) -> str:
    """The linked worktree copy name a folder lies in; '' when it is not inside one.

    Search: linked worktree name of a cwd, copy name in the run report, worktree row label

    A card copy has the shape `<project>/.claude/worktrees/<name>`; the folder itself may be
    a subfolder of that copy, so the name is the path part right after `worktrees`. The path
    is read as text, not through git, so a copy that was removed after the run still names
    itself; a plain checkout or a path of another shape answers ''.
    """
    parts = str(cwd or '').split(os.sep)
    if '.claude' in parts and 'worktrees' in parts:
        cut = max(i for i, one in enumerate(parts) if one == '.claude')
        if cut + 2 < len(parts) and parts[cut + 1] == 'worktrees' and parts[cut + 2]:
            return parts[cut + 2]
    return ''


def _tool_stats_event_worktree(event: dict, recipes_path: str = '') -> str:
    """The copy name of one event's working folder; '' when it has none.

    Search: event worktree copy, linked worktree name of a journal event

    The event's own `cwd` answers first; a record without one is resolved through its
    session's working folder, the same map `_tool_stats_event_project` uses. Only the path
    shape is read, never git, so a deleted copy still names itself.
    """
    cwd = str(event.get('cwd') or '')
    if not cwd:
        cwd = _tool_stats_session_cwds(event, recipes_path).get(str(event.get('session') or ''), '')
    return _tool_stats_cwd_worktree(cwd)


def _tool_stats_event_project(event: dict, recipes_path: str = '', root: str = '',
                              aliases: dict | None = None) -> str | None:
    """THE project of one event: the bucket the rule gives it — the folder first, the label after.

    Search: event project bucket, one rule for the project label, journal label fallback.

    The one function every project label of the report comes through — the KPI buckets, the
    per-project charts, the Overview's Projects table, the Retro scope. It owns nothing of its own:
    `_tool_stats_cwd_bucket` answers for a folder (main checkout, plugin, old core), the learned
    session alias and the journal label answer for a record without one, and a label that resolves
    to no bucket is `TOOL_STATS_OTHER_BUCKET`. A section may not invent a fourth way.

    A temp folder (`cd /tmp`) is the project the record's session works in elsewhere. None — a
    synthetic temp cwd of a session no project knows: the caller drops the record. A record without any folder answer
    consults the learned session alias (another record of the same session resolved to a project)
    before falling back to its journal label — a legacy label like 'old-label' is an alias of the project
    its own session worked in, never a hard-coded name.
    """
    cwd = str(event.get('cwd') or '')
    if not cwd:
        cwd = _tool_stats_session_cwds(event, recipes_path).get(str(event.get('session') or ''), '')
    if cwd:
        proj = _tool_stats_cwd_bucket(cwd, root)
        if proj:
            return proj
        if proj is None:                 # a temp folder: the project its session works in, if any
            return (aliases or {}).get(str(event.get('session') or '')) or None
    if aliases:
        alias = aliases.get(str(event.get('session') or ''))
        if alias:
            return alias
    return _tool_stats_bucket_for_label(str(event.get('project') or ''), root)


def _tool_stats_base_window_nd(days: list, hours: list, now: float, n: int) -> dict:
    """The last N calendar days, today among them, and the N calendar days before them.

    The data stand in whole-day buckets, so a day belongs to one window only: a boundary day in
    both would be counted twice, and `7d` would hold eight dates.
    """
    if n <= 0:
        return {'family': 'day', 'current': list(days), 'previous': []}
    if not float(now or 0):
        return {'family': 'day', 'current': list(days[-n:]), 'previous': list(days[-2 * n:-n])}
    end_day = tool_stats_base_day_key(now)
    today = date.fromisoformat(end_day)
    cur_start = (today - timedelta(days=n - 1)).isoformat()
    prev_start = (today - timedelta(days=2 * n - 1)).isoformat()
    current = [d for d in days if cur_start <= d <= end_day]
    previous = [d for d in days if prev_start <= d < cur_start]
    return {'family': 'day', 'current': current, 'previous': previous}
