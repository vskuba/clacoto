"""
Merge markers left in the tree: the deploy check's universal check, owed by any repository.

Search: conflict markers before deploy, unresolved merge in the working tree, a left-over
open and close marker pair in a file, finish the merge before pushing, git ls-files unmerged.
Documentation: deploy_precheck

A repository can be pushed with a conflict still in it. Git does not forbid it: `git add`
accepts a file whose lines read `<<<<<<< HEAD`, a commit takes it, and the deploy carries it.
The result is not a bug but a broken artifact — a template with a marker renders the marker,
a Python module with one does not import at all. One such file once reached a build environment
and fell it over; nothing between the editor and prod had asked the question.

Two questions, both answered from the repository alone, offline and in milliseconds:

| Question | Finding |
|----------|---------|
| Does the index still hold an unmerged path? (a merge or a rebase was never finished) | `stop` |
| Does a file carry **both sides** of a conflict at column zero — an open `<<<<<<<` and a close `>>>>>>>`? | `stop` |

## ⚠ Why this check is universal

The check's convention checks (`lint`, `isolation`, the registries, the boundaries) judge a
repository against the house rules of the shared layer and are skipped where the layer is
absent — see `clacoto.project.project.project_is_clacoto`. This one judges a repository against **its
own** correctness: a marker is not somebody else's style rule, it is a file that does not work.
Secrets, private names, the author's identity, and a half-merged file are what every repository
owes before it deploys, whoever its conventions belong to.

## ⚠⚠ Both sides, or nothing: why one marker line is not a finding

The marker set is `<<<<<<<`, `>>>>>>>` and `|||||||` — a line **starting** with one of them at
column zero, the way git writes it — but a file is held only when it carries an **open and a
close** marker. One side alone is not evidence of a merge, it is evidence of prose: the layer's
own docs about conflicts, this module's docstring, a patch sample in a guide — they quote the
shape, and a check that stopped them would be wrong on its own repository. A real half-merge is
never one-sided: git wrote both ends, and whoever resolved it halfway left both.

The one-sided case that IS broken — a merge left unresolved in the index — is caught by the
first question, which does not look at file contents at all.

⚠ `=======` is not in the marker set: it is a heading underline in Markdown and in reST, and a
table rule in prose; the other three are unambiguous. The working tree is what is read, not a
patch — a diff line of a patch file is not a conflict in the tree.

⚠ A file that is missing, unreadable, bigger than the ceiling, or binary (a NUL in its first
block) is not judged: a byte sequence that happens to match is not evidence of a merge, and a
check that invents findings where it cannot read loses its authority everywhere else.

Search: deploy_conflict_findings usage, marker lines of a tree
"""
import re
import subprocess
from pathlib import Path

# The check's name in the report, and the level its findings carry: a file that does not parse
# or render does not deploy, and that is a fact, not a guess.
DEPLOY_CONFLICT_CHECK = 'conflict'
DEPLOY_CONFLICT_STOP = 'stop'

# The line-start markers git writes. ⚠ `=======` stays out of the set — see the docstring; and
# a file is held only when it shows both ends of the pair, the open and the close.
DEPLOY_CONFLICT_OPEN = '<<<<<<<'
DEPLOY_CONFLICT_CLOSE = '>>>>>>>'
DEPLOY_CONFLICT_MARKERS = (DEPLOY_CONFLICT_OPEN, DEPLOY_CONFLICT_CLOSE, '|||||||')
_DEPLOY_CONFLICT_RE = re.compile(r'^(' + '|'.join(re.escape(one)
                                                  for one in DEPLOY_CONFLICT_MARKERS) + r')',
                                 re.MULTILINE)

# Files above this size are not read for markers: the ceiling keeps a whole-tree pass cheap on a
# repository carrying a generated dump, and a dump is not where a merge happened.
DEPLOY_CONFLICT_MAX_BYTES = 2 * 1024 * 1024

# Git questions are local and fast; a hang must not hold a check standing on every push.
DEPLOY_CONFLICT_TIMEOUT = 10.0


