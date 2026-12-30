"""
Plugin consistency for any Claude Code plugin repo: manifests parse and agree, every hook entry
points at a file that exists, every entry-looking hook file is wired in, skills carry frontmatter,
a versioned plugin that changed its hooks/skills/scripts bumps its version — and the copy installed
under `~/.claude` is not a stale commit of this repo.

Two halves, two callers:

- `deploy_plugin_manifest_check()` is the static half — `deploy_precheck` runs it as the `plugin`
  check before a deploy. It reads the repo only (`.claude-plugin/`, `hooks/`, `skills/`) and needs
  no machine state; the version-bump half asks git for the changed files and the upstream version.
- `deploy_plugin_installed_stale()` is the machine half — `deploy_smoke` runs it as the
  `plugin_installed` probe. It reads `installed_plugins.json` under the Claude home (read-only) and
  compares the installed commit against this repo's HEAD and upstream. The day an add-on's command ran from a
  stale plugin copy went unnoticed for a day because nothing ever compared the two; this does.

The check applies to any repo with a `.claude-plugin/plugin.json` — the layer itself is just the
first one. A repo without the manifest gets a note, not a finding.

Search: plugin manifest check; hook wiring check; stale plugin install; skill frontmatter check; plugin version bump check.
Documentation: deploy_precheck
"""
import json
import os
import subprocess
import tomllib
from pathlib import Path

from clacoto.code_.code_lint import code_lint_hook_command_tokens
from clacoto.deploy_.deploy_place import (
    deploy_place,
    deploy_place_changed,
    deploy_place_marketplace,
)

DEPLOY_PLUGIN_CHECK = 'plugin'
DEPLOY_PLUGIN_STOP = 'stop'
DEPLOY_PLUGIN_LOOK = 'look'

# The directories whose change is plugin behaviour: a versioned plugin that edits them bumps `version`.
DEPLOY_PLUGIN_DIRS = ('hooks', 'skills', 'scripts')

# Upstream refs tried in order for the version bump and the staleness compare; the first that exists wins.
DEPLOY_PLUGIN_UPSTREAM_REFS = ('origin/master', 'origin/main')

def deploy_plugin_manifest_check(base, changed=None, upstream_version=None):
    """Check the plugin manifests of one repo; findings are precheck-shaped (`check`/`level`/`where`/`what`).

    Search: plugin manifest check, hooks.json entries, skill frontmatter, plugin version bump

    `base` is the repo root. `changed` and `upstream_version` feed the version-bump half only — when
    either is `None` the module asks git itself (`None` results mean git could not answer, and the
    bump check then stays quiet rather than guessing). A repo without `.claude-plugin/plugin.json`
    returns one note: the check does not apply there.
    """
    base = Path(base)
    plugin_json = base / '.claude-plugin' / 'plugin.json'
    if not plugin_json.is_file():
        return [_deploy_plugin_note('no .claude-plugin/plugin.json — plugin check skipped')]

    data, error = _deploy_plugin_read_json(plugin_json)
    if error:
        return [_deploy_plugin_stop('.claude-plugin/plugin.json', error)]

    name = str(data.get('name') or '').strip()
    if not name:
        return [_deploy_plugin_stop('.claude-plugin/plugin.json', 'no `name` field — the marketplace key is built from it')]

    findings = []
    findings += _deploy_plugin_marketplace_check(base, name)
    findings += _deploy_plugin_hooks_check(base)
    findings += _deploy_plugin_orphan_check(base)
    findings += _deploy_plugin_skills_check(base)
    findings += _deploy_plugin_version_agree(base, data)
    findings += _deploy_plugin_version_check(base, data.get('version'), changed, upstream_version)
    return findings


