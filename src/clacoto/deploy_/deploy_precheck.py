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
how a gate gets bypassed and then switched off.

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

⚠⚠ The gate reads the same predicate through the same `deploy_precheck`, so a standalone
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
`cyrillic` and `lint` look at every code directory on disk: gate scripts are
code too, the rule is the same.

⚠ `js` requires `node` on the system. Without it the check honestly says it was
not run, rather than passing silently: "checked" and "could not check" are different.
"""
import ast
import concurrent.futures
import hashlib
import json
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings

from pathlib import Path

# The file is also run directly by path. Then the file's own directory is first
# on the path, and `import deploy_` finds the sibling module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.file_.file_walk import file_walk
from clacoto.code_.code_lint import code_lint
from clacoto.clacoto.code_.code_deps import code_deps_is_test, code_deps_layers
from clacoto.clacoto.code_.code_deps_graph import CODE_DEPS_CORE
from clacoto.clacoto.code_.code_eco import code_eco_reverse
from clacoto.clacoto.code_.code_channel import code_channel_findings
from clacoto.clacoto.code_.code_surface import code_surface_findings
from clacoto_tools.js_.js_check import js_check
from clacoto_tools.mysql_.migration.mysql_migration_check import mysql_migration_check_check
from clacoto_tools.mysql_.mysql_collate import mysql_collate_risks
from clacoto_tools.page_.page_wire import page_wire_check
from clacoto.code_.code_dead import CODE_DEAD_GONE, code_dead
from clacoto.tool_.tool_instead import tool_instead
from clacoto.tool_.tool_typo import tool_typo_cyrillic
from clacoto.code_.code_cyrillic import CODE_CYRILLIC_RE, CODE_CYRILLIC_SKIP, code_cyrillic
from clacoto.code_.code_change import code_change_map, code_change_stops
from clacoto.deploy_.deploy_smoke import deploy_smoke
from clacoto.deploy_.deploy_hooks import deploy_hooks
from clacoto.deploy_.deploy_plugin import deploy_plugin_manifest_check
from clacoto.deploy_.deploy_lock import deploy_lock_drift
from clacoto.deploy_.deploy_lekalo14 import (deploy_lekalo14_command, deploy_lekalo14_faults,
                                             deploy_lekalo14_run)
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.deploy_.deploy_integrate import (DEPLOY_INTEGRATE_LAYER_DEFAULTS,
                                              deploy_integrate_profile)
# The report vocabulary and renderer live in the leaf `deploy_report`: the smoke and hooks
# CLIs import them there, never back from this module (it imports their checks at load).
# The historical public addresses stay here — the names are re-exported, not renamed.
from clacoto.deploy_.deploy_verdict import deploy_verdict_put
from clacoto.deploy_.deploy_regen import deploy_regen_output
from clacoto.deploy_.deploy_report import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_NOTE_SECTIONS,
                                           DEPLOY_PRECHECK_ORDER, DEPLOY_PRECHECK_SHOW,
                                           DEPLOY_PRECHECK_STOP,
                                           deploy_report_format as deploy_precheck_format,
                                           deploy_report_stopped as deploy_precheck_stopped)
from clacoto.deploy_.deploy_conflict import deploy_conflict_findings
from clacoto.deploy_.deploy_test_removed import deploy_test_removed_findings
from clacoto.code_.code_private import (code_private_allow, code_private_allowed,
                                        code_private_file, code_private_tracked_files,
                                        code_private_word_file, code_private_word_hits,
                                        code_private_words)
from clacoto_tools.config_.config_env import CONFIG_ENV_VARS, config_env_page_drift
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto.clacoto.clacoto_alias import (clacoto_alias_expired, clacoto_alias_of,
                                           clacoto_alias_page_drift, clacoto_alias_rows,
                                           clacoto_alias_sites)
from clacoto.clacoto.clacoto_journal import clacoto_journal_append, clacoto_journal_events
from clacoto.docs_.docs_blocks import (docs_blocks_drift, docs_blocks_layer_dir,
                                       docs_blocks_page_home_drift,
                                       docs_blocks_prose_numbers)
from clacoto.docs_.docs_lint import DOCS_LINT_STOP, docs_lint, docs_lint_switch
from clacoto.docs_.docs_paths import docs_paths_page
from clacoto_tools.tests_.tests_isolation_adopt import tests_isolation_adopt_drift
from clacoto_tools.git_.git_commit import git_commit_ahead, git_commit_shape
from clacoto_tools.git_.git_ref import (git_ref_branch, git_ref_default_branch,
                                        git_ref_exists)
from clacoto.project.project import (CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                               CLACOTO_TOOLS_DIR, PROJECT_LEGACY_TOOLS_DIR,
                               project_code_packages, project_is_clacoto)

# Code directories by the projects' convention. ⚠ `cyrillic` and `lint` look at
# everything on disk: gate scripts are code too.
DEPLOY_PRECHECK_SRCS = (CLACOTO_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR)
                                           # code directories: the new one and, until migrate, the old ones
# The monorepo's tools member stays OUT of these floors on purpose: its code predates the
# core house style (docstring and naming conventions, literal fixture keys), so the house
# gates — cyrillic, lint, debt — hold the core until a tools house-style pass lands. The
# member is still held by every whole-tree gate: private, the graph gates, tools_face.
DEPLOY_PRECHECK_HOOKS = 'hooks'
DEPLOY_PRECHECK_MIGRATIONS = 'migrations'

# ⚠⚠ Which checks are the layer's HOUSE RULES, and which are facts about any repository.
#
# A check named here is skipped whole on a repository that does not belong to the Clacoto
# ecosystem (`clacoto.project.project.project_is_clacoto` says so, and the repository's own
# `.clacoto/dsh.json` may override): it cannot be asked to adopt the base isolation, name its
# folders by the tool pattern, keep the env and alias registries, freeze the API, or hold its
# docs blocks in sync — it never asked for the layer, and a gate that demands the layer's
# conventions from a standalone repository is a gate that gets switched off (or bypassed) the
# first time it holds a valid push. One line replaces the whole block:
# `not a Clacoto project — conventions skipped`.
#
# What STAYS, because it is not about Clacoto but about the repository hurting itself:
# `conflict` (a half-merged file deploys broken), `private` (a secret, a machine name, a real
# e-mail leaving the machine), `commits` (the author's identity on a public repo), `js` (a page
# module that does not parse), `migrations`/`collate` (the database will not come up), `lock`
# (dependencies moved out of the lock), `plugin` (the repo's own manifest wiring), `smoke` and
# `pages` (the repo's own entry points and templates, self-scoping), `dead`/`keys`
# (advisory `look` rows about the change itself).
#
# ⚠ `cyrillic` belongs to the conventions, not to the universal set: the rule it holds — names
# in Latin, prose in the human's language (`docs/rule/code_latin.md` §1), with the `# cyrillic-key:`
# mark for a foreign key — is this ecosystem's, and a repository written in another script is not
# breaking anything of ours.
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
# is broken, and the first guess at a broken gate is the bypass.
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

# The memory headroom line: the last full suite peak above this share of the profile's
# `MemoryMax` is a `look` — the wall is close, the run itself is not stopped.
DEPLOY_PRECHECK_MEMORY_RATIO = 0.85

# The fallback base ref for "what is departing" when no local default branch can be
# named. ⚠ Without it the working tree remains: a fresh clone or a differently named
# branch must not crash the set.
_DEPLOY_PRECHECK_BASE_DEFAULT = 'origin/master'
DEPLOY_PRECHECK_BASE = _DEPLOY_PRECHECK_BASE_DEFAULT
_BASE_REF_ACTIVE = None

# The debt ratchet: how many new offenders to name in one grown-rule finding; the rest
# goes into the count. Rows of `code_lint` are shared between the `lint` check and the
# ratchet in one run — the second full lint of the same tree would be smearing.
DEPLOY_PRECHECK_DEBT_SHOW = 5
# The `lint.debt` event's top-files list: the files with the most findings, capped so the
# event stays a fact, not a dump of the tree.
DEPLOY_PRECHECK_DEBT_TOP_FILES = 10
_LINT_ROWS_CACHE: dict = {}                # (root, tree fingerprint) -> deduped code_lint rows

# The gh visibility answer is asked at most once per precheck run: `private` and `commits`
# share it. Keyed by the base path and the current `_gh_visibility` object so a test's
# monkeypatched answer does not leak between repositories or fixtures.
_VISIBILITY_CACHE: dict = {}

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

# A word in the change text — it is used to search what was removed from removed lines.
_WORD = re.compile(r'\w+')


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
    global _BASE_REF_ACTIVE
    chosen, sha = _base_resolve(root_path, base)
    _BASE_REF_ACTIVE = chosen
    _VISIBILITY_CACHE.clear()
    try:
        # ⚠ A name of `DEPLOY_PRECHECK_NOTE_SECTIONS` is a report section carrying a message about
        # the set itself — there is no check behind it to run.
        want = [one for one in DEPLOY_PRECHECK_ORDER
                if (not only or one in only) and one not in skip
                and one not in DEPLOY_PRECHECK_NOTE_SECTIONS]
        going = None if whole else _changed(root_path)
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
                found.append(_note('conventions', DEPLOY_PRECHECK_CONVENTIONS_NOTE))

        # ⚠ Parsing foreign files sprinkles `SyntaxWarning` (obsolete escapes in someone
        # else's strings), and the warnings went to stderr **interleaved with the gate report**.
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
        _BASE_REF_ACTIVE = None
        _VISIBILITY_CACHE.clear()

    return found


def deploy_precheck_main() -> int:
    """The CLI over the checks: `python -m clacoto.deploy_.deploy_precheck [root]`.

    Exit code 1 — there are `stop` findings; 0 — you can deploy; 2 — the named base ref
    does not exist.

    Search: precheck before deploy, deploy check command, is it safe to deploy, precheck stops before merge, precheck before merge, precheck gate before merge, precheck against base branch.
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
        chosen, sha = _base_resolve(root_path, ref)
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


DEPLOY_PRECHECK_VISIBILITY_UNKNOWN = (
    'the visibility of the repository is unknown: GitHub did not answer')
DEPLOY_PRECHECK_VISIBILITY_NOT_CHECKED = 'not checked: GitHub did not answer'
DEPLOY_PRECHECK_TEST_TRIGGER = 'deploy_tests'


def _visibility_unknown_row(check: str) -> dict:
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


def _run_check(root_path: Path, name: str, going) -> list[dict]:
    """One check's rows: an exception becomes a `stop` entry, never a lost set.

    "Could not check" is not "checked": a crashed check holds the deploy like a finding does.
    """
    try:
        return _CHECKS[name](root_path, going)
    except Exception as bad:  # noqa: BLE001 — see the ⚠⚠ above `deploy_precheck`
        return [{'check': name, 'level': DEPLOY_PRECHECK_STOP,
                 'where': '', 'what': f'check crashed: {type(bad).__name__}: {bad}'}]


