"""The date provenance behind the Tools page and its lifetime ledger (owner 19.12, 30.12).

Search: tool file first commit, tool last change commits in window, new updated tools provenance,
tool dates ledger, changed meta new improved, git log cached per repo head, shallow safe history,
run-first fallback for a file with no history.
Documentation: tool_report

Every run in the usage journal names a tool by its module address; a module lives in a file, a file
lives in a repository. For each tool the report saw running this collector resolves the file
(`clacoto_path_module_path` — the layer checkout, the plugin floors, the tool's own project root,
then a project's site-packages) and fills two kinds of provenance into the item meta.

The lifetime record (`changed`):

* A JSON ledger in the core's state folder (`~/.cache/clacoto/stats-tool-dates.json`, overridden by
  `TOOL_STATS_CHANGES_LEDGER`) keeps one row per tool module address:
  `{hash, born, changed}`. `hash` fingerprints CODE — the Python AST without docstrings, comments
  and positions; a folder tool (address ending `_`) hashes all its non-test `.py` files sorted by
  name; any other file hashes its bytes. The collector updates the ledger on every run, atomically
  under a side-file lock. The first run (no ledger file yet) leaves unknown dates `null` instead of
  declaring every tool new today. A new address takes history dates when a full checkout knows
  them, else `now` after the first run; a changed hash records the last code-change commit when
  history knows it, else `now`; an unchanged hash writes nothing. A tool moved to another address
  with the same code hash inherits the vanished address's row and is not new. Disappeared tools
  stay in the ledger.
* History is only a helper for the first meeting and for a changed hash, and NEVER comes from a
  shallow repository (`git rev-parse --is-shallow-repository` true). Plugins and universal tools
  use a full checkout of the same package when the machine has one: the loop universal checkout
  setting, dependent-test roots, marketplace sources and the project registry are matched by the
  package name in `pyproject.toml` and the path inside the package. `born` is the file's first
  commit (renames followed); `changed` is the last commit whose code fingerprint differs from its
  predecessor (a comments/docstrings-only commit does not count); history is read at most 60
  versions deep with one git log pass per repository plus a batched blob reader.
* Item meta gains `changed: {kind: 'new' | 'improved', at: <epoch>}` (absent when nothing is known):
  `new` when `changed` is absent or not later than `born + 1 day`, else `improved`; `at` is
  `changed` or `born`.

The window record (`added`/`commits`/`last`/`git`/`cids`) keeps its old names and meaning: one
cached `git log --since --until --name-status` pass over the window per repository and `git ls-files`
for the tracked set. A shallow repository never contributes `added`: its boundary commit is not a
birth. The roster half still adds a never-run tool touched inside the window with `never_run` and
its origin; the ledger records its dates on every run whether or not it ran.

Nothing else is written: reads are read-only, the per-repo window answer is cached in-process by
(repo, HEAD, window), and later runs only fingerprint files. The NEW/UPDATED verdict itself stays
per-interval on the page, so the model ships dates, not verdicts.
"""
import ast
import fcntl
import hashlib
import json
import os
import subprocess
import tokenize
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

# (repo, head, since, until) -> ({path: [(epoch, status)]}, {tracked paths}, shallow); a new HEAD
# or window invalidates the slot, a repeated refresh on the same HEAD costs nothing.
_changes_log_cache: dict = {}
# One file's commit list ships capped: the newest dates matter for "newest change first".
TOOL_STATS_CHANGES_COMMITS = 50
# The short commit ids a tool's row carries: enough to fold the window's bulk commits (a commit
# that touched 20+ tools) without shipping a whole history per row.
TOOL_STATS_CHANGES_CIDS = 12
# The lifetime ledger: the one state file this collector owns.
TOOL_STATS_CHANGES_LEDGER = '~/.cache/clacoto/stats-tool-dates.json'
TOOL_STATS_CHANGES_LEDGER_ENV = 'TOOL_STATS_CHANGES_LEDGER'
# How many versions of one file the history scan compares; born still names the real first commit.
TOOL_STATS_CHANGES_HISTORY_VERSIONS = 60
# A change within one day of birth still reads as `new` (the tool was being born, not matured).
TOOL_STATS_CHANGES_NEW_DAY = 86400


