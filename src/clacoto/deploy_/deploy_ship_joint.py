"""Prepare the commits of one release carrying the core and the plugins of a shared repository.

Search: joint release prepare, several packages in one release, prepare core and plugins,
prepared release refs, core pins and floors for a plugin release.
Documentation: deploy_ship

A landing carries one plugin; a joint release prepares the core and every named plugin
together. Both prepared commits are kept by local refs and named in one record. Nothing is
pushed and no tag is created here: the release creates the tags from the record.
"""
import contextlib
import json
import os
import re
import time
import tomllib
from pathlib import Path

from clacoto.deploy_.deploy_command import DeployCommandLog
from clacoto.deploy_.deploy_integrate import deploy_integrate_profile
from clacoto.deploy_.deploy_lock import deploy_lock_regenerate
from clacoto.deploy_.deploy_place import deploy_place
from clacoto.deploy_.deploy_remote import (
    deploy_remote_repo_urls,
    deploy_remote_state,
    deploy_remote_url,
)
from clacoto.deploy_.deploy_ship_pins import _ship_pin_replace_text, _ship_pin_revs
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_RELEASE_DIR,
    _ship_add_git_libraries,
    _ship_core_version,
    _ship_current_stamp,
    _ship_data_dir,
    _ship_installed_rows,
    _ship_new_release,
    _ship_read_release,
    _ship_release_base,
    _ship_release_locked,
    _ship_release_merge,
    _ship_release_stamp,
    _ship_release_state,
    _ship_repo_dependency_names,
    _ship_repo_roots,
    _ship_repo_rows,
)
from clacoto.deploy_.deploy_version import deploy_version_bump, deploy_version_commit
from clacoto.deploy_.deploy_workdirs import deploy_workdirs_root
from clacoto.docs_.docs_lint import docs_lint_report, docs_lint_sync
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.config_.config_root import config_root_main_root
from clacoto_tools.git_.git_command import git_command_ask, git_command_run
from clacoto_tools.git_.git_ref import git_ref_default_branch
from clacoto.pipeline_.pipeline_step_bump import _landed_packages
from clacoto.pipeline_.pipeline_step_pick import _pick
from clacoto.pipeline_.pipeline_step_refs import _expand_refs, _merge_commit_guard

JOINT_RECORD_DIR = 'joint'
JOINT_REF_PREFIX = 'refs/clacoto/release/'
JOINT_UNCHANGED = 'only the version of the core changed'


def deploy_ship_joint_ref(name: str) -> str:
    """The local ref that keeps the prepared commits of a joint release.

    Search: joint prepared ref, local ref of a joint release.
    """
    return f'{JOINT_REF_PREFIX}{name}'


def deploy_ship_joint_record_path(data_dir, name: str) -> Path:
    """The file holding the prepared record of one joint release.

    Search: joint prepared record path, prepared release record file.
    """
    return Path(data_dir) / JOINT_RECORD_DIR / f'{name}.json'