def _default_base_ref(base: Path) -> str:
    """The repository's local default branch; the historical constant when none can be named.

    Search: base branch default, compare against the default branch.

    ⚠ The local branch is read, not a remote-tracking ref: landed work moves it ahead of the
    remote, and the base a deploy is measured against must be the branch as it stands now.
    """
    try:
        return git_ref_default_branch(base)
    except Exception:                  # noqa: BLE001 — no git, no default branch: keep the old fallback
        return DEPLOY_PRECHECK_BASE


def _base_ref(base: Path) -> str:
    """The base ref in force: an explicit `--base`, a test override, else the default branch.

    Search: base branch in force, compare against base ref.
    """
    if _BASE_REF_ACTIVE:
        return _BASE_REF_ACTIVE
    if DEPLOY_PRECHECK_BASE != _DEPLOY_PRECHECK_BASE_DEFAULT:
        return DEPLOY_PRECHECK_BASE
    return _default_base_ref(base)


def _base_resolve(base: Path, ref=None) -> tuple:
    """Resolve the base ref and its commit sha; an explicitly named missing ref is an error.

    Search: resolve base branch sha, check base ref exists.

    Returns:
        `(ref, sha)` — the ref name and its commit sha; an empty sha when the default base
        cannot be resolved (a fresh clone without the default branch stays tolerant).
    """
    chosen = ref if ref else _base_ref(base)
    sha = _git_answer(base, 'rev-parse', '--verify', '--quiet', f'{chosen}^{{commit}}')
    if ref and not sha:
        raise ValueError(f'base ref `{ref}` not found in {base} — '
                         f'name an existing branch, tag or commit')
    return chosen, sha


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


def _check_cyrillic(base: Path, going) -> list[dict]:
    """Cyrillic in code identifiers and dict keys: names in Latin, Russian in prose.

    ## ⚠⚠ Two checks under one line, and the second appeared later

    `code_cyrillic` judges **identifiers** — `ast` sees them as nodes. A dict key
    is an ordinary string literal for it and is invisible there: `{'текст': ''}`
    stood in a table parser for years with a green gate. Keys are judged by
    `tool_typo_cyrillic`, called right here — the code_latin.md §1 rule covers names and keys
    alike, and splitting it across two report lines would split attention too.

    ⚠ A foreign key (a scenario step name, a protocol field) is marked in code with
    `# cyrillic-key: reason` — a mark without a reason **remains** a finding.
    """
    spots = [base / one for one in _code_dir_names(base, *DEPLOY_PRECHECK_SRCS,
                                                    DEPLOY_PRECHECK_HOOKS)]
    if not spots:
        return [_note('cyrillic', f'{DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    moved = code_change_map(base, _base_ref(base)) or {}

    out = []

    for spot in spots:
        for one in code_cyrillic(str(spot), skip=_check_cyrillic_skip(spot)):
            if not _going(base, one['file'], going):
                continue

            out.append({'check': 'cyrillic',
                        'level': _cyrillic_level(base, moved, one['file'], one['line']),
                        'where': f"{_short(base, one['file'])}:{one['line']}",
                        'what': f"name `{one['name']}`"})

    for spot in spots:
        for one in tool_typo_cyrillic(str(spot)):
            # ⚠ The `where` of this check is a path **relative to its own root**, not
            # to the project root: we build the full one, otherwise the selection by
            # departing files will not match.
            where = str(spot / one['where'])
            if not _going(base, where, going):
                continue

            out.append({'check': 'cyrillic',
                        'level': _cyrillic_level(base, moved, where, one['line']),
                        'where': f"{_short(base, where)}:{one['line']}",
                        'what': f"{one['hint']}: `{one['word']}`"})

    return out


def _cyrillic_level(base: Path, moved: dict, where: str, line: int) -> str:
    """The level of one Cyrillic finding: `stop` on a line the change really touched.

    A line that only moved keeps its old debt at `look`; a new file owes the whole —
    the same move-aware reading `code_lint` gives its own findings.
    """
    change = moved.get(str((base / where).resolve()), {'new': True, 'ranges': []})

    return DEPLOY_PRECHECK_STOP if code_change_stops(change, line) else DEPLOY_PRECHECK_LOOK


def _check_cyrillic_skip(spot: Path) -> tuple:
    """What is not code inside the tools directory: under `.clacoto/` artifacts are not checked."""
    return (CODE_CYRILLIC_SKIP + CLACOTO_ARTIFACT_DIRS
            if spot.name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR) else CODE_CYRILLIC_SKIP)


def _check_lint(base: Path, going) -> list[dict]:
    """The tool pattern of the departing files: order, names, docstrings, Search lines.

    ⚠ `cyrillic=False`: the `cyrillic` check above already reports that lane, and the
    same finding under two headings is two findings for one problem. The `base` ref is
    passed so "changed" means here what it means in `_changed`: committed-but-not-pushed
    code deploys too, and it owes the pattern rules.
    """
    spots = _code_dir_names(base, *DEPLOY_PRECHECK_SRCS, DEPLOY_PRECHECK_HOOKS)
    if not spots:
        return [_note('lint', f'{DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    return [{'check': 'lint', 'level': one['level'],
             'where': f"{_short(base, one['file'])}:{one['line']}",
             'what': f"{one['kind']} [{one['name']}]: {one['what']}"}
            for one in _lint_rows(base, spots) if _going(base, one['file'], going)]


def _check_docs_lint(base: Path, going) -> list[dict]:
    """The documentation pattern (`docs_lint`): stops only, whole tree.

    ⚠ Applicability is the repository's own: `docs_lint_switch` — every docs root has
    only `readme.md` and the four folders. A repository that has not moved its docs
    skips with a note; where it has, every stop holds the deploy, so a docs breakage
    is caught here, before the suite runs, not three minutes into it.
    """
    if not docs_lint_switch(base):
        return [_note('docs_lint', 'docs not moved — skipped')]
    return [{'check': 'docs_lint', 'level': one['level'],
             'where': f"{_short(base, one['file'])}:{one['line']}",
             'what': f"{one['kind']}: {one['what']}"}
            for one in docs_lint(base) if one.get('level') == DOCS_LINT_STOP]


def _check_lekalo14(base: Path, going) -> list[dict]:
    """The declared patterns, validators, exceptions and debt: whole tree, every fault stops.

    ⚠ The check runs without `--base`: the exceptions and the debt live in `.lekalo14`, so a
    fault the repository still carries stops the land. A repository that never had `.lekalo14`
    skips with a note; one that had it on the base and lost it is stopped, or deleting the
    folder would pass as silence.
    The run and its journal event are `deploy_lekalo14`.
    """
    if not (base / '.lekalo14').is_dir():
        if _show(base, '.lekalo14'):
            return [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': '.lekalo14:1',
                     'what': 'the folder with the rules is gone: put it back'}]
        return [_note('lekalo14', 'no .lekalo14 folder — skipped')]
    if not deploy_lekalo14_command():
        return [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': '.lekalo14:1',
                 'what': 'lekalo14 is not installed: run `uv pip install -r requirements-dev.txt` '
                             'in the core checkout'}]
    done = deploy_lekalo14_run(base, 'land')
    if done.returncode == 0:
        return []
    found = [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': place, 'what': what}
             for place, what in deploy_lekalo14_faults(done.stdout)]
    return found or [{'check': 'lekalo14', 'level': DEPLOY_PRECHECK_STOP, 'where': '.lekalo14:1',
                      'what': (done.stderr or done.stdout).strip()[-300:] or 'no answer'}]


def _check_debt(base: Path, going) -> list[dict]:
    """The debt ratchet: a rule whose whole-tree `--full` count grew since the base holds the deploy.

    ## ⚠⚠ Why counts when `lint` already reads the files

    `lint` judges **changed** code, so a rule's whole-repo debt — the `--full` picture —
    stays invisible: a fresh repo showed 642 findings nobody ever counted, and nothing
    stopped the 643rd. Growth usually surfaces as a `lint` stop anyway, but not always:
    an untracked new file is outside `_changed`, so `lint` hides it and the ratchet does
    not. The ratchet is the backstop for every such hole, and its side product — the
    per-rule counts of every run — is what makes the debt visible in the stats report
    (`docs/rule/pattern_tool.md`).

    ⚠ Shrinking counts never hold the deploy: paying debt down is optional, adding it
    is not. The comparison is against the **base tree** (the selected base ref), not
    the branch tip — what the repo inherits is what it may not grow on top of.

    ⚠ The base counts are the slow half: the base tree is unpacked once per tree hash
    into `~/.cache/clacoto/lint_debt/` and re-linted only when the base moves.
    """
    spots = _code_dir_names(base, *DEPLOY_PRECHECK_SRCS, DEPLOY_PRECHECK_HOOKS)
    if not spots:
        return [_note('debt', f'{DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    now = _debt_now(base, spots)
    before = _debt_base(base, spots)
    _debt_record(base, now, before)

    if before is None:
        return [_note('debt', f'base {_base_ref(base)} is not visible — the ratchet is silent')]

    out = []
    for kind in sorted(set(now['counts']) | set(before['counts'])):
        low, high = int(before['counts'].get(kind, 0)), int(now['counts'].get(kind, 0))
        if high <= low:
            continue
        fresh = sorted(now['ids'].get(kind, ()) - set(before['ids'].get(kind, ())))
        more = f' … and {len(fresh) - DEPLOY_PRECHECK_DEBT_SHOW} more' \
            if len(fresh) > DEPLOY_PRECHECK_DEBT_SHOW else ''
        out.append({'check': 'debt', 'level': DEPLOY_PRECHECK_STOP, 'where': '',
                    'what': f"{kind} debt grew {low} → {high}"
                            + (f': new {", ".join(fresh[:DEPLOY_PRECHECK_DEBT_SHOW])}{more}' if fresh else '')})
    return out


def _lint_rows(base: Path, spots) -> list[dict]:
    """Every `code_lint` row of the tree, once per run: the `lint` check and the ratchet
    are two readings of one lint run, not two runs.

    Search: lint rows once per run, share code_lint findings between checks.

    ⚠ The cache lives for the life of the process and is keyed by a tree fingerprint
    (`_lint_stamp`), so an edited tree re-runs the linter even inside one long session.
    Rows of overlapping code dirs (a legacy `src/` standing above the new layout) are
    deduped by place, rule, name and line — a file must count once.
    """
    key = (str(base), _base_ref(base), _lint_stamp(base))
    if _LINT_ROWS_CACHE.get('key') != key:
        _LINT_ROWS_CACHE.clear()
        _LINT_ROWS_CACHE.update(key=key, rows=_code_rows(base, spots, _base_ref(base)))

    return _LINT_ROWS_CACHE['rows']


def _lint_stamp(base: Path) -> str:
    """A tree fingerprint for the shared lint rows: HEAD plus what `git status` sees dirty."""
    return (_git_answer(base, 'rev-parse', 'HEAD') or '?') + '|' + \
        _git_answer(base, 'status', '--porcelain')


def _debt_now(base: Path, spots) -> dict:
    """The current per-rule counts and offender ids of the tree under check."""
    return _debt_snapshot(_lint_rows(base, spots), base)


def _debt_base(base: Path, spots):
    """The base tree's per-rule counts and ids, cached by tree hash; None — the base is invisible.

    Search: lint debt counts of the base revision, cache code_lint by tree hash.
    """
    tree = _git_answer(base, 'rev-parse', '--verify', '--quiet',
                       f'{_base_ref(base)}^{{tree}}')
    if not tree:
        return None
    moved = _debt_moved(base, spots)
    cache = _debt_cache_file(tree, moved)
    try:
        if cache.is_file():
            snap = json.loads(cache.read_text(encoding='utf-8'))
            snap['ids'] = {one: set(mark) for one, mark in snap['ids'].items()}
            return snap
    except (OSError, ValueError):
        pass                             # a cache is a cache — a broken one just recomputes

    rows = _debt_base_snapshot(base, tree, spots, moved)
    if rows is None:
        return None
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'counts': rows['counts'],
                                     'ids': {one: sorted(mark)
                                            for one, mark in rows['ids'].items()}},
                                    ensure_ascii=False), encoding='utf-8')
        for old in sorted(cache.parent.glob('*.json'),
                          key=lambda one: one.stat().st_mtime, reverse=True)[20:]:
            old.unlink(missing_ok=True)  # a bounded cache: the newest trees, the rest is dust
    except OSError:
        pass
    return rows


