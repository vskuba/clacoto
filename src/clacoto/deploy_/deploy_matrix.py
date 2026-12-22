"""Dependency compatibility matrix: a repo suite at a dependency range's floor and newest.

Search: dependency matrix, test floor and newest dependency, downstream suite against candidate
build, deploy matrix outside land, matrix_deps profile key, downstream profile key.
Documentation: deploy_matrix

A repository that depends on a separately released package declares its range in `pyproject.toml`
(`dep>=X.Y,<X+1`). Its land test step can run the same suite twice in clean land-owned
environments: once with the dependency at the declared range's FLOOR and once with the NEWEST
version the range allows, read from the dependency source's git tags. The reverse direction is a
tools-side land: profile key `downstream` names a downstream checkout and command, and the
downstream suite runs in a clean venv against the candidate build. Both halves share the cached
land-venv mechanism, keyed by the tested tree's base sha, its lock hash and the dependency
version. No distribution is named in this module; everything comes from the profile and the
repository's own `pyproject.toml`.

The profile keys (`.clacoto/dsh.json`):

* `matrix_deps`: `["<dist>", ...]`;
* `matrix_source`: `{"<dist>": "<local checkout path or env reference or git URL>"}` (optional
  per dependency; when absent a `CLACOTO_MATRIX_SOURCE_<NORMALIZED_DIST>` environment variable or
  a direct `@ git+...` requirement URL is used);
* `downstream`: `[{"repo": "<path or env reference>", "suite": "<command or argv list>"}]`
  (`suite` defaults to the downstream checkout's own `.clacoto/dsh.json` `test` command).

The same matrix is available outside land:

    cct deploy_.deploy_matrix <repo> [--full|--fast]

The matrix environments are caches, not litter: they live under the land root's `matrix`
road, keep only the newest keys per sha, lock, dist and version, and a run's scratch is
gone when the run ends whatever the verdict (`deploy_.deploy_workdirs`).
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from clacoto.deploy_.deploy_baseland import (_baseland_bridge_dirs, _baseland_lock,
                                              _baseland_pyproject_requirements,
                                              _baseland_requirement_name, _baseland_run,
                                              _baseland_venv_create, _baseland_venv_site_dir)
from clacoto.deploy_.deploy_profile import deploy_profile_command, deploy_profile_env
from clacoto.deploy_.deploy_workdirs import (deploy_workdirs_format, deploy_workdirs_gc,
                                             deploy_workdirs_guard, deploy_workdirs_retain,
                                             deploy_workdirs_root, deploy_workdirs_scratch,
                                             deploy_workdirs_start, deploy_workdirs_sweep)
from clacoto.project.project_setup import project_setup_python

# The profile this module reads: the same per-repo check profile deploy_integrate reads.
DEPLOY_MATRIX_PROFILE = '.clacoto/dsh.json'
DEPLOY_MATRIX_DEPS_KEY = 'matrix_deps'
DEPLOY_MATRIX_SOURCE_KEY = 'matrix_source'
DEPLOY_MATRIX_DOWNSTREAM_KEY = 'downstream'
DEPLOY_MATRIX_PYPROJECT = 'pyproject.toml'
DEPLOY_MATRIX_TEST_KEY = 'test'

# The interpreter token a matrix command gets per end (the venv python), beside `{python}`.
DEPLOY_MATRIX_PYTHON_TOKEN = 'land_python'
# How many characters of the scratch path identify one source in the cache.
DEPLOY_MATRIX_HASH_CHARS = 12
# One matrix suite's ceiling, seconds; a hung suite must not hold the land forever.
DEPLOY_MATRIX_TIMEOUT = 3600.0
# A version tag: optional v, numeric release segments (the contract's X.Y.Z shape).
_MATRIX_VERSION = re.compile(r'^[vV]?(\d+(?:\.\d+)*)$')
# The package a monorepo release tag names: `clacoto-v1.2.3`, `clacoto-tools-v1.0.1`.
_MATRIX_TAG_PACKAGE = re.compile(r'^(clacoto-tools|clacoto)-(?=[vV]?\d)')
_MATRIX_REQUIREMENT = re.compile(r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)')
_MATRIX_SPECIFIER = re.compile(r'(~=|==|!=|<=|>=|<|>)\s*([A-Za-z0-9][A-Za-z0-9._+-]*)')
_MATRIX_SAFE = re.compile(r'[^A-Za-z0-9._-]+')


def deploy_matrix_profile(root, profile=None) -> dict:
    """The repo profile object; a passed profile wins, a missing or broken file — an empty dict.

    Search: read deploy matrix profile, dsh.json matrix keys, matrix profile object.
    """
    if isinstance(profile, dict):
        return profile
    try:
        raw = json.loads((Path(root) / DEPLOY_MATRIX_PROFILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def deploy_matrix_deps(root, profile=None) -> list:
    """The dependency names the profile lists under `matrix_deps`, in order, deduplicated.

    Search: matrix_deps profile key, dependencies to test at floor and newest, matrix dependency
    list.

    A non-list value or a non-string entry is ignored; the list is data, never a crash.
    """
    value = deploy_matrix_profile(root, profile).get(DEPLOY_MATRIX_DEPS_KEY)
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for one in value:
        name = str(one).strip() if isinstance(one, str) else ''
        if name and name not in out:
            out.append(name)
    return out


def deploy_matrix_downstream(root, profile=None) -> list:
    """The downstream specs the profile declares, with `repo` resolved and `suite` filled.

    Search: downstream profile key, downstream suite list, reverse compatibility direction.

    Each entry is a dict with a path or an env reference under `repo` and a command (string or
    argv list) under `suite`; an omitted `suite` falls back to the downstream checkout's own
    profile `test` command. A missing/unresolvable repo or a missing command raises a clear
    RuntimeError — silently skipping would report a green matrix that never ran.
    """
    value = deploy_matrix_profile(root, profile).get(DEPLOY_MATRIX_DOWNSTREAM_KEY)
    if value in (None, '', False):
        return []
    if not isinstance(value, (list, tuple)):
        raise RuntimeError(f'{DEPLOY_MATRIX_DOWNSTREAM_KEY} must be a list of '
                           f'{{repo, suite}} objects')
    out = []
    for one in value:
        if isinstance(one, str):
            spec = {'repo': one}
        elif isinstance(one, dict):
            spec = dict(one)
        else:
            raise RuntimeError(f'{DEPLOY_MATRIX_DOWNSTREAM_KEY} entry must be an object or path')
        repo = deploy_matrix_path(root, spec.get('repo'))
        if repo is None:
            raise RuntimeError(f'{DEPLOY_MATRIX_DOWNSTREAM_KEY} entry names no resolvable repo: '
                               f'{spec.get("repo")!r}')
        suite = spec.get('suite')
        if not suite:
            suite = deploy_matrix_profile(repo).get(DEPLOY_MATRIX_TEST_KEY) or ''
        if not suite:
            raise RuntimeError(f'{DEPLOY_MATRIX_DOWNSTREAM_KEY} entry {repo.name} declares no '
                               f'suite command')
        out.append({'repo': repo, 'suite': suite, 'raw': spec.get('repo')})
    return out


def deploy_matrix_path(root, value):
    """Resolve a profile path or environment reference to an existing absolute Path, else None.

    Search: resolve downstream repo path, profile env path, source path from environment, path
    from env var name.

    Accepted spellings: a plain path (relative to `root`), `$VAR`/`${VAR}`, `env:VAR`, an object
    with `env`/`path`/`repo`, or the bare NAME of a set environment variable. A path that does
    not exist is None.
    """
    raw = value
    if isinstance(raw, dict):
        for key in ('path', 'repo', 'root', 'checkout', 'env'):
            if key in raw:
                raw = raw[key]
                break
        else:
            return None
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.startswith('env:'):
        text = os.environ.get(text[4:].strip(), '')
    elif text in os.environ and not Path(os.path.expanduser(text)).is_absolute() \
            and '/' not in text and os.sep not in text:
        text = os.environ[text]
    expanded = os.path.expandvars(os.path.expanduser(str(text).strip()))
    if not expanded:
        return None
    path = Path(expanded)
    if not path.is_absolute():
        path = Path(root) / path
    return path.resolve() if path.exists() else None


def deploy_matrix_ends(root, profile=None, cache='') -> list:
    """Resolve each declared dependency's declared range, floor version and newest allowed version.

    Search: declared dependency range, floor and newest version from git tags, pyproject range
    read, matrix version resolution.

    The range is read from the repo's `pyproject.toml`; the floor is its lower bound, matched to
    the source tag of the same version; the newest is the highest source tag satisfying every
    declared specifier (so tags outside the upper bound are ignored). Returns per dependency:
    `{'name', 'source', 'range', 'floor', 'floor_tag', 'newest', 'newest_tag'}`. A missing
    range, an unresolvable source, a source without tags or a source missing the floor tag
    raises RuntimeError with the dependency named.
    """
    profile = deploy_matrix_profile(root, profile)
    names = deploy_matrix_deps(root, profile)
    cache_root = Path(cache) if cache else None
    out = []
    for name in names:
        declared = _matrix_declared_range(root, name)
        source = deploy_matrix_source(root, name, profile)
        tags = _matrix_source_tags(source, cache_root, dep=name)
        versioned = [(one, _matrix_version_key(one)) for one in tags]
        versioned = [(tag, key, _matrix_clean_version(tag)) for tag, key in versioned if key]
        if not versioned:
            raise RuntimeError(f'matrix source {source} for {name} has no version tags')
        floor_key = _matrix_version_key(declared['floor'])
        floor_match = next(((tag, ver) for tag, key, ver in versioned if key == floor_key), None)
        if floor_match is None:
            raise RuntimeError(f'matrix source {source} for {name} has no tag at the floor '
                               f'{declared["floor"]}')
        allowed = [(tag, key, ver) for tag, key, ver in versioned
                   if _matrix_specifies(key, declared['specifiers'])]
        if not allowed:
            raise RuntimeError(f'matrix source {source} for {name} has no version in the '
                               f'declared range {declared["text"]}')
        newest_tag, _newest_key, newest_ver = max(allowed, key=lambda one: one[1])
        out.append({'name': name, 'source': source, 'range': declared['text'],
                    'floor': floor_match[1], 'floor_tag': floor_match[0],
                    'newest': newest_ver, 'newest_tag': newest_tag})
    return out


def deploy_matrix_source(root, name, profile=None) -> str:
    """Resolve one dependency's source: profile path/env/git URL, env fallback, or requirement URL.

    Search: resolve matrix source, dependency git source, local checkout for matrix dep, matrix
    source from environment.
    """
    profile = deploy_matrix_profile(root, profile)
    mapping = profile.get(DEPLOY_MATRIX_SOURCE_KEY)
    value = None
    if isinstance(mapping, dict):
        value = mapping.get(name)
    elif isinstance(mapping, str) and len(deploy_matrix_deps(root, profile)) == 1:
        value = mapping
    if value in (None, ''):
        env_name = 'CLACOTO_MATRIX_SOURCE_' + _matrix_norm(name).upper().replace('-', '_')
        value = os.environ.get(env_name)
    if value in (None, ''):
        value = _matrix_requirement_url(root, name)
    if value in (None, ''):
        raise RuntimeError(f'matrix dependency {name} has no source: set '
                           f'{DEPLOY_MATRIX_SOURCE_KEY}.{name} or its environment variable')
    raw = value
    if isinstance(raw, dict):
        for key in ('url', 'git', 'path', 'repo', 'env'):
            if key in raw:
                raw = raw[key]
                break
        else:
            raise RuntimeError(f'matrix source for {name} names no path, env or URL')
    if not isinstance(raw, str) or not raw.strip():
        raise RuntimeError(f'matrix source for {name} is empty')
    text = raw.strip()
    if text.startswith('env:'):
        text = os.environ.get(text[4:].strip(), '')
    elif text in os.environ and not Path(os.path.expanduser(text)).is_absolute() \
            and '/' not in text and os.sep not in text:
        text = os.environ[text]
    text = text.strip()
    if not text:
        raise RuntimeError(f'matrix source for {name} resolved to an empty value')
    if text.startswith('git+'):
        text = text[4:]
    expanded = os.path.expandvars(os.path.expanduser(text))
    if _matrix_is_url(expanded):
        return expanded
    path = Path(expanded)
    if not path.is_absolute():
        path = Path(root) / path
    if not path.exists():
        raise RuntimeError(f'matrix source for {name} does not exist: {path}')
    return str(path.resolve())


def deploy_matrix_deps_run(root, profile, command, fill=None, env=None, base_sha='',
                           land_root='', fallback_python='', timeout=DEPLOY_MATRIX_TIMEOUT) -> dict:
    """Run the repo suite in both floor and newest clean venvs for every declared matrix dep.

    Search: run matrix test step, floor and newest suite runs, build clean dep venvs, log
    `dep <name> floor <v> · newest <v>`, stop on failing end.

    Each end gets a cached land venv under
    `<land_root>/matrix/deps/<base_sha>/<lock_hash>/<dist>/<version>/venv`; the source snapshot
    is put on that venv's path before the tested repo and the fallback interpreter's
    site-packages. The first failing end stops the matrix (returning its dep/end/version and
    whole output for the caller's log); both ends green produces the detail line.

    Returns:
        dict: `{'ok', 'detail', 'error', 'failed', 'runs', 'log'}` — `detail` is the
        `dep <name> floor <v> · newest <v>` line per dependency (with the failing end appended
        on red), `failed` names `dep`, `end`, `version`, `rc`; `runs` carries every executed
        end (`dep`, `end`, `version`, `rc`, `output`).
    """
    root = Path(root)
    profile = deploy_matrix_profile(root, profile)
    names = deploy_matrix_deps(root, profile)
    if not names:
        return {'ok': True, 'detail': '', 'error': '', 'failed': None, 'runs': [], 'log': ''}
    land_root = Path(land_root)
    cache_root = land_root / 'matrix'
    # The owner principle before any venv is built: the crashed runs' scratch goes, the older
    # versions of every level go with it, and a full temp volume stops the matrix here rather
    # than as an ENOSPC in the middle of a suite (`deploy_.deploy_workdirs`).
    deploy_workdirs_sweep(land_root)
    deploy_workdirs_retain(land_root)
    deploy_workdirs_guard(land_root, tool='deploy_matrix')
    ends = deploy_matrix_ends(root, profile, cache=str(cache_root / 'sources'))
    lock = _baseland_lock(root)
    lock_part = lock['hash'] or 'nolock'
    repo_paths = _matrix_existing_paths([root / 'src', root, root / 'scripts', root / 'hooks'])
    bridge = _baseland_bridge_dirs(root, root, fallback_python or sys.executable, profile)
    run_env_base = dict(env) if env is not None else deploy_profile_env()
    details, runs, outputs = [], [], []
    for end in ends:
        for side in ('floor', 'newest'):
            tag = end[f'{side}_tag']
            version = end[side]
            snapshot = _matrix_source_snapshot(end['source'], tag,
                                               cache_root / 'sources', version=version)
            cache = (cache_root / 'deps' / (base_sha or 'nogit') / lock_part
                     / _matrix_norm(end['name']) / _matrix_safe(version))
            python = _matrix_venv(cache, _matrix_existing_paths([snapshot / 'src', snapshot])
                                  + repo_paths, bridge, fallback_python,
                                  dist=end['name'], version=version)
            step_fill = {'repo': str(root), 'worktree': str(root), **(fill or {}),
                         'python': python, DEPLOY_MATRIX_PYTHON_TOKEN: python}
            argv = deploy_profile_command(command, step_fill)
            step_env = _matrix_venv_env(run_env_base, python)
            rc, out = _matrix_exec(argv, root, step_env, timeout)
            runs.append({'dep': end['name'], 'end': side, 'version': version,
                         'rc': rc, 'output': out})
            outputs.append(f'[{end["name"]} {side} {version}] rc {rc}\n{out}')
            if rc != 0:
                label = f'dep {end["name"]} {side} {version}'
                detail = '; '.join([*details, f'{label} failed: rc {rc}'])
                error = f'{label} failed (rc {rc if rc is not None else "timeout"})'
                return {'ok': False, 'detail': detail, 'error': error,
                        'failed': {'dep': end['name'], 'end': side, 'version': version,
                                   'rc': rc},
                        'runs': runs, 'log': '\n\n'.join(outputs)}
        details.append(f'dep {end["name"]} floor {end["floor"]} · newest {end["newest"]}')
    return {'ok': True, 'detail': '; '.join(details), 'error': '',
            'failed': None, 'runs': runs, 'log': '\n\n'.join(outputs)}


def deploy_matrix_downstream_run(root, specs, fill=None, env=None, base_sha='',
                                 land_root='', fallback_python='',
                                 timeout=DEPLOY_MATRIX_TIMEOUT,
                                 candidate_ref='') -> dict:
    """Run each downstream suite in a clean venv carrying the candidate build.

    Search: downstream suite against candidate build, reverse compatibility matrix, core suite
    against candidate tools, downstream venv cache.

    The candidate tree is snapshotted at `candidate_ref` (the integrated HEAD by default) into
    the same land cache, while `base_sha` keys the cached venv; each downstream checkout runs
    its suite with that snapshot's `src`/root on the venv path ahead of the fallback bridge.
    The first red downstream stops the matrix and names it.

    Returns:
        dict: `{'ok', 'detail', 'error', 'failed', 'runs', 'log'}` — `failed` names the
        downstream `name`, `repo`, `rc`; `runs` carries every executed suite.
    """
    root = Path(root)
    specs = list(specs or [])
    if not specs:
        return {'ok': True, 'detail': '', 'error': '', 'failed': None, 'runs': [], 'log': ''}
    land_root = Path(land_root)
    cache_root = land_root / 'matrix'
    # Same hygiene as the deps half: stale scratch out, older downstream versions out, a full
    # volume answered before the first venv (`deploy_.deploy_workdirs`).
    deploy_workdirs_sweep(land_root)
    deploy_workdirs_retain(land_root)
    deploy_workdirs_guard(land_root, tool='deploy_matrix')
    lock = _baseland_lock(root)
    lock_part = lock['hash'] or 'nolock'
    ref = candidate_ref or base_sha or 'HEAD'
    candidate = _matrix_git_snapshot(root, ref, cache_root / 'candidate',
                                     version=str(ref)[:12])
    candidate_paths = _matrix_existing_paths([candidate / 'src', candidate])
    version = _matrix_project_version(root) or (str(base_sha)[:12] or 'candidate')
    cache_sha = base_sha or _matrix_git_head(root) or 'nogit'
    name_of_candidate = _matrix_project_name(root) or root.name
    run_env_base = dict(env) if env is not None else deploy_profile_env()
    details, runs, outputs = [], [], []
    for spec in specs:
        downstream = Path(spec['repo'])
        down_paths = _matrix_existing_paths([downstream / 'src', downstream,
                                             downstream / 'scripts', downstream / 'hooks'])
        bridge = _baseland_bridge_dirs(downstream, root,
                                       fallback_python or sys.executable, None)
        down_sha = _matrix_git_head(downstream) or 'nogit'
        cache = (cache_root / 'downstream' / cache_sha / lock_part
                 / f'{_matrix_safe(downstream.name)}-{_matrix_safe(down_sha[:12])}'
                 / _matrix_safe(version))
        python = _matrix_venv(cache, down_paths + candidate_paths, bridge, fallback_python,
                              dist=name_of_candidate, version=version)
        step_fill = {'repo': str(root), 'worktree': str(root), 'downstream': str(downstream),
                     **(fill or {}), 'python': python, DEPLOY_MATRIX_PYTHON_TOKEN: python}
        argv = deploy_profile_command(spec['suite'], step_fill)
        step_env = _matrix_venv_env(run_env_base, python)
        rc, out = _matrix_exec(argv, downstream, step_env, timeout)
        runs.append({'name': downstream.name, 'repo': str(downstream), 'rc': rc,
                     'output': out})
        outputs.append(f'[downstream {downstream}] rc {rc}\n{out}')
        if rc != 0:
            label = f'downstream {downstream.name}'
            detail = '; '.join([*details, f'{label} failed: rc {rc}'])
            error = f'{label} failed (rc {rc if rc is not None else "timeout"})'
            return {'ok': False, 'detail': detail, 'error': error,
                    'failed': {'name': downstream.name, 'repo': str(downstream), 'rc': rc},
                    'runs': runs, 'log': '\n\n'.join(outputs)}
        details.append(f'downstream {downstream.name} ok')
    return {'ok': True, 'detail': '; '.join(details), 'error': '',
            'failed': None, 'runs': runs, 'log': '\n\n'.join(outputs)}


def deploy_matrix_run(repo, fast=True, worktree_root='', profile=None,
                      timeout=DEPLOY_MATRIX_TIMEOUT) -> dict:
    """Run the full dependency matrix outside land on one repository checkout.

    Search: deploy matrix outside land, run compatibility matrix standalone, CI matrix script,
    floor/newest and downstream matrix.

    The repo's `pyproject.toml` and `.clacoto/dsh.json` drive the same matrix the land test step
    runs: dependency floor/newest suites (fast selection by default when the command is pytest
    and the selector answers) and every declared downstream suite. The candidate is snapshotted
    at its current HEAD; no git ref is written and nothing is pushed.

    Returns:
        dict: `{'ok', 'repo', 'root', 'base_sha', 'deps', 'downstream', 'detail', 'error',
        'log'}` — `deps`/`downstream` are the two runner results.
    """
    root = Path(repo).resolve()
    profile = deploy_matrix_profile(root, profile)
    base_sha = _matrix_git_head(root) or ''
    if not base_sha:
        raise RuntimeError(f'{root} is not a git checkout: the matrix snapshots a commit')
    land_base = deploy_workdirs_root(worktree_root)
    land_root = land_base / f'{root.name}-land'
    fallback_python = _matrix_fallback_python(root)
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    res = {'ok': False, 'repo': root.name, 'root': str(root), 'base_sha': base_sha,
           'deps': None, 'downstream': None, 'detail': '', 'error': '', 'log': ''}
    try:
        # The temp root tidies itself before the matrix starts: the crashed runs' scratch and
        # the base dirs older than the newest few go first (`deploy_.deploy_workdirs`).
        deploy_workdirs_start(land_base, repo=root.name, tool='deploy_matrix')
        names = deploy_matrix_deps(root, profile)
        deps_result = {'ok': True, 'detail': '', 'error': '', 'failed': None, 'runs': [],
                       'log': ''}
        if names:
            command = profile.get(DEPLOY_MATRIX_TEST_KEY) or ''
            if not command:
                raise RuntimeError(f'matrix_deps is set but {root / DEPLOY_MATRIX_PROFILE} has '
                                   f'no `{DEPLOY_MATRIX_TEST_KEY}` command')
            note = ''
            if fast:
                command, note = _matrix_fast_command(root, command, fallback_python)
            fill = {'repo': str(root), 'worktree': str(root),
                    'layer_src': _matrix_layer_src()}
            deps_result = deploy_matrix_deps_run(root, profile, command, fill=fill, env=env,
                                                 base_sha=base_sha, land_root=land_root,
                                                 fallback_python=fallback_python,
                                                 timeout=timeout)
            if note and deps_result.get('detail'):
                deps_result['detail'] = f'{note}; {deps_result["detail"]}'
        res['deps'] = deps_result
        if not deps_result['ok']:
            res['error'] = deps_result['error']
            res['detail'] = deps_result['detail']
            res['log'] = deps_result['log']
            return res
        specs = deploy_matrix_downstream(root, profile)
        fill = {'repo': str(root), 'worktree': str(root), 'layer_src': _matrix_layer_src()}
        down_result = deploy_matrix_downstream_run(root, specs, fill=fill, env=env,
                                                   base_sha=base_sha, land_root=land_root,
                                                   fallback_python=fallback_python,
                                                   timeout=timeout)
        res['downstream'] = down_result
        if not down_result['ok']:
            res['error'] = down_result['error']
            res['detail'] = down_result['detail']
            res['log'] = down_result['log']
            return res
        bits = [one for one in (deps_result.get('detail'), down_result.get('detail')) if one]
        res['detail'] = '; '.join(bits)
        res['ok'] = True
    except RuntimeError as err:
        res['error'] = str(err)
    return res


def deploy_matrix_format(res: dict) -> str:
    """The matrix result as lines for people and CI.

    Search: format matrix report, print dependency matrix result, matrix CLI output.
    """
    lines = [f'matrix {res["repo"]} @ {res.get("base_sha", "")[:12]}: '
             f'{"ok" if res["ok"] else "FAILED"}']
    for one in (res.get('deps') or {}).get('runs') or []:
        lines.append(f'  dep {one["dep"]} {one["end"]} {one["version"]}: rc {one["rc"]}')
    if (res.get('deps') or {}).get('detail'):
        lines.append('  ' + res['deps']['detail'])
    for one in (res.get('downstream') or {}).get('runs') or []:
        lines.append(f'  downstream {one["name"]}: rc {one["rc"]}')
    if (res.get('downstream') or {}).get('detail'):
        lines.append('  ' + res['downstream']['detail'])
    if not res['ok']:
        lines.append(f'FAILED: {res["error"]}')
    return '\n'.join(lines)


def deploy_matrix_main(argv=None) -> int:
    """The public CLI: `cct deploy_.deploy_matrix <repo> [--full|--fast] [--gc] [--json]`.

    Search: command line matrix runner, public CI script entry, run deploy matrix, matrix
    temp directories gc.
    """
    import argparse
    ap = argparse.ArgumentParser(
        prog='deploy_matrix',
        description='Run the repo dependency matrix (floor/newest matrix_deps and downstream) '
                    'outside land.')
    ap.add_argument('repo', nargs='?', default='',
                    help='the repository checkout to run the matrix for')
    ap.add_argument('--fast', action='store_true',
                    help='the default: run the fast test selection when the selector answers')
    ap.add_argument('--full', action='store_true',
                    help='force the full suite in every matrix environment')
    ap.add_argument('--worktree-root', default='',
                    help='base directory for the cached matrix land venvs (default /tmp/<user>)')
    ap.add_argument('--gc', action='store_true',
                    help='instead of running: sweep the stale scratch and keep only the newest '
                         'cached versions per level of the land trees, then print the sizes')
    ap.add_argument('--json', action='store_true', help='print the result as JSON')
    ns = ap.parse_args(argv)
    if ns.fast and ns.full:
        ap.error('--fast and --full contradict: choose one')
    if ns.gc:
        print(deploy_workdirs_format(deploy_workdirs_gc(ns.worktree_root)))
        return 0
    if not ns.repo:
        ap.error('a repo is required (or name --gc alone)')
    try:
        res = deploy_matrix_run(ns.repo, fast=not ns.full, worktree_root=ns.worktree_root)
    except RuntimeError as err:
        res = {'ok': False, 'repo': Path(ns.repo).name, 'root': str(Path(ns.repo).resolve()),
               'base_sha': '', 'deps': None, 'downstream': None, 'detail': '',
               'error': str(err), 'log': ''}
    if ns.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(deploy_matrix_format(res))
    return 0 if res['ok'] else 1


def _matrix_declared_range(root, dep) -> dict:
    """The dependency's declared specifiers from the repo's pyproject dependencies."""
    wanted = _matrix_norm(dep)
    for text in _baseland_pyproject_requirements(root):
        head = str(text).split('@', 1)[0].split(';', 1)[0]
        if _baseland_requirement_name(head) != wanted:
            continue
        tail = str(text).split(';', 1)[0]
        if '@' in tail:
            tail = tail.split('@', 1)[1]
        specs = _MATRIX_SPECIFIER.findall(tail)
        lowers = [(op, ver) for op, ver in specs if op in ('>=', '>')]
        if not lowers and not any(op in ('==', '~=') for op, _ in specs):
            raise RuntimeError(f'matrix dep {dep} declares no lower bound in '
                               f'{Path(root) / DEPLOY_MATRIX_PYPROJECT}: {text!r}')
        if lowers:
            floor_text = max((ver for _op, ver in lowers), key=_matrix_version_key)
        else:
            floor_text = next(ver for op, ver in specs if op in ('==', '~='))
        if not _matrix_version_key(floor_text):
            raise RuntimeError(f'matrix dep {dep} has an unreadable floor version {floor_text!r}')
        return {'text': str(text), 'specifiers': specs, 'floor': floor_text,
                'floor_key': _matrix_version_key(floor_text)}
    raise RuntimeError(f'matrix dep {dep} is not declared in '
                       f'{Path(root) / DEPLOY_MATRIX_PYPROJECT}')


def _matrix_requirement_url(root, dep):
    """A direct `@ git+URL` reference in the dependency's requirement, else None."""
    wanted = _matrix_norm(dep)
    for text in _baseland_pyproject_requirements(root):
        head = str(text).split('@', 1)[0].split(';', 1)[0]
        if _baseland_requirement_name(head) != wanted or '@' not in str(text):
            continue
        tail = str(text).split('@', 1)[1].split(';', 1)[0].strip()
        if tail:
            return tail
    return None


def _matrix_source_tags(source, cache=None, dep='') -> list:
    """Every version-looking git tag of a local checkout or a git URL, newest-agnostic.

    A monorepo's release tag names its package; a dependency takes the tags naming it plus
    the bare ones that predate the merge, and never the sibling package's.
    """
    repo = _matrix_source_repo(source, cache)
    if repo is not None:
        rc, out = _baseland_run(['git', '-C', str(repo), 'tag', '--list'],
                                timeout=120.0, env=dict(os.environ))
        if rc == 0:
            return [one.strip() for one in out.splitlines()
                    if _matrix_version_key(one.strip())
                    and not (dep and _matrix_tag_package(one) not in ('', dep))]
    return []


def _matrix_tag_package(tag) -> str:
    """The package a release tag names; '' for a bare tag.

    Search: monorepo tag package, prefixed release tag, clacoto-tools tag.
    """
    match = _MATRIX_TAG_PACKAGE.match(str(tag or '').strip())
    return match.group(1) if match else ''


def _matrix_source_snapshot(source, tag, cache, version='') -> Path:
    """Snapshot one tag of a local or remote dependency source into the cache."""
    repo = _matrix_source_repo(source, cache)
    if repo is None:
        raise RuntimeError(f'matrix source {source} is not a readable git checkout')
    return _matrix_git_snapshot(repo, tag, cache, version=version)


def _matrix_source_repo(source, cache=None) -> Path | None:
    """A local checkout path for the source; a remote git URL cloned into the cache."""
    if not _matrix_is_url(source):
        path = Path(source)
        return path if path.is_dir() else None
    if cache is None:
        raise RuntimeError(f'matrix source {source} is a git URL and needs a cache directory')
    dest = Path(cache) / 'clones' / _matrix_digest(source)
    if not (dest / '.git').exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        rc, out = _baseland_run(['git', 'clone', '--quiet', '--no-checkout', source,
                                 str(dest)], timeout=300.0, env=dict(os.environ))
        if rc != 0:
            raise RuntimeError(f'cannot clone matrix source {source}: '
                               f'{out.strip()[-300:]}')
    else:
        _baseland_run(['git', '-C', str(dest), 'fetch', '--tags', '--quiet'],
                      timeout=300.0, env=dict(os.environ))
    return dest


def _matrix_git_snapshot(repo, ref, cache, version='') -> Path:
    """Extract `repo` at `ref` into a cached directory, atomically; returns its path."""
    repo = Path(repo)
    cache = Path(cache)
    safe = _matrix_safe(str(ref)[:40])
    dest = cache / safe / (_matrix_safe(version) if version else 'tree')
    marker = dest / '.matrix-ref'
    stamp = f'{ref}\0{version}'
    if marker.is_file():
        try:
            if marker.read_text(encoding='utf-8').strip() == stamp:
                return dest
        except OSError:
            pass
    cache.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run(['git', '-C', str(repo), 'archive', '--format=tar', ref],
                              capture_output=True, timeout=300.0, check=False)
    except (OSError, subprocess.SubprocessError) as bad:
        raise RuntimeError(f'cannot snapshot {repo.name} at {ref}: {bad}') from bad
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or b'').decode('utf-8', 'replace').strip()
        raise RuntimeError(f'cannot snapshot {repo.name} at {ref}: {detail[-300:]}')
    try:
        with deploy_workdirs_scratch(cache, 'matrix-', tool='deploy_matrix') as tmp:
            with tarfile.open(fileobj=io.BytesIO(done.stdout), mode='r:') as tar:
                try:
                    tar.extractall(tmp, filter='data')
                except TypeError:                            # Python without extraction filters
                    tar.extractall(tmp)
            (tmp / '.matrix-ref').write_text(stamp + '\n', encoding='utf-8')
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                shutil.rmtree(dest)
            os.replace(tmp, dest)
    except Exception as bad:
        if isinstance(bad, (RuntimeError, OSError)):
            raise
        raise RuntimeError(f'cannot snapshot {repo.name} at {ref}: {bad}') from bad
    return dest