def deploy_plugin_installed_stale(base, claude_home=None):
    """Warn when the installed copy of this repo's plugin lags its HEAD or upstream; read-only on the Claude home.

    Search: installed plugin stale, plugin cache commit, installed_plugins.json, refresh plugin install

    `claude_home` is the directory holding `installed_plugins.json`; `None` means `CLAUDE_CONFIG_DIR`
    when set, else `~/.claude`. Only entries that carry a `gitCommitSha` are compared — a
    version-based install has no commit to lag. The repo itself is only ever read (`git rev-parse`,
    `git merge-base`), never written to.
    """
    base = Path(base)
    home = Path(claude_home) if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    registry_file = deploy_plugin_registry_file(home)
    if registry_file is None:
        return [_deploy_plugin_note(f'no installed_plugins.json under {home} — installed-copy check skipped')]

    data, error = _deploy_plugin_read_json(registry_file)
    if error:
        return [_deploy_plugin_look('', f'installed_plugins.json does not parse: {error}')]
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return [_deploy_plugin_look('', 'installed_plugins.json has no `plugins` table')]

    plugin_json = base / '.claude-plugin' / 'plugin.json'
    if not plugin_json.is_file():
        return [_deploy_plugin_note('no .claude-plugin/plugin.json — installed-copy check skipped')]
    repo_data, _ = _deploy_plugin_read_json(plugin_json)
    name = str((repo_data or {}).get('name') or '').strip() or base.name
    marketplace = _deploy_plugin_marketplace_name(base) or name
    key = f'{name}@{marketplace}'

    entries = plugins.get(key)
    if entries is None:
        return [_deploy_plugin_note(f'{key} is not installed — installed-copy check skipped', key)]
    if not isinstance(entries, list):
        return [_deploy_plugin_look(key, 'installed entries are not a list — check the registry by hand')]

    head = _deploy_plugin_git_head(base)
    if head is None:
        return [_deploy_plugin_note(f'{base.name} has no git HEAD — installed-copy staleness not checked')]

    upstream = None
    for ref in DEPLOY_PLUGIN_UPSTREAM_REFS:
        upstream = _deploy_plugin_git_upstream_head(base, ref)
        if upstream:
            break

    findings = []
    for entry in entries:
        findings += _deploy_plugin_entry_check(base, key, entry, head, upstream)
    return findings


def deploy_plugin_registry_file(home):
    """The installed-plugins registry: `plugins/installed_plugins.json` first, the home root second.

    Search: installed_plugins.json location, plugins registry file under claude home.

    `home` is the Claude home directory (`None` callers resolve it first: `CLAUDE_CONFIG_DIR`,
    else `~/.claude`). `None` when the machine has no registry at all.
    """
    for candidate in (home / 'plugins' / 'installed_plugins.json', home / 'installed_plugins.json'):
        if candidate.is_file():
            return candidate
    return None


def deploy_plugin_identity(base) -> dict:
    """The plugin and marketplace names a repo declares, and its registry key.

    Search: plugin identity name marketplace, plugin install key, read plugin manifest name.

    A repo without `.claude-plugin/plugin.json` is not a plugin: every name is empty. The
    marketplace name comes from the marketplace manifest when there is one, else the plugin
    name (the single-plugin marketplace convention); the key is `<plugin>@<marketplace>`.
    Broken manifests degrade to empty names, never an exception.
    """
    root = Path(base)
    out = {'plugin': '', 'marketplace': '', 'key': '', 'version': '', 'manifest': {},
           'plugin_repo': False}
    data, error = _deploy_plugin_read_json(root / '.claude-plugin' / 'plugin.json')
    if error or not isinstance(data, dict):
        return out
    name = str(data.get('name') or '').strip()
    if not name:
        return out
    marketplace = _deploy_plugin_marketplace_name(root) or name
    out.update(plugin=name, marketplace=marketplace, key=f'{name}@{marketplace}',
               version=str(data.get('version') or '').strip(), manifest=data,
               plugin_repo=True)
    return out


