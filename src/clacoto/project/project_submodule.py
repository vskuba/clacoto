"""
The quarrel of the `clacoto` pointer: what a bump brings and how to merge the lines without loss.

Search: what a clacoto pointer bump brings, merge the submodule journal without loss, the quarrel of the layer pointer
Documentation: project_submodule

`clacoto` lives as two checkouts of one repository: a standalone one (where the shared layer is
edited) and the submodule `<root>/clacoto` (where the panel reads it). The lines diverge in
silence: the gitlink points at an old tip until a person remembers the pointer, while the edit
went to the other checkout. The symptom — the panel runs without the fresh edit and says nothing;
you cannot check it without a tool, because a detached HEAD is never asked "what is missing".

Here are two questions the module answers in words, and one dance it performs itself:

* **what is now**: the gitlink (what the project has pinned), the checkout tip, their kinship
  (who is whose ancestor — `merge-base --is-ancestor`), whether the tip reached origin
  (`pushed`) — a pointer moved blindly to something unpushed drops the deployment with
  `upload-pack: not our ref` —, unsaved edits in the checkout (`dirty`), the lag behind its origin
  branch (`behind`) and which files differ exactly;
* **what a bump brings**: the file list between the gitlink and the target; if the checkout tip is
  not an ancestor of the target, a bump without a merge **steals** the checkout's line — the
  module says it before, not after;
* **merge and land**: `project_submodule_bump` fetches the target from the second checkout
  (`--from`), merges the unmerged line into it through a temporary branch the way people do by
  hand, and leaves the tip at the union.

Committing the pointer stays with a person: the module names the sha, `git add .clacoto/core`
and the message are the committer's business.

Since 05.12.2026 the module first answers **which project** it works against: the project comes
from cwd (or from `--project`), not from the checkout where the module file lies. A PYTHONPATH at
the standalone checkout pulled the command there: `state` silently answered `gitlink: ""`, and
`bump` moved the standalone checkout to a detached HEAD, leaving it without a branch. Now,
without a project that has the pointer, the command refuses in words, and `bump` does not touch a
checkout standing on a branch; the answer of both commands names the project and the checkout used
(details — `docs/tool/project_submodule.md`, §3).
"""
import argparse
import json
import subprocess
import os
import sys
from pathlib import Path

# The order of these lines matters: the module is also run by a direct path
# (`python .clacoto/core/tools/dev/project_/project_submodule.py`), and then `sys.path` holds its
# own directory, not the layer root — the neighbour import must come AFTER the path is
# repaired, otherwise `project_` is not a package and ModuleNotFoundError.
if __package__ in (None, ''):
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.config_.config_root import config_root_git, config_root_layer_up

# The submodule name is the same in every project: the pointer sits in the repository root at
# this path; it is what we search the gitlink and the checkout by.
PROJECT_SUBMODULE_DIR = '.clacoto/core'                # the layer folder: the current layout
PROJECT_SUBMODULE_DIRS = ('.clacoto/core', 'clacoto', 'py_modules')  # current, canonical, former