def deploy_ship_joint_record_read(data_dir, name: str) -> dict:
    """The prepared record, `{}` when there is none or it cannot be read.

    Search: read joint prepared record, prepared joint release state.
    """
    try:
        got = json.loads(deploy_ship_joint_record_path(data_dir, name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def deploy_ship_joint_record_write(data_dir, record: dict) -> Path:
    """Write one prepared record atomically; return its path.

    Search: write joint prepared record, save prepared joint release state.
    """
    path = deploy_ship_joint_record_path(data_dir, record['name'])
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f'{path.name}.{os.getpid()}')
    draft.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    draft.replace(path)
    return path


def deploy_ship_joint_parse_specs(specs) -> list:
    """Parse `--with` values: `folder[:branch]` into `(folder, branch)` pairs.

    Search: parse joint plugin specs, plugin folder and branch flags.
    """
    out = []
    for raw in specs or []:
        text = str(raw or '').strip()
        if not text:
            continue
        folder, branch = text, ''
        if ':' in text:
            left, _, right = text.rpartition(':')
            if left and (not right or '/' not in right):
                folder, branch = left, right
        out.append((Path(folder).expanduser(), branch))
    return out


def deploy_ship_joint_prepare(core_repo, refs, with_specs, worktree_root='', data_dir='',
                              claude_home=None) -> dict:
    """Prepare the core and every named plugin commit of one joint release.

    Search: prepare several packages, prepare core and shared plugin commits, joint check base.

    Args:
        core_repo: the core repository (a checkout or a worktree).
        refs: the core branches or commits to pick onto the origin default branch.
        with_specs: `--with` values: `folder[:branch]` naming a plugin of one shared repository.
        worktree_root: where the prepared worktrees live; empty — the usual root.
        data_dir: runtime data directory holding the joint record.
        claude_home: the Claude home; unused here, kept for the command signature.

    Returns:
        dict: the prepared record (`ok`, `name`, `ref`, `core`, `shared`); the worktrees and
        local refs stay after return for the check and the release.
    """
    core_main = _joint_main(core_repo)
    core_default = git_ref_default_branch(core_main)
    core_base = _remote_base(core_main, core_default)
    specs = deploy_ship_joint_parse_specs(with_specs)
    if not specs:
        raise RuntimeError('a joint release names at least one plugin with --with')
    shared_main, shared_default, shared_base, plugins = _joint_shared_targets(specs)
    root = deploy_workdirs_root(worktree_root)
    root.mkdir(parents=True, exist_ok=True)
    core_wt = _fresh_worktree(core_main, root / f'{core_main.name}-joint', core_base)
    shared_wt = _fresh_worktree(shared_main, root / f'{shared_main.name}-joint', shared_base)
    name = core_main.name
    ref = deploy_ship_joint_ref(name)
    core_profile = deploy_integrate_profile(core_main)
    python = project_setup_python(str(core_main))
    uv_cache = root / f'{name}-joint-uv-cache'
    mappings = _joint_url_mappings([(core_main, core_wt), (shared_main, shared_wt)])
    core_urls = deploy_remote_repo_urls(core_main)
    core_remote = deploy_remote_url(core_main, 'origin')
    shared_remote = deploy_remote_url(shared_main, 'origin')
    with _joint_env(mappings, str(uv_cache)):
        core = _prepare_core(core_main, core_wt, core_default, core_base, refs,
                             core_profile, python, core_remote)
        core['ref'] = ref
        shared = _prepare_shared(shared_main, shared_wt, shared_default, shared_base,
                                 plugins, core_urls, core, python, shared_remote)
        shared['ref'] = ref
        git_command_run(core_main, 'update-ref', ref, core['sha'])
        git_command_run(shared_main, 'update-ref', ref, shared['sha'])
    data = _ship_data_dir(data_dir, claude_home)
    record = {
        'schema': 1,
        'name': name,
        'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'ref': ref,
        'core': core,
        'shared': shared,
    }
    deploy_ship_joint_record_write(data, record)
    return record


def deploy_ship_joint_release_prepare(data_dir, record: dict, claude_home=None,
                                      folder=None) -> dict:
    """Build the one release list of a joint release from its prepared worktrees.

    Search: joint release list, release list with core and plugins, build joint environment.

    The rows are read from the prepared worktrees (their versions and sources), so the
    list is the same for the check and for the release. `folder` is the temporary check
    folder when no release list is written to the runtime data directory.
    """
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    core_wt = Path(str(core.get('worktree') or ''))
    shared_wt = Path(str(shared.get('worktree') or ''))
    if not core_wt.is_dir() or not shared_wt.is_dir():
        raise RuntimeError('the prepared worktrees of the joint release are missing')
    base = _ship_release_base(data_dir)
    base_rows = base.get('packages') if isinstance(base.get('packages'), list) else []
    pairs = []
    repo_roots = {}
    plugin_dirs = []
    for row in _ship_repo_rows(core_wt, str(core.get('sha') or '')):
        pairs.append((row, core_wt))
    repo_roots.update(_ship_repo_roots(core_wt))
    for plugin in shared.get('plugins') or []:
        folder_name = str(plugin.get('folder') or '')
        plugin_dir = (shared_wt / folder_name) if folder_name else shared_wt
        plugin_dirs.append(plugin_dir)
        for row in _ship_repo_rows(plugin_dir, str(shared.get('sha') or '')):
            pairs.append((row, shared_wt))
        repo_roots.update(_ship_repo_roots(plugin_dir))
    known = {deploy_meta_normalize_name(one.get('name')) for one in base_rows
             if isinstance(one, dict) and one.get('name')}
    known |= {deploy_meta_normalize_name(row.get('name')) for row, _git in pairs
              if row.get('name')}
    for root in (core_wt, shared_wt):
        known |= _ship_repo_dependency_names(root)
    installed_rows, installed_roots = _ship_installed_rows(
        claude_home, known_names=known, with_roots=True)
    if not base_rows and installed_rows:
        base = {'packages': installed_rows, 'locked': base.get('locked') or {}}
        base_rows = installed_rows
    plugin_names = {deploy_meta_normalize_name(one.get('name'))
                    for one in installed_rows if one.get('plugin_copy')}
    repo_rows = []
    for row, git_root in pairs:
        name = deploy_meta_normalize_name(row.get('name'))
        if not row.get('subdirectory'):
            row['plugin_copy'] = name in plugin_names
        else:
            manifest = Path(git_root) / str(row['subdirectory']) / '.claude-plugin' / 'plugin.json'
            row['plugin_copy'] = name in plugin_names and manifest.is_file()
        repo_rows.append(row)
    registry_names = {deploy_meta_normalize_name(one.get('name'))
                      for one in installed_rows if isinstance(one, dict) and one.get('name')}
    dropped = [str(one.get('name')) for one in base_rows
               if isinstance(one, dict) and one.get('name')
               and (one.get('plugin_copy') is True if one.get('subdirectory')
                    else one.get('plugin_copy') is not False)
               and deploy_meta_normalize_name(one.get('name')) not in registry_names]
    dropped_names = {deploy_meta_normalize_name(one) for one in dropped}
    base_rows = [one for one in base_rows
                 if not (isinstance(one, dict) and one.get('name')
                         and deploy_meta_normalize_name(one['name']) in dropped_names)]
    base = {**base, 'packages': base_rows}
    repo_names = {deploy_meta_normalize_name(row.get('name')) for row in repo_rows
                  if row.get('name')}
    released = {deploy_meta_normalize_name(one.get('name')) for one in installed_rows
                if one.get('plugin_copy') or one.get('subdirectory')}
    roots = dict(installed_roots)
    roots.update(repo_roots)
    libraries = [one for one in _ship_add_git_libraries(repo_rows, roots)
                 if deploy_meta_normalize_name(one['name']) not in released | repo_names]
    target_rows = _ship_release_merge(installed_rows, [*libraries, *repo_rows])
    target_rows = _ship_add_git_libraries(target_rows, roots)
    merged = _ship_release_merge(base_rows, target_rows)
    if not merged:
        return {'merged': [], 'payload': None}
    locked, conflicts, any_root = _ship_release_locked(merged, roots)
    if not any_root:
        locked = base.get('locked') if isinstance(base.get('locked'), dict) else {}
    locked_error = ('incompatible third-party demands: ' + ' | '.join(conflicts)
                    if conflicts else '')
    core_version = _ship_core_version(merged)
    stamp = _ship_release_stamp(merged, locked, core_version)
    release_dir = (Path(folder) if folder is not None else Path(data_dir)) / DEPLOY_SHIP_RELEASE_DIR
    release_path = release_dir / f'{stamp}.json'
    existing = _ship_read_release(release_path)
    try:
        present = release_path.exists()
    except OSError as bad:
        raise RuntimeError(f'cannot inspect release list {release_path}: {bad}') from bad
    if present and existing is None:
        raise RuntimeError(f'release list {release_path} is unreadable; refusing to overwrite it')
    previous_stamp = _ship_current_stamp(data_dir)
    if existing and existing.get('stamp') == stamp:
        payload, state = existing, _ship_release_state(existing, previous_stamp, stamp)
    else:
        payload, state = _ship_new_release(stamp, merged, locked, release_path), 'from_start'
    return {'base': base, 'target_rows': target_rows, 'merged': merged, 'locked': locked,
            'locked_error': locked_error, 'core_version': core_version, 'stamp': stamp,
            'release_path': release_path, 'existing': existing, 'roots': roots,
            'previous_stamp': previous_stamp, 'payload': payload, 'state': state,
            'dropped': dropped, 'range_roots': [core_wt, *plugin_dirs]}


def _joint_main(repo) -> Path:
    """The main checkout of the repository a joint command names."""
    place = deploy_place(Path(repo).resolve())
    main = Path(config_root_main_root(Path(place['git_root']).resolve()))
    return (main / place['subdir']) if place['subdir'] else main


def _remote_base(repo: Path, default: str) -> str:
    """The origin default-branch tip: fetched locally when the object is still missing."""
    _name, _url, sha, error = deploy_remote_state(repo, default, log=DeployCommandLog(None))
    if error:
        raise RuntimeError(f'cannot read origin/{default} of {repo}: {error}')
    if not sha:
        raise RuntimeError(f'origin has no branch {default} in {repo}')
    rc, _out, _err = git_command_run(repo, 'cat-file', '-e', f'{sha}^{{commit}}')
    if rc != 0:
        rc, _out, err = git_command_run(repo, 'fetch', 'origin', default)
        if rc != 0:
            raise RuntimeError(f'cannot fetch origin/{default} of {repo}: {err.strip()}')
    return sha


def _fresh_worktree(main: Path, worktree: Path, base: str) -> Path:
    """One clean detached worktree of `main` at `base`, replacing a former joint worktree."""
    worktree = Path(worktree)
    if worktree.exists():
        rc, _out, err = git_command_run(main, 'worktree', 'remove', '--force', str(worktree))
        if rc != 0:
            raise RuntimeError(f'cannot replace prepared worktree {worktree}: {err.strip()}')
    git_command_run(main, 'worktree', 'prune')
    rc, _out, err = git_command_run(
        main, 'worktree', 'add', '--detach', str(worktree), base)
    if rc != 0:
        raise RuntimeError(f'cannot create prepared worktree {worktree}: {err.strip()}')
    return worktree


def _profile_identity(profile: dict) -> dict:
    email = str(profile.get('identity_email') or '').strip()
    if not email:
        return None
    return {'name': str(profile.get('identity_name') or '').strip(), 'email': email}


def _url_variants(url: str) -> list:
    """The spellings a pin may use for one remote: URL variants or local paths."""
    text = str(url or '').strip().rstrip('/')
    if not text:
        return []
    if text.startswith('file://'):
        path = text[len('file://'):]
        return [text, path]
    if not text.startswith(('http://', 'https://', 'ssh://', 'git@')):
        try:
            uri = Path(text).expanduser().resolve().as_uri()
        except OSError:
            uri = 'file://' + text
        return [text, uri]
    out = [text]
    if text.endswith('.git'):
        out.append(text[:-4])
    else:
        out.append(text + '.git')
    return out


def _joint_url_mappings(pairs) -> list:
    """`[(url, local path)]` the pinned URLs of the prepared repositories are redirected to."""
    out = []
    seen = set()
    for repo, local in pairs:
        for remote in (git_command_ask(repo, 'remote') or '').split():
            url = deploy_remote_url(repo, remote)
            for variant in _url_variants(url):
                if variant and variant not in seen:
                    seen.add(variant)
                    out.append((variant, str(local)))
    return out


@contextlib.contextmanager
def _joint_env(mappings, uv_cache: str = ''):
    """Point every pinned repository URL at its prepared local checkout for the block."""
    saved = {name: value for name, value in os.environ.items()
             if name.startswith('GIT_CONFIG_') or name == 'UV_CACHE_DIR'}
    try:
        for name in [one for one in os.environ
                     if one.startswith('GIT_CONFIG_') or one == 'UV_CACHE_DIR']:
            os.environ.pop(name, None)
        if mappings:
            os.environ['GIT_CONFIG_COUNT'] = str(len(mappings))
            for index, (url, local) in enumerate(mappings):
                target = Path(local).resolve().as_uri()
                os.environ[f'GIT_CONFIG_KEY_{index}'] = f'url.{target}.insteadOf'
                os.environ[f'GIT_CONFIG_VALUE_{index}'] = url
        if uv_cache:
            os.environ['UV_CACHE_DIR'] = str(uv_cache)
        yield
    finally:
        for name in [one for one in os.environ
                     if one.startswith('GIT_CONFIG_') or one == 'UV_CACHE_DIR']:
            os.environ.pop(name, None)
        os.environ.update(saved)


def _text_files(root: Path, folders) -> list:
    """Every text file the pin/floor rewrite may touch, in a stable order."""
    out = []
    for folder in folders:
        spot = root / folder
        if spot.is_file():
            out.append(spot)
            continue
        if not spot.is_dir():
            continue
        for path in sorted(spot.rglob('*')):
            if not path.is_file() or '.git' in path.parts:
                continue
            if any(part in ('__pycache__', '.pytest_cache', 'node_modules') for part in path.parts):
                continue
            out.append(path)
    return out


def _rewrite_files(paths, transform):
    """Rewrite every text file whose transformed text differs; return changed relative names."""
    changed = []
    for path in paths:
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        updated = transform(text)
        if updated != text:
            path.write_text(updated, encoding='utf-8')
            changed.append(str(path))
    return changed


def _floor_replace(text: str, core_old: str, core_new: str, tools_old: str, tools_new: str) -> str:
    """The pin_core.sh floor rewrite for one file: dependency floors and bare minimum versions."""
    if core_old and core_new:
        text = re.sub(rf'(?<![\w-])clacoto>={re.escape(core_old)}(?![\w.])',
                      f'clacoto>={core_new}', text)
    if tools_old and tools_new:
        text = re.sub(rf'(?<![\w-])clacoto-tools>={re.escape(tools_old)}(?![\w.])',
                      f'clacoto-tools>={tools_new}', text)
    lines = []
    for line in text.splitlines(keepends=True):
        if re.search(r'min_base_version|minimum base version', line) and core_old and core_new:
            line = re.sub(rf'(?<![\d.]){re.escape(core_old)}(?![\d.])', core_new, line)
        lines.append(line)
    return ''.join(lines)


def _apply_plugin_pins(plugin: Path, core_urls, core_sha: str, core_new: str, tools_new: str) -> dict:
    """Write the prepared core commit, floors and pins into one plugin folder."""
    pyproject = plugin / 'pyproject.toml'
    text = pyproject.read_text(encoding='utf-8') if pyproject.is_file() else ''
    old_revs = _ship_pin_revs(plugin, core_urls)[0]
    core_floor = re.search(r'(?<![\w-])clacoto>=([0-9][\w.]*)', text)
    core_old = core_floor.group(1) if core_floor else ''
    tools_floor = re.search(r'(?<![\w-])clacoto-tools>=([0-9][\w.]*)', text)
    tools_old = tools_floor.group(1) if tools_floor else ''
    changed = []
    for rel in ('pyproject.toml', 'requirements-pinned.txt'):
        path = plugin / rel
        if not path.is_file():
            continue
        before = path.read_text(encoding='utf-8')
        after = before
        if core_urls:
            after, _count = _ship_pin_replace_text(after, core_urls, core_sha)
        if rel == 'pyproject.toml':
            after = _floor_replace(after, core_old, core_new, tools_old, tools_new)
        if after != before:
            path.write_text(after, encoding='utf-8')
            changed.append(rel)
    other_files = _text_files(plugin, ('.claude-plugin', 'src', 'docs'))
    changed.extend(_rewrite_files(
        other_files, lambda one: _floor_replace(
            one, core_old, core_new, tools_old, tools_new)))
    return {'changed': changed, 'old_revs': old_revs,
            'core_floor': (core_old, core_new),
            'tools_floor': (tools_old, tools_new)}


def _sync_fingerprints(plugin: Path) -> list:
    """Sync the fingerprints the pin/floor text rewrite invalidated."""
    synced = []
    report = docs_lint_report(plugin)
    for row in report.get('findings') or []:
        if row.get('level') != 'stop' or row.get('kind') != 'fingerprint':
            continue
        page = Path(str(row.get('file') or ''))
        if not page.is_absolute():
            page = plugin / page
        got = docs_lint_sync(page, unchanged=JOINT_UNCHANGED)
        if not got.get('ok'):
            raise RuntimeError(f'cannot sync the fingerprint of {page}: {got.get("error") or got}')
        synced.append(str(page))
    return synced


def _tools_version(core_worktree: Path) -> str:
    path = core_worktree / 'clacoto-tools' / 'pyproject.toml'
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    return str((data.get('project') or {}).get('version') or '')


def _release_core_version(res: dict) -> str:
    for one in res.get('releases') or []:
        if str(one.get('package') or '') == 'core':
            return str(one.get('new') or '')
    return str(res.get('new') or '')


def _joint_shared_targets(specs) -> tuple:
    """Resolve every `--with` folder into its shared main checkout and plugin records."""
    shared_main = None
    shared_default = ''
    shared_base = ''
    plugins = []
    seen = set()
    for folder, branch in specs:
        if not folder.is_dir():
            raise RuntimeError(f'plugin folder does not exist: {folder}')
        place = deploy_place(folder)
        git_root = Path(config_root_main_root(Path(place['git_root']).resolve()))
        subdir = place['subdir']
        plugin_main = (git_root / subdir) if subdir else git_root
        if not (plugin_main / 'pyproject.toml').is_file():
            raise RuntimeError(f'{plugin_main} is not a plugin package: pyproject.toml is missing')
        if shared_main is None:
            shared_main = git_root
            shared_default = git_ref_default_branch(shared_main)
            shared_base = _remote_base(shared_main, shared_default)
        elif git_root.resolve() != shared_main.resolve():
            raise RuntimeError(f'all --with plugins must belong to one shared repository: {git_root}')
        key = (subdir or '.')
        if key in seen:
            raise RuntimeError(f'plugin {key} is named twice in --with')
        seen.add(key)
        profile = deploy_integrate_profile(plugin_main)
        plugins.append({'folder': folder, 'subdir': subdir, 'branch': branch,
                        'name': str(deploy_place(plugin_main)['name']),
                        'profile': profile})
    return shared_main, shared_default, shared_base, plugins


def _pick_prepared(repo_main: Path, worktree: Path, default: str, base: str, refs,
                   profile: dict, label: str) -> dict:
    """Pick the refs onto the prepared worktree with the landing pick code."""
    refs = [str(one) for one in refs or () if str(one or '').strip()]
    if not refs:
        return {'shas': [], 'picked': [], 'notes': [], 'worktree': str(worktree),
                'repo': label, 'default': default, 'branch': label, 'kept': [], 'steps': []}
    _merge_commit_guard(repo_main, refs, base=base)
    shas, notes = _expand_refs(repo_main, default, refs, base=base)
    res = {'worktree': str(worktree), 'repo': label, 'default': default,
           'branch': label, 'shas': shas, 'notes': notes, 'kept': [], 'steps': [],
           'picked': []}
    _pick(res, repo_main, shas, notes, profile)
    return res


def _prepare_core(core_main: Path, core_wt: Path, default: str, base: str, refs,
                  profile: dict, python: str, remote: str = '') -> dict:
    """Pick the core branches and commit the core version bump; no tag is created here."""
    picked = _pick_prepared(core_main, core_wt, default, base, refs, profile, core_main.name)
    packages = _landed_packages(core_wt, picked.get('picked') or []) if picked.get('picked') else ('core',)
    got = deploy_version_commit(core_wt, identity=_profile_identity(profile),
                                python=python, packages=packages)
    if got.get('skipped'):
        raise RuntimeError(f'the core declares no version: {got.get("error")}')
    if not got.get('ok'):
        raise RuntimeError(f'the core version bump failed: {got.get("error")}')
    sha = got['commit']
    releases = []
    for one in got.get('releases') or []:
        row = dict(one, commit=sha)
        releases.append(row)
    tags = [one['tag'] for one in releases]
    return {
        'repo': str(core_main),
        'remote': remote,
        'default': default,
        'base': base,
        'sha': sha,
        'tree': git_command_ask(core_wt, 'rev-parse', 'HEAD^{tree}'),
        'worktree': str(core_wt),
        'ref': '',
        'refs': [str(one) for one in refs or () if str(one or '').strip()],
        'version': _release_core_version(got),
        'tools_version': _tools_version(core_wt),
        'old': got.get('old') or '',
        'picked': picked.get('picked') or [],
        'notes': picked.get('notes') or [],
        'releases': releases,
        'tags': tags,
    }


def _prepare_shared(shared_main: Path, shared_wt: Path, default: str, base: str,
                    plugins: list, core_urls, core: dict, python: str,
                    remote: str = '') -> dict:
    """Pick each plugin branch, write core pins/floors, bump and commit it in turn."""
    core_sha = str(core.get('sha') or '')
    core_new = str(core.get('version') or '')
    tools_new = str(core.get('tools_version') or '')
    rows = []
    for spec in plugins:
        subdir = str(spec['subdir'] or '')
        plugin = (shared_wt / subdir) if subdir else shared_wt
        profile = spec.get('profile') or deploy_integrate_profile(plugin)
        picked = _pick_prepared(shared_main, shared_wt, default, base,
                                [spec['branch']] if spec['branch'] else [],
                                profile, spec['name'])
        pins = _apply_plugin_pins(plugin, core_urls, core_sha, core_new, tools_new)
        bumped = deploy_version_bump(plugin, python=python, packages=('core',))
        if not bumped.get('ok'):
            raise RuntimeError(f'{spec["name"]}: version bump failed: {bumped.get("error")}')
        regen = deploy_lock_regenerate(str(plugin))
        if regen.get('error'):
            raise RuntimeError(f'{spec["name"]}: uv lock/export failed: {regen["error"]}')
        synced = _sync_fingerprints(plugin)
        got = deploy_version_commit(plugin, identity=_profile_identity(profile),
                                    prepared=bumped)
        if got.get('skipped'):
            raise RuntimeError(f'{spec["name"]} declares no version: {got.get("error")}')
        if not got.get('ok'):
            raise RuntimeError(f'{spec["name"]}: release commit failed: {got.get("error")}')
        commit = got['commit']
        releases = []
        for one in got.get('releases') or []:
            releases.append(dict(one, commit=commit))
        row = {
            'folder': subdir,
            'name': spec['name'],
            'branch': spec['branch'],
            'old': bumped.get('old') or '',
            'new': bumped.get('new') or '',
            'version': _project_version(plugin),
            'tag': releases[0]['tag'] if releases else '',
            'tags': [one['tag'] for one in releases],
            'commit': commit,
            'picked': picked.get('picked') or [],
            'notes': picked.get('notes') or [],
            'pins': pins,
            'synced': synced,
            'releases': releases,
        }
        rows.append(row)
    sha = git_command_ask(shared_wt, 'rev-parse', 'HEAD')
    tags = [tag for row in rows for tag in row.get('tags') or []]
    return {
        'repo': str(shared_main),
        'remote': remote,
        'default': default,
        'base': base,
        'sha': sha,
        'tree': git_command_ask(shared_wt, 'rev-parse', 'HEAD^{tree}'),
        'worktree': str(shared_wt),
        'ref': '',
        'version': f'{sha}',
        'tags': tags,
        'plugins': rows,
    }


def _project_version(plugin: Path) -> str:
    try:
        data = tomllib.loads((plugin / 'pyproject.toml').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    return str((data.get('project') or {}).get('version') or '')