def deploy_plugin_installed_info(base, claude_home=None) -> dict:
    """What the machine's installed-plugin registry says about this repo's plugin.

    Search: installed plugin version and commit, installed_plugins.json entry lookup, plugin
    install path and registry state.

    Reads the registry the plugin consistency check and the cache sweep already share
    (`deploy_plugin_registry_file`), never writes it. Entries may be a list (one per scope)
    or a single object; the first non-empty commit, version and install path answer. A
    missing registry is an uninstalled plugin, a broken one carries `error`, never a crash.
    """
    root = Path(base)
    home = Path(claude_home) if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    identity = deploy_plugin_identity(root)
    out = {'home': str(home), 'registry': '', 'plugin': identity['plugin'],
           'marketplace': identity['marketplace'], 'key': identity['key'],
           'manifest_version': identity['version'], 'installed': False, 'entries': [],
           'commit': '', 'version': '', 'path': '', 'error': ''}
    registry = deploy_plugin_registry_file(home)
    if registry is None:
        return out
    out['registry'] = str(registry)
    data, error = _deploy_plugin_read_json(registry)
    if error:
        out['error'] = error
        return out
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        out['error'] = f'{registry} has no `plugins` table'
        return out
    entries = plugins.get(identity['key'])
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        return out
    out['entries'] = entries
    out['installed'] = bool(entries)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        commit = str(entry.get('gitCommitSha') or '').strip()
        if commit and not out['commit']:
            out['commit'] = commit
        version = str(entry.get('version') or '').strip()
        if version and not out['version']:
            out['version'] = version
        path = str(entry.get('installPath') or '').strip()
        if path and not out['path']:
            out['path'] = path
    return out


def _deploy_plugin_entry_check(base, key, entry, head, upstream):
    """One installed entry: the install path exists, and its commit is not behind HEAD/upstream."""
    if not isinstance(entry, dict):
        return [_deploy_plugin_look(key, 'installed entry is not an object — check the registry by hand')]

    findings = []
    install_path = str(entry.get('installPath') or '').strip()
    if install_path and not Path(install_path).is_dir():
        findings.append(_deploy_plugin_look(key, f'installPath is gone: {install_path} — reinstall the plugin'))

    sha = str(entry.get('gitCommitSha') or '').strip()
    if not sha:
        return findings                      # no gitCommitSha — no commit to compare (the registry
        # `version` is a semver on a versioned plugin, never the commit; it is not used as a sha)

    full = _deploy_plugin_git(base, 'rev-parse', '--verify', f'{sha}^{{commit}}')
    if not full:
        full = None
    else:
        full = full.strip()
    if full is None:
        findings.append(_deploy_plugin_note(
            f'installed commit {sha[:12]} is not in this repo history — installed from another clone?', key))
        return findings

    if full == head or (upstream and full == upstream):
        return findings                      # fresh: on HEAD or on upstream
    if _deploy_plugin_is_ancestor(base, full, head) or (upstream and _deploy_plugin_is_ancestor(base, full, upstream)):
        behind = f'HEAD {head[:12]}' + (f' / upstream {upstream[:12]}' if upstream and upstream != head else '')
        findings.append(_deploy_plugin_look(
            key, f'installed commit {full[:12]} is behind {behind} — refresh the plugin install'))
        return findings
    findings.append(_deploy_plugin_look(
        key, f'installed commit {full[:12]} is neither HEAD, upstream, nor an ancestor of them — check the install'))
    return findings


