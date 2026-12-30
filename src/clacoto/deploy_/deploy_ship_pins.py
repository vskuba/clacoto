"""Consumer pins: discovery, URL matching, the pin-bump worktree branches.
Search: bump a pinned git dependency, prepare pin worktree branches, relock consumers,
discover consumer repos that pin this repo.
Documentation: deploy_ship
Finds the repositories that pin this one in `pyproject.toml` or `requirements-pinned.txt`,
replaces the rev, regenerates the lock/export and goldens, and commits a branch in a worktree.
It never lands or pushes a consumer.
"""
import re
import shlex
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from clacoto.deploy_.deploy_dependent import deploy_dependent_roots
from clacoto.deploy_.deploy_command import (
    DEPLOY_COMMAND_TIMEOUT,
    DEPLOY_COMMAND_GIT_TIMEOUT,
    DeployCommandLog,
    deploy_command_row,
    deploy_command_run,
    deploy_command_tail,
)
from clacoto.deploy_.deploy_git import (
    deploy_git_commit_env,
    deploy_git_need,
)
from clacoto.deploy_.deploy_meta import deploy_meta_fill
from clacoto.deploy_.deploy_place import deploy_place
from clacoto.deploy_.deploy_remote import (
    deploy_remote_repo_urls,
    deploy_remote_url_matches,
)
from clacoto.deploy_.deploy_integrate import deploy_integrate_profile
from clacoto.deploy_.deploy_lock import (
    DEPLOY_LOCK_EXPORT,
    deploy_lock_commands,
    deploy_lock_regenerate,
)
from clacoto.deploy_.deploy_profile import deploy_profile_command, deploy_profile_env
from clacoto.deploy_.deploy_workdirs import deploy_workdirs_root
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto_tools.git_.git_command import git_command_ask
from clacoto_tools.git_.git_ref import (
    git_ref_branch,
    git_ref_default_branch,
    git_ref_rev_parse,
)
from clacoto_tools.git_.git_worktree import git_worktree_create, git_worktree_main_root

DEPLOY_SHIP_PIN_FILES = ('pyproject.toml', 'requirements-pinned.txt')
_GIT_PIN = re.compile(
    r'git\+(?P<url>[^\s"\']+?)@(?P<rev>[0-9a-fA-F]{7,64})(?P<tail>(?:#[^\s"\']*)?)')
_UV_SOURCE = re.compile(
    r'(?P<head>\bgit\s*=\s*["\'](?P<url>[^"\']+)["\'][^\n}]*?\brev\s*=\s*["\'])(?P<rev>[0-9a-fA-F]{7,64})(?P<tail>["\'])')


def deploy_ship_pins(repo, worktree_root='', dry_run=False, claude_home=None) -> dict:
    """Prepare a pin-bump worktree branch in every consumer repo that pins THIS repo.

    Search: bump a pinned git dependency and relock, update consumer pins, prepare pin worktree
    branches, relock consumers, regenerate consumer goldens.
    """
    out = {
        'ok': False,
        'repo': '',
        'main': '',
        'head': '',
        'rows': [],
        'consumers': [],
        'error': '',
    }
    try:
        place = deploy_place(Path(repo).resolve())
        git_main = config_root_main_root(Path(place['git_root']).resolve())
        main = git_main / place['subdir'] if place['subdir'] else git_main
        if not config_root_git(git_main, 'rev-parse', '--git-dir'):
            raise RuntimeError(f'{git_main} is not a git repository')
        head = git_ref_rev_parse(git_main, git_ref_default_branch(git_main))
        base = deploy_workdirs_root(worktree_root)
        out.update(ok=True, repo=main.name, main=str(main), head=head)
        log = DeployCommandLog(None)
        plans = _ship_pin_plans(main, head, base, git_root=git_main)
        out['consumers'] = [
            {'root': str(one['root']), 'revs': one['revs']} for one in plans
        ]
        if dry_run:
            out['rows'] = [
                {
                    'root': str(one['root']),
                    'branch': one['branch'],
                    'worktree': str(base / f'{one["root"].name}-ship-pins'),
                    'pins': one['revs'],
                    'commit': '',
                    'ok': True,
                    'error': '',
                    'commands': one['commands'],
                }
                for one in plans
            ]
            return out
        if plans:
            with ThreadPoolExecutor(max_workers=min(4, len(plans))) as pool:
                out['rows'] = list(pool.map(
                    lambda one: _ship_pin_consumer(one, head, log), plans))
            bad = [one for one in out['rows'] if not one['ok']]
            out['ok'] = not bad
            out['error'] = bad[0]['error'] if bad else ''
            return out
    except Exception as bad:                         # noqa: BLE001 — one report, not a traceback
        out.update(ok=False, error=str(bad) or type(bad).__name__)
        return out
    return out


