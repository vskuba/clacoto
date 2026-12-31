"""The base-at-master view an extension's test step runs against.

Search: extension tests against base master, land-owned base venv, base dependency profile,
test interpreter sees current base, isolate extension land from shared venv.
Documentation: deploy_integrate

An extension repository lands through the base's integration loop. Its test command was written
against the base, but the interpreter the profile names may carry an old installed snapshot of
the base (or none at all), so the suite collects stale modules or drifts with the base's kit
templates. This module gives the extension's test step a clean view of the base at its CURRENT
local default-branch commit without writing into any shared virtual environment:

* dependency detection — the extension's `.clacoto/dsh.json` may declare it with
  `depends_on_base` (or name the base checkout with `base_repo`), otherwise the dependency is
  read from `pyproject.toml` / the plugin manifest; the base itself never names an extension;
* base resolution — the declared checkout, else the main checkout of the running base layer;
* a cached source snapshot of the base commit (`git archive` into the land directory) and a
  land-owned overlay virtual environment beside it, cached by the base sha and the extension's
  lock hash: the snapshot's `src`, root and `clacoto-tools` sit first on the interpreter's path
  (through a `.pth` file), followed by the site-packages of the interpreter the extension
  already used and of the running base, so the extension's own dependencies and the base's
  current code are both visible;
* the extension's own pinned dependencies (`requirements-pinned.txt`, or `uv.lock` exported
  when no export is committed) are installed into the land venv, so a pin newer than the
  fallback interpreter's installed copy wins and the shared interpreter is never touched. The
  base's own two packages are left out: an installed pin would win over the snapshot;
* the result names the base sha and lock hash the extension was tested against for the step
  detail and the deploy journal.

Everything this module writes under the temp root is self-cleaning: the snapshot moves into
its `<base_sha>` cache place in place, run scratch is removed when a run ends whatever the
verdict, scratch of a crashed run goes at the next run's start, and base dirs of commits
beyond the newest few are dropped (`deploy_.deploy_workdirs`).
"""
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import site
import subprocess
import sys
import tarfile
import time

from pathlib import Path

from clacoto_tools.config_.config_root import (config_root_git, config_root_layer_checkout,
                                               config_root_main_root)
from clacoto_tools.git_.git_command import git_command_run, git_command_need
from clacoto_tools.git_.git_ref import (git_ref_current_branch, git_ref_default_branch,
                                        git_ref_rev_parse)
from clacoto_tools.tests_.tests_budget import (tests_budget_dist_mode, tests_budget_memory_argv,
                                               tests_budget_memory_mib, tests_budget_workers_setting)

from clacoto.deploy_.deploy_place import deploy_place, deploy_place_changed
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_workdirs import (deploy_workdirs_guard, deploy_workdirs_retain,
                                             deploy_workdirs_root, deploy_workdirs_scratch,
                                             deploy_workdirs_sweep)

# The profile keys an extension uses to declare its base dependency and optionally its checkout.
DEPLOY_BASELAND_PROFILE = '.clacoto/dsh.json'
DEPLOY_BASELAND_DEPENDS_KEY = 'depends_on_base'
DEPLOY_BASELAND_REPO_KEYS = ('base_repo', 'base_path', 'base_checkout', 'base_root', 'base')
# The interpreter token the test step fills with the land-owned environment.
DEPLOY_BASELAND_PYTHON_TOKEN = 'land_python'

# The base distribution name is this package's own name (rule 6 names no extension).
DEPLOY_BASELAND_DEPENDENCY = 'clacoto'
# The member package of the base repository, tested from the same snapshot as the base itself.
DEPLOY_BASELAND_MEMBER = 'clacoto-tools'

# Files carrying the extension's dependency declarations and its pinned lock/export.
DEPLOY_BASELAND_PYPROJECT = 'pyproject.toml'
DEPLOY_BASELAND_MANIFEST = '.claude-plugin/plugin.json'
DEPLOY_BASELAND_REQUIREMENTS = 'requirements-pinned.txt'
DEPLOY_BASELAND_LOCK = 'uv.lock'

# The false-like spellings a boolean profile value may carry.
_BASELAND_FALSE = ('', '0', 'false', 'no', 'off', 'n')
# A base command's ceiling, seconds: snapshot/venv creation is local and quick; installing a
# pinned dependency graph may clone a VCS pin or build a wheel, so it gets its own longer one.
_BASELAND_COMMAND_TIMEOUT = 180.0
_BASELAND_INSTALL_TIMEOUT = 600.0
# The first try of an install: an installer now and then stands still beside others and answers at
# once when started again; what it has already downloaded stays in the cache for the second try.
_BASELAND_INSTALL_FIRST_TRY = 240.0
# The requirement name at the start of a PEP 508 declaration.
_BASELAND_REQUIREMENT_NAME = re.compile(r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)')


