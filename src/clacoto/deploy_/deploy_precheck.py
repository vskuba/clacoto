"""
What to check before a deploy: fast static checks in one command.

Search: pre-deploy checks, static checks before deploy, deploy pre-flight, precheck stops before merge, precheck before merge, precheck gate before merge, precheck against a base branch.
Documentation: deploy_precheck

    PYTHONPATH=.clacoto/core python -m deploy_.deploy_precheck          # whole project
    PYTHONPATH=.clacoto/core python -m deploy_.deploy_precheck --only js,migrations
    PYTHONPATH=.clacoto/core python -m deploy_.deploy_precheck --base master

## ⚠⚠ Why a separate entry point when a test suite exists

The suite checks **behaviour**, and it has neither eyes nor reason for what
breaks exactly at deploy time: a Cyrillic identifier works, function order works,
a `.js` file with a typo breaks the page silently (the suite does not load it),
and a migration in a subdirectory simply does not run — `yoyo` does not descend
into subfolders. All of this is visible only by parsing files and takes seconds.

Hence the set: checks that are **static, fast, and offline from the database**.
Live things — running the suite, production state, applied migrations — are
deliberately not included here: a check that takes minutes stops being run before
every deploy, and it is needed exactly every time.

## What is checked

| Check         | With                | Why it breaks a deploy                     |
|---------------|---------------------|--------------------------------------------|
| `cyrillic`    | `code_cyrillic` + `tool_typo_cyrillic` | identifiers **and dict keys** in Latin script — the `rule/code_latin.md` §1 rule |
| `lint`        | `code_lint`         | the tool pattern: order, names, Search lines (`docs/rule/pattern_tool.md`) |
| `docs_lint`   | `docs_lint`         | a documentation page breaking the docs pattern — caught here, before the suite, not three minutes into it |
| `lekalo14`    | `lekalo14 check`    | a declared pattern, validator, exception or debt fault in the tree |
| `deploy_lint` | `deploy_lint` repository rules, `land` stage | a repository rule a landing can hold: versions, floors, git pins, entry points, service declarations, runtime paths, or a deploy rule without an existing holder — release-only rules do not block a land |
| `debt`        | `code_lint` (`--full` counts) | a rule whose whole-repo debt **grew** since the base — the ratchet: paying debt is optional, adding it is not |
| `env`         | `config_env`        | the env registry docs page drifted from `config_.config_env` — the table lies about a variable |
| `alias`       | `clacoto_alias`     | an alias site without a registry row, a row whose place is gone, the alias docs page drifted, a row past its `remove_after` |
| `docs`        | `docs_blocks`       | a generated docs block drifted from its renderer — the table lies about the code it describes |
| `isolation`   | `tests_isolation_adopt` | the suite conftest dropped the base isolation or made it conditional — exactly where the base is missing, the suite silently runs on the real home |
| `api`         | `clacoto_api` declarations | the frozen public names list changed without an API level bump — an extension's compatibility contract moved silently |
| `layers`      | `code_deps`         | a tool reaching into the core — the core/tools boundary (`docs/guide/clacoto.md`); `look` is old debt, `stop` is the same line touched now |
| `eco`         | `code_eco`          | the base naming a graduated extension — the reverse rule (`docs/rule/ecosystem.md` §1.1, rule 6); `look` is a known site, `stop` is a new name on a touched line |
| `channels`    | `code_channel`      | a hard-coded literal of another owner's channel — a path or port another layer declared, or an env read no registry knows (`docs/rule/ecosystem.md` §1.1 rule 9, `docs/rule/extension_declarations.md` §2); `look` is existing debt, `stop` is a new line |
| `surface`     | `code_surface`      | an import of the base off its public face — a private name, a phantom module, or a core name absent from `CLACOTO_API_NAMES` (`docs/reference/api_names.md`, guard iii); `look` is existing debt, `stop` is a new line |
| `tools_face`  | installed `clacoto_tools.api` | a production core import of a universal name/module absent from the frozen tools face, or a face removal without a major bump |
| `js`          | `js_check`          | a typo in a module = a dead page, and the suite stays silent |
| `migrations`  | `mysql_migration_check_check` | `ALTER` before `CREATE`, subdirectories out of `yoyo`'s sight |
| `collate`     | `mysql_collate_risks` | different collations in prod and locally — failure on prod |
| `pages`       | `page_wire_check`   | a template that does not exist, a page outside navigation |
| `dead`        | `code_dead`         | a name the change left without callers |
| `instead`     | `tool_instead`      | your own code on top of what the shared layer already has |
| `keys`        | dict-registry parsing | a key vanished from a registry — a set value on prod silently reverts to the default |
| `smoke`       | `deploy_smoke`     | a live entry point broken — the suite imports modules one by one and never sees the call site |
| `conflict`    | `deploy_conflict`  | a file still carrying both sides of a conflict (`<<<<<<<` with `>>>>>>>`), or an index with an unmerged path — half a merge deploys as a broken artifact |
| `hooks`       | `deploy_hooks`     | a registered hook that is gone, a card naming another event than the wiring, a hook that dies on the event it is handed, a hook over its budget or a budget over five times the measured median |
| `private`     | `code_private`    | traces of the private machine — public repositories only; private repos skip the words; routable IPv4, real-domain e-mail still run |
| `commits`     | `git log` + `code_private` | the commits ahead of the upstream: a non-noreply author on a public repo, a denylisted address, message shape, a required trailer |
| `test_removed` | `deploy_test_removed` | a test function that stood in the base and stands in no test file of the head any more, unless a commit of the range names it in `Removes test:` |
| `plugin`      | `deploy_plugin`   | a hooks.json entry points at a file that does not exist, or a skill without frontmatter — the plugin loads with a hole in it |
| `memory`      | journal `tests.memory` | the last full suite's peak RSS took more than 85 % of `tests.memory_limit_mb` — the next run risks the OOM wall (`look`, never a stop) |

## ⚠⚠ Two scopes, and the split is not cosmetic

The checks live on two sides of one line: **what a repository owes itself**, and **what only a
Clacoto repository owes the layer**.

`DEPLOY_PRECHECK_CONVENTIONS` — the layer's house rules: `cyrillic`, `lint`, `debt`, `env`,
`alias`, `docs`, `isolation`, `api`, `layers`, `eco`, `channels`, `surface`, `tools_face`,
`instead`, `hooks`,
`memory`. Every one of them asks the tree to match something defined in Clacoto: the tool
pattern, the base isolation plugin, the env and alias registries, the frozen API, the generated
docs blocks, the core/tools boundary. A standalone repository — its own `pyproject.toml`, no
`clacoto` among its dependencies, nothing of the layer's layout under `.clacoto/` (a profile
file there is not an attachment) — never asked for any of it, and holding its push for that is
how a check gets bypassed and then switched off.

What stays everywhere: `conflict` (a half-merged file), `private` (a secret or a machine name
leaving), `commits` (the author's identity on a public repo), `js`, `migrations`, `collate`,
`lock`, `plugin`, `pages`, `smoke`, `dead`, `keys`, `docs_lint`, `deploy_lint` and `lekalo14` (self-scoping:
the docs switch, the deploy rule pages and the matched pattern files decide, with a note where there is nothing to hold).
These judge the repository by its own artifacts, and most of them already skip themselves with a
note where the files are absent.

`clacoto.project.project.project_is_clacoto(root)` decides, and the repository's own
`.clacoto/dsh.json` may overrule it with `"clacoto_conventions": false` or `true`. On a skipped
run the report carries one `conventions` line — `not a Clacoto project — conventions skipped` —
so the missing sections read as a decision, not as a broken set.

⚠⚠ The check reads the same predicate through the same `deploy_precheck`, so a standalone
repository passes the push check on its own merits: a planted secret still holds it, the missing
isolation plugin no longer does.

⚠⚠ The `dead` selection is **doubly scoped**: dead code in a departing file plus
dead code whose name stood in the **removed** lines of the change. The second half
matters more: removing the last call in file `A` makes a function in file `B` —
untouched by the change — dead, and that is the most common way dead code appears.

## ⚠ Two strictness levels, and the difference is essential

`stop` — what breaks the deploy or violates a rule: fixed before the deploy.
`look` — guesses: `collate` searches by pattern, `pages` does not know the page
is hidden on purpose, `instead` returns candidates. They are printed but do not
hold the deploy — otherwise people would quickly learn to skip the whole set.

## ⚠⚠ Paths are taken by convention, and what is missing is silently skipped

`.clacoto/` (`src/` for unmigrated ones), `hooks/`, `migrations/`,
`data/**/public/js`, `data/**/template` — the convention of these projects, not
a setting. No directory — the check is skipped with a `missing` note, and that is
not an error: a library without `migrations/` has nothing to look at there.
`cyrillic` and `lint` look at every code directory on disk: check scripts are
code too, the rule is the same.

⚠ `js` requires `node` on the system. Without it the check honestly says it was
not run, rather than passing silently: "checked" and "could not check" are different.
"""


