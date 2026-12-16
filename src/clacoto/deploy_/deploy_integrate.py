"""The integration loop in one command: worktree, cherry-picks, checks, identity, land.

Search: integrate branches into the default branch, cherry-pick into an integration worktree,
run repo checks before landing, land an integration branch fast-forward, deploy integrate loop.

The orchestrator's loop, done by hand dozens of times a day: raise a scratch worktree,
fast-forward it to the default branch, cherry-pick the given commits (a branch — its commits
ahead of the default, in order), run the repo's checks, verify the new commits' identity, and
only then land the result into the main checkout. The first failure stops the run with a clear
report; the default branch is never touched before `--land`, and never pushed.

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke]

## The steps

| Step       | What happens                                                                    |
|------------|---------------------------------------------------------------------------------|
| worktree   | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the default branch |
| pick       | cherry-pick each ref; a local branch expands to `default..branch`, oldest first |
| precheck   | the profile's `precheck` command (layer default: `deploy_precheck`)             |
| lint       | the profile's `lint` command, when set                                          |
| test       | the profile's `test` command (layer default: the suite under a systemd memory scope) |
| smoke      | the profile's `smoke` command (layer default: `deploy_smoke`); `--no-smoke` skips |
| identity   | every new commit's author and committer e-mail matches the profile's `identity_email` |
| land       | with `--land`: `merge --ff-only` into the default branch of the MAIN checkout, and only when it has no tracked changes, is on the default branch, and the branch did not move meanwhile |

The report header always names the commits the integration branch has AHEAD of the default
branch, with their subjects, and the land step repeats them: leftover picks of a failed run
are no longer picked, but they are still on the branch and still land — so what lands is shown.

## The per-repo profile

`<repo>/.clacoto/dsh.json` — keys `precheck`, `lint`, `test`, `smoke` (a shell string or an argv
list) plus optional `identity_email` and `identity_name`. A string runs through `bash -c`, so
env assignments work; `{python}`, `{repo}` and `{worktree}` are substituted (the main checkout's
interpreter, the main checkout, the integration worktree). No profile — defaults for a
clacoto-layer checkout (the structural signs of `deploy_smoke_applies`); a repo that is neither
a layer checkout nor carries a profile stops with a clear report: there is nothing to verify.

⚠⚠ The integration branch is **scratch**: when it cannot fast-forward to the default branch
(leftover picks of a failed run), it is reset to it — otherwise one failed run would block every
next one. A dirty integration worktree is never reset: that may be human work, the run stops.
⚠ The checks run in the integration worktree, under the main checkout's interpreter, with a
sanitized environment: `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*` are dropped
from the inherited environment — a `PYTHONPATH` pointing at another checkout makes the suite
collect the wrong modules. A command that needs one of them sets it explicitly itself (the
layer defaults do: `PYTHONPATH=src:.`). The suite command carries its own memory scope
(`systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0`), and the DBus session
address is supplied when the environment lacks it.
⚠ On a conflict the mechanical hunks are tried first (`git_.git_conflict`: identical sides,
one-sided changes, additive unions — registry tails, table rows, imports). A fully resolved
pick is staged and continued — the author stays the original's, the committer is the profile
identity when set, else the current one — and the pick row says `auto-resolved N hunk(s)`;
the checks after it are the safety net. Anything unresolved aborts the pick as before: the
report names the files, the hunk counts and every unresolved hunk with its base/ours/theirs
excerpts; the default branch stays untouched. A commit already in the default branch (or
already applied under another sha) is skipped with a note saying where it really is — the
default branch, or the integration branch ahead of it; re-running the same command after
`--land` is a green no-op, not a failure. On a failing check the tail of its output is printed
and the full output saved under `/tmp` (the base directory of the worktrees).
⚠ `--land` refuses a main checkout with tracked changes (`git status --porcelain
--untracked-files=no`), a checkout on another branch, and a default branch that moved during
the run. Untracked files do not block the landing: an ff-only merge does not touch them, and
git itself refuses if one would be overwritten. Nothing is ever pushed; no ref other than
the integration branch and (with `--land`) the default branch is ever written.
"""
import argparse
import getpass
import json
import os
import subprocess
import sys
import time

