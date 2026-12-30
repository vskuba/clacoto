"""One run of `lekalo14 check` over a repository, with one journal event per run.

`lekalo14` is a check of its own: it runs before the tests of a landing (`deploy_precheck`) and before a
release (`deploy_ship`), never inside a test run and never from a hook. A connected project that is not
released this way is judged when the statistics are collected, once per state of its files. All start it here, so
every run is counted the same way: the repository, the stage, the result, the faults per rule.

The lock is closed (`release.lost_rules` = `stop`, the default) or open (`show`). While it is open a
lost rule is shown and passes, and every release is compared with the last one made under the closed
lock, so closing it again shows everything lost meanwhile at once.

⚠ The installed command runs in a child without `PYTHONPATH`: a folder `lekalo14` inside the judged
repository must never stand in for the checker.

Search: open or close the lekalo14 lock, lost rules shown only, run lekalo14 check, record a lekalo14 run, how many lekalo14 runs and errors.
Documentation: deploy_precheck
"""
import hashlib
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from clacoto.clacoto.clacoto_journal import clacoto_journal_append, clacoto_journal_events
from clacoto.deploy_.deploy_place import deploy_place, deploy_place_changed
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto_tools.config_.config_setting import config_setting_get

DEPLOY_LEKALO14_KIND = 'lekalo14.check'
DEPLOY_LEKALO14_SETTING = 'release.lost_rules'
DEPLOY_LEKALO14_BASES = 'pattern_lock'
DEPLOY_LEKALO14_REPORT_TIMEOUT_S = 60
_CONSENT = 'LEKALO14_CONSENT='
# what the check asks to do with one line of a pattern -> how its record begins, the line follows
_LINE_FAULTS = {'add the line': 'Line is missing: ', 'remove the line': 'Line is forbidden: '}
_FAULT = re.compile(r'(\S.*?:\d+)  (.+)')
_COUNTS = re.compile(r'(\d+) (files|patterns|validators|rules|lost)\b')


@dataclass(frozen=True)
class DeployLekalo14Lock:
    """What the lock says about a release.

    fault: why the release stops, '' — it passes; tail: the lines of `lekalo14` behind the answer.
    consent: a person has to be asked, and `tail` is the question; passed: rules are lost and only shown.
    base: the commit the state was compared with.
    """

    fault: str = ''
    tail: str = ''
    consent: bool = False
    passed: bool = False
    base: str = ''


def deploy_lekalo14_command() -> Path | None:
    """The installed `lekalo14` beside this python; None — it is not installed.

    Search: where is the lekalo14 command, is lekalo14 installed.
    """
    command = Path(sys.executable).parent / 'lekalo14'
    return command if command.is_file() else None


