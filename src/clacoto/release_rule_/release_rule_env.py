"""Environment path checks shared by the runtime-paths rule and the machine rules.

Search: release lint environment paths, venvs current, legacy wrapper, plugin data.
Documentation: deploy_lint
"""
from clacoto_tools.file_.file_walk import file_walk
from pathlib import Path
import ast
import re
from clacoto.release_rule_.release_rule_base import _lint_prune_source, _lint_relative

DEPLOY_LINT_ENV_REF = re.compile(
    r'(?P<env>(?:[^\s"\'`;|&]+/)?'
    r'(?:venvs/[A-Za-z0-9][A-Za-z0-9_.@-]*'
    r'|\.?venv/(?:bin|lib|lib64)(?:/[^\s"\'`;|&]+)?))')

DEPLOY_LINT_GIT_REF = re.compile(r'git\+(?P<url>[^\s#]+?)(?:@(?P<rev>[^\s#]+))?(?:#.*)?$')

DEPLOY_LINT_CHANGELOG_NAMES = ('CHANGELOG', 'CHANGES', 'HISTORY', 'NEWS', 'RELEASES')

DEPLOY_LINT_CHANGELOG_DIRS = ('changelog', 'changelogs', 'releases', 'release-notes')

DEPLOY_LINT_LEGACY_FALLBACK = 'venv/bin/python'

DEPLOY_LINT_LEGACY_FALLBACK_REASON = (
    'docs/rule/deploy_env.md sections 2-3 require the legacy plugin venv/bin/python wrapper '
    'fallback in launchers because it dispatches to the current generation')

DEPLOY_LINT_PLUGIN_DATA_MARKERS = (
    'plugins/data/', 'CLAUDE_PLUGIN_DATA', '$data/', '${data}/', '$base/', '${base}/')

def _lint_env_value(raw):
    value = str(raw or '').strip('\'"`').rstrip('),}')
    if '=' in value and not value.startswith('='):
        value = value.rsplit('=', 1)[1]
    return value.strip('\'"`')

def _lint_env_parts(value):
    return [part for part in str(value or '').replace('\\', '/').split('/') if part]

def _lint_env_is_current(value):
    clean = str(value or '').rstrip('/')
    return clean == 'venvs/current' or clean.endswith('/venvs/current')

def _lint_env_is_legacy_wrapper(value):
    text = str(value or '')
    if text == DEPLOY_LINT_LEGACY_FALLBACK or text.endswith('/' + DEPLOY_LINT_LEGACY_FALLBACK):
        return True
    return bool(re.search(r'(?:^|/)venv/bin/python3(?:\.[0-9]+)?$', text))

def _lint_env_is_plugin_data(value):
    text = str(value or '')
    return any(marker in text for marker in DEPLOY_LINT_PLUGIN_DATA_MARKERS)

def _lint_env_is_home(value):
    text = str(value or '')
    if text.startswith(('~/', '$HOME/', '${HOME}/', '/root/')):
        return True
    if re.match(r'^/(?:home|Users)/[^/]+/', text):
        return True
    home = str(Path.home().expanduser()).rstrip('/')
    return bool(home) and (text == home or text.startswith(home + '/'))

def _lint_env_is_runtime(value):
    if '.venv' in _lint_env_parts(value):
        return False
    return _lint_env_is_plugin_data(value) or _lint_env_is_home(value)

def _lint_env_references(text):
    out = []
    for match in DEPLOY_LINT_ENV_REF.finditer(str(text or '')):
        env = match.group('env').strip('\'"`').rstrip('),}')
        if _lint_env_is_current(_lint_env_value(env)):
            continue
        out.append(env)
    return out

def _lint_runtime_env_references(text, kind):
    out = []
    for match in DEPLOY_LINT_ENV_REF.finditer(str(text or '')):
        env = match.group('env').strip('\'"`').rstrip('),}')
        value = _lint_env_value(env)
        if _lint_env_is_current(value) or not _lint_env_is_runtime(value):
            continue
        if (kind == 'script' and _lint_env_is_legacy_wrapper(value)
                and _lint_env_is_plugin_data(value)):
            continue
        out.append(env)
    return out

def _lint_runtime_files(root):
    found = []
    for path in file_walk(root, prune=_lint_prune_source):
        relative = _lint_relative(root, path)
        if path.name.endswith(('_test.py', '.pyc')):
            continue
        low = path.name.lower()
        if low.endswith(('.service', '.timer', '.service.tmpl', '.timer.tmpl')):
            found.append(path)
        elif low.endswith(('.sh', '.bash')):
            found.append(path)
        elif any(part in ('bin', 'scripts') for part in Path(relative).parts):
            try:
                head = path.read_bytes()[:2]
            except OSError:
                continue
            if head == b'#!':
                found.append(path)
    return sorted(set(found))

def _lint_setting_files(root):
    return [path for path in file_walk(root, suffixes=('.py',), prune=_lint_prune_source)
            if path.name == 'settings.py' and path.parent.name == 'settings_']

def _lint_setting_defaults(path):
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError):
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else \
            func.attr if isinstance(func, ast.Attribute) else ''
        if name != 'ConfigSetting':
            continue
        fields = {}
        for keyword in node.keywords:
            if keyword.arg in ('key', 'default'):
                try:
                    fields[keyword.arg] = ast.literal_eval(keyword.value)
                except (ValueError, SyntaxError):
                    continue
        default = fields.get('default')
        if isinstance(default, str):
            found.append((str(fields.get('key') or '<unknown>'), default, node.lineno))
    return found