def _deploy_plugin_marketplace_check(base, name):
    """The marketplace manifest exists, parses, and serves this plugin under its own name."""
    marketplace_json = _deploy_plugin_marketplace_file(base)
    if marketplace_json is None:
        return [_deploy_plugin_note('no marketplace.json — name agreement not checked')]

    data, error = _deploy_plugin_read_json(marketplace_json)
    if error:
        return [_deploy_plugin_stop(_deploy_plugin_rel(base, marketplace_json), error)]

    plugins = data.get('plugins')
    if not isinstance(plugins, list):
        return [_deploy_plugin_stop(_deploy_plugin_rel(base, marketplace_json), 'no `plugins` list')]

    names = set()
    for entry in plugins:
        if isinstance(entry, dict) and entry.get('name'):
            names.add(str(entry['name']))
    root_served = any(isinstance(entry, dict) and _deploy_plugin_is_root_source(entry.get('source'))
                      for entry in plugins)
    if name in names:
        place = deploy_place(base)
        if not place['subdir']:
            return []
        found = [entry for entry in plugins if isinstance(entry, dict)
                 and str(entry.get('name') or '') == name]
        if any(_deploy_plugin_source_matches(entry.get('source'), place['subdir'])
               for entry in found):
            return []
        sources = sorted({str(one.get('source')) for one in found})
        return [_deploy_plugin_stop(
            _deploy_plugin_rel(base, marketplace_json),
            f'marketplace entry `{name}` points at {sources or "nothing"}, not at '
            f'./{place["subdir"]}')]
    if root_served:
        return [_deploy_plugin_stop(_deploy_plugin_rel(base, marketplace_json),
                                    f'marketplace serves the plugin root but never under the name `{name}` '
                                    f'the plugin.json declares')]
    return [_deploy_plugin_stop(_deploy_plugin_rel(base, marketplace_json),
                                f'marketplace lists {sorted(names) or "nothing"} but not `{name}` from plugin.json')]


def _deploy_plugin_hooks_check(base):
    """Every hooks.json entry runs a command whose file references exist under the plugin root."""
    hooks_json = base / 'hooks' / 'hooks.json'
    if not hooks_json.is_file():
        return [_deploy_plugin_note('no hooks/hooks.json — hook wiring not checked')]

    data, error = _deploy_plugin_read_json(hooks_json)
    if error:
        return [_deploy_plugin_stop('hooks/hooks.json', error)]
    events = data.get('hooks') if isinstance(data, dict) else None
    if not isinstance(events, dict):
        return [_deploy_plugin_stop('hooks/hooks.json', 'no `hooks` table of events')]

    findings = []
    seen = set()
    for event, matchers in events.items():
        if not isinstance(matchers, list):
            findings.append(_deploy_plugin_stop('hooks/hooks.json', f'event `{event}` is not a list of matchers'))
            continue
        for matcher in matchers:
            if not isinstance(matcher, dict):
                findings.append(_deploy_plugin_stop('hooks/hooks.json', f'event `{event}` has a matcher that is not an object'))
                continue
            for entry in matcher.get('hooks', []) or []:
                findings += _deploy_plugin_hook_entry_check(base, event, entry, seen)
    return findings


def _deploy_plugin_hook_entry_check(base, event, entry, seen):
    """One hook entry: a command type with a command, and every path token in it exists."""
    if not isinstance(entry, dict):
        return [_deploy_plugin_stop('hooks/hooks.json', f'event `{event}` has a hook entry that is not an object')]
    kind = str(entry.get('type') or 'command')
    if kind != 'command':
        return []                            # a `prompt`-style entry has no file references

    command = str(entry.get('command') or '').strip()
    if not command:
        return [_deploy_plugin_stop('hooks/hooks.json', f'event `{event}`: a command hook without a `command`')]

    findings = []
    tokens = code_lint_hook_command_tokens(command)
    args = entry.get('args') or []
    if isinstance(args, str):
        args = [args]
    for arg in args:
        tokens += code_lint_hook_command_tokens(str(arg))
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        expanded = os.path.expanduser(token)
        resolved = Path(expanded) if Path(expanded).is_absolute() else Path(base) / expanded
        if not resolved.exists():
            findings.append(_deploy_plugin_stop(
                'hooks/hooks.json', f'event `{event}` points at a missing file: {token}'))
    return findings


