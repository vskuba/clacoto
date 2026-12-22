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

from pathlib import Path

from clacoto_tools.config_.config_root import config_root_layer_checkout, config_root_main_root
from clacoto_tools.git_.git_command import git_command_run
from clacoto_tools.git_.git_ref import git_ref_default_branch, git_ref_rev_parse

from clacoto.deploy_.deploy_workdirs import (deploy_workdirs_guard, deploy_workdirs_retain,
                                             deploy_workdirs_scratch, deploy_workdirs_sweep)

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
    """
    branch = git_ref_default_branch(base_repo)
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
    """Create/reuse the land-owned overlay venv: `(python, mode, error)`."""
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
    if uv:
        cmd = [uv, 'pip', 'install', '--python', str(python), '-r', requirements]
    else:
        ensure = _baseland_run([str(python), '-m', 'ensurepip', '--upgrade'],
                               cwd=str(extension), timeout=_BASELAND_INSTALL_TIMEOUT, env=env)
        if ensure[0] != 0:
            return f'pip is unavailable in the land venv: {ensure[1][-300:]}'
        cmd = [str(python), '-m', 'pip', 'install', '-r', requirements]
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