def _matrix_venv(cache, source_paths, bridge, fallback_python, dist='', version='') -> str:
    """Create or reuse one cached land venv with source/bridge paths and version metadata."""
    cache = Path(cache)
    venv = cache / 'venv'
    python = venv / 'bin' / 'python'
    if not python.is_file():
        if venv.exists():
            shutil.rmtree(venv, ignore_errors=True)
        cache.mkdir(parents=True, exist_ok=True)
        error = _baseland_venv_create(venv, fallback_python or sys.executable)
        if not python.is_file():
            raise RuntimeError(f'cannot create matrix land venv at {venv}: '
                               f'{error or "no bin/python"}')
    site_dir = _baseland_venv_site_dir(venv, python)
    if not site_dir:
        raise RuntimeError(f'matrix land venv at {venv} has no site-packages')
    lines = [str(one) for one in source_paths if Path(one).is_dir()]
    lines.extend(str(one) for one in bridge if Path(one).is_dir())
    text = '\n'.join(dict.fromkeys(lines)) + '\n'
    pth = Path(site_dir) / 'clacoto_matrix.pth'
    try:
        if not pth.is_file() or pth.read_text(encoding='utf-8') != text:
            pth.write_text(text, encoding='utf-8')
    except OSError as bad:
        raise RuntimeError(f'cannot write {pth.name}: {bad}') from bad
    if dist and version:
        _matrix_write_metadata(Path(site_dir), dist, version)
    return str(python)