def deploy_lekalo14_run(root, stage: str, *args, open_since: str = '', state: str = '',
                        timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run `lekalo14 check <root> <args>` and write the run down; the answer is the finished process.

    Search: start lekalo14 check of a repository, count a run of the pattern check.

    Args:
        root: the repository to judge.
        stage: who asked — `land`, `check`, `release` or `report`.
        args: more arguments of the command (`--base`, a commit).
        open_since: the day the lock was opened: a run that found only lost rules is written down as passed.
        state: what the files looked like, for a caller that asks once per state.
        timeout: seconds before `subprocess.TimeoutExpired`; None waits for the end.
    """
    env = {name: value for name, value in os.environ.items() if name != 'PYTHONPATH'}
    began = time.monotonic()
    done = subprocess.run([str(deploy_lekalo14_command()), 'check', str(root), *args], cwd=str(root), env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
                          timeout=timeout)
    _record(Path(root), stage, done, time.monotonic() - began, open_since, state)
    return done


def deploy_lekalo14_report(roots) -> list:
    """Judge every project of `roots` whose files changed since its last run here; return the folders judged.

    Search: check connected projects with lekalo14 for the statistics, lekalo14 run of a project without a release.

    Only a project with `.lekalo14/patterns.yaml` is judged. The report never waits for it longer than
    `DEPLOY_LEKALO14_REPORT_TIMEOUT_S`, and a check that cannot start leaves the former numbers.
    """
    roots = [Path(root) for root in roots if (Path(root) / '.lekalo14/patterns.yaml').is_file()]
    if not roots or not deploy_lekalo14_command():
        return []
    seen = {}
    for event in clacoto_journal_events(DEPLOY_LEKALO14_KIND):
        payload = event.get('payload') or {}
        if payload.get('state'):
            seen[payload.get('root')] = payload['state']
    judged = []
    for root in roots:
        state = _state(root)
        if not state or seen.get(str(root)) == state:
            continue
        try:
            deploy_lekalo14_run(root, 'report', state=state, timeout=DEPLOY_LEKALO14_REPORT_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as error:
            print(f'lekalo14 check of {root.name}: {error}', file=sys.stderr, flush=True)
            continue
        judged.append(str(root))
    return judged


def deploy_lekalo14_lock(root, data_dir, repo_name: str, live: str, release: str, stage: str = 'release'):
    """Compare the rules of `root` with the last release under a closed lock; return `DeployLekalo14Lock`.

    Search: lekalo14 lock of a release, are rules lost since the live commit, open pattern lock.

    Args:
        root: the state to release.
        data_dir: the runtime data directory; it keeps the compared commit while the lock is open.
        repo_name: the repository.
        live: the commit this machine runs.
        release: the release command that the question to a person names.
        stage: who asked, for the journal.
    """
    kept = _kept_path(data_dir, repo_name)
    base = _kept_read(kept) or live
    opened = config_setting_get(DEPLOY_LEKALO14_SETTING) == 'show'
    since = time.strftime('%Y-%m-%d', time.localtime(kept.stat().st_mtime if kept.is_file() else None))
    done = deploy_lekalo14_run(root, stage, '--base', base, '--deploy', release, open_since=since if opened else '')
    said = (done.stdout + done.stderr).strip()
    if done.returncode == 0:
        return DeployLekalo14Lock(base=base, tail=next(
            (line for line in done.stdout.splitlines() if line.startswith('lock')), ''))
    lost = _only_lost(done)
    if lost and opened:
        return DeployLekalo14Lock(base=base, passed=True, tail=said.split('The command that accepts')[0].rstrip())
    return DeployLekalo14Lock(f'lekalo14 refuses this state (compared with the commit {base[:12]})', said, lost,
                              base=base)


def deploy_lekalo14_lock_keep(data_dir, repo_name: str, lock) -> None:
    """After a release went live: an open lock that let rules go keeps its base, a clean one forgets it.

    Search: remember the last release under the closed lekalo14 lock.
    """
    kept = _kept_path(data_dir, repo_name)
    if not lock.passed:
        kept.unlink(missing_ok=True)
    elif not kept.is_file():
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(lock.base + '\n', encoding='utf-8')


def deploy_lekalo14_faults(text: str) -> list:
    """The faults of a report: `(place, what)` per line `<file>:<line>  <rule>: <what to fix>`.

    Search: parse the lekalo14 report, faults with file and line.
    """
    found = (_FAULT.match(line) for line in text.splitlines())
    return [(one.group(1), one.group(2)) for one in found if one]


def _kept_path(data_dir, repo_name: str) -> Path:
    return Path(data_dir) / DEPLOY_LEKALO14_BASES / repo_name


def _kept_read(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def _only_lost(done) -> bool:
    """`lekalo14` found nothing but lost rules: it offers the command of consent only then."""
    return done.returncode != 0 and _CONSENT in done.stdout + done.stderr and not deploy_lekalo14_faults(done.stdout)


def _state(root: Path) -> str:
    """One short word for the commit, every change on top of it and the checker; '' — not a git folder."""
    place = deploy_place(root)
    git_root = Path(place['git_root'])
    head = config_root_git(str(git_root), 'rev-parse', 'HEAD')
    if not head:
        return ''
    parts = [metadata.version('lekalo14'), head]
    changed = config_root_git(str(git_root), 'diff', 'HEAD', '--name-only').splitlines()
    others = config_root_git(str(git_root), 'ls-files', '--others', '--exclude-standard').splitlines()
    package = Path(place['package_root'])
    for name in deploy_place_changed(place, changed + others):
        try:
            fact = (package / name).stat()
            parts.append(f'{name}|{fact.st_size}|{fact.st_mtime_ns}')
        except OSError:                  # deleted, or a name git writes in quotes
            parts.append(name)
    return hashlib.sha256('\0'.join(parts).encode('utf-8', 'replace')).hexdigest()[:16]


def _record(root: Path, stage: str, done, seconds: float, open_since: str = '', state: str = '') -> None:
    """The event of one run, filed under the main checkout; a failed write never breaks the check."""
    try:
        faults = deploy_lekalo14_faults(done.stdout)
        passed = bool(open_since) and _only_lost(done)
        rules = {}
        for _place, what in faults:
            line, _, order = what.rpartition(': ')
            rule = _LINE_FAULTS[order] + line if order in _LINE_FAULTS else what.split(':', 1)[0]
            rules[rule] = rules.get(rule, 0) + 1
        place = deploy_place(root)
        top = config_root_git(str(place['git_root']), 'rev-parse', '--show-toplevel')
        git_main = Path(config_root_main_root(Path(top) if top else place['git_root']))
        main = (git_main / place['subdir']) if place['subdir'] else git_main
        if not main.is_dir():
            main = Path(place['package_root'])
        counts = {name: int(number) for number, name in _COUNTS.findall('\n'.join(
            line for line in done.stdout.splitlines() if line.startswith(('OK', 'lock'))))}
        clacoto_journal_append(DEPLOY_LEKALO14_KIND, {
            'repo': main.name, 'root': str(main), 'stage': stage, 'ok': passed or done.returncode == 0,
            'seconds': round(seconds, 2), 'by_rule': rules,
            'errors': len(faults) if passed or done.returncode == 0 or faults else 1,
            **({'open_since': open_since} if passed else {}), **({'state': state} if state else {}), **counts},
            project=main.name)
    except Exception:                    # noqa: BLE001 — the record must not break the check
        pass