from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.config_.config_root import config_root_git, config_root_main_root
from clacoto.deploy_.deploy_smoke import deploy_smoke_applies
from clacoto.git_.git_conflict import git_conflict_format, git_conflict_resolve
from clacoto.project.project_setup import project_setup_python

# The per-repo check profile: commands and the identity the new commits must carry.
DEPLOY_INTEGRATE_PROFILE = '.clacoto/dsh.json'

# The check steps in run order: fast static checks first, the suite last but for the smoke.
DEPLOY_INTEGRATE_CHECKS = ('precheck', 'lint', 'test', 'smoke')

# One check's ceiling, seconds: the suite of a live repo takes minutes, a hang must not hold
# the loop forever. Git questions get their own, shorter ceiling.
DEPLOY_INTEGRATE_CHECK_TIMEOUT = 3600.0
DEPLOY_INTEGRATE_GIT_TIMEOUT = 120.0

# How many tail lines of a failing output are printed; the whole output goes to the log file.
DEPLOY_INTEGRATE_TAIL = 20

# Inherited variables that must not leak into the checks: a PYTHONPATH pointing at another
# checkout makes the suite collect the wrong modules. A command that needs one sets it
# explicitly itself (a shell assignment or `env`), which the drop does not touch.
DEPLOY_INTEGRATE_ENV_DROP = ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV')
DEPLOY_INTEGRATE_ENV_DROP_PREFIXES = ('PYTEST_',)

# The default commands for a clacoto-layer checkout without a profile. `{python}` is the main
# checkout's interpreter. `lint` has no default: the precheck already carries the lint lane.
DEPLOY_INTEGRATE_LAYER_DEFAULTS = {
    'precheck': 'PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_precheck .',
    'test': ('systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=0 '
             '{python} -m pytest -q -p no:cacheprovider -n 8'),
    'smoke': 'PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_smoke .',
}


def deploy_integrate(repo, refs, land=False, no_smoke=False, worktree_root='') -> dict:
    """Run the whole integration loop over `repo`; the first failure stops it with a report.

    Search: integrate commits into the default branch, cherry-pick and check before landing,
    the orchestrator integration loop, land an integration branch fast-forward.

    Args:
        repo: the repository to integrate into (its main checkout is resolved from any worktree).
        refs: commits or local branches; a branch expands to its commits ahead of the default
            branch, oldest first.
        land: with True, fast-forward the default branch of the MAIN checkout to the result —
            only when that checkout has no tracked changes, is on the default branch, and it
            did not move.
        no_smoke: skip the smoke check.
        worktree_root: base directory of the stable worktree path; empty — `/tmp/<user>`.

    Returns:
        dict: `{'ok', 'repo', 'main', 'worktree', 'branch', 'default', 'picked', 'ahead',
        'head', 'steps': [{'step', 'result', 'sec', 'detail'}], 'error', 'log'}` — `result`
        is `ok`/`fail`/`skip`, `ahead` lists the commits the integration branch has ahead of
        the default branch as `'<sha> <subject>'` (oldest first, what a landing would bring),
        `log` names the saved output of a failing check (empty otherwise).

    ⚠ Nothing is pushed and no foreign ref is written: the integration branch is the tool's
    own, the default branch moves only under `--land` and only fast-forward.
    """
    main = config_root_main_root(Path(repo).resolve())
    if not config_root_git(main, 'rev-parse', '--git-dir'):
        raise RuntimeError(f'{main} is not a git repository')
    if not refs:
        raise RuntimeError('name at least one commit or branch to integrate')
    name = main.name
    base = Path(worktree_root) if worktree_root else Path('/tmp') / getpass.getuser()
    res = {'ok': False, 'repo': name, 'main': str(main), 'worktree': str(base / f'{name}-integrate'),
           'branch': f'{name}-integrate', 'default': '', 'picked': [], 'ahead': [], 'head': '',
           'steps': [], 'error': '', 'log': ''}
    try:
        res['default'] = _default_branch(main)
        base_tip = _git(main, 'rev-parse', res['default'])
        profile = deploy_integrate_profile(main)
        _phase(res, 'worktree', _worktree, res, main, base_tip)
        _phase(res, 'pick', _pick, res, main, refs, profile)
        # What a landing would bring: leftover picks of a failed run are no longer picked,
        # but they are still on the branch — the report must always show them.
        res['ahead'] = _ahead(res['worktree'], res['default'])
        _checks(res, main, profile, no_smoke, base)
        _phase(res, 'identity', _identity, res, profile)
        if land:
            _phase(res, 'land', _land, res, main, base_tip)
        else:
            res['head'] = _git(res['worktree'], 'rev-parse', 'HEAD')
            _row(res, 'land', time.monotonic(), 'skip',
                 f'not requested; {res["branch"]} at {res["head"][:12]}')
        res['ok'] = True
    except RuntimeError as err:
        res['error'] = str(err)
    return res