def _matrix_write_metadata(site_dir: Path, dist: str, version: str) -> None:
    """A minimal dist-info so `importlib.metadata` sees the exact matrix version."""
    name = _matrix_safe(dist)
    folder = site_dir / f'{name}-{_matrix_safe(version)}.dist-info'
    metadata = folder / 'METADATA'
    try:
        if metadata.is_file() and f'Version: {version}' in metadata.read_text(encoding='utf-8'):
            return
        folder.mkdir(parents=True, exist_ok=True)
        metadata.write_text(f'Metadata-Version: 2.1\nName: {dist}\nVersion: {version}\n',
                            encoding='utf-8')
    except OSError as bad:
        raise RuntimeError(f'cannot write matrix metadata for {dist}: {bad}') from bad


def _matrix_existing_paths(paths) -> list:
    out = []
    for one in paths:
        path = Path(one)
        if path.is_dir() and str(path) not in out:
            out.append(str(path))
    return out


def _matrix_venv_env(base: dict, python: str) -> dict:
    """The sanitized step environment with the venv's bin first on PATH."""
    env = dict(base)
    bin_dir = Path(python).parent
    env['PATH'] = str(bin_dir) + os.pathsep + env.get('PATH', '')
    env['VIRTUAL_ENV'] = str(bin_dir.parent)
    return env


