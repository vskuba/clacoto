"""Where a package lives inside the git repository that carries it.

Search: package root in a repository, subdirectory of a plugin, package tag prefix,
marketplace manifest of a plugin, repository root and package root.

A single plugin repository keeps the package at the git root: its subdirectory is empty,
its tag prefix is empty and every rule sees the old shape. A repository carrying several
plugins has one package root per plugin, and every deploy rule must tell the two roots
apart without computing the subdirectory on its own.
Documentation: deploy_place
"""
import json
import tomllib
from pathlib import Path

DEPLOY_PLACE_PYPROJECT = 'pyproject.toml'
DEPLOY_PLACE_PLUGIN = '.claude-plugin/plugin.json'
DEPLOY_PLACE_MARKETPLACE = '.claude-plugin/marketplace.json'


def deploy_place(root) -> dict:
    """The git root, package root and identity of the plugin package at `root`.

    Search: package root of a plugin, git root and subdirectory, package tag prefix,
    marketplace plugin location, deploy place.

    `root` may name the package root or a directory inside it. A directory holding
    `pyproject.toml` or `.claude-plugin/plugin.json` is a package root; otherwise the
    git root holding such a marker is tried through the ancestors. A plain directory
    without git is its own root. `tag_prefix` is empty for a package at the git root,
    preserving the plain `v` tag and the core/clacoto-tools rules, and `<name>-` for a
    package in a subdirectory. At the git root the name is the checkout folder name, so
    branch, worktree and log names stay as before; in a subdirectory the name is the
    pyproject project name, then the plugin manifest name, then the folder name.

    Returns:
        dict: `{'git_root', 'package_root', 'subdir', 'name', 'tag_prefix'}`.
    """
    try:
        from clacoto_tools.config_.config_root import config_root_package  # noqa: PLC0415
        place = config_root_package(root)
    except ImportError:                  # an older universal layer keeps the local placement rule
        path = Path(root).resolve()
        git_root = _place_git_root(path)
        package_root = _place_package_root(path, git_root)
        place = {'git_root': git_root, 'package_root': package_root,
                 'subdir': _place_subdir(git_root, package_root)}
    git_root = Path(place['git_root'])
    package_root = Path(place['package_root'])
    subdir = place['subdir']
    name = _place_name(package_root, subdir)
    return {
        'git_root': git_root,
        'package_root': package_root,
        'subdir': subdir,
        'name': name,
        'tag_prefix': '' if not subdir else f'{name}-',
    }


def deploy_place_marketplace(place):
    """The marketplace manifest serving `place`: package root first, git root second.

    Search: marketplace manifest of a plugin, root marketplace of a repository,
    package marketplace path.

    Accepts a `deploy_place` mapping or any package root. A package root may carry its
    own `.claude-plugin/marketplace.json`; otherwise the git root's manifest serves it.
    The legacy root-level `marketplace.json` is kept for a package at the git root.
    Returns None when no manifest exists.
    """
    if not isinstance(place, dict):
        place = deploy_place(place)
    package = Path(place['package_root'])
    root = Path(place['git_root'])
    candidates = [package / DEPLOY_PLACE_MARKETPLACE]
    if not place['subdir']:
        candidates.append(package / 'marketplace.json')
    candidates.append(root / DEPLOY_PLACE_MARKETPLACE)
    if place['subdir']:
        candidates.append(root / 'marketplace.json')
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def deploy_place_relative(place, path) -> str:
    """A changed path relative to the package root; git-root files stay root-relative.

    Search: changed path relative to package root, package path normalization.

    The check path of a package in a subfolder is relative to its package root, so a
    file inside the subdirectory drops the leading subdirectory. A file outside the
    package (a root README or marketplace) keeps its git-relative path.
    """
    if not isinstance(place, dict):
        place = deploy_place(place)
    text = str(path).replace('\\', '/')
    subdir = place['subdir']
    if subdir and text.startswith(subdir + '/'):
        return text[len(subdir) + 1:]
    if subdir and text == subdir:
        return ''
    return text


def deploy_place_changed(place, changed) -> list:
    """The changed paths of one package, relative to its package root, in input order.

    Search: package changed paths relative, changed files of a plugin subfolder.
    """
    if not isinstance(place, dict):
        place = deploy_place(place)
    return [deploy_place_relative(place, one) for one in changed or ()
            if deploy_place_relative(place, one)]


def deploy_place_git_relative(place, path) -> str:
    """A package-relative path turned back into the git-root-relative path.

    Search: git relative path of a package file, prepend package subdirectory.
    """
    if not isinstance(place, dict):
        place = deploy_place(place)
    text = str(path).replace('\\', '/')
    if not place['subdir'] or not text or text.startswith('../'):
        return text
    return f"{place['subdir']}/{text}"


def _place_git_root(path: Path) -> Path:
    """The git root around `path`, else `path` itself when git cannot answer."""
    from clacoto_tools.config_.config_root import config_root_git  # noqa: PLC0415
    answer = config_root_git(str(path), 'rev-parse', '--show-toplevel')
    return Path(answer).resolve() if answer else path


def _place_has_package(path: Path) -> bool:
    """Whether `path` carries the packaging or plugin manifest marker."""
    return (path / DEPLOY_PLACE_PYPROJECT).is_file() or (path / DEPLOY_PLACE_PLUGIN).is_file()


def _place_package_root(path: Path, git_root: Path) -> Path:
    """The nearest package root between `path` and the git root, else `path`."""
    if _place_has_package(path):
        return path
    candidate = path
    while candidate != git_root and candidate.parent != candidate:
        candidate = candidate.parent
        if _place_has_package(candidate):
            return candidate
    if _place_has_package(git_root):
        return git_root
    return path


def _place_subdir(git_root: Path, package_root: Path) -> str:
    """The package root relative to the git root, '' when they are the same folder."""
    try:
        relative = package_root.relative_to(git_root)
    except ValueError:
        return ''
    text = relative.as_posix()
    return '' if text == '.' else text


def _place_name(package_root: Path, subdir: str) -> str:
    """The package name: folder at the git root; project, plugin, folder in a subfolder."""
    if not subdir:
        return package_root.name
    try:
        data = tomllib.loads((package_root / DEPLOY_PLACE_PYPROJECT).read_text(encoding='utf-8'))
        name = str((data.get('project') or {}).get('name') or '').strip()
        if name:
            return name
    except (OSError, ValueError):
        pass
    try:
        data = json.loads((package_root / DEPLOY_PLACE_PLUGIN).read_text(encoding='utf-8'))
        name = str((data if isinstance(data, dict) else {}).get('name') or '').strip()
        if name:
            return name
    except (OSError, ValueError):
        pass
    return package_root.name
