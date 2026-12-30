"""Project metadata the deploy tools share: layer src, fills, numbers, names, pyprojects.

Search: layer src holder, profile command fill tokens, non-negative profile number, normalize
package name, repo pyproject files, project dict from pyproject, deploy meta helper.
Documentation: deploy_integrate
`deploy_meta` is the project-metadata vocabulary the landing, ship and release code share:
where the running `clacoto` package lives, the profile command tokens, a safe number, a
normalized package name and the pyproject files / project dicts of a checkout.
"""
import tomllib
from pathlib import Path

from clacoto.deploy_.deploy_place import deploy_place
from clacoto.project.project_setup import project_setup_python



def deploy_meta_layer_src() -> str:
    """The holder of the `clacoto` package that runs this code — the layer's src.

Search: shared deploy helper layer src, shared deploy deploy_meta_layer_src."""
    return str(Path(__file__).resolve().parents[1].parent)

def deploy_meta_fill(main, worktree=None):
    """The profile command tokens, the same vocabulary the integration loop fills.

Search: shared deploy helper fill, shared deploy deploy_meta_fill."""
    return {'python': project_setup_python(str(main)), 'repo': str(main),
            'worktree': str(worktree if worktree is not None else main),
            'layer_src': deploy_meta_layer_src()}

def deploy_meta_number(value, default):
    """A non-negative profile number, else the default — a broken value never crashes a run.

Search: shared deploy helper number, shared deploy deploy_meta_number."""
    try:
        got = float(value)
    except (TypeError, ValueError):
        return default
    return got if got >= 0 else default

def deploy_meta_normalize_name(name):
    """PEP 503-ish package name for matching release rows to requirements.

Search: shared deploy helper normalize name, shared deploy deploy_meta_normalize_name."""
    return str(name or '').strip().lower().replace('_', '-').replace('.', '-')

def deploy_meta_pyprojects(root):
    """The package's pyproject files, including its monorepo tools member.

Search: shared deploy helper pyprojects, shared deploy deploy_meta_pyprojects.

    A package at the git root keeps the root and `clacoto-tools` shape. A package in a
    subdirectory resolves its own pyproject under the package root; a git root without
    its own pyproject and carrying several child packages lists those packages' files.
    """
    place = deploy_place(root)
    package = Path(place['package_root'])
    paths = [package / 'pyproject.toml', package / 'clacoto-tools' / 'pyproject.toml']
    if place['subdir'] or (package / 'pyproject.toml').is_file():
        return [one for one in paths if one.is_file()]
    try:
        children = sorted(child for child in package.iterdir()
                          if child.is_dir() and not child.name.startswith('.')
                          and child.name not in ('docs', 'tests', 'clacoto-tools'))
    except OSError:
        children = []
    for child in children:
        paths.extend([child / 'pyproject.toml', child / 'clacoto-tools' / 'pyproject.toml'])
    return sorted({one for one in paths if one.is_file()})

def deploy_meta_project(root, tools=False):
    """`(project dict, tools project dict)` from one installed plugin root.

Search: shared deploy helper project, shared deploy deploy_meta_project."""
    place = deploy_place(root)
    package = Path(place['package_root'])
    project = {}
    try:
        with open(package / 'pyproject.toml', 'rb') as handle:
            data = tomllib.load(handle)
        if isinstance(data.get('project'), dict):
            project = data['project']
    except (OSError, ValueError):
        pass
    tool_project = {}
    if tools:
        try:
            with open(package / 'clacoto-tools' / 'pyproject.toml', 'rb') as handle:
                data = tomllib.load(handle)
            if isinstance(data.get('project'), dict):
                tool_project = data['project']
        except (OSError, ValueError):
            pass
    return project, tool_project
