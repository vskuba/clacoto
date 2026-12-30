"""Package, changelog and top-module readings shared by the package rules.

Search: release lint package declarations, changelog files, package pyprojects.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_place import deploy_place
from clacoto.deploy_.deploy_version import deploy_version_places
from clacoto_tools.file_.file_walk import file_walk
from pathlib import Path
import re
import tomllib
from clacoto.release_rule_.release_rule_env import DEPLOY_LINT_CHANGELOG_DIRS, DEPLOY_LINT_CHANGELOG_NAMES
from clacoto.release_rule_.release_rule_base import _lint_prune_source

def _lint_package_pyprojects(root):
    paths = [root / 'pyproject.toml', root / 'clacoto-tools' / 'pyproject.toml']
    try:
        for child in root.iterdir():
            if child.is_dir() and not child.name.startswith('.') \
                    and child.name not in ('clacoto-tools', 'docs', 'tests'):
                paths.append(child / 'pyproject.toml')
    except OSError:
        pass
    return sorted({path for path in paths if path.is_file()})

def _lint_package_records(points, suffix, attr):
    if not isinstance(points, dict):
        return False
    for value in points.values():
        if not isinstance(value, str):
            continue
        module, sep, name = value.partition(':')
        if sep and name == attr and module.endswith(suffix) \
                and len(module.split('.')) >= 3:
            return True
    return False

def _lint_package_commands(project):
    scripts = project.get('scripts')
    gui_scripts = project.get('gui-scripts')
    return bool(scripts) or bool(gui_scripts)

def _lint_package_writes_data(package_dir, name):
    package = deploy_meta_normalize_name(name)
    candidates = [package_dir / 'src' / package, package_dir / package]
    roots = [one for one in candidates if one.is_dir()]
    if not roots:
        return False
    for package_root in roots:
        for path in file_walk(package_root, suffixes=('.py',), prune=_lint_prune_source):
            if path.parent.name == 'settings_' and path.name == 'settings.py':
                return True
            try:
                text = path.read_text(encoding='utf-8')
            except OSError:
                continue
            if any(token in text for token in (
                    'config_setting_set', 'clacoto_journal_append',
                    'outcome_store_trusted_save', 'tool_usage_log',
                    'outcome_draft_note', '.clacoto/memory',
                    '.cache/clacoto/journal')):
                return True
    return False

def _lint_prune_changelog(path):
    name = Path(path).name
    return name in ('venvs',) or name.endswith('.egg-info')

def _lint_changelog_files(root):
    found = []
    for path in file_walk(root, prune=_lint_prune_changelog):
        relative = path.relative_to(root)
        in_changelog_dir = any(part.lower() in DEPLOY_LINT_CHANGELOG_DIRS
                               for part in relative.parts[:-1])
        upper = path.name.upper()
        if in_changelog_dir or any(upper.startswith(prefix)
                                   for prefix in DEPLOY_LINT_CHANGELOG_NAMES):
            if path.is_file():
                found.append(path)
    return found

def _lint_file_mentions(path, token):
    try:
        return bool(token.search(path.read_text(encoding='utf-8', errors='replace')))
    except OSError:
        return False

def _lint_changelog_target(changelog, root):
    for one in changelog:
        if one.parent == root:
            return one
    return changelog[0]

def _lint_packages(root):
    place = deploy_place(root)
    places = deploy_version_places(root)
    core_name, core_version = 'clacoto', ''
    tools_name, tools_version = 'clacoto-tools', ''
    for one in places:
        if one['package'] == 'core' and one['version'] and not core_version:
            core_version = one['version']
        elif one['package'] == 'tools' and one['version'] and not tools_version:
            tools_version = one['version']
    try:
        data = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
        project = data.get('project') if isinstance(data, dict) else None
        if isinstance(project, dict) and project.get('name'):
            core_name = str(project['name'])
    except (OSError, ValueError):
        pass
    try:
        data = tomllib.loads((root / 'clacoto-tools' / 'pyproject.toml')
                             .read_text(encoding='utf-8'))
        project = data.get('project') if isinstance(data, dict) else None
        if isinstance(project, dict) and project.get('name'):
            tools_name = str(project['name'])
    except (OSError, ValueError):
        pass
    core_pattern = (rf'{re.escape(place["tag_prefix"])}v(\d+\.\d+\.\d+)'
                    if place['subdir'] else
                    rf'(?:{re.escape(core_name)}-)?v(\d+\.\d+\.\d+)')
    out = [('core', core_name, core_version, core_pattern)]
    if tools_version:
        out.append(('tools', tools_name, tools_version,
                    rf'{re.escape(tools_name)}-v(\d+\.\d+\.\d+)'))
    return out