def _debt_base_snapshot(base: Path, tree: str, spots, moved=None):
    """The code dirs of the base tree, unpacked to a temp dir and counted; None — nothing to unpack.

    Search: lint a git revision without touching the tree, git archive unpack for debt.

    ⚠ `git archive` + `tar`: read-only, no second worktree, no new ref — the tree under
    check is never moved, and an odd checkout (a dirty file, a locked index) cannot
    distort the base counts.

    ⚠ A file that moved into a code dir brings its old debt along: it is counted at its former
    place and named by the new one, or a package folder renamed whole reads as all-new debt.
    """
    moved = moved or {}
    dirs = [one for one in spots if _git_answer(base, 'ls-tree', '--name-only',
                                                tree, '--', one)]
    former = sorted({old.split('/')[0] for old in moved if '/' in old} - set(dirs))
    kept = tuple(f'{one}/' for one in dirs)
    dirs += former
    if not dirs:
        return None
    with tempfile.TemporaryDirectory(prefix='clacoto-debt-') as tmp:
        try:
            unpacked = subprocess.run(
                ['git', '-C', str(base), 'archive', '--format=tar', tree, '--', *dirs],
                capture_output=True, check=False)
            if unpacked.returncode != 0:
                return None
            extracted = subprocess.run(['tar', '-x', '-C', tmp, '-f', '-'],
                                       input=unpacked.stdout, capture_output=True, check=False)
            if extracted.returncode != 0:
                return None
            root = Path(tmp)
            rows = _code_rows(root, [one for one in dirs if (root / one).is_dir()], '')
            counted = []
            for one in rows:
                where = os.path.relpath(str(one['file']), str(root))
                if where in moved or where.startswith(kept):
                    counted.append({**one, 'file': str(root / moved.get(where, where))})
            return _debt_snapshot(counted, root)
        except OSError:
            return None


def _debt_moved(base: Path, spots) -> dict:
    """`{former path: new path}` of the files that came into the code dirs from outside them.

    Search: files moved since the base revision, lint debt of renamed files.
    """
    inside = tuple(f'{one}/' for one in spots)
    answer = _git_answer(base, 'diff', '-M', '--name-status', '--diff-filter=R', '-l0',
                         _base_ref(base), '--')
    pairs = [one.split('\t')[1:3] for one in answer.splitlines() if one.count('\t') == 2]
    return {old: new for old, new in pairs
            if new.startswith(inside) and not old.startswith(inside)}


def _code_rows(root: Path, rels, base_ref: str) -> list[dict]:
    """`code_lint` rows of the named code dirs, deduped by place+rule+name+line.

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


def _debt_snapshot(rows, root) -> dict:
    """Counts per rule and `{kind: {relpath::name}}` from `code_lint` rows, paths under `root`.

    The snapshot also counts the STOP findings (a row without a level is a stop, as in
    `code_lint`) and the files with the most findings, capped — the `lint.debt` event's
    extra facts the report reads beside the per-rule counts.
    """
    counts, ids, files = {}, {}, {}
    stop = 0
    for one in rows:
        kind = one['kind']
        counts[kind] = counts.get(kind, 0) + 1
        if str(one.get('level', 'stop')) == 'stop':
            stop += 1
        try:
            where = os.path.relpath(str(one['file']), str(root))
        except ValueError:               # a foreign drive (Windows) — the absolute path is the id
            where = str(one['file'])
        ids.setdefault(kind, set()).add(f"{where}::{one['name']}")
        files[where] = files.get(where, 0) + 1
    top_files = [{'file': file, 'count': n} for file, n in
                 sorted(files.items(), key=lambda one: -one[1])[:DEPLOY_PRECHECK_DEBT_TOP_FILES]]
    return {'counts': counts, 'ids': ids, 'stop': stop, 'top_files': top_files}


def _debt_record(base: Path, now: dict, before) -> None:
    """One `lint.debt` journal event per run: the counts themselves — the report reads
    the trend, the ratchet never does. Failure-soft, like every journal write.

    Search: lint debt journal record, per-run debt counts event.

    ⚠ Attributed to the MAIN checkout: a run in a linked worktree is the repo's fact,
    the same subject the stats report buckets by (`tests.run` does the same).
    """
    try:
        counts = {one: int(now['counts'].get(one, 0))
                  for one in sorted(set(now['counts']) | set((before or {}).get('counts') or {}))}
        main = _debt_repo(base)
        name = main.name or base.name
        was = os.getcwd()
        try:
            if main.is_dir():
                os.chdir(main)
            clacoto_journal_append('lint.debt',
                                   {'repo': name, 'counts': counts,
                                    'stop': int(now.get('stop') or 0),
                                    'top_files': list(now.get('top_files') or [])},
                                   project=name)
        finally:
            os.chdir(was)
    except Exception:                    # noqa: BLE001 — the record must not break the checks
        pass


def _debt_repo(base: Path) -> Path:
    """The MAIN checkout of the repo under check — the name and subject the record is filed under."""
    try:
        top = config_root_git(str(base), 'rev-parse', '--show-toplevel')
        return config_root_main_root(Path(top) if top else base)
    except Exception:                    # noqa: BLE001 — a repo fact must not break the record
        return base


def _debt_cache_file(tree: str, moved=None) -> Path:
    """The cache slot of one base tree and of the moves counted with it: the home is re-read at
    call time, so a test with a temporary home redirects the cache without re-import (`_target`
    journal way)."""
    mark = hashlib.sha256(json.dumps(moved, sort_keys=True).encode()).hexdigest()[:12] if moved else ''
    return Path.home() / '.cache' / 'clacoto' / 'lint_debt' / f"{tree}{'-' + mark if mark else ''}.json"


def _git_answer(base: Path, *args: str) -> str:
    """Stdout of a read-only `git` word over the tree; empty — no git, no answer."""
    try:
        got = subprocess.run(['git', '-C', str(base), *args],
                             capture_output=True, text=True, check=False)
    except OSError:
        return ''
    return got.stdout.strip() if got.returncode == 0 else ''


def _check_env(base: Path, going) -> list[dict]:
    """The env registry docs page held to the registry: a drifted table misnames a variable.

    ⚠ Like `smoke` and `plugin`, applicability depends on the **repository**, not the change:
    the check runs where the layer's `clacoto-tools/docs/reference/env_registry.md` lives and is skipped
    with a note elsewhere. The page is generated from `config_.config_env`; a hand edit or a
    registry change without a regenerate leaves the two out of sync, and the table then lies
    about a variable's default or owner. Deterministic and cheap, so a drift is `stop`.
    The page is compared with the registry of the tree under check, not of the running code:
    an integration checks a branch that may change both.
    """
    page = docs_paths_page(base, 'reference/env_registry.md')
    if page is None:
        return [_note('env', 'no clacoto-tools/docs/reference/env_registry.md — skipped')]

    return [{'check': 'env', 'level': DEPLOY_PRECHECK_STOP,
             'where': _short(base, one['where']), 'what': one['what']}
            for one in _env_page_drift(base, page)]


def _env_page_drift(base: Path, page: Path) -> list[dict]:
    """The drift findings of the env page, by the registry `base` itself carries when it has one."""
    if not (base / 'clacoto-tools' / 'clacoto_tools' / 'config_' / 'config_env.py').is_file():
        return config_env_page_drift(str(page))
    rc, want, err = deploy_regen_output(base, 'clacoto_tools.config_.config_env')
    if rc != 0:
        return [{'where': str(page), 'what': f'config_env --docs failed: {err.strip()[-300:]}'}]
    if page.read_text(encoding='utf-8') == want:
        return []
    return [{'where': str(page), 'what': 'the env registry docs page drifted from config_env — '
                                         'regenerate with `python -m clacoto_tools.config_.config_env --docs`'}]


def _check_alias(base: Path, going) -> list[dict]:
    """The deprecated-alias registry held to the tree: a site without a row, a row without a place.

    ⚠ Like `env`, applicability depends on the **repository**: the check runs where the layer's
    `docs/reference/alias_registry.md` lives and is skipped with a note elsewhere. Four properties
    (deterministic, cheap, repository-wide — not change-scoped), `stop` except the constant-reuse
    site, which is advisory `look`:

    * the docs page drifted from `clacoto_alias.py` (regenerate with `--docs`);
    * a row's `where` no longer exists (the file is gone, or the line is past its end);
    * an alias site in the tree has no row (the AST scan `clacoto_alias_sites`: an `old = new`
      rebind, a re-export shim, an `import … as old` in a deprecated module). A `constant_reuse`
      site — an imported cross-prefix UPPER_CASE constant rebind — is a reuse, not a renamed old
      name, and is `look`, as in `code_lint` `alias_registration`;
    * a row's `remove_after` has passed (the alias may now be removed — the wall).

    A deprecated env entry (its purpose names a legacy/deprecated name, env or fallback) must
    carry `replaces` — the env rename is registered in `config_env` once, never left implicit.
    """
    page = docs_paths_page(base, 'reference/alias_registry.md')
    if page is None:
        return [_note('alias', 'no docs/reference/alias_registry.md — skipped')]

    out = [{'check': 'alias', 'level': DEPLOY_PRECHECK_STOP,
            'where': _short(base, one['where']), 'what': one['what']}
           for one in clacoto_alias_page_drift(str(page))]

    for row in clacoto_alias_rows():
        spot = _alias_where_path(base, row.where)
        if spot is None:
            out.append({'check': 'alias', 'level': DEPLOY_PRECHECK_STOP, 'where': row.where,
                        'what': f'row `{row.old}` points at a place that does not exist'})

    for row in clacoto_alias_expired():
        out.append({'check': 'alias', 'level': DEPLOY_PRECHECK_STOP, 'where': row.where,
                    'what': f'`{row.old}` is past its remove_after ({row.remove_after}) — '
                            f'remove it or push the date'})

    spots = [base / one for one in _code_dir_names(base, *DEPLOY_PRECHECK_SRCS,
                                                    DEPLOY_PRECHECK_HOOKS, 'scripts')]
    root_py = base / 'clacoto_path.py'
    files = [one for spot in spots for one in file_walk(spot, ('.py',))]
    if root_py.is_file():
        files.append(root_py)
    for one in files:
        for site in clacoto_alias_sites(one, base):
            if clacoto_alias_of(site['old']) is None:
                # A constant reuse (an imported cross-prefix UPPER_CASE rebind) is a reuse, not a
                # renamed old name — advisory, never a wall, as in code_lint alias_registration.
                level = (DEPLOY_PRECHECK_LOOK if site['shape'] == 'constant_reuse'
                         else DEPLOY_PRECHECK_STOP)
                out.append({'check': 'alias', 'level': level,
                            'where': f'{_short(base, one)}:{site["line"]}',
                            'what': f'alias site `{site["old"]}` ({site["shape"]}) has no registry row'})

    for var in CONFIG_ENV_VARS:
        if re.search(r'(legacy|deprecated)\b.*\b(name|env|fallback)', var.purpose, re.I) \
                and not var.replaces:
            out.append({'check': 'alias', 'level': DEPLOY_PRECHECK_STOP, 'where': var.owner,
                        'what': f'deprecated env `{var.name}` carries no `replaces` — '
                                f'register the rename in config_env'})
    return out


def _alias_where_path(base: Path, where: str):
    """Resolve a row's `where` (`package/module.py:line`) to a file.

    Core rows live under `base`, tools-owned rows live in the installed `clacoto-tools`
    distribution (`clacoto_tools/path.py` and the universal packages under `clacoto_tools/`).
    The row still names the one file that owns the alias, wherever that file now ships.

    Returns the Path when the file exists and the line (if given) is within it; None otherwise.
    """
    found = re.match(r'^(.*?):(\d+)$', where)
    rel, line = (found.group(1), int(found.group(2))) if found else (where, 0)
    spots = [base / rel, base / 'src' / 'clacoto' / rel]
    try:
        import importlib.util
        spec = importlib.util.find_spec('clacoto_tools.path')
        tools_pkg = Path(spec.origin).parent if spec and spec.origin else None
        tools_root = tools_pkg.parent if tools_pkg else None
    except Exception:  # noqa: BLE001 — a missing tools distribution leaves only core rows
        tools_pkg = tools_root = None
    if tools_pkg is not None:
        spots += [tools_pkg / rel, tools_root / rel, tools_root / 'src' / 'clacoto' / rel]
    for spot in spots:
        if spot.is_file():
            if line:
                try:
                    count = len(spot.read_text(encoding='utf-8').splitlines())
                except OSError:
                    return None
                if line > count:
                    return None
            return spot
    return None


def _check_docs(base: Path, going) -> list[dict]:
    """The generated docs blocks held to their renderers: a drifted block lies about the code.

    ⚠ Like `env`, applicability depends on the **repository**, not the change: the check runs
    where the registered docs blocks live — the submodule or the checkout — and is skipped with
    a note elsewhere. The blocks are regenerated by `clacoto.docs_.docs_blocks --docs`; a hand
    edit or a code change without a regenerate leaves a block out of sync with the code it
    describes. Deterministic and cheap, so a drift is `stop`. The hand-typed package counts in
    the prose docs are held to the tree itself the same way — a stated number the tree disagrees
    with lies about the code exactly like a drifted block.
    """
    root = docs_blocks_layer_dir(base)
    if root is None:
        return [_note('docs', 'no registered docs blocks — skipped')]

    return ([{'check': 'docs', 'level': one['level'],
              'where': _short(base, root / one['where']), 'what': one['what']}
             for one in docs_blocks_drift(root)]
            + [{'check': 'docs', 'level': one['level'],
                'where': _short(base, root / one['where']), 'what': one['what']}
               for one in docs_blocks_prose_numbers(root)]
            + [{'check': 'docs', 'level': one['level'],
                'where': _short(base, root / one['where']), 'what': one['what']}
               for one in docs_blocks_page_home_drift(root)])


def _check_isolation(base: Path, going) -> list[dict]:
    """The base isolation adopted by the repo conftest: a suite must not run on the real home.

    ⚠ Like `docs`, applicability depends on the **repository**, not the change: the check reads
    the root conftest of any repo and says so in a note where there is no pytest suite at all.
    A declaration hidden inside `try:`/`if:` is `stop`: exactly on the machine where the base is
    not installed such a conftest skips the isolation silently, and the suite runs against the
    real home with a green report. The rule lives with the isolation itself, in
    `tests_.tests_isolation_adopt`; a suite whose conftest does not load the plugin cannot start
    — the declaration fails at conftest import.
    """
    return tests_isolation_adopt_drift(base)


_TOOLS_FACE_FILE = 'clacoto_tools/api.py'
_TOOLS_FACE_MEMBER_FILE = 'clacoto-tools/clacoto_tools/api.py'
                          # the same face inside the monorepo's workspace member
_TOOLS_FACE_SEQ_NAMES = ('CLACOTO_TOOLS_API_NAMES', 'CLACOTO_TOOLS_API_MODULES')


def _tools_face_decl(text: str):
    """Parse the frozen tools face declarations from `clacoto_tools.api.py` with `ast`.

    Returns `{'major', 'names', 'modules'}` or None when the declarations are absent or
    unreadable. The file is data to this check, never imported.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    major = None
    seqs = {}
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        key = node.targets[0].id
        if key == 'CLACOTO_TOOLS_API_MAJOR' and isinstance(node.value, ast.Constant):
            major = node.value.value
        elif key in _TOOLS_FACE_SEQ_NAMES and isinstance(node.value, (ast.Tuple, ast.List)):
            seqs[key] = tuple(one.value for one in node.value.elts
                              if isinstance(one, ast.Constant) and isinstance(one.value, str))
    if not isinstance(major, int) or any(key not in seqs for key in _TOOLS_FACE_SEQ_NAMES):
        return None
    return {'major': major, 'names': seqs['CLACOTO_TOOLS_API_NAMES'],
            'modules': seqs['CLACOTO_TOOLS_API_MODULES']}


