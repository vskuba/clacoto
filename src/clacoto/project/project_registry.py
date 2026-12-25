"""The machine registry of the projects Clacoto is installed in.

Search: project registry, installed projects list, register a project, cct projects, machine projects file
Documentation: project_registry

The dashboard is installed once and is common to all projects, so it must know them
without guessing by folder globs: `cct init` registers the project at its end, and the
SessionStart hook registers an installed project that is not in the registry yet. The
registry is one machine file under the cache folder of the journal's owner module
(`~/.cache/claude_recipe_show/`, the `tool_find_journal` home) — `projects.json` —
`{version, projects: {<root>: {name, registered}}}`, written atomically under a file
lock. `list()` re-runs the installed check on reading: a deleted folder is not listed,
its row stays in the file for a later return.

"Installed" is one function: `.clacoto/` in the root of a git checkout (a linked
worktree answers with its main checkout) plus the required files `cct init` creates
(`PROJECT_REGISTRY_REQUIRED_FILES`, a part of what `project_files`' scaffold lays out).
`.clacoto/core` alone (the old core), the checkouts of the layer and of its plugins,
and a home folder are not projects — none of them carries the required files.
"""
import contextlib
import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

# The files `cct init` lays out that prove the project is installed: the namespace of the project
# tools with its search and its environments. The scaffold in `project_files` creates more, but a
# project installed earlier, or one that dropped a part it does not use (logs, a release, a report),
# is installed all the same.
PROJECT_REGISTRY_REQUIRED_FILES = (
    '.clacoto/tools/clacoto_/__init__.py',
    '.clacoto/tools/clacoto_/clacoto_find.py',
    '.clacoto/tools/clacoto_/clacoto_env.py',
)

PROJECT_REGISTRY_VERSION = 1

# The registry file: `CLACOTO_PROJECTS_FILE` wins (tests, a custom cache home);
# otherwise `projects.json` in the cache folder of the journal's owner module.
PROJECT_REGISTRY_FILE_ENV = 'CLACOTO_PROJECTS_FILE'
PROJECT_REGISTRY_FILE_NAME = 'projects.json'


def project_registry_file(path=None) -> Path:
    """The registry file path: the explicit `path`, else the env, else the journal cache folder.

    Search: projects registry file path, CLACOTO_PROJECTS_FILE, registry in journal cache.
    """
    if path:
        return Path(path)
    given = os.environ.get(PROJECT_REGISTRY_FILE_ENV, '').strip()
    if given:
        return Path(os.path.expanduser(given))
    return Path.home() / '.cache' / 'claude_recipe_show' / PROJECT_REGISTRY_FILE_NAME


