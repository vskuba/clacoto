"""
Per-repo semver: read the declared versions, bump the patch on land, tag locally.

Search: version bump on land, pyproject plugin.json version sync, local release tag,
semver patch bump, read repo version declarations.

Each repository carries its own version (`docs/ecosystem.md` §4); compatibility across the
ecosystem is the base's API level, not these numbers. The version lives in `pyproject.toml`
and — for a plugin repo — `.claude-plugin/plugin.json`, kept equal (the precheck `plugin`
check stops a difference); a layer checkout also mirrors it into the `CLACOTO_BASE_VERSION`
constant of `clacoto_extensions.py` (the suite holds the three equal).

The bump cannot be forgotten: `deploy_integrate --land` runs `deploy_version_release` after
the fast-forward — it bumps the PATCH in every declared place, regenerates the layer's
generated docs (the About page renders the base version), commits the bump with the profile
identity and tags `vX.Y.Z` **locally**. Nothing is pushed. `--no-bump` opts out; a landing
that brought no commits does not bump; a repo that declares no version skips.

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

from clacoto.deploy_.deploy_regen import _regen_env
from clacoto_tools.git_.git_command import git_command_ask, git_command_run

# The places a repo declares its version: the packaging file, the plugin manifest, and the
# checkout constant of a layer repo (the file is absent in an extension — '' then).
DEPLOY_VERSION_PYPROJECT = 'pyproject.toml'
DEPLOY_VERSION_PLUGIN = '.claude-plugin/plugin.json'
DEPLOY_VERSION_CONSTANT_FILE = 'src/clacoto/clacoto/clacoto_extensions.py'
DEPLOY_VERSION_CONSTANT = 'CLACOTO_BASE_VERSION'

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


def deploy_version_bump(root, python=None) -> dict:
    """Bump the PATCH in every declared place and regenerate the layer's generated docs.

    Search: bump repo patch version, sync pyproject plugin.json constant, bump on land.

    Args:
        root: the repository whose version is bumped (its main checkout at land time).
        python: the interpreter for the docs regeneration; None — this process's one.

    Returns:
        dict: `{'ok', 'old', 'new', 'files', 'error'}` — `files` are the repo-relative
        paths the bump changed (the version files plus whatever the regeneration rewrote).
        Refuses (ok False, a reason in `error`) when nothing is declared, the version is not
        full semver, or the declarations differ. Pure file edits: no git write here.
    """
    root = Path(root).resolve()
    res = {'ok': False, 'old': '', 'new': '', 'files': [], 'error': ''}
    declared = deploy_version_read(root)
    old = declared['pyproject'] or declared['plugin']
    if not old:
        res['error'] = 'no version declared (pyproject.toml / plugin.json) — nothing to bump'
        return res
    match = DEPLOY_VERSION_SEMVER.match(old)
    if not match:
        res['error'] = f'version {old!r} is not full semver X.Y.Z — bump it by hand'
        return res
    if declared['pyproject'] and declared['plugin'] and declared['pyproject'] != declared['plugin']:
        res['error'] = (f'versions differ: pyproject {declared["pyproject"]}, '
                        f'plugin.json {declared["plugin"]} — equalize them first')
        return res
    new = f'{match.group(1)}.{match.group(2)}.{int(match.group(3)) + 1}'
    res['old'], res['new'] = old, new
    writes = _version_writes(root, declared, old, new)
    if isinstance(writes, str):
        res['error'] = writes
        return res
    for path, text in writes:
        path.write_text(text, encoding='utf-8')
    regen = _regen_docs(root, python)
    if regen is not None:
        res['error'] = regen
        return res
    res['files'] = _changed_files(root, [str(path.relative_to(root)) for path, _ in writes])
    res['ok'] = True
    return res


def deploy_version_release(repo, identity=None, python=None) -> dict:
    """Bump the patch, commit the bump and tag it locally — the release half of a land.

    Search: release on land, bump commit tag local, land version release step.

    Args:
        repo: the repository to release (the main checkout, just fast-forwarded).
        identity: `{'name', 'email'}` for the bump commit (the profile's); None — the
            repo's own git identity. Never pushed.
        python: the interpreter for the docs regeneration; None — this process's one.

    Returns:
        dict: `{'ok', 'skipped', 'old', 'new', 'tag', 'commit', 'files', 'error'}`.
        `skipped` — the repo declares no version (ok True, nothing done). An existing tag
        is never moved: the commit lands, the tag step notes it. A bump refusal leaves the
        edits in the tree and reports the reason — the caller decides (the work already
        landed; a dirty tree refuses the next land until a human looks).
    """
    repo = Path(repo).resolve()
    res = {'ok': False, 'skipped': False, 'old': '', 'new': '', 'tag': '', 'commit': '',
           'files': [], 'error': ''}
    bumped = deploy_version_bump(repo, python=python)
    if not bumped['ok'] and bumped['error'].startswith('no version declared'):
        res.update(ok=True, skipped=True, error=bumped['error'])
        return res
    if not bumped['ok']:
        res['error'] = bumped['error']
        return res
    res.update(old=bumped['old'], new=bumped['new'], files=bumped['files'])
    env = _release_env(identity)
    rc, _, err = git_command_run(repo, 'add', '-u', env=env)
    if rc != 0:
        res['error'] = f'git add failed: {err.strip()}'
        return res
    rc, _, err = git_command_run(repo, 'commit', '-m', f'release: v{res["new"]}', env=env)
    if rc != 0:
        res['error'] = f'git commit failed: {err.strip()}'
        return res
    res['commit'] = git_command_ask(repo, 'rev-parse', 'HEAD')
    tag = f'v{res["new"]}'
    if git_command_ask(repo, 'rev-parse', '--verify', f'refs/tags/{tag}'):
        res['error'] = f'tag {tag} already exists — not moved'
        res['ok'] = True
        return res
    rc, _, err = git_command_run(repo, 'tag', '-a', tag, '-m', f'release {tag}', env=env)
    if rc != 0:
        res['error'] = f'git tag failed: {err.strip()}'
        return res
    res['tag'] = tag
    res['ok'] = True
    return res


def _version_writes(root: Path, declared: dict, old: str, new: str):
    """The (path, new text) pairs of a bump, verified in memory; a reason string on refusal."""
    writes = []
    if declared['pyproject']:
        path = root / DEPLOY_VERSION_PYPROJECT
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
    """The repo-relative paths a bump changed: git's answer, else the written paths."""
    got = git_command_ask(root, 'diff', '--name-only')
    if got:
        return sorted({*got.splitlines(), *written})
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
                                 description='Per-repo semver: read the declarations, bump the patch.')
    ap.add_argument('root', nargs='?', default='.', help='the repository (default: cwd)')
    ap.add_argument('--bump', action='store_true', help='bump the patch in every declared place')
    ns = ap.parse_args(argv)
    if ns.bump:
        got = deploy_version_bump(ns.root)
        if not got['ok']:
            print(f'FAILED: {got["error"]}')
            return 1
        print(f'{got["old"]} -> {got["new"]}: ' + ', '.join(got['files']))
        return 0
    declared = deploy_version_read(ns.root)
    for key, value in declared.items():
        print(f'{key}: {value or "—"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