def deploy_integrate_profile(root) -> dict:
    """The repo's check profile from `.clacoto/dsh.json`; no file or broken JSON — an empty dict.

    Search: read the repo check profile, dsh.json commands, per-repo test precheck smoke lint.

    The keys the loop reads: `precheck`, `lint`, `test`, `smoke` (a shell string or an argv
    list), `identity_email`, `identity_name`. Foreign keys are kept but never read here.
    A broken file is an empty profile, not a crash: the caller decides whether defaults apply.
    """
    try:
        with open(Path(root) / DEPLOY_INTEGRATE_PROFILE, encoding='utf-8') as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def deploy_integrate_format(res: dict) -> str:
    """The run as a short table — step, result, time — and the failure report under it.

    Search: integration report table, integrate step results, integration failure tail.

    The header names the commits the integration branch has ahead of the default branch,
    with their subjects: leftover picks of a failed run are no longer picked but still land,
    so what a landing brings is always shown.
    """
    lines = [f'integrate {res["repo"]}: {len(res["picked"])} commit(s) picked on {res["branch"]}']
    ahead = res.get('ahead') or []
    if ahead:
        lines.append(f'ahead of {res["default"]} ({len(ahead)} commit(s), what a landing brings):')
        lines.extend(f'  {one}' for one in ahead)
    lines += [f'worktree: {res["worktree"]}',
              f'{"step":<12} {"result":<7} {"time":>7}']
    for one in res['steps']:
        lines.append(f'{one["step"]:<12} {one["result"]:<7} {one["sec"]:>6.2f}s'
                     + (f'  {one["detail"]}' if one['detail'] else ''))
    if res['ok']:
        lines.append(f'ok: HEAD {res["head"][:12]}')
    else:
        lines.append(f'FAILED: {res["error"]}')
    return '\n'.join(lines)


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_integrate',
        description='The integration loop: worktree, cherry-picks, checks, identity, land.')
    ap.add_argument('repo', help='the repository to integrate into')
    ap.add_argument('refs', nargs='+', help='commits or branches; a branch — its commits ahead '
                    'of the default branch, in order')
    ap.add_argument('--land', action='store_true',
                    help='fast-forward the default branch of the main checkout to the result')
    ap.add_argument('--no-smoke', action='store_true', help='skip the smoke check')
    ns = ap.parse_args(argv)
    res = deploy_integrate(ns.repo, ns.refs, land=ns.land, no_smoke=ns.no_smoke)
    print(deploy_integrate_format(res))
    return 0 if res['ok'] else 1


