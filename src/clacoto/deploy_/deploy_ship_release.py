"""The release list: package discovery, versions, the stamp and the release states.

Search: build the release list, discover installed packages for a release, release stamp
digest, read and write release states, release lock.
Documentation: deploy_ship
"""
import hashlib
import json
import os
import re
import sys
import time
import tomllib
from pathlib import Path
from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version
from clacoto.deploy_.deploy_dependent import deploy_dependent_roots
from clacoto.deploy_.deploy_plugin import (deploy_plugin_installed_info, deploy_plugin_registry_file)
from clacoto.deploy_.deploy_place import deploy_place, deploy_place_marketplace
from clacoto.deploy_.deploy_command import DEPLOY_COMMAND_TOOL_TIMEOUT
from clacoto.deploy_.deploy_git import (
    deploy_git_head,
    deploy_git_source,
)
from clacoto.deploy_.deploy_meta import (
    deploy_meta_normalize_name,
    deploy_meta_number,
    deploy_meta_project,
    deploy_meta_pyprojects,
)
from clacoto.deploy_.deploy_remote import deploy_remote_repo_urls
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto_tools.file_.file_write_atomic import file_write_atomic
from clacoto_tools.git_.git_command import git_command_ask
try:
    from claude_plugin.claude_plugin_release_lock import (
        claude_plugin_release_lock_acquire,
        claude_plugin_release_lock_release,
        claude_plugin_release_lock_still,
    )
except ImportError:                                  # a checkout without the scripts floor on sys.path
    import sys
    _checkout = config_root_layer_checkout(__file__)
    _scripts = _checkout / 'scripts' if _checkout else None
    if _scripts is not None and _scripts.is_dir() and str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from claude_plugin.claude_plugin_release_lock import (
        claude_plugin_release_lock_acquire,
        claude_plugin_release_lock_release,
        claude_plugin_release_lock_still,
    )
try:
    from claude_plugin.claude_plugin_venv import (
        claude_plugin_venv_probe,
        claude_plugin_venv_python_path,
        claude_plugin_venv_release_build,
        claude_plugin_venv_release_cleanup,
        claude_plugin_venv_release_switch,
    )
except ImportError:                                  # a checkout without the scripts floor on sys.path
    import sys
    _checkout = config_root_layer_checkout(__file__)
    _scripts = _checkout / 'scripts' if _checkout else None
    if _scripts is not None and _scripts.is_dir() and str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from claude_plugin.claude_plugin_venv import (
        claude_plugin_venv_probe,
        claude_plugin_venv_python_path,
        claude_plugin_venv_release_build,
        claude_plugin_venv_release_cleanup,
        claude_plugin_venv_release_switch,
    )

DEPLOY_SHIP_RELEASE_DIR = 'releases'
DEPLOY_SHIP_VENVS_DIR = 'venvs'
DEPLOY_SHIP_CURRENT_LINK = 'current'
DEPLOY_SHIP_RELEASE_LOCK = 'ship.lock'

# Time limits, one place. The numbers are PROVISIONAL: the owner replaces them after the first
# real releases. A profile may tune each with the key named in DEPLOY_SHIP_TIMEOUT_KEYS.
DEPLOY_SHIP_BUILD_TIMEOUT = 1800.0
DEPLOY_SHIP_CHECK_TIMEOUT = 10.0
DEPLOY_SHIP_SERVICE_TIMEOUT = 30.0
DEPLOY_SHIP_TIMEOUTS = {
    'build': DEPLOY_SHIP_BUILD_TIMEOUT,
    'check': DEPLOY_SHIP_CHECK_TIMEOUT,
    'service': DEPLOY_SHIP_SERVICE_TIMEOUT,
    'switch': 30.0,
    'publish': DEPLOY_COMMAND_TOOL_TIMEOUT,
}
DEPLOY_SHIP_TIMEOUT_KEYS = {'build': 'ship_build_timeout', 'service': 'ship_service_timeout',
                            'check': 'ship_check_timeout',
                            'switch': 'ship_switch_timeout',
                            'publish': 'ship_publish_timeout'}


def deploy_ship_release_roots(main) -> list:
    """The repositories of the release: the main checkout and the discovered extensions.

    Search: release repository list, same repositories for tests and release.

    The one discovery function: the release's package roots and `deploy_tests` both ask
    this function, so the tested release is the released list and no second list exists.
    """
    return _ship_package_roots(main)


def _ship_timeout(profile, kind):
    key = DEPLOY_SHIP_TIMEOUT_KEYS.get(kind)
    return deploy_meta_number(
        profile.get(key) if key else None, DEPLOY_SHIP_TIMEOUTS[kind])


def _ship_current_python(data_dir):
    try:
        return str(claude_plugin_venv_python_path(str(data_dir)))
    except Exception:                                # noqa: BLE001 — empty means no probe target
        data = Path(data_dir)
        current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK / 'bin' / 'python'
        if current.exists():
            return str(current)
        legacy = data / 'venv' / 'bin' / 'python'
        return str(legacy if legacy.exists() else current)