def tool_stats_changes_ledger_path(path=None) -> Path:
    """The lifetime ledger path; an explicit argument, `TOOL_STATS_CHANGES_LEDGER`, or the default.

    Search: tool dates ledger path, changed dates state file, lifetime ledger location.
    """
    chosen = str(path or '').strip() or os.environ.get(TOOL_STATS_CHANGES_LEDGER_ENV, '') \
        or TOOL_STATS_CHANGES_LEDGER
    return Path(os.path.expanduser(str(chosen)))


def tool_stats_changes_collect(meta_map: dict, since: float, until: float,
                               cwds: dict | None = None, roster: list | None = None,
                               ledger_path=None) -> None:
    """Fill the per-tool provenance into the Tools item meta.

    Search: collect tool provenance dates, fill added commits last changed git into item meta,
    born and changed tools never run.

    Args:
        meta_map: the section's `items['tools']` meta map, keyed by the run key.
        since/until: the collection window's epoch bounds.
        cwds: {run key: a folder the tool ran in} — a project tool's file and a package file are
            resolved under their own repository, the layer's and an extension's need no hint.
        roster: [(key, absolute file, origin)] — the tool files the catalogs know, the layer's
            floors and the installed extensions'. A tool file git born or changed inside the
            window but the journal never saw running gets its meta row here (0 runs,
            `never_run`, the floor as `origin`): data bug 3 — the roster was built from runs, so
            fresh tools stayed invisible until their first event. The ledger records every roster
            tool's dates regardless of the window.
        ledger_path: a custom ledger file for tests; empty — the machine-wide state file.
    Failure-soft: a repo git cannot answer just leaves its tools without provenance.
    """
    if not meta_map and not roster:
        return
    cwds = cwds or {}
    now = int(float(until))
    ctx = _changes_context()
    roster_entries = []
    for key, file, side in (roster or []):
        path = Path(str(file))
        if path.exists():
            roster_entries.append((key, path, side))
    resolved: dict = {}
    window_resolved: dict = {}
    for key in meta_map:
        found = _changes_module_file(key, cwds.get(key) or '')
        if found is not None:
            window_resolved[key] = found
            if found.exists():
                resolved[key] = found
            continue
        by_package = _changes_package_file(key, cwds.get(key) or '')
        if by_package is not None and by_package.exists():
            window_resolved[key] = by_package
            resolved[key] = by_package
            continue
        by_roster = _changes_roster_file(key, roster_entries)
        if by_roster is not None:
            window_resolved[key] = by_roster
            resolved[key] = by_roster
    for key, path, _side in roster_entries:
        window_resolved.setdefault(key, path)
        resolved.setdefault(key, path)
    hashes: dict = {}
    for key, path in list(resolved.items()):
        try:
            hashes[key] = _changes_tool_hash(key, path)
        except OSError:
            resolved.pop(key, None)
    changed_meta: dict = {}
    active_keys = set(meta_map) | {key for key, _path, _side in roster_entries}
    target = tool_stats_changes_ledger_path(ledger_path)
    lock_path = target.with_name(target.name + '.lock')
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_handle = open(lock_path, 'a+', encoding='utf-8')
    except OSError:
        lock_handle = None
        target = None
    if target is not None:
        with lock_handle:
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
            try:
                first_run = not target.exists()
                ledger = _changes_ledger_read(target)
                dirty = _changes_ledger_update(
                    ledger, resolved, hashes, active_keys, first_run, now, ctx)
                if dirty:
                    _changes_ledger_write(target, ledger)
                for key, row in ledger.items():
                    if key not in resolved:
                        continue
                    meta = _changes_changed_meta(row.get('born'), row.get('changed'))
                    if meta is not None:
                        changed_meta[key] = meta
            finally:
                fcntl.flock(lock_handle, fcntl.LOCK_UN)
    for key, meta in changed_meta.items():
        if key in meta_map:
            meta_map[key]['changed'] = meta
    _changes_fill_window(meta_map, window_resolved, since, until, roster_entries, changed_meta)


def _changes_context() -> dict:
    """Per-collection caches: shallow answers, checkout roots, pyproject names, history logs."""
    return {'shallow': {}, 'checkouts': None, 'pyprojects': {}, 'history': {}}


def _changes_changed_meta(born, changed):
    """`changed: {kind, at}` from the two ledger dates, or None when neither is known."""
    born = _changes_epoch(born)
    changed = _changes_epoch(changed)
    at = changed if changed is not None else born
    if at is None:
        return None
    if changed is None:
        kind = 'new'
    elif born is not None and changed <= born + TOOL_STATS_CHANGES_NEW_DAY:
        kind = 'new'
    else:
        kind = 'improved'
    return {'kind': kind, 'at': int(at)}