def _phase(res: dict, name: str, fn, *args) -> None:
    """Run one phase; a refusal becomes a `fail` row before it stops the run."""
    started = time.monotonic()
    try:
        fn(*args)
    except RuntimeError as err:
        _row(res, name, started, 'fail', str(err).splitlines()[0])
        raise


def _default_branch(main: Path) -> str:
    """The repo's local default branch: origin/HEAD's target, else the first of master/main."""
    head = config_root_git(main, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    if head and '/' in head:
        name = head.split('/', 1)[1]
        if config_root_git(main, 'rev-parse', '--verify', f'refs/heads/{name}'):
            return name
    for name in ('master', 'main'):
        if config_root_git(main, 'rev-parse', '--verify', f'refs/heads/{name}'):
            return name
    raise RuntimeError(f'no default branch found in {main} (no origin/HEAD, no master/main)')


def _worktree(res: dict, main: Path, base_tip: str) -> None:
    """Reuse or create the stable integration worktree and align its branch to the default."""
    started = time.monotonic()
    wt = Path(res['worktree'])
    if wt.exists():
        if config_root_main_root(wt) != main:
            raise RuntimeError(f'{wt} exists but is not a worktree of {main} — move it away')
        here = config_root_git(wt, 'symbolic-ref', '--short', 'HEAD')
        if here != res['branch']:
            raise RuntimeError(f'{wt} is on branch {here!r}, not {res["branch"]!r} — move it away')
        if config_root_git(wt, 'status', '--porcelain'):
            raise RuntimeError(f'the integration worktree {wt} is dirty — clean it first')
        detail = 'reused'
    else:
        _git(main, 'worktree', 'prune')
        if config_root_git(main, 'rev-parse', '--verify', f'refs/heads/{res["branch"]}'):
            _git(main, 'worktree', 'add', str(wt), res['branch'])
        else:
            _git(main, 'worktree', 'add', '-b', res['branch'], str(wt), res['default'])
        detail = 'created'
    if _git(wt, 'rev-parse', 'HEAD') != base_tip:
        try:
            _git(wt, 'merge', '--ff-only', res['default'])
            detail += f', fast-forwarded to {res["default"]} {base_tip[:12]}'
        except RuntimeError:
            # The branch is scratch: leftover picks of a failed run must not block the next run.
            _git(wt, 'reset', '--hard', res['default'])
            detail += f', reset to {res["default"]} {base_tip[:12]} (leftover picks discarded)'
    else:
        detail += f', at {res["default"]} {base_tip[:12]}'
    _row(res, 'worktree', started, 'ok', detail)


def _pick(res: dict, main: Path, refs: list, profile: dict) -> None:
    """Cherry-pick the refs onto the integration branch; mechanical conflicts are auto-resolved,
    the rest abort and are reported."""
    started = time.monotonic()
    wt = res['worktree']
    shas, notes = [], []
    for ref in refs:
        if config_root_git(wt, 'rev-parse', '--verify', f'refs/heads/{ref}'):
            ahead = _git(wt, 'rev-list', '--reverse', f'{res["default"]}..{ref}').split()
            if not ahead:
                notes.append(f'{ref}: nothing ahead of {res["default"]}')
            shas += ahead
        else:
            sha = config_root_git(wt, 'rev-parse', '--verify', f'{ref}^{{commit}}')
            if not sha:
                raise RuntimeError(f'unknown ref {ref!r} in {main}')
            shas.append(sha)
    env = _pick_env(wt, profile)
    picked = []
    for sha in shas:
        if _ancestor(wt, sha):
            where = (f'already in {res["default"]}' if _ancestor(wt, sha, res['default'])
                     else f'already on {res["branch"]} (ahead of {res["default"]})')
            notes.append(f'{sha[:12]}: {where} — skipped')
            continue
        try:
            _git(wt, 'cherry-pick', sha, env=env)
            picked.append(sha)
        except RuntimeError as err:
            if 'empty' in str(err):
                # The same change under another sha (a rebased twin): nothing to apply.
                _git(wt, 'cherry-pick', '--skip')
                notes.append(f'{sha[:12]}: already applied — skipped')
                continue
            conflicts = _conflicts(wt)
            resolution = _auto_resolve(wt, conflicts)
            if resolution is not None and resolution['ok'] and resolution['files']:
                _git(wt, 'add', '-u')
                try:
                    # GIT_EDITOR keeps the original message; the author stays the original's,
                    # the committer comes from `env` (the profile identity when it is set).
                    _git(wt, 'cherry-pick', '--continue', env={**env, 'GIT_EDITOR': 'true'})
                except RuntimeError as bad:
                    if 'empty' in str(bad):
                        _git(wt, 'cherry-pick', '--skip')
                        notes.append(f'{sha[:12]}: already applied — skipped (the union emptied the pick)')
                        continue
                    if config_root_git(wt, 'rev-parse', '--verify', 'CHERRY_PICK_HEAD'):
                        _git(wt, 'cherry-pick', '--abort')
                    raise RuntimeError(f'cherry-pick {sha[:12]} continue failed after '
                                       f'auto-resolve: {bad}') from bad
                picked.append(sha)
                notes.append(f'{sha[:12]}: auto-resolved {resolution["resolved_hunks"]} hunk(s)')
                continue
            if config_root_git(wt, 'rev-parse', '--verify', 'CHERRY_PICK_HEAD'):
                _git(wt, 'cherry-pick', '--abort')
            if resolution is not None:
                report = git_conflict_format(resolution)
            else:
                report = '\n'.join(f'  {file}: {hunks} hunk(s)' for file, hunks in conflicts)
            raise RuntimeError(f'cherry-pick {sha[:12]} failed: {err}'
                               + (f'\n{report}' if report else '')) from err
    res['picked'] = picked
    _row(res, 'pick', started, 'ok',
         '; '.join([f'{len(picked)} commit(s) onto {res["branch"]}', *notes]))


def _auto_resolve(wt: str, conflicts: list):
    """The mechanical resolver on a conflicted pick; no conflicts or a resolver failure — None.

    A resolver refusal must not replace the pick's own failure report: the caller aborts
    and reports the conflicts it read before the attempt.
    """
    if not conflicts:
        return None
    try:
        return git_conflict_resolve(wt)
    except RuntimeError:
        return None


def _ancestor(wt: str, sha: str, ref: str = 'HEAD') -> bool:
    """Whether the commit is already part of `ref`'s history (HEAD — the integration branch)."""
    done = subprocess.run(['git', '-C', wt, 'merge-base', '--is-ancestor', sha, ref],
                          capture_output=True, timeout=DEPLOY_INTEGRATE_GIT_TIMEOUT)
    return done.returncode == 0


def _ahead(wt: str, default: str) -> list:
    """The commits the branch has ahead of the default, oldest first, as `'<sha> <subject>'`."""
    out = _git(wt, 'log', '--reverse', '--format=%h %s', f'{default}..HEAD')
    return out.splitlines() if out else []


def _pick_env(wt: str, profile: dict) -> dict:
    """The cherry-pick environment: the profile identity as committer when it is set."""
    env = dict(os.environ)
    email = str(profile.get('identity_email') or '').strip()
    if email:
        env['GIT_COMMITTER_EMAIL'] = email
        env['GIT_COMMITTER_NAME'] = (str(profile.get('identity_name') or '').strip()
                                     or config_root_git(wt, 'config', 'user.name')
                                     or email.split('@')[0])
    return env


def _conflicts(wt: str) -> list:
    """The unmerged files with their conflict-hunk counts, read before the abort."""
    out = []
    for file in _git(wt, 'diff', '--name-only', '--diff-filter=U').splitlines():
        path = Path(wt) / file
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            text = ''
        out.append((file, sum(1 for line in text.splitlines() if line.startswith('<<<<<<<'))))
    return out


def _checks(res: dict, main: Path, profile: dict, no_smoke: bool, base: Path) -> None:
    """Run the profile's checks in the integration worktree; the first failure stops the run.

    The environment is sanitized (`_check_env`): inherited `PYTHONPATH`, `PYTHONHOME`,
    `VIRTUAL_ENV` and `PYTEST_*` never reach a check unless the command sets them itself.
    """
    wt = Path(res['worktree'])
    layer = deploy_smoke_applies(wt)
    if not profile and not layer:
        message = (f'no checks to run: {main / DEPLOY_INTEGRATE_PROFILE} is missing and '
                   f'{main.name} is not a clacoto-layer checkout — write the profile '
                   f'(keys: {", ".join(DEPLOY_INTEGRATE_CHECKS)})')
        _row(res, 'checks', time.monotonic(), 'fail', message)
        raise RuntimeError(message)
    python = project_setup_python(str(main))
    env = _check_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    fill = {'python': python, 'repo': str(main), 'worktree': str(wt)}
    for name in DEPLOY_INTEGRATE_CHECKS:
        started = time.monotonic()
        if name == 'smoke' and no_smoke:
            _row(res, name, started, 'skip', '--no-smoke')
            continue
        cmd = profile.get(name) or (DEPLOY_INTEGRATE_LAYER_DEFAULTS.get(name, '') if layer else '')
        if not cmd:
            _row(res, name, started, 'skip', 'not in the profile')
            continue
        argv = _check_argv(cmd, fill)
        rc, out = _check_run(argv, wt, env)
        if rc != 0:
            log = base / f'{res["repo"]}-integrate-{name}-{time.strftime("%Y%m%d-%H%M%S")}.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(out, encoding='utf-8')
            res['log'] = str(log)
            tail = '\n'.join(out.splitlines()[-DEPLOY_INTEGRATE_TAIL:])
            _row(res, name, started, 'fail', f'rc {rc}; full output: {log}')
            raise RuntimeError(f'{name} failed (rc {rc if rc is not None else "timeout"}), '
                               f'command: {" ".join(argv)}\ntail:\n{tail}\nfull output: {log}')
        last = next((line for line in reversed(out.splitlines()) if line.strip()), '')
        _row(res, name, started, 'ok', last[:120])


def _check_argv(cmd, fill: dict) -> list:
    """A profile command as argv: a string runs through `bash -c`, a list runs as it stands.

    ⚠ Substitution by token replacement, not `str.format`: a shell command may carry its own
    braces (`awk '{print $1}'`), and `format` would read them as fields and crash.
    """
    if isinstance(cmd, str):
        return ['bash', '-c', _fill(cmd, fill)]
    if isinstance(cmd, list):
        return [_fill(str(one), fill) for one in cmd]
    raise RuntimeError(f'a check command must be a string or an argv list, '
                       f'got {type(cmd).__name__}')


def _fill(text: str, fill: dict) -> str:
    """Substitute the `{python}`/`{repo}`/`{worktree}` tokens; other braces stay as they are."""
    for key, value in fill.items():
        text = text.replace('{' + key + '}', str(value))
    return text


def _check_env() -> dict:
    """The caller's environment without the variables that would redirect the checks.

    `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*` are dropped: an inherited
    `PYTHONPATH` pointing at another checkout makes the suite collect the wrong modules.
    A profile command that needs one sets it explicitly itself — a shell assignment
    (`PYTHONPATH=src:. ...`) or an `env` wrapper — and that setting is untouched by the drop.
    """
    return {key: value for key, value in os.environ.items()
            if key not in DEPLOY_INTEGRATE_ENV_DROP
            and not key.startswith(DEPLOY_INTEGRATE_ENV_DROP_PREFIXES)}


def _check_run(argv: list, cwd: Path, env: dict) -> tuple:
    """One check command: (return code, whole output); a timeout is a failure with its partial output."""
    try:
        done = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=DEPLOY_INTEGRATE_CHECK_TIMEOUT)
    except subprocess.TimeoutExpired as bad:
        part = ''.join(one for one in (bad.stdout, bad.stderr) if isinstance(one, str))
        return None, part + f'\ntimed out after {DEPLOY_INTEGRATE_CHECK_TIMEOUT:g} s'
    except OSError as bad:
        return 127, f'could not run: {bad}'
    return done.returncode, (done.stdout or '') + (done.stderr or '')