def _ship_pins_step(res, log, main, head, worktree_root, dry_run):
    started = time.monotonic()
    got = deploy_ship_pins(str(main), worktree_root=worktree_root, dry_run=dry_run)
    res['pins'] = got.get('rows') or []
    if not got.get('ok'):
        message = got.get('error') or 'pins failed'
        return deploy_command_row(
            res, 'pins', started, 'failed', message, reason='pins_failed',
            error=message, tail=message)
    rows = got.get('rows') or []
    if not rows:
        return deploy_command_row(
            res, 'pins', started, 'skipped', 'no consumer repo pins this repo',
            reason='no_consumers')
    if dry_run:
        for one in rows:
            res['commands'].extend(one.get('commands') or [])
        detail = '; '.join(
            f'{Path(one["root"]).name}: {one["branch"]}' for one in rows)
        return deploy_command_row(
            res, 'pins', started, 'skipped', detail, reason='dry-run')
    detail = '; '.join(
        f'{Path(one["root"]).name}: branch {one["branch"]} at '
        f'{(one.get("commit") or got.get("head") or "")[:12]}'
        for one in rows)
    return deploy_command_row(res, 'pins', started, 'ok', detail, reason='')


def _ship_pin_plans(main, new_rev, base, git_root=None):
    urls = deploy_remote_repo_urls(main)
    plans = []
    own_roots = {Path(main).resolve()}
    if git_root is not None:
        own_roots.add(Path(git_root).resolve())
    for root in deploy_dependent_roots():
        root = Path(root)
        try:
            consumer = config_root_main_root(root.resolve())
        except (RuntimeError, OSError):
            consumer = root
        if not consumer.is_dir() or consumer.resolve() in own_roots:
            continue
        revs, old = _ship_pin_revs(consumer, urls)
        if not revs:
            continue
        branch = f'ship-pins-{new_rev[:12]}'
        worktree = base / f'{consumer.name}-ship-pins'
        commands = [
            f'git -C {shlex.quote(str(consumer))} worktree add '
            f'{shlex.quote(str(worktree))} {shlex.quote(branch)}'
        ]
        if (consumer / 'pyproject.toml').is_file() or (consumer / 'uv.lock').is_file():
            default = git_ref_default_branch(consumer)
            header = git_command_ask(consumer, 'show', f'{default}:{DEPLOY_LOCK_EXPORT}')
            commands.extend(
                f'cd {shlex.quote(str(worktree))} && {one}'
                for one in deploy_lock_commands(worktree, header=header))
        goldens = deploy_integrate_profile(consumer).get('regen_goldens')
        if goldens:
            argv = deploy_profile_command(goldens, deploy_meta_fill(consumer, worktree))
            commands.append(f'cd {shlex.quote(str(worktree))} && {shlex.join(argv)}')
        commands.append(
            f'git -C {shlex.quote(str(worktree))} add -A && git -C '
            f'{shlex.quote(str(worktree))} commit -m "chore: bump pins to {new_rev[:12]}"')
        plans.append({
            'root': consumer,
            'revs': revs,
            'old': old,
            'branch': branch,
            'worktree': worktree,
            'commands': commands,
            'urls': urls,
        })
    return plans