def _deploy_plugin_orphan_check(base):
    """An entry-looking hook file no wiring names is a LOOK: written, maybe never called."""
    hook_dirs = [one for one in (base / 'hooks', *sorted(base.glob('src/*/hook_'))) if one.is_dir()]
    if not hook_dirs:
        return []

    wired = _deploy_plugin_wired_text(base)
    if wired is None:
        return [_deploy_plugin_note('hooks/ and scripts/ hold no wiring files — orphan check skipped')]

    findings = []
    for path in sorted(one for spot in hook_dirs for one in spot.rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts:
            continue
        if path.suffix not in ('.py', '.sh') or path.name == '__init__.py' or path.name.endswith('_test.py'):
            continue
        if not _deploy_plugin_looks_like_entry(path):
            continue
        rel = _deploy_plugin_rel(base, path)
        if rel in wired or path.name in wired or path.stem in wired:
            continue
        findings.append(_deploy_plugin_look(
            rel, 'looks like a hook entry but no hooks.json line, hook record or dispatcher names it'))
    return findings


def _deploy_plugin_skills_check(base):
    """Every `skills/*/SKILL.md` exists and its frontmatter carries `name` and `description`."""
    skills_dir = base / 'skills'
    if not skills_dir.is_dir():
        return [_deploy_plugin_note('no skills/ — skill frontmatter not checked')]

    findings = []
    found = False
    for skill_dir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        found = True
        skill_md = skill_dir / 'SKILL.md'
        rel = _deploy_plugin_rel(base, skill_md)
        if not skill_md.is_file():
            findings.append(_deploy_plugin_stop(rel, 'a skill directory without SKILL.md is never discovered'))
            continue
        fields = _deploy_plugin_frontmatter(_deploy_plugin_read_text(skill_md))
        if fields is None:
            findings.append(_deploy_plugin_stop(rel, 'no `---` frontmatter block — name and description are unreadable'))
            continue
        for field in ('name', 'description'):
            if not str(fields.get(field) or '').strip():
                findings.append(_deploy_plugin_stop(rel, f'frontmatter has no `{field}` — the skill menu shows it blank'))
    if not found:
        findings.append(_deploy_plugin_note('skills/ holds no skill directories — frontmatter not checked'))
    return findings


def _deploy_plugin_version_agree(base, data):
    """One semver per repo: plugin.json and pyproject.toml declare the same version, else stop.

    The owner's decision (`docs/rule/ecosystem_versioning.md` §1): each repository carries its own version,
    kept equal in the packaging file and the plugin manifest. A difference means one of the
    two was bumped alone — installs and pip metadata would disagree about what is installed.
    A repo that declares the version in only one of the two is not compared (the manifest
    check above already nudges a versioned plugin to bump).
    """
    plugin_version = str(data.get('version') or '')
    if not plugin_version:
        return []
    try:
        pyproject = tomllib.loads((base / 'pyproject.toml').read_text(encoding='utf-8'))
        py_version = str((pyproject.get('project') or {}).get('version') or '')
    except (OSError, ValueError):
        return []
    if py_version and py_version != plugin_version:
        return [_deploy_plugin_stop(
            '.claude-plugin/plugin.json',
            f'version {plugin_version} differs from pyproject.toml ({py_version}) — '
            f'keep the two equal (one semver per repo)')]
    return []


def _deploy_plugin_version_check(base, version, changed, upstream_version):
    """A versioned plugin that changed hooks/skills/scripts without a version bump is a LOOK."""
    if version is None:
        return []                            # the repo does not version the plugin — nothing to bump
    if changed is None:
        changed = _deploy_plugin_git_changed(base)
    if changed is None:
        return []                            # no git — the bump cannot be compared, stay quiet
    changed = deploy_place_changed(base, changed)
    if upstream_version is None:
        upstream_version = _deploy_plugin_git_upstream_version(base)
    if upstream_version is None:
        return []                            # upstream has no version to compare against
    if str(version) == str(upstream_version):
        plugin_dirs = [f for f in changed if str(f).split('/')[0] in DEPLOY_PLUGIN_DIRS]
        if plugin_dirs:
            dirs = ', '.join(DEPLOY_PLUGIN_DIRS)
            return [_deploy_plugin_look(
                '.claude-plugin/plugin.json',
                f'version {version} was not bumped while {len(plugin_dirs)} file(s) under '
                f'{dirs}/ changed — bump it so installs refresh')]
    return []


def _deploy_plugin_frontmatter(text):
    """The simple `---`-delimited `key: value` block of a SKILL.md; `None` when there is no block.

    A hand-rolled parser on purpose: frontmatter here is one level of scalars, and PyYAML is not a
    core dependency of the layer. A block longer or folded value is still read for its keys.
    """
    if text is None:
        return None
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == '---':
            fields = {}
            for line in lines[1:index]:
                if ':' not in line or line[:1] in (' ', '\t', '#'):
                    continue
                key, _, value = line.partition(':')
                fields[key.strip()] = value.strip().strip('"').strip("'")
            return fields
    return None


def _deploy_plugin_wired_text(base):
    """Every hooks.json line and hook record plus the scripts beside them, as one searchable text."""
    parts = []
    for root in (base / 'hooks', base / 'scripts', *sorted(base.glob('src/*/hook_'))):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob('*')):
            if path.suffix not in ('.py', '.sh', '.json') or '__pycache__' in path.parts:
                continue
            try:
                parts.append(_deploy_plugin_read_text(path) or '')
            except OSError:
                continue
    return '\n'.join(parts) if parts else None