def _ship_core_data_folder(home):
    """The data-folder name the registry gives the core plugin, or '' when it names none.

    The registry key is `<plugin>@<marketplace>`; the folder on disk replaces `@` with `-`.
    Only a key whose plugin name is `clacoto` names the core's folder: a foreign plugin's
    folder in the same directory is another plugin's runtime, not this one.
    """
    try:
        registry = deploy_plugin_registry_file(Path(home).expanduser())
    except Exception:                                # noqa: BLE001 — no registry, no answer
        registry = None
    if registry is None:
        return ''
    try:
        with open(registry, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ''
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return ''
    for key in sorted(plugins):
        if str(key).split('@', 1)[0] == 'clacoto':
            return str(key).replace('@', '-')
    return ''


def _ship_data_dir(data_dir='', claude_home=None):
    if str(data_dir or '').strip():
        return Path(str(data_dir)).expanduser()
    home = Path(claude_home).expanduser() if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    plugins = home / 'plugins' / 'data'
    registry_folder = _ship_core_data_folder(home)
    env = os.environ.get('CLAUDE_PLUGIN_DATA', '').strip()
    if env:
        env_path = Path(env).expanduser()
        if registry_folder and env_path.name != registry_folder \
                and (plugins / registry_folder).is_dir():
            return plugins / registry_folder
        if not registry_folder and not (env_path.name == 'clacoto'
                                        or env_path.name.startswith('clacoto-')):
            # A foreign plugin's folder is not the core's runtime; the canonical one is.
            canonical = plugins / 'clacoto-clacoto'
            if canonical.is_dir():
                return canonical
        return env_path
    if registry_folder and (plugins / registry_folder).is_dir():
        return plugins / registry_folder
    canonical = plugins / 'clacoto-clacoto'
    if canonical.is_dir():
        return canonical
    try:
        if plugins.is_dir():
            for name in sorted(os.listdir(plugins)):
                candidate = plugins / name
                if (name == 'clacoto' or name.startswith('clacoto-')) and candidate.is_dir():
                    return candidate
    except OSError:
        pass
    return canonical


def _ship_data_dir_mismatch(data_dir='', claude_home=None):
    """A stop naming both folders when `CLAUDE_PLUGIN_DATA` names a foreign plugin's folder.

    Empty when an explicit data directory was given, the variable is unset, or the registry
    names the same folder the variable names. The release uses `_ship_data_dir`'s answer;
    this only says the variable was lying about whose runtime it pointed at.
    """
    if str(data_dir or '').strip():
        return ''
    env = os.environ.get('CLAUDE_PLUGIN_DATA', '').strip()
    if not env:
        return ''
    home = Path(claude_home).expanduser() if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    registry_folder = _ship_core_data_folder(home)
    if not registry_folder or Path(env).expanduser().name == registry_folder:
        return ''
    return (f'CLAUDE_PLUGIN_DATA names {Path(env).expanduser()} (folder '
            f'{Path(env).expanduser().name!r}), while the plugin registry names the core '
            f'plugin folder {registry_folder!r}; the release uses the registry folder — '
            'unset CLAUDE_PLUGIN_DATA, or point it at the core plugin folder')


def _ship_release_prepare(data_dir, main, head, claude_home, update):
    base = _ship_release_base(data_dir)
    base_rows = base.get('packages') if isinstance(base.get('packages'), list) else []
    known = {deploy_meta_normalize_name(one.get('name')) for one in base_rows
             if isinstance(one, dict)}
    known.update(_ship_repo_dependency_names(main))
    installed_rows, installed_roots = _ship_installed_rows(
        claude_home, known_names=known, with_roots=True)
    if not base_rows and installed_rows:
        base = {'packages': installed_rows, 'locked': base.get('locked') or {}}
    target_rows = (_ship_package_rows(main, head, update=update, claude_home=claude_home,
                                      known_names=known)
                   if main else installed_rows if update else [])
    # A plugin row survives only while the registry names it: a removed plugin leaves
    # the list (a disabled plugin keeps its registry entry and stays). Repo and library
    # rows (`plugin_copy` false, or a subdirectory member that is no plugin) stay: their
    # discovery comes from the repositories, not the registry.
    registry_names = {deploy_meta_normalize_name(one.get('name'))
                      for one in installed_rows if isinstance(one, dict) and one.get('name')}
    dropped = [str(one.get('name')) for one in base.get('packages') or []
               if isinstance(one, dict) and one.get('name')
               and (one.get('plugin_copy') is True if one.get('subdirectory')
                    else one.get('plugin_copy') is not False)
               and deploy_meta_normalize_name(one.get('name')) not in registry_names]
    dropped_names = {deploy_meta_normalize_name(one) for one in dropped}
    base_rows = [one for one in base.get('packages') or []
                 if not (isinstance(one, dict) and one.get('name')
                         and deploy_meta_normalize_name(one['name']) in dropped_names)]
    base = {**base, 'packages': base_rows}
    merged = _ship_release_merge(base_rows, target_rows)
    if not merged:
        return {'merged': [], 'payload': None}
    roots = dict(installed_roots)
    roots.update(_ship_repo_roots(main))
    locked, conflicts, any_root = _ship_release_locked(merged, roots)
    if not any_root:
        locked = base.get('locked') if isinstance(base.get('locked'), dict) else {}
    locked_error = ('incompatible third-party demands: ' + ' | '.join(conflicts) if conflicts else '')
    core_version = _ship_core_version(merged)
    stamp = _ship_release_stamp(merged, locked, core_version)
    release_path = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json'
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
            'dropped': dropped}


