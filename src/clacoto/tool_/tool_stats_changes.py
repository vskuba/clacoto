"""The git provenance behind the Tools page's "New and updated tools" chart (owner 19.12).

Search: tool file first commit, tool last change commits in window, new updated tools provenance,
git log cached per repo head, run-first fallback for a file with no history.
Documentation: tool_report

Every run in the usage journal names a tool by its module address; a module lives in a file, a file
lives in a repository. For each tool the report saw running this collector resolves the file
(`clacoto_path_module_path` — the layer checkout, the plugin floors, then the tool's own project
root) and reads the owning repo with two read-only commands: `git log --since --until --name-status`
(one pass over the window, every touched file keeps its commit dates and statuses) and `git ls-files`
(what the repo tracks today). From that the per-tool item meta gains:

* `added` — the epoch of the file's first commit inside the collection window; a file added BEFORE
  the window (or a rename, which carries status R, not A) has no `added`;
* `commits` — the epochs of the window's commits that touched the file (newest `TOOL_STATS_CHANGES_
  COMMITS` kept — a file with more is loud enough already); `last` — the newest of them;
* `git` — whether the repo knows the file at all (tracked, or touched in the window).

The NEW/UPDATED verdict itself is per-INTERVAL — the page switches intervals and the project filter
client-side — so the model ships dates, not verdicts, and the layout classifies: a file whose
`added` falls inside the interval is New; an older tracked file with commits inside the interval is
Updated. Where git has nothing to say (a console shim, a wheel, a file outside any repo) the
fallback is `run_first` — the tool's first run, which the hub records from the usage journal.

Nothing is written anywhere: the log is read-only, and the per-repo answer is cached in-process by
(repo, HEAD, window), so a refresh landing on the same HEAD reads git once per repo, not per file.

The roster half (data bug 3, owner 20.12): the page must also see the tools born or changed this
week that the journal never saw running. The caller hands `tool_stats_changes_collect` the tool
files its catalogs know (the layer's floors, the installed extensions' floors); the same cached
window log answers for them — a file with a commit inside the window joins the item map with
`never_run` and 0 runs, a file git never touched this week does not. The origin of such a row is
the floor the file stands on, which is exactly what the bug asked to read: where the tool lives
now, not what the first event happened to look like.
"""
import os
from pathlib import Path

# (repo, head, since, until) -> ({path: [(epoch, status)]}, {tracked paths}); a new HEAD or window
# invalidates the slot, a repeated refresh on the same HEAD costs nothing.
_changes_log_cache: dict = {}
# One file's commit list ships capped: the newest dates matter for "newest change first".
TOOL_STATS_CHANGES_COMMITS = 50
# The short commit ids a tool's row carries: enough to fold the window's bulk commits (a commit
# that touched 20+ tools) without shipping a whole history per row.
TOOL_STATS_CHANGES_CIDS = 12


