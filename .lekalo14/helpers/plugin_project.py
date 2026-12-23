"""The project table of pyproject.toml, read without importing the checked package.

Search: plugin_project validator, check plugin_project, plugin_project helper
"""
import tomllib


def plugin_project(file):
    """Read the [project] table of pyproject.toml as a mapping; raise ValueError when absent.
    
    Search: plugin_project validator, check plugin_project, plugin_project helper
    """
    try:
        data = tomllib.loads(file.anywhere)
    except (tomllib.TOMLDecodeError, ValueError) as exc:
        raise ValueError(f'pyproject.toml is not TOML: {exc}') from None
    project = data.get('project')
    if not isinstance(project, dict):
        raise ValueError('pyproject.toml has no [project] table')
    return project