def _matrix_exec(argv, cwd, env, timeout) -> tuple:
    """Run one matrix command: `(returncode or None, combined output)`."""
    try:
        done = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired as bad:
        part = ''.join(one for one in (bad.stdout, bad.stderr) if isinstance(one, str))
        return None, part + f'\ntimed out after {timeout:g} s'
    except OSError as bad:
        return 127, f'could not run: {bad}'
    return done.returncode, (done.stdout or '') + (done.stderr or '')


def _matrix_fast_command(root, command, python):
    """Apply the land fast selection to the repo's suite command; returns `(cmd, note)`."""
    try:
        from clacoto.deploy_.deploy_integrate import _fast_select, _fast_test_command
        from clacoto_tools.git_.git_ref import git_ref_default_branch
        default = git_ref_default_branch(root)
        cmd, note, _applied = _fast_test_command(command, _fast_select(root, default, python))
        if cmd is None:
            return command, note
        return cmd, note
    except Exception:                                  # noqa: BLE001 — fall back to the full command
        return command, ''


def _matrix_fallback_python(root) -> str:
    """The fallback interpreter for the bridge: the repo's project python, else this one."""
    try:
        got = project_setup_python(str(root))
    except (RuntimeError, OSError):
        got = ''
    return got or sys.executable