def _deploy_plugin_looks_like_entry(path):
    """A shell script, or a python file with a shebang or a `__main__` guard — written to be called."""
    if path.suffix == '.sh':
        return True
    try:
        head = _deploy_plugin_read_text(path) or ''
    except OSError:
        return False
    first = head.lstrip().splitlines()[0] if head.strip() else ''
    return first.startswith('#!') or "if __name__" in head


def _deploy_plugin_is_root_source(source):
    """A marketplace `source` that points at the repository root itself."""
    return source in (None, '', '.', './')


def _deploy_plugin_source_matches(source, subdir):
    """Whether a marketplace source points at the package subdirectory `subdir`."""
    text = str(source or '').strip().replace('\\', '/').rstrip('/')
    return text in (subdir, f'./{subdir}')


def _deploy_plugin_marketplace_name(base):
    """The marketplace name this repo declares, or `None` when no marketplace manifest exists."""
    marketplace_json = _deploy_plugin_marketplace_file(base)
    if marketplace_json is None:
        return None
    data, _ = _deploy_plugin_read_json(marketplace_json)
    name = str((data or {}).get('name') or '').strip()
    return name or None


def _deploy_plugin_marketplace_file(base):
    """The marketplace manifest: the package's, then the git root's, then the legacy root file."""
    return deploy_place_marketplace(base)


