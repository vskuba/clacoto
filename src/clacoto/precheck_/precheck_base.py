"""Shared helpers of the precheck rules: git, base ref, visibility, levels, constants.

Search: precheck base helpers, shared git answer, base ref resolution, visibility cache.
Documentation: deploy_precheck
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from clacoto.code_.code_lint import code_lint
from clacoto.deploy_.deploy_place import (deploy_place, deploy_place_changed,
                                          deploy_place_git_relative)
from clacoto.deploy_.deploy_report import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP)
from clacoto.project.project import (CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                                      PROJECT_LEGACY_TOOLS_DIR, project_code_packages)
from clacoto_tools.git_.git_ref import git_ref_default_branch

# Code directories by the projects' convention. ⚠ `cyrillic` and `lint` look at
# everything on disk: check scripts are code too.
DEPLOY_PRECHECK_SRCS = (CLACOTO_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR)
                                           # code directories: the new one and, until migrate, the old ones
# The monorepo's tools member stays OUT of these floors on purpose: its code predates the
# core house style (docstring and naming conventions, literal fixture keys), so the house
# checks — cyrillic, lint, debt — hold the core until a tools house-style pass lands. The
# member is still held by every whole-tree check: private, the graph checks, tools_face.
DEPLOY_PRECHECK_HOOKS = 'hooks'
DEPLOY_PRECHECK_MIGRATIONS = 'migrations'
# The memory headroom line: the last full suite peak above this share of the profile's
# `MemoryMax` is a `look` — the wall is close, the run itself is not stopped.
DEPLOY_PRECHECK_MEMORY_RATIO = 0.85

# The fallback base ref for "what is departing" when no local default branch can be
# named. ⚠ Without it the working tree remains: a fresh clone or a differently named
# branch must not crash the set.
PRECHECK_BASE_DEFAULT_REF = 'origin/master'
DEPLOY_PRECHECK_BASE = PRECHECK_BASE_DEFAULT_REF
PRECHECK_BASE_REF_ACTIVE = None

# The debt ratchet: how many new offenders to name in one grown-rule finding; the rest
# goes into the count. Rows of `code_lint` are shared between the `lint` check and the
# ratchet in one run — the second full lint of the same tree would be smearing.
DEPLOY_PRECHECK_DEBT_SHOW = 5
# The `lint.debt` event's top-files list: the files with the most findings, capped so the
# event stays a fact, not a dump of the tree.
DEPLOY_PRECHECK_DEBT_TOP_FILES = 10
PRECHECK_LINT_ROWS_CACHE: dict = {}                # (root, tree fingerprint) -> deduped code_lint rows

# The gh visibility answer is asked at most once per precheck run: `private` and `commits`
# share it. Keyed by the base path and the current `precheck_base_gh_visibility` object so a test's
# monkeypatched answer does not leak between repositories or fixtures.
PRECHECK_VISIBILITY_CACHE: dict = {}

# The trailer a project may require on every departing commit (`Co-Authored-By:`).
# ⚠ Absent by default: the layer does not invent obligations for a foreign project.
DEPLOY_PRECHECK_TRAILER_ENV = 'CLACOTO_COMMIT_TRAILER'

# The only author/committer address shape a public GitHub repository may carry.
DEPLOY_PRECHECK_NOREPLY = '@users.noreply.github.com'

# Subject length cap of a departing commit — the git convention.
DEPLOY_PRECHECK_SUBJECT_MAX = 72

# Kinds of migration findings that really break a deploy. ⚠⚠ The other kinds are
# returned as `look`, and this is not leniency: `unguarded`, `no-stage-markers`, and
# `non-latin-in-query` are about style, while `alter-before-create` and `shared-label`
# mean the migration will not run or will run the wrong one.
#
# ⚠⚠ `merged-statements` holds a deploy for the same reason, and it costs more here
# than the others: a migration with glued statements does not just "run wrong" — it
# stops halfway, and the application crashes at startup along with it. One such file
# already took down a prod deploy, and neither eyes nor rehearsal saw it: a rehearsal
# runs the file through the `mysql` client, while prod runs yoyo, and they split
# differently (`mysql_migration_split_merged`).
#
# ⚠⚠ `unique-on-defaulted-column` stands here by the same criterion and was also paid
# for by a crashed prod (31.10.2026, nine minutes, twelve restarts): a new `UNIQUE`
# on a column with a default fails on accumulated duplicates, the migration rolls
# back, and the application never comes up on any attempt. The rehearsal stays silent
# because the duplicates live **on prod**, not in your own database. Selectivity for
# `stop` is measured: 376 live migrations of two projects — not a single finding.
DEPLOY_PRECHECK_MIGRATION_STOP = ('alter-before-create', 'shared-label',
                                  're-runs-on-start', 'merged-statements',
                                  'unique-on-defaulted-column')

# Kinds of migration findings that are not shown at all.
#
# ⚠⚠ `non-latin-in-query` is about Cyrillic in the query text, and in these projects
# migration report labels are written in Russian on purpose (`SELECT 'ДО' AS этап`,
# `AS осталось_старых`): a human reads them in the migration output. The check is
# honest, but for the style adopted here it fires on every migration — 313 lines of
# "looks" per run, drowning everything else.
#
# ⚠ This is a decision about **display**, not about the check itself:
# `mysql_migration_check` is left as is, and a project with another convention will
# find the knob useful.
DEPLOY_PRECHECK_MIGRATION_MUTE = ('non-latin-in-query',)

DEPLOY_PRECHECK_VISIBILITY_UNKNOWN = (
    'the visibility of the repository is unknown: GitHub did not answer')
DEPLOY_PRECHECK_VISIBILITY_NOT_CHECKED = 'not checked: GitHub did not answer'
DEPLOY_PRECHECK_TEST_TRIGGER = 'deploy_tests'

# A word in the change text — it is used to search what was removed from removed lines.
PRECHECK_BASE_WORD = re.compile(r'\w+')

def precheck_base_default_base_ref(base: Path) -> str:
    """The repository's local default branch; the historical constant when none can be named.

    Search: base branch default, compare against the default branch.

    ⚠ The local branch is read, not a remote-tracking ref: landed work moves it ahead of the
    remote, and the base a deploy is measured against must be the branch as it stands now.
    """
    try:
        return git_ref_default_branch(base)
    except Exception:                  # noqa: BLE001 — no git, no default branch: keep the old fallback
        return DEPLOY_PRECHECK_BASE

def precheck_base_base_ref(base: Path) -> str:
    """The base ref in force: an explicit `--base`, a test override, else the default branch.

    Search: base branch in force, compare against base ref.
    """
    if PRECHECK_BASE_REF_ACTIVE:
        return PRECHECK_BASE_REF_ACTIVE
    if DEPLOY_PRECHECK_BASE != PRECHECK_BASE_DEFAULT_REF:
        return DEPLOY_PRECHECK_BASE
    return precheck_base_default_base_ref(base)

def precheck_base_base_resolve(base: Path, ref=None) -> tuple:
    """Resolve the base ref and its commit sha; an explicitly named missing ref is an error.

    Search: resolve base branch sha, check base ref exists.

    Returns:
        `(ref, sha)` — the ref name and its commit sha; an empty sha when the default base
        cannot be resolved (a fresh clone without the default branch stays tolerant).
    """
    chosen = ref if ref else precheck_base_base_ref(base)
    sha = precheck_base_git_answer(base, 'rev-parse', '--verify', '--quiet', f'{chosen}^{{commit}}')
    if ref and not sha:
        raise ValueError(f'base ref `{ref}` not found in {base} — '
                         f'name an existing branch, tag or commit')
    return chosen, sha

def precheck_base_visibility_unknown_row(check: str) -> dict:
    """The unknown-visibility row: a note under the test command, a stop at release.

    Search: visibility unknown note, deploy_tests trigger, not checked GitHub.

    Two retries leave the visibility unknown; the test command only names it (the row
    carries no level, so no column fails), while a release keeps the stop.
    """
    if os.environ.get('CLACOTO_TESTS_TRIGGER') == DEPLOY_PRECHECK_TEST_TRIGGER:
        return {'check': check, 'level': '', 'where': 'visibility:1',
                'what': DEPLOY_PRECHECK_VISIBILITY_NOT_CHECKED}
    return {'check': check, 'level': DEPLOY_PRECHECK_STOP, 'where': 'visibility:1',
            'what': DEPLOY_PRECHECK_VISIBILITY_UNKNOWN}

def precheck_base_visibility(base: Path, words) -> str:
    """`public`, `private` or `unknown` for one repository: gh first, the marker as fallback.

    Search: repository visibility, public or private repo, gh visibility fallback.

    A github.com remote with `gh` installed asks GitHub; no answer after one retry is
    `unknown` — never a silent guess that a private repository is public. Without a
    github.com remote (or without gh) the denylist file's presence is the marker: its
    presence means public, its absence means private.
    """
    if _github_origin(base) and shutil.which('gh'):
        visibility = precheck_base_visibility_answer(base)
        if visibility is None:
            return 'unknown'
        return 'public' if visibility == 'PUBLIC' else 'private'
    return 'public' if words['present'] else 'private'

def precheck_base_visibility_answer(base: Path):
    """The gh visibility answer for one repository, with two retries, cached per run.

    Search: gh visibility once per run, share visibility between private and commits.

    An unanswered call is retried twice (a dropped network or a stuck gh); still no
    answer is None and the caller reports the unknown visibility instead of guessing.
    ⚠ The cache is cleared at the start and end of every `deploy_precheck` run, and
    keyed by the base path plus the current `precheck_base_gh_visibility` object so a test's
    monkeypatched answer is never reused for another repository or fixture.
    """
    key = (str(base), precheck_base_gh_visibility)
    if key not in PRECHECK_VISIBILITY_CACHE:
        answer = None
        for _attempt in range(3):  # the first ask plus two retries
            answer = precheck_base_gh_visibility(base)
            if answer is not None:
                break
        PRECHECK_VISIBILITY_CACHE[key] = answer
    return PRECHECK_VISIBILITY_CACHE[key]

def precheck_base_gh_visibility(base: Path):
    """The `gh repo view --json visibility` answer, or None when gh cannot answer.

    Search: gh repo view visibility, read GitHub visibility.
    """
    try:
        got = subprocess.run(['gh', 'repo', 'view', *filter(None, [_github_origin(base)]),
                              '--json', 'visibility'],
                             cwd=str(base), capture_output=True, text=True,
                             check=False, timeout=30)
        if got.returncode != 0:
            return None
        return json.loads(got.stdout).get('visibility')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None

def precheck_base_git(base: Path, *args):
    """One local git call: stdout on success, None on failure — no network, no exception.

    Search: local git call, run git in a repo.
    """
    got = subprocess.run(['git', '-C', str(base), *args],
                         capture_output=True, text=True, check=False)
    return got.stdout if got.returncode == 0 else None

def precheck_base_git_answer(base: Path, *args: str) -> str:
    """Stdout of a read-only `git` word over the tree; empty — no git, no answer.

    Search: git answer stdout, read-only git word.
    """
    try:
        got = subprocess.run(['git', '-C', str(base), *args],
                             capture_output=True, text=True, check=False)
    except OSError:
        return ''
    return got.stdout.strip() if got.returncode == 0 else ''

def precheck_base_show(base: Path, rel: str) -> str:
    """The file on the other side of the diff — same path; absent in the base — empty text.

    Search: file at base ref, git show file content.

    Empty is legal: a new file could not lose a key, there is nowhere for it to come from.
    `rel` is package-root-relative; git wants the repository-relative path.
    """
    place = deploy_place(base)
    shown = deploy_place_git_relative(place, rel)
    got = subprocess.run(['git', '-C', str(base), 'show',
                          f'{precheck_base_base_ref(base)}:{shown}'],
                         capture_output=True, text=True, check=False)
    return got.stdout if got.returncode == 0 else ''

def precheck_base_code_dir_names(base: Path, *floors: str) -> list[str]:
    """The existing code directories to walk: the named layout floors plus a pyproject package.

    Search: code directories to walk, discover a top-level import package, plain library code dir.

    A plain library repo has no `src/` or `.clacoto/` floor: its code is the top-level import
    package the manifest names, and the checks would skip an empty walk without it.
    """
    names = [one for one in floors if (base / one).is_dir()]
    for one in project_code_packages(base):
        if one not in names:
            names.append(one)
    return names

def precheck_base_note(check: str, what: str) -> dict:
    """A message about the check itself, not a finding: `level` is empty on purpose.

    Search: precheck note row, empty level message.
    """
    return {'check': check, 'level': '', 'where': '', 'what': what}

def precheck_base_short(base: Path, path) -> str:
    """Path from the project root — absolute paths only get in the way in a report.

    Search: short path from project root, relative report path.
    """
    try:
        return str(Path(path).resolve().relative_to(base))
    except ValueError:
        return str(path)

def precheck_base_changed(base: Path, suffixes=('.py', '.sh', '.sql', '.js')) -> list[str]:
    """Files departing with this deploy: against the base branch plus the working tree.

    Search: files of the deploy, what leaves with this push, departing file names

    Args:
        base: the repository root.
        suffixes: the extensions to keep; empty — every departing path, whatever it is.

    ⚠ Its own pair of `git` calls rather than `commit_scope_changes`: that one shows
    what is changed **in the tree**, while a deploy also carries what is already
    committed but not yet on origin. Different questions, different answers.

    ⚠ No base branch (fresh clone, own branch name) — the working tree remains. An
    empty answer is legal: deploys happen without code changes too.

    ⚠ The default filter is **code the checks can read**: `git` output also contains
    snapshots, dumps, and images, and `tool_instead` would find text-like marks in them.
    A check that judges the file as bytes — the merge markers of `conflict` sit in a
    `.html` as happily as in a `.py` — asks for the unfiltered list.
    """
    out = []
    place = deploy_place(base)

    for args in ((['diff', '--name-only', f'{precheck_base_base_ref(base)}...HEAD'],),
                 (['diff', '--name-only', 'HEAD'],),
                 (['diff', '--name-only', '--cached'],)):
        got = subprocess.run(['git', '-C', str(base), *args[0]],
                             capture_output=True, text=True, check=False)
        if got.returncode == 0:
            out += [one for one in got.stdout.split('\n') if one.strip()]

    normalized = deploy_place_changed(place, out)
    return sorted({one for one in normalized if not suffixes or one.endswith(tuple(suffixes))})

def precheck_base_going(base: Path, path, going) -> bool:
    """Is this file departing. An empty `going` list — nothing departs.

    Search: departing file selection, whole project vs empty going.

    ⚠ `None` and `[]` are different here: `None` means "look at the whole project"
    (the `whole` flag), an empty list means "the deploy changes no code". Collapse
    them into one `if not going` and `--whole` would stop working, showing nothing.
    """
    if going is None:
        return True

    return precheck_base_short(base, path) in going

def precheck_base_lint_rows(base: Path, spots) -> list[dict]:
    """Every `code_lint` row of the tree, once per run: the `lint` check and the ratchet
    are two readings of one lint run, not two runs.

    Search: lint rows once per run, share code_lint findings between checks.

    ⚠ The cache lives for the life of the process and is keyed by a tree fingerprint
    (`_lint_stamp`), so an edited tree re-runs the linter even inside one long session.
    Rows of overlapping code dirs (a legacy `src/` standing above the new layout) are
    deduped by place, rule, name and line — a file must count once.
    """
    key = (str(base), precheck_base_base_ref(base), precheck_base_lint_stamp(base))
    if PRECHECK_LINT_ROWS_CACHE.get('key') != key:
        PRECHECK_LINT_ROWS_CACHE.clear()
        PRECHECK_LINT_ROWS_CACHE.update(key=key, rows=precheck_base_code_rows(base, spots, precheck_base_base_ref(base)))

    return PRECHECK_LINT_ROWS_CACHE['rows']

def precheck_base_lint_stamp(base: Path) -> str:
    """A tree fingerprint for the shared lint rows: HEAD plus what `git status` sees dirty.

    Search: lint rows cache stamp, tree fingerprint for lint.
    """
    return (precheck_base_git_answer(base, 'rev-parse', 'HEAD') or '?') + '|' + \
        precheck_base_git_answer(base, 'status', '--porcelain')

def precheck_base_code_rows(root: Path, rels, base_ref: str) -> list[dict]:
    """`code_lint` rows of the named code dirs, deduped by place+rule+name+line.

    Search: code lint rows of code dirs, deduped lint findings.

    With an empty `base_ref` nothing is git-scoped — the base unpack counts levels out
    of the picture: it judges the rule set, not who changed what.
    """
    seen, rows = set(), []
    for one in rels:
        for row in code_lint(str(root / one), cyrillic=False, base=base_ref or None):
            mark = (row['file'], row['kind'], row['name'], row['line'])
            if mark in seen:
                continue
            seen.add(mark)
            rows.append(row)
    return rows


def _github_origin(base: Path) -> str:
    """The github.com URL of `origin`, or '' when the remote is elsewhere.

    The configured value is read first: a joint release check redirects the URL to a local
    checkout (`url.<path>.insteadOf`), and `get-url` would then name a folder, so a private
    repository would be judged as one of unknown origin.
    """
    for args in (('config', '--get', 'remote.origin.url'), ('remote', 'get-url', 'origin')):
        url = (precheck_base_git(base, *args) or '').strip()
        if 'github.com' in url:
            return url
    return ''