def _matrix_layer_src() -> str:
    """The holder of the `clacoto` package that runs the matrix."""
    return str(Path(__file__).resolve().parents[1].parent)


def _matrix_project_metadata(root) -> dict:
    """The `[project]` name/version from a repo's pyproject.toml; failure-soft empty dict."""
    path = Path(root) / DEPLOY_MATRIX_PYPROJECT
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return {}
    data = None
    try:
        import tomllib
        data = tomllib.loads(text)
    except ImportError:                                # pragma: no cover — Python 3.10 fallback
        data = None
    except ValueError:
        return {}
    if isinstance(data, dict):
        project = data.get('project') or {}
        return project if isinstance(project, dict) else {}
    out = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('name =') and 'name' not in out:
            out['name'] = stripped.split('=', 1)[1].strip().strip('"\'')
        elif stripped.startswith('version =') and 'version' not in out:
            out['version'] = stripped.split('=', 1)[1].strip().strip('"\'')
    return out


def _matrix_project_version(root) -> str:
    """The repo's declared version, '' when it declares none."""
    return str(_matrix_project_metadata(root).get('version') or '').strip()


def _matrix_project_name(root) -> str:
    """The repo's declared distribution name, '' when it declares none."""
    return str(_matrix_project_metadata(root).get('name') or '').strip()