def deploy_baseland_depends(root, profile=None) -> bool:
    """Whether an extension repository declares a dependency on this base.

    Search: extension depends on base, base dependency profile key, pyproject clacoto dependency,
    detect extension base dependency.

    The explicit profile key `depends_on_base` wins (a false-like value disables detection even
    when the manifest names the base). Without it, `depends_on` may name the base package or
    carry its checkout, and otherwise the dependency is read from `pyproject.toml` dependencies /
    optional dependencies / dependency groups and from the plugin manifest's `dependencies` list.
    A broken file contributes nothing; the answer is a fact, never a crash.
    """
    profile = _baseland_profile(root, profile)
    for key in (DEPLOY_BASELAND_DEPENDS_KEY, 'depends_on'):
        if key in profile:
            value = profile.get(key)
            if isinstance(value, str) and value.strip().lower() in _BASELAND_FALSE:
                if key == DEPLOY_BASELAND_DEPENDS_KEY:
                    return False
            elif isinstance(value, bool):
                if key == DEPLOY_BASELAND_DEPENDS_KEY:
                    return value
            elif _baseland_path_value(root, value):
                return True
            elif _baseland_names_base(value):
                return True
    if any(_baseland_requirement_is_base(text) for text in _baseland_pyproject_requirements(root)):
        return True
    return _baseland_manifest_depends(root)


def deploy_baseland_repo(root, profile=None):
    """The base checkout an extension declares or the running base's main checkout; None if absent.

    Search: base repository path for extension land, locate base checkout, extension base_repo,
    running base main checkout.

    An explicit path in the profile (`base_repo`, `base_path`, `base_checkout`, `base_root`,
    `base`, or a path-valued `depends_on_base`/`depends_on`) wins and is resolved against the
    extension root when relative. Otherwise the base is the main checkout behind the running
    layer's checkout (a card worktree resolves to its main checkout, where the current default
    branch lives). An installed wheel has no checkout to point at: None.
    """
    profile = _baseland_profile(root, profile)
    for key in (DEPLOY_BASELAND_REPO_KEYS + (DEPLOY_BASELAND_DEPENDS_KEY, 'depends_on')):
        if key not in profile:
            continue
        found = _baseland_path_value(root, profile.get(key))
        if found is not None:
            return found
    checkout = config_root_layer_checkout(Path(__file__))
    if checkout is not None and (checkout / 'src' / 'clacoto').is_dir():
        try:
            base = config_root_main_root(checkout)
        except (RuntimeError, OSError):
            base = checkout
        try:
            if base.resolve() != Path(root).resolve():
                return base
        except OSError:
            return base
    return None


def deploy_baseland_sha(base_repo) -> tuple:
    """The base checkout's CURRENT local default branch and its sha: `(branch, sha)`.

    Search: current base master sha, base default branch commit, extension tested base commit.

    The sha is read now from the base checkout's local default branch; a later base land moves
    it and the next extension land gets the moved tip. A broken checkout raises with git's own
    words — silently testing against an unknown snapshot is the bug this module exists to stop.

    A linked worktree sitting on another branch answers its own HEAD: a card's add-ons test
    against the card's core, not the default branch the card is about to land on. The running
    layer's worktree counts too, even when the base checkout named is the main one.
    """
    branch = git_ref_default_branch(base_repo)
    def _common_dir(checkout):
        raw = git_command_need(checkout, 'rev-parse', '--git-common-dir').strip()
        return str((Path(checkout) / raw).resolve())
    try:
        base_common = _common_dir(base_repo)
    except (RuntimeError, OSError):
        base_common = ''
    for candidate in (base_repo, config_root_layer_checkout(Path(__file__))):
        if not candidate or not base_common:
            continue
        try:
            if _common_dir(candidate) != base_common:
                continue
            head_branch = git_ref_current_branch(candidate)
        except (RuntimeError, OSError):
            continue
        if head_branch and head_branch != branch:
            return head_branch, git_ref_rev_parse(candidate, 'HEAD')
    return branch, git_ref_rev_parse(base_repo, branch)


def deploy_baseland_prepare(extension, base_repo, base_sha, land_root,
                            fallback_python='', profile=None) -> dict:
    """Prepare the cached source snapshot + land-owned overlay venv for one base sha and lock.

    Search: prepare base master overlay, land owner venv, cached base sha snapshot, extension
    test interpreter environment, install pinned dependencies into land venv.

    The snapshot lives under `land_root / <base_sha> / base` and the venv under
    `land_root / <base_sha> / <lock_hash> / venv` when the extension commits a lock/export
    (else under `land_root / <base_sha> / venv`), so a later land at the same base sha and
    lock reuses them, while a moved base master or lock gets a fresh pair. The venv carries a
    `.pth` file putting the snapshot's `src` and root before the extension's previous
    interpreter and the running base's site-packages — the extension code still wins through
    its own PYTHONPATH floors, while the base is the current master, never an old installed
    copy. The extension's pinned dependencies (`requirements-pinned.txt`, or `uv.lock`
    exported with `uv`) are installed into the land venv; a pin newer than the fallback
    interpreter wins, and the fallback is never modified. When no lock is present and no venv
    can be created the snapshot still answers in `overlay` mode on the fallback interpreter;
    the caller sets PYTHONPATH as well. A lock with no land venv fails instead of testing a
    stale interpreter.

    Returns:
        dict: `{'python', 'base_repo', 'base_sha', 'base_src', 'base_root', 'land_root',
        'venv', 'mode', 'error', 'lock_file', 'lock_sha'}` — `mode` is `venv` or `overlay`;
        `error` is '' unless the venv could not be made; `lock_sha` is '' for no lock.
    """
    extension = Path(extension)
    base_repo = Path(base_repo)
    land_root = Path(land_root)
    # The owner principle at work here: stale scratch of crashed runs goes first, the base dirs
    # of older commits go with it (the newest few stay), and a full temp volume stops the run
    # before the venv build pours onto it (`deploy_.deploy_workdirs`).
    deploy_workdirs_sweep(land_root)
    deploy_workdirs_retain(land_root)
    deploy_workdirs_guard(land_root, tool='deploy_baseland')
    lock = _baseland_lock(extension)
    base_cache = land_root / base_sha
    venv_cache = base_cache / lock['hash'] if lock['hash'] else base_cache
    snapshot = _baseland_snapshot(base_repo, base_sha, base_cache / 'base')
    bridge = _baseland_bridge_dirs(extension, base_repo, fallback_python, profile)
    python, mode, error = _baseland_venv(venv_cache, snapshot, bridge, fallback_python,
                                          extension=extension, lock=lock)
    return {'python': python, 'base_repo': str(base_repo), 'base_sha': base_sha,
            'base_src': str(snapshot / 'src'), 'base_root': str(snapshot),
            'land_root': str(venv_cache), 'venv': str(venv_cache / 'venv'), 'mode': mode,
            'error': error, 'lock_file': lock['file'], 'lock_sha': lock['hash']}