def _changes_epoch(value):
    """One ledger date as an integer epoch, None when absent or malformed."""
    if value is None or value == '':
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _changes_ledger_read(target: Path) -> dict:
    """The ledger mapping `{address: {hash, born, changed}}`; absent or broken reads as `{}`."""
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    for key, row in data.items():
        if not isinstance(key, str) or not isinstance(row, dict):
            continue
        digest = row.get('hash')
        if not isinstance(digest, str) or not digest:
            continue
        out[key] = {'hash': digest, 'born': _changes_epoch(row.get('born')),
                    'changed': _changes_epoch(row.get('changed'))}
    return out


def _changes_ledger_write(target: Path, ledger: dict) -> None:
    """Write the ledger atomically at mode 0600; failure-soft (a report never breaks on state)."""
    try:
        file_write_atomic(str(target), json.dumps(ledger, ensure_ascii=False, indent=1,
                                                  sort_keys=True), mode=0o600)
    except (OSError, TypeError, ValueError):
        pass


def _changes_ledger_update(ledger: dict, resolved: dict, hashes: dict, active_keys: set,
                           first_run: bool, now: int, ctx: dict) -> bool:
    """Bring every resolved tool's ledger row up to date; True when the file must be rewritten."""
    dirty = False
    need: dict = {}
    decisions: dict = {}
    for key in resolved:
        digest = hashes.get(key)
        if not digest:
            continue
        row = ledger.get(key)
        if row is not None and row.get('hash') == digest:
            continue
        if row is None:
            moved = _changes_moved_row(ledger, key, digest, active_keys)
            if moved is not None:
                decisions[key] = {'hash': digest, 'born': moved.get('born'),
                                  'changed': moved.get('changed')}
            else:
                need[key] = 'new'
        else:
            need[key] = 'changed'
    if need:
        history = _changes_history_dates(need, resolved, ctx)
        for key, kind in need.items():
            digest = hashes[key]
            row = ledger.get(key)
            dates = history.get(key) or {}
            if kind == 'new':
                born = dates.get('born')
                changed = dates.get('changed')
                if not first_run and born is None:
                    born = now
                decisions[key] = {'hash': digest, 'born': born, 'changed': changed}
            else:
                changed = dates.get('changed')
                if changed is None:
                    changed = now
                decisions[key] = {'hash': digest, 'born': row.get('born') if row else None,
                                  'changed': changed}
    for key, row in decisions.items():
        new_row = {'hash': row['hash'], 'born': _changes_epoch(row.get('born')),
                   'changed': _changes_epoch(row.get('changed'))}
        if ledger.get(key) != new_row:
            ledger[key] = new_row
            dirty = True
    return dirty


def _changes_moved_row(ledger: dict, key: str, digest: str, active_keys: set):
    """A vanished row with the same code hash, for a tool that moved address; None when none.

    The vanished address is preferred over a still-active duplicate; among several candidates
    the oldest birth wins, so a copied address inherits the original tool's lifetime.
    """
    same = [(addr, row) for addr, row in ledger.items()
            if addr != key and row.get('hash') == digest]
    if not same:
        return None
    vanished = [(addr, row) for addr, row in same if addr not in active_keys]
    pool = vanished or same
    pool.sort(key=lambda item: (item[1].get('born') if item[1].get('born') is not None
                                else 10 ** 18, item[0]))
    return pool[0][1]


def _changes_history_dates(need: dict, resolved: dict, ctx: dict) -> dict:
    """{key: {born, changed}} from full, non-shallow git history for the tools that need it."""
    places: dict = {}
    for key in need:
        path = resolved.get(key)
        if path is None:
            continue
        place = _changes_history_place(key, path, ctx)
        if place is None:
            continue
        repo, rel, is_folder = place
        places.setdefault((str(repo), rel, bool(is_folder)), []).append(key)
    if not places:
        return {}
    by_repo: dict = {}
    for (repo, rel, is_folder), keys in places.items():
        by_repo.setdefault(repo, []).append((rel, is_folder, keys))
    out: dict = {}
    for repo, targets in by_repo.items():
        wanted = [(rel, is_folder) for rel, is_folder, _keys in targets]
        found = _changes_repo_history(Path(repo), wanted, ctx)
        for rel, is_folder, keys in targets:
            dates = found.get((rel, is_folder))
            if dates is None:
                continue
            for key in keys:
                out[key] = dates
    return out