def _matrix_git_head(repo) -> str:
    """The repo's current HEAD sha, '' when it is not a git checkout."""
    try:
        done = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                              capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def _matrix_is_url(text) -> bool:
    """Whether the source spelling is a git URL (scheme or scp-like)."""
    value = str(text or '').strip()
    if value.startswith('git@') or value.startswith(('http://', 'https://', 'ssh://',
                                                     'git://', 'file://')):
        return True
    return False


def _matrix_norm(name) -> str:
    """The normalized distribution name (PEP 503 spelling)."""
    return re.sub(r'[-_.]+', '-', str(name or '')).lower()


def _matrix_clean_version(text) -> str:
    """The version of a tag without its package prefix and its leading v."""
    value = _MATRIX_TAG_PACKAGE.sub('', str(text or '').strip())
    return value[1:] if value[:1] in ('v', 'V') else value


def _matrix_version_key(text):
    """A comparable key for a numeric release version; None when it is not a release tag.

    A monorepo's tag names its package — `clacoto-v1.2.3`, `clacoto-tools-v1.0.1` — and keys
    as the plain version it carries.
    """
    value = _MATRIX_TAG_PACKAGE.sub('', str(text or '').strip())
    if value[:1] in ('v', 'V'):
        value = value[1:]
    match = _MATRIX_VERSION.match(value) or _MATRIX_VERSION.match('v' + value)
    if not match:
        return None
    parts = [int(one) for one in match.group(1).split('.')]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def _matrix_specifies(version_key, specs) -> bool:
    """Whether a version key satisfies every declared specifier (bool)."""
    if version_key is None:
        return False
    for op, raw in specs:
        bound = _matrix_version_key(raw)
        if bound is None:
            return False
        if op == '>=' and not version_key >= bound:
            return False
        if op == '>' and not version_key > bound:
            return False
        if op == '<' and not version_key < bound:
            return False
        if op == '<=' and not version_key <= bound:
            return False
        if op == '==' and not version_key == bound:
            return False
        if op == '!=' and not version_key != bound:
            return False
        if op == '~=':
            parts = str(raw).split('.')
            if len(parts) < 2:
                return False
            upper = tuple(int(one) for one in parts[:-1])
            upper = upper[:-1] + (upper[-1] + 1,) if upper else upper
            if not (version_key >= bound and version_key < upper):
                return False
    return True


def _matrix_safe(text) -> str:
    """A filesystem-safe single path component."""
    value = _MATRIX_SAFE.sub('-', str(text or '')).strip('.-')
    return value or 'x'


def _matrix_digest(text) -> str:
    """A short stable digest for a cache path."""
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()[:DEPLOY_MATRIX_HASH_CHARS]


if __name__ == '__main__':
    raise SystemExit(deploy_matrix_main(sys.argv[1:]))
