"""
Per-package semver: read the declared versions, bump the patch on land, tag locally.

Search: version bump on land, pyproject plugin.json version sync, local release tag,
semver patch bump, read repo version declarations, per-package tag monorepo.
Documentation: deploy_integrate

Each repository carries its own version (`docs/rule/ecosystem_versioning.md` §1); compatibility across the
ecosystem is the base's API level, not these numbers. The version lives in `pyproject.toml`
and — for a plugin repo — `.claude-plugin/plugin.json`, kept equal (the precheck `plugin`
check stops a difference); a layer checkout also mirrors it into the `CLACOTO_BASE_VERSION`
constant of `clacoto_extensions.py` (the suite holds the three equal).

The monorepo carries TWO packages, each versioned on its own: the core, declared where a
standalone repo declares its version, and the workspace member, declared in its own
`clacoto-tools/pyproject.toml` and repeated in the member's `__version__`. The two are tested
together, so a member's bump also raises the floor the core's `requirements*.txt` ask for: an
environment can no longer hold a new core beside an older member. A release tags each bumped package with its own prefixed
tag — `clacoto-vX.Y.Z` and `clacoto-tools-vX.Y.Z` — so the two histories of tags never
collide; a repo without the member keeps the single plain `vX.Y.Z` tag. Which packages a
land bumps is the landed commits' business (`deploy_integrate` names them); a plain
`--bump` is the core, as it has always been.

The bump cannot be forgotten: `deploy_integrate --land` runs `deploy_version_release` after
the fast-forward — it bumps the PATCH in every declared place, regenerates the layer's
generated docs (the About page renders the base version), commits the bump with the profile
identity and tags the release **locally**. Nothing is pushed. `--no-bump` opts out of the
bump; a landing that brought no commits does not bump; a repo that declares no version skips.
The tag is not the bump's alone: after every land, a declared version with no tag yet gets
one on the landed commit (`deploy_version_tag_declared`), bump or not — a version raised by
hand must not stay untagged.

    PYTHONPATH=src:. python -m clacoto.deploy_.deploy_version .            # what is declared
    PYTHONPATH=src:. python -m clacoto.deploy_.deploy_version . --bump     # edit only, no git
"""
import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from clacoto.deploy_.deploy_place import deploy_place, deploy_place_relative
from clacoto.deploy_.deploy_regen import _regen_env
from clacoto_tools.git_.git_command import git_command_ask, git_command_run

# The places a repo declares its version: the packaging file, the plugin manifest, and the
# checkout constant of a layer repo (the file is absent in an extension — '' then).
DEPLOY_VERSION_PYPROJECT = 'pyproject.toml'
DEPLOY_VERSION_PLUGIN = '.claude-plugin/plugin.json'
DEPLOY_VERSION_CONSTANT_FILE = 'src/clacoto/clacoto/clacoto_extensions.py'
DEPLOY_VERSION_CONSTANT = 'CLACOTO_BASE_VERSION'

# The monorepo's packages: the core and the workspace member, each with its own tag prefix —
# a repo without the member is the core alone and keeps the plain `v` tag.
DEPLOY_VERSION_TOOLS_PYPROJECT = 'clacoto-tools/pyproject.toml'
DEPLOY_VERSION_TOOLS_INIT = 'clacoto-tools/clacoto_tools/__init__.py'
DEPLOY_VERSION_TOOLS_MANIFEST = 'src/clacoto/docs_/about/clacoto_tools.json'
DEPLOY_VERSION_PACKAGES = ('core', 'tools')
DEPLOY_VERSION_TAG_PREFIX = {'core': 'clacoto-', 'tools': 'clacoto-tools-'}

# The core's floor of the member in its requirement files: `clacoto-tools[extra]>=X,<2`.
DEPLOY_VERSION_TOOLS_FLOOR = re.compile(r'(?m)^(clacoto-tools(?:\[[\w,-]+\])?\s*>=\s*)([\w.]+)')

# A bumpable version is full semver; anything else is bumped by hand, never guessed.
DEPLOY_VERSION_SEMVER = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')