def project_submodule_state(fetch: bool = True, project: str = '') -> dict:
    """What is now: the gitlink, the checkout, the kinship of lines, whether push landed, what differs.

    Search: check the clacoto submodule in a project; whether the gitlink matches
    the line; whether push reached origin; how the submodule differs from the pointer;
    which project the command belongs to.

    It works **against a project**, not against the checkout it was started from: the project
    comes from cwd or from `project`, the checkout is `<project>/clacoto`. Above a standalone
    checkout there is no project — the command refuses in words instead of answering with an
    empty gitlink: that silent empty answer was the symptom of a foreign target
    (05.12.2026, `_target`).

    Args:
        fetch: look at origin with fresh eyes (`fetch -q`, quiet); the network may have failed —
            then the verdict follows the last lines fetched.
        project: the directory of the project whose pointer we ask about; by default the project
            from cwd, and if it is not there — the one the module itself lives inside (when it is
            a submodule checkout).

    Returns:
        {'project': the project root, 'layer': the path of the Clacoto checkout,
         'gitlink': the sha from the project tree,
         'checkout': the HEAD of the checkout, 'synced': whether they are equal, 'ancestor': the
         gitlink is an ancestor of the checkout (a bump then steals nothing without a merge),
         'pushed': the checkout tip was found on the origin branches (False — push did not land,
         and a pointer to such an sha drops the deployment with `upload-pack: not our ref`),
         'remote': the name of the branch where the tip was found ('' — nowhere), 'dirty': an edit
         in the checkout working tree that is on no line and in no pointer — the deployment will
         not see it, 'behind': how many commits the tip lags behind its origin branch, 'files':
         `diff --stat gitlink..checkout` — what a bump brings to the panel}

    Raises:
        ValueError: the project was not found, or its `clacoto` is not a submodule checkout
            (the message names the checkout and shows how to call the command).

    ⚠⚠ **`synced` answers about the pointer, not about the disk**, and that is not enough: there
    are **three** lines here, not two. The third is the checkout working tree. An edit of the
    layer lying there unsaved never reaches the deployment (the submodule is fetched by gitlink),
    while `gitlink == checkout` honestly says "in sync". So look at `dirty` and `behind` together
    with `synced`; the live case is in the `_dirty` docstring.
    """
    root, sub = _target(project)
    gitlink = _gitlink(root)
    checkout = config_root_git(sub, 'rev-parse', 'HEAD')
    ancestor = bool(gitlink and checkout) and _run_ok(
        sub, 'merge-base', '--is-ancestor', gitlink, checkout)
    remote = _on_origin(sub, checkout, fetch)
    files = config_root_git(sub, 'diff', '--stat', gitlink, checkout).splitlines() \
        if gitlink and checkout else []
    return {'project': str(root), 'layer': str(sub),
            'gitlink': gitlink, 'checkout': checkout,
            'synced': bool(gitlink) and gitlink == checkout, 'ancestor': ancestor,
            'pushed': bool(remote), 'remote': remote,
            'dirty': _dirty(sub), 'behind': _behind(sub, remote, checkout),
            'files': files}