def _tools_face_core_files(base: Path):
    """Core Python files under `base`, each paired with whether it is a test file.

    The scope is the core packages (`CODE_DEPS_CORE` plus nested `clacoto`), the
    core-in-place floors, the root bootstrap files and the root tests. Universal packages are
    outside the core scan; a test file is reported as `look`, production code as `stop`.
    """
    out, seen = [], set()

    def add(path: Path, is_test: bool):
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key not in seen and path.is_file():
            seen.add(key)
            out.append((path, is_test))

    core_heads = set(CODE_DEPS_CORE) | {'clacoto'}
    src = base / 'src' / 'clacoto'
    if src.is_dir():
        for child in sorted(src.iterdir()):
            if child.is_dir():
                if child.name in core_heads:
                    for path in child.rglob('*.py'):
                        if '__pycache__' not in path.parts:
                            add(path, path.name.endswith('_test.py'))
            elif child.suffix == '.py':
                add(child, child.name.endswith('_test.py'))
    for floor in ('hooks', 'scripts'):
        floor_dir = base / floor
        if floor_dir.is_dir():
            for path in floor_dir.rglob('*.py'):
                if '__pycache__' not in path.parts:
                    add(path, path.name.endswith('_test.py'))
    for name in ('sitecustomize.py', 'conftest.py'):
        add(base / name, False)
    root_tests = base / 'tests'
    if root_tests.is_dir():
        for path in root_tests.rglob('*.py'):
            if '__pycache__' not in path.parts:
                add(path, True)
    return out


def _tools_face_is_universal(module: str) -> bool:
    """Whether a canonical module address belongs to the universal side."""
    if module == 'clacoto_path' or module.startswith('clacoto_path.'):
        return True
    if module == 'clacoto_tools' or module.startswith('clacoto_tools.'):
        return True
    if module.startswith('clacoto.'):
        parts = module.split('.')
        return len(parts) > 1 and parts[1] not in set(CODE_DEPS_CORE) | {'clacoto'}
    return False


def _tools_face_chain(node) -> list:
    """The attribute chain of a `Name` root, or [] when the node is not one."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return []
    parts.append(node.id)
    return list(reversed(parts))


def _tools_face_refs(path: Path, base: Path, fold, universal_heads: set, known_modules: set) -> list:
    """Import-like references of one file, including module-attribute uses.

    Returns rows `{'line', 'module', 'names', 'kind'}` with `module` canonicalized when it is
    a layer module; records only references that can name the universal side (imports,
    importlib calls, and attribute chains rooted at a universal module). A broken file yields
    no rows.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return []
    core_heads = set(CODE_DEPS_CORE) | {'clacoto'}

    def canon(module: str) -> str:
        if not module:
            return ''
        if module == 'clacoto_path' or module.startswith('clacoto_path.'):
            return module
        if module == 'clacoto_tools' or module.startswith('clacoto_tools.'):
            return module
        folded = fold(module)
        if folded.startswith('clacoto.'):
            return folded
        head = folded.split('.')[0]
        if head in universal_heads:
            return 'clacoto_tools.' + folded
        if head in core_heads:
            return 'clacoto.' + folded
        return ''

    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod = canon(alias.name)
                if mod and alias.asname:
                    aliases[alias.asname] = mod
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            mod = canon(node.module)
            for alias in node.names:
                if alias.name == '*':
                    continue
                full = canon(mod + '.' + alias.name) if mod else ''
                if full in known_modules:
                    aliases[alias.asname or alias.name] = full
    out = []
    seen = set()

    def add(line: int, module: str, names: list, kind: str):
        if not module:
            return
        key = (line, module, tuple(names), kind)
        if key in seen:
            return
        seen.add(key)
        out.append({'line': line, 'module': module, 'names': names, 'kind': kind})

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(node.lineno, canon(alias.name), [alias.name], 'import')
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            add(node.lineno, canon(node.module),
                [alias.name for alias in node.names if alias.name != '*'], 'from')
        elif isinstance(node, ast.Call):
            func = node.func
            named = (func.id if isinstance(func, ast.Name)
                     else func.attr if isinstance(func, ast.Attribute) else '')
            if named in ('import_module', '__import__') and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    add(node.lineno, canon(first.value), [], 'dynamic')
        elif isinstance(node, ast.Attribute):
            chain = _tools_face_chain(node)
            if not chain:
                continue
            module, rest = '', []
            if chain[0] in aliases:
                module, rest = aliases[chain[0]], chain[1:]
            else:
                for index in range(len(chain), 0, -1):
                    cand = canon('.'.join(chain[:index]))
                    if cand and cand in known_modules:
                        module, rest = cand, chain[index:]
                        break
                if not module:
                    # A module attribute chain can start at `clacoto_path` without being an
                    # imported module in known_modules; try its root as well.
                    if chain[0] == 'clacoto_path':
                        module, rest = 'clacoto_path', chain[1:]
            if module and rest:
                add(node.lineno, module, [rest[0]], 'attr')
    return [one for one in out
            if _tools_face_is_universal(one['module'])
            or (one['module'] == 'clacoto'
                and any(name in universal_heads for name in one['names']))]