def _ship_pin_consumer(plan, new_rev, log):
    consumer = plan['root']
    row = {
        'root': str(consumer),
        'branch': plan['branch'],
        'worktree': str(plan['worktree']),
        'pins': plan['revs'],
        'commit': '',
        'ok': False,
        'error': '',
    }
    try:
        default = git_ref_default_branch(consumer)
        worktree = plan['worktree']
        if worktree.exists():
            if git_worktree_main_root(worktree) != consumer:
                raise RuntimeError(f'{worktree} is not a worktree of {consumer}')
            here = git_ref_branch(worktree)
            if here != plan['branch']:
                raise RuntimeError(
                    f'{worktree} is on {here!r}, not {plan["branch"]!r}')
        else:
            git_worktree_create(consumer, worktree, plan['branch'], base=default)
        urls = plan['urls']
        changed = []
        for rel in DEPLOY_SHIP_PIN_FILES:
            path = worktree / rel
            if not path.is_file():
                continue
            text = path.read_text(encoding='utf-8')
            updated, _count = _ship_pin_replace_text(text, urls, new_rev)
            if updated != text:
                path.write_text(updated, encoding='utf-8')
                changed.append(rel)
        profile = deploy_integrate_profile(worktree)
        if (worktree / 'pyproject.toml').is_file() or (worktree / 'uv.lock').is_file():
            regen = deploy_lock_regenerate(str(worktree))
            log.write(f'# pins {consumer.name}: {"; ".join(regen.get("commands") or [])}')
            if regen.get('error'):
                raise RuntimeError(f'uv lock/export failed: {regen["error"]}')
            lock_note = 'lock/export regenerated'
        else:
            lock_note = 'no pyproject/uv.lock — pinned export edited directly'
        goldens = profile.get('regen_goldens')
        if goldens:
            argv = deploy_profile_command(goldens, deploy_meta_fill(consumer, worktree))
            display = shlex.join(argv)
            done = deploy_command_run(
                argv, cwd=worktree, env=deploy_profile_env(), log=log,
                timeout=DEPLOY_COMMAND_TIMEOUT, display=display)
            if done['rc'] != 0:
                raise RuntimeError(
                    f'regen_goldens failed (rc {done["rc"]}): '
                    f'{deploy_command_tail(done["out"], 1)}')
            log.write(f'# pins {consumer.name}: regen_goldens ok')
        if git_command_ask(worktree, 'status', '--porcelain'):
            deploy_git_need(worktree, 'add', '-A')
            done = deploy_command_run(
                ['git', '-C', str(worktree), 'commit', '-m',
                 f'chore: bump pins to {new_rev[:12]}'],
                cwd=worktree,
                env=deploy_git_commit_env(worktree, profile),
                log=log,
                timeout=DEPLOY_COMMAND_GIT_TIMEOUT,
            )
            if done['rc'] != 0:
                raise RuntimeError(
                    f'git commit failed (rc {done["rc"]}): '
                    f'{deploy_command_tail(done["out"], 1)}')
        row['commit'] = git_command_ask(worktree, 'rev-parse', 'HEAD')
        row['pins'] = _ship_pin_revs(worktree, urls)[0] or plan['revs']
        row.update(
            ok=True,
            detail=f'{plan["branch"]} at {row["commit"][:12]}; {lock_note}',
        )
        return row
    except Exception as bad:                         # noqa: BLE001 — one consumer's failure is its row
        row['error'] = str(bad) or type(bad).__name__
        return row


def _ship_pin_revs(root, urls):
    revs, old = [], []
    root = Path(root)
    for rel in DEPLOY_SHIP_PIN_FILES:
        try:
            text = (root / rel).read_text(encoding='utf-8')
        except OSError:
            continue
        for pattern in (_GIT_PIN, _UV_SOURCE):
            for match in pattern.finditer(text):
                if deploy_remote_url_matches(match.group('url'), urls):
                    revs.append(match.group('rev'))
                    old.append((rel, match.group('rev')))
    return revs, old


def _ship_pin_replace_text(text, urls, new_rev):
    count = 0

    def string_repl(match):
        nonlocal count
        if not deploy_remote_url_matches(match.group('url'), urls):
            return match.group(0)
        count += 1
        return f'git+{match.group("url")}@{new_rev}{match.group("tail")}'

    def source_repl(match):
        nonlocal count
        if not deploy_remote_url_matches(match.group('url'), urls):
            return match.group(0)
        count += 1
        return f'{match.group("head")}{new_rev}{match.group("tail")}'

    return _UV_SOURCE.sub(source_repl, _GIT_PIN.sub(string_repl, text)), count


def _ship_pin_scan(main, head):
    urls = deploy_remote_repo_urls(main)
    place = deploy_place(main)
    own_roots = {Path(main).resolve(), Path(place['git_root']).resolve()}
    out = []
    for root in deploy_dependent_roots():
        try:
            consumer = config_root_main_root(Path(root).resolve())
        except (RuntimeError, OSError):
            consumer = Path(root)
        if not consumer.is_dir() or consumer.resolve() in own_roots:
            continue
        revs, old = _ship_pin_revs(consumer, urls)
        if revs:
            out.append({
                'root': str(consumer),
                'revs': revs,
                'current': all(rev == head for rev in revs),
                'pins': [{'file': one[0], 'rev': one[1]} for one in old],
            })
    return out