def project_submodule_bump(line: str = 'master', from_repo: str = '',
                           project: str = '') -> dict:
    """Land on the tip of a line, merging the unmerged into it; return what we landed on.

    The whole dance: `--from` (the second checkout) — fetch the target from there; if the
    checkout HEAD is not an ancestor of the target, HEAD is merged into `<line>` and the result is
    the union of both lines. The project pointer is edited by hand afterwards
    (`git add .clacoto/core`), the module only names the sha.

    Search: update the clacoto submodule; pull a clacoto commit
    into a project; bump submodule; move the clacoto pointer to a fresh commit;
    update the submodule in every project.

    Args:
        line: the target — a branch name or an sha; with `from_repo` — the same branch **in that**
            checkout (fetch takes it by its own name).

            ⚠⚠ Without `from_repo` the name resolves in **the submodule itself**, and local
            branches there are stale by nature: the submodule lives detached, and `master` stays
            where `clone` left it. Such a bump returns the old sha with an honest `merged: true`
            — the target was an ancestor of the tip — and it reads like the tool lying. Aim at
            `origin/<branch>` after `fetch`, or call with `from_repo`. Details and the measure —
            `docs/tool/project_submodule.md`, §3.
        from_repo: the path of the second checkout to take the line from (the standalone
            checkout for a project, and the other way round).
        project: the directory of the project whose pointer is moved; by default the project from
            cwd, and if it is not there — the one the module itself lives inside (when it is a
            submodule checkout).

    Returns:
        {'project': the project root, 'layer': the path of the Clacoto checkout,
         'sha': the resulting tip, 'merged': whether there was a merge,
         'files': diff --stat old gitlink..new sha, empty — the line is complete}

    Raises:
        ValueError: the target does not read (no such branch/sha anywhere among the named ones),
            or the lines diverged **in content** and the merge ran into a conflict, or the project
            was not found, or the resolved checkout **stands on a branch** — a bump moves a
            checkout onto a commit, detaching HEAD, so it refuses before any movement instead of
            leaving a checkout without a branch.

    ⚠⚠ **A person resolves a merge conflict, and the checkout is untouched by it.**
    Only what does not argue can be merged automatically; what argues is two meaningful edits of
    one place, and only someone who knows why they were made can choose between them. Before, a
    conflict dropped the module with a `CalledProcessError` **in the middle of the merge**: the
    checkout stayed with a conflict in the tree, on someone else's commit and with a dangling
    `_psm-tmp` branch, and a person saw `Command '[...]' returned non-zero exit status 128` and
    knew neither what happened nor where their line now is. Measured on a live divergence
    ExampleAi ↔ OtherAi 01.10.2026.

    ⚠⚠ **A checkout on a branch is not a bump target, and since 05.12.2026 a bump does not move it.**
    The live case: the command was called from the project directory while PYTHONPATH pointed at
    the standalone checkout of the layer; the bump moved **that one** to a detached HEAD, the
    checkout was left without a branch, and merging into it would have to be done by hand. Now a
    checkout tied to a branch means a refusal; a bump moves only detached submodule checkouts,
    which have no branch anyway (`docs/tool/project_submodule.md`, §3).
    """
    root, sub = _target(project)
    branch = config_root_git(sub, 'symbolic-ref', '-q', '--short', 'HEAD')
    if branch:
        raise ValueError(
            f'the checkout {sub} stands on the branch {branch!r}, while a bump moves a '
            f'checkout onto a commit, detaching HEAD — no branch would survive it. The line '
            f'here is moved by hand, with a merge: cd {sub} && '
            f'git merge {line}. If you need the project submodule checkout — name the '
            f'project: cd <the project directory> && PYTHONPATH=.clacoto/core '
            f'python3 -m project_.project_submodule bump --project <the project '
            f'directory>')
    head = config_root_git(sub, 'rev-parse', 'HEAD')
    gitlink = _gitlink(root)          # the old pointer — for `files` in the answer
    target = line
    if from_repo:
        # the same line lives differently in two checkouts: the fresh side is where people edit
        other = _layer_of(Path(from_repo))
        here = config_root_git(sub, 'rev-parse', '--verify', line)
        there = config_root_git(other, 'rev-parse', '--verify', line)
        if there and (not here or here != there):
            _run(sub, 'fetch', '-q', str(other), line)
            target = 'FETCH_HEAD'
    if not config_root_git(sub, 'rev-parse', '--verify', target):
        raise ValueError(f'the target {line!r} does not read in {sub.name}: neither a branch nor an sha')
    sha = config_root_git(sub, 'rev-parse', target)

    merged = bool(sha) and bool(head) and not _run_ok(
        sub, 'merge-base', '--is-ancestor', head, sha)
    if merged:
        # the checkout line is not an ancestor of the target — merge it into the target with a
        # temporary branch, the way people do by hand: the target wins but loses nothing foreign.
        #
        # ⚠ The whole dance runs under a rollback: any step may fail (a conflict, a dirty tree),
        # and leaving a person in the middle of a merge is not an option.
        _run_ok(sub, 'branch', '-q', '-D', '_psm-tmp')   # the tail of a past failure
        _run(sub, 'branch', '-q', '_psm-tmp', head)
        _run(sub, 'checkout', '-q', sha)

        if not _run_ok(sub, 'merge', '-q', '--no-edit', '_psm-tmp'):
            # ⚠ A return exactly to where the person stood: the interrupted merge is aborted, the
            # checkout goes back onto its line, the temporary branch is removed. Leave anything
            # and the next attempt fails on a branch name already taken, with a cause that looks
            # entirely different.
            why = _merge_why(sub, line)
            _run_ok(sub, 'merge', '--abort')
            _run_ok(sub, 'checkout', '-q', '--force', head)
            _run_ok(sub, 'branch', '-q', '-D', '_psm-tmp')
            raise ValueError(why)

        _run_ok(sub, 'branch', '-q', '-D', '_psm-tmp')
    else:
        _run(sub, 'checkout', '-q', sha)

    final = config_root_git(sub, 'rev-parse', 'HEAD')
    return {'project': str(root), 'layer': str(sub),
            'sha': final, 'merged': merged,
            'files': config_root_git(sub, 'diff', '--stat', gitlink, final).splitlines()
            if gitlink else []}