def _check_tools_face(base: Path, going) -> list[dict]:
    """The frozen tools face: core reaches the universal side only at its public names.

    After the split the face ships in the installed `clacoto-tools` distribution, so the
    declarations are read from the installed `clacoto_tools.api` module (its spec origin),
    never from a file in the base tree. A checkout carrying a local `clacoto_tools.api.py`
    (the combined layout and the packaging test fixtures) is read directly. In the monorepo
    the member carries the face in the tree: `clacoto-tools/clacoto_tools/api.py` is that
    local face, and the fit is decided by the version the member declares for itself.
    A missing face
    or a missing tools distribution is `stop` — it must not hide an unresolved dependency.

    The scan covers production core code and core tests in this repository. A production
    core file importing a universal name/module absent from the face is `stop`; a test file
    is `look`. The face may only grow inside one tools major: when the base branch still
    carries the previous face file, a major drop or a removed name/module without a bump is
    `stop`; the tools repository's own face test holds the same baseline outside this tree.
    """
    rel = _TOOLS_FACE_FILE
    spot = base / rel
    if not spot.is_file() and (base / _TOOLS_FACE_MEMBER_FILE).is_file():
        spot, rel = base / _TOOLS_FACE_MEMBER_FILE, _TOOLS_FACE_MEMBER_FILE
    local_face = spot.is_file()
    face_path = spot
    if local_face:
        face_text = spot.read_text(encoding='utf-8')
    else:
        try:
            import importlib.util
            spec = importlib.util.find_spec('clacoto_tools.api')
        except Exception:  # noqa: BLE001 — a broken path finder is a missing face
            spec = None
        if spec is None or not spec.origin:
            return [{'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                     'where': 'clacoto-tools',
                     'what': 'clacoto_tools.api is not importable — install clacoto-tools>=1.0,<2'}]
        face_path = Path(spec.origin)
        face_text = face_path.read_text(encoding='utf-8')
    now = _tools_face_decl(face_text)
    if now is None:
        return [{'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                 'where': _short(base, face_path),
                 'what': 'the tools-face declarations did not parse'}]
    face_names = set(now['names'])
    face_modules = set(now['modules'])
    out = []
    if not local_face:
        try:
            from clacoto.clacoto.clacoto_versions import clacoto_tools_state
            state = clacoto_tools_state()
        except Exception:  # noqa: BLE001 — the face answered; the version guard degrades alone
            state = None
        if state is not None and not state.get('fits', True):
            out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                        'where': _short(base, face_path),
                        'what': state.get('problem') or 'clacoto-tools is outside the core range'})
    elif spot == base / _TOOLS_FACE_MEMBER_FILE:
        # The member tree IS the distribution here: the version it declares for itself
        # must fit the range the core reads — the same verdict the installed face gets.
        try:
            import tomllib
            member_version = tomllib.loads((base / 'clacoto-tools' / 'pyproject.toml')
                                           .read_text(encoding='utf-8'))['project']['version']
            from clacoto.clacoto.clacoto_versions import clacoto_tools_state, _range_fits
            state = clacoto_tools_state()
            fits = _range_fits(member_version, state['range'])
        except Exception:  # noqa: BLE001 — an unreadable manifest keeps its own verdict alone
            fits = True
        if not fits:
            out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                        'where': _short(base, spot),
                        'what': f'clacoto-tools {member_version} is outside the range the '
                                f'core declares ({state["range"]}) — update the tools or the core'})
    got = subprocess.run(['git', '-C', str(base), 'show', f'{_base_ref(base)}:{rel}'],
                         capture_output=True, text=True, check=False)
    if got.returncode == 0:
        before = _tools_face_decl(got.stdout)
        if before is not None:
            if now['major'] < before['major']:
                out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                            'where': _short(base, face_path),
                            'what': f'CLACOTO_TOOLS_API_MAJOR went down '
                                    f'({before["major"]} -> {now["major"]}) — the major only moves up'})
            elif now['major'] == before['major']:
                for old in sorted(set(before['names']) - face_names):
                    out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                                'where': _short(base, face_path),
                                'what': f'tools face name `{old}` was removed without a '
                                        f'CLACOTO_TOOLS_API_MAJOR bump — the list only grows'})
                for old in sorted(set(before['modules']) - face_modules):
                    out.append({'check': 'tools_face', 'level': DEPLOY_PRECHECK_STOP,
                                'where': _short(base, face_path),
                                'what': f'tools face module `{old}` was removed without a '
                                        f'CLACOTO_TOOLS_API_MAJOR bump — the list only grows'})
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_fold_renamed as fold  # noqa: PLC0415 — the core fold
    except Exception:  # noqa: BLE001 — a broken/absent bootstrap leaves the raw addresses
        fold = lambda name: name
    src = base / 'src' / 'clacoto'
    universal_heads = {one.split('.')[1] for one in face_modules
                       if one.startswith('clacoto_tools.') and len(one.split('.')) > 2}
    universal_heads |= {one.split(':')[0].split('.')[1] for one in face_names
                        if one.startswith('clacoto_tools.') and len(one.split(':')[0].split('.')) > 2}
    if src.is_dir():
        universal_heads |= {child.name for child in src.iterdir()
                            if child.is_dir() and child.name not in (set(CODE_DEPS_CORE) | {'clacoto'})
                            and not child.name.startswith('__')}
    known_modules = set(face_modules)
    known_modules |= {one.split(':')[0] for one in face_names}
    for path, is_test in _tools_face_core_files(base):
        for ref in _tools_face_refs(path, base, fold, universal_heads, known_modules):
            module = ref['module']
            names = ref['names']
            kind = ref['kind']
            problems = []
            old_names = ([name for name in names if name in universal_heads]
                         if module == 'clacoto' else [])
            old_address = (module == 'clacoto_path' or module.startswith('clacoto_path.')
                           or (module.startswith('clacoto.')
                               and not module.startswith('clacoto.clacoto.')
                               and _tools_face_is_universal(module)))
            if old_names:
                problems.append(f'old universal address `clacoto.{old_names[0]}` — import it as '
                                f'`clacoto_tools.{old_names[0]}` (the face is `clacoto_tools.api`)')
            elif old_address:
                problems.append(f'old universal address `{module}` — import it as '
                                f'`clacoto_tools.<pkg>` (the face is `clacoto_tools.api`)')
            elif kind == 'import':
                if module not in face_modules:
                    problems.append(f'import of universal module `{module}` is not in '
                                    f'CLACOTO_TOOLS_API_MODULES')
            elif kind == 'dynamic':
                if module not in face_modules:
                    problems.append(f'dynamic import of universal module `{module}` is not in '
                                    f'CLACOTO_TOOLS_API_MODULES')
            elif kind == 'from':
                if not names:
                    if module not in face_modules:
                        problems.append(f'import of universal module `{module}` is not in '
                                        f'CLACOTO_TOOLS_API_MODULES')
                for name in names:
                    full = f'{module}.{name}'
                    if full in face_modules or f'{module}:{name}' in face_names:
                        continue
                    problems.append(f'universal name `{module}:{name}` is not on the tools face')
            elif kind == 'attr':
                for name in names:
                    if name.startswith('__') and name.endswith('__'):
                        continue                      # dunder module attributes are interpreter data
                    if f'{module}:{name}' not in face_names:
                        problems.append(f'universal attribute `{module}:{name}` is not on the '
                                        f'tools face')
            for what in problems:
                out.append({'check': 'tools_face',
                            'level': (DEPLOY_PRECHECK_LOOK if is_test
                                      else DEPLOY_PRECHECK_STOP),
                            'where': f"{_short(base, path)}:{ref['line']}",
                            'what': what})
    return out


def _check_api(base: Path, going) -> list[dict]:
    """The frozen public names and the API level move together (`docs/rule/ecosystem_versioning.md` §1).

    ⚠ Like `env`, applicability depends on the **repository**: the check runs where
    `src/clacoto/clacoto/clacoto_api.py` lives and is skipped with a note elsewhere. The
    declarations are compared against the base branch (`git show`): a change that edits
    `CLACOTO_API_NAMES` without bumping `CLACOTO_API_LEVEL` is `stop` — an extension's
    compatibility contract must not move silently; a level that went DOWN is `stop` too.
    A bump without a names change is legal (a behaviour seam changed). A new file or an
    absent base ref is not compared — there is nothing to move together yet.
    """
    rel = 'src/clacoto/clacoto/clacoto_api.py'
    spot = base / rel
    if not spot.is_file():
        return [_note('api', f'no {rel} — skipped')]
    now = _api_decl(spot.read_text(encoding='utf-8'))
    got = subprocess.run(['git', '-C', str(base), 'show', f'{_base_ref(base)}:{rel}'],
                         capture_output=True, text=True, check=False)
    if got.returncode != 0:
        return [_note('api', f'no {_base_ref(base)} copy of {rel} — not compared')]
    before = _api_decl(got.stdout)
    if now is None or before is None:
        return [_note('api', 'the level/names declarations did not parse — not compared')]
    out = []
    if now['names'] != before['names'] and now['level'] == before['level']:
        out.append({'check': 'api', 'level': DEPLOY_PRECHECK_STOP, 'where': rel,
                    'what': 'CLACOTO_API_NAMES changed without a CLACOTO_API_LEVEL bump — '
                            'the frozen surface and the level move together'})
    if now['level'] < before['level']:
        out.append({'check': 'api', 'level': DEPLOY_PRECHECK_STOP, 'where': rel,
                    'what': f'CLACOTO_API_LEVEL went down ({before["level"]} -> {now["level"]}) '
                            f'— the level only moves up'})
    return out


