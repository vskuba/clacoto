"""One git call that keeps the return code and the raw answer — the shared runner of git_.

Search: run a git command, git subprocess runner, git return code stdout stderr, git call with timeout.
Documentation: git_ref

Every module of `git_` asks git through this one runner instead of carrying its own
`subprocess.run(['git', …])`: the timeout, the environment override, an optional stdin and the
error-on-no-git policy live once. Three readings of the same call, one per caller need:

| call                | answer                                   | a refusal                    |
|---------------------|------------------------------------------|------------------------------|
| `git_command_run`   | `(returncode, stdout, stderr)`           | kept — the caller decides    |
| `git_command_need`  | `stdout.strip()`                         | raises with git's own words  |
| `git_command_ask`   | `stdout.strip()`                         | empty string — a fact, not a cause |

Only a git that could not run at all (not installed, a timeout, an OS refusal) raises in
`run`; `need` turns a non-zero code into a refusal, `ask` into an empty answer.

⚠ A 120 s ceiling by default: git questions are local and fast, but a hang on a network
share or a broken index must not hold the caller forever. Callers that ask a quick root
question pass their own shorter timeout.
"""
import subprocess

# Ceiling for a single git command, seconds; a hang must not hold the caller.
GIT_COMMAND_TIMEOUT = 120.0


def git_command_run(repo, *args, env=None, timeout=GIT_COMMAND_TIMEOUT, text=True, input=None):
    """Run `git -C <repo> <args>`; return `(returncode, stdout, stderr)` without judging the code.

    Search: run a git command, git call return code, git subprocess with timeout and env,
    git command with stdin (patch-id of a diff).

    Args:
        repo: the directory to run git in (a repository root or any worktree of it).
        *args: arguments after `git` (`'rev-parse', 'HEAD'`).
        env: extra environment for the call (the commit identity); None — the process one.
        timeout: seconds before the call is abandoned.
        text: decode the answer as text; False — raw bytes (a blob read).
        input: text (or bytes) fed to the command's stdin; None — nothing is piped.

    Returns:
        `(returncode, stdout, stderr)` — git's own answer, a non-zero code included.

    Raises:
        RuntimeError: git could not run at all (not installed, an OS refusal, a timeout).
    """
    try:
        done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True,
                              text=text, timeout=timeout, env=env, input=input)
    except (OSError, subprocess.SubprocessError) as bad:
        raise RuntimeError(f'git {" ".join(args[:2])}: {bad}') from bad
    return done.returncode, done.stdout, done.stderr


def git_command_need(repo, *args, env=None, timeout=GIT_COMMAND_TIMEOUT) -> str:
    """A git command whose answer is needed; a refusal raises with git's own words.

    Search: git command raise on failure, git answer or error, git need stdout.

    Returns:
        `stdout.strip()` on success.

    Raises:
        RuntimeError: git could not run, or returned a non-zero code (its stderr, else
        stdout, truncated, is the message).
    """
    rc, out, err = git_command_run(repo, *args, env=env, timeout=timeout)
    if rc != 0:
        raise RuntimeError(f'git {" ".join(args[:3])}: {(err or out).strip()[:400]}')
    return out.strip()


def git_command_ask(repo, *args, timeout=GIT_COMMAND_TIMEOUT) -> str:
    """Ask git one fact; no answer — empty string, never an exception.

    Search: ask git one line, git answer or empty, git fact without raising.

    A refusal is indistinguishable from an empty answer — by design: the caller needs a
    fact ("here is the sha" / "there is none"), not an analysis of the cause.
    """
    try:
        rc, out, _ = git_command_run(repo, *args, timeout=timeout)
    except RuntimeError:
        return ''
    return out.strip() if rc == 0 else ''