def deploy_baseland_launch(folder, selection=None, full=False, base_repo=None, base_sha=None,
                           land_root=None, fallback_python='', profile=None, env=None,
                           clean=True, kind='test', skip=(), workers=None,
                           scope='') -> dict:
    """Build the one test command of a repository: interpreter, environment and arguments.

    Search: one test launcher, run tests through the land environment, build pytest command
    from settings, clean copy of the commit.

    Every repository — the core, a plugin and a repository that does not depend on the base —
    runs in the land environment of the locked dependencies with the current base
    (`deploy_baseland_prepare`), reused when the base sha and lock hash match. The working
    copy is judged at its commit: a clean detached worktree of HEAD is used as cwd and
    first PYTHONPATH floor, while dirty files (for example a stale `*.egg-info`) are named in
    `dirty` and cannot change the verdict. A folder that is not a git checkout runs in place.
    Workers, memory and distribution come from the settings (`tests_budget`), never from the
    caller: `tests.workers`, `tests.memory_limit_mb` (repository `memory_mib` included) and
    `tests.dist`. The isolation plugin is loaded with `-p`; the selection (list of test paths)
    is appended as it stands, None/empty with full=False means the entire suite.

    Args:
        folder: repository root or worktree to judge.
        selection: test paths relative to the folder; None means the whole suite.
        full: run the whole suite even when a selection is given.
        base_repo, base_sha: the base checkout and commit; resolved from the running layer.
        land_root: cache root of snapshot/venv/clean copy; default beside the deploy dirs.
        fallback_python: interpreter whose site-packages bridge into the land venv.
        profile: the extension profile dict; read from `.clacoto/dsh.json` when omitted.
        env: base environment; `deploy_profile_env()` when omitted.
        clean: judge a clean copy of HEAD (default); False runs in the given folder.
        kind: `test` (pytest, default), `precheck`, `smoke` or `lint`.
        skip: check names `precheck` leaves out (a check with its own table column runs once).
        scope: `core` or `tools` runs one of the two suites of the base repository; empty runs
            both. A repository with one suite ignores it.

    Returns:
        dict: `{'python', 'argv', 'env', 'cwd', 'clean_dir', 'dirty', 'selection',
        'base_repo', 'base_sha', 'base_src', 'base_root', 'mode', 'venv', 'land_root',
        'lock_sha', 'memory_mib', 'workers', 'dist', 'suites'}`. `suites` holds every pytest
        run of a `test` launch as `{'name', 'argv', 'cwd', 'env', 'unit'}`: the base repository
        carries a second package with its own pytest settings, and both are its tests.
    """
    folder = Path(folder).resolve()
    place = deploy_place(folder)
    profile_dict = _baseland_profile(folder, profile)
    if not base_repo:
        found = deploy_baseland_repo(folder, profile_dict)
        base_repo = found or (config_root_main_root(folder) if config_root_git(
            folder, 'rev-parse', '--git-dir') else folder)
    base_repo = Path(base_repo).resolve()
    if not base_sha:
        _branch, base_sha = deploy_baseland_sha(base_repo)
    root = Path(land_root) if land_root else (
        deploy_workdirs_root('') / f'{folder.name}-tests-land')
    deploy_workdirs_guard(root, tool='deploy_baseland')
    clean_dir, dirty = _baseland_clean_copy(folder, root) if clean else (folder, [])
    # The clean copy is the whole git repository (so sibling plugins and root files are
    # present); the package's checks run in its subdirectory, relative to the package root.
    work_dir = (clean_dir / place['subdir']) if (clean and place['subdir']) else clean_dir
    prepared = deploy_baseland_prepare(work_dir, base_repo, base_sha, root,
                                       fallback_python=fallback_python or sys.executable,
                                       profile=profile_dict)
    env_map = dict(deploy_profile_env() if env is None else env)
    if workers is not None:
        env_map['CLACOTO_TESTS_WORKERS'] = str(int(workers))
    worker_count = int(tests_budget_workers_setting(env=env_map, cwd=str(work_dir)))
    dist = str(tests_budget_dist_mode(env=env_map))
    memory_mib = int(tests_budget_memory_mib(env=env_map, cwd=str(work_dir)))
    floors = [work_dir / 'src', work_dir, work_dir / 'hooks', work_dir / 'scripts',
              work_dir / DEPLOY_BASELAND_MEMBER]
    paths = [str(one) for one in floors if one.is_dir()]
    base_root = Path(prepared['base_root'])
    paths += [prepared['base_src'], prepared['base_root'],
              str(base_root / 'hooks'), str(base_root / 'scripts'),
              str(base_root / DEPLOY_BASELAND_MEMBER)]
    if env_map.get('PYTHONPATH'):
        paths.append(env_map['PYTHONPATH'])
    env_map['PYTHONPATH'] = os.pathsep.join(paths)
    env_map['CLACOTO_PATH_ROOT'] = prepared['base_root']
    if prepared['mode'] == 'venv':
        bin_dir = Path(prepared['python']).parent
        env_map['PATH'] = str(bin_dir) + os.pathsep + env_map.get('PATH', '')
        env_map['VIRTUAL_ENV'] = str(bin_dir.parent)
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env_map.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env_map['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    env_map.setdefault('CLACOTO_TESTS_TRIGGER', 'deploy_tests')
    if not full:
        # The marker rides in from a launching full run's env; a selected or check launch is not full.
        env_map.pop('CLACOTO_TESTS_FULL', None)
    chosen = [] if full or selection is None else [str(one) for one in selection]
    unit = ''
    suites = []
    if kind == 'precheck':
        skipped = tuple(str(one) for one in (skip or ()))
        call = f'deploy_precheck(".", skip={skipped!r})'
        argv = [prepared['python'], '-c',
                'import json; from clacoto.deploy_.deploy_precheck import deploy_precheck; '
                f'print("CLACOTO_JSON:" + json.dumps({call}))']
    elif kind == 'smoke':
        argv = [prepared['python'], '-c',
                'import json; from clacoto.deploy_.deploy_smoke import deploy_smoke; '
                'print("CLACOTO_JSON:" + json.dumps(deploy_smoke(".")))']
    elif kind == 'lint':
        argv = [prepared['python'], '-m', 'clacoto.deploy_.deploy_lint', '.']
    else:
        # The sandbox's fresh homes live under TMPDIR; a tmpfs /tmp fills with the failed
        # tests' retained trees, so the run's temp tree sits beside the land root, on disk.
        # The name is short on purpose: a socket path ends at 108 bytes and a script's first
        # line at 255, and a branch name in the path ate both budgets.
        tmpdir = root.parent / 't' / hashlib.sha256(str(root).encode()).hexdigest()[:6]
        tmpdir.mkdir(parents=True, exist_ok=True)
        env_map['TMPDIR'] = str(tmpdir)
        command = [prepared['python'], '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                   '-p', 'clacoto_tools.tests_.tests_isolation',
                   '-n', str(max(1, worker_count)), '--dist', dist]
        suites = _baseland_suites(work_dir, command, chosen, scope, env_map, root)
        argv, unit, env_map = suites[-1]['argv'], suites[-1]['unit'], suites[-1]['env']
    return {'python': prepared['python'], 'argv': argv, 'env': env_map, 'cwd': str(work_dir),
            'kind': kind,
            'clean_dir': str(clean_dir), 'dirty': dirty, 'selection': chosen,
            'base_repo': str(base_repo), 'base_sha': base_sha,
            'base_src': prepared['base_src'], 'base_root': prepared['base_root'],
            'mode': prepared['mode'], 'venv': prepared['venv'],
            'land_root': str(root), 'lock_sha': prepared.get('lock_sha', ''),
            'memory_mib': memory_mib, 'workers': max(1, worker_count), 'dist': dist,
            'unit': unit, 'suites': suites}


def _baseland_suites(clean_dir: Path, command: list, chosen: list, scope: str,
                     env: dict, root: Path) -> list:
    """The pytest runs of one repository: its member package first, then its own suite.

    The member has its own pytest settings, so its tests run in its own folder. A selection is
    divided by path; a half with nothing selected does not run, or it would run whole.
    """
    prefix = DEPLOY_BASELAND_MEMBER + '/'
    member = clean_dir / DEPLOY_BASELAND_MEMBER
    has_member = (member / 'pyproject.toml').is_file()
    inside = [one[len(prefix):] for one in chosen if has_member and one.startswith(prefix)]
    own = [one for one in chosen if not (has_member and one.startswith(prefix))]
    halves = []
    if has_member and scope != 'core' and (inside or not chosen):
        halves.append((DEPLOY_BASELAND_MEMBER, member, inside))
    if not (has_member and scope == 'tools') and (own or not chosen):
        halves.append(('', clean_dir, own))
    out = []
    for name, cwd, paths in halves:
        stamp = f'{os.getpid()}-{int(time.time_ns())}'
        unit = f'clacoto-tests-{stamp}'
        env_map = {**env, 'CLACOTO_TESTS_FAILURES_FILE': str(root / f'failures-{stamp}.txt')}
        if name:
            env_map['PYTHONPATH'] = str(cwd) + os.pathsep + env_map.get('PYTHONPATH', '')
        out.append({'name': name, 'cwd': str(cwd), 'env': env_map, 'unit': unit,
                    'argv': tests_budget_memory_argv([*command, *paths], env=env_map,
                                                     cwd=str(clean_dir), unit=unit)})
    return out


def _baseland_clean_copy(folder: Path, land_root: Path) -> tuple:
    """`(clean dir of HEAD, dirty paths)` — a cached detached worktree of HEAD, or the folder itself.

    The clean copy is the whole git repository, keyed by the commit sha under
    `land_root/clean/<sha>` and reused across runs. A package in a subdirectory still gets the
    whole repository copy and runs in that subdirectory. Dirty files are read from the git root
    and normalized to the package root; the run judges the commit, so a stale build artifact
    cannot turn four tests red. A folder without git metadata is used in place (dirty empty).
    """
    place = deploy_place(folder)
    git_root = Path(place['git_root'])
    if not config_root_git(str(folder), 'rev-parse', '--git-dir'):
        return folder, []
    rc, out, err = git_command_run(git_root, 'rev-parse', 'HEAD')
    if rc != 0:
        raise RuntimeError(f'cannot read HEAD of {folder}: {err.strip() or out.strip()}')
    sha = out.strip()
    rc, status, _err = git_command_run(git_root, 'status', '--porcelain', '--untracked-files=all')
    dirty = []
    if rc == 0:
        for line in status.splitlines():
            if len(line) > 3:
                dirty.append(line[3:].strip().strip('"'))
    dirty = deploy_place_changed(place, dirty)
    dest = Path(land_root) / 'clean' / sha
    check = git_command_run(dest, 'rev-parse', 'HEAD') if dest.is_dir() else (1, '', '')
    if check[0] == 0 and check[1].strip() == sha:
        os.utime(dest)          # in use now: the cleanup of this very run keeps the newest few by date
        return dest, dirty
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        git_command_run(git_root, 'worktree', 'remove', '--force', str(dest))
        shutil.rmtree(dest, ignore_errors=True)
    git_command_run(git_root, 'worktree', 'prune')
    rc, out, err = git_command_run(git_root, 'worktree', 'add', '--detach', str(dest), sha)
    if rc != 0:
        raise RuntimeError(f'cannot make a clean worktree of {git_root} at {sha[:12]}: '
                           f'{err.strip() or out.strip()}')
    return dest, dirty


def _baseland_profile(root, profile=None) -> dict:
    """The extension's profile object; a passed profile wins, else the file is read failure-soft."""
    if isinstance(profile, dict):
        return profile
    try:
        raw = json.loads((Path(root) / DEPLOY_BASELAND_PROFILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _baseland_path_value(root, value):
    """A checkout path from a profile value (string or object); None when it names no path."""
    if isinstance(value, dict):
        for key in ('repo', 'path', 'root', 'checkout', 'base_repo', 'base_path'):
            if key in value:
                found = _baseland_path_value(root, value.get(key))
                if found is not None:
                    return found
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.lower() in _BASELAND_FALSE:
        return None
    if text.startswith('{'):
        return None
    expanded = os.path.expandvars(os.path.expanduser(text))
    path = Path(expanded)
    if not path.is_absolute():
        path = Path(root) / path
    # A bare package name (no separator and no existing directory) is not a path.
    if '/' not in text and os.sep not in text and not path.exists():
        return None
    return path.resolve()


def _baseland_names_base(value) -> bool:
    """Whether a profile dependency value names the base distribution (string/list/object)."""
    if isinstance(value, str):
        return _baseland_requirement_is_base(value)
    if isinstance(value, (list, tuple)):
        return any(_baseland_names_base(one) for one in value)
    if isinstance(value, dict):
        if 'name' in value and _baseland_names_base(value.get('name')):
            return True
        return any(_baseland_names_base(one) for one in value.values())
    return False


def _baseland_requirement_is_base(text) -> bool:
    """Whether one requirement string names the base distribution (`clacoto`, extras/marker ok)."""
    if not isinstance(text, str):
        return False
    name = _baseland_requirement_name(text.split('@', 1)[0])
    return name == DEPLOY_BASELAND_DEPENDENCY


def _baseland_requirement_name(text) -> str:
    """The normalized distribution name at the start of a requirement declaration."""
    match = _BASELAND_REQUIREMENT_NAME.match(str(text or ''))
    if not match:
        return ''
    return re.sub(r'[-_.]+', '-', match.group(1)).lower()


def _baseland_pyproject_requirements(root) -> list:
    """Every requirement string a pyproject declares: project deps, optional deps, dep groups."""
    path = Path(root) / DEPLOY_BASELAND_PYPROJECT
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return []
    try:
        import tomllib
        data = tomllib.loads(text)
    except ImportError:                                  # pragma: no cover — Python 3.10 fallback
        data = None
    except ValueError:
        return []
    out = []
    if isinstance(data, dict):
        project = data.get('project') or {}
        out.extend(_baseland_strings(project.get('dependencies')))
        optional = project.get('optional-dependencies') or {}
        if isinstance(optional, dict):
            for value in optional.values():
                out.extend(_baseland_strings(value))
        groups = data.get('dependency-groups') or {}
        if isinstance(groups, dict):
            for value in groups.values():
                out.extend(_baseland_strings(value))
        return out
    # No tomllib: read quoted requirement lines near dependency declarations, conservatively.
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('"') and stripped.endswith(('",', '"')):
            out.append(stripped.strip('",'))
    return out


def _baseland_strings(value) -> list:
    """The strings of a manifest/list value; nested include-groups dicts contribute their names."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        out = []
        for one in value:
            if isinstance(one, str):
                out.append(one)
            elif isinstance(one, dict):
                out.extend(_baseland_strings(one.get('include-group')))
        return out
    return []


def _baseland_manifest_depends(root) -> bool:
    """Whether the plugin manifest lists a dependency on the base distribution."""
    try:
        data = json.loads((Path(root) / DEPLOY_BASELAND_MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    deps = data.get('dependencies') if isinstance(data, dict) else None
    if isinstance(deps, dict):
        deps = list(deps)
    if not isinstance(deps, (list, tuple)):
        return False
    for dep in deps:
        name = dep if isinstance(dep, str) else (
            dep.get('name') if isinstance(dep, dict) else None)
        if isinstance(name, str):
            head = name.split('@', 1)[0].split('[', 1)[0]
            if _baseland_requirement_name(head) == DEPLOY_BASELAND_DEPENDENCY:
                return True
    return False


def _baseland_bridge_dirs(extension, base_repo, fallback_python, profile=None) -> list:
    """Site-packages dirs of the interpreters the extension already used + the running base."""
    profile = _baseland_profile(extension, profile)
    candidates = [fallback_python, sys.executable,
                  str(Path(base_repo) / '.venv' / 'bin' / 'python'),
                  str(Path(extension) / '.venv' / 'bin' / 'python')]
    main = _baseland_main_checkout(extension)
    if main is not None:
        candidates.append(str(main / '.venv' / 'bin' / 'python'))
    candidates.extend(_baseland_command_pythons(extension, profile.get('test')))
    named = profile.get('dependent_python')
    if isinstance(named, str) and named.strip() and ('/' in named or os.sep in named):
        candidates.append(os.path.expandvars(os.path.expanduser(named.strip())))
    out, seen = [], set()
    for one in candidates:
        for directory in _baseland_site_dirs(one):
            if directory not in seen and Path(directory).is_dir():
                seen.add(directory)
                out.append(directory)
    for directory in _baseland_current_site_dirs():
        if directory not in seen and Path(directory).is_dir():
            seen.add(directory)
            out.append(directory)
    return out


def _baseland_current_site_dirs() -> list:
    """Site-packages of the running interpreter; failure-soft."""
    try:
        return [str(one) for one in site.getsitepackages()]
    except (AttributeError, OSError):
        return []


def _baseland_site_dirs(python) -> list:
    """Site-packages belonging to an interpreter path's venv/install root (symlinks kept)."""
    if not python:
        return []
    path = Path(os.path.expandvars(os.path.expanduser(str(python))))
    if not path.is_file():
        return []
    root = path.absolute().parent.parent
    out = [str(one) for one in sorted(root.glob('lib/python*/site-packages'))]
    out.extend(str(one) for one in sorted(root.glob('Lib/site-packages')))
    return out


def _baseland_command_pythons(extension, command) -> list:
    """Absolute/relative python executables named by a profile command, without running it."""
    if isinstance(command, list):
        tokens = [str(one) for one in command]
    elif isinstance(command, str):
        try:
            tokens = shlex.split(command)
        except ValueError:
            tokens = command.split()
    else:
        return []
    out = []
    for token in tokens:
        if not token or token.startswith('-') or '=' in token:
            continue
        name = Path(token).name
        if not name.startswith('python'):
            continue
        path = Path(os.path.expandvars(os.path.expanduser(token)))
        if not path.is_absolute():
            path = Path(extension) / path
        if path.is_file():
            out.append(str(path))
    return out


def _baseland_main_checkout(root):
    """The main checkout behind a linked worktree; None for a main copy or plain directory."""
    pointer = Path(root) / '.git'
    try:
        text = pointer.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not text.startswith('gitdir:'):
        return None
    gitdir = Path(text[len('gitdir:'):].strip())
    if not gitdir.is_absolute():
        gitdir = Path(root) / gitdir
    for part in (gitdir, *gitdir.parents):
        if part.name == '.git' and part.parent != Path(root):
            return part.parent
    return None


def _baseland_snapshot(base_repo, base_sha, dest) -> Path:
    """Extract the base commit's tracked tree into a cached directory, atomically, once per sha."""
    dest = Path(dest)
    marker = dest / '.baseland-sha'
    if (dest / 'src').is_dir() and marker.is_file():
        try:
            if marker.read_text(encoding='utf-8').strip() == base_sha:
                return dest
        except OSError:
            pass
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = git_command_run(base_repo, 'archive', '--format=tar', base_sha, text=False)
    if rc != 0:
        detail = (err or out or b'').decode('utf-8', 'replace').strip()
        raise RuntimeError(f'cannot snapshot base {base_sha[:12]}: {detail[:300]}')
    try:
        with deploy_workdirs_scratch(parent, 'base-', tool='deploy_baseland') as tmp:
            with tarfile.open(fileobj=io.BytesIO(out), mode='r:') as tar:
                try:
                    tar.extractall(tmp, filter='data')
                except TypeError:                            # Python without extraction filters
                    tar.extractall(tmp)
            (tmp / '.baseland-sha').write_text(base_sha + '\n', encoding='utf-8')
            if dest.exists():
                shutil.rmtree(dest)
            os.replace(tmp, dest)
    except Exception as bad:
        if isinstance(bad, (RuntimeError, OSError)):
            raise
        raise RuntimeError(f'cannot snapshot base {base_sha[:12]}: {bad}') from bad
    return dest


def _baseland_lock(extension) -> dict:
    """The extension's committed lock/export: `{'hash', 'file', 'source'}` (empty when absent)."""
    root = Path(extension)
    pins = root / DEPLOY_BASELAND_REQUIREMENTS
    lockfile = root / DEPLOY_BASELAND_LOCK
    present = [(name, path) for name, path in ((DEPLOY_BASELAND_REQUIREMENTS, pins),
                                               (DEPLOY_BASELAND_LOCK, lockfile))
               if path.is_file()]
    if not present:
        return {'hash': '', 'file': '', 'source': ''}
    digest = hashlib.sha256()
    for name, path in present:
        try:
            data = path.read_bytes()
        except OSError as bad:
            raise RuntimeError(f'cannot read {path}: {bad}') from bad
        digest.update(name.encode('utf-8'))
        digest.update(b'\0')
        digest.update(data)
        digest.update(b'\0')
    source = 'requirements' if pins.is_file() else 'uv.lock'
    chosen = pins if pins.is_file() else lockfile
    return {'hash': digest.hexdigest(), 'file': str(chosen), 'source': source}


def _baseland_venv(cache, snapshot, bridge, fallback_python, extension=None, lock=None) -> tuple:
    """Create/reuse the land-owned overlay venv: `(python, mode, error)`.

    One exclusive file lock per cache: parallel workers building the same base sha wait
    for the first build instead of seeing a half-installed venv.
    """
    cache = Path(cache)
    try:
        import fcntl  # noqa: PLC0415
    except ImportError:  # pragma: no cover — no fcntl on this platform: no lock
        return _baseland_venv_inner(cache, snapshot, bridge, fallback_python, extension, lock)
    cache.mkdir(parents=True, exist_ok=True)
    with open(cache / '.venv.lock', 'w', encoding='utf-8') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return _baseland_venv_inner(cache, snapshot, bridge, fallback_python, extension, lock)


def _baseland_venv_inner(cache, snapshot, bridge, fallback_python, extension=None, lock=None) -> tuple:
    """Create/reuse the land-owned overlay venv under the caller's lock: `(python, mode, error)`."""
    cache = Path(cache)
    venv = cache / 'venv'
    python = venv / 'bin' / 'python'
    lock = lock or {'hash': '', 'file': '', 'source': ''}
    error = ''
    if not python.is_file():
        if venv.exists():
            shutil.rmtree(venv, ignore_errors=True)
        error = _baseland_venv_create(venv, fallback_python)
        if not python.is_file() and not error:
            error = 'the venv exists without bin/python'
    if not python.is_file():
        if lock['hash']:
            raise RuntimeError(f'the land venv for pinned deps could not be created: '
                               f'{error or "no bin/python"}')
        fallback = fallback_python or sys.executable
        return str(fallback), 'overlay', error or 'no land venv could be created'
    site_dir = _baseland_venv_site_dir(venv, python)
    if not site_dir:
        if lock['hash']:
            raise RuntimeError('the land venv for pinned deps has no site-packages')
        return str(fallback_python or sys.executable), 'overlay', 'the land venv has no site-packages'
    own = [str(Path(snapshot) / 'src'), str(snapshot)]
    member = Path(snapshot) / DEPLOY_BASELAND_MEMBER
    if member.is_dir():
        own.append(str(member))
    try:
        import importlib  # noqa: PLC0415
        _src = str(Path(importlib.import_module('clacoto_tools.path').__file__)
                   .resolve().parents[1])
        if Path(_src).is_dir() and _src not in own:
            own.append(_src)
    except Exception:  # noqa: BLE001 — no clacoto_tools here: the snapshot carries it
        pass
    lines = list(own)
    lines.extend(one for one in bridge if str(one) not in lines)
    existing = [one for one in lines if one in own or Path(one).is_dir()]
    pth = Path(site_dir) / 'clacoto_land_base.pth'
    text = '\n'.join(dict.fromkeys(existing)) + '\n'
    try:
        if not pth.is_file() or pth.read_text(encoding='utf-8') != text:
            pth.write_text(text, encoding='utf-8')
    except OSError as bad:
        if lock['hash']:
            raise RuntimeError(f'cannot write {pth.name}: {bad}') from bad
        return str(fallback_python or sys.executable), 'overlay', f'cannot write {pth.name}: {bad}'
    if lock['hash']:
        failed = _baseland_install_pins(extension, lock, cache, venv, python,
                                        with_member=member.is_dir())
        if failed:
            shutil.rmtree(venv, ignore_errors=True)
            raise RuntimeError(f'cannot install pinned dependencies from {lock["file"]} '
                               f'({lock["hash"][:12]}): {failed}')
    return str(python), 'venv', ''


def _baseland_install_pins(extension, lock, cache, venv, python, with_member=False) -> str:
    """Install the extension's locked requirements into the land venv; '' on success/cached."""
    marker = Path(venv) / '.baseland-lock'
    if marker.is_file():
        try:
            if marker.read_text(encoding='utf-8').strip() == lock['hash']:
                return ''
        except OSError:
            pass
    try:
        requirements = _baseland_requirements_file(extension, lock, cache, with_member=with_member)
    except RuntimeError as bad:
        return str(bad)
    if not requirements:
        return 'no requirements file could be prepared'
    uv = _baseland_which('uv')
    env = dict(os.environ)
    # One uv cache per land root, not three 792 MB ones under the real HOME.
    env['UV_CACHE_DIR'] = str(Path(cache) / 'uv-cache')
    if uv:
        cmd = [uv, 'pip', 'install', '--python', str(python), '-r', requirements]
    else:
        ensure = _baseland_run([str(python), '-m', 'ensurepip', '--upgrade'],
                               cwd=str(extension), timeout=_BASELAND_INSTALL_TIMEOUT, env=env)
        if ensure[0] != 0:
            return f'pip is unavailable in the land venv: {ensure[1][-300:]}'
        cmd = [str(python), '-m', 'pip', 'install', '-r', requirements]
    done = _baseland_run(cmd, cwd=str(extension), timeout=_BASELAND_INSTALL_FIRST_TRY, env=env)
    if done[0] is None:                       # it stood still; a refusal is an answer, not tried again
        done = _baseland_run(cmd, cwd=str(extension), timeout=_BASELAND_INSTALL_TIMEOUT, env=env)
    if done[0] != 0:
        return done[1][-400:] or f'command exited {done[0]}'
    try:
        marker.write_text(lock['hash'] + '\n', encoding='utf-8')
    except OSError as bad:
        return f'cannot write {marker.name}: {bad}'
    return ''


def _baseland_requirements_file(extension, lock, cache, with_member=False) -> str:
    """A requirements file without the packages the snapshot carries, ready for the land venv.

    `with_member` — the snapshot carries `clacoto-tools` too, so its pin is left out as well.
    """
    carried = {DEPLOY_BASELAND_DEPENDENCY} | ({DEPLOY_BASELAND_MEMBER} if with_member else set())
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    source = lock.get('source')
    if source == 'requirements':
        try:
            text = Path(lock['file']).read_text(encoding='utf-8')
        except OSError as bad:
            raise RuntimeError(f'cannot read {lock["file"]}: {bad}') from bad
    elif source == 'uv.lock':
        export = cache / 'requirements-uv-lock.txt'
        uv = _baseland_which('uv')
        if not uv:
            raise RuntimeError('uv is required to export uv.lock for the land venv')
        base_cmd = [uv, 'export', '--frozen', '--no-emit-project', '--no-hashes',
                    '--format', 'requirements-txt', '--output-file', str(export)]
        done = _baseland_run([*base_cmd, '--no-emit-package', DEPLOY_BASELAND_DEPENDENCY],
                             cwd=str(extension), timeout=_BASELAND_INSTALL_TIMEOUT,
                             env=dict(os.environ))
        if done[0] != 0:
            done = _baseland_run(base_cmd, cwd=str(extension),
                                 timeout=_BASELAND_INSTALL_TIMEOUT, env=dict(os.environ))
        if done[0] != 0:
            raise RuntimeError(f'uv export failed: {done[1][-300:]}')
        try:
            text = export.read_text(encoding='utf-8')
        except OSError as bad:
            raise RuntimeError(f'cannot read exported requirements {export}: {bad}') from bad
    else:
        return ''
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith('#'):
            name = _baseland_requirement_name(stripped.split('@', 1)[0])
            if name in carried:
                continue
        lines.append(line)
    out = cache / 'requirements-land.txt'
    try:
        out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except OSError as bad:
        raise RuntimeError(f'cannot write {out}: {bad}') from bad
    return str(out)


def _baseland_run(cmd, cwd='', timeout=_BASELAND_COMMAND_TIMEOUT, env=None) -> tuple:
    """Run one land-owned command: `(returncode or None, combined output)`."""
    try:
        done = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
                              check=False, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as bad:
        part = ''.join(one for one in (bad.stdout, bad.stderr) if isinstance(one, str))
        return None, part + f'\ntimed out after {timeout:g} s'
    except OSError as bad:
        return 127, f'could not run: {bad}'
    return done.returncode, (done.stdout or '') + (done.stderr or '')


def _baseland_venv_create(venv, fallback_python) -> str:
    """Create an empty venv with uv when available, else the interpreter's own venv module."""
    venv = Path(venv)
    base_python = fallback_python if fallback_python else sys.executable
    uv = _baseland_which('uv')
    commands = []
    if uv:
        commands.append([uv, 'venv', '--python', base_python, str(venv)])
    commands.append([base_python, '-m', 'venv', '--without-pip', str(venv)])
    errors = []
    for cmd in commands:
        if venv.exists():
            shutil.rmtree(venv, ignore_errors=True)
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, check=False,
                                  timeout=_BASELAND_COMMAND_TIMEOUT, cwd='/')
        except (OSError, subprocess.SubprocessError) as bad:
            errors.append(f'{" ".join(cmd)}: {bad}')
            continue
        if done.returncode == 0 and (venv / 'bin' / 'python').is_file():
            return ''
        tail = (done.stderr or done.stdout or '').strip().splitlines()
        errors.append(f'{" ".join(cmd)}: {tail[-1] if tail else done.returncode}')
    return '; '.join(errors)[:400]


def _baseland_which(name) -> str:
    """Find an executable on PATH or in the user's local bin; '' when absent."""
    found = shutil.which(name) or ''
    if found:
        return found
    homes = [Path.home()]
    try:
        import pwd  # noqa: PLC0415 — Unix account home differs when HOME is redirected
        homes.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except (ImportError, KeyError, OSError):
        pass
    for home in dict.fromkeys(homes):
        candidate = home / '.local' / 'bin' / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return ''


def _baseland_venv_site_dir(venv, python) -> str:
    """The site-packages directory of a venv; '' when it cannot be found."""
    try:
        done = subprocess.run(
            [str(python), '-c',
             'import sysconfig; print(sysconfig.get_paths().get("purelib", ""))'],
            capture_output=True, text=True, check=False, timeout=30, cwd='/')
        if done.returncode == 0 and done.stdout.strip():
            path = Path(done.stdout.strip())
            if path.is_dir():
                return str(path)
    except (OSError, subprocess.SubprocessError):
        pass
    for one in sorted(Path(venv).glob('lib/python*/site-packages')):
        if one.is_dir():
            return str(one)
    for one in sorted(Path(venv).glob('Lib/site-packages')):
        if one.is_dir():
            return str(one)
    return ''