def tool_stats_changes_collect(meta_map: dict, since: float, until: float,
                               cwds: dict | None = None, roster: list | None = None) -> None:
    """Fill the per-tool provenance (`added`/`commits`/`last`/`git`) into the Tools item meta.

    Search: collect tool provenance dates, fill added commits last git into item meta,
    born and changed tools never run.

    Args:
        meta_map: the section's `items['tools']` meta map, keyed by the run key.
        since/until: the collection window's epoch bounds.
        cwds: {run key: a folder the tool ran in} — a project tool's file is resolved under its
            own repository, the layer's and an extension's need no hint (the floors answer).
        roster: [(key, absolute file, origin)] — the tool files the catalogs know, the layer's
            floors and the installed extensions'. A tool file git BORN or CHANGED inside the
            window but the journal never saw running gets its meta row here (0 runs,
            `never_run`, the floor as `origin`): data bug 3 — the roster was built from runs,
            so fresh tools stayed invisible until their first event.
    Failure-soft: a repo git cannot answer just leaves its tools without provenance.
    """
    if not meta_map and not roster:
        return
    cwds = cwds or {}
    by_repo: dict = {}          # repo folder -> [(key, path relative to the repo)]
    for key, meta in meta_map.items():
        found = _changes_module_file(key, cwds.get(key) or '')
        if found is None:
            continue            # a console shim, a wheel name, an unresolvable address
        answer = _changes_git_file(found)
        if answer is None:
            continue            # a file no git repository owns — the run-first fallback decides
        repo, rel = answer
        by_repo.setdefault(repo, []).append((key, rel, found))
    for repo, pairs in by_repo.items():
        answer = _changes_repo_log(repo, since, until)
        if answer is None:
            continue
        rows, tracked = answer
        for key, rel, found in pairs:
            meta = meta_map[key]
            events = rows.get(rel) or []
            meta['git'] = rel in tracked or bool(events)
            meta['repo'] = _changes_package_name(found, repo)  # WHERE the file lives now
            added = sorted(ts for ts, _s, _c in events if _s[:1] == 'A')
            if added:
                meta['added'] = added[0]
            if events:
                _fill_changes(meta, events)
    for key, file, side in (roster or []):
        if key in meta_map:
            continue            # a tool that ran keeps its row, its birth run and its meta
        answer = _changes_git_file(Path(str(file)))
        if answer is None:
            continue
        repo, rel = answer
        log = _changes_repo_log(repo, since, until)
        if log is None:
            continue
        events = log[0].get(rel) or []
        if not events:
            continue            # born or changed inside the window only — what the roster asks
        meta = {'origin': side, 'git': True, 'never_run': True,
                'repo': _changes_package_name(Path(str(file)), repo)}
        added = sorted(ts for ts, _s, _c in events if _s[:1] == 'A')
        if added:
            meta['added'] = added[0]
        _fill_changes(meta, events)
        meta_map[key] = meta


def _fill_changes(meta: dict, events: list) -> None:
    """The window's commits of one file into the meta: dates (`commits`/`last`, newest first,
    capped) and the short commit ids (`cids`) — the id is what lets the roster fold a bulk
    change: tools whose `cids` share one id were touched by the SAME commit (owner 20.12)."""
    stamps = sorted(((ts, cid) for ts, _s, cid in events if ts), reverse=True)
    meta['commits'] = sorted(ts for ts, _c in stamps[:TOOL_STATS_CHANGES_COMMITS])
    if stamps:
        meta['last'] = stamps[0][0]
        seen: list = []
        for _ts, cid in stamps:
            if cid and cid not in seen:
                seen.append(cid)
        meta['cids'] = seen[:TOOL_STATS_CHANGES_CIDS]


def _changes_git_file(path: Path):
    """(repo root, path relative to it) for a tool file; None when no git checkout owns it.

    Search: tool file to its repository, plugin install cache dir to marketplace clone.

    The file's own checkout answers first. A version dir of a plugin install
    (`…/plugins/cache/<market>/<plugin>/<version>/…`) is a copy, not a repository — the clone
    the install came from is: `…/plugins/marketplaces/<market>/…` carries the same tree (a
    single-plugin marketplace holds the floors at its root, a multi-plugin one under the
    plugin's folder). The shape names the layout; no plugin is hard-coded.
    """
    repo = _changes_repo_root(path.parent)
    if repo is not None:
        return repo, os.path.relpath(str(path), str(repo)).replace(os.sep, '/')
    parts = list(path.parts)
    if 'plugins' not in parts or 'cache' not in parts:
        return None
    i, j = parts.index('cache'), parts.index('plugins')
    if i <= j or len(parts) <= i + 4:
        return None
    market, plugin, tail = parts[i + 1], parts[i + 2], parts[i + 4:]
    base = Path(*parts[:j + 1]) / 'marketplaces' / market
    if _changes_repo_root(base) is None:
        return None
    for rel in ('/'.join([plugin, *tail]), '/'.join(tail)):
        if (base / rel).is_file():
            return base, rel
    return None


