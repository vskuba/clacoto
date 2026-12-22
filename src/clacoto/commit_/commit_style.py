"""
Commit against the history style: `<module>: <what and why>`.

Search: commit message against the history style, module colon what and why in a subject, is my commit message in house style
Documentation: commit_scope

The commit here is read by someone who in half a year asks "why was this". The style
is one for all the person's repositories: prefix — the module that was edited (such
a file/directory exists in the repo), then — what and why, not "fix". Before `git commit`
this costs more than after: rewriting history for a message is a
second take.

What is checked: the `<module>: <what>` format, the module's existence in the repository
(`git ls-files`), subject meaningfulness (not "fix"/"wip" and not a single word).
The tool does not touch diffs — it is about text.
"""
import argparse
import re
import sys
from pathlib import Path
from subprocess import run

_SUBJECT = re.compile(r'^([a-z0-9_./+-]+):\s*(\S.*)$', re.I)
_STOP = {'fix', 'правка', 'правки', 'wip', 'update', 'обновление', 'refactor',
         'рефакторинг', 'hotfix', 'коммит'}


def commit_style_lint(n=1, ref='HEAD', root='.') -> list[dict]:
    """Last n history messages against the style; a list of findings {ref, subject, why}.

    Search: lint last commit messages against the style, findings of bad subjects in history, check commit subjects for module prefix

    Args:
        n: how many last messages to look at.
        ref: what to look at (`HEAD`, a range `main..branch`).
        root: repository root (to check module names against `git ls-files`).

    Returns:
        [{'ref', 'subject', 'why'}, ...]; empty — the style is intact.

    Raises:
        RuntimeError: a git call failed; the text of its stderr is carried.
    """
    def git(*args):
        done = run(('git', '-C', str(root), *args), capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.strip() or f'git {" ".join(args)} failed')
        return done.stdout.splitlines()

    subjects = git('log', f'-{n}', '--format=%h %s', ref)
    stems = {Path(p).stem for p in git('ls-files')} | \
            {p.rsplit('/', 1)[0].rsplit('/', 1)[-1] for p in git('ls-files')
             if '/' in p}
    out = []
    for line in subjects:
        sha, _, subject = line.partition(' ')
        m = _SUBJECT.match(subject)
        if not m:
            out.append({'ref': sha, 'subject': subject[:70],
                        'why': 'no `<module>: <what and why>` format'})
            continue
        module, body = m.group(1), m.group(2)
        if Path(module).name not in stems:
            out.append({'ref': sha, 'subject': subject[:70],
                        'why': f'module `{module}` not in the repository'})
        if body.lower() in _STOP or len(body) < 12:
            out.append({'ref': sha, 'subject': subject[:70],
                        'why': 'subject without "what and why"'})
    return out


def commit_style_main(argv=None) -> int:
    """CLI: print the findings and `findings: N`; a failed git call exits non-zero.

    Search: commit style cli, check a commit message from the shell, findings count.
    """
    ap = argparse.ArgumentParser(
        description='Commit messages against the repo style; does not touch diffs.')
    ap.add_argument('-n', type=int, default=1, help='how many messages to look at')
    ap.add_argument('ref', default='HEAD', help='what to look at (HEAD, A..B)')
    ap.add_argument('--root', default='.', help='repository root')
    ns = ap.parse_args(argv)
    try:
        found = commit_style_lint(ns.n, ns.ref, ns.root)
    except (RuntimeError, ValueError) as err:
        print(f'error: {err}', file=sys.stderr)
        return 1
    for item in found:
        print(f"{item['ref']}: {item['why']}: {item['subject']}")
    print(f'findings: {len(found)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(commit_style_main())