def _deploy_plugin_git(base, *args):
    """One read-only git call against the repo; its stdout, or `None` when git cannot answer."""
    try:
        proc = subprocess.run(['git', '-C', str(base), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _deploy_plugin_is_ancestor(base, candidate, other):
    """Whether `candidate` is an ancestor of `other` in the repo history; `False` when git cannot say."""
    answer = _deploy_plugin_git(base, 'merge-base', '--is-ancestor', candidate, other)
    return answer is not None


def _deploy_plugin_git_head(base):
    """The latest commit that changed the package (or the root marketplace), else HEAD."""
    place = deploy_place(base)
    if not place['subdir']:
        out = _deploy_plugin_git(base, 'rev-parse', 'HEAD')
        return out.strip() if out else None
    paths = _deploy_plugin_place_paths(place)
    out = _deploy_plugin_git(place['git_root'], 'log', '-1', '--format=%H', '--', *paths)
    if out and out.strip():
        return out.strip()
    out = _deploy_plugin_git(base, 'rev-parse', 'HEAD')
    return out.strip() if out else None


def _deploy_plugin_git_upstream_head(base, ref):
    """The latest commit touching the package on `ref`, else the ref's own commit."""
    place = deploy_place(base)
    paths = _deploy_plugin_place_paths(place)
    if place['subdir']:
        out = _deploy_plugin_git(place['git_root'], 'log', '-1', '--format=%H', ref, '--', *paths)
        if out and out.strip():
            return out.strip()
    out = _deploy_plugin_git(base, 'rev-parse', '--verify', ref)
    return out.strip() if out and out.strip() else None


def _deploy_plugin_place_paths(place):
    """The pathspecs whose commits count for a package: its subdir and root marketplace."""
    paths = [place['subdir']] if place['subdir'] else []
    marketplace = deploy_place_marketplace(place)
    if marketplace is not None:
        root = Path(place['git_root'])
        package = Path(place['package_root'])
        try:
            relative = marketplace.resolve().relative_to(root.resolve())
            if place['subdir'] and not marketplace.resolve().is_relative_to(package.resolve()):
                paths.append(relative.as_posix())
        except (ValueError, OSError):
            pass
    return paths


def _deploy_plugin_git_changed(base):
    """Every file changed since upstream plus the working tree; `None` when git cannot answer at all."""
    changed = set()
    answered = False
    place = deploy_place(base)
    for upstream in DEPLOY_PLUGIN_UPSTREAM_REFS:
        out = _deploy_plugin_git(base, 'diff', '--name-only', f'{upstream}...HEAD')
        if out is not None:
            answered = True
            changed.update(line for line in out.splitlines() if line.strip())
            break
    for args in (('diff', '--name-only', 'HEAD'), ('diff', '--name-only', '--cached')):
        out = _deploy_plugin_git(base, *args)
        if out is not None:
            answered = True
            changed.update(line for line in out.splitlines() if line.strip())
    return deploy_place_changed(place, changed) if answered else None


def _deploy_plugin_git_upstream_version(base):
    """The `version` the upstream manifest declares; `None` when upstream has no manifest or no version."""
    place = deploy_place(base)
    manifest = (f"{place['subdir']}/" if place['subdir'] else '') + '.claude-plugin/plugin.json'
    for ref in DEPLOY_PLUGIN_UPSTREAM_REFS:
        out = _deploy_plugin_git(base, 'show', f'{ref}:{manifest}')
        if out is None:
            continue
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return None
        version = data.get('version')
        if version is not None:
            return str(version)
        return None                          # upstream versions nothing — a bump cannot be compared
    return None


def _deploy_plugin_rel(base, path):
    """The package-relative path of a file (git-relative outside it) for a finding."""
    place = deploy_place(base)
    try:
        resolved = Path(path).resolve()
        package = Path(place['package_root']).resolve()
        if resolved.is_relative_to(package):
            return str(resolved.relative_to(package))
        root = Path(place['git_root']).resolve()
        if resolved.is_relative_to(root):
            return str(resolved.relative_to(root))
    except (ValueError, OSError):
        pass
    return str(path)


def _deploy_plugin_read_json(path):
    """`(data, None)` when the file parses, `(None, reason)` when it does not."""
    text = _deploy_plugin_read_text(path)
    if text is None:
        return None, f'{path} is unreadable'
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f'does not parse: {exc}'


def _deploy_plugin_read_text(path):
    """The file as text, or `None` when it cannot be read."""
    try:
        return Path(path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return None


def _deploy_plugin_stop(where, what):
    """A stop finding of the plugin check."""
    return {'check': DEPLOY_PLUGIN_CHECK, 'level': DEPLOY_PLUGIN_STOP, 'where': where, 'what': what}


def _deploy_plugin_look(where, what):
    """A look finding of the plugin check."""
    return {'check': DEPLOY_PLUGIN_CHECK, 'level': DEPLOY_PLUGIN_LOOK, 'where': where, 'what': what}


def _deploy_plugin_note(what, where=''):
    """A note of the plugin check: the check itself says what it skipped or could not compare."""
    return {'check': DEPLOY_PLUGIN_CHECK, 'level': '', 'where': where, 'what': what}