import concurrent.futures
import multiprocessing
import sys
import warnings

from pathlib import Path

# The file is also run directly by path. Then the file's own directory is first
# on the path, and `import deploy_` finds the sibling module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    import os
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.deploy_.deploy_report import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_NOTE_SECTIONS,
                                           DEPLOY_PRECHECK_ORDER, DEPLOY_PRECHECK_SHOW,
                                           DEPLOY_PRECHECK_STOP,
                                           deploy_report_format as deploy_precheck_format,
                                           deploy_report_stopped as deploy_precheck_stopped)
from clacoto.deploy_.deploy_verdict import deploy_verdict_put
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import (DEPLOY_PRECHECK_BASE, DEPLOY_PRECHECK_DEBT_SHOW,
                                             DEPLOY_PRECHECK_DEBT_TOP_FILES,
                                             DEPLOY_PRECHECK_HOOKS, DEPLOY_PRECHECK_MIGRATIONS,
                                             DEPLOY_PRECHECK_MIGRATION_MUTE,
                                             DEPLOY_PRECHECK_MIGRATION_STOP,
                                             DEPLOY_PRECHECK_MEMORY_RATIO,
                                             DEPLOY_PRECHECK_NOREPLY, DEPLOY_PRECHECK_SRCS,
                                             DEPLOY_PRECHECK_SUBJECT_MAX, DEPLOY_PRECHECK_TEST_TRIGGER,
                                             DEPLOY_PRECHECK_TRAILER_ENV,
                                             DEPLOY_PRECHECK_VISIBILITY_NOT_CHECKED,
                                             DEPLOY_PRECHECK_VISIBILITY_UNKNOWN)
