"""One run of `lekalo14 check` over a repository, with one journal event per run.

`lekalo14` is a check of its own: it runs before the tests of a landing (`deploy_precheck`) and before a
release (`deploy_ship`), never inside a test run and never from a hook. Both callers start it here, so
every run is counted the same way: the repository, the stage, the result, the faults per rule.

⚠ The installed command runs in a child without `PYTHONPATH`: a folder `lekalo14` inside the judged
repository must never stand in for the checker.

Search: run lekalo14 check, record a lekalo14 run, how many lekalo14 runs and errors.
Documentation: deploy_precheck
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from clacoto.clacoto.clacoto_journal import clacoto_journal_append
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root

DEPLOY_LEKALO14_KIND = 'lekalo14.check'
_FAULT = re.compile(r'(\S.*?:\d+)  (.+)')
_COUNTS = re.compile(r'(\d+) (files|patterns|validators|rules|lost)\b')


def deploy_lekalo14_command() -> Path | None:
    """The installed `lekalo14` beside this python; None — it is not installed.

    Search: where is the lekalo14 command, is lekalo14 installed.
    """
    command = Path(sys.executable).parent / 'lekalo14'
    return command if command.is_file() else None


def deploy_lekalo14_run(root, stage: str, *args) -> subprocess.CompletedProcess:
    """Run `lekalo14 check <root> <args>` and write the run down; the answer is the finished process.

    Search: start lekalo14 check of a repository, count a run of the pattern check.

    Args:
        root: the repository to judge.
        stage: who asked — `land` or `release`.
        args: more arguments of the command (`--base`, a commit).
    """
    env = {name: value for name, value in os.environ.items() if name != 'PYTHONPATH'}
    began = time.monotonic()
    done = subprocess.run([str(deploy_lekalo14_command()), 'check', str(root), *args], cwd=str(root), env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    _record(Path(root), stage, done, time.monotonic() - began)
    return done


def deploy_lekalo14_faults(text: str) -> list:
    """The faults of a report: `(place, what)` per line `<file>:<line>  <rule>: <what to fix>`.

    Search: parse the lekalo14 report, faults with file and line.
    """
    found = (_FAULT.match(line) for line in text.splitlines())
    return [(one.group(1), one.group(2)) for one in found if one]


def _record(root: Path, stage: str, done, seconds: float) -> None:
    """The event of one run, filed under the main checkout; a failed write never breaks the check."""
    try:
        faults = deploy_lekalo14_faults(done.stdout)
        rules = {}
        for _place, what in faults:
            rule = what.split(':', 1)[0]
            rules[rule] = rules.get(rule, 0) + 1
        top = config_root_git(str(root), 'rev-parse', '--show-toplevel')
        main = Path(config_root_main_root(Path(top) if top else root))
        counts = {name: int(number) for number, name in _COUNTS.findall('\n'.join(
            line for line in done.stdout.splitlines() if line.startswith(('OK', 'lock'))))}
        clacoto_journal_append(DEPLOY_LEKALO14_KIND, {
            'repo': main.name, 'stage': stage, 'ok': done.returncode == 0, 'seconds': round(seconds, 2),
            'errors': len(faults) if done.returncode == 0 or faults else 1, 'by_rule': rules, **counts},
            project=main.name)
    except Exception:                    # noqa: BLE001 — the record must not break the check
        pass
