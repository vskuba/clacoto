"""Run commands, keep their logs and append the shared deploy rows.

Search: run shell command timeout, deploy log file, child process group, shared deploy row,
command environment for python, check command timeout.
Documentation: deploy_integrate
`deploy_command` is the process and report vocabulary shared by the landing, the release
check and the ship loop: a command with its log, a sanitized environment, a row in the
shared deploy shape and the integration row kept in the log.
"""
import os
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path

from clacoto_tools.config_.config_setting import config_setting_get

# One command's ceiling, seconds; a hang must not hold the fleet.
DEPLOY_COMMAND_TIMEOUT = 3600.0
DEPLOY_COMMAND_GIT_TIMEOUT = 120.0
DEPLOY_COMMAND_TOOL_TIMEOUT = 300.0
# Lines of relevant output kept for the terminal on failure.
DEPLOY_COMMAND_TAIL = 20
# The error tail cap of an integration row.
DEPLOY_COMMAND_ERROR_CHARS = 200


class DeployCommandLog:
    """The run's full-output log: append-only, thread-safe, absent in a dry run."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text('', encoding='utf-8')

    def write(self, text):
        """Append one block of text, newline-terminated, to the log."""
        if self.path is None or not text:
            return
        with self._lock:
            with open(self.path, 'a', encoding='utf-8') as handle:
                handle.write(text.rstrip('\n') + '\n')

    def command(self, display):
        """Record the command that is about to run."""
        self.write(f'$ {display}')

    def result(self, rc, out=''):
        """Record the command's exit code and full output."""
        self.write(f'[rc {rc}]')
        if out:
            self.write(out)


def deploy_command_decoded(value):
    """Decode timeout output; TimeoutExpired carries bytes even when text=True.

Search: shared deploy helper decoded, shared deploy deploy_command_decoded."""
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return str(value or '')

def deploy_command_tail(text, count=DEPLOY_COMMAND_TAIL):
    """The last non-empty lines of a command's output, joined for the terminal and the log.

Search: shared deploy helper tail, shared deploy deploy_command_tail."""
    lines = [one for one in str(text or '').splitlines() if one.strip()]
    return '\n'.join(lines[-count:])

def deploy_command_row(res, step, started, result, detail='', reason='', error='', tail=''):
    """Append one step row in the deploy shape; every row carries a reason field.

Search: shared deploy helper row, shared deploy deploy_command_row."""
    row = {'step': step, 'result': result, 'sec': round(time.monotonic() - started, 3),
           'detail': detail or '', 'reason': reason or '', 'error': error or ''}
    if tail:
        row['tail'] = tail
    res['steps'].append(row)
    return row

def deploy_command_run(argv, cwd, env=None, timeout=DEPLOY_COMMAND_TIMEOUT, log=None,
                                display=''):
    """Run one command, record its output, kill its process group on timeout.

Search: shared deploy helper run, shared deploy deploy_command_run."""
    argv = [str(one) for one in argv]
    text = display or shlex.join(argv)
    if log is not None:
        log.command(text)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=(os.name == 'posix'))
        try:
            out, err = proc.communicate(timeout=timeout)
            rc = proc.returncode
            out = (out or '') + (err or '')
            timed_out = False
        except subprocess.TimeoutExpired as bad:
            part = ''.join(
                deploy_command_decoded(one) for one in (bad.stdout, bad.stderr) if one)
            try:
                if os.name == 'posix':
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                rest, rest_err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                rest, rest_err = '', ''
            if not part:
                part = (rest or '') + (rest_err or '')
            rc = None
            out = part + f'\ntimed out after {timeout:g} s'
            timed_out = True
    except OSError as bad:
        rc = None
        out = f'could not run: {bad}'
        timed_out = False
    if log is not None:
        log.result(rc, out)
    return {'rc': rc, 'out': out, 'sec': round(time.monotonic() - started, 3),
            'timeout': timed_out, 'argv': argv, 'display': text}