def _api_decl(text: str):
    """The API declarations of `clacoto_api.py` as `{'level', 'names'}`; None when unreadable.

    Parsed with `ast`, never imported: the check reads the file as data, so a broken module
    is a note, not a crash of the whole set.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    level, names = None, None
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        key = node.targets[0].id
        if key == 'CLACOTO_API_LEVEL' and isinstance(node.value, ast.Constant):
            level = node.value.value
        elif key == 'CLACOTO_API_NAMES' and isinstance(node.value, (ast.Tuple, ast.List)):
            names = tuple(one.value for one in node.value.elts if isinstance(one, ast.Constant))
    if level is None or names is None:
        return None
    return {'level': level, 'names': names}


def _check_deploy_lint(base: Path, going) -> list[dict]:
    """Repository rules of `deploy_lint` in the `land` stage: the ones a landing can hold.

    Release-only rules (`release_tree_clean`, tags, core pins across repositories and the
    unreleased changelog entry) are left to `deploy_ship`, so a local commit or an unlanded
    dependency never blocks a land. The machine rules are wired into `deploy_ship` instead.
    """
    res = deploy_lint(str(base), stage='land')
    if res.get('error'):
        return [{'check': 'deploy_lint', 'level': DEPLOY_PRECHECK_STOP,
                 'where': '', 'what': res['error']}]
    found = []
    for row in res.get('rules') or []:
        if row.get('status') != 'stop':
            continue
        for finding in row.get('findings') or []:
            where = str(finding.get('file') or '')
            what = f"{row['rule']}: {finding.get('fact', '')}"
            fix = str(finding.get('fix') or '')
            if fix:
                what += f' — {fix}'
            found.append({'check': 'deploy_lint', 'level': DEPLOY_PRECHECK_STOP,
                          'where': where, 'what': what})
    return found


def _check_lock(base: Path, going) -> list[dict]:
    """Pinned dependencies: a dep declaration that moved without the lock, or a lock without the export.

    ⚠ Like `plugin`, applicability depends on the **repository**, not the change: the check runs
    where dependency declarations live (pyproject.toml / setup.py / requirements*.txt) and is
    skipped with a note elsewhere. The drift gate (`deploy_.deploy_lock`) compares the dep-bearing
    content against the base ref itself, so the code-only `going` selection is not used.
    """
    return deploy_lock_drift(base, base_ref=_base_ref(base))


def _check_layers(base: Path, going) -> list[dict]:
    """The core/tools boundary: references from tools into the core, the layer-rule gate.

    ⚠ The graph is walked over the whole tree, but the rows are the departing files'
    — as in `lint`: the deploy answers for what leaves. A **production** file reaching
    the core is always `stop`: the universal side is kept free of core reaches, so any
    new one blocks. A **test** file stays `look`: test debt does not block the move.
    """
    if not ((base / PROJECT_LEGACY_TOOLS_DIR / 'clacoto').is_dir()
            or (base / CLACOTO_TOOLS_DIR).is_dir()
            or project_code_packages(base)):
        return [_note('layers', 'no code directory to walk — skipped')]

    return [{'check': 'layers',
             'level': (DEPLOY_PRECHECK_LOOK if code_deps_is_test(one['file'])
                       else DEPLOY_PRECHECK_STOP),
             'where': f"{_short(base, one['file'])}:{one['line']}",
             'what': f"{one['from']} -> core `{one['to']}`: {one['what']}"}
            for one in code_deps_layers(base, base=_base_ref(base))
            if _going(base, one['file'], going)]


def _check_eco(base: Path, going) -> list[dict]:
    """The reverse-leak name guard (rule 6): the base names no graduated extension.

    ⚠ As in `layers`, the rows are the departing files' — the deploy answers for what
    leaves. A known site (`code_eco_allow.txt`) is `look`; an extension name on a new or
    changed line that no entry covers is `stop`. The watched names come from the allow-list
    manifest, never from this check (`docs/rule/ecosystem.md` §1.1).
    """
    if not ((base / PROJECT_LEGACY_TOOLS_DIR / 'clacoto').is_dir()
            or (base / CLACOTO_TOOLS_DIR).is_dir()
            or project_code_packages(base)):
        return [_note('eco', 'no code directory to walk — skipped')]

    return [{'check': 'eco', 'level': one['level'],
             'where': f"{_short(base, one['file'])}:{one['line']}",
             'what': f"extension name `{one['name']}`: {one['what']}"}
            for one in code_eco_reverse(base, base=_base_ref(base))
            if _going(base, one['file'], going)]


def _check_channels(base: Path, going) -> list[dict]:
    """The rule-9 channel guard: literals of another owner's paths, ports and env names.

    ⚠ As in `layers` and `eco`, the rows are the departing files' in a normal run; `--whole`
    is the debt survey. A hard-coded path/port of another layer, or an env read no registry
    declares, is `stop` when its line is new or changed, `look` when existing (`docs/rule/ecosystem.md`
    §1.1 rule 9, §3.6). The declarations the guard judges come from `config_channel`: the base
    ledger, this repo's declaration file, installed distributions, and the machine's plugin
    registry — no extension name is known to the check itself.
    """
    if not _code_dir_names(base, 'src', 'hooks', 'scripts', 'bin'):
        return [_note('channels', 'no code directory to walk — skipped')]

    return [{'check': 'channels', 'level': one['level'],
             'where': f"{_short(base, one['file'])}:{one['line']}",
             'what': f"{one['kind']} `{one['name']}`: {one['what']}"}
            for one in code_channel_findings(base, base=_base_ref(base))
            if _going(base, one['file'], going)]


def _check_surface(base: Path, going) -> list[dict]:
    """The frozen-surface line: an extension importing the base off its public face.

    ⚡ The base repo itself is the surface — the `api` check there holds the frozen names and
    the level together, and core reading core is not a contract breach; this line runs where a
    repo CONSUMES the face (`docs/reference/api_names.md`, guard iii). As in `layers`, `eco` and
    `channels`, a normal run shows the departing files only; `--whole` is the debt survey. A
    private name, a phantom module, or a core name absent from `CLACOTO_API_NAMES` is `stop`
    in a production file — shipped code crosses the base only on its face, committed debt
    included — and in a test file by the diff: `stop` on a new or changed line, `look` on an
    already-committed one.

    Search: surface check wiring, frozen surface gate line.
    """
    if (base / 'src' / 'clacoto' / 'clacoto' / 'clacoto_api.py').is_file():
        return [_note('surface', 'the base repo is the surface itself — skipped')]
    if not _code_dir_names(base, 'src', 'hooks', 'scripts', 'bin'):
        return [_note('surface', 'no code directory to walk — skipped')]

    return [{'check': 'surface', 'level': one['level'],
             'where': f"{_short(base, one['file'])}:{one['line']}",
             'what': one['what']}
            for one in code_surface_findings(base, base=_base_ref(base))
            if _going(base, one['file'], going)]


def _check_js(base: Path, going) -> list[dict]:
    """Every page module must parse: a typo is a dead page.

    ⚠⚠ This is where `node` is a system dependency. Without it the report says
    "not checked": that is not the same as "checked and intact".
    """
    files = [one for one in file_walk(base / 'data', ('.js',))
             if '/public/js/' in str(one).replace('\\', '/')
             and _going(base, one, going)]
    if not files:
        return [_note('js', 'no departing page modules — skipped')]

    out = []
    for one in files:
        try:
            got = js_check(one)
        except FileNotFoundError:
            return [_note('js', 'no node — NOT CHECKED')]

        if not got['intact']:
            out.append({'check': 'js', 'level': DEPLOY_PRECHECK_STOP,
                        'where': got['where'] or _short(base, one),
                        'what': got['what']})

    return out


def _check_migrations(base: Path, going) -> list[dict]:
    """The migrations directory through yoyo's eyes: order, markers, dangerous spots.

    ⚠⚠ The **whole** directory is parsed, and findings are selected for departing
    files: "`ALTER` before `CREATE`" and "marker taken" are properties of the set,
    and from a single file they are invisible altogether.
    """
    where = base / DEPLOY_PRECHECK_MIGRATIONS
    if not where.is_dir():
        return [_note('migrations', f'{DEPLOY_PRECHECK_MIGRATIONS}/ missing — skipped')]

    out = []
    for one in mysql_migration_check_check(where):
        if one['kind'] in DEPLOY_PRECHECK_MIGRATION_MUTE:
            continue
        if not _going(base, where / one['file'], going):
            continue

        level = (DEPLOY_PRECHECK_STOP
                 if one['kind'] in DEPLOY_PRECHECK_MIGRATION_STOP
                 else DEPLOY_PRECHECK_LOOK)
        out.append({'check': 'migrations', 'level': level, 'where': one['file'],
                    'what': f"{one['kind']}: {one['detail']}"})

    return out


def _check_collate(base: Path, going) -> list[dict]:
    """Migration spots that fail when prod and local use different collations.

    ⚠ `look`, not `stop`: it searches by pattern, and for databases with a single
    collation a finding means nothing. But it earned its keep on a prod copy — twice.
    """
    where = base / DEPLOY_PRECHECK_MIGRATIONS
    if not where.is_dir():
        return [_note('collate', f'{DEPLOY_PRECHECK_MIGRATIONS}/ missing — skipped')]

    out = []
    for one in sorted(where.glob('*.sql')):
        if not _going(base, one, going):
            continue

        text = one.read_text(encoding='utf-8', errors='replace')
        for line, chunk, why in mysql_collate_risks(text):
            out.append({'check': 'collate', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': f'{one.name}:{line}', 'what': f'{chunk} — {why}'})

    return out


def _check_pages(base: Path, going) -> list[dict]:
    """Three places of a page: router endpoint, template file, navigation entry.

    ⚠ `look`: a page outside navigation can be deliberate (a service one, reached by
    link). But a template that does not exist is never deliberate — still it is a
    `look` here: the router sometimes assembles the template literal in pieces, and
    the parse sees a fragment.
    """
    routers = next((base / one / 'uvicorn' / 'routers' for one in DEPLOY_PRECHECK_SRCS
                    if (base / one / 'uvicorn' / 'routers').exists()),
                   base / DEPLOY_PRECHECK_SRCS[0] / 'uvicorn' / 'routers')
    templates = base / 'data' / 'uvicorn' / 'template'
    nav = templates / 'base.html'

    if not (routers.exists() and templates.is_dir() and nav.is_file()):
        return [_note('pages', 'no routers or templates by convention — skipped')]

    # ⚠ The departing selection here is different: `page_wire_check` returns pages,
    # not files, and does not say which router declared one. So the check either runs
    # entirely (routers or the header touched) or not at all.
    if going is not None and not any(
            one.startswith(tuple(f'{one}/uvicorn/routers' for one in DEPLOY_PRECHECK_SRCS)
                           + ('data/uvicorn/template',))
            for one in going):
        return [_note('pages', 'routers and templates untouched — skipped')]

    out = []
    for one in page_wire_check(routers, templates, nav):
        holes = [name for name, ok in (('no template', one['file']),
                                       ('not in navigation', one['nav'])) if not ok]
        if holes:
            out.append({'check': 'pages', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': one['url'],
                        'what': f"{one['template']}: {', and '.join(holes)}"})

    return out


def _check_dead(base: Path, going) -> list[dict]:
    """Names nobody reads — but only those that belong to this change.

    ⚠⚠ The selection here is **doubly scoped**, and the second half matters more:

        defined in a departing file  →  the change introduced dead code
        mentioned in removed lines   →  the change removed the last caller

    Without the second half the check would be almost useless: removing the last
    call in file `A` makes a function in file `B` — untouched by the change — dead,
    and that is exactly the most common way dead code appears.

    ⚠ `look`, not `stop`: `code_dead` returns candidates (a name may arrive from the
    database or from a neighbour's workflow), and a deploy must not be held by a guess.

    ⚠ Across the whole project we never show them: on a live tree that is 159 findings
    of accumulated debt. A one-off sweep — `python -m code_.code_dead .clacoto`.
    """
    srcs = [base / one for one in _code_dir_names(base, *DEPLOY_PRECHECK_SRCS)]
    if not srcs:
        return [_note('dead', f'{DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    files = going if going is not None else _changed(base)
    dropped = _dropped(base)

    if not files and not dropped:
        return [_note('dead', 'no departing changes visible — skipped')]

    out = []
    for src in srcs:
        for one in code_dead(str(src)):
            if one['verdict'] != CODE_DEAD_GONE:
                continue

            if _short(base, one['file']) in files:
                why = 'introduced by this change'
            elif one['name'] in dropped:
                why = 'the change removed the last caller'
            else:
                continue

            out.append({'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': f"{_short(base, one['file'])}:{one['line']}",
                        'what': f"{one['kind']} {one['name']} — {why}"})

    return out


def _check_instead(base: Path, going) -> list[dict]:
    """Your own code on top of what exists: what the departing code already has in the shared layer.

    ⚠ `look` by design: `tool_instead` returns candidates, and whether they fit — a
    human decides. A deploy must not be held by a guess.

    ⚠⚠ This check looks only at the departing changes **always**, even with `whole`:
    across the whole project it would answer with pages of candidates for code written
    years ago and long working.
    """
    files = going if going is not None else _changed(base)
    if not files:
        return [_note('instead', 'no departing files visible — skipped')]

    out = []
    for one in files:
        path = base / one
        if not path.is_file():
            continue

        for got in tool_instead(path.read_text(encoding='utf-8', errors='replace')):
            best = got['tools'][0]
            out.append({'check': 'instead', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': one,
                        'what': f"{got['mark']} → {best['where']}:{best['name']}"})

    return out


def _changed(base: Path, suffixes=('.py', '.sh', '.sql', '.js')) -> list[str]:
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

    for args in ((['diff', '--name-only', f'{_base_ref(base)}...HEAD'],),
                 (['diff', '--name-only', 'HEAD'],),
                 (['diff', '--name-only', '--cached'],)):
        got = subprocess.run(['git', '-C', str(base), *args[0]],
                             capture_output=True, text=True, check=False)
        if got.returncode == 0:
            out += [one for one in got.stdout.split('\n') if one.strip()]

    return sorted({one for one in out if not suffixes or one.endswith(tuple(suffixes))})


def _going(base: Path, path, going) -> bool:
    """Is this file departing. An empty `going` list — nothing departs.

    ⚠ `None` and `[]` are different here: `None` means "look at the whole project"
    (the `whole` flag), an empty list means "the deploy changes no code". Collapse
    them into one `if not going` and `--whole` would stop working, showing nothing.
    """
    if going is None:
        return True

    return _short(base, path) in going


def _dropped(base: Path) -> set:
    """Words met in the **removed** lines of this change.

    Needed to catch the most common way dead code appears: removing the last call of
    a function that lives in another file untouched by the change.

    ⚠ Words are taken, not parsed calls: a removed line can be half an expression,
    and parsing it as code would not do — it need not be valid.

    ⚠ Words of added lines are subtracted: a line that merely moved within the file
    does not count as removed, otherwise every function move would yield a finding.
    """
    out, back = set(), set()

    for args in (['diff', '-U0', f'{_base_ref(base)}...HEAD'],
                 ['diff', '-U0', 'HEAD'], ['diff', '-U0', '--cached']):
        got = subprocess.run(['git', '-C', str(base), *args],
                             capture_output=True, text=True, check=False)
        if got.returncode != 0:
            continue

        for line in got.stdout.split('\n'):
            if line.startswith('-') and not line.startswith('---'):
                out |= set(_WORD.findall(line))
            elif line.startswith('+') and not line.startswith('+++'):
                back |= set(_WORD.findall(line))

    return out - back


def _check_keys(base: Path, going) -> list[dict]:
    """Keys that vanished from dict registries: on prod the value silently reverts to the default.

    The projects' rule: a setting key is not renamed — a value set by a human lives
    in the database under the **old** name, and with a rename it is silently lost
    for the eye: the registry is intact, and the panel shows the default.

    ⚠ `look`, not `stop`: the shared layer does not know which dicts here are data
    (settings JSON, contracts) and which are temporary structures. A human checks it
    themselves; a paired "X disappeared — Y appeared" in the same dict is almost
    always a rename.
    """
    files = [one for one in (going if going is not None else _changed(base))
             if one.endswith('.py')]
    if not files:
        return [_note('keys', 'no departing python files — skipped')]

    out = []
    for one in files:
        try:
            now = _dicts((base / one).read_text(encoding='utf-8', errors='replace'))
        except (OSError, SyntaxError):
            continue

        for name, (line, was) in _dicts(_show(base, one)).items():
            became = now.get(name, (0, []))[1]
            gone = [k for k in was if k not in became]
            if not gone:
                continue
            arrived = [k for k in became if k not in was]
            hint = f', nearby appeared {", ".join(arrived[:2])} — renamed?' \
                if arrived else ''
            out.append({'check': 'keys', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': f'{one}:{line}',
                        'what': f'`{name}`: keys {", ".join(gone[:3])} disappeared{hint}'})

    return out


def _check_private(base: Path, going) -> list[dict]:
    """Traces of the private machine: public repositories only; private repos skip the words.

    ## ⚠⚠ The word list is NOT in the repo — that is the whole point

    A file naming the owner's brands and machines cannot live where the secret is
    hidden from the world: it sits in `~/.config/clacoto/private-words.txt`
    (`CLACOTO_PRIVATE_WORDS_FILE`). The list is per machine, not per repository,
    so it applies only to public repositories: a private repository exists to hold
    those names and is held by no word. Public is decided by `_commits_public`
    (gh visibility on a github.com remote, else the file-presence marker), asked
    once per run. On a private repository the words are skipped with one note, and
    the **shape** detectors still run: a routable IPv4 and an e-mail at a real
    domain need no config to recognize. No words file on a public repository —
    the words part is skipped with its own note, and the shapes run anyway.

    ⚠ The denylist is judged over **every tracked file**, not only the departing
    lines: a name usually arrived earlier and sits in an untouched file. A folder
    git does not track (or no git) falls back to the selected files. The shape
    detectors keep the departing selection — `--whole` for a full shape sweep.
    """
    words = code_private_words()
    allow = code_private_allow()
    visibility = _commits_visibility(base, words)
    if visibility == 'unknown':
        return [_visibility_unknown_row('private')]
    public = visibility == 'public'
    out = []
    if not public:
        out.append(_note('private', 'skipped: private repository — denylist words do not apply'))
    elif not words['present']:
        out.append(_note('private', 'skipped: no private words file'))
    words_on = public and words['present']
    tracked = code_private_tracked_files(base) if words_on else []
    # ⚠ The full sweep skips the build junk: an `.egg-info/` row is a generated
    # filename list, a word hit there is a name, not a leak.
    files = ([p for p in file_walk(base, prune=lambda d: str(d).endswith('.egg-info'))]
             if going is None else [base / one for one in going if (base / one).is_file()])

    if tracked:
        for rel in tracked:
            one = base / rel
            if not one.is_file():
                continue
            for hit in code_private_word_file(one, words=words):
                # ⚠ The layer's own tests teach the detectors with fixture addresses;
                # the allowlist file next to the module records exactly those lines.
                if code_private_allowed(rel, hit['line'], allow):
                    continue
                out.append({'check': 'private', 'level': hit['level'],
                            'where': f"{rel}:{hit['line']}",
                            'what': hit['what']})
        selected = [(one, code_private_file(one, words=None)) for one in files]
    else:
        selected = [(one, code_private_file(one, words=words if words_on else None))
                    for one in files]

    for one, hits in selected:
        rel = _short(base, one)
        for hit in hits:
            if code_private_allowed(rel, hit['line'], allow):
                continue
            out.append({'check': 'private', 'level': hit['level'],
                        'where': f"{rel}:{hit['line']}",
                        'what': hit['what']})

    if words_on:
        for bad in words['bad']:
            out.append({'check': 'private', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': words['path'], 'what': f'`{bad}` — line is not a valid regex'})

    return out


def _check_test_removed(base: Path, going) -> list[dict]:
    """A test that disappeared from the head without a commit message naming it.

    ⚠ The check is universal and always looks at the diff against the selected base: a
    removed test is not a house rule of the layer, it is a sign that work landed earlier was
    silently taken back. The commit messages of the range are read from git, so the landing
    runs the same check from its clean detached worktree.
    """
    return deploy_test_removed_findings(base, base=_base_ref(base))


def _check_commits(base: Path, going) -> list[dict]:
    """The commits ahead of the upstream: author addresses, message shape, required trailer.

    ## ⚠⚠ The selection is commits, not files

    `origin/<branch>..HEAD` is exactly what deploys; `going` and `whole` do not
    change it — a commit is judged whole, not by the files it touched. No upstream
    (a fresh branch nobody pushed, a detached HEAD) — a note, not a finding: there
    is nothing to judge against.

    ⚠⚠ Public is decided **once per run** (`_commits_public`), not per commit: the
    only network this check may touch is one optional `gh repo view` call.

    Levels: a non-noreply address on a public repo and a denylisted address on any
    repo are `stop` (a rule, not a guess); the message shape is `look`; a configured
    required trailer (`CLACOTO_COMMIT_TRAILER`) missing is `stop` — it was required.
    """
    branch = git_ref_branch(base)
    if not branch:
        return [_note('commits', 'no branch (detached HEAD) — skipped')]

    upstream = f'origin/{branch}'
    if not git_ref_exists(base, upstream):
        return [_note('commits', f'no upstream {upstream} — skipped')]

    try:
        commits = git_commit_ahead(base, upstream)
    except RuntimeError:
        return [_note('commits', f'{upstream}..HEAD unreadable — skipped')]
    if not commits:
        return []

    words = code_private_words()
    visibility = _commits_visibility(base, words)
    if visibility == 'unknown':
        return [_visibility_unknown_row('commits')]
    public = visibility == 'public'
    trailer = os.environ.get(DEPLOY_PRECHECK_TRAILER_ENV, '').strip()

    out = []
    for one in commits:
        sha, author, committer, message = (one['sha'], one['author_email'],
                                           one['committer_email'], one['message'])
        ref = sha[:8]
        for role, address in (('author', author), ('committer', committer)):
            if public and not address.lower().endswith(DEPLOY_PRECHECK_NOREPLY):
                out.append(_commit_row(ref, DEPLOY_PRECHECK_STOP,
                                       f'{role} e-mail `{address}` — not a GitHub noreply '
                                       'address on a public repository'))
            for hit in code_private_word_hits(address, words):
                out.append(_commit_row(ref, DEPLOY_PRECHECK_STOP,
                                       f"{role} e-mail `{address}` — {hit['what']}"))
        out += _commit_shape(ref, message)
        if trailer and not any(line.startswith(trailer) for line in message.splitlines()):
            out.append(_commit_row(ref, DEPLOY_PRECHECK_STOP,
                                   f'required trailer `{trailer}` missing'))

    return out


def _commit_row(ref: str, level: str, what: str) -> dict:
    """One commits finding: `where` is the short sha — a commit has no file path."""
    return {'check': 'commits', 'level': level, 'where': ref, 'what': what}


def _commit_shape(ref: str, message: str) -> list[dict]:
    """Message shape — `look`: an English subject, 72 chars, a blank line before the body."""
    out = []
    for one in git_commit_shape(message, subject_max=DEPLOY_PRECHECK_SUBJECT_MAX,
                                non_latin=CODE_CYRILLIC_RE):
        if one['kind'] == 'subject-non-latin':
            what = 'subject is not English (Cyrillic)'
        elif one['kind'] == 'subject-long':
            what = f'subject is {one["length"]} chars — over {one["max"]}'
        else:
            what = 'no blank line between subject and body'
        out.append(_commit_row(ref, DEPLOY_PRECHECK_LOOK, what))
    return out




def _commits_visibility(base: Path, words) -> str:
    """`public`, `private` or `unknown` for one repository: gh first, the marker as fallback.

    A github.com remote with `gh` installed asks GitHub; no answer after one retry is
    `unknown` — never a silent guess that a private repository is public. Without a
    github.com remote (or without gh) the denylist file's presence is the marker: its
    presence means public, its absence means private.
    """
    url = _git(base, 'remote', 'get-url', 'origin') or ''
    if 'github.com' in url and shutil.which('gh'):
        visibility = _visibility_answer(base)
        if visibility is None:
            return 'unknown'
        return 'public' if visibility == 'PUBLIC' else 'private'
    return 'public' if words['present'] else 'private'


def _commits_public(base: Path, words) -> bool:
    """Whether the repository is public; `unknown` is not public (the caller reports it)."""
    return _commits_visibility(base, words) == 'public'


def _visibility_answer(base: Path):
    """The gh visibility answer for one repository, with two retries, cached per run.

    Search: gh visibility once per run, share visibility between private and commits.

    An unanswered call is retried twice (a dropped network or a stuck gh); still no
    answer is None and the caller reports the unknown visibility instead of guessing.
    ⚠ The cache is cleared at the start and end of every `deploy_precheck` run, and
    keyed by the base path plus the current `_gh_visibility` object so a test's
    monkeypatched answer is never reused for another repository or fixture.
    """
    key = (str(base), _gh_visibility)
    if key not in _VISIBILITY_CACHE:
        answer = None
        for _attempt in range(3):  # the first ask plus two retries
            answer = _gh_visibility(base)
            if answer is not None:
                break
        _VISIBILITY_CACHE[key] = answer
    return _VISIBILITY_CACHE[key]


def _gh_visibility(base: Path):
    """The `gh repo view --json visibility` answer, or None when gh cannot answer."""
    try:
        got = subprocess.run(['gh', 'repo', 'view', '--json', 'visibility'],
                             cwd=str(base), capture_output=True, text=True,
                             check=False, timeout=30)
        if got.returncode != 0:
            return None
        return json.loads(got.stdout).get('visibility')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _git(base: Path, *args):
    """One local git call: stdout on success, None on failure — no network, no exception."""
    got = subprocess.run(['git', '-C', str(base), *args],
                         capture_output=True, text=True, check=False)
    return got.stdout if got.returncode == 0 else None


def _dicts(text: str) -> dict:
    """Top-level dict registries of a file: {name: (line, string keys)}.

    ⚠ Module level only and constant string keys only: settings registries are
    written exactly like that, and inventing a key from `f"..."` would multiply
    findings at the price of truth.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}

    out = {}
    for node in tree.body:
        # `Assign` gives `targets` — a list, `AnnAssign` — a single `target`:
        # the registry name is first in both cases.
        value = getattr(node, 'value', None)
        targets = getattr(node, 'targets', None) or [getattr(node, 'target', None)]
        target = targets[0] if isinstance(targets, list) and targets else None
        if not isinstance(value, ast.Dict) or not isinstance(target, ast.Name):
            continue
        keys = [k.value for k in value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        if keys:
            out[target.id] = (node.lineno, keys)
    return out


def _show(base: Path, rel: str) -> str:
    """The file on the other side of the diff — same path; absent in the base — empty text.

    Empty is legal: a new file could not lose a key, there is nowhere for it to come from.
    """
    got = subprocess.run(['git', '-C', str(base), 'show',
                          f'{_base_ref(base)}:{rel}'],
                         capture_output=True, text=True, check=False)
    return got.stdout if got.returncode == 0 else ''


def _code_dir_names(base: Path, *floors: str) -> list[str]:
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


def _note(check: str, what: str) -> dict:
    """A message about the check itself, not a finding: `level` is empty on purpose."""
    return {'check': check, 'level': '', 'where': '', 'what': what}


def _short(base: Path, path) -> str:
    """Path from the project root — absolute paths only get in the way in a report."""
    try:
        return str(Path(path).resolve().relative_to(base))
    except ValueError:
        return str(path)


def _check_smoke(base: Path, going) -> list[dict]:
    """The live entry points of the layer: `bin/cct`, the session table, the hooks, the imports.

    ⚠ The only check whose applicability depends on the **repository**, not the change: the
    smoke runs when the pushed repo is the clacoto layer itself (structural signs inside it),
    and is skipped with a note elsewhere — the selection of departing files does not touch it.
    """
    return deploy_smoke(base)


def _check_conflict(base: Path, going) -> list[dict]:
    """A merge left half-done: markers in the files, unmerged paths in the index.

    ⚠⚠ One of the checks that stay on **every** repository — see `DEPLOY_PRECHECK_CONVENTIONS`
    for the half skipped outside the ecosystem. A conflict marker is not a style rule of the
    layer: it is a template that renders `<<<<<<<` and a module that does not import, and the
    file leaves with the deploy either way.

    ⚠ The file list is the departing set **without** the code filter: a marker in a `.html` or a
    `.md` deploys just as broken as one in a `.py`, and `going` — built for the code checks —
    does not carry it. `--whole` hands None: every path the index tracks.
    """
    return deploy_conflict_findings(base,
                                    files=None if going is None
                                    else _changed(base, suffixes=()))


def _check_plugin(base: Path, going) -> list[dict]:
    """Plugin manifests: parse and agree by name, hook entries point at real files, skills have frontmatter.

    ⚠ Like `smoke`, applicability depends on the **repository**, not the change: the check runs on
    any repo with a `.claude-plugin/plugin.json` — the layer itself included — and elsewhere is
    skipped with a note. The version-bump half asks git for the changed files and the upstream
    version itself; `going` (code files only) would miss `.json` and `.md` changes under the plugin dirs.
    """
    return deploy_plugin_manifest_check(base)


def _check_hooks(base: Path, going) -> list[dict]:
    """The hook wiring, run: every registered hook called once on a made-up event, the registry against the files.

    ⚠ Like `smoke`, applicability depends on the **repository**, not the change: any checkout with
    `hooks/hooks.json` — the layer, a Claude Code plugin of a project — is checked, elsewhere the
    line says so in one note.
    """
    return deploy_hooks(base)


def _check_memory(base: Path, going) -> list[dict]:
    """Suite memory headroom: the last full run's peak against the configured memory cap —
    a `look` past 85 %, never a stop.

    ⚠ Like `smoke`, a fact of the machine and the settings rather than the change: the number
    is the `tests.memory` journal event the isolation plugin writes (worker peaks summed); the
    cap is a `MemoryMax` named by the profile's test command when it has one, otherwise the
    `tests.memory_limit_mb` setting (env > setting > repo pyproject > default). No cap and no
    full-suite record yet — an honest note, not a verdict.
    """
    from clacoto_tools.tests_.tests_budget import tests_budget_memory_mib

    check = 'memory'
    main = config_root_main_root(Path(base).resolve())
    profile = deploy_integrate_profile(main)
    command = str(profile.get('test') or DEPLOY_INTEGRATE_LAYER_DEFAULTS.get('test', ''))
    limit_mib = _memory_limit_mib(command) or float(tests_budget_memory_mib(cwd=str(base)))
    if not limit_mib:
        return [_note(check, 'the test command names no MemoryMax — no headroom to measure')]
    events = [one for one in clacoto_journal_events('tests.memory')
              if str((one.get('payload') or {}).get('repo') or '') == main.name
              or str(one.get('project') or '') == main.name
              or str(one.get('cwd') or '') == str(main)]
    payload = None
    for event in reversed(events):                         # the load answers oldest first
        one = event.get('payload') or {}
        if str(one.get('suite') or 'full') != 'partial':  # the era without the key ran the full suite
            payload = one
            break
    if payload is None:
        return [_note(check, f'no full-suite memory record in the journal yet — cap {limit_mib:.0f} '
                             f'MiB, nothing measured to compare against')]
    workers = payload.get('workers') or {}
    peak = float(payload.get('total_mib')
                 or (sum(float(one) for one in workers.values()) if workers else 0)
                 or payload.get('peak') or 0)
    if peak <= 0:
        return [_note(check, 'the last memory record carries no peak — nothing to compare against')]
    notes = [] if payload.get('total_mib') else \
        [_note(check, 'a record of the older era: the total was summed here from its per-worker peaks')]
    share = peak / limit_mib
    if share <= DEPLOY_PRECHECK_MEMORY_RATIO:
        return notes
    return notes + [{'check': check, 'level': DEPLOY_PRECHECK_LOOK, 'where': '',
                     'what': f'the last full suite peak {peak:.0f} MiB took {share:.0%} of the '
                             f'{limit_mib:.0f} MiB cap — move a heavy bench out of the default run '
                             f'or raise the cap before the next run meets the wall'}]


def _memory_limit_mib(command: str) -> float:
    """The `MemoryMax=` of the test command in MiB; systemd spells it bare (bytes) or with a
    K/M/G suffix; no such setting in the line — 0.
    """
    found = re.search(r'MemoryMax=(\d+)([KMG]?)', command)
    if not found:
        return 0.0
    return int(found.group(1)) * {'': 1 / 1048576, 'K': 1 / 1024, 'M': 1.0, 'G': 1024.0}[found.group(2)]


# ⚠ Below the dictionary — because it references the functions: building it above
# would mean keeping names as strings and losing the typo check at startup.
_CHECKS = {'cyrillic': _check_cyrillic, 'lint': _check_lint, 'docs_lint': _check_docs_lint,
           'lekalo14': _check_lekalo14, 'deploy_lint': _check_deploy_lint,
           'debt': _check_debt,
           'env': _check_env,
           'alias': _check_alias, 'docs': _check_docs, 'isolation': _check_isolation,
           'api': _check_api,
           'lock': _check_lock,
           'layers': _check_layers, 'eco': _check_eco, 'channels': _check_channels,
           'surface': _check_surface, 'tools_face': _check_tools_face,
           'js': _check_js,
           'migrations': _check_migrations, 'collate': _check_collate,
           'pages': _check_pages, 'dead': _check_dead, 'instead': _check_instead,
           'keys': _check_keys, 'smoke': _check_smoke, 'conflict': _check_conflict,
           'private': _check_private,
           'commits': _check_commits, 'test_removed': _check_test_removed,
           'plugin': _check_plugin,
           'hooks': _check_hooks, 'memory': _check_memory}


if __name__ == '__main__':
    sys.exit(deploy_precheck_main())