# ── implementation details ──

def _dirty(sub: Path) -> list:
    """An edit in the checkout working tree: by paths, the way `status` names them.

    ⚠⚠ **The third line the module did not see at all before 27.10.2026, and the price of the
    blindness is measured.** An edit of the shared layer lay unsaved in the submodule working
    tree; the gitlink and the tip matched, and `state` answered `synced: true`, `files: []` — that
    is, "all right". The project commit that used this edit went to production alone; a deployment
    pulls the submodule **by gitlink** and knows nothing about the disk. Nine ExampleAi rounds fell
    there with `TypeError: unexpected keyword argument 'every'` every tick for ten hours — inbound
    mail was not picked up — while the tool started exactly against diverging lines stayed silent.

    ⚠ Untracked files count too: a new layer file that missed the commit never reaches the
    deployment exactly like an unsaved edit does.

    ⚠ An empty answer when git did not run is indistinguishable from a clean tree — as everywhere
    in the module (`config_root_git`). The price is small here: `pushed` and `synced` ask the same git
    and answer with the same silence.

    ⚠⚠ The path comes from **splitting on a space, not from a slice starting at the third
    character**. With `--porcelain` the mark is exactly two characters (` M `, `?? `), but
    `config_root_git` returns its answer `strip`ped — and the **first** line has already lost the
    leading space of the `' M'` mark. A positional slice then cut the first letter of the path
    (`roject_/project_submodule.py`), which looked like a typo in a file name rather than a shift
    by one character.
    """
    return [row.strip().split(maxsplit=1)[-1] for row in
            config_root_git(sub, 'status', '--porcelain').splitlines() if row.strip()]


def _behind(sub: Path, remote: str, sha: str) -> int:
    """How many commits the checkout tip lags behind its own origin branch.

    ⚠ Lagging is **not a breakage**: a pointer is kept on a verified line on purpose, and the
    submodule lives detached by nature. But the question "has the layer already left?" is asked
    every time an edit is missing, and a person has no reason to answer it with a second trip to git.

    ⚠ The tip never reached origin (`remote` is empty) — there is nothing to count against: we
    answer zero, and `pushed` is what says about the unpushed part.
    """
    if not remote or not sha:
        return 0

    count = config_root_git(sub, 'rev-list', '--count', f'{sha}..{remote}')

    return int(count) if count.isdigit() else 0


def _on_origin(sub: Path, sha: str, fetch: bool) -> str:
    """The name of the origin branch that contains the tip; '' — no branch contains it.

    ⚠ The verdict is needed in words: push #1 during the phone build died silently on
    `Failed to connect to github.com port 443 after 134386 ms`, the pointer was moved blindly —
    and the deployment fell with `upload-pack: not our ref`. The quiet fetch sits here for the
    same silence: the network failed — the verdict follows the last fetched lines, not a refusal
    to answer.
    """
    if not sha:
        return ''
    if fetch:
        _run_ok(sub, 'fetch', '-q', 'origin')
    for line in config_root_git(sub, 'branch', '-r', '--contains', sha).splitlines():
        # "remotes/origin/master", without the asterisk of the current branch; `origin/HEAD ->`
        # is a symlink, not a separate branch
        ref = line.strip().removeprefix('remotes/').lstrip('*+ ').strip()
        if ref and '->' not in ref:
            return ref
    return ''