from clacoto.precheck_.precheck_rules import PRECHECK_RULES
from clacoto.project.project import project_is_clacoto

# ⚠⚠ Which checks are the layer's HOUSE RULES, and which are facts about any repository.
#
# A check named here is skipped whole on a repository that does not belong to the Clacoto
# ecosystem (`clacoto.project.project.project_is_clacoto` says so, and the repository's own
# `.clacoto/dsh.json` may override): it cannot be asked to adopt the base isolation, name its
# folders by the tool pattern, keep the env and alias registries, freeze the API, or hold its
# docs blocks in sync — it never asked for the layer, and a check that demands the layer's
# conventions from a standalone repository is a check that gets switched off (or bypassed)
# the first time it holds a valid push. One line replaces the whole block:
# `not a Clacoto project — conventions skipped`.
#
# ⚠ The list is by CHECK NAME, and `DEPLOY_PRECHECK_ORDER` is the single source of which names
# exist: a new check must say on which side it stands, and the module docstring section
# "Two scopes" repeats the same split for the reader.
DEPLOY_PRECHECK_CONVENTIONS = ('cyrillic', 'lint', 'debt', 'env', 'alias', 'docs', 'isolation',
                               'api', 'layers', 'eco', 'channels', 'surface', 'tools_face',
                               'instead',
                               'hooks', 'memory')

# What the report says when the block above is switched off. ⚠ One line, and it names the
# reason — a reader who does not know why a third of the checks are missing will assume the set
# is broken, and the first guess at a broken check is the bypass.
DEPLOY_PRECHECK_CONVENTIONS_NOTE = ('not a Clacoto project — conventions skipped '
                                    '(`.clacoto/dsh.json`: `"clacoto_conventions": true` to ask '
                                    'for them)')

# The cheap lints run together: `lint`, `docs_lint` and `lekalo14` are all
# whole-tree static passes over the same checkout, so one waits for none of the
# others — and none of them waits for the rest of the set either. They run in
# separate processes, not threads: the lints are pure Python, and under the GIL
# three threads are one slow thread. Their findings land together, in
# `DEPLOY_PRECHECK_ORDER`, so one fix round covers every stop. `debt` reads the
# same `code_lint` rows as `lint`, so it runs after `lint` lands.
DEPLOY_PRECHECK_PARALLEL = ('lint', 'docs_lint', 'lekalo14')

# The checks by name, for the runner and for code that reads the set as a dict.
_CHECKS = dict(PRECHECK_RULES)