def project_registry_main_root(path) -> str:
    """The MAIN checkout of a folder: a linked worktree answers with its main checkout.

    Search: main checkout of a folder, worktree to main repo, git common dir root.

    Returns '' when git cannot answer (not a git checkout, git missing, folder gone).
    """
    given = str(path or '').strip()
    if not given:
        return ''
    try:
        done = subprocess.run(['git', '-C', given, 'rev-parse', '--git-common-dir'],
                              capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ''
    common = done.stdout.strip() if done.returncode == 0 else ''
    if not common:
        return ''
    candidate = Path(common)
    if not candidate.is_absolute():
        candidate = (Path(given) / candidate).resolve()
    if candidate.name != '.git':
        return ''
    return str(candidate.parent)


def project_registry_is_installed(root) -> str:
    """The main checkout of an installed project, or '' when this folder is not one.

    Search: is this an installed clacoto project, installed check, .clacoto required files.

    Installed = a git checkout (a worktree resolves to its main checkout) whose root
    holds `.clacoto/` and every file in `PROJECT_REGISTRY_REQUIRED_FILES`. A folder
    with only `.clacoto/core` (the old core), a layer or plugin checkout, and a home
    folder answer '' — the required files say what init laid out, nothing else does.
    """
    main = project_registry_main_root(root)
    if not main:
        return ''
    base = Path(main)
    if not (base / '.clacoto').is_dir():
        return ''
    if not all((base / one).is_file() for one in PROJECT_REGISTRY_REQUIRED_FILES):
        return ''
    return main


def project_registry_read(path=None) -> dict:
    """The registry file as `{version, projects, declined}`; missing or broken — empty.

    Search: read projects registry, registry file shape, version projects, declined projects.

    An old file without `declined` reads as an empty declined map; a malformed row is
    ignored in both maps so one bad entry does not hide the rest.
    """
    empty = {'version': PROJECT_REGISTRY_VERSION, 'projects': {}, 'declined': {}}
    try:
        data = json.loads(project_registry_file(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return empty
    if not isinstance(data, dict) or not isinstance(data.get('projects'), dict):
        return empty
    projects = {}
    for root, row in data['projects'].items():
        if isinstance(row, dict) and row.get('name'):
            projects[str(root)] = {'name': str(row['name']),
                                   'registered': row.get('registered', 0)}
    declined = {}
    raw_declined = data.get('declined')
    if isinstance(raw_declined, dict):
        for root, row in raw_declined.items():
            if isinstance(row, dict):
                declined[str(root)] = {'asked': row.get('asked', 0)}
    return {'version': PROJECT_REGISTRY_VERSION, 'projects': projects, 'declined': declined}


def project_registry_register(root, path=None, now=None) -> str:
    """Register an installed project: upsert its main checkout, return the root or ''.

    Search: register a project, add project to registry, cct init registers project.

    Failure-soft: a folder that is not installed (or a write that fails) answers ''
    and writes nothing. Re-registering keeps the first `registered` stamp.
    """
    main = project_registry_is_installed(root)
    if not main:
        return ''
    target = project_registry_file(path)
    try:
        with project_registry_lock(target):
            data = project_registry_read(path)
            row = data['projects'].get(main)
            data['projects'][main] = {
                'name': Path(main).name,
                'registered': row['registered'] if row and row.get('registered') else
                (float(now) if now is not None else time.time()),
            }
            data['declined'].pop(main, None)   # an init answer wins over an old no
            _project_registry_write(target, data)
    except OSError:
        return ''
    return main


def project_registry_decline(root, path=None, now=None) -> str:
    """Keep a person's no for a git checkout outside the repository; return its main root or ''.

    Search: decline clacoto project, remember no answer, never offer this repository again.

    The row lives in the machine file under the main checkout, so a linked worktree of
    the same repository is declined too. A folder outside git answers '' and writes
    nothing. The stamp is `asked`, the moment the answer was recorded.
    """
    main = project_registry_main_root(root)
    if not main:
        return ''
    target = project_registry_file(path)
    try:
        with project_registry_lock(target):
            data = project_registry_read(path)
            data['declined'][main] = {
                'asked': float(now) if now is not None else time.time(),
            }
            _project_registry_write(target, data)
    except OSError:
        return ''
    return main


def project_registry_is_declined(root, path=None) -> bool:
    """Whether the main checkout of `root` is in the declined map.

    Search: is this repository declined, declined clacoto check, no answer remembered.

    A root that is itself the declined main checkout answers from one read of the file
    without a git call; a linked worktree or a subfolder resolves its main checkout first.
    """
    given = str(root or '').strip()
    if not given:
        return False
    try:
        real = str(Path(given).resolve())
    except (OSError, RuntimeError):
        return False
    declined = project_registry_read(path)['declined']
    if real in declined:
        return True
    main = project_registry_main_root(given)
    return bool(main and main in declined)


def project_registry_offer(cwd, path=None, data=None) -> str:
    """The main checkout SessionStart should offer Clacoto for; '' when nothing is offered.

    Search: offer clacoto to a repository, ask once to connect, session start offer.

    One read of the registry is enough in the common case: a registered or declined
    root answers '' without a git call. A checkout the registry does not know is
    resolved by git; an installed or declined main checkout still answers ''.
    """
    given = str(cwd or '').strip()
    if not given:
        return ''
    try:
        real = str(Path(given).resolve())
    except (OSError, RuntimeError):
        return ''
    data = project_registry_read(path) if data is None else data
    if real in data['projects'] or real in data['declined']:
        return ''
    main = project_registry_prepare(given)
    if not main or main in data['declined']:
        return ''
    if _project_registry_offer_excluded(main):
        return ''
    return main


def project_registry_list(path=None) -> list:
    """Every registered project that is still installed: `[{name, root, registered}]`, sorted by name.

    Search: list registered projects, cct projects list, projects sorted by name.

    The installed check of step 1 is repeated on reading, so a deleted folder is not
    listed (its row stays in the file). Two roots with one name stay distinguishable:
    both get `name (parent folder)` as the display name.
    """
    rows = []
    for root, row in project_registry_read(path)['projects'].items():
        if project_registry_is_installed(root):
            rows.append({'name': str(row['name']), 'root': root,
                         'registered': row.get('registered', 0)})
    by_name: dict = {}
    for row in rows:
        by_name.setdefault(row['name'], []).append(row)
    for group in by_name.values():
        if len(group) > 1:
            for row in group:
                row['name'] = f"{row['name']} ({Path(row['root']).parent.name})"
    return sorted(rows, key=lambda row: (row['name'], row['root']))


def project_registry_prepare(root) -> str:
    """A git checkout that is not installed yet — the place `cct init` would lay files.

    Search: prepare a new clacoto project, repository without clacoto, init would create files.

    Returns the main checkout when `root` is a git checkout without Clacoto, '' when
    it is already installed or not a checkout at all. It writes nothing: running init
    creates files in somebody's repository, so a caller decides — the first session
    in such a repository, or a person typing `cct init` there, calls `cct init` and
    the registration follows at init's end.
    """
    main = project_registry_main_root(root)
    if not main or project_registry_is_installed(main):
        return ''
    return main


def project_registry_session_start(cwd, path=None, data=None) -> str:
    """Register the session's project if installed and not registered; '' when nothing was done.

    Search: session start register project, hook registers project silently, one read no git.

    Common case — the session starts in the project root and the registry already
    knows it: one read of the file, no git call. A declined root is skipped the same
    way: the person's no is final for this session. Otherwise the main checkout is
    resolved and registered when installed. Failure-soft and silent: a hook that
    cannot register does not break the session.
    """
    if not cwd:
        return ''
    try:
        real = str(Path(cwd).resolve())
        data = project_registry_read(path) if data is None else data
        if real in data['projects'] or real in data['declined']:
            return ''
        return project_registry_register(cwd, path) or ''
    except (OSError, RuntimeError):
        return ''


def project_registry_text(path=None) -> str:
    """The `cct projects` answer: `name  root` lines, sorted; '' when the registry is empty.

    Search: cct projects output, print registered projects.
    """
    return '\n'.join(f"{row['name']}  {row['root']}"
                     for row in project_registry_list(path))


@contextlib.contextmanager
def project_registry_lock(target):
    """An exclusive flock on a `<file>.lock` sidecar — the outcome store's lock pattern.

    Search: projects registry lock, flock sidecar, atomic write lock.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(target) + '.lock', os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def _project_registry_write(target: Path, data: dict) -> None:
    """One atomic write: a temp sibling, then `os.replace` (the outcome store's pattern)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f'{target.name}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + '\n',
                   encoding='utf-8')
    os.replace(tmp, target)


def _project_registry_offer_excluded(main) -> bool:
    """Whether the checkout is the layer, one of its plugins, or an old `.clacoto/core` repository.

    Search: skip offer for layer checkout, plugin checkout, old core repository.
    """
    base = Path(main)
    if (base / '.claude-plugin' / 'plugin.json').is_file():
        return True
    if (base / '.clacoto' / 'core').is_dir():
        return True
    try:
        from clacoto.project.project import PROJECT_CLACOTO_LAYER_MARKS
    except Exception:                       # noqa: BLE001 — the structural names are still known
        marks = ('clacoto_path.py', 'src/clacoto/project/project.py',
                 'project_/project_.py', 'tools/dev/project_/project_.py')
    else:
        marks = PROJECT_CLACOTO_LAYER_MARKS
    return any((base / one).exists() for one in marks)