def _target(project: str) -> tuple[Path, Path]:
    """(the project root, the Clacoto checkout) — which project the command works against.

    ⚠⚠ **The checkout holding the module file is the worst candidate for a target, and it was the only one.**
    On 05.12.2026 the command was started from the project directory with PYTHONPATH at the
    standalone checkout of the layer — and it worked on the checkout where the module file lies:
    `state` silently answered `gitlink: ""` (there is no pointer above it), `bump` moved the
    standalone checkout to a detached HEAD — the checkout was left without a branch, and `land` of
    the harness adapter refused to merge into it. The search order: the named `--project` → the
    project from cwd if it has a clacoto submodule → the project above the submodule checkout we
    stand in (or the one where the module file lives). Nothing found — a refusal in words, not
    quiet work in the wrong place.

    ⚠ The project from cwd is taken **first** even when the module file lives elsewhere: the panel
    and the person stand in the project, and its pointer is the one; PYTHONPATH decides whose code
    runs, not what is worked on.
    """
    if project:
        root = _git_root(Path(project))
        if not root:
            raise ValueError(f'{project} is not a git repository: --project must '
                             f'point at a project directory')
        sub = _sub_of(root)
        if sub is None:
            raise ValueError(f'{root} is a project without a clacoto submodule '
                             f'(its tree has no pointer): name a project '
                             f'that has one')
        return root, sub
    cwd_root = _git_root(Path.cwd())
    sub = _sub_of(cwd_root) if cwd_root else None
    if sub is not None:
        return cwd_root, sub
    # the root of the checkout where the module lies — by git, not by the layout floor: it counts
    # the same for the old flat checkout and for the new one (`tools/dev/project_/`)
    here = (_git_root(Path(__file__).resolve().parent)
            or Path(__file__).resolve().parents[config_root_layer_up(__file__)])
    # neither cwd nor the module points at a project directly: we may stand **inside** a
    # submodule checkout — then the project is above it, ours or someone else's
    for guess in (cwd_root, here):
        super_ = config_root_git(guess, 'rev-parse',
                             '--show-superproject-working-tree') if guess else ''
        if super_ and (sub := _sub_of(Path(super_))) is not None:
            return Path(super_), sub
    raise ValueError(
        f'cannot tell which project the command works against: above the checkout {here} '
        f'there is no project with a clacoto pointer, and cwd is not such a project either; this '
        f'checkout itself is standalone, not a submodule. Here the line is edited '
        f'directly, not the pointer. Name the project: cd <the project directory> && '
        f'PYTHONPATH=.clacoto/core python3 -m project_.project_submodule '
        f'state|bump … or --project <the project directory>')


def _git_root(where: Path) -> Path | None:
    """The root of the repository that includes `where`; None — not a repository."""
    top = config_root_git(where, 'rev-parse', '--show-toplevel')
    return Path(top) if top else None


def _sub_of(root: Path) -> Path | None:
    """The checkout `<root>/clacoto`, if the project keeps it as a submodule.

    ⚠ A submodule is a gitlink in the project HEAD tree: a plain folder with a foreign repository
    inside has no pointer and is no addressee for a bump. A gitlink without a checkout on disk is
    an uninitialized submodule: there is nothing to work with, and silently falling back to a
    foreign target is worse than naming the init command.
    """
    if not _gitlink(root):
        return None
    sub = next((root / name for name in PROJECT_SUBMODULE_DIRS if (root / name).is_dir()),
               root / PROJECT_SUBMODULE_DIR)               # unmigrated ones have py_modules
    if not (sub / '.git').exists():
        raise ValueError(f'project {root} has a clacoto pointer but no '
                         f'checkout — initialize it: git -C {root} '
                         f'submodule update --init Clacoto')
    return sub