def _ship_current_list_stamp(data_dir):
    """The stamp inside the current generation, not merely its directory name.

    A session sibling keeps its own stamp in the metadata and its directory carries `~<ns>`.
    That suffix names no release list; the stamp inside it does. A generation without metadata
    falls back to its directory name, as before.
    """
    folder = _ship_current_stamp(data_dir)
    if not folder:
        return ''
    target = Path(data_dir) / DEPLOY_SHIP_VENVS_DIR / folder
    try:
        payload = json.loads((target / '.clacoto-release.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        payload = None
    if isinstance(payload, dict):
        stamp = str(payload.get('stamp') or '').strip()
        if stamp:
            return stamp
    try:
        marked = (target / '.clacoto-plugin-stamp').read_text(encoding='utf-8').strip()
    except OSError:
        marked = ''
    return marked or folder


def _ship_release_base(data_dir):
    data = Path(data_dir)
    link = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    try:
        has_link = link.is_symlink()
    except OSError as bad:
        raise RuntimeError(f'cannot inspect current release link {link}: {bad}') from bad
    if has_link:
        stamp = _ship_current_list_stamp(data)
        current = _ship_read_release(data / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json') if stamp else None
        # A generation before release lists has no base: packages come from discovery.
        return current or {'packages': [], 'locked': {}}
    path = _ship_latest_release(data)
    got = _ship_read_release(path) if path else None
    if got and str(got.get('result') or '') not in ('failed', 'rolled_back'):
        return got
    return {'packages': [], 'locked': {}}


def _ship_latest_release(data_dir):
    directory = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
    try:
        files = [one for one in directory.glob('*.json') if one.is_file()]
        files.sort(key=lambda one: one.stat().st_mtime)
    except OSError as bad:
        raise RuntimeError(f'cannot read release lists in {directory}: {bad}') from bad
    return files[-1] if files else None


def _ship_read_release(path):
    try:
        with open(path, encoding='utf-8') as handle:
            got = json.load(handle)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _ship_current_release(data_dir):
    stamp = _ship_current_stamp(data_dir)
    return (_ship_read_release(Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json')
            if stamp else None)


def _ship_current_stamp(data_dir):
    link = Path(data_dir) / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    try:
        return Path(os.readlink(link)).name if link.is_symlink() else ''
    except FileNotFoundError:
        return ''
    except OSError as bad:
        raise RuntimeError(f'cannot read current release link {link}: {bad}') from bad


def _ship_release_state(payload, current_stamp, stamp):
    result = str(payload.get('result') or '')
    if current_stamp == stamp and result == 'live':
        return 'live'
    if current_stamp == stamp and result in ('checked', 'built', 'live'):
        return 'after_switch'
    return 'from_start'


def _ship_new_release(stamp, packages, locked, path):
    now = _ship_now()
    return {'stamp': stamp, 'created': now, 'packages': packages, 'locked': locked,
            'result': 'planned', 'reason': '',
            'journal': [{'at': now, 'result': 'planned', 'reason': ''}]}


def _ship_release_reset(payload):
    """A finished attempt starts over: its unit snapshot is of that day, the check takes a new one."""
    payload = dict(payload)
    payload.pop('services', None)
    payload.pop('previous', None)
    payload.pop('after_switch', None)
    payload.update(result='planned', reason='', journal=list(payload.get('journal') or []))
    return payload


def _ship_release_mark(data_dir, payload, status, reason, write=True):
    now = _ship_now()
    payload.update(result=status, reason=reason or '',
                   journal=list(payload.get('journal') or []) +
                   [{'at': now, 'result': status, 'reason': reason or ''}])
    if write:
        _ship_write_release(data_dir, payload)
    return payload


def _ship_write_release(data_dir, payload):
    path = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{payload["stamp"]}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    file_write_atomic(str(path), json.dumps(payload, indent=2, sort_keys=True) + '\n')


def _ship_now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def _ship_package_rows(main, head, update=False, claude_home=None, known_names=()):
    repo_rows = _ship_repo_rows(main, head, update=update, claude_home=claude_home)
    known = {deploy_meta_normalize_name(one.get('name')) for one in repo_rows
             if one.get('name')}
    known.update(_ship_repo_dependency_names(main))
    known.update(deploy_meta_normalize_name(one) for one in known_names if one)
    installed_rows, roots = _ship_installed_rows(claude_home, known_names=known, with_roots=True)
    plugin_names = {deploy_meta_normalize_name(one.get('name'))
                    for one in installed_rows if one.get('plugin_copy')}
    package_place = deploy_place(main)
    package_git = Path(package_place['git_root'])
    for one in repo_rows:
        name = deploy_meta_normalize_name(one.get('name'))
        subdirectory = one.get('subdirectory')
        if not subdirectory:
            plugin_copy = name in plugin_names
        else:
            plugin_manifest = package_git / subdirectory / '.claude-plugin' / 'plugin.json'
            plugin_copy = name in plugin_names and plugin_manifest.is_file()
        one['plugin_copy'] = bool(plugin_copy)
    # The installed copy of this repository still pins its OLD libraries: the released one decides.
    # A package that is a plugin or a tools member keeps the version of its own release.
    released = {deploy_meta_normalize_name(one.get('name')) for one in installed_rows
                if one.get('plugin_copy') or one.get('subdirectory')}
    repo_names = {deploy_meta_normalize_name(one.get('name')) for one in repo_rows}
    repo_roots = _ship_repo_roots(main)
    libraries = [one for one in _ship_add_git_libraries(repo_rows, repo_roots)
                 if deploy_meta_normalize_name(one['name']) not in released | repo_names]
    rows = _ship_release_merge(installed_rows, [*libraries, *repo_rows])
    roots.update(repo_roots)
    return _ship_add_git_libraries(rows, roots)


def _ship_pin_same_commit(rev, head):
    """Whether a pinned revision names the same commit as the shipped head."""
    left, right = str(rev or '').strip().lower(), str(head or '').strip().lower()
    if not left or not right:
        return False
    if left == right:
        return True
    if len(left) >= 7 and right.startswith(left):
        return True
    return len(right) >= 7 and left.startswith(right)


def _ship_pinned_consumer_conflicts(main, head, roots, packages=()):
    """Installed packages of the release that pin `main` at another revision.

    Reads each installed package root's `pyproject.toml` and `requirements-pinned.txt`
    through the same pin reader the consumer pin step uses. The shipping checkout is not
    a consumer of itself, so its own root and subdirectory are skipped.

    A plugin (the core is one) is installed on its own and its extensions declare the versions
    they work with, so their pins never hold it back: only a library that enters the environment
    through the pin of a consumer can be held.
    """
    from clacoto.deploy_.deploy_ship_pins import _ship_pin_revs
    if not main or (Path(main) / '.claude-plugin' / 'plugin.json').is_file():
        return []
    urls = deploy_remote_repo_urls(main)
    if not urls:
        return []
    by_name = {deploy_meta_normalize_name(one.get('name')): one
               for one in packages if isinstance(one, dict) and one.get('name')}
    try:
        main_path = Path(main).resolve()
    except OSError:
        main_path = Path(main)
    conflicts = []
    for key, root in sorted((roots or {}).items()):
        path = Path(root)
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved == main_path or main_path in resolved.parents:
            continue
        if not path.is_dir():
            continue
        revs, old = _ship_pin_revs(path, urls)
        if not revs:
            continue
        bad = [rev for rev in revs if not _ship_pin_same_commit(rev, head)]
        if not bad:
            continue
        row = by_name.get(key) or {}
        conflicts.append({
            'consumer': str(row.get('name') or key),
            'rev': bad[0],
            'pins': old,
            'root': str(path),
        })
    return conflicts


def _ship_pinned_library_line(main, head, conflicts):
    """One plain line naming who pins the shipped library and what releases it live."""
    library = Path(main).name
    for row in _ship_repo_rows(main, head):
        if not row.get('subdirectory') and row.get('name'):
            library = str(row['name'])
            break
    told, consumers = [], []
    for one in conflicts:
        name = str(one.get('consumer') or '')
        rev = str(one.get('rev') or '')
        phrase = f'{name} pins {library} at {rev}'
        if phrase not in told:
            told.append(phrase)
        if name and name not in consumers:
            consumers.append(name)
    who = ', '.join(consumers)
    return (f'{"; ".join(told)}; the release of {who} brings {library} live '
            f'(shipped {head})')


def _ship_repo_rows(main, head, update=False, claude_home=None):
    """The package rows of the repository: each declared pyproject, its subdirectory marked."""
    rows = []
    if not main:
        return rows
    root = Path(main)
    place = deploy_place(root)
    git_root = Path(place['git_root'])
    try:
        remote = git_command_ask(git_root, 'remote', 'get-url', 'origin') or ''
    except Exception:                                # noqa: BLE001 — source may be a local path
        remote = ''
    for pyproject in deploy_meta_pyprojects(root):
        try:
            with open(pyproject, 'rb') as handle:
                data = tomllib.load(handle)
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as bad:
            raise RuntimeError(f'cannot read package metadata {pyproject}: {bad}') from bad
        project = data.get('project') if isinstance(data, dict) else None
        if not isinstance(project, dict):
            continue
        name = str(project.get('name') or '').strip()
        if not name:
            continue
        commit = str(head or '').strip()
        if not commit and update:
            package = pyproject.parent
            try:
                commit = str(deploy_plugin_installed_info(package, claude_home).get('commit') or '')
            except Exception:                        # noqa: BLE001 — fall back to an empty commit
                commit = ''
        row = {'name': name, 'version': str(project.get('version') or '').strip(),
               'source': remote or str(git_root), 'commit': commit}
        try:
            relative = pyproject.parent.resolve().relative_to(git_root.resolve()).as_posix()
        except (ValueError, OSError):
            relative = '.'
        if relative != '.':
            row['subdirectory'] = relative
        rows.append(row)
    return rows

def _ship_live_commit(data_dir, main, claude_home=None) -> str:
    """The commit of this repository the machine runs now, '' when it runs none.

    The live release list answers; a machine from before the lists answers by its plugin registry.
    """
    place = deploy_place(main)
    package_name = place['name']
    own = [one for one in _ship_repo_rows(main, '')
           if deploy_meta_normalize_name(one.get('name')) == deploy_meta_normalize_name(package_name)]
    if not own:
        own = [one for one in _ship_repo_rows(main, '') if not one.get('subdirectory')]
    if not own:
        return ''
    name = deploy_meta_normalize_name(own[0]['name'])
    stamp = _ship_current_list_stamp(data_dir)
    current = _ship_read_release(
        Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json') if stamp else None
    listed = (current or {}).get('packages') or []
    for row in listed or _ship_installed_rows(claude_home, known_names=[name]):
        if isinstance(row, dict) and deploy_meta_normalize_name(row.get('name')) == name:
            return str(row.get('commit') or '')
    return ''


def _ship_installed_rows(claude_home=None, known_names=(), with_roots=False):
    entries, roots = _ship_registry_entries(claude_home, known_names=known_names)
    rows = _ship_add_git_libraries([one['row'] for one in entries], roots)
    return (rows, roots) if with_roots else rows


def _ship_registry_entries(claude_home=None, known_names=()):
    home = Path(claude_home) if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    try:
        registry = deploy_plugin_registry_file(home)
    except Exception as bad:                         # noqa: BLE001 — a registry read failure must refuse
        raise RuntimeError(f'cannot find the installed plugin registry: {bad}') from bad
    if registry is None:
        return [], {}
    try:
        with open(registry, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as bad:
        raise RuntimeError(f'cannot read the installed plugin registry {registry}: {bad}') from bad
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        raise RuntimeError(f'installed plugin registry {registry} has no plugins table')
    marketplaces = _ship_marketplaces(home)
    known = {deploy_meta_normalize_name(one) for one in known_names if one}
    entries, roots = [], {}
    for key in sorted(plugins):
        raw_entries = plugins[key]
        if isinstance(raw_entries, dict):
            raw_entries = [raw_entries]
        if not isinstance(raw_entries, list):
            continue
        for entry in raw_entries:
            if not isinstance(entry, dict):
                continue
            install = str(entry.get('installPath') or '').strip()
            install_root = Path(install) if install else None
            root, row_subdirectory, project, tool_project = _ship_installed_package(
                install_root, key, known)
            # An installed copy holds the package alone: where it stands in its repository is known
            # only to the marketplace it came from. Without it the package is looked for at the root.
            row_subdirectory = row_subdirectory or _ship_marketplace_subdirectory(key, marketplaces)
            name = str(project.get('name') or '').strip()
            version = str(project.get('version') or '').strip()
            if not name and root is not None:
                try:
                    with open(root / '.claude-plugin' / 'plugin.json', encoding='utf-8') as handle:
                        meta = json.load(handle)
                    if isinstance(meta, dict):
                        name = str(meta.get('name') or '').strip()
                        version = str(meta.get('version') or version).strip()
                except (OSError, ValueError):
                    pass
            if not name:
                name = str(key).split('@', 1)[0]
                version = str(entry.get('version') or '').strip()
            if not name or (not project and
                            deploy_meta_normalize_name(name) not in known):
                continue
            commit = str(entry.get('gitCommitSha') or '').strip()
            source = _ship_installed_source(home, key, install_root, marketplaces)
            if not commit:
                commit = deploy_git_head(root if root is not None else Path(source))
            row = {'name': name, 'version': version, 'source': source,
                   'commit': commit, 'plugin_copy': True}
            if row_subdirectory:
                row['subdirectory'] = row_subdirectory
            entries.append({'row': row, 'root': root, 'key': key, 'entry': entry})
            if root is not None:
                roots[deploy_meta_normalize_name(name)] = root
            if tool_project.get('name'):
                tools_subdirectory = 'clacoto-tools'
                if row_subdirectory:
                    tools_subdirectory = f'{row_subdirectory}/clacoto-tools'
                tool_row = {'name': str(tool_project['name']),
                            'version': str(tool_project.get('version') or ''),
                            'source': source, 'commit': commit,
                            'subdirectory': tools_subdirectory,
                            'plugin_copy': False}
                entries.append({'row': tool_row, 'root': root / 'clacoto-tools',
                                'key': key, 'entry': entry})
                roots[deploy_meta_normalize_name(tool_row['name'])] = root / 'clacoto-tools'
    return entries, roots


def _ship_installed_package(install_root, key, known):
    """Resolve an installed plugin to `(package root, subdirectory, project, tools project)`."""
    if install_root is None:
        return None, '', {}, {}
    place = deploy_place(install_root)
    package_root = Path(place['package_root'])
    if place['subdir']:
        project, tools = deploy_meta_project(package_root, tools=True)
        return package_root, place['subdir'], project, tools
    if (package_root / 'pyproject.toml').is_file() or \
            (package_root / '.claude-plugin' / 'plugin.json').is_file():
        project, tools = deploy_meta_project(package_root, tools=True)
        return package_root, '', project, tools
    plugin_name = str(key).split('@', 1)[0]
    subdirectory = _ship_installed_subdirectory(package_root, plugin_name)
    if not subdirectory:
        guess = package_root / plugin_name
        if (guess / 'pyproject.toml').is_file() or \
                (guess / '.claude-plugin' / 'plugin.json').is_file():
            subdirectory = plugin_name
    if not subdirectory:
        return package_root, '', {}, {}
    package = package_root / subdirectory
    project, tools = deploy_meta_project(package, tools=True)
    return package, subdirectory, project, tools


def _ship_installed_subdirectory(root, plugin_name):
    """The marketplace source subdirectory for `plugin_name` under a git-root install."""
    marketplace = deploy_place_marketplace(root)
    if marketplace is None:
        return ''
    try:
        data = json.loads(marketplace.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    entries = data.get('plugins') if isinstance(data, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or str(entry.get('name') or '') != plugin_name:
            continue
        source = str(entry.get('source') or '').strip().replace('\\', '/').rstrip('/')
        if source.startswith('./'):
            source = source[2:]
        if source and source not in ('.', '') and '://' not in source:
            return source
    return ''


def _ship_marketplace_subdirectory(key, marketplaces):
    """The folder of an installed plugin in the repository of its marketplace, '' at the root."""
    plugin_name, _, marketplace = str(key).partition('@')
    one = marketplaces.get(marketplace) if isinstance(marketplaces, dict) else None
    location = str(one.get('installLocation') or '').strip() if isinstance(one, dict) else ''
    return _ship_installed_subdirectory(Path(location).expanduser(), plugin_name) if location else ''


def _ship_marketplaces(home):
    try:
        with open(Path(home) / 'plugins' / 'known_marketplaces.json', encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _ship_installed_source(home, key, root, marketplaces):
    if root is not None:
        remote = deploy_git_source(root)
        if remote:
            return remote
    marketplace = str(key).split('@', 1)[1] if '@' in str(key) else ''
    one = marketplaces.get(marketplace) if isinstance(marketplaces, dict) else None
    if isinstance(one, dict):
        location = one.get('installLocation')
        source = one.get('source')
        if isinstance(source, dict):
            kind = str(source.get('source') or '')
            if kind == 'github' and source.get('repo'):
                return 'https://github.com/' + str(source['repo']).rstrip('/')
            if kind == 'git' and source.get('url'):
                return str(source['url'])
            if kind == 'directory' and source.get('path'):
                path = Path(str(source['path'])).expanduser()
                return deploy_git_source(path) or str(path)
        if location:
            path = Path(str(location)).expanduser()
            remote = deploy_git_source(path)
            if remote:
                return remote
    return str(root) if root is not None else ''


def _ship_repo_dependency_names(main):
    names = set()
    if not main:
        return names
    for pyproject in deploy_meta_pyprojects(Path(main)):
        try:
            with open(pyproject, 'rb') as handle:
                data = tomllib.load(handle)
        except (OSError, ValueError):
            continue
        project = data.get('project') if isinstance(data, dict) else None
        deps = project.get('dependencies') if isinstance(project, dict) else None
        for one in deps if isinstance(deps, list) else []:
            name = re.split(r'[\s<>=!~;\[@]', str(one).strip(), maxsplit=1)[0]
            if name:
                names.add(deploy_meta_normalize_name(name))
    return names


def _ship_repo_roots(main):
    roots = {}
    if not main:
        return roots
    for pyproject in deploy_meta_pyprojects(Path(main)):
        try:
            with open(pyproject, 'rb') as handle:
                data = tomllib.load(handle)
        except (OSError, ValueError):
            continue
        project = data.get('project') if isinstance(data, dict) else None
        if isinstance(project, dict) and project.get('name'):
            roots[deploy_meta_normalize_name(project['name'])] = pyproject.parent
    return roots


def _ship_add_git_libraries(rows, roots):
    by_name = {deploy_meta_normalize_name(one.get('name')): dict(one)
               for one in rows if isinstance(one, dict) and one.get('name')}
    for name in list(by_name):
        root = roots.get(name)
        if root is None or not (Path(root) / 'pyproject.toml').is_file():
            continue
        try:
            with open(Path(root) / 'pyproject.toml', 'rb') as handle:
                data = tomllib.load(handle)
        except (OSError, ValueError):
            continue
        sources = (data.get('tool') or {}).get('uv', {}).get('sources') \
            if isinstance(data, dict) else None
        if isinstance(sources, dict):
            for library, source in sorted(sources.items()):
                git = str((source or {}).get('git') or '').strip() \
                    if isinstance(source, dict) else ''
                rev = str((source or {}).get('rev') or '').strip() \
                    if isinstance(source, dict) else ''
                key = deploy_meta_normalize_name(library)
                if git and rev and key not in by_name:
                    by_name[key] = {
                        'name': str(library), 'source': git, 'commit': rev,
                        'version': _ship_locked_library_version(Path(root), library, git, rev),
                        'plugin_copy': False}
        pinned = Path(root) / 'requirements-pinned.txt'
        for line in _ship_pinned_lines(pinned):
            match = re.match(r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*@\s*'
                             r'git\+(?P<url>[^\s@]+?)@(?P<rev>[0-9a-fA-F]{40,64})(?:#.*)?$', line)
            if not match:
                continue
            key = deploy_meta_normalize_name(match.group(1))
            if key not in by_name:
                by_name[key] = {
                    'name': match.group(1), 'source': match.group('url'), 'commit': match.group('rev'),
                    'version': _ship_locked_library_version(
                        Path(root), match.group(1), match.group('url'), match.group('rev')),
                    'plugin_copy': False}
    return [by_name[name] for name in sorted(by_name)]


def _ship_locked_library_version(root, name, git, rev):
    try:
        with open(Path(root) / 'uv.lock', 'rb') as handle:
            data = tomllib.load(handle)
    except (OSError, ValueError):
        data = {}
    packages = data.get('package') if isinstance(data, dict) else None
    if isinstance(packages, list):
        for one in packages:
            if not isinstance(one, dict) or \
                    deploy_meta_normalize_name(one.get('name')) != \
                    deploy_meta_normalize_name(name):
                continue
            source = one.get('source')
            if isinstance(source, dict) and rev and (
                    rev in str(source.get('git') or '') or rev == str(source.get('rev') or '')):
                if one.get('version'):
                    return str(one['version'])
    return ''


def _ship_release_locked(packages, roots):
    package_names = {deploy_meta_normalize_name(one.get('name'))
                     for one in packages if one.get('name')}
    origins, any_root = {}, False
    for name, root in sorted(roots.items()):
        path = Path(root) / 'requirements-pinned.txt'
        if not path.is_file():
            continue
        any_root = True
        for line in _ship_pinned_lines(path):
            requirement = _ship_requirement(line)
            if requirement is None:
                continue
            req_name, version, marker_ok = requirement
            if not marker_ok or not req_name or not version or req_name in package_names:
                continue
            origins.setdefault(req_name, {}).setdefault(version, set()).add(name)
    locked, conflicts = {}, []
    for name in sorted(origins):
        versions = origins[name]
        if len(versions) > 1:
            conflicts.append('; '.join(
                f'{", ".join(sorted(origins[name][version]))} requires {name}=={version}'
                for version in sorted(versions)))
            continue
        locked[name] = next(iter(versions))
    return locked, conflicts, any_root


def _ship_pinned_lines(path):
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith(('#', '-'))]


def _ship_requirement(line):
    text = str(line).split(' #', 1)[0].strip()
    if not text or '@' in text:
        return None
    try:
        req = Requirement(text)
    except Exception:                                # noqa: BLE001 — a malformed line is not a pin
        return None
    if req.url or (req.marker is not None and not req.marker.evaluate(default_environment())):
        return None
    version = next((spec.version for spec in req.specifier if spec.operator in ('==', '===')), '')
    return deploy_meta_normalize_name(req.name), version, True


def _ship_release_merge(base_packages, target_rows):
    """One row per package, keyed by the one normalised name; the target row wins.

    `my_ext` and `my-ext` are the same package (PEP 503): both spellings land on one key,
    so the list never carries a package twice.
    """
    by_name = {}
    for one in base_packages:
        if isinstance(one, dict) and one.get('name'):
            by_name[deploy_meta_normalize_name(one['name'])] = dict(one)
    for one in target_rows:
        if isinstance(one, dict) and one.get('name'):
            by_name[deploy_meta_normalize_name(one['name'])] = dict(one)
    return [by_name[name] for name in sorted(by_name)]


def _ship_core_version(packages):
    for one in packages:
        if str(one.get('name') or '').strip().lower().replace('_', '-') == 'clacoto':
            return str(one.get('version') or '')
    return str((packages[0] if packages else {}).get('version') or '')


def _ship_release_stamp(packages, locked, core_version):
    canonical = json.dumps({'packages': packages, 'locked': locked}, sort_keys=True,
                           separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    return f'{core_version}@{hashlib.sha256(canonical).hexdigest()}'


def _ship_package_roots(main):
    roots = [Path(main)] if main else []
    try:
        roots.extend(Path(one) for one in deploy_dependent_roots())
    except Exception:                                # noqa: BLE001 — discovery is best effort
        pass
    out, seen = [], set()
    for root in roots:
        try:
            key = str(root.resolve())
        except OSError:
            key = str(root)
        if key not in seen and root.is_dir():
            seen.add(key)
            out.append(root)
    return out


def _ship_check_ranges(roots, packages):
    versions = {deploy_meta_normalize_name(one.get('name')): str(one.get('version') or '')
                for one in packages if deploy_meta_normalize_name(one.get('name'))}
    for root in roots:
        for pyproject in deploy_meta_pyprojects(Path(root)):
            try:
                with open(pyproject, 'rb') as handle:
                    data = tomllib.load(handle)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as bad:
                return f'cannot read {pyproject} for the dependency range check: {bad}'
            project = data.get('project') if isinstance(data, dict) else None
            if not isinstance(project, dict):
                continue
            requirements = list(project.get('dependencies') or [])
            optional = project.get('optional-dependencies')
            if isinstance(optional, dict):
                for group in optional.values():
                    requirements.extend(group or [])
            groups = data.get('dependency-groups')
            if isinstance(groups, dict):
                for group in groups.values():
                    if isinstance(group, list):
                        requirements.extend(one for one in group if isinstance(one, str))
            for requirement in requirements:
                if not isinstance(requirement, str):
                    continue
                match = re.match(
                    r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*([^;]*?)(?:\s*;.*)?$',
                    requirement)
                if not match:
                    continue
                name = deploy_meta_normalize_name(match.group(1))
                spec = (match.group(2) or '').strip()
                if name in versions and spec and not _ship_version_matches(versions[name], spec):
                    floor_higher = False
                    try:
                        current = Version(versions[name])
                        for one_spec in SpecifierSet(spec):
                            if one_spec.operator == '>' and current <= Version(one_spec.version):
                                floor_higher = True
                            elif one_spec.operator == '>=' and current < Version(one_spec.version):
                                floor_higher = True
                            elif one_spec.operator in ('==', '===') and \
                                    current != Version(one_spec.version) and \
                                    current < Version(one_spec.version):
                                floor_higher = True
                    except Exception:                # noqa: BLE001 — malformed spec is not a floor
                        floor_higher = False
                    provider = ''
                    if floor_higher:
                        for row in packages:
                            if deploy_meta_normalize_name(row.get('name')) != name:
                                continue
                            source = str(row.get('source') or '').split('#', 1)[0].rstrip('/')
                            provider = Path(source).name
                            if provider.endswith('.git'):
                                provider = provider[:-4]
                            if re.fullmatch(r'[0-9a-fA-F]{7,64}', provider):
                                provider = ''
                            break
                        provider = provider or name
                    if floor_higher:
                        return (f'dependency range excludes {name} {versions[name]}: '
                                f'{pyproject} requires {requirement!r}; release {provider} first, '
                                'before building anything')
                    return (f'dependency range excludes {name} {versions[name]}: '
                            f'{pyproject} requires {requirement!r}')
    return ''


def _ship_version_matches(version, spec):
    return Version(str(version)) in SpecifierSet(str(spec))


def _ship_release_lock_acquire(data_dir, main, res):
    """Take the release lock on the data directory itself; `ship.lock` only carries the holder.

    `flock` locks the open file, not the path: deleting `ship.lock` mid-release would let
    a second release open a fresh inode and take a second lock beside the first. The
    directory cannot be deleted by accident, so its flock survives any edit of the file.
    Returns `(handle, path)`: handle is `(directory_fd, lock_file)` while held.
    """
    return claude_plugin_release_lock_acquire(data_dir, {
        'pid': os.getpid(), 'user': os.environ.get('USER', ''),
        'started': int(time.time()), 'repo': str(main or ''),
        'argv': ' '.join(sys.argv)})


def _ship_release_lock_still(handle, path):
    """'' while the directory flock is still held; a reason when another release took it."""
    return claude_plugin_release_lock_still(handle, path)


def _ship_lock_release(handle):
    claude_plugin_release_lock_release(handle)


def _ship_previous_live_stamp(data_dir, stamp):
    """The newest earlier release stamped live, or '' when none is found."""
    directory = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
    try:
        files = [one for one in directory.glob('*.json') if one.is_file()]
    except OSError:
        return ''
    files.sort(key=lambda one: one.stat().st_mtime, reverse=True)
    for path in files:
        got = _ship_read_release(path)
        if not got or got.get('stamp') == stamp:
            continue
        if str(got.get('result') or '') == 'live':
            return str(got.get('stamp') or path.stem)
    return ''


def _ship_after_mark(data_dir, payload, step):
    """Record one finished after-switch step on the release list, so a resume skips only it."""
    if not isinstance(payload, dict) or not payload.get('stamp'):
        return
    progress = payload.get('after_switch')
    if not isinstance(progress, dict):
        progress = {}
        payload['after_switch'] = progress
    if progress.get(step) is True:
        return
    progress[step] = True
    _ship_write_release(data_dir, payload)


def _ship_release_event(main, action, payload, previous, result, steps=()):
    """One `deploy.release` row per package of a finished ship action: switch or rollback.

    Search: journal deploy release event, switch rollback release row, no-op switch event.

    `previous` is the previous release payload (or None); version_from is the same package
    there, '' when there is no previous release. A payload without packages writes nothing.
    `steps` are the step rows of this run: their seconds stand in every row as one sum; the landing
    has a record of its own.

    The journal row is always written for the statistics readers. A switch whose
    version_from equals version_to changed nothing and writes no page event; the page
    suppresses that old row and `tool_stats_plugins` still reads it.
    """
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    from clacoto.event_.event_core import event_core_note
    previous_packages = {str(one.get('name') or ''): str(one.get('version') or '')
                         for one in ((previous or {}).get('packages') or [])
                         if isinstance(one, dict)}
    seconds = round(sum(float(one.get('sec') or 0) for one in steps if one.get('step') != 'integrate'), 2)
    for one in payload.get('packages') or []:
        if not isinstance(one, dict) or not one.get('name'):
            continue
        now = time.time()
        fact = {
            'repo': Path(main).name if main else '', 'action': action,
            'package': str(one['name']),
            'version_from': previous_packages.get(str(one['name']), ''),
            'version_to': str(one.get('version') or ''), 'result': result,
            **({'seconds': seconds} if seconds else {})}
        clacoto_journal_append('deploy.release', fact, cwd=str(main) if main else '', ts=now)
        if action == 'switch' and fact['version_from'] == fact['version_to']:
            continue
        event_core_note('deploy.release', fact, cwd=str(main) if main else '', t=now)