def _changes_history_place(key: str, path: Path, ctx: dict):
    """(repo, relative path, folder?) of a full non-shallow checkout that knows this file.

    The file's own checkout answers first when it is not shallow. A plugin cache copy, a
    site-packages copy or a shallow checkout falls to the full checkouts the core knows, matched
    by the package name in `pyproject.toml` and the path inside the package.
    """
    folder = bool(str(key).endswith('_'))
    target = path if path.is_dir() or not folder else path.parent
    direct = _changes_repo_root(target.parent)
    if direct is not None and _changes_history_usable(direct, ctx):
        rel = os.path.relpath(str(target), str(direct)).replace(os.sep, '/')
        return direct, rel, folder
    actual = _changes_package_identity(path, target, key)
    for root in _changes_candidate_roots(path, ctx):
        if not root.is_dir():
            continue
        for py_dir, name in _changes_candidate_pyprojects(root, ctx):
            if actual is None or name != actual[0]:
                continue
            for cand in _changes_candidate_paths(py_dir, actual, target):
                if not cand.exists():
                    continue
                repo = _changes_repo_root(cand.parent if cand.is_file() else cand)
                if repo is None or not _changes_history_usable(repo, ctx):
                    continue
                rel = os.path.relpath(str(cand), str(repo)).replace(os.sep, '/')
                return repo, rel, folder
    return None


def _changes_history_usable(repo: Path, ctx: dict) -> bool:
    """True only when git explicitly says the repository is not shallow."""
    key = str(repo)
    if key in ctx['shallow']:
        return ctx['shallow'][key]
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    answer = git_command_ask(repo, 'rev-parse', '--is-shallow-repository').strip().lower()
    usable = answer == 'false'
    ctx['shallow'][key] = usable
    return usable