def deploy_conflict_findings(root='.', files=None) -> list:
    """The `conflict` findings of a repository: unmerged index paths, markers in the files.

    Search: read conflict markers of a tree, unmerged paths of an index, precheck conflict line

    Args:
        root: the repository root.
        files: repo-relative paths to read for markers; None — every path the index tracks.
            The index is asked either way: an unmerged path is a fact about the repository, not
            about the file list the caller happens to pass.

    Returns:
        list[dict]: precheck entries `{check, level, where, what}`; an entry with an empty
            `level` is a message about the check itself (no git here — nothing was read).
            One row per file: the first marker names the line, the rest rides in the text as a
            count — a file caught mid-merge carries many, and a wall of identical rows teaches
            nothing. A file quoting only one side of a conflict gets no row: prose names the
            shape, a half-merge leaves both ends.
    """
    base = Path(root).resolve()
    unmerged = _conflict_unmerged(base)
    if unmerged is None:
        return [_conflict_row('', f'{base.name or base} is not a git repository — '
                                  'merge markers not checked', level='')]

    out = [_conflict_row(one, 'unmerged in the index — the merge or rebase was never finished; '
                              'resolve it and `git add` the file') for one in unmerged]

    paths = _conflict_tracked(base) if files is None else list(files)
    for one in sorted(set(paths) - set(unmerged)):
        hits = _conflict_hits(base / one)
        if not hits:
            continue
        rest = f' (+{len(hits) - 1} more)' if len(hits) > 1 else ''
        out.append(_conflict_row(f'{one}:{hits[0][0]}',
                                 f'merge marker `{hits[0][1]}` left in the file{rest} — '
                                 'it deploys broken'))

    return out


def _conflict_unmerged(base: Path) -> list:
    """Repo-relative paths the index still holds unmerged; None — git cannot answer."""
    got = _conflict_git(base, 'ls-files', '--unmerged')
    if got is None:
        return None

    out = []
    for one in got.splitlines():
        head, _, name = one.partition('\t')
        parts = head.split()
        # `<mode> <blob> <stage>\t<path>`: stage 1/2/3 is a conflict side, stage 0 is the norm.
        if len(parts) == 3 and parts[2] != '0' and name and name not in out:
            out.append(name)

    return out


def _conflict_tracked(base: Path) -> list:
    """Every path the index tracks; None — git cannot answer."""
    got = _conflict_git(base, 'ls-files', '-z')
    return [] if got is None else [one for one in got.split('\0') if one]


def _conflict_hits(spot: Path) -> list:
    """The `(line, marker)` pairs of a file holding **both** sides of a conflict; else empty.

    Search: marker lines of one file, an open and close pair of a conflict

    One side alone is prose quoting the shape — the docs of this very check, a patch sample in a
    guide — so the file is judged only when an open marker and a close marker both stand at column
    zero. The bytes are read once and decoded leniently: a file caught mid-merge is exactly the
    file whose encoding nobody vouches for, and a replacement character elsewhere must not hide
    the marker on the line above it.
    """
    try:
        if not spot.is_file() or spot.stat().st_size > DEPLOY_CONFLICT_MAX_BYTES:
            return []
        raw = spot.read_bytes()
    except OSError:
        return []

    if b'\0' in raw[:1024]:
        return []                                       # binary: a matching byte run is not a merge

    text = raw.decode('utf-8', errors='replace')
    found = [(text[:one.start()].count('\n') + 1, one.group(1))
             for one in _DEPLOY_CONFLICT_RE.finditer(text)]
    sides = {one[1] for one in found}

    return found if DEPLOY_CONFLICT_OPEN in sides and DEPLOY_CONFLICT_CLOSE in sides else []


def _conflict_row(where: str, what: str, level: str = DEPLOY_CONFLICT_STOP) -> dict:
    """One precheck-shaped entry of this check (`level` empty — a message, not a finding)."""
    return {'check': DEPLOY_CONFLICT_CHECK, 'level': level, 'where': where, 'what': what}


def _conflict_git(base: Path, *args: str):
    """A git answer, or None when git is missing, times out, or says no."""
    try:
        got = subprocess.run(['git', '-C', str(base), *args], capture_output=True,
                             text=True, check=False, timeout=DEPLOY_CONFLICT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None

    return got.stdout if got.returncode == 0 else None
