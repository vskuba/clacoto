"""The Development section of the stats report: tool development read from git history.

Search: tool development stats, tools added improved from git, tool commits per day,
git log tool files, development section roots.

For the layer and each known project root (the same roots the stats collection knows) a read-only
`git log` over the window lists the commits and the files each touched. A public tool file is a
`<pkg>/<module>.py` under a namespace package (a directory ending in `_`), tests excluded. A commit
ADDS a tool file (status A) or IMPROVES an existing one (status M, or a rename that also edits);
bulk commits (over ten files) and rename-only commits (pure moves) are not development. The result
is per day×repo buckets: add/commit counts and the added/improved console lines with commit counts.

The git answer is cached per repo HEAD (and window): a refresh that lands on the same HEAD reuses
it, a new commit invalidates it. Nothing is written into the repositories — the log is read-only.
"""
import re
from datetime import datetime
from pathlib import Path, PurePosixPath

# A commit touching more files than this is a bulk change (a merge of a branch, a mass rename),
# not the development of one tool — it stays out of the added/improved counts.
DEVELOPMENT_BULK_FILES = 10
# Namespace packages whose files are test infrastructure, not public tools.
DEVELOPMENT_SKIP_PACKAGES = ('tests_',)
# The git log record header: a full sha and the author epoch, tab-separated.
_DEVELOPMENT_HEADER = re.compile(r'^([0-9a-f]{40})\t(\d+)$')
# (root, head, since, until) -> the parsed commits; a new HEAD or window invalidates the slot.
_development_log_cache: dict = {}


def tool_stats_development_roots(root: str = '') -> list:
    """The repositories the Development section reads: the collection root's main checkout, the
    layer checkout and the installed extensions' tool roots — deduped by resolved main root.

    Search: development section roots, layer and project roots stats knows.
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


def tool_stats_development_collect(roots: list, since: float, until: float,
                                   data: dict, items: dict) -> None:
    """Fill the Development section's per-day×repo buckets from the roots' git history.

    Search: collect development buckets, tools added improved per day repo.
    """
    for root in roots:
        root = Path(root)
        commits = _development_log(root, since, until)
        repo = root.name
        for commit in commits:
            files = commit['files']
            if len(files) > DEVELOPMENT_BULK_FILES or _development_rename_only(files):
                continue
            day = datetime.fromtimestamp(commit['t']).strftime('%Y-%m-%d')
            bucket = data.setdefault(day, {}).setdefault(repo, {})
            touched = False
            for status, path, newpath in files:
                if not _development_tool_file(newpath):
                    continue
                if status == 'A':
                    touched = True
                    _development_added(bucket, items, repo, newpath, commit['t'], day)
                elif status == 'M' or (status[:1] in ('R', 'C') and status[1:] != '100'):
                    touched = True
                    _development_improved(bucket, items, repo, newpath, commit['t'], day)
            if touched:
                bucket['dev_commits'] = bucket.get('dev_commits', 0) + 1


def _development_log(root: Path, since: float, until: float) -> list:
    """The repo's non-merge commits in the window with their file statuses; cached per HEAD.

    Search: git log tool commits cached per head, development git history read only.
    """
    from clacoto.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    head = git_command_ask(root, 'rev-parse', 'HEAD')
    if not head:
        return []                        # not a repository (or git refused) — nothing to read
    key = (str(root), head, int(since), int(until))
    if key in _development_log_cache:
        return _development_log_cache[key]
    out = git_command_ask(root, 'log', '--no-merges', f'--since=@{int(since)}',
                          f'--until=@{int(until)}', '--pretty=format:%H%x09%at', '--name-status')
    commits = _development_parse(out)
    _development_log_cache[key] = commits
    return commits


def _development_parse(out: str) -> list:
    """The `git log --name-status` text as commits: a sha/epoch header line, then status lines.

    Search: parse git log name status, development commit files.
    """
    commits, cur = [], None
    for line in out.splitlines():
        if not line.strip():
            continue
        header = _DEVELOPMENT_HEADER.match(line)
        if header:
            cur = {'sha': header.group(1), 't': int(header.group(2)), 'files': []}
            commits.append(cur)
            continue
        if cur is None:
            continue
        parts = line.split('\t')
        status = parts[0]
        if len(parts) >= 3 and status[:1] in ('R', 'C'):
            cur['files'].append((status, parts[1], parts[2]))
        elif len(parts) >= 2:
            cur['files'].append((status, parts[1], parts[1]))
    return commits


def _development_rename_only(files: list) -> bool:
    """Whether every change is a pure move (a rename/copy at 100% similarity) — not development.

    Search: rename only commit, pure move exclusion.
    """
    return bool(files) and all(status[:1] in ('R', 'C') and status[1:] == '100'
                               for status, _path, _new in files)


def _development_tool_file(path: str) -> bool:
    """Whether a repo-relative path is a public tool file: `<pkg>/<module>.py` under a namespace
    package (a directory ending in `_`), tests and private modules excluded.

    Search: is a public tool file, namespace package module classifier.
    """
    pure = PurePosixPath(path)
    if pure.suffix != '.py':
        return False
    name = pure.name
    if name.startswith('_') or name.endswith('_test.py') or name in ('conftest.py', '__init__.py'):
        return False
    parts = pure.parts
    if any(one in DEVELOPMENT_SKIP_PACKAGES for one in parts[:-1]):
        return False
    return len(parts) >= 2 and parts[-2].endswith('_')


def _development_added(bucket: dict, items: dict, repo: str, path: str, t: float, day: str) -> None:
    """One added tool file: the per-day add count and the console line `+ <path> (<repo>, MM-DD)`.

    Search: development added tool line, tool add console item.
    """
    bucket['dev_added'] = bucket.get('dev_added', 0) + 1
    key = f'{repo}|{path}'
    bucket.setdefault('added', {})[key] = [1, t]
    stamp = datetime.fromtimestamp(t).strftime('%m-%d')
    items.setdefault('added', {}).setdefault(key, {
        'word': 'Dev', 'project': repo,
        'parts': [{'t': f'+ {path}', 'k': 'success'}, {'t': f'({repo}, {stamp})', 'k': 'muted'}]})


def _development_improved(bucket: dict, items: dict, repo: str, path: str, t: float, day: str) -> None:
    """One commit improving an existing tool file: the per-day touch count and the console line
    `~ <path>` with the commit count as its badge.

    Search: development improved tool line, tool commit count item.
    """
    key = f'{repo}|{path}'
    row = bucket.setdefault('improved', {}).setdefault(key, [0, t])
    row[0] += 1
    row[1] = max(row[1], t)
    items.setdefault('improved', {}).setdefault(key, {
        'word': 'Dev', 'project': repo,
        'parts': [{'t': f'~ {path}', 'k': 'warning'}, {'t': f'({repo})', 'k': 'muted'}]})