def deploy_precheck(root='.', only=(), skip=(), whole=False, base=None) -> list[dict]:
    """Fast pre-deploy code checks: Cyrillic, tool pattern, js, migrations.

    Search: lint the branch; run the linter before deploy; static code checks before release.

    Args:
        root: project root.
        only: only these checks (names from `DEPLOY_PRECHECK_ORDER`); empty — all of them.
        skip: skip these.
        whole: look at the whole project, not only the departing changes.
        base: base ref to compare against (default: the repository's default branch);
            an explicitly named ref that does not exist raises a clear error.

    Returns:
        list[dict]: entries `{check, level, where, what}` — check name, strictness
        (`stop`/`look`), place, and substance. Entries with an empty `level` are
        notes about the check itself ("missing directory", "no node"), not findings.

    ⚠⚠ By default **what is departing** is checked, not the whole project. On a live
    project the difference is decisive: a full pass gave 642 blocking findings — all
    the accumulated debt at once, including the frozen initial schema. A set that
    demands fixing 642 places on day one does not get run on day two.

    ⚠ `whole=True` is for a one-off debt survey, not for a deploy.

    ⚠⚠ A repository that does not belong to the Clacoto ecosystem gets **the universal half**
    of the set only — see `DEPLOY_PRECHECK_CONVENTIONS`: secrets, identities, merge markers,
    parseable modules, migrations, locks, the repo's own wiring. The layer's house rules (the
    tool pattern, the base isolation, the registries, the frozen API, the docs blocks) are
    skipped with one `conventions` note, and the repository's own `.clacoto/dsh.json` may state
    the answer outright as `clacoto_conventions: true|false`. A standalone repository must not
    be held for not importing the layer it never asked for.

    ⚠ The order follows `DEPLOY_PRECHECK_ORDER`, not strictness: the output is read
    top to bottom, and one check should not be smeared across it in two places.

    ⚠⚠ The cheap lints (`lint`, `docs_lint`, `lekalo14`) run in parallel with
    each other and with the rest of the set (`DEPLOY_PRECHECK_PARALLEL`): a stop in
    one does not hide the others, so every finding lands in one run and one round
    of fixes covers them all. The report still follows the declared order.

    ⚠⚠ A check's own error does not crash the set: it becomes a `stop` entry with
    the exception text. Otherwise one broken check would cancel all the others —
    right before a deploy, when the set is needed.
    """
    root_path = Path(root).resolve()
    chosen, sha = precheck_base.precheck_base_base_resolve(root_path, base)
    precheck_base.PRECHECK_BASE_REF_ACTIVE = chosen
    precheck_base.PRECHECK_VISIBILITY_CACHE.clear()
    try:
        # ⚠ A name of `DEPLOY_PRECHECK_NOTE_SECTIONS` is a report section carrying a message about
        # the set itself — there is no check behind it to run.
        want = [one for one in DEPLOY_PRECHECK_ORDER
                if (not only or one in only) and one not in skip
                and one not in DEPLOY_PRECHECK_NOTE_SECTIONS]
        going = None if whole else precheck_base.precheck_base_changed(root_path)
        found = []

        # ⚠⚠ A repository outside the ecosystem is judged on its own correctness only: the house
        # rules of the layer (see `DEPLOY_PRECHECK_CONVENTIONS`) drop out, and the report says so in
        # one line instead of leaving a third of its sections silently missing.
        #
        # ⚠ An `--only` naming a convention check asks for it anyway — an explicit request outranks
        # the predicate, because `--only isolation` is a question somebody wants answered. And the
        # note is printed only when something was really dropped: a run asked for `--only js` stays
        # exactly as short as it was before the split existed.
        if not project_is_clacoto(root_path):
            asked = set(only) & set(DEPLOY_PRECHECK_CONVENTIONS)
            dropped = [one for one in want
                       if one in DEPLOY_PRECHECK_CONVENTIONS and one not in asked]
            if dropped and 'conventions' not in skip:
                want = [one for one in want if one not in dropped]
                found.append(precheck_base.precheck_base_note('conventions', DEPLOY_PRECHECK_CONVENTIONS_NOTE))

        # ⚠ Parsing foreign files sprinkles `SyntaxWarning` (obsolete escapes in someone
        # else's strings), and the warnings went to stderr **interleaved with the check report**.
        # They have nothing to do with findings: fixing them is not the job of a pre-deploy check.
        warnings.simplefilter('ignore', SyntaxWarning)

        parallel = [one for one in want if one in DEPLOY_PRECHECK_PARALLEL]
        if parallel:
            # ⚠⚠ The cheap lints start first and run while the rest of the set
            # runs; their rows are collected in `DEPLOY_PRECHECK_ORDER` below,
            # so the report reads as if they had run one by one. `debt` waits
            # for `lint` — it reads the same `code_lint` rows.
            results = {}
            try:
                with concurrent.futures.ProcessPoolExecutor(
                        max_workers=len(parallel),
                        mp_context=multiprocessing.get_context('fork')) as pool:
                    futures = {one: pool.submit(_run_check, root_path, one, going)
                               for one in parallel}
                    for one in want:
                        if one in parallel or (one == 'debt' and 'lint' in futures):
                            continue
                        results[one] = _run_check(root_path, one, going)
                    for one in parallel:
                        results[one] = futures[one].result()
                    if 'debt' in want and 'debt' not in results:
                        results['debt'] = _run_check(root_path, 'debt', going)
            except Exception:                    # noqa: BLE001 — no fork, no pool: run them in place
                for one in want:
                    if one not in results:
                        results[one] = _run_check(root_path, one, going)
            found += [row for one in want for row in results[one]]
        else:
            for name in want:
                found += _run_check(root_path, name, going)
    finally:
        precheck_base.PRECHECK_BASE_REF_ACTIVE = None
        precheck_base.PRECHECK_VISIBILITY_CACHE.clear()

    return found


