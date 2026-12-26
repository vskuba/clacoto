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
    """The repo's pyproject files, including the monorepo tools member.

Search: shared deploy helper pyprojects, shared deploy deploy_meta_pyprojects."""
    return [one for one in (Path(root) / 'pyproject.toml', Path(root) / 'clacoto-tools' / 'pyproject.toml')
            if one.is_file()]

def deploy_meta_project(root, tools=False):
    """`(project dict, tools project dict)` from one installed plugin root.

Search: shared deploy helper project, shared deploy deploy_meta_project."""
    project = {}
    try:
        with open(Path(root) / 'pyproject.toml', 'rb') as handle:
            data = tomllib.load(handle)
        if isinstance(data.get('project'), dict):
            project = data['project']
    except (OSError, ValueError):
        pass
    tool_project = {}
    if tools:
        try:
            with open(Path(root) / 'clacoto-tools' / 'pyproject.toml', 'rb') as handle:
                data = tomllib.load(handle)
            if isinstance(data.get('project'), dict):
                tool_project = data['project']
        except (OSError, ValueError):
            pass
    return project, tool_project