def _identity(res: dict, profile: dict) -> None:
    """Every new commit's author and committer identity matches the profile, when it is set."""
    started = time.monotonic()
    email = str(profile.get('identity_email') or '').strip()
    if not email:
        _row(res, 'identity', started, 'skip', 'no identity_email in the profile')
        return
    want_name = str(profile.get('identity_name') or '').strip()
    new = _git(res['worktree'], 'rev-list', f'{res["default"]}..HEAD').split()
    bad = []
    for sha in new:
        ae, ce, an, cn = _git(res['worktree'], 'show', '-s', '--format=%ae%n%ce%n%an%n%cn',
                              sha).split('\n')
        if ae.lower() != email.lower() or ce.lower() != email.lower():
            bad.append(f'{sha[:12]}: author {ae}, committer {ce} — expected {email}')
        elif want_name and (an != want_name or cn != want_name):
            bad.append(f'{sha[:12]}: author name {an!r}, committer name {cn!r} — expected {want_name!r}')
    if bad:
        raise RuntimeError('identity mismatch:\n' + '\n'.join(bad))
    _row(res, 'identity', started, 'ok', f'{len(new)} commit(s) carry {email}')


def _land(res: dict, main: Path, base_tip: str) -> None:
    """Fast-forward the default branch of the MAIN checkout — only when it is safe.

    Dirty means TRACKED changes only: an ff-only merge does not touch untracked files
    (another session's notes, a stray worktree directory), and git itself refuses the
    merge when an untracked file would be overwritten.
    """
    started = time.monotonic()
    if config_root_git(main, 'status', '--porcelain', '--untracked-files=no'):
        raise RuntimeError(f'the main checkout {main} is dirty (tracked changes) — refusing to land')
    here = config_root_git(main, 'symbolic-ref', '--short', 'HEAD')
    if here != res['default']:
        raise RuntimeError(f'the main checkout is on {here!r}, not {res["default"]!r} — refusing to land')
    now = _git(main, 'rev-parse', res['default'])
    if now != base_tip:
        raise RuntimeError(f'{res["default"]} moved during the run '
                           f'({base_tip[:12]} -> {now[:12]}) — refusing to land')
    _git(main, 'merge', '--ff-only', res['branch'])
    res['head'] = _git(main, 'rev-parse', 'HEAD')
    ahead = res.get('ahead') or []
    detail = (f'landed {len(ahead)} commit(s): ' + '; '.join(ahead) + '; ' if ahead else 'landed; ')
    _row(res, 'land', started, 'ok', f'{detail}HEAD {res["head"][:12]}')


def _git(repo, *args, env=None) -> str:
    """A git command whose answer is needed; a refusal raises with git's own words."""
    try:
        done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                              timeout=DEPLOY_INTEGRATE_GIT_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError) as bad:
        raise RuntimeError(f'git {" ".join(args[:3])}: {bad}') from bad
    if done.returncode != 0:
        raise RuntimeError(f'git {" ".join(args[:3])}: '
                           f'{(done.stderr or done.stdout).strip()[:400]}')
    return done.stdout.strip()


def _row(res: dict, step: str, started: float, result: str, detail: str = '') -> None:
    """One step row of the report: the result and the seconds the step took."""
    res['steps'].append({'step': step, 'result': result,
                         'sec': round(time.monotonic() - started, 2), 'detail': detail})


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