def _changes_module_file(key: str, cwd: str = ''):
    """The file a run key names: the tool's own project roots first, then the layer floors.

    Search: resolve run key to module file, project tool file lookup.

    A key is a module address (`tool_.tool_find`) or a function address (`tool_find.tool_find`):
    the last segment is tried as the function too. None — no file answers (the caller skips it).
    A project tool lives under `.clacoto/tools`, `.clacoto`, or the legacy roots — the project's
    tool directories, not the project root itself, are the cores the module resolver reads.
    """
    try:
        from clacoto_tools.path import clacoto_path_module_path  # noqa: PLC0415 — the layout seam
    except ImportError:
        return None
    roots: list = []
    if cwd:
        top = _changes_repo_root(Path(cwd))
        if top is not None:
            try:
                from clacoto_tools.config_.config_root import config_root_package  # noqa: PLC0415
                package = Path(config_root_package(
                    cwd, git_root=top, keep_clacoto_tools=False)['package_root'])
            except Exception:                # noqa: BLE001 — project resolution is failure-soft
                package = top
            try:
                from clacoto.project.project import clacoto_tool_dirs  # noqa: PLC0415
                roots.extend(str(one) for one in clacoto_tool_dirs(package))
            except Exception:                # noqa: BLE001 — project resolution is failure-soft
                pass
            roots.append(str(package))     # a project tool lives in its own package first
    roots.append(None)                 # then the layer checkout and the plugin floors
    for core in roots:
        for cand in ([key, key.rsplit('.', 1)[0]] if '.' in key else [key]):
            try:
                hit = clacoto_path_module_path(cand, core)
            except Exception:                    # noqa: BLE001 — resolution is context, never fatal
                hit = None
            if hit is not None:
                return Path(str(hit))
    return None


def _changes_repo_root(folder: Path):
    """Walk up to the folder that owns the git repository of this file (a worktree dir counts).

    Search: file to its git repo, nearest checkout directory.

    The git root stays the log and path-consistency scope: `git log --name-status`
    reports repository-relative paths. The package root is resolved separately for
    project-tool lookup and the `repo` column (`_changes_package_name`).
    """
    folder = Path(folder)
    for base in [folder, *folder.parents]:
        if (base / '.git').exists():
            return base
    return None


def _changes_package_name(path: Path, repo) -> str:
    """The package root's folder name for the `repo` column, else the git repository name."""
    try:
        from clacoto_tools.config_.config_root import config_root_package  # noqa: PLC0415
        place = config_root_package(path, git_root=repo, keep_clacoto_tools=False)
        return Path(place['package_root']).name
    except Exception:                    # noqa: BLE001 — label fallback stays safe
        return Path(repo).name


def _changes_repo_log(repo: Path, since: float, until: float):
    """({path: [(epoch, status, short-cid)]} over the window, {tracked paths}); None when git refuses.

    The answer is cached per (repo, HEAD, window): the hourly refresh reads git ONCE per repository.
    """
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    head = git_command_ask(repo, 'rev-parse', 'HEAD')
    if not head:
        return None                        # not a repository (or git refused) — nothing to read
    key = (str(repo), head, int(since), int(until))
    if key in _changes_log_cache:
        return _changes_log_cache[key]
    out = git_command_ask(repo, 'log', '--no-merges', f'--since=@{int(since)}',
                          f'--until=@{int(until)}', '--pretty=format:%H%x09%at', '--name-status')
    rows: dict = {}
    stamp = None
    cid = ''
    for line in out.splitlines():
        if not line.strip():
            continue
        head_parts = line.split('\t')
        if len(head_parts) == 2 and len(head_parts[0]) == 40:
            try:
                stamp = int(head_parts[1])
            except ValueError:
                stamp = None
            cid = head_parts[0][:8]        # the short id the roster folds bulk changes by
            continue
        if stamp is None:
            continue
        parts = line.split('\t')
        status = parts[0]
        if len(parts) >= 3 and status[:1] in ('R', 'C'):
            # a rename/edit of the NEW path: the file's history follows it (not a fresh birth)
            rows.setdefault(parts[2], []).append((stamp, status, cid))
        elif len(parts) >= 2 and status[:1] in ('A', 'M'):
            rows.setdefault(parts[1], []).append((stamp, status, cid))
    listing = git_command_ask(repo, 'ls-files', '-z', '--full-name')
    tracked = {p for p in listing.split('\0') if p}
    answer = (rows, tracked)
    _changes_log_cache[key] = answer
    if len(_changes_log_cache) > 16:       # the refresh touches few repos; the cache must not roam
        _changes_log_cache.clear()
        _changes_log_cache[key] = answer
    return answer