def deploy_command_spawn(argv, cwd, env=None, log=None):
    """Start a long-running command in its own process group; output appends to the run log.

Search: shared deploy helper spawn, shared deploy deploy_command_spawn."""
    argv = [str(one) for one in argv]
    if log is not None:
        log.command(shlex.join(argv))
    handle = None
    if log is not None and log.path is not None:
        handle = open(log.path, 'a', encoding='utf-8')
    try:
        return subprocess.Popen(
            argv, cwd=str(cwd), env=env,
            stdout=handle if handle is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT, start_new_session=(os.name == 'posix'))
    finally:
        if handle is not None:
            handle.close()

def deploy_command_stop(proc, timeout=5.0):
    """Stop a spawned process and its whole group; a missing process is not an error.

Search: shared deploy helper stop, shared deploy deploy_command_stop."""
    if proc is None:
        return
    if proc.poll() is None:
        try:
            if os.name == 'posix':
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                if os.name == 'posix':
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass

def deploy_command_env_for_python(env_python):
    """A sanitized profile environment with the chosen interpreter first on PATH.

Search: shared deploy helper env for python, shared deploy deploy_command_env_for_python."""
    from clacoto.deploy_.deploy_profile import deploy_profile_env
    env = deploy_profile_env()
    if env_python:
        binary = str(Path(env_python).parent)
        env['PATH'] = binary + os.pathsep + env.get('PATH', '')
        env['VIRTUAL_ENV'] = str(Path(env_python).parent.parent)
        env['CLACOTO_SHIP_PYTHON'] = str(env_python)
    return env

def deploy_command_first_line(text: str) -> str:
    """The first non-empty line of a multi-line failure — enough for a table cell.

    Search: first line of a failure, error tail for a row, first non-empty line.
    """
    return next((one.strip() for one in str(text).splitlines() if one.strip()), str(text))



def deploy_command_step_row(res, step, started, result, detail='', reason='', error=''):
    """Append one integration row: result, seconds rounded to two, error capped at 200 chars.

    Search: append an integration step row, step result row, record a check result.
    """
    row = {'step': step, 'result': result, 'sec': round(time.monotonic() - started, 2),
           'detail': detail or '', 'reason': reason or '', 'error': (error or '')[:DEPLOY_COMMAND_ERROR_CHARS]}
    res['steps'].append(row)
    return row




def deploy_command_phase(res, name: str, fn, *args) -> None:
    """Run one phase; a refusal becomes a `fail` row before it stops the run.

    Search: run a phase with a fail row, phase wrapper, step phase error row.
    """
    started = time.monotonic()
    try:
        fn(*args)
    except RuntimeError as err:
        deploy_command_step_row(res, name, started, 'fail', str(err).splitlines()[0],
             reason='error', error=deploy_command_first_line(str(err)))
        raise


def deploy_command_step_run(argv: list, cwd: Path, env: dict) -> tuple:
    """One check command through the shared runner; timeout stays a failure with its output.

    Search: run a check command, run a suite step, check command with timeout.
    """
    return _check_run(argv, cwd, env)


def deploy_command_step_timeout() -> float:
    """The check timeout setting; a wrapper leaves the private hook patchable.

    Search: check timeout seconds, suite timeout setting, check command ceiling.
    """
    return _deploy_integrate_check_timeout()




def _check_run(argv: list, cwd: Path, env: dict) -> tuple:
    """One check command: (return code, whole output); a timeout is a failure with its partial output."""
    done = deploy_command_run(argv, cwd, env=env, timeout=_deploy_integrate_check_timeout())
    if done['rc'] is None and not done['timeout']:
        return 127, done['out']
    return done['rc'], done['out']



def _deploy_integrate_check_timeout() -> float:
    """The check command ceiling in seconds, from the `tests.check_timeout_s` setting."""
    return max(1.0, float(config_setting_get('tests.check_timeout_s')))