def _changes_candidate_roots(path: Path, ctx: dict) -> list:
    """Full-checkout roots the core knows: universal setting, dependents, marketplaces, projects."""
    if ctx['checkouts'] is None:
        roots = []
        seen = set()

        def add(value) -> None:
            if not value:
                return
            try:
                root = Path(str(value)).expanduser()
                key = str(root)
            except (OSError, TypeError, ValueError):
                return
            if key not in seen and root.is_dir():
                seen.add(key)
                roots.append(root)

        try:
            from clacoto.tool_.tool_loop_universal import (  # noqa: PLC0415 — optional seam
                UNIVERSAL_CHECKOUT_SETTING)
            from clacoto_tools.config_.config_setting import config_setting_get  # noqa: PLC0415
            add(config_setting_get(UNIVERSAL_CHECKOUT_SETTING, default=''))
        except Exception:  # noqa: BLE001 — missing settings never cost history already known
            pass
        try:
            from clacoto.deploy_.deploy_dependent import deploy_dependent_roots  # noqa: PLC0415
            for root in deploy_dependent_roots():
                add(root)
        except Exception:  # noqa: BLE001 — dependent discovery is best effort
            pass
        try:
            from clacoto.project.project_registry import project_registry_list  # noqa: PLC0415
            for row in project_registry_list():
                add(row.get('root') if isinstance(row, dict) else '')
        except Exception:  # noqa: BLE001 — a broken registry adds no checkout
            pass
        home = Path(os.environ.get('CLAUDE_CONFIG_DIR')
                    or (Path.home() / '.claude')).expanduser()
        try:
            marketplaces = json.loads(
                (home / 'plugins' / 'known_marketplaces.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            marketplaces = {}
        if isinstance(marketplaces, dict):
            for market, data in marketplaces.items():
                if not isinstance(data, dict):
                    continue
                source = data.get('source')
                if isinstance(source, dict) and source.get('source') == 'directory':
                    add(source.get('path'))
                add(data.get('installLocation'))
                add(home / 'plugins' / 'marketplaces' / str(market))
        ctx['checkouts'] = roots
    roots = list(ctx['checkouts'])
    parts = list(path.parts)
    if 'plugins' in parts and 'cache' in parts:
        i, j = parts.index('cache'), parts.index('plugins')
        if i > j and len(parts) > i + 2:
            market = parts[i + 1]
            clone = Path(*parts[:j + 1]) / 'marketplaces' / market
            if clone.is_dir() and clone not in roots:
                roots.append(clone)
    return roots


def _changes_candidate_pyprojects(root: Path, ctx: dict) -> list:
    """[(package root, normalized pyproject name)] inside one candidate checkout."""
    key = str(root)
    if key in ctx['pyprojects']:
        return ctx['pyprojects'][key]
    found = []
    candidates = [root / 'pyproject.toml']
    try:
        for one in sorted(root.iterdir()):
            if one.is_dir() and not one.name.startswith('.'):
                candidates.append(one / 'pyproject.toml')
                if one.name in ('src', 'tests', 'node_modules'):
                    continue
                for inner in sorted(one.iterdir()):
                    if inner.is_dir() and not inner.name.startswith('.'):
                        candidates.append(inner / 'pyproject.toml')
    except OSError:
        pass
    seen = set()
    for pyproject in candidates:
        if pyproject in seen or not pyproject.is_file():
            continue
        seen.add(pyproject)
        try:
            import tomllib  # noqa: PLC0415 — stdlib on the supported interpreters
            data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
        except (OSError, ValueError, ImportError):
            continue
        project = data.get('project') if isinstance(data, dict) else None
        name = str(project.get('name') or '') if isinstance(project, dict) else ''
        if name:
            found.append((pyproject.parent, _changes_name_key(name)))
    ctx['pyprojects'][key] = found
    return found


def _changes_name_key(name: str) -> str:
    """PEP-503-ish package key: hyphenated and underscored names are one package."""
    return str(name or '').strip().lower().replace('-', '_').replace('.', '_')


def _changes_package_identity(path: Path, target: Path, key: str):
    """(normalized package name, actual place info) for matching a candidate full checkout."""
    for base in [path.parent, *path.parent.parents]:
        pyproject = base / 'pyproject.toml'
        if pyproject.is_file():
            try:
                import tomllib  # noqa: PLC0415 — stdlib on the supported interpreters
                data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
            except (OSError, ValueError, ImportError):
                continue
            project = data.get('project') if isinstance(data, dict) else None
            name = str(project.get('name') or '') if isinstance(project, dict) else ''
            if name:
                try:
                    rel = target.relative_to(base).as_posix()
                except ValueError:
                    rel = ''
                return (_changes_name_key(name), {'kind': 'relative', 'rel': rel})
    parts = list(path.parts)
    for marker in ('site-packages', 'dist-packages'):
        if marker in parts:
            i = parts.index(marker)
            if i + 2 < len(parts):
                top = parts[i + 1]
                rest = '/'.join(parts[i + 2:])
                if target != path:
                    try:
                        rest = target.relative_to(Path(*parts[:i + 1]) / top).as_posix()
                    except ValueError:
                        pass
                return (_changes_name_key(top), {'kind': 'package', 'top': top,
                                                'rest': rest})
    pieces = str(key or '').split('.')
    if len(pieces) > 1:
        top = pieces[0]
        rest = '/'.join(pieces[1:]) + '.py'
        return (_changes_name_key(top), {'kind': 'package', 'top': top, 'rest': rest})
    return None


def _changes_candidate_paths(py_dir: Path, actual, target: Path) -> list:
    """Concrete paths in a matched candidate package root that could hold the same tool."""
    _name, info = actual
    if info.get('kind') == 'relative':
        rel = info.get('rel') or ''
        return [py_dir / rel] if rel else []
    top = info.get('top') or ''
    rest = info.get('rest') or ''
    return [py_dir / top / rest, py_dir / 'src' / top / rest]


def _changes_tool_hash(key: str, path: Path) -> str:
    """Code fingerprint: AST for a Python file, sorted .py files for a folder tool, bytes else."""
    if str(key).endswith('_'):
        folder = path if path.is_dir() else path.parent
        return _changes_folder_hash(folder)
    if path.is_dir():
        return _changes_folder_hash(path)
    raw = path.read_bytes()
    if path.suffix == '.py':
        return _changes_python_hash_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _changes_folder_hash(folder: Path) -> str:
    """Hash every non-test `.py` under a folder, sorted by relative name."""
    rows = []
    try:
        files = sorted(folder.rglob('*.py'),
                       key=lambda one: one.relative_to(folder).as_posix())
    except OSError:
        files = []
    for file in files:
        rel = file.relative_to(folder).as_posix()
        if _changes_is_test(rel):
            continue
        try:
            digest = _changes_python_hash_bytes(file.read_bytes())
        except OSError:
            digest = ''
        rows.append(f'{rel}\0{digest}')
    return hashlib.sha256('\n'.join(rows).encode('utf-8')).hexdigest()


def _changes_is_test(rel: str) -> bool:
    """Whether a relative path belongs to tests (excluded from a folder tool's code hash)."""
    parts = [one for one in str(rel).replace('\\', '/').split('/') if one]
    if any(one in ('tests', 'test') for one in parts[:-1]):
        return True
    name = parts[-1] if parts else ''
    return name.endswith('_test.py') or name.startswith('test_')


def _changes_python_hash_bytes(raw: bytes) -> str:
    """SHA-256 of the Python AST with docstrings and all source positions removed."""
    try:
        lines = raw.splitlines(keepends=True)
        encoding = tokenize.detect_encoding(iter(lines).__next__)[0]
        text = raw.decode(encoding, errors='replace')
        tree = ast.parse(text)
        _changes_strip_docstrings(tree)
        dumped = ast.dump(tree, annotate_fields=True, include_attributes=False)
        return hashlib.sha256(dumped.encode('utf-8')).hexdigest()
    except (SyntaxError, IndentationError, ValueError, UnicodeError):
        return hashlib.sha256(raw).hexdigest()


def _changes_strip_docstrings(tree) -> None:
    """Drop the leading string literal of modules, classes and functions in place."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.body and isinstance(node.body[0], ast.Expr) \
                and isinstance(node.body[0].value, ast.Constant) \
                and isinstance(node.body[0].value.value, str):
            node.body.pop(0)


def _changes_roster_file(key: str, roster_entries: list):
    """Resolve a historical/alias key through the roster's own module files."""
    if not roster_entries:
        return None
    exact = None
    matches = []
    for rkey, path, _side in roster_entries:
        if rkey == key:
            exact = path
            break
        if key.endswith('.' + rkey) or rkey.endswith('.' + key):
            matches.append((rkey, path))
    if exact is not None:
        return exact
    if not matches:
        return None
    first = key.split('.', 1)[0]
    scored = []
    for rkey, path in matches:
        score = len(rkey.split('.'))
        if first and first in str(path):
            score += 100
        scored.append((score, rkey, path))
    scored.sort(key=lambda row: (row[0], row[1]))
    if len(scored) > 1 and scored[-1][0] == scored[0][0]:
        return None
    return scored[-1][2]


def _changes_package_file(key: str, cwd: str):
    """A package tool's installed module under the project's venv site-packages."""
    parts = str(key or '').split('.')
    if len(parts) < 2 or not cwd:
        return None
    bases = []
    root = Path(cwd)
    for pattern in ('.venv/lib/python*/site-packages', 'venv/lib/python*/site-packages',
                    'lib/python*/site-packages', '.venv/lib64/python*/site-packages',
                    'site-packages'):
        try:
            bases.extend(sorted(root.glob(pattern)))
        except OSError:
            pass
    for base in bases:
        for module in (parts, parts[:-1]):
            if not module:
                continue
            candidate = base.joinpath(*module)
            if candidate.with_suffix('.py').is_file():
                return candidate.with_suffix('.py')
            if candidate.is_dir():
                return candidate
    return None


def _changes_repo_history(repo: Path, targets: list, ctx: dict) -> dict:
    """{(rel, is_folder): {born, changed}} for all targets in one repo from one git log pass."""
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    out = git_command_ask(repo, 'log', '--no-merges', '-M',
                          '--format=COMMIT%x09%H%x09%at', '--name-status')
    files = {rel for rel, is_folder in targets if not is_folder}
    folders = {rel for rel, is_folder in targets if is_folder}
    detail = _changes_repo_versions_detail(out, files, folders)
    specs = []
    seen = set()

    def add_spec(spec: str) -> None:
        if spec not in seen:
            seen.add(spec)
            specs.append(spec)

    file_rows = {}
    for rel, rows in detail['files'].items():
        file_rows[rel] = []
        for commit, at, path_at_commit in rows:
            spec = f'{commit}:{path_at_commit}'
            add_spec(spec)
            file_rows[rel].append((at, spec))
    folder_rows = {}
    for rel in sorted(detail['folders']):
        rows = []
        for commit, at in detail['folders'][rel]:
            names = git_command_ask(repo, 'ls-tree', '-r', '-z', '--name-only', commit,
                                    '--', rel)
            folder_dir = rel.rstrip('/') + '/'
            file_specs = []
            for path in sorted(one for one in names.split('\0') if one):
                if not path.startswith(folder_dir) or not path.endswith('.py'):
                    continue
                sub = path[len(folder_dir):]
                if _changes_is_test(sub):
                    continue
                spec = f'{commit}:{path}'
                add_spec(spec)
                file_specs.append((sub, spec))
            rows.append((at, file_specs))
        folder_rows[rel] = rows
    blobs = _changes_git_blobs(repo, specs)
    out_dates: dict = {}
    for rel, rows in file_rows.items():
        fps = []
        for _at, spec in rows:
            content = blobs.get(spec)
            if content is None:
                fps.append(None)
            elif Path(rel).suffix == '.py':
                fps.append(_changes_python_hash_bytes(content))
            else:
                fps.append(hashlib.sha256(content).hexdigest())
        changed = None
        for i in range(len(rows) - 1):
            if fps[i] is not None and fps[i + 1] is not None and fps[i] != fps[i + 1]:
                changed = rows[i][0]
                break
        out_dates[(rel, False)] = {'born': detail['oldest_files'].get(rel), 'changed': changed}
    for rel, rows in folder_rows.items():
        fps = []
        for _at, file_specs in rows:
            parts = []
            for sub, spec in file_specs:
                content = blobs.get(spec)
                digest = _changes_python_hash_bytes(content) if content is not None else ''
                parts.append(f'{sub}\0{digest}')
            fps.append(hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest())
        changed = None
        for i in range(len(rows) - 1):
            if fps[i] != fps[i + 1]:
                changed = rows[i][0]
                break
        out_dates[(rel, True)] = {'born': detail['oldest_folders'].get(rel), 'changed': changed}
    return out_dates


def _changes_repo_versions_detail(out: str, files: set, folders: set) -> dict:
    """Versions for files `(commit, at, path)` and folders `(commit, at)` from one log text."""
    file_versions = {rel: [] for rel in files}
    folder_versions = {rel: [] for rel in folders}
    oldest_files = {rel: None for rel in files}
    oldest_folders = {rel: None for rel in folders}
    ids_by_path = {rel: {rel} for rel in files}
    stamp = None
    commit = ''
    touched = []

    def finish() -> None:
        if stamp is None:
            return
        touched_paths = []
        for status, old, new in touched:
            touched_paths.extend([old, new])
            if status == 'R':
                moved = ids_by_path.pop(new, set())
                if moved:
                    for tid in list(moved):
                        if len(file_versions[tid]) < TOOL_STATS_CHANGES_HISTORY_VERSIONS:
                            file_versions[tid].append((commit, stamp, new))
                        oldest_files[tid] = stamp
                    ids_by_path.setdefault(old, set()).update(moved)
            elif status in ('A', 'M'):
                ids = ids_by_path.get(new)
                if ids:
                    for tid in list(ids):
                        if len(file_versions[tid]) < TOOL_STATS_CHANGES_HISTORY_VERSIONS:
                            file_versions[tid].append((commit, stamp, new))
                        oldest_files[tid] = stamp
        clean = [one for one in touched_paths if one]
        for rel in folders:
            prefix = rel.rstrip('/') + '/'
            if any(one == rel or one.startswith(prefix) for one in clean):
                if len(folder_versions[rel]) < TOOL_STATS_CHANGES_HISTORY_VERSIONS:
                    folder_versions[rel].append((commit, stamp))
                oldest_folders[rel] = stamp

    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        if len(parts) >= 3 and parts[0] == 'COMMIT':
            finish()
            touched = []
            commit = parts[1]
            try:
                stamp = int(parts[2])
            except ValueError:
                stamp = None
            continue
        if stamp is None:
            continue
        status = parts[0]
        if status[:1] == 'R' and len(parts) >= 3:
            touched.append(('R', parts[1], parts[2]))
        elif status[:1] in ('A', 'M') and len(parts) >= 2:
            touched.append((status[:1], parts[1], parts[1]))
    finish()
    return {'files': file_versions, 'folders': folder_versions,
            'oldest_files': oldest_files, 'oldest_folders': oldest_folders}


def _changes_git_blobs(repo: Path, specs: list) -> dict:
    """Read all requested `commit:path` blobs through one `git cat-file --batch` process."""
    if not specs:
        return {}
    payload = ''.join(spec + '\n' for spec in specs).encode('utf-8')
    try:
        done = subprocess.run(['git', 'cat-file', '--batch'], cwd=str(repo), input=payload,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
        raw = done.stdout
    except OSError:
        return {}
    out = {}
    pos = 0
    for spec in specs:
        newline = raw.find(b'\n', pos)
        if newline < 0:
            break
        header = raw[pos:newline].decode('utf-8', 'replace')
        pos = newline + 1
        parts = header.split()
        if len(parts) >= 3 and parts[1] in ('blob', 'tree', 'commit'):
            try:
                size = int(parts[2])
            except ValueError:
                break
            content = raw[pos:pos + size]
            pos += size
            if raw[pos:pos + 1] == b'\n':
                pos += 1
            out[spec] = content
        else:
            out[spec] = None
    return out


def _changes_fill_window(meta_map: dict, resolved: dict, since: float, until: float,
                         roster_entries: list, changed_meta: dict) -> None:
    """The old in-window fields (`added`/`commits`/`last`/`git`/`cids`) into the item meta."""
    by_repo: dict = {}
    for key in meta_map:
        found = resolved.get(key)
        if found is None:
            continue
        answer = _changes_git_file(found)
        if answer is None:
            continue
        repo, rel = answer
        by_repo.setdefault(repo, []).append((key, rel))
    for repo, pairs in by_repo.items():
        answer = _changes_repo_log(repo, since, until)
        if answer is None:
            continue
        rows, tracked, shallow = answer
        for key, rel in pairs:
            meta = meta_map[key]
            events = rows.get(rel) or []
            meta['git'] = rel in tracked or bool(events)
            meta['repo'] = _changes_package_name(resolved[key], repo)  # WHERE the file lives now
            if not shallow:
                added = sorted(ts for ts, _s, _c in events if _s[:1] == 'A')
                if added:
                    meta['added'] = added[0]
            if events:
                _fill_changes(meta, events)
    for key, file, side in roster_entries:
        if key in meta_map:
            continue
        answer = _changes_git_file(Path(str(file)))
        if answer is None:
            continue
        repo, rel = answer
        log = _changes_repo_log(repo, since, until)
        if log is None:
            continue
        rows, _tracked, shallow = log
        events = rows.get(rel) or []
        if not events:
            continue
        meta = {'origin': side, 'git': True, 'never_run': True,
                'repo': _changes_package_name(Path(str(file)), repo)}
        if not shallow:
            added = sorted(ts for ts, _s, _c in events if _s[:1] == 'A')
            if added:
                meta['added'] = added[0]
        _fill_changes(meta, events)
        if key in changed_meta:
            meta['changed'] = changed_meta[key]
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
                from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
                package = Path(config_root_project(cwd, git_root=top)['project_root'])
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
    reports repository-relative paths. The project root is resolved separately for
    project-tool lookup and the `repo` column (`_changes_package_name`).
    """
    folder = Path(folder)
    for base in [folder, *folder.parents]:
        if (base / '.git').exists():
            return base
    return None


def _changes_package_name(path: Path, repo) -> str:
    """The project root's folder name for the `repo` column, else the git repository name."""
    try:
        from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
        place = config_root_project(path, git_root=repo)
        return Path(place['project_root']).name
    except Exception:                    # noqa: BLE001 — label fallback stays safe
        return Path(repo).name


def _changes_repo_log(repo: Path, since: float, until: float):
    """({path: [(epoch, status, short-cid)]} over the window, {tracked}, shallow); None when git refuses.

    The answer is cached per (repo, HEAD, window): the hourly refresh reads git ONCE per repository.
    A shallow repository answers `shallow=True`, which suppresses `added`: its boundary commit is
    not a birth.
    """
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    head = git_command_ask(repo, 'rev-parse', 'HEAD')
    if not head:
        return None                        # not a repository (or git refused) — nothing to read
    key = (str(repo), head, int(since), int(until))
    if key in _changes_log_cache:
        return _changes_log_cache[key]
    shallow = git_command_ask(repo, 'rev-parse', '--is-shallow-repository').strip().lower() \
        == 'true'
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
    answer = (rows, tracked, shallow)
    _changes_log_cache[key] = answer
    if len(_changes_log_cache) > 16:       # the refresh touches few repos; the cache must not roam
        _changes_log_cache.clear()
        _changes_log_cache[key] = answer
    return answer