def _gitlink(root: Path) -> str:
    """The sha of the clacoto pointer from the project HEAD tree; '' — there is no pointer."""
    for name in PROJECT_SUBMODULE_DIRS:                  # the layer folder — new or former
        parts = config_root_git(root, 'ls-tree', 'HEAD', name).split()
        # "160000 commit <sha>\t<path>": one field more and this is not a gitlink
        if len(parts) == 4 and parts[1] == 'commit':
            return parts[2]
    return ''


def _layer_of(where: Path) -> Path:
    """The shared layer checkout by the path a person named.

    ⚠⚠ **People usually name the project root**, not the layer itself: "take the line from
    ExampleAi" is the natural wording, and a person need not keep the path to `…/ExampleAi/clacoto`
    in their head. We take the subfolder if it exists.

    Without this, `fetch` pulled the **project's own** line: foreign history arrived,
    `merge-base --is-ancestor` answered "not an ancestor" even for matching lines, and the merge
    ran into `refusing to merge unrelated histories`. From the outside it looked like "the lines
    diverged" where they are identical.
    """
    here = where.resolve()
    for name in PROJECT_SUBMODULE_DIRS:                # any layout: ours, canonical or former
        inner = here / name
        if (inner / '.git').exists():
            return inner
    return here


def _merge_why(sub: Path, line: str) -> str:
    """A merge refusal in words: which files argue and what to do about it.

    A bare `CalledProcessError` tells a person nothing — neither that a merge happened at all, nor
    where their line now is. We name the conflicting files and the way by hand: the module has no
    right to choose between two meaningful edits of one place.
    """
    files = [row.split('\t')[-1] for row in
             config_root_git(sub, 'diff', '--name-only', '--diff-filter=U').splitlines()
             if row.strip()]

    # ⚠ No conflicting files means the merge never started, and the cause is different: most often
    # the line fetched came from **the wrong repository** (`--from` points at a project that has
    # its own `clacoto`). Talking about "diverged in content" here would send a person to resolve a
    # conflict that does not exist.
    if not files:
        return (f'the merge failed and there are no conflicting files — most likely a line from '
                f'another repository was fetched. The checkout is back on its former line. '
                f'Check: cd {sub} && git merge {line}')

    shown = ', '.join(files[:6]) + (' …' if len(files) > 6 else '')

    return (f'the lines diverged in content, the merge itself failed — they argue over: '
            f'{shown}. The checkout is back on its former line, nothing is lost. '
            f'Resolve by hand: cd {sub} && git merge {line} — and choose '
            f'which edit is right')


def _run_ok(cwd: Path, *args: str) -> bool:
    try:
        return subprocess.run(['git', *args], cwd=str(cwd), capture_output=True,
                              timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _run(cwd: Path, *args: str) -> None:
    """A git command that must succeed: foreign text goes out as it is."""
    subprocess.run(['git', *args], cwd=str(cwd), check=True, capture_output=True,
                   text=True, timeout=20)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The Clacoto pointer: state — what diverges and how, '
                    'bump — land on a line, merging what is unmerged.')
    ap.add_argument('command', choices=['state', 'bump'])
    ap.add_argument('--line', default='master', help='the target: a branch or an sha')
    ap.add_argument('--from', dest='from_repo', default='',
                    help='the path of the second checkout to take the line from')
    ap.add_argument('--project', default='',
                    help='the directory of the project whose pointer is asked about; by '
                         'default the project from cwd, and without it — the submodule '
                         'checkout of the module itself')
    ap.add_argument('--no-fetch', action='store_true',
                    help='state: the push verdict from the branches already fetched, without the network')
    ns = ap.parse_args()
    try:
        out = (project_submodule_state(fetch=not ns.no_fetch, project=ns.project)
               if ns.command == 'state'
               else project_submodule_bump(ns.line, ns.from_repo, ns.project))
        print(json.dumps(out, ensure_ascii=False, indent=1))
    except (ValueError, subprocess.CalledProcessError) as err:
        raise SystemExit(f'error: {err}')
