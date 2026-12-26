"""Generation, unit directory and installed version readings for the machine rules.

Search: release lint generation, unit dir, installed versions, release lock.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_CURRENT_LINK, DEPLOY_SHIP_VENVS_DIR
from clacoto_tools.systemd_.systemd_service_record import SERVICE_RECORD_UNIT_DIR
from pathlib import Path
import json
import os
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto.release_rule_.release_part_base import _lint_finding

try:
    from claude_plugin.claude_plugin_release_lock import claude_plugin_release_lock_held
    from claude_plugin.claude_plugin_venv import _venv_process_generation
except ImportError:                                  # a checkout without the scripts floor on sys.path
    import sys
    _checkout = config_root_layer_checkout(__file__)
    _scripts = _checkout / 'scripts' if _checkout else None
    if _scripts is not None and _scripts.is_dir() and str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from claude_plugin.claude_plugin_release_lock import claude_plugin_release_lock_held
    from claude_plugin.claude_plugin_venv import _venv_process_generation

DEPLOY_LINT_UNIT_DIR_ENV = 'CLACOTO_SERVICE_UNIT_DIR'

DEPLOY_LINT_RUNTIME_ENV = 'CLACOTO_SERVICE_RUNTIME'

DEPLOY_LINT_RELEASE_LOCK = 'ship.lock'

DEPLOY_LINT_INTERMEDIATE = ('planned', 'built', 'checked')

DEPLOY_LINT_BOOTSTRAP_PACKAGES = ('pip', 'setuptools')

def _lint_claude_home(claude_home):
    if claude_home:
        return Path(claude_home).expanduser()
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude')).expanduser()

def _lint_unit_dir():
    explicit = os.environ.get(DEPLOY_LINT_UNIT_DIR_ENV, '').strip()
    if explicit:
        return Path(explicit).expanduser()
    return Path(os.path.expanduser(SERVICE_RECORD_UNIT_DIR))

def _lint_generation_findings(generation, stamp, link, require_list):
    found = []
    python = generation / 'bin' / 'python'
    if not python.is_file():
        found.append(_lint_finding(str(python), f'generation {stamp} has no bin/python',
                                   'rebuild the generation from its release list'))
    marker = generation / '.clacoto-plugin-stamp'
    try:
        marked = marker.read_text(encoding='utf-8').strip()
    except OSError:
        marked = ''
    if marked != stamp:
        found.append(_lint_finding(
            str(marker),
            f'generation {stamp} carries active stamp {marked!r}, not {stamp!r}',
            'finish the build or point the link at the stamped generation'))
    release = generation / '.clacoto-release.json'
    if not release.is_file():
        if require_list:
            found.append(_lint_finding(
                str(release), f'generation {stamp} has no release list',
                'build and switch a complete release generation'))
        return found
    try:
        payload = json.loads(release.read_text(encoding='utf-8'))
    except (OSError, ValueError) as bad:
        found.append(_lint_finding(str(release), f'generation release list is unreadable: {bad}',
                                   'rebuild the generation from a readable release list'))
        return found
    if not isinstance(payload, dict) or str(payload.get('stamp') or '') != stamp:
        found.append(_lint_finding(
            str(release),
            f'generation {stamp} carries a release list for '
            f'{payload.get("stamp") if isinstance(payload, dict) else "?"!r}',
            'point the link at the generation whose release list stamp matches'))
        return found
    if not payload.get('packages') or not isinstance(payload.get('locked'), dict):
        found.append(_lint_finding(
            str(release), f'generation {stamp} release list is incomplete',
            'build the generation from a complete release list'))
    return found

def _lint_installed_versions(python):
    venv = Path(python).parent.parent
    sites = list(venv.glob('lib/python*/site-packages')) + [venv / 'Lib' / 'site-packages']
    found = {}
    for site in sites:
        if not site.is_dir():
            continue
        for dist in site.glob('*.dist-info'):
            metadata = dist / 'METADATA'
            try:
                text = metadata.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            name = version = ''
            for line in text.splitlines():
                if not name and line.startswith('Name:'):
                    name = line.split(':', 1)[1].strip()
                elif not version and line.startswith('Version:'):
                    version = line.split(':', 1)[1].strip()
                if name and version:
                    break
            if name:
                found[deploy_meta_normalize_name(name)] = version
    return found

def _lint_current_generation_stamp(data):
    current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    try:
        if not current.is_symlink():
            return ''
        return Path(os.readlink(current)).name
    except OSError:
        return ''

def _lint_release_lock_held(data):
    """True while a release holds the lock on the data directory itself."""
    return claude_plugin_release_lock_held(data)