def deploy_precheck_main() -> int:
    """The CLI over the checks: `python -m clacoto.deploy_.deploy_precheck [root]`.

    Exit code 1 — there are `stop` findings; 0 — you can deploy; 2 — the named base ref
    does not exist.

    Search: precheck before deploy, deploy check command, is it safe to deploy, precheck stops before merge, precheck before merge, precheck check before merge, precheck against base branch.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Fast static checks before a deploy.')
    ap.add_argument('root', nargs='?', default='.', help='project root')
    ap.add_argument('--only', default='', help='only these checks, comma-separated')
    ap.add_argument('--skip', default='', help='skip these')
    ap.add_argument('--full', action='store_true', help='all findings, no truncation')
    ap.add_argument('--whole', action='store_true',
                    help='the whole project, not only the departing changes (debt survey)')
    ap.add_argument('--base', default='', metavar='REF',
                    help='base ref to compare against (default: the repository default branch)')
    ns = ap.parse_args()
    root_path = Path(ns.root).resolve()
    ref = ns.base or None
    try:
        chosen, sha = precheck_base.precheck_base_base_resolve(root_path, ref)
        found = deploy_precheck(ns.root,
                                only=tuple(one for one in ns.only.split(',') if one),
                                skip=tuple(one for one in ns.skip.split(',') if one),
                                whole=ns.whole, base=ref)
    except ValueError as bad:
        print(f'error: {bad}', file=sys.stderr)
        return 2
    text = deploy_precheck_format(found, show=10_000 if ns.full
                                  else DEPLOY_PRECHECK_SHOW)
    print(_report_with_base(text, found, chosen, sha))
    if not (ns.only or ns.skip or ns.whole):             # a part of the set says nothing about the commit
        kept = deploy_verdict_put(root_path, stopped=deploy_precheck_stopped(found), report=text, by='deploy_precheck')
        print('The outcome is kept for this commit: the push reads it.' if kept else
              'The outcome is not kept: there are uncommitted changes, the push will ask for a check.')

    return 1 if deploy_precheck_stopped(found) else 0


def _report_with_base(text: str, found, ref: str, sha: str) -> str:
    """The report with its summary line naming the base ref and commit it was measured against.

    Search: precheck summary base ref sha, report against base branch.
    """
    stopped = deploy_precheck_stopped(found)
    verdict = '✗ Deploy is held' if stopped else '· No blocking findings'
    summary = f'{verdict}: {stopped} stops vs {ref} @ {sha or "?"}.'
    lines = text.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].lstrip().startswith(('✗ Deploy is held', '· No blocking findings')):
            lines[index] = summary
            return '\n'.join(lines)
    return text + '\n' + summary


def _run_check(root_path: Path, name: str, going) -> list[dict]:
    """One check's rows: an exception becomes a `stop` entry, never a lost set.

    "Could not check" is not "checked": a crashed check holds the deploy like a finding does.
    """
    try:
        return _CHECKS[name](root_path, going)
    except Exception as bad:  # noqa: BLE001 — see the ⚠⚠ above `deploy_precheck`
        return [{'check': name, 'level': precheck_base.DEPLOY_PRECHECK_STOP,
                 'where': '', 'what': f'check crashed: {type(bad).__name__}: {bad}'}]


if __name__ == '__main__':
    sys.exit(deploy_precheck_main())