# The docs regeneration's ceiling, seconds — the renderers walk the tree with ast, fast.
DEPLOY_VERSION_REGEN_TIMEOUT = 300.0


def deploy_version_read(root) -> dict:
    """The versions a repo declares; '' where nothing is declared.

    Search: read repo version declarations, pyproject plugin.json constant versions.

    Returns:
        dict: `{'pyproject', 'plugin', 'constant'}` — the `[project] version` of
        `pyproject.toml`, the `version` of `.claude-plugin/plugin.json`, and the
        `CLACOTO_BASE_VERSION` constant of a layer checkout. A missing or broken file
        declares nothing (''), never raises.
    """
    root = Path(root)
    out = {'pyproject': '', 'plugin': '', 'constant': ''}
    try:
        data = tomllib.loads((root / DEPLOY_VERSION_PYPROJECT).read_text(encoding='utf-8'))
        out['pyproject'] = str((data.get('project') or {}).get('version') or '')
    except (OSError, ValueError):
        pass
    try:
        data = json.loads((root / DEPLOY_VERSION_PLUGIN).read_text(encoding='utf-8'))
        if isinstance(data, dict):
            out['plugin'] = str(data.get('version') or '')
    except (OSError, ValueError):
        pass
    spot = root / DEPLOY_VERSION_CONSTANT_FILE
    if spot.is_file():
        try:
            text = spot.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            text = ''
        match = re.search(rf"^{DEPLOY_VERSION_CONSTANT}\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
        if match:
            out['constant'] = match.group(1)
    return out


def deploy_version_places(root) -> list:
    """Every file that carries a package version and the value it carries.

    Search: version declarations every package, version places core and tools, read version files.

    Uses the one version reader for the core (`deploy_version_read`) and the workspace member's
    packaging file; the member's `__version__` and About manifest are read here because they are
    version places of the same member, not a second reader of the core's declarations.

    Returns:
        list[dict]: `{'package', 'file', 'version'}` for each place that exists, in declaration
        order; a file that declares no version contributes no row.
    """
    root = Path(root)
    core = deploy_version_read(root)
    rows = [
        ('core', DEPLOY_VERSION_PYPROJECT, core['pyproject']),
        ('core', DEPLOY_VERSION_PLUGIN, core['plugin']),
        ('core', DEPLOY_VERSION_CONSTANT_FILE, core['constant']),
    ]
    init_path, init_version = _core_init_version(root)
    if init_path is not None and init_version:
        rows.append(('core', str(init_path.relative_to(root)), init_version))
    tools = _tools_declared(root)
    rows.append(('tools', DEPLOY_VERSION_TOOLS_PYPROJECT, tools))
    for package, relative, pattern in (
            ('tools', DEPLOY_VERSION_TOOLS_INIT,
             re.compile(r"(?m)^__version__\s*=\s*['\"]([^'\"]+)['\"]")),
            ('tools', DEPLOY_VERSION_TOOLS_MANIFEST, None)):
        path = root / relative
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        if pattern is None:
            try:
                data = json.loads(text)
            except ValueError:
                data = {}
            value = str((data if isinstance(data, dict) else {}).get('version') or '')
        else:
            match = pattern.search(text)
            value = match.group(1) if match else ''
        rows.append((package, relative, value))
    return [{'package': package, 'file': relative, 'version': value}
            for package, relative, value in rows
            if (root / relative).is_file()]


def deploy_version_bump(root, python=None, packages=None) -> dict:
    """Bump the PATCH in every declared place of each named package, then regen the docs.

    Search: bump repo patch version, sync pyproject plugin.json constant, bump on land.

    Args:
        root: the repository whose version is bumped (its main checkout at land time).
        python: the interpreter for the docs regeneration; None — this process's one.
        packages: which packages to bump, a subset of ('core', 'tools'); None — ('core',):
            a repo without the workspace member is one package, and so was every repo
            before the merge.

    Returns:
        dict: `{'ok', 'old', 'new', 'files', 'error', 'releases'}` — `files` are the
        repo-relative paths the bump changed (the version files plus whatever the
        regeneration rewrote); `releases` names each bumped package with its `old` and
        `new`, while a single-package bump keeps the bare `old`/`new` and a two-package
        one labels them ('core 0.1.112, tools 1.0.0'). Refuses (ok False, a reason in
        `error`) when nothing is declared, a version is not full semver, or a package's
        own declarations differ. Pure file edits: no git write here.
    """
    root = Path(root).resolve()
    res = {'ok': False, 'old': '', 'new': '', 'files': [], 'error': '', 'releases': []}
    written = []
    for package in packages or ('core',):
        got = _package_bump(root, package)
        if not got['ok']:
            res['error'] = (f"{got['package']}: {got['error']}" if res['releases']
                            else got['error'])
            return res
        res['releases'].append(got)
        written.extend(got['files'])
    regen = _regen_docs(root, python)
    if regen is not None:
        res['error'] = regen
        return res
    res['files'] = _changed_files(root, written)
    if len(res['releases']) == 1:
        res['old'], res['new'] = res['releases'][0]['old'], res['releases'][0]['new']
    else:
        res['old'] = ', '.join(f"{one['package']} {one['old']}" for one in res['releases'])
        res['new'] = ', '.join(f"{one['package']} {one['new']}" for one in res['releases'])
    res['ok'] = True
    return res


def deploy_version_commit(repo, identity=None, python=None, packages=None, prepared=None) -> dict:
    """Bump the patch and commit the bump; leave the tags to the caller.

    Search: prepare release version commit, bump commit without tag, split release tag.

    Args:
        repo: the repository to release (a checkout whose HEAD is the release base).
        identity: `{'name', 'email'}` for the bump commit (the profile's); None — the
            repo's own git identity. Never pushed.
        python: the interpreter for the docs regeneration; None — this process's one.
        packages: which packages the landing touched (`deploy_version_bump`); None — core.
        prepared: an already bumped `deploy_version_bump` result; when given no second
            bump runs and the commit takes these edits.

    Returns:
        dict: `{'ok', 'skipped', 'old', 'new', 'tag', 'commit', 'files', 'error',
        'releases'}`. `skipped` — the repo declares no version (ok True, nothing done).
        `releases` names each package with its `old`, `new` and `tag`; a one-package
        release keeps the bare scalars. An existing tag is never moved; the tag step is
        `deploy_version_tag`. A bump refusal leaves the edits in the tree and reports
        the reason — the caller decides.
    """
    repo = Path(repo).resolve()
    res = {'ok': False, 'skipped': False, 'old': '', 'new': '', 'tag': '', 'commit': '',
           'files': [], 'error': '', 'releases': []}
    bumped = prepared if isinstance(prepared, dict) else deploy_version_bump(
        repo, python=python, packages=packages)
    if not bumped['ok'] and bumped['error'].startswith('no version declared'):
        res.update(ok=True, skipped=True, error=bumped['error'])
        return res
    if not bumped['ok']:
        res['error'] = bumped['error']
        return res
    res.update(old=bumped['old'], new=bumped['new'], files=bumped['files'])
    releases = [dict(one, tag=_tag_name(repo, one)) for one in bumped['releases']]
    res['releases'] = releases
    if len(releases) == 1:
        res['tag'] = releases[0]['tag']
    env = _release_env(identity)
    rc, _, err = git_command_run(repo, 'add', '-u', env=env)
    if rc != 0:
        res['error'] = f'git add failed: {err.strip()}'
        return res
    message = 'release: ' + ', '.join(one['tag'] for one in releases)
    rc, _, err = git_command_run(repo, 'commit', '-m', message, env=env)
    if rc != 0:
        res['error'] = f'git commit failed: {err.strip()}'
        return res
    res['commit'] = git_command_ask(repo, 'rev-parse', 'HEAD')
    res['ok'] = True
    return res


def deploy_version_tag(repo, releases, identity=None) -> dict:
    """Tag prepared releases locally; an existing tag is never moved.

    Search: tag prepared release commits, create release tag at prepared commit.

    Args:
        repo: the repository holding the prepared commits.
        releases: `deploy_version_commit` release rows, each with `tag`; an optional
            `commit` names the commit to tag, HEAD when omitted.
        identity: `{'name', 'email'}` for annotated tags; None — the repo's own identity.

    Returns:
        dict: `{'ok', 'tag', 'error', 'releases'}`; `releases` carry `tagged` for the tags
        made here and `tag` is their joined names. A tag that already exists is noted in
        `error` and left untouched.
    """
    repo = Path(repo).resolve()
    releases = [dict(one) for one in releases or [] if isinstance(one, dict)]
    res = {'ok': False, 'tag': '', 'error': '', 'releases': releases}
    env = _release_env(identity)
    made, kept = [], []
    for one in releases:
        tag = str(one.get('tag') or '')
        if not tag:
            continue
        if git_command_ask(repo, 'rev-parse', '--verify', f'refs/tags/{tag}'):
            kept.append(f'tag {tag} already exists — not moved')
            continue
        target = str(one.get('commit') or '').strip()
        argv = ['tag', '-a', tag]
        if target:
            argv.append(target)
        argv.extend(['-m', f'release {tag}'])
        rc, _, err = git_command_run(repo, *argv, env=env)
        if rc != 0:
            res['error'] = f'git tag failed: {err.strip()}'
            res['ok'] = True
            return res
        made.append(tag)
        one['tagged'] = True
    res['tag'] = ', '.join(made)
    if kept:
        res['error'] = '; '.join(kept)
    res['ok'] = True
    return res


def deploy_version_release(repo, identity=None, python=None, packages=None) -> dict:
    """Bump the patch, commit the bump and tag it locally — the release half of a land.

    Search: release on land, bump commit tag local, land version release step.

    Args:
        repo: the repository to release (the main checkout, just fast-forwarded).
        identity: `{'name', 'email'}` for the bump commit (the profile's); None — the
            repo's own git identity. Never pushed.
        python: the interpreter for the docs regeneration; None — this process's one.
        packages: which packages the landing touched (`deploy_version_bump`); None — core.

    Returns:
        dict: `{'ok', 'skipped', 'old', 'new', 'tag', 'commit', 'files', 'error',
        'releases'}`. `skipped` — the repo declares no version (ok True, nothing done).
        `releases` names each released package with its `old`, `new` and `tag`; a
        one-package release keeps the bare scalars. A monorepo's tags carry the package
        prefix, a plain repo's stay `vX.Y.Z`. An existing tag is never moved: the commit
        lands, the tag step notes it. A bump refusal leaves the edits in the tree and
        reports the reason — the caller decides (the work already
        landed; a dirty tree refuses the next land until a human looks).
    """
    res = deploy_version_commit(repo, identity=identity, python=python, packages=packages)
    if res['skipped'] or not res['ok'] or not res['commit']:
        return res
    tagged = deploy_version_tag(repo, res['releases'], identity=identity)
    res['releases'] = tagged['releases']
    res['tag'] = tagged['tag']
    res['error'] = tagged['error']
    return res

def deploy_version_tag_declared(repo, identity=None) -> dict:
    """Tag every declared version that has no tag yet, on the current HEAD.

    Search: tag declared version, missing release tag, tag hand-raised version.

    Args:
        repo: the repository to tag (the main checkout, just landed).
        identity: `{'name', 'email'}` for the annotated tag; None — the repo's own
            git identity.

    Returns:
        dict: `{'ok', 'skipped', 'tags', 'releases', 'error'}`. `tags` names the
        tags made here (a package whose tag already exists is left alone, never
        moved); `skipped` — nothing full-semver is declared. A version raised by
        hand (`--no-bump`) and a bumped one alike get their tag on the commit
        they stand on; the push that follows sends it with the branch.
    """
    repo = Path(repo).resolve()
    res = {'ok': False, 'skipped': False, 'tags': [], 'releases': [], 'error': ''}
    packages = []
    declared = deploy_version_read(repo)
    version = declared['pyproject'] or declared['plugin']
    if version and DEPLOY_VERSION_SEMVER.match(version):
        packages.append(('core', version))
    tools = _tools_declared(repo)
    if tools and DEPLOY_VERSION_SEMVER.match(tools):
        packages.append(('tools', tools))
    if not packages:
        res.update(ok=True, skipped=True,
                   error='no full semver version declared — nothing to tag')
        return res
    env = _release_env(identity)
    errors = []
    for package, version in packages:
        tag = _tag_name(repo, {'package': package, 'new': version})
        if git_command_ask(repo, 'rev-parse', '--verify', f'refs/tags/{tag}'):
            continue
        rc, _, err = git_command_run(repo, 'tag', '-a', tag, '-m', f'release {tag}', env=env)
        if rc != 0:
            errors.append(f'git tag {tag} failed: {err.strip()}')
            continue
        res['tags'].append(tag)
        res['releases'].append({'package': package, 'version': version,
                                'tag': tag, 'tagged': True})
    res['error'] = '; '.join(errors)
    res['ok'] = True
    return res


def _package_bump(root: Path, package: str) -> dict:
    """Bump one package of the repo: its declarations in, `ok/old/new/files` or the reason out.

    Search: bump one package, member patch bump, core declarations bump, two package release.

    The core reads its three declarations and refuses when pyproject and plugin.json
    disagree; the member declares itself in its own packaging file and its `__version__` — the
    plugin manifest and the layer constant are the core's — and its bump raises the core's floor.
    """
    res = {'ok': False, 'package': package, 'old': '', 'new': '', 'files': [], 'error': ''}
    spot = None
    init_path, init_version = (None, '')
    if package == 'tools':
        old = _tools_declared(root)
        if not old:
            res['error'] = ('no version declared (' + DEPLOY_VERSION_TOOLS_PYPROJECT
                            + ') — nothing to bump')
            return res
        declared = {'pyproject': old, 'plugin': '', 'constant': ''}
        spot = root / DEPLOY_VERSION_TOOLS_PYPROJECT
    elif package == 'core':
        declared = deploy_version_read(root)
        old = declared['pyproject'] or declared['plugin']
        if not old:
            res['error'] = 'no version declared (pyproject.toml / plugin.json) — nothing to bump'
            return res
        if declared['pyproject'] and declared['plugin'] \
                and declared['pyproject'] != declared['plugin']:
            res['error'] = (f'versions differ: pyproject {declared["pyproject"]}, '
                            f'plugin.json {declared["plugin"]} — equalize them first')
            return res
        init_path, init_version = _core_init_version(root)
        if init_version and init_version != old:
            res['error'] = (f'versions differ: pyproject {old}, '
                            f'{init_path.relative_to(root)} {init_version} — '
                            'equalize them first')
            return res
    else:
        res['error'] = (f'unknown package {package!r} — expected one of '
                        f'{" / ".join(DEPLOY_VERSION_PACKAGES)}')
        return res
    match = DEPLOY_VERSION_SEMVER.match(old)
    if not match:
        res['error'] = f'version {old!r} is not full semver X.Y.Z — bump it by hand'
        return res
    new = f'{match.group(1)}.{match.group(2)}.{int(match.group(3)) + 1}'
    writes = _version_writes(root, declared, old, new, pyproject=spot)
    if isinstance(writes, str):
        res['error'] = writes
        return res
    if package == 'tools':
        writes.extend(_tools_writes(root, new))
    if init_path is not None and init_version:
        try:
            text = init_path.read_text(encoding='utf-8')
        except OSError as bad:
            res['error'] = f'cannot read {init_path}: {bad}'
            return res
        bumped = re.sub(r"(?m)^(__version__\s*=\s*)(['\"])([^'\"]+)\2",
                        lambda m: f'{m.group(1)}{m.group(2)}{new}{m.group(2)}', text, count=1)
        if bumped == text:
            res['error'] = f'{init_path.relative_to(root)}: the __version__ line was not found'
            return res
        writes.append((init_path, bumped))
    for path, text in writes:
        path.write_text(text, encoding='utf-8')
    res.update(ok=True, old=old, new=new,
               files=[str(path.relative_to(root)) for path, _ in writes])
    return res


def _core_init_version(root) -> tuple:
    """`(path, version)` of the core package's `__init__.py` `__version__`, or `(None, '')`.

    The package directory is the distribution name with `-` turned into `_`, under `src/`
    first (the src layout), else at the repository root. A package that declares no
    `__version__` there has nothing to agree with.
    """
    try:
        data = tomllib.loads((Path(root) / DEPLOY_VERSION_PYPROJECT)
                             .read_text(encoding='utf-8'))
        name = str((data.get('project') or {}).get('name') or '').strip()
    except (OSError, ValueError):
        return None, ''
    if not name:
        return None, ''
    dist = name.replace('-', '_')
    for candidate in (Path(root) / 'src' / dist / '__init__.py',
                      Path(root) / dist / '__init__.py'):
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        match = re.search(r"(?m)^__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
        if match:
            return candidate, match.group(1)
    return None, ''


def _tools_declared(root) -> str:
    """The version the workspace member declares for itself; '' without the file.

    Search: member declared version, clacoto-tools pyproject version, monorepo marker.
    """
    try:
        data = tomllib.loads((Path(root) / DEPLOY_VERSION_TOOLS_PYPROJECT)
                             .read_text(encoding='utf-8'))
        return str((data.get('project') or {}).get('version') or '')
    except (OSError, ValueError):
        return ''


def _tools_writes(root: Path, new: str) -> list:
    """The member's `__version__`, the core's manifest and floors of it, as (path, new text) pairs."""
    writes = []
    spots = [(root / DEPLOY_VERSION_TOOLS_INIT,
              re.compile(r'(?m)^(__version__\s*=\s*["\'])([^"\']+)')),
             (root / DEPLOY_VERSION_TOOLS_MANIFEST, re.compile(r'(?m)^(  "version": ")([^"]+)'))]
    spots += [(path, DEPLOY_VERSION_TOOLS_FLOOR) for path in sorted(root.glob('requirements*.txt'))]
    for path, pattern in spots:
        if not path.is_file():
            continue
        text = path.read_text(encoding='utf-8')
        bumped = pattern.sub(lambda m: m.group(1) + new, text)
        if bumped != text:
            writes.append((path, bumped))
    return writes


def _tag_name(root: Path, release: dict) -> str:
    """A release's tag: the package prefix where two packages share the tags, a plain v alone.

    A package in a git subdirectory always carries its package name prefix, so two plugins
    of one repository never collide on plain `v` tags.
    """
    place = deploy_place(root)
    if place['subdir'] and release['package'] == 'core':
        prefix = place['tag_prefix']
    elif _tools_declared(root):
        prefix = DEPLOY_VERSION_TAG_PREFIX[release['package']]
    else:
        prefix = ''
    return f"{prefix}v{release['new']}"


def _version_writes(root: Path, declared: dict, old: str, new: str, pyproject=None):
    """The (path, new text) pairs of a bump, verified in memory; a reason string on refusal.

    `pyproject` points the packaging file elsewhere than the repo root — the workspace
    member declares its version in its own file, nothing else.
    """
    writes = []
    if declared['pyproject']:
        path = Path(pyproject) if pyproject else root / DEPLOY_VERSION_PYPROJECT
        text = path.read_text(encoding='utf-8')
        bumped = re.sub(r'(?m)^(version\s*=\s*)(["\'])' + re.escape(old) + r'\2',
                        lambda m: f'{m.group(1)}{m.group(2)}{new}{m.group(2)}', text, count=1)
        try:
            check = tomllib.loads(bumped)
        except ValueError as bad:
            return f'pyproject.toml would not parse after the bump: {bad}'
        if str((check.get('project') or {}).get('version') or '') != new:
            return 'pyproject.toml: the version line was not found where expected'
        writes.append((path, bumped))
    if declared['plugin']:
        path = root / DEPLOY_VERSION_PLUGIN
        text = path.read_text(encoding='utf-8')
        bumped = re.sub(r'("version"\s*:\s*")([^"]*)(")',
                        lambda m: f'{m.group(1)}{new}{m.group(3)}', text, count=1)
        try:
            check = json.loads(bumped)
        except ValueError as bad:
            return f'plugin.json would not parse after the bump: {bad}'
        if str(check.get('version') or '') != new:
            return 'plugin.json: the version field was not written'
        writes.append((path, bumped))
    if declared['constant']:
        path = root / DEPLOY_VERSION_CONSTANT_FILE
        text = path.read_text(encoding='utf-8')
        bumped = re.sub(rf'(?m)^({DEPLOY_VERSION_CONSTANT}\s*=\s*)(["\'])' + re.escape(old) + r'\2',
                        lambda m: f'{m.group(1)}{m.group(2)}{new}{m.group(2)}', text, count=1)
        if bumped == text:
            return f'{DEPLOY_VERSION_CONSTANT_FILE}: the constant line was not found'
        writes.append((path, bumped))
    return writes


def _regen_docs(root: Path, python):
    """Regenerate the layer's generated docs after a bump; None on success, a reason on failure.

    Only a layer checkout carries the docs-block engine mark; an extension repo has nothing
    to regenerate. The generator runs as a subprocess on the repo's OWN code (the landed
    renderers), the same route `deploy_regen` uses.
    """
    if not (root / 'src' / 'clacoto' / 'docs_' / 'docs_blocks.py').is_file():
        return None
    env = _regen_env(root)
    try:
        done = subprocess.run([python or sys.executable, '-m', 'clacoto.docs_.docs_blocks',
                               '--docs', '--root', str(root)],
                              cwd=str(root), env=env, capture_output=True, text=True,
                              timeout=DEPLOY_VERSION_REGEN_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as bad:
        return f'docs regeneration could not run: {bad}'
    if done.returncode != 0:
        return f'docs regeneration failed: {(done.stderr or done.stdout).strip()[-200:]}'
    return None


def _changed_files(root: Path, written: list) -> list:
    """The package-relative paths a bump changed: git's answer, else the written paths."""
    got = git_command_ask(root, 'diff', '--name-only')
    place = deploy_place(root)
    if got:
        paths = [deploy_place_relative(place, one) for one in got.splitlines()]
        return sorted({*(one for one in paths if one), *written})
    return sorted(written)


def _release_env(identity) -> dict:
    """The bump commit's environment: the profile identity as author and committer when set."""
    import os
    env = dict(os.environ)
    email = str((identity or {}).get('email') or '').strip()
    if email:
        name = str((identity or {}).get('name') or '').strip() or email.split('@')[0]
        env['GIT_AUTHOR_NAME'] = env['GIT_COMMITTER_NAME'] = name
        env['GIT_AUTHOR_EMAIL'] = env['GIT_COMMITTER_EMAIL'] = email
    return env


def _main(argv=None) -> int:
    """CLI: print the declared versions; `--bump` edits them (no commit, no tag)."""
    ap = argparse.ArgumentParser(prog='deploy_version',
                                 description='Per-package semver: read the declarations, '
                                             'bump the patch.')
    ap.add_argument('root', nargs='?', default='.', help='the repository (default: cwd)')
    ap.add_argument('--bump', action='store_true', help='bump the patch in every declared place')
    ap.add_argument('--package', action='append', choices=DEPLOY_VERSION_PACKAGES,
                    help='with --bump: which package to bump, repeatable (default: core)')
    ns = ap.parse_args(argv)
    if ns.bump:
        got = deploy_version_bump(ns.root, packages=tuple(ns.package) if ns.package else None)
        if not got['ok']:
            print(f'FAILED: {got["error"]}')
            return 1
        print(f'{got["old"]} -> {got["new"]}: ' + ', '.join(got['files']))
        return 0
    declared = deploy_version_read(ns.root)
    for key, value in declared.items():
        print(f'{key}: {value or "—"}')
    tools = _tools_declared(ns.root)
    if tools:
        print(f'tools: {tools}')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
