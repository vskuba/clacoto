"""
The project's tool dispatcher: `cct` over its own `.clacoto/tools/<ns>_/`
and the shared Clacoto layer.

A project that attached clacoto as a submodule gets the second half of the tools —
its own modules in `.clacoto/tools/`. Running them with bare `python -m` means
recalling `PYTHONPATH` every time, and a search without its own roots sees only the
layer. Here is the mechanics of a single entry point: `cct` comes from the plugin on
PATH (outside the plugin — a `~/.local/bin/cct` symlink), and this module is called
with the `--root` of the project that was found. The project itself no longer has an
entry point — the file `.clacoto/bin/cct` survives only as a marker of a
non-migrated layout, and `migrate` removes it. In projects that have not moved their
layout, tools still sit in inherited directories (`.clacoto/`, `project_ai/`,
`src/`): roots and run lines include them secondly (`setup` prints the reminder
about the move).

* `list` — every `.clacoto/tools` tool with its first docstring line and the exact
  run line;
* `find "<what you need>"` — search by words: the class from
  `.clacoto/tools/clacoto_/clacoto_find.py` when the project has one, otherwise the
  default one — over the `.clacoto/tools` roots (plus the inherited ones) plus the
  shared layer;
* `usage` — a summary of the `tool_usage` journal for this project (what is run,
  what is not found) with a "Missing tools — candidates" table: weak searches counted,
  clustered and ranked (`--weak` — all clusters), plus a short "Tool decisions" top list
  (`tool_usage_decisions`): `--decisions` — the full unified report (create/improve/fix/remove),
  `--json` — its versioned contract, `--decide ID ACTION` — settle one, `--pending` — a one-line
  hook summary, `--all-projects` / `--roots` — across projects;
* running a tool — by a short name (`<file>` → `.clacoto/tools/*/<file>.py`, then
  `<file>_.py`, a hyphen equals an underscore) or by the full `ns_.module` (the full
  form works for Clacoto too); for an unknown name the `clacoto_resolve` hook from
  `.clacoto/tools/clacoto_/clacoto_resolve.py` is asked first (renamed tools), and
  only then — `did you mean` over close names instead of a python traceback;
* `init` — scaffold the layout from scratch (templates in `src/clacoto/project/template/`):
  `tools/clacoto_/` with the search class, one example tool with a test,
  `.env.example`, the `CLAUDE.md` section, `conftest.py` for `pytest`. It creates no
  entry point — the plugin provides it. Idempotent: existing files are not
  overwritten.
* `migrate` — move a legacy layout into `.clacoto/tools/`: `git mv` plus edits of
  `conftest.py`, the search root and of texts, removal of the retired entry point,
  and the move of topic tests; by default it only shows the plan.

The project name goes into the journal (`project=`) and into labels:
`CLACOTO_NAME` from the environment, read after the `config_/config_.py` layers, so
writing it into the project's `.clacoto/.env` (or `.env`) is enough; by default — the
root folder's name.

Every run is written to the `tool_usage` journal (`run` with `rc`, seconds and
session id) — an entry point need not be a python script for the sake of statistics:
this module keeps the journal, and the Bash hook (`claude_hook_tool_usage`) skips
such commands so that nothing is counted twice.

    cct find "one-off database query"
    cct <short-name> [args…]                  # the entry point is the plugin's `cct`
    python3 -m clacoto.project.project_tools init [--root .]
    python3 -m clacoto.project.project_tools --root <root> <command|module> [args…]

Search: the cct tool dispatcher, run a project tool, the project and layer tools.
Documentation: project_setup
"""
import argparse
import difflib
import importlib.util
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

# The file is also run by path (`python3 .clacoto/core/src/clacoto/project/project_tools.py`).
# Then the file's own directory comes first on the path, and the neighbouring
# `project.py` would shadow the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402  — the tools bootstrap; the floors are explicit

# The tools directory name comes from exactly one place — a layer constant; the
# artifact subfolders, the project's own tools folder and the inherited roots are here too.
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto.project.project import (CLACOTO_ARTIFACT_DIRS, CLACOTO_CORE_NAME,
                               CLACOTO_DIR, CLACOTO_ENTRY,
                               CLACOTO_LEGACY_DIR, CLACOTO_LEGACY_ENTRY, CLACOTO_MODULES_DIR,
                               CLACOTO_SRC_LEGACY_DIR,
                               CLACOTO_TOOLS_NAME,
                               CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR,
                               PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_SUBMODULE_DIR,
                               PROJECT_LEGACY_TOOLS_DIR, clacoto_env_value, clacoto_src_leftovers,
                               clacoto_tool_dirs, project_entry_shown, project_layout_legacy_notice)

# The project's retired entry point — the path of a migration marker: the `init` walk
# of non-migrated projects and `migrate` (`git rm`) take it off. Run lines call the
# plugin's `cct` this way: one name in every project (`project_entry_shown`).
PROJECT_TOOLS_ENTRY = CLACOTO_ENTRY
# The project's file names, the inventory over `.clacoto/tools`, the module loader and the
# scaffold live in the leaf `project_files`: `project_setup` lays the files out and checks them,
# `tool_find_project`/`tool_find_steps` read the inventory, and this dispatcher runs the tools —
# all of them read the same facts, and the hub no longer stands between them. The historical
# `project_tools_*` addresses keep answering from here (an import rebind), so no consumer
# changes an import; `import clacoto.project.project_tools` by path still works the same.
from clacoto.project.project_files import (  # noqa: F401
    PROJECT_FILES_TEMPLATES as _MIGRATE_TEMPLATES,
    PROJECT_TOOLS_CLAUDE_BEGIN,
    PROJECT_TOOLS_CLAUDE_END,
    PROJECT_TOOLS_CLAUDE_MARK,
    PROJECT_TOOLS_DOCTOR_FILE,
    PROJECT_TOOLS_ENV_FILE,
    PROJECT_TOOLS_FIND_FILE,
    PROJECT_TOOLS_GITIGNORE,
    PROJECT_TOOLS_LOGS_FILE,
    PROJECT_TOOLS_NAME_ENV,
    PROJECT_TOOLS_NS,
    PROJECT_TOOLS_NS_GLUE,
    PROJECT_TOOLS_RELEASE_FILE,
    PROJECT_TOOLS_REPORT_FILE,
    PROJECT_TOOLS_RESOLVE_FILE,
    PROJECT_TOOLS_SCAFFOLD,
    PROJECT_TOOLS_SEARCH_LINE,
    PROJECT_TOOLS_SERVICES_FILE,
    PROJECT_TOOLS_SKIP,
    PROJECT_TOOLS_SUFFIX_SKIP,
    PROJECT_TOOLS_SUGGEST,
    PROJECT_TOOLS_WIDTH,
    _project_files_core_ignore as _project_tools_core_ignore,
    _project_files_pkg_dirs as _project_tools_pkg_dirs,
    _project_files_template as _project_tools_template,
    _project_files_template_bytes as _project_tools_template_bytes,
    project_files_claude_state as project_tools_claude_state,
    project_files_claude_update as project_tools_claude_update,
    project_files_declaration as project_tools_declaration,
    _project_files_class_default_register,
    project_files_class_find as project_tools_find_class,
    project_files_index as project_tools_index,
    project_files_init as project_tools_init,
    project_files_init_namespace as project_tools_init_namespace,
    project_files_init_text as project_tools_init_text,
    project_files_journal_labels as project_tools_journal_labels,
    project_files_legacy_notice as project_tools_legacy_notice,
    project_files_load as project_tools_load,
    project_files_project as project_tools_project,
    project_files_tools as project_tools_tools,
)


def project_tools_list_text(root) -> str:
    """The project's tool list: a heading per package, a summary and a run line per module.

    Search: project tool list by packages, headings and summaries and run lines, render the tool list

    Equal stems in two packages are rare, but then the run line takes the full form
    (`pkg.mod`) — so that what is printed and what is runnable are the same thing. An
    empty docstring is not hidden: such a module is marked — `find` will not locate it,
    and one line fixes it.

    Args:
        root: the project root.
    """
    records = [r for r in project_tools_index(root) if r['runnable'] or r['broken']]
    stems: dict = {}
    for record in records:
        stems[record['name']] = stems.get(record['name'], 0) + 1

    lines = [f'project tools ({len(records)}); search by words — '
             f'{project_entry_shown()} find "<what you need>"', '']
    package = None
    for record in sorted(records, key=lambda r: (r['package'], r['name'])):
        if record['package'] != package:
            package = record['package']
            lines.append(f'{package}/')
        if record['broken']:
            lines.append(f'  {record["name"]:<{PROJECT_TOOLS_WIDTH}} '
                         '⚠ file does not parse (syntax/encoding) — it will not run')
            continue
        run = record['module'] if stems[record['name']] > 1 else record['name']
        summary = record['summary'] or '⚠ docstring is empty — say in one line what the module is about'
        lines.append(f'  {record["name"]:<{PROJECT_TOOLS_WIDTH}} {summary}')
        lines.append(f'  {"":<{PROJECT_TOOLS_WIDTH}} run: {project_entry_shown()} {run} [args…]')
    return '\n'.join(lines)


def project_tools_resolve(name: str, root='.', records=None) -> dict:
    """What the entry point does with a run name: short → `pkg.mod`, unknown → hints.

    Search: entry point mapping a run name, short name to package module, what runs when I type this name

    A layer module answers with its canonical address: `mysql_.mysql_query` →
    `clacoto_tools.mysql_.mysql_query` when the project has no package of that name; the
    project's own modules keep their short addresses.

    Args:
        name: how the module was called — short (`db_query`), full (`db_.db_query`) or
            hyphenated (`db-query` — the same as an underscore).
        root: the project root; a short name is looked for as a file in its tool
            directories (`.clacoto/*/` and the inherited `src/*/`), a full one as a
            file there or in the project's `clacoto/`, and if no file matches — by
            importability.
        records: a ready inventory (`project_tools_index` of any root); with it no
            files are touched at all — a short name is searched among records, a full
            one is completed by an importability check (layer modules are not part of
            the project inventory).

    Returns:
        dict: `module` — the dot-name (empty if there is no such), `known` — whether
        it is known for sure, `suggest` — close names for an unknown one: short and
        full names of the project's own tools plus full clacoto names (a typo in a
        layer name is suggested too).

    The `clacoto_resolve` hook has nothing to do with this: it prints on its own and is
    asked by the dispatcher before the hint, not by everyone who calls the resolver.
    """
    flat = name.replace('-', '_')

    if records is not None:
        if '.' in name:
            if name in {r['module'] for r in records}:
                return {'module': name, 'known': True, 'suggest': []}
            module = _project_tools_layer_full(name, root)
            return {'module': module, 'known': bool(module),
                    'suggest': [] if module else project_tools_suggest(name, records=records)}
        module = _project_tools_short_records(flat, records)
        return {'module': module, 'known': bool(module), 'suggest':
                [] if module else project_tools_suggest(name, records=records)}

    if '.' in name:
        if _project_tools_file(flat, root):
            return {'module': name, 'known': True, 'suggest': []}
        module = _project_tools_layer_full(name, root)
        return {'module': module, 'known': bool(module),
                'suggest': [] if module else project_tools_suggest(name, root)}

    module = _project_tools_short(flat, root)
    if module:
        return {'module': module, 'known': True, 'suggest': []}
    return {'module': '', 'known': False, 'suggest': project_tools_suggest(name, root)}


def project_tools_suggest(name: str, root='.', n: int = PROJECT_TOOLS_SUGGEST,
                          records=None) -> list[str]:
    """Close names: what a typo in a run looks like (`difflib` over the live inventory).

    Search: close names for a typo, what did you mean over the live inventory, suggest tool names near a misspelling

    Without `records` the corpus is the inventory of the project's tool directories
    plus the layer's full and short names (a typo in a layer name, full or short, is
    suggested too); with `records` — only the inventory passed in, nobody touches files.
    """
    pool = set()
    for record in project_tools_index(root) if records is None else records:
        pool.add(record['name'])
        pool.add(record['module'])
    if records is None:
        for base in (Path(root) / 'clacoto',):
            if base.is_dir():
                for pkg in _project_tools_pkg_dirs(base):
                    for file in sorted(pkg.glob('*.py')):
                        if file.stem not in PROJECT_TOOLS_SKIP \
                                and not file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
                            pool.add(f'{file.parent.name}.{file.stem}')
                            pool.add(file.stem)
        core = _project_tools_core_package_dir()
        for pkg in _project_tools_core_package_dirs():
            for file in sorted(pkg.glob('*.py')):
                if file.stem in PROJECT_TOOLS_SKIP or file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
                    continue
                full = _project_tools_layer_module(file, 'clacoto', core)
                pool.add(full)
                pool.add(full[len('clacoto.'):])
                pool.add(file.stem)
        for row in _project_tools_collection_rows():
            try:
                dirs = sorted((p for p in Path(row['root']).iterdir()
                               if p.is_dir() and not p.name.startswith(('__', '.'))),
                              key=lambda p: p.name)
            except OSError:
                dirs = []
            for pkg in dirs:
                for file in sorted(pkg.glob('*.py')):
                    if file.stem in PROJECT_TOOLS_SKIP \
                            or file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
                        continue
                    full = _project_tools_layer_module(file, row['package'], Path(row['root']))
                    pool.add(full)
                    pool.add(full[len(row['package']) + 1:])
                    pool.add(file.stem)
    return difflib.get_close_matches(name.replace('-', '_'), sorted(pool), n=n, cutoff=0.6)


def project_tools_run(module: str, argv: list, project: str) -> int:
    """Run a module and log the run: `rc`, seconds, session id — into `tool_usage`.

    Search: run a module and log the run, rc seconds and session to usage, execute a project tool with logging

    A crash differs from a refusal (`tool_run`: an unhandled exception — 70), and the
    journal takes both; arguments are never written — they can hold keys. The entry
    stays silent on a failure and with `TOOL_USAGE_OFF=1` — the journal must not break a run.
    A crash (70) also carries the runner's one-line `error` (`tool_run_last_error` — the
    exception's class, masked message and place); any other code writes no `error`. Runs
    seen only by the Bash hook have no return code and no error — only this same-process
    path knows the exception.

    Args:
        module: the dot-name (`hello_.hello_world`).
        argv: the module's arguments.
        project: the project name (`project_tools_project`) — `usage` filters the journal by it.

    Returns:
        int: the module's return code; the same is the entry point's return code.
    """
    from clacoto.tool_.tool_run import TOOL_RUN_CRASH, tool_run, tool_run_last_error
    from clacoto.tool_.tool_usage import tool_usage_log

    started = time.monotonic()
    rc = tool_run(module, list(argv))
    extra = {}
    if rc == TOOL_RUN_CRASH:
        try:
            error = tool_run_last_error()
        except Exception:  # noqa: BLE001 — a lost error text never changes the run answer
            error = None
        if error:
            extra['error'] = error
    tool_usage_log('run', project, name=module, rc=rc,
                   sec=round(time.monotonic() - started, 2), **extra)
    return rc


def project_tools_usage(project: str, root, days: int = 0, probe: bool = False,
                        top: int = 10, path: str = '', weak: bool = False,
                        as_json: bool = False, all_projects: bool = False,
                        roots=(), jaccard: float | None = None, decisions: bool = False,
                        decide=None, note: str = '', pending: bool = False,
                        remove_days: int = 60, weights: dict | None = None,
                        with_synthetic: bool = False, apply: str = '',
                        signals_check: bool = False) -> str:
    """The journal summary for a project, and the unified tool-decisions report over it.

    Without `--probe` untouched tools split into "was shown" and "was never shown";
    with `--probe` each one is also asked a question of its own description — one not
    found by it is marked `unfindable`: an inventory defect, not rarity. The probe runs
    search once per tool, which is seconds each.

    The weak searches are shown as the "Missing tools — candidates" table
    (`tool_usage_weak`), and a short "Tool decisions" top list (`tool_usage_decisions`)
    rides along by default. `decisions` returns the full unified report (create / improve /
    fix / remove, each with weight, evidence, nearest tools and a suggested name);
    `as_json` returns that whole report as the versioned machine contract; `pending` a
    cheap one-line summary for a hook; `decide=(id, action)` settles one decision
    (accept prints a ready task text). `weak` lifts the candidates-table cap;
    `all_projects` aggregates the whole machine journal (one file, a `project` label per
    record — no project registry); `roots` narrows the cross-project view by event `cwd`;
    `jaccard` sets the grouping threshold; `remove_days` the retire window; `weights` the
    weight-formula knobs. Synthetic records (bench probes, DSH card searches — marked at the
    source, old ones judged by the record-decidable rules) are excluded from the stats, the
    weak clusters and the decisions; `with_synthetic` shows them.

    Args:
        project: the project name (`project_tools_project`) — the journal filter's key.
        root: the project root — the source of the tool inventory for the probe and the decisions.
        days: the window in days; 0 — all time.
        probe: check whether each tool is findable by its own description.
        top: how many of the most frequent to show (runs and candidate clusters alike).
        path: a custom journal file; empty — the shared one (`TOOL_USAGE_FILE` or `~/.cache`).
        weak: show all missing-tool clusters, not only the top ones.
        as_json: return the versioned whole tool-decisions report as JSON text.
        all_projects: aggregate every project's records of the machine journal.
        roots: directories to narrow the cross-project view by event `cwd`.
        jaccard: token-overlap threshold for grouping near-duplicate weak queries.
        decisions: return the full unified tool-decisions report in words.
        decide: a `(id, action)` pair — settle a decision (accept | reject | later | done).
        note: a note kept with the settlement.
        pending: return the cheap one-line "N new tool decisions" summary.
        remove_days: the never-shown-never-run window for a retire candidate.
        weights: overrides for the weight-formula knobs.
        with_synthetic: include synthetic records (bench probes, DSH card searches).

    Search: tool usage report for a project, the tool decisions report, shown and never shown tools.
    """
    from clacoto.tool_.tool_usage import (tool_usage_event_live, tool_usage_format, tool_usage_load,
                                  tool_usage_probe, tool_usage_stats)
    from clacoto.tool_.tool_usage_journal import tool_usage_journal_path
    from clacoto.tool_.tool_usage_weak import tool_usage_weak_under_roots
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions, tool_usage_decisions_decide,
                                             tool_usage_decisions_format,
                                             tool_usage_decisions_pending_info,
                                             tool_usage_decisions_top, tool_usage_decisions_signals,
                                             tool_usage_decisions_state_load)

    if signals_check:
        from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_signals_text
        return tool_usage_decisions_signals_text()
    cross = bool(all_projects or roots)
    scope = 'all-projects' if cross else 'project'
    if cross:
        events = tool_usage_load(path, days)
    else:
        # One project's history may carry more than one label (the `.env` name and the folder
        # name, before and after the pip migration) — count them all, plus events whose `cwd`
        # lies under the root; a single-label filter would drop the older half of the history.
        labels = project_tools_journal_labels(project, root)
        events = [e for e in tool_usage_load(path, days)
                  if _project_tools_event_mine(e, labels, root)]
    if roots:
        events = [e for e in events if tool_usage_weak_under_roots(e, roots)]
    if not with_synthetic:
        events = [e for e in events if tool_usage_event_live(e)]
    inventory = [{'module': t['module'], 'summary': t['summary'], 'path': t.get('path', '')}
                 for t in project_tools_tools(root)]
    # A project report weighs its own contributed signals first: the retro store is machine-wide,
    # so a foreign card's one-off note stands here only when the same intent repeats elsewhere.
    # The labels are the project's own names; cross views keep every signal (repeats only).
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
    wanted = {str(one).lower() for one in project_tools_journal_labels(project, root) if one}
    wanted.add(str(tool_usage_bash_owner(Path(root))).lower())   # a worktree copy names its repo
    common = dict(days=days, scope=scope, jaccard=jaccard, remove_days=remove_days,
                  weights=weights, with_synthetic=with_synthetic,
                  projects=(wanted if not cross else None))
    if decide or pending or decisions or as_json or apply:
        signals = tool_usage_decisions_signals()
        state = tool_usage_decisions_state_load()
        search = project_tools_find_class(root).search
        if apply:
            from clacoto.tool_.tool_usage_memory import tool_usage_memory_apply
            report = tool_usage_decisions(events, inventory, signals, state, search=search,
                                          light=False, **common)
            decision = next((d for d in report['decisions'] if d['id'] == apply), None)
            if decision is None:
                return f'no active decision {apply}'
            result = tool_usage_memory_apply(decision)
            return result['text'] or result['error']
        if decide:
            from clacoto.tool_.tool_stats import tool_stats_model_decision_decide
            result = None if path else tool_stats_model_decision_decide(decide[0], decide[1], note)
            if result is None:
                report = tool_usage_decisions(events, inventory, signals, state, search=search,
                                              light=False, **common)
                result = tool_usage_decisions_decide(decide[0], decide[1], note, report=report)
            if not result['ok']:
                return result.get('error', 'cannot decide')
            return f"{result['action']} {result['id']}" + (('\n\n' + result['task']) if result['task'] else '')
        if pending:
            target = tool_usage_journal_path(path)
            mtime = target.stat().st_mtime if target.is_file() else 0
            info = tool_usage_decisions_pending_info(
                events, inventory, signals, state, days, scope, jaccard,
                journal_mtime=mtime, with_synthetic=with_synthetic, root=str(root),
                projects=(wanted if not cross else None))
            return json.dumps(info, ensure_ascii=False, indent=1) if as_json else info['line']
        report = tool_usage_decisions(events, inventory, signals, state, search=search,
                                      light=False, **common)
        if as_json:
            return json.dumps(report, ensure_ascii=False, indent=1)
        return tool_usage_decisions_format(report)
    ranks = tool_usage_probe(inventory, project_tools_find_class(root).search) if probe else None
    if not events and not probe:
        return (f'the journal is empty: no runs or searches yet (it is written from a '
                f'{project_entry_shown()} call; search — {project_entry_shown()} find "<what you need>")')
    choice_outcomes = {}
    if not path:
        try:
            from clacoto.clacoto.clacoto_journal import clacoto_journal_load
            from clacoto.tool_.tool_find_choices import tool_find_choices_journal_outcomes
            choice_outcomes = tool_find_choices_journal_outcomes(clacoto_journal_load(days=days))
        except Exception:                                  # noqa: BLE001 — usage stands without links
            choice_outcomes = {}
    text = tool_usage_format(tool_usage_stats(events, inventory, ranks,
                                              choice_outcomes=choice_outcomes),
                             top, len(inventory),
                             weak_all=weak, all_projects=cross, jaccard=jaccard)
    report = tool_usage_decisions(events, inventory, tool_usage_decisions_signals(),
                                  tool_usage_decisions_state_load(), light=True, **common)
    return text + '\n\n' + tool_usage_decisions_top(report)








# ---------------------------------------------------------------------- scaffold











# -------------------------------------------------------------------- internals




def project_tools_migrate_plan(root, submodule: bool = True, layout: bool = True,
                               from_src: bool = False, compat_link: bool = False) -> list[tuple]:
    """The move plan: `[(part, job, shown, argument)]`; empty — nothing to move.

    Search: the move plan of the layout migration, what moves where in the layout move, plan the tools layout move

    The parts are independent and both are on by default. `core` — the move of the
    submodule folder (`py_modules/` or `clacoto/`) into `.clacoto/core/`: `git mv`,
    `.gitmodules`, references to the folder in texts, hook paths and container `/app/…`;
    the former folder's compat symlink is removed, with `compat_link` a `clacoto` symlink
    to the new place stays. `layout` — the move of the project layout: tool folders
    (`project_ai/`, topics under `.clacoto/`, the intermediate `.clacoto/src/`) are folded
    into `.clacoto/tools/`, the retired entry points (`bin/project_ai`,
    `.clacoto/bin/cct`) are removed — the plugin's `cct` works — namespace, symbol and
    environment-key names are edited as text, topic tests move from `tests/<topic>_/` next
    to their modules; `src/` moves only with `from_src` — for projects where `src/` is
    ordinary code rather than tools. The jobs `mv`, `rm`, `binrm`, `testmv`, `edit`,
    `rewrite`, `claude`, `link` are performed by the move; `suggest` is a proposal the move
    does not perform; `check` is what nobody figures out for a person.
    """
    root = Path(root)
    plan: list[tuple] = []
    if submodule:
        plan += _project_migrate_sub_plan(root, compat_link)
    if layout:
        plan += _project_migrate_layout_plan(root, from_src)
    return plan


def project_tools_migrate(root, apply: bool = False, submodule: bool | None = None,
                          layout: bool | None = None, from_src: bool = False,
                          compat_link: bool = False) -> tuple[str, int]:
    """Perform the move (or show the plan — by default): `(text, rc)`; 1 — something needs a manual edit.

    Search: perform or show the layout move, migrate the old layout with rc, do the tools layout migration

    The parts are independent: `submodule=False` skips the submodule part, `layout=False`
    the layout one; both `None` — both are on. `apply=False` is a dry run: foreign files
    are not moved, but edit diffs are printed either way. Safety: nothing is staged from an
    already dirty tree, a merge/rebase or a staged index is a refusal, the move makes no
    commit itself and prints a ready commit command over its own paths.
    """
    root = Path(root)
    # A snapshot of the templates before the first apply step: in a core-only project the
    # module runs from the movable `clacoto/`, and after `git mv` its `template/` is gone.
    _MIGRATE_TEMPLATES.clear()
    for name in ('bin.sh.tmpl', 'find.py.tmpl', 'claude_section.md.tmpl'):
        file = _project_tools_template(name)
        if file.is_file():
            _MIGRATE_TEMPLATES[name] = file.read_bytes()
    if submodule is None and layout is None:
        submodule, layout = True, True
    elif submodule is None:
        submodule = False
    elif layout is None:
        layout = False
    plan = project_tools_migrate_plan(root, bool(submodule), bool(layout), from_src, compat_link)
    if not plan:
        return (f'{CLACOTO_DIR}/ and {CLACOTO_SUBMODULE_HOME}/ are in place, no inherited layout'
                ' — nothing to move', 0)
    docker = _project_migrate_docker_warning(root) if submodule else []
    if not apply:
        lines = ['plan (repeat with --apply):']
        lines += [f'  [{part}] {what}' for part, _, what, _ in plan]
        lines += _project_migrate_rewrite_diffs(root, plan)
        lines += docker
        return '\n'.join(lines), 0

    refusals, warnings = _project_migrate_guard(root, plan)
    warnings += docker
    if refusals:
        return '\n'.join(['✗ the move did not start:'] + [f'  {r}' for r in refusals]), 1
    state = _project_migrate_state(root)
    lines, rc, touched, untracked_edits, inits = [], 0, [], [], []

    for part, kind, what, arg in plan:
        if kind == 'mv':
            move = _project_tools_migrate_move(root, *arg)
            if move == 1:
                lines.append(f'✗ {what}: failed')
                rc = 1
            else:
                lines.append(f'+ {what}' + (' — by a move without git' if move == -1 else ''))
                touched.append(arg[1])
                inits += [arg[1]] if part == 'core' and (root / '.gitmodules').is_file() else []
        elif kind == 'rm':
            _project_tools_migrate_rm(root / arg, str(root))
            lines.append(f'- {what}')
            touched.append(arg)
        elif kind == 'binrm':
            if any(rel.startswith(f'{CLACOTO_DIR}/bin/') for rel in state['dirty']):
                lines.append(f'✗ {arg}/ was modified — the move leaves it alone, remove it yourself')
                rc = 1
            else:
                _project_tools_migrate_bin_rm(root, str(root))
                lines.append(f'- {what}')
                touched.append(arg)
        elif kind == 'testmv':
            move = _project_tools_migrate_move(root, *arg)
            if move == 1:
                lines.append(f'✗ {what}: failed')
                rc = 1
            else:
                lines.append(f'+ {what}' + (' — by a move without git' if move == -1 else ''))
                touched.append(arg[1])
        elif kind == 'suggest':
            lines.append(f'… {what}')
        elif kind == 'tools':
            created = _project_migrate_core_tools(root)
            lines.append('~ ' + (', '.join(created) if created else 'the entry point and search are already in place'))
            for rel in created:
                if rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'rewrite':
            rules = _project_migrate_step_rules(root, arg)
            changed, diffs, skipped_dirty = [], [], []
            for rel in _project_migrate_texts(root):
                text, file_diffs = _project_migrate_rewritten(root / rel, rules, root)
                if text is None:
                    continue
                (root / rel).write_bytes(text.encode('utf-8'))
                diffs += file_diffs[:24] + ([f'      … and more in {rel}'] if len(file_diffs) > 24 else [])
                changed.append(rel)
                if rel in state['dirty']:
                    skipped_dirty.append(rel)
                else:
                    _project_migrate_stage(root, rel)
                if _project_migrate_untracked(rel):
                    untracked_edits.append(rel)
            lines.append(f'~ {what}: files edited — {len(changed)}')
            lines += diffs
            for rel in skipped_dirty:
                lines.append(f'~ {rel}: the file was modified — rewritten but NOT staged')
            touched += [r for r in changed if r not in untracked_edits]
        elif kind == 'link':
            lines.append(f'+ {_project_migrate_compat_link(root)}')
        elif kind == 'unlink':
            for name in arg:
                if (root / name).is_symlink():
                    (root / name).unlink()
                    lines.append(f'- compat symlink {name} removed')
        elif kind == 'relink':
            for rel, target in arg:
                (root / rel).unlink()
                (root / rel).symlink_to(target)
                lines.append(f'~ {rel} -> {target}')
                if rel in _project_migrate_tracked(root, rel) and rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                    touched.append(rel)
        elif kind == 'linkhome':
            link = _project_migrate_compat_link(root, CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME)
            lines.append(f'+ {link}')
        elif kind == 'claude':
            action = project_tools_claude_update(root, append=False)
            lines.append(f'~ CLAUDE.md: the tools section — the layer verbatim ({action})')
            if action != 'skipped':
                if 'CLAUDE.md' not in state['dirty']:
                    _project_migrate_stage(root, 'CLAUDE.md')
                touched.append('CLAUDE.md')
        elif kind == 'conftestsrc':
            action = _project_migrate_conftest_src(root)
            lines.append(f'~ conftest.py: the path to {CLACOTO_TOOLS_DIR} — {action}')
            if action != 'skipped':
                if 'conftest.py' not in state['dirty']:
                    _project_migrate_stage(root, 'conftest.py')
                touched.append('conftest.py')
        elif kind == 'pytestpath':
            changed = _project_migrate_pytest_path(root)
            lines.append('~ pytest-ini: pythonpath — ' + (', '.join(changed) if changed
                                                          else 'nothing to touch'))
            for rel in changed:
                if rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'testpaths':
            changed = _project_migrate_pytest_testpaths(root)
            lines.append('~ pytest-ini: testpaths — ' + (', '.join(changed) if changed
                                                         else 'nothing to touch'))
            for rel in changed:
                if rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'rootsfix':
            fixed, warns = _project_migrate_roots_fix(root)
            lines.append(f'~ {CLACOTO_TOOLS_DIR}: the project root in the moved .py files — '
                         f'{len(fixed)} files edited')
            if fixed:
                for rel in fixed:
                    if rel not in state['dirty']:
                        _project_migrate_stage(root, rel)
                    touched.append(rel)
            for one in warns:
                lines.append(f'⚠ {one}')
            rc = rc or (1 if warns else 0)
        elif kind == 'edit':
            for file, rel, old, new in _project_tools_migrate_edits(root):
                if rel == arg and file.is_file() and old in file.read_text(encoding='utf-8',
                                                                           errors='replace'):
                    file.write_text(file.read_text(encoding='utf-8').replace(old, new),
                                    encoding='utf-8')
                    if rel == PROJECT_TOOLS_FIND_FILE:
                        _project_tools_migrate_find_import(file)
                    if rel not in state['dirty']:
                        _project_migrate_stage(root, rel)
                    lines.append(f'~ {what}')
                    touched.append(rel)
                    break
        elif kind == 'conftest':
            action = _project_tools_conftest_layer(root)
            lines.append(f'~ conftest.py: import clacoto_tools.path ({action})')
            if 'conftest.py' not in state['dirty']:
                _project_migrate_stage(root, 'conftest.py')
            touched.append('conftest.py')
        elif kind == 'ignore':
            rel = f'{CLACOTO_DIR}/.gitignore'
            action = _project_tools_core_ignore(root)
            lines.append(f'+ {what}')
            if action != 'skipped' and rel not in state['dirty']:
                _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'note':
            lines.append(f'⚠ {what}')
        else:
            lines.append(f'⚠ {what}')
            rc = 1

    if inits:
        import subprocess
    for rel in inits:            # the name in .gitmodules changed: without init the submodule is "not registered"
        subprocess.run(['git', 'submodule', '--quiet', 'init', '--', rel], cwd=str(root),
                       capture_output=True)
    if untracked_edits:
        lines.append('~ edits outside git (not for the commit): '
                     + ', '.join(sorted(set(untracked_edits))))
    bin_dir = root / 'bin'        # a bin/ emptied of the entry point is of no use to a project
    if bin_dir.is_dir() and not any(bin_dir.iterdir()):
        bin_dir.rmdir()
    lines += warnings
    touched = [p for p in touched if p not in state['dirty']]   # foreign edits are not carried into the commit
    touched = _project_migrate_touched_real(root, touched)
    if touched:
        lines.append('the commit — only what moved (the move commits nothing itself):')
        lines.append('  git commit -m "Clacoto: layout move" -- '
                     + ' '.join(shlex.quote(p) for p in dict.fromkeys(touched)))
    return '\n'.join(lines), rc


# Text rewrite rules: applied line by line — which is why both a dry run and an applied
# move print exactly the lines that change.
_PROJECT_MIGRATE_SUB_RULES = [
    (re.compile(r'\bpy_modules(?=[./])'), 'clacoto'),               # py_modules/..., url .../py_modules.git
    (re.compile(r'(?<=PYTHONPATH=)py_modules\b'), 'clacoto'),
    (re.compile(r'(?<=/)py_modules(?=\.git)?$'), 'clacoto'),        # the url lines of .gitmodules
    (re.compile(r'\bproject_ai_setup\b'), 'cct_setup'),
    (re.compile(r'(?<=["\'`(=:/ \t])py_modules(?=["\'`\s)/,;:]|$)'), 'clacoto'),
]
# Rules for moving the layer folder into the layout container: the folder itself, `/app/`
# inside the container, `PYTHONPATH`, `.gitmodules` and paths in texts. Idempotent:
# `.clacoto` and `./.clacoto/core` match no rule. ⚠ A bare `clacoto` is also the library
# name and a CLAUDE.md section label (`clacoto:begin`): in ordinary text it is left
# alone, it counts as a folder only inside a path, in code quotes, and as a command argument.
_PROJECT_MIGRATE_CORE_RULES = [
    (re.compile(r'(?m)(^[\t ]*path\s*=\s*)clacoto$'), r'\1.clacoto/core'),      # .gitmodules, path
    (re.compile(r'(?m)(\[submodule ")clacoto(")\]', re.M), r'\1.clacoto/core\2]'),  # .gitmodules, the name
    (re.compile(r'(?<=PYTHONPATH=)clacoto\b'), '.clacoto/core'),
    (re.compile(r'(?<=\./)clacoto(?=["\'`\s)/,;:]|$)'), '.clacoto/core'),        # ./clacoto in scripts
    (re.compile(r'(?<![\w.-])(?<!src/)clacoto/'), '.clacoto/core/'),   # paths, including /app/…; `src/clacoto/` is the package
    (re.compile(r'(?<=/)clacoto(?=["\'`\s),;:]|$)'), '.clacoto/core'),              # path tail: /app/clacoto
    (re.compile(r'(?<=["\'])clacoto(?=["\'])'), '.clacoto/core'),                   # ROOT / 'clacoto' in code
    (re.compile(r'((?:\s-C|\badd|\bcd|\bls|\bCOPY|\bADD|--init|--remote|\s--)\s+)clacoto(?=["\'`\s);&|]|$)'),
     r'\1.clacoto/core'),                                                           # a command argument
    (re.compile(r'(?<=\.:)clacoto(?=[\s"\':]|$)'), '.clacoto/core'),                   # PYTHONPATH=.:clacoto
    (re.compile(r'^(pythonpath\s*=(?:.*\s)?)clacoto(?=\s|$)'), r'\1.clacoto/core'),     # pytest.ini
    (re.compile(r'^([ \t]*)clacoto([ \t]*)$'), r'\1.clacoto/core\2'),              # a .dockerignore line
]

# A retired entry point called by absolute path: `…/.clacoto/bin/cct …` — a path with any
# prefix before `.clacoto`; brackets, quotes, a space, a url colon and an assignment sign
# are not a prefix: urls and `NAME=path` are left as they are.
_PROJECT_MIGRATE_CCT_ENTRY = re.compile(r'(?<![\w.:/=-])(?:[^\s"\'`()<>|;&=:]+/)\.clacoto/bin/cct\b')


_PROJECT_MIGRATE_LAYOUT_RULES = [
    (re.compile(r'(?<![\w./-])\.clacoto/bin/cct\b'), 'cct'),    # the retired entry point: commands are plain `cct`
    (re.compile(r"(\.clacoto['\"]\s*/\s*)['\"]src['\"]"), r"\1'tools'"),
                                             # path plumbing: ROOT / '.clacoto' / 'src' → 'tools'
    (re.compile(r'(?<![\w.-])' + re.escape(CLACOTO_SRC_LEGACY_DIR) + r'(?![\w-])'), CLACOTO_TOOLS_DIR),
    (re.compile(r'\bproject_ai/bin/project_ai\b'), 'cct'),
    (re.compile(r'\bproject_ai_setup\b'), 'cct_setup'),             # an earlier project_ai_ rule: otherwise it would become clacoto_setup
    (re.compile(r'\bproject_ai:(begin|end)\b'), r'clacoto:\1'),
    (re.compile(r'\bproject_ai_'), 'clacoto_'),                     # namespaces and symbols
    (re.compile(r'\bPROJECT_AI_(?=[A-Z])'), 'CLACOTO_'),            # environment keys and constants
    (re.compile(r'\bProjectAi'), 'Clacoto'),
    (re.compile(r'\bproject_ai(?=[./])'), '.clacoto'),
    (re.compile(r'(?<=["\'`(=:/ \t])project_ai(?=["\'`\s)/,;:]|$)'), '.clacoto'),
]


_PYTEST_INI_FILES = ('pytest.ini', 'pyproject.toml', 'setup.cfg', 'tox.ini')


def tests_rules(names) -> list:
    """Topic test path rules: `tests/<topic>` → `.clacoto/tools/<topic>` — over the move's names.

    Search: test path rules by topic, tests folder to tools folder mapping over move names, where do tests of a topic live
    """
    return [(re.compile(r'(?<![\w./-])' + re.escape(f'tests/{n}') + r'(?![\w-])'),
             f'{CLACOTO_TOOLS_DIR}/{n}') for n in sorted(names)]


# The section where each config keeps its pytest setting: `[pytest]` in ini files
# (`[tool:pytest]` in setup.cfg), `[tool.pytest.ini_options]` in pyproject.
_PYTEST_INI_SECTIONS = {'pytest.ini': '[pytest]', 'tox.ini': '[pytest]',
                        'setup.cfg': '[tool:pytest]',
                        'pyproject.toml': '[tool.pytest.ini_options]'}


CONFTEST_SRC_RX = re.compile(r"(?<!str\()\b\w+\s*/\s*(['\"])" + re.escape(CLACOTO_DIR)
                             + r"\1(?=[ \t]*(?:[,\]\)]))")
# An element of a path list is what follows a quote with `,`, `]` or `)`. An assignment
# (`TOOLS = ROOT / '.clacoto'`) is deliberately kept out of the pattern: appending would turn
# it into a tuple; a lone path at the end of a line is not a list, the edit does not touch it.


                # from_src: the edit step fixes `ROOT / 'src'`, and we add tools right after it


# The simple form of computing the root: from `Path(__file__)` — a chain of `.resolve()`/`.parent`
# and (optionally) `.parents[N]`. `.parent`^p is parents[p-1], `.parent`^p `.parents[n]`
# is parents[p+n]; a level lying above its own directory, the move makes up with one more hop.
ROOTS_SAFE_RX = re.compile(r'Path\(__file__\)((?:\.resolve\(\)|\.parent(?!s))*)'
                           r'(?:\.parents\[(\d+)\])?')




def project_tools_main(argv=None) -> int:
    """The CLI dispatcher: `--root` (the bin script adds it), then a command or a module name.

    Search: tools cli dispatcher, run project tools from the command line, tool list find init as cli

    The dispatcher computes the project name itself (`project_tools_project`) and puts it in the
    environment: the search class and the runnable modules see the same journal signature as the dispatcher.

    Args:
        argv: the arguments after the module name; empty — `sys.argv[1:]`.

    Returns:
        int: 0 — success, 2 — the name was not found or a command without arguments; the codes of
        a runnable module pass through as they are (search answers with its own `SystemExit` from argument parsing).
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    root, command, rest = _project_tools_split(argv)
    root = Path(root).resolve()
    project = project_tools_project(root)
    os.environ[PROJECT_TOOLS_NAME_ENV] = project

    if command in ('-h', '--help', 'help'):
        print(f'usage: {project_entry_shown()} <module> [args…]  |  list  |  '
              f'find "<what you need>"  |  usage  |  stats  |  status  |  settings  |  '
              f'init  |  setup  |  migrate',
              file=sys.stderr)
        return 0
    if command == 'init':
        return _project_tools_init_cmd(root, rest)
    if command == 'setup':
        return _project_tools_setup_cmd(root, rest)
    if command == 'migrate':
        return _project_tools_migrate_cmd(root, rest)
    if not command:
        print(f'usage: {project_entry_shown()} <module> [args…]   (a list — list, '
              'a search — find "<what you need>", statistics — usage)', file=sys.stderr)
        return 2
    if command == 'projects':
        from clacoto.project.project_registry import (  # noqa: PLC0415
            project_registry_decline, project_registry_text)
        if rest and rest[0] == 'decline':
            folder = rest[1] if len(rest) > 1 else root
            main = project_registry_decline(folder)
            if main:
                print(f'declined: {main}')
                return 0
            print(f'not a git checkout: {folder}')
            return 2
        text = project_registry_text()
        print(text) if text else print('no projects registered yet — `cct init` registers one')
        return 0
    if command == 'list':
        print(project_tools_list_text(root))
        return 0
    if command == 'find':
        code = project_tools_find_class(root).main(rest)
        return int(code or 0)
    if command == 'usage':
        return _project_tools_usage_cmd(project, root, rest)
    if command == 'stats':
        return project_tools_run('clacoto.tool_.tool_stats', rest, project)
    if command == 'status':
        return project_tools_run('clacoto.clacoto.clacoto_versions', rest, project)
    if command == 'settings':
        return project_tools_run('clacoto.clacoto.clacoto_settings', rest, project)

    folded = _project_tools_fold_renamed(command)
    if folded != command:
        from clacoto.clacoto.clacoto_alias import clacoto_alias_warn
        clacoto_alias_warn(command, folded, 'module')   # an old package name at the dispatch
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_target
        from clacoto.clacoto.clacoto_alias import clacoto_alias_warn
        old_target = clacoto_alias_path_target(command)
        if old_target:
            clacoto_alias_warn(command, old_target, 'module')
    except ImportError:
        pass
    got = project_tools_resolve(command, root)
    if not got['module']:
        renamed = _project_tools_renamed(command, root)
        target = project_tools_resolve(renamed, root)['module'] if renamed else ''
        if target:
            return project_tools_run(target, rest, project)
        suggest = ', '.join(got['suggest']) or 'nothing close'
        print(f'unknown module {command}; did you mean: {suggest}?', file=sys.stderr)
        print(f'  a word search: {project_entry_shown()} find "{command}"   '
              f'the full list: {project_entry_shown()} list', file=sys.stderr)
        return 2
    return project_tools_run(got['module'], rest, project)
















def _project_tools_split(argv: list) -> tuple:
    """The command-line head: `--root` (both forms, `--flag value` and `=`) before the command."""
    root, i = '.', 0
    while i < len(argv) and str(argv[i]).startswith('-') and argv[i] != '-':
        key, eq, value = str(argv[i]).partition('=')
        if key != '--root':
            break
        if not eq:
            if i + 1 >= len(argv):
                raise SystemExit(f'{key}: a value is required')
            value = argv[i + 1]
            i += 1
        root = value
        i += 1
    command = str(argv[i]) if i < len(argv) else ''
    return root, command, argv[i + 1:]


def _project_tools_renamed(name: str, root) -> str:
    """Where a tool moved according to the project's `clacoto_resolve(name)` hook; '' — the hook is silent.

    The file `.clacoto/clacoto_/clacoto_resolve.py` is optional (scaffold does not create
    it). The hook is asked only when the name did not resolve locally — before the "did you
    mean" hint. The note about the rename is printed by the hook itself: the dispatcher does
    not know what exactly the project wants to tell a person.
    """
    module = project_tools_load(project_tools_declaration(root, PROJECT_TOOLS_RESOLVE_FILE),
                                f'{PROJECT_TOOLS_NS}clacoto_resolve')
    hook_name = next((n for n in ('clacoto_resolve', 'project_ai_resolve')
                      if callable(getattr(module, n, None))), None) if module else None
    hook = getattr(module, hook_name) if hook_name else None
    if not callable(hook):
        return ''
    if hook_name == 'project_ai_resolve':
        from clacoto.clacoto.clacoto_alias import clacoto_alias_warn
        clacoto_alias_warn('project_ai_resolve', 'clacoto_resolve', 'function')
    try:
        return str(hook(name) or '')
    except Exception as exc:  # noqa: BLE001 — a broken hook does not cancel the hint
        print(f'⚠ clacoto_resolve: {exc}', file=sys.stderr)
        return ''


def _project_tools_init_cmd(root: Path, rest: list) -> int:
    """`init [--root .]`: its own flags do not argue with the dispatcher's; no name given — the shared one."""
    ap = argparse.ArgumentParser(
        prog='project_tools init',
        description='Bring up the project tools: the search class, an example, the configs. '
                    'Idempotent: existing files are not overwritten.')
    ap.add_argument('--root', default=str(root))
    ns = ap.parse_args(rest)
    print(project_tools_init_text(project_tools_init(ns.root)))
    try:                                    # the registry is machine state, not a scaffold file
        from clacoto.project.project_registry import project_registry_register  # noqa: PLC0415
        project_registry_register(ns.root)
    except Exception:                       # noqa: BLE001 — init succeeded; the row comes on a session
        pass
    print('done: cct list; check with — cct hello_world && pytest .', file=sys.stderr)
    return 0


def _project_migrate_layout_rules(root) -> list:
    """Layout rules for this root: the general ones plus by-path calls of the retired entry point."""
    return _project_migrate_cct_entry_rules(root) + _PROJECT_MIGRATE_LAYOUT_RULES


def _project_migrate_cct_entry_rules(root) -> list:
    """Absolute calls of the retired entry point, bound to the portable root.

    `<root>/.clacoto/bin/cct …` → `cd <root> && cct …` — the line stays runnable;
    any other `<path>/.clacoto/bin/cct …` → plain `cct …` (the plugin puts the entry point
    in PATH, a path in front of it is noise), and such lines show in the dry-run diff. The
    relative form (`.clacoto/bin/cct` with no path before the dot) the rule leaves alone —
    a general rule below handles it.
    """
    base = str(Path(root)).rstrip('/')

    def sub(m):
        head = m.group(0)[: -len('.clacoto/bin/cct')].rstrip('/')
        return f'cd {base} && cct' if base and head == base else 'cct'

    return [(_PROJECT_MIGRATE_CCT_ENTRY, sub)]


def _project_migrate_sub_plan(root, compat_link: bool = False) -> list[tuple]:
    """The move of the layer folder into `.clacoto/core/` — from its former place: out of `py_modules/`
    in one step (the old rules' rewrite plus the new one), out of `clacoto/` — with the new one only.
    The former folder's compat symlink is a trace of the move: without `--compat-link` it is removed,
    with it `clacoto` keeps pointing to the new place.
    """
    plan: list[tuple] = []
    home = CLACOTO_SUBMODULE_HOME
    moved = (root / home).is_dir() and not (root / home).is_symlink()
    src = next((name for name in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
                if (root / name).is_dir() and not (root / name).is_symlink()), '')
    dead = {src} if src else set()              # after mv a symlink to the moved folder is dead
    links = [name for name in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
             if (root / name).is_symlink() and name not in dead]
    rules = (_PROJECT_MIGRATE_SUB_RULES + _PROJECT_MIGRATE_CORE_RULES
             if src == PROJECT_LEGACY_SUBMODULE_DIR else _PROJECT_MIGRATE_CORE_RULES)
    if not src and not links and not _project_migrate_inner_links(root) \
            and not _project_migrate_any_hit(root, rules):
        return []                             # neither old folders nor anything to edit in the texts
    if src and moved:
        plan.append(('core', 'check', f'{home}/ stands next to {src}/ — remove the extra one and retry', ''))
        return plan
    if src:
        plan.append(('core', 'mv', f'git mv {src} {home}', (src, home)))
    if src and not any((root / one).is_file() for one in
                       (PROJECT_TOOLS_FIND_FILE, PROJECT_TOOLS_RESOLVE_FILE, CLACOTO_ENTRY,
                        PROJECT_LEGACY_ENTRY, f'{CLACOTO_LEGACY_DIR}/bin/project_ai')):
        plan.append(('core', 'tools', f'{PROJECT_TOOLS_FIND_FILE} — the project did not have it yet, '
                                      'it is created from the template; no entry point is needed — the plugin gives `cct`', ''))
    if links and not compat_link:
        plan.append(('core', 'unlink', 'the compat symlink of the former folder: ' + ', '.join(links), links))
    inner = _project_migrate_inner_links(root)
    if inner and not compat_link and (src or moved):
        plan.append(('core', 'relink', 'the symlinks inside the project — to the layer\'s new place: '
                     + ', '.join(rel for rel, _ in inner), inner))
    if src or (moved and _project_migrate_any_hit(root, rules)):
        how = ('references to the layer folder in the project texts: py_modules → .clacoto/core'
               if src == PROJECT_LEGACY_SUBMODULE_DIR else
               'references to the layer folder in the project texts: clacoto → .clacoto/core')
        plan.append(('core', 'rewrite', how,
                     'subcore' if src == PROJECT_LEGACY_SUBMODULE_DIR else 'core'))
    if compat_link and (src or moved):
        plan.append(('core', 'linkhome', f'compat symlink {CLACOTO_SUBMODULE_DIR} -> {home} '
                                         '(not in git, in .git/info/exclude)', ''))
    if src and 'report/' not in ((root / CLACOTO_DIR / '.gitignore').read_text(
            encoding='utf-8', errors='replace')
            if (root / CLACOTO_DIR / '.gitignore').is_file() else ''):
        plan.append(('core', 'ignore', f'{CLACOTO_DIR}/.gitignore: report/ — reports stay out of git', ''))
    if src and (root / '.venv').is_dir():
        plan.append(('core', 'note', 'the insides of .venv (shebangs, activate) may have kept '
                                     'the old path — if something in the venv fails, recreate it', ''))
    return plan


def _project_migrate_inner_links(root) -> list[tuple]:
    """The project's symlinks that run through the former layer folder: `[(path, new target)]`.

    For example `.claude/docs-common -> ../py_modules/docs`: once the folder is removed it dies.
    The root compat symlinks are a separate step; we do not go inside the layer or `.venv`.
    """
    old, out = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR), []
    skip = {'.git', '.venv', 'node_modules', 'worktrees', '__pycache__', 'core', *old}
    for base, dirs, files in os.walk(root):
        for name in dirs + files:
            link = Path(base) / name
            if not link.is_symlink() or Path(base) == Path(root):
                continue
            target = link.readlink()
            if target.is_absolute():
                continue
            at = os.path.relpath(os.path.normpath(Path(base) / target), root)
            head, _, tail = at.partition('/')
            if head in old:
                new = os.path.relpath(Path(root) / CLACOTO_SUBMODULE_HOME / tail, base)
                out.append((os.path.relpath(link, root), new))
        dirs[:] = [d for d in dirs if d not in skip and not (Path(base) / d).is_symlink()]
    return sorted(out)


def _project_migrate_tracked(root, rel: str) -> list[str]:
    """The path if git tracks it (otherwise empty): untracked files are not put in the index."""
    import subprocess

    return subprocess.run(['git', '-C', str(root), 'ls-files', '--', rel],
                          capture_output=True, text=True).stdout.split('\n')[:-1]


def _project_migrate_touched_real(root, paths: list) -> list:
    """Of the paths the move touched — those where git really sees a change.

    A step may have run in vain (the rule fired but the text stayed the same) — such a file
    must not go into the commit command. A directory counts as changed if git shows anything inside it.
    """
    import subprocess

    names = list(dict.fromkeys(paths))
    git_status = ''
    for i in range(0, len(names), 40):          # as pathspecs, in portions — not to bloat the command
        shown = subprocess.run(['git', '-C', str(root), 'status', '--porcelain', '--']
                               + names[i:i + 40], capture_output=True, text=True).stdout
        git_status += shown
    entries = [ln[3:].split(' -> ')[-1].strip('"')          # XY + a space, then the path (`R old -> new`)
               for ln in git_status.splitlines() if ln.strip()]
    return [p for p in names
            if any(e == p or e.startswith(p + '/') or p.startswith(e + '/') for e in entries)]


def _project_migrate_any_hit(root, rules) -> bool:
    """Whether some line of the project texts is one the rules change: by it they decide whether a
    rewrite step is needed for a project that already moved (otherwise the plan never empties)."""
    for rel in _project_migrate_texts(root):
        _text, diffs = _project_migrate_rewritten(root / rel, rules, root)
        if diffs:
            return True
    return False


def _project_migrate_layout_plan(root, from_src: bool) -> list[tuple]:
    plan: list[tuple] = []
    fresh = root / CLACOTO_DIR
    old_dir, src_dir = root / CLACOTO_LEGACY_DIR, root / PROJECT_LEGACY_TOOLS_DIR
    if not old_dir.is_dir() and not (from_src and src_dir.is_dir()) \
            and not (root / PROJECT_LEGACY_ENTRY).is_file() \
            and not (root / CLACOTO_LEGACY_ENTRY).is_file() \
            and not clacoto_src_leftovers(root):
        # without moves what remains is the name revision in the texts plus the floor/conftest steps:
        # the project is already on `.clacoto/core`, but the addresses are still flat or pytest awaits plumbing
        floor = _project_migrate_floor_rules(root)
        if not any(_project_migrate_file_hits(root / r, _project_migrate_layout_rules(root))
                   for r in _project_migrate_texts(root)) \
                and not (floor and any(_project_migrate_file_hits(root / r, floor)
                                       for r in _project_migrate_texts(root))) \
                and not _project_migrate_any_hit(root, _project_migrate_src_topic_rules(())) \
                and not (_project_tools_pytest_needs_layer(root)
                         and not _project_tools_conftest_layer_has(root)):
            return []
    moved: list[tuple] = []          # where the folders move: the path projection for the other steps
    if old_dir.is_dir():
        if fresh.exists():
            plan.append(('layout', 'check', f'{CLACOTO_DIR}/ stands next to {CLACOTO_LEGACY_DIR}/ — '
                                            f'merge {CLACOTO_LEGACY_DIR}/ into {CLACOTO_DIR}/ and remove it',
                         ''))
        else:
            plan.append(('layout', 'mv', f'git mv {CLACOTO_LEGACY_DIR} {CLACOTO_DIR}',
                         (CLACOTO_LEGACY_DIR, CLACOTO_DIR)))
            moved.append((CLACOTO_LEGACY_DIR, CLACOTO_DIR))
    if from_src and src_dir.is_dir() and not old_dir.is_dir():
        if fresh.exists():
            plan.append(('layout', 'check', f'{CLACOTO_DIR}/ stands next to {PROJECT_LEGACY_TOOLS_DIR}/ — '
                                            'merge by hand and retry', ''))
        else:
            plan.append(('layout', 'mv', f'git mv {PROJECT_LEGACY_TOOLS_DIR} {CLACOTO_DIR}',
                         (PROJECT_LEGACY_TOOLS_DIR, CLACOTO_DIR)))
            moved.append((PROJECT_LEGACY_TOOLS_DIR, CLACOTO_DIR))
    if from_src and src_dir.is_dir() and old_dir.is_dir() and not fresh.exists():
        for entry in sorted(src_dir.iterdir()):
            rel_src = f'{PROJECT_LEGACY_TOOLS_DIR}/{entry.name}'
            rel_dst = f'{CLACOTO_DIR}/{entry.name}'
            if (root / rel_dst).exists():
                plan.append(('layout', 'check', f'{rel_src}: the place to fold into — {rel_dst} already exists', ''))
            else:
                plan.append(('layout', 'mv', f'git mv {rel_src} {rel_dst}', (rel_src, rel_dst)))
                moved.append((rel_src, rel_dst))
    # The move of topics into `src/`: both what lies in `.clacoto/` beyond the layout and what the
    # folder moves above will bring in — as a second step after the folders' `git mv`.
    src_moves = _project_migrate_src_moves(root, moved)
    for rel_src, rel_dst in src_moves:
        if (root / rel_dst).exists():
            plan.append(('layout', 'check', f'{rel_dst} already exists and {rel_src} belongs there too: '
                                           'merge by hand and retry', ''))
            continue
        plan.append(('layout', 'mv', f'git mv {rel_src} {rel_dst}', (rel_src, rel_dst)))
        moved.append((rel_src, rel_dst))
    if moved:
        ignore = root / CLACOTO_DIR / '.gitignore'
        if 'report/' not in (ignore.read_text(encoding='utf-8', errors='replace')
                             if ignore.is_file() else ''):
            plan.append(('layout', 'ignore', f'{CLACOTO_DIR}/.gitignore: report/ — reports stay out of git', ''))
    for rel_now, rel_new in _project_migrate_renames(root, moved):
        plan.append(('layout', 'mv', f'git mv {rel_now} {rel_new}', (rel_now, rel_new)))
    bin_dir = root / CLACOTO_DIR / 'bin'          # the retired project entry point — `git rm -r`
    bin_rm = False
    if bin_dir.is_dir():
        extra = sorted(n for n in os.listdir(bin_dir) if n not in ('cct', '__pycache__'))
        if extra or _project_migrate_entry_kind(root) == 'edited':
            plan.append(('layout', 'check', f'{CLACOTO_DIR}/bin/ — the entry point is retired, but there '
                                 + ('`cct` was edited by hand' if not extra else
                                    'not only `cct`') + (f': {", ".join(extra)}' if extra else '')
                                 + ' — remove it yourself: the plugin\'s `cct` works, and spread its '
                                   'PYTHONPATH paths over `.env` or the plumbing', ''))
        else:
            plan.append(('layout', 'binrm', f'git rm -r {CLACOTO_DIR}/bin — the entry point is retired, '
                                           'the plugin\'s `cct` works', f'{CLACOTO_DIR}/bin'))
            bin_rm = True
    for rel in (f'{CLACOTO_LEGACY_DIR}/bin/project_ai', PROJECT_LEGACY_ENTRY):
        if (root / rel).is_file():
            rel = _project_migrate_proj(rel, moved)
            if bin_rm and rel.startswith(f'{CLACOTO_DIR}/bin/'):
                break                             # binrm carries it away with the same `git rm -r`
            if _project_migrate_entry_kind(root, rel) == 'edited':
                plan.append(('layout', 'check', f'{rel} was edited by hand — remove it yourself: the '
                                               'plugin\'s `cct` works, and spread its PYTHONPATH paths '
                                               'over `.env` or the plumbing', ''))
            else:
                plan.append(('layout', 'rm', f'git rm {rel} — the entry point is retired, the plugin\'s '
                                            '`cct` works', rel))
            break
    if any(_project_migrate_file_hits(root / r, _project_migrate_layout_rules(root))
           for r in _project_migrate_texts(root)):
        plan.append(('layout', 'rewrite', 'former-layout names and paths in the project texts', 'layout'))
    src_names = {rel_src.rsplit('/', 1)[-1] for rel_src, _ in src_moves}
    src_rules = _project_migrate_src_topic_rules(src_names)
    if src_rules and any(_project_migrate_file_hits(root / r, src_rules)
                         for r in _project_migrate_texts(root)):
        plan.append(('layout', 'rewrite', f'paths to project topics: {CLACOTO_DIR}/<topic> → '
                                          f'{CLACOTO_TOOLS_DIR}/<topic>', ('src', src_names)))
    for file, rel, old, _ in _project_tools_migrate_edits(root):
        if file.is_file() and old in file.read_text(encoding='utf-8', errors='replace'):
            plan.append(('layout', 'edit', f'{rel}: the tools path becomes {CLACOTO_DIR}', rel))
    if src_moves and _project_migrate_conftest_src_pending(root):
        plan.append(('layout', 'conftestsrc',
                     f'conftest.py: {CLACOTO_TOOLS_DIR} — into the path list', ''))
    floor = _project_migrate_floor_rules(root)
    if floor and any(_project_migrate_file_hits(root / r, floor)
                     for r in _project_migrate_texts(root)):
        plan.append(('layout', 'rewrite', 'the layout floor addresses in the project texts', 'floor'))
    if _project_tools_pytest_needs_layer(root) and not _project_tools_conftest_layer_has(root):
        plan.append(('layout', 'conftest',
                     'conftest.py: import clacoto_tools.path — pytest sees the layer floors', ''))
    if src_moves and _project_migrate_pytest_path_pending(root):
        plan.append(('layout', 'pytestpath',
                     f'pytest-ini: {CLACOTO_DIR} in pythonpath becomes {CLACOTO_TOOLS_DIR}', ''))
    if src_moves:
        plan.append(('layout', 'rootsfix',
                     f'{CLACOTO_TOOLS_DIR} is one level deeper — root computation in the moved .py files',
                     ''))
    tests_moves, tests_notes = _project_migrate_test_moves(root, moved)
    tests_names = {rel_src.split('/')[1] for rel_src, _ in tests_moves}
    if tests_moves:
        moved += tests_moves
    for rel_src, rel_dst in tests_moves:
        plan.append(('layout', 'testmv', f'git mv {rel_src} {rel_dst}', (rel_src, rel_dst)))
    for note in tests_notes:
        plan.append(('layout', 'suggest', note, ''))
    if tests_names:
        rules = tests_rules(tests_names)
        if any(_project_migrate_file_hits(root / r, rules)
               for r in _project_migrate_texts(root)):
            plan.append(('layout', 'rewrite', 'paths to topic tests: tests/<topic> → '
                                              f'{CLACOTO_TOOLS_DIR}/<topic>', ('tests', tests_names)))
    tools_tests = bool(tests_moves) or _project_migrate_tests_reach_tools(root, moved)
    if _project_migrate_pytest_testpaths_pending(root, tools_tests):
        plan.append(('layout', 'testpaths',
                     f'pytest-ini: testpaths — {CLACOTO_TOOLS_DIR} into the test collection list', ''))
    if not any(k == 'check' for _, k, _, _ in plan):
        have, fresh = project_tools_claude_state(root)
        if have and not fresh:                 # the section exists — refresh its paths; absent — do not add it
            plan.append(('layout', 'claude', 'CLAUDE.md: the tools section — per the new template', ''))
    return plan


def _project_migrate_src_kept(name: str) -> bool:
    """A `.clacoto/` name that does not move into `tools/`: layout folders and dot files.

    `bin` is deliberately absent here: the entry point is retired, `binrm` removes it, not the move.
    """
    return name in {CLACOTO_CORE_NAME, CLACOTO_TOOLS_NAME,
                    *CLACOTO_ARTIFACT_DIRS} or name.startswith('.')


def _project_migrate_src_moves(root, moved: list[tuple]) -> list[tuple]:
    """Who lands directly in `.clacoto/` after the folder moves and must leave for `src/`.

    These are the children of `.clacoto/` beyond the layout (topics, files) plus the children of
    folders the plan already moves whole (`project_ai/`, `src/`): for them the move is a second step
    after the folder `git mv`. Names the layout keeps (`bin`, `core`, `src`, reports, dot files)
    never move.
    """
    names = set(clacoto_src_leftovers(root))
    for src, dst in moved:
        if dst == CLACOTO_DIR and (root / src).is_dir():
            try:
                names.update(n for n in os.listdir(root / src) if not _project_migrate_src_kept(n))
            except OSError:
                pass
    try:
        names.update(n for n in os.listdir(root / CLACOTO_DIR)
                     if not _project_migrate_src_kept(n))
    except OSError:
        pass
    names.discard('bin')                          # the entry point: binrm removes it, not the move
    moves = sorted((f'{CLACOTO_DIR}/{n}', f'{CLACOTO_TOOLS_DIR}/{n}')
                   for n in names if n != 'src')
    if 'src' in names:                            # the intermediate layout: src's children go to tools
        try:
            kids = [n for n in os.listdir(root / CLACOTO_SRC_LEGACY_DIR)
                    if not n.startswith('.')]
        except OSError:
            kids = []
        moves += sorted((f'{CLACOTO_SRC_LEGACY_DIR}/{n}', f'{CLACOTO_TOOLS_DIR}/{n}') for n in kids)
    return moves


def _project_migrate_src_topic_rules(names) -> list:
    """Topic path rules: `.clacoto/<topic>` → `.clacoto/tools/<topic>` — over the move's names.

    `core`, `tools`, `report` and dot files never end up in the list (the names come from the
    moves), and `.clacoto/tools/…` matches no rule: after `.clacoto/` there stands `tools`, not a
    topic — the rewrite is idempotent on its own.

    Next comes a bare-root reference: `ROOT / '.clacoto'` at the end of an expression (tests and
    plumbing that compare the list of roots) looks into an empty folder after topics move;
    `Path('.clacoto')` and `os.path.join(…, '.clacoto')` match no rule — they have no join
    operator, and `'.clacoto',` inside a tuple is edited by the conftestsrc step.
    """
    root_ref = (re.compile(r'([\w)\]])[ ]*/[ ]*([\'"])' + re.escape(CLACOTO_DIR)
                           + r'\2[ ]*([\]\)])'),
                r'\1 / \2' + CLACOTO_DIR + r'\2 / \2' + CLACOTO_TOOLS_NAME + r'\2\3')
    return [(re.compile(r'(?<![\w.-])' + re.escape(CLACOTO_DIR + '/') + re.escape(n)
                        + r'(?![\w-])'), f'{CLACOTO_TOOLS_DIR}/{n}') for n in sorted(names)] + [root_ref]


def _project_migrate_test_moves(root, moved: list[tuple]) -> tuple[list, list]:
    """The move of topic tests: `tests/<topic>_/` → `.clacoto/tools/<topic>_/`, where it is safe.

    Safe means: the topic lies (or will move here) in `tools/`, the test folder holds no filled
    `conftest.py` — its fixtures would be lost for other tests on the move — and there is no name
    collision in place. Only test files, renamed to `<module>_test.py`, move; everything else
    (plumbing, fixtures) the move leaves alone and lists. Empty and dead folders are a proposal
    (`suggest`): the move never removes tests.

    Returns:
        tuple: ([(from, to)], [proposal and listing lines]).
    """
    tests_dir = root / 'tests'
    if not tests_dir.is_dir():
        return [], []
    tools_dir = root / CLACOTO_TOOLS_DIR
    topics = {d.name for d in tools_dir.glob('*_') if d.is_dir()} if tools_dir.is_dir() else set()
    topics |= {rel_dst.split('/')[2] for _, rel_dst in moved
               if rel_dst.startswith(f'{CLACOTO_TOOLS_DIR}/') and rel_dst.count('/') == 2}
    moves, notes = [], []
    for topic_dir in sorted(tests_dir.glob('*_')):
        if not topic_dir.is_dir():
            continue
        ns = topic_dir.name
        tracked = [r for r in _project_migrate_tracked(root, f'tests/{ns}')
                   if r.endswith('.py') and '__pycache__' not in r]
        if not tracked:
            notes.append(f'tests/{ns}/ — nothing is listed under the tests (empty or cache only): '
                         'remove it if you do not need it')
            continue
        tests = [r for r in tracked if r.endswith('_test.py') or '/test_' in r]
        if not tests:
            notes.append(f'tests/{ns}/ — no test files, only {", ".join(tracked)}: '
                         'check whether the folder is dead')
            continue
        if ns not in topics:
            notes.append(f'tests/{ns}/ — the topic has no tools in {CLACOTO_TOOLS_DIR}/, '
                         'the tests stay: ' + ', '.join(tests))
            continue
        conftest = topic_dir / 'conftest.py'
        if conftest.is_file() and conftest.read_text(encoding='utf-8',
                                                     errors='replace').strip():
            notes.append(f'tests/{ns}/conftest.py with content — the tests do not move '
                         f'(the fixtures would be lost): {", ".join(tests)}')
            continue
        blockers = [rel for rel in tracked if rel not in tests
                    and rel.split('/')[-1] not in ('conftest.py', '__init__.py')]
        for rel in tests:
            name = rel.split('/')[-1]
            dst_name = name if name.endswith('_test.py') else name[5:-3] + '_test.py'
            dst = f'{CLACOTO_TOOLS_DIR}/{ns}/{dst_name}'
            if (root / dst).exists():
                blockers.append(f'{rel} — {dst} already lies in place')
                continue
            moves.append((rel, dst))
        if blockers:
            notes.append(f'tests/{ns}/ — does not move: ' + '; '.join(blockers))
            moves = [m for m in moves if m[0].rsplit('/', 1)[0] != f'tests/{ns}']
    return moves, notes


def _project_migrate_step_rules(root, arg) -> list:
    """The rule set of a rewrite step: by set label, by floor, or by the names of moved topics."""
    if arg == 'floor':
        return _project_migrate_floor_rules(root)
    if isinstance(arg, tuple) and arg and arg[0] == 'src':
        return _project_migrate_src_topic_rules(arg[1])
    if isinstance(arg, tuple) and arg and arg[0] == 'tests':
        return tests_rules(arg[1])
    return _project_migrate_rules(arg, root)


def _project_migrate_entry_kind(root, rel: str = CLACOTO_ENTRY) -> str:
    """The project's entry point — templated or hand-edited: only a templated one is removed in silence.

    Apart from comparing with the template there is no way to tell a PYTHONPATH edit (the move
    refreshes it itself) from a line of its own in the rest of the body: if all the code matches
    except the `PYTHONPATH` lines, the file is templated (comments and blank lines drift between
    versions and do not count); otherwise the project shaped the entry point to itself, and the
    move will not overwrite it in silence.
    """
    file = root / rel
    if not file.is_file():
        return 'template'
    try:
        have = file.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError):
        return 'edited'

    def code(text):                       # runnable lines; PYTHONPATH and the ROOT computation are versioned
        return [one for one in text.split('\n')
                if one.strip() and not one.lstrip().startswith('#')
                and 'PYTHONPATH' not in one and 'BASH_SOURCE' not in one]

    tmpl = _project_tools_template_bytes('bin.sh.tmpl').decode('utf-8')
    return 'template' if code(have) == code(tmpl) else 'edited'


def _project_migrate_core_tools(root) -> list:
    """A core-only project after the layer folder move: `tools/clacoto_/` with search.

    The owner asks for the same: moving the layer into `.clacoto/core/` creates the search
    declaration in the project — otherwise there is nothing to search the moved layer with.
    No entry point is created: the plugin puts `cct` in PATH. Exactly the declaration with the
    package plumbing is created — leaving the `hello_` example, `.env` and the `CLAUDE.md`
    section alone: the project does not have them, and the move has no right to impose them.
    An existing file stays as it is.
    """
    created = []
    for rel, template in ((PROJECT_TOOLS_FIND_FILE, 'find.py.tmpl'),
                          (f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/__init__.py', None)):
        file = root / rel
        if file.exists():
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('' if template is None
                        else _project_tools_template_bytes(template).decode('utf-8'),
                        encoding='utf-8')
        created.append(rel)
    return created


def _project_migrate_pytest_path_pending(root) -> bool:
    """In the pytest ini `pythonpath` names `.clacoto` as a bare token: after the move the topics have nothing there.

    Bare means the former layout (the topics lay in `.clacoto/`); `.clacoto/core` and
    `.clacoto/tools` do not match: a `/` after them gets in the token's way.
    """
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if file.is_file() and re.search(
                r'(?m)^\s*pythonpath\b[^\n]*(?<![\w./-])\.clacoto(?![\w./-])',
                file.read_text(encoding='utf-8', errors='replace')):
            return True
    return False


def _project_migrate_pytest_path(root) -> list:
    """Replace a bare `.clacoto` in the `pythonpath` line with the tools directory; the edited files.

    Only the tools-directory token is edited: the line's other addresses are foreign, the move
    leaves them alone. Idempotent: `.clacoto/tools` no longer matches the pattern.
    """
    changed = []
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if not file.is_file():
            continue
        text = file.read_text(encoding='utf-8', errors='replace')

        def fix(m):
            return m.group(1) + re.sub(r'(?<![\w./-])' + re.escape(CLACOTO_DIR) + r'(?![\w./-])',
                                       CLACOTO_TOOLS_DIR, m.group(2))

        new = re.sub(r'(?m)^(\s*pythonpath\b[ \t]*=[ \t]*)(.*)$', fix, text)
        if new != text:
            file.write_text(new, encoding='utf-8')
            changed.append(name)
    return changed


def _project_migrate_has_tests(path: Path) -> bool:
    """Whether the directory holds a test file (the layer's standard — `*_test.py` / `test_*.py`)."""
    if not path.is_dir():
        return False
    return any(f.suffix == '.py' and (f.stem.endswith('_test') or f.stem.startswith('test_'))
               for f in path.rglob('*.py') if '__pycache__' not in f.parts)


def _project_migrate_tests_reach_tools(root, moved: list[tuple]) -> bool:
    """Whether a test file reaches the tools directory: the plan is not applied yet, the path is
    projected into the coordinates after the moves — a topic in `src/` with a test beside it is a
    test in `tools`, even when the folder itself moves in two hops."""
    for src, _dst in moved:
        base = root / src
        if not base.is_dir() or src.startswith(f'{CLACOTO_TOOLS_DIR}/'):
            continue
        for file in base.rglob('*.py'):
            if '__pycache__' not in file.parts and (file.stem.endswith('_test')
                                                    or file.stem.startswith('test_')):
                if _project_migrate_proj(str(file.relative_to(root)),
                                         moved).startswith(f'{CLACOTO_TOOLS_DIR}/'):
                    return True
    return False


def _project_migrate_testpaths_span(text: str, section: str, toml: bool):
    """`(line numbers of the start and the end, tokens)` of the `testpaths` key in the section; None — no such key.

    The value may span several lines: in ini an indented continuation, in toml an array closed
    not on the first line. The tokens are as pytest sees them.
    """
    lines = text.splitlines(keepends=True)
    in_section = False
    for i, line in enumerate(lines):
        head = line.strip()
        if head.startswith('['):
            in_section = head == section
            continue
        if not in_section:
            continue
        m = re.match(r'[ \t]*testpaths[ \t]*=', line)
        if not m:
            continue
        j, value = i, line[m.end():]
        if toml:
            while value.count('[') > value.count(']') and j + 1 < len(lines):
                j += 1
                value += lines[j]
            tokens = [a or b for a, b in re.findall(r'"([^"]*)"|\'([^\']*)\'', value)]
        else:
            while j + 1 < len(lines) and re.match(r'[ \t]+\S', lines[j + 1]):
                j += 1
                value += lines[j]
            tokens = [t for t in re.split(r'[,\s]+', value.strip()) if t]
        return i, j, tokens
    return None


def _project_migrate_testpaths_fix(root, tokens: list, tools_tests: bool | None = None) -> list:
    """The testpaths tokens anew; an empty list means no edit.

    We append `tools` when it holds tests (`tools_tests` — the same question answered before the
    move, while the tests still lay at the former addresses); the tokens of the former layouts
    (`.clacoto`, `.clacoto/src`, `project_ai`, `src`) become the tools directory — the topics
    moved out of there; `tests` is kept while it still has tests. The other tokens are foreign,
    the move leaves them alone. Idempotent: a form with `tools` does not match.
    """
    if CLACOTO_TOOLS_DIR in [t.strip('/').replace('\\', '/') for t in tokens]:
        return []
    legacy = (CLACOTO_DIR, CLACOTO_SRC_LEGACY_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR)
    out: list = []
    mapped = False
    for token in tokens:
        norm = token.strip('/').replace('\\', '/')
        if norm in legacy:
            mapped = True
            continue
        if norm == 'tests' and not _project_migrate_has_tests(Path(root) / norm):
            continue
        out.append(token)
    has = (_project_migrate_has_tests(Path(root) / CLACOTO_TOOLS_DIR)
           if tools_tests is None else tools_tests)
    if not mapped and not has:
        return []
    return out + [CLACOTO_TOOLS_DIR]


def _project_migrate_pytest_testpaths_pending(root, tools_tests: bool = False) -> bool:
    """Whether there is a pytest config with `testpaths` where the topics directory is worth adding after the move.

    `tools_tests` — whether the tools directory will hold tests after the move: a dry run asks
    the plan (the topics with tests are still at the former addresses), apply checks on its own.
    """
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if not file.is_file():
            continue
        span = _project_migrate_testpaths_span(
            file.read_text(encoding='utf-8', errors='replace'),
            _PYTEST_INI_SECTIONS[name], name == 'pyproject.toml')
        if span and _project_migrate_testpaths_fix(root, span[2], tools_tests):
            return True
    return False


def _project_migrate_pytest_testpaths(root) -> list:
    """Append to the pytest configs' `testpaths`: the topics with tests moved into the tools directory.

    No config or no `testpaths` in it — pytest walks from the root anyway, no edit is needed.
    Returns the changed files.
    """
    changed = []
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if not file.is_file():
            continue
        toml = name == 'pyproject.toml'
        text = file.read_text(encoding='utf-8', errors='replace')
        span = _project_migrate_testpaths_span(text, _PYTEST_INI_SECTIONS[name], toml)
        if not span:
            continue
        start, end, tokens = span
        fixed = _project_migrate_testpaths_fix(root, tokens)
        if not fixed:
            continue
        lines = text.splitlines(keepends=True)
        indent = re.match(r'[ \t]*', lines[start])[0]
        value = ('[' + ', '.join(f'"{t}"' for t in fixed) + ']') if toml else ' '.join(fixed)
        lines[start:end + 1] = [f'{indent}testpaths = {value}\n']
        new = ''.join(lines)
        if not text.endswith('\n'):
            new = new.rstrip('\n')              # a file with no trailing newline stays that way
        if new != text:
            file.write_text(new, encoding='utf-8')
            changed.append(name)
    return changed


def _project_migrate_conftest_src_pending(root) -> bool:
    """In the conftest `.clacoto` stands as an element of a path list and `src` is not beside it: the move requires adding it."""
    conftest = Path(root) / 'conftest.py'
    if not conftest.is_file():
        return False
    text = conftest.read_text(encoding='utf-8', errors='replace')
    if re.search(r"\.clacoto['\"]\s*/\s*['\"](?:tools|src)['\"]", text):
        return False                    # the tools path is already there (or rewrite edits it)
    return bool(CONFTEST_SRC_RX.search(text)
                or re.search(r"\b\w+\s*/\s*['\"]src['\"]", text))


def _project_migrate_conftest_src(root) -> str:
    """Add the `tools` directory to the conftest right after `.clacoto`, keeping the precedence order.

    The loop inserts with `insert(0)`: the element that comes later in the list ends up at the
    head of `sys.path`. `tools` goes after `.clacoto` — so in the path it precedes the tail of
    the former layout, the same precedence that `clacoto_tool_dirs` defines.
    """
    conftest = Path(root) / 'conftest.py'
    text = conftest.read_text(encoding='utf-8', errors='replace')
    new = CONFTEST_SRC_RX.sub(lambda m: f"{m.group(0)}, {m.group(0)} / '"
                                        f"{CLACOTO_TOOLS_NAME}'", text)
    if new == text:
        return 'skipped'
    conftest.write_text(new, encoding='utf-8')
    return 'appended'


def _project_migrate_roots_fix(root) -> tuple:
    """The moved .py files got one level deeper: an edit to how they compute the project root.

    `parents[N]` and `.parent` chains that reached `.clacoto/` or the root before the move now
    come up one hop short — we add it, keeping the former referent. More complex forms
    (`os.path.dirname`, `parents` of a computed path) are left alone: we show them as file:line —
    let a person check them.

    Returns:
        tuple: (the list of edited paths, warnings `file:line — …`).
    """
    changed, warns = [], []
    for rel in _project_migrate_texts(root):
        if not rel.startswith(f'{CLACOTO_TOOLS_DIR}/') or not rel.endswith('.py'):
            continue
        file = root / rel
        try:
            text = file.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        lines = text.split('\n')
        touched = False

        def bump(m):                       # one level above its directory — shift by one hop
            chain, n = m.group(1), m.group(2)
            depth = chain.count('.parent') + int(n or 0)
            if n is not None:
                return m.group(0) if depth < 1 else (
                    f'Path(__file__){chain}.parents[{int(n) + 1}]')
            return m.group(0) if depth < 2 else f'Path(__file__){chain}.parent'

        for i, line in enumerate(lines):
            if '__file__' not in line or line.lstrip().startswith('#'):
                continue
            new = ROOTS_SAFE_RX.sub(bump, line)
            if new != line:
                lines[i] = new
                touched = True
            if ('os.path' in line or 'dirname' in line
                    or '.parents[' in line and not any(m.group(2)
                                                      for m in ROOTS_SAFE_RX.finditer(line))):
                warns.append(f'{rel}:{i + 1} — the root is computed by no simple form, check it')
        if touched:
            file.write_text('\n'.join(lines), encoding='utf-8')
            changed.append(rel)
    return changed, warns


def _project_tools_pytest_needs_layer(root) -> bool:
    """The project's pytest ini mentions `.clacoto/core` in `pythonpath`: the tests run in mode c."""
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if file.is_file() and re.search(r'(?m)^\s*pythonpath\b[^\n]*\.clacoto/core',
                                        file.read_text(encoding='utf-8', errors='replace')):
            return True
    return False


def _project_tools_conftest_layer_has(root) -> bool:
    """The root conftest already has the `import clacoto_tools.path` line — no second one."""
    conftest = Path(root) / 'conftest.py'
    if not conftest.is_file():
        return False
    return bool(re.search(r'(?m)^\s*import clacoto_tools\.path\b',
                          conftest.read_text(encoding='utf-8', errors='replace')))


def _project_tools_conftest_layer(root) -> str:
    """Put the layer floors and `import clacoto_tools.path` in the root conftest.

    The floors (`src`, `hooks`, `scripts` under `.clacoto/core`) go before the bootstrap import;
    the import goes after the last line with `sys.path` (the path plumbing must happen before the
    tools bootstrap, and the root already lies in the path — pytest's `pythonpath` puts it there);
    when the file has no `sys.path` — after the header imports. Idempotent: a finished file does
    not change at all.
    """
    conftest = Path(root) / 'conftest.py'
    line = ('import clacoto_tools.path  # noqa: E402,F401  '
            '— the tools bootstrap; the core floors above stay explicit')
    if not conftest.is_file():
        conftest.write_text(
            '"""Layer paths for tests: `pythonpath` in the ini adds the root, '
            'this adds the core floors."""\n'
            'import sys\n'
            'from pathlib import Path\n\n'
            'ROOT = Path(__file__).resolve().parent\n'
            "for _floor in ('src', 'hooks', 'scripts'):\n"
            "    _p = ROOT / '.clacoto' / 'core' / _floor\n"
            '    if _p.is_dir() and str(_p) not in sys.path:\n'
            '        sys.path.insert(0, str(_p))\n\n'
            + line + '\n',
            encoding='utf-8')
        return 'created'
    text = conftest.read_text(encoding='utf-8', errors='replace')
    if _project_tools_conftest_layer_has(root):
        return 'skipped'
    lines = text.split('\n')
    index = max((i for i, one in enumerate(lines)
                 if 'sys.path' in one and not one.lstrip().startswith('#')), default=-1)
    floor_lines = [
        "for _floor in ('src', 'hooks', 'scripts'):",
        "    _p = ROOT / '.clacoto' / 'core' / _floor",
        "    if _p.is_dir() and str(_p) not in sys.path:",
        "        sys.path.insert(0, str(_p))",
    ]
    if index < 0:                               # no sys.path lines — after the header imports
        block = -1
        in_doc = False
        for i, one in enumerate(lines):
            stripped = one.strip()
            if not stripped or stripped.startswith('#'):
                continue
            if stripped[:3] in ('"""', "'''"):
                quote = stripped[:3]
                one_line = stripped.endswith(quote) and stripped.count(quote) == 2
                if not one_line:
                    in_doc = not in_doc
                continue
            if in_doc:
                continue
            if stripped.startswith(('import ', 'from ')):
                block = i
                continue
            break
        index = block
    lines.insert(index + 1, '\n' + '\n'.join(floor_lines) + '\n' + line)
    conftest.write_text('\n'.join(lines), encoding='utf-8')
    return 'appended'


def _project_migrate_floor_map(root) -> dict:
    """How the layer package addresses change from a flat to a floored layout — per the real layout.

    The key is the package's old name, the value the new path from the layer root. The list is
    built by listing the `.clacoto/core/` directories (the plugin floor and the topics), not from
    memory: a new topic is a folder, not an edit to this file. If the package is absent at the new
    place, or the old flat directory still stands in the layer (the submodule is not updated) —
    the name is not in the list: rewriting to a nonexistent address is not allowed.
    `harness_skills` is an exception: as a separate folder it never exists again in the new layer,
    it moved into `skills` at the layer root.
    """
    core = Path(root) / CLACOTO_SUBMODULE_HOME
    if not core.is_dir():
        return {}
    mapping = {}
    # Packages of the new layout: `claude_` moved whole — the hooks into `src/clacoto/hook_/claude_hook`,
    # the launcher into `scripts/claude_plugin`, the sessions stayed in `claude_` (topics `tools/`).
    # Rules with `/` inside the name are more specific than the general ones, so they come first
    # (see the sorting in `_project_migrate_floor_rules`).
    for old_name, new_path in (('claude_/hook', 'src/clacoto/hook_/claude_hook'),
                               ('claude_/plugin', 'scripts/claude_plugin'),
                               ('claude_/claude_ext', 'src/clacoto/claude_/claude_plugin_ext')):
        # the address exists: the package directory or at least its parent floor;
        # rewriting to a nonexistent address is not allowed
        if (core / new_path).is_dir() or (core / new_path).parent.is_dir():
            mapping.setdefault(old_name, new_path)
    for entry in _project_migrate_dirs(core / 'hooks'):
        mapping.setdefault(entry, 'hooks/' + entry)
    for entry in _project_migrate_dirs(core / 'scripts'):
        mapping.setdefault(entry, 'scripts/' + entry)
    for entry in _project_migrate_dirs(core / 'harness'):
        mapping.setdefault(entry, 'harness/' + entry)
    for pkg in _project_migrate_dirs(core / 'src' / 'clacoto'):
        mapping.setdefault(pkg, f'src/clacoto/{pkg}')
    for topic in _project_migrate_dirs(core / 'tools'):
        for pkg in _project_migrate_dirs((core / 'tools') / topic):
            mapping.setdefault(pkg, f'tools/{topic}/{pkg}')
    if (core / 'skills').is_dir():
        mapping.setdefault('harness_skills', 'skills')
    # The plugin floors of this layer: `plugins/<name>/harness/<package>` — they migrate with the layer.
    for plugin in _project_migrate_dirs(core / 'plugins'):
        for pkg in _project_migrate_dirs((core / 'plugins') / plugin / 'harness'):
            mapping.setdefault(pkg, f'plugins/{plugin}/harness/{pkg}')
    return {name: target for name, target in mapping.items()
            if name not in ('harness', 'plugin', 'tools') and not (core / name).is_dir()}


def _project_migrate_dirs(base) -> list[str]:
    """The non-utility subdirectories of a directory (names): no hidden ones, no `__pycache__`."""
    try:
        with os.scandir(base) as it:
            return sorted(e.name for e in it
                          if e.is_dir() and not e.name.startswith(('__', '.')))
    except OSError:
        return []


def _project_migrate_floor_rules(root) -> list:
    """Floor rules for the project texts: `.clacoto/core/<package>` → `.clacoto/core/<floor>/<package>`."""
    # The specific rules (with `/` in the name) come before the general ones: otherwise the short
    # `claude_` would eat the prefix of `claude_/hook` before the long one gets a turn.
    # A rule with `/` inside the name also catches a file at the new place (`claude_/claude_ext.py`),
    # so a dot is allowed before it; a general name does not merge with a dot.
    return [(re.compile(r'(?<=\.clacoto/core/)' + re.escape(name)
                        + (r'(?![\w-])' if '/' in name else r'(?![\w.-])')), target)
            for name, target in sorted(_project_migrate_floor_map(root).items(),
                                       key=lambda item: (-len(item[0]), item[0]))]


def _project_migrate_sub_paths(root) -> list[str]:
    """The submodule paths from `.gitmodules`: the move leaves their insides alone."""
    file = root / '.gitmodules'
    if not file.is_file():
        return []
    return re.findall(r'(?m)^\s*path\s*=\s*(.+?)\s*$',
                      file.read_text(encoding='utf-8', errors='replace'))


def _project_migrate_proj(rel: str, moved: list[tuple]) -> str:
    """What a path will be called after the folder moves already in the plan.

    Moves happen in several hops (`project_ai/` → `.clacoto/` → `.clacoto/src/`)
    → `.clacoto/tools/`),
    therefore the projection is applied while the path keeps changing: each step takes it deeper,
    so the loop does not run away.
    """
    for _ in range(len(moved) + 1):
        for src, dst in sorted(moved, key=lambda p: -len(p[0])):
            if rel == src or rel.startswith(src + '/'):
                rel = dst + rel[len(src):]
                break
        else:
            break
    return rel


def _project_migrate_renames(root, moved: list[tuple]) -> list[tuple]:
    """`project_ai_/` directories and `project_ai_*.py` files in tool folders: (becomes from, becomes to).

    The plan is built before the folder moves, so paths are projected into the coordinates after
    them: apply moves the folder first, these moves go over addresses that are already new.
    """
    dirs, files = [], []
    subs = _project_migrate_sub_paths(root)
    for base in (CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR, CLACOTO_DIR):
        base_dir = root / base
        if not base_dir.is_dir():
            continue
        for dir in sorted(base_dir.rglob('project_ai_')):
            if dir.is_dir():
                rel = str(dir.relative_to(root))
                if any(rel == sp or rel.startswith(sp + '/') for sp in subs):
                    continue                      # a submodule's insides are not ours
                dirs.append((rel, rel[:len(rel) - len('project_ai_')] + PROJECT_TOOLS_NS))
        for file in sorted(base_dir.rglob('project_ai_*.py')):
            if file.is_dir():
                continue
            rel = str(file.relative_to(root))
            if any(rel.startswith(sp + '/') for sp in subs):
                continue
            for src, dst in dirs:                     # a directory move outranks a file rename
                if rel.startswith(src + '/'):
                    rel = dst + '/' + rel[len(src) + 1:]
            name = rel.rsplit('/', 1)[-1]
            if name.startswith('project_ai_'):
                files.append((rel, rel[:rel.rfind('project_ai_')] + PROJECT_TOOLS_NS
                              + name[len('project_ai_'):]))
    pairs = [(a, b) for a, b in dirs if a != b] + [(a, b) for a, b in files if a != b]
    return list(dict.fromkeys((_project_migrate_proj(a, moved), _project_migrate_proj(b, moved))
                              for a, b in pairs if _project_migrate_proj(a, moved)
                              != _project_migrate_proj(b, moved)))


def _project_migrate_guard(root, plan) -> tuple[list, list]:
    """Refusals and warnings before applying: merge/rebase, a staged index, submodule cleanliness."""
    import subprocess

    refusals, warnings = [], []
    top = subprocess.run(['git', '-C', str(root), 'rev-parse', '--absolute-git-dir'],
                         capture_output=True, text=True)
    if top.returncode != 0:
        warnings.append('this is not a git tree: the move will go by moving without git — commit by hand')
        return refusals, warnings
    gitdir = Path(top.stdout.strip())
    for marker, name in (('MERGE_HEAD', 'a merge'), ('rebase-merge', 'a rebase'),
                         ('rebase-apply', 'a rebase'), ('CHERRY_PICK_HEAD', 'a cherry-pick')):
        if (gitdir / marker).exists():
            refusals.append(f'the repository is in {name} ({marker}) — finish or abort it and retry')
    staged = subprocess.run(['git', '-C', str(root), 'diff', '--cached', '--quiet'],
                            capture_output=True)
    if staged.returncode == 1:
        refusals.append('the index already holds staged edits — commit them or run '
                        '`git restore --staged`, then retry')
    worktrees = subprocess.run(['git', '-C', str(root), 'worktree', 'list', '--porcelain'],
                               capture_output=True, text=True).stdout.splitlines()
    paths = [line[len('worktree '):] for line in worktrees if line.startswith('worktree ')]
    if len(paths) > 1:
        warnings.append('the repository has linked worktrees — the folders move there only after '
                        'the branch is updated: ' + ', '.join(paths))
    for _, kind, _, arg in plan:
        if kind == 'mv' and isinstance(arg, tuple) and arg[0] in (PROJECT_LEGACY_SUBMODULE_DIR,
                                                                  CLACOTO_SUBMODULE_DIR):
            refusals += _project_migrate_submodule_guard(root / arg[0])   # the move touches the gitlink
    return refusals, warnings


def _project_migrate_submodule_guard(sub) -> list[str]:
    """The submodule's insides must be clean and pushed: the move touches the gitlink."""
    import subprocess

    refusals = []
    if not (sub / '.git').exists():
        return [f'{sub.name}/ does not look like a git checkout — move the submodule by hand']
    dirty = subprocess.run(['git', '-C', str(sub), 'status', '--porcelain'],
                           capture_output=True, text=True).stdout.strip()
    if dirty:
        refusals.append(f'{sub.name}/ has uncommitted edits — commit them in the layer '
                        'and update the pointer, then move')
    unpushed = subprocess.run(['git', '-C', str(sub), 'log', '--oneline', 'HEAD',
                               '--not', '--remotes'], capture_output=True, text=True)
    if unpushed.returncode == 0 and unpushed.stdout.strip():
        refusals.append(f'{sub.name}/ has commits not pushed to the remote — push the layer first')
    return refusals


def _project_migrate_state(root) -> dict:
    """What is already dirty before the move: dirty files are not staged but are rewritten honestly."""
    import subprocess

    proc = subprocess.run(['git', '-C', str(root), 'status', '--porcelain=v1', '-z'],
                          capture_output=True, text=True)
    dirty = set()
    if proc.returncode == 0:
        for record in proc.stdout.split('\0'):
            if len(record) > 3 and record[:2] != '??':
                dirty.add(record[3:].split(' -> ')[-1])
    return {'dirty': dirty}


def _project_migrate_stage(root, rel: str) -> None:
    """Stage the move's own file; if the file was dirty, the caller decides."""
    import subprocess

    subprocess.run(['git', '-C', str(root), 'add', '--', rel], capture_output=True)


def _project_migrate_texts(root) -> list[str]:
    """The texts of the move: tracked minus the layer's folders; plus the untracked settings.local. Keys — never."""
    import subprocess

    proc = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], capture_output=True, text=True)
    if proc.returncode == 0:
        rels = [r for r in proc.stdout.split('\0') if r]
    else:
        rels = [str(p.relative_to(root)) for p in root.rglob('*')
                if p.is_file()
                and not ({'.git', '.venv', 'node_modules', '__pycache__'} & set(p.parts))]
    keep = [r for r in rels
            if r.split('/', 1)[0] not in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
            and not r.startswith(f'{CLACOTO_SUBMODULE_HOME}/')   # inside the layer — its edits, not ours
            and not r.startswith(f'{CLACOTO_DIR}/bin/')   # the entry point: it is up for removal, fallbacks must not be edited
            and not r.startswith('bin/')                  # the former entry point — all the more so
            and not re.search(r'(?:^|/)migrations?/.*\.sql$', r)]   # an applied migration is not edited
    extra = '.claude/settings.local.json'
    if (root / extra).is_file() and extra not in keep:
        keep.append(extra)
    # keys are neither touched nor printed; a symlink may lead outside the project
    return [r for r in dict.fromkeys(keep)
            if not r.split('/')[-1].startswith('.env.local') and not (root / r).is_symlink()]


def _project_migrate_untracked(rel: str) -> bool:
    """Edits that cannot reach git at all: local settings."""
    return rel == '.claude/settings.local.json'


def _project_migrate_foreign(line: str, at: int, root: str) -> bool:
    """A name at the `at` position is the tail of a foreign path (`~/…`, `/srv/…` outside the project): that is another folder.

    Two corrections: `/app/…` is the layer's path **inside the container** of this same project, it
    must be edited; `clacoto` in a github/gitlab link is a repository name, not a project folder:
    editing it would rewrite the url of someone else's (or one's own) git server.
    """
    head = re.search(r'[^\s"\'`()\[\]<>=:,;|]*$', line[:at]).group(0)
    if line[at:at + 7] == 'clacoto' and re.search(r'(?:github|gitlab|bitbucket)\.com[/:]', line[:at]):
        return True                             # a repository name in a url is not a layout folder
    if head == '/app' or head.startswith('/app/'):
        return False                            # the inside of this project's container
    if not head.startswith(('~', '/', '$HOME')) or head in ('~', '/'):
        return False
    if line[:at - len(head)].endswith('>'):             # "<root>/…" — the project's place
        return False
    return not head.startswith(root.rstrip('/') + '/') and not line[:at].endswith('://' + head.lstrip('/')) \
        and not re.search(r'https?:' + re.escape(head) + '$', line[:at])


def _project_migrate_rewritten(file, rules, root='') -> tuple[str | None, list[str]]:
    """The file's rewritten text and a line-by-line diff; a binary or a foreign encoding — (None, [])."""
    try:
        text = file.read_bytes().decode('utf-8')       # by bytes: CRLF stays CRLF
    except (OSError, UnicodeDecodeError):
        return None, []
    if '\0' in text:
        return None, []
    lines, diffs = text.split('\n'), []
    for i, line in enumerate(lines, 1):
        new = line
        for rx, rep in rules:
            if callable(rep):
                # a rule with the root in a closure: it sorts foreign paths out itself
                new = rx.sub(rep, new)
                continue
            new = rx.sub(lambda m, rep=rep: m.group(0)
                         if _project_migrate_foreign(m.string, m.start(), str(root))
                         else m.expand(rep), new)
        if new != line:
            lines[i - 1] = new
            diffs += [f'      {file.name}:{i}', f'        − {line.strip()[:320]}',
                      f'        + {new.strip()[:320]}']
    return ('\n'.join(lines) if diffs else None), diffs


def _project_migrate_file_hits(file, rules) -> list[str]:
    """The file's lines the rules would rewrite (for the plan; the file itself is untouched)."""
    text, diffs = _project_migrate_rewritten(Path(file), rules)
    return diffs if text is not None else []


def _project_migrate_rules(arg: str, root=None) -> list:
    """The rule set by step label: the old rewrite, the new one, both in a row, the layout.

    `root` is the move's root: the layout has rules with absolute calls of the retired entry
    point; without a root the set stays general (rule tests, a plan without a project).
    """
    if arg == 'sub':
        return _PROJECT_MIGRATE_SUB_RULES
    if arg == 'core':
        return _PROJECT_MIGRATE_CORE_RULES
    if arg == 'subcore':
        return _PROJECT_MIGRATE_SUB_RULES + _PROJECT_MIGRATE_CORE_RULES
    if arg == 'floor':
        raise ValueError('floor rules depend on the layout — the caller computes them')
    return _project_migrate_layout_rules(root) if root else _PROJECT_MIGRATE_LAYOUT_RULES


def _project_migrate_docker_warning(root) -> list[str]:
    """Running containers whose PYTHONPATH or mounts point at the former layer folder: after the
    move they will see emptiness — we warn if docker is at hand."""
    import shutil
    import subprocess

    if not shutil.which('docker'):
        return []
    try:
        run = subprocess.run(['docker', 'ps', '--format', '{{.ID}}'],
                             capture_output=True, text=True, timeout=20, check=False)
        ids = run.stdout.split()
        if not ids:
            return []
        insp = subprocess.run(['docker', 'inspect', '--format',
                               '{{.Name}}\t{{json .Config.Env}}\t{{json .HostConfig.Binds}}', *ids],
                              capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    marks = [f'/app/{n}' for n in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)]
    marks += [f'PYTHONPATH={n}' for n in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)]
    marks += [str(root / n) for n in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)]
    names = sorted({line.split('\t', 1)[0].lstrip('/') for line in insp.stdout.splitlines()
                    if any(m in line for m in marks)})
    if not names:
        return []
    return ['⚠ running containers keep PYTHONPATH/mounts on the former layer folder — '
            'restart them after the move: ' + ', '.join(names)]


def _project_migrate_rewrite_diffs(root, plan) -> list[str]:
    """For a dry run: which text lines the plan's rewrite steps would change."""
    out = []
    for part, kind, what, arg in plan:
        if kind != 'rewrite':
            continue
        rules = _project_migrate_step_rules(root, arg)
        out.append(f'    the lines “{what}” would change:')
        for rel in _project_migrate_texts(root):
            _text, diffs = _project_migrate_rewritten(root / rel, rules, root)
            if diffs:
                out += diffs[:16] + (['      … and more'] if len(diffs) > 16 else [])
    return out


def _project_migrate_compat_link(root, old: str = PROJECT_LEGACY_SUBMODULE_DIR,
                                 new: str = CLACOTO_SUBMODULE_DIR) -> str:
    """A symlink from the former folder to the new one, living outside git; in `.git/info/exclude` so it does not nag."""
    link = root / old
    if link.is_symlink():
        return f'{old} -> already in place' if link.readlink() == Path(new) \
            else f'{old} — the symlink points the wrong way, fix it by hand'
    if link.exists():
        return f'{old}/ is taken — the compat symlink was not placed, remove it and retry'
    link.symlink_to(new)
    exclude = root / '.git' / 'info' / 'exclude'
    gitdir = root / '.git'
    if gitdir.is_file():                       # a linked worktree: .git is a pointer
        raw = gitdir.read_text(encoding='utf-8').strip()
        if raw.startswith('gitdir:'):
            exclude = Path(raw[len('gitdir:'):].strip()) / 'info' / 'exclude'
    exclude.parent.mkdir(parents=True, exist_ok=True)
    have = exclude.read_text(encoding='utf-8', errors='replace') if exclude.is_file() else ''
    if old not in have.split('\n'):
        exclude.write_text((have.rstrip('\n') + '\n' if have else '') + f'{old}\n',
                           encoding='utf-8')
    return f'{old} -> {new} (outside git, in .git/info/exclude)'


def _project_tools_migrate_cmd(root: Path, rest: list) -> int:
    """`migrate [--apply] [--submodule] [--layout] [--from-src]` — the plan by default, the parts independently."""
    ap = argparse.ArgumentParser(
        prog='project_tools migrate',
        description='Move the inherited layout: the submodule folder (py_modules/ or '
                    'clacoto/) into .clacoto/core/, the tool folders (project_ai/, topics under '
                    '.clacoto/, with --from-src also src/, the intermediate .clacoto/src/) into '
                    '.clacoto/tools/, the retired entry point (bin/project_ai, .clacoto/bin/) '
                    'removed, names and paths as text — by an edit. Without --apply only the '
                    'plan is shown; with no part flags — both parts.')
    ap.add_argument('--apply', action='store_true', help='carry the plan out instead of showing it')
    ap.add_argument('--submodule', action='store_true', help='only the move of the submodule folder')
    ap.add_argument('--layout', action='store_true', help='only the move of the project layout')
    ap.add_argument('--from-src', action='store_true',
                    help='touch src/ in the layout too — only where tools lived before .clacoto/')
    ap.add_argument('--compat-link', action='store_true',
                    help='keep the compat symlink clacoto -> .clacoto/core (by default it is removed)')
    ns = ap.parse_args(rest)
    submodule = True if not (ns.submodule or ns.layout) else ns.submodule
    layout = True if not (ns.submodule or ns.layout) else ns.layout
    text, rc = project_tools_migrate(root, apply=ns.apply, submodule=submodule, layout=layout,
                                     from_src=ns.from_src, compat_link=ns.compat_link)
    print(text)
    return rc


def _project_tools_migrate_edits(root):
    """Targeted edits of the tool paths: conftest and the search class's `roots()`."""
    conftest = root / 'conftest.py'
    find_file = project_tools_declaration(root, PROJECT_TOOLS_FIND_FILE)
    return [
        (conftest, 'conftest.py', f"ROOT / '{PROJECT_LEGACY_TOOLS_DIR}'",
         f"ROOT / '{CLACOTO_DIR}'"),
        (find_file, PROJECT_TOOLS_FIND_FILE, f"[ROOT / '{PROJECT_LEGACY_TOOLS_DIR}']",
         'clacoto_tool_dirs(ROOT)'),
    ]


def _project_tools_migrate_find_import(file) -> None:
    """Append to the search class the imports of the roots the edit made `roots()` return.

    An import of its own (the project may have added it) is not duplicated: the function name
    is searched before `def roots`, not across the whole file.
    """
    text = file.read_text(encoding='utf-8')
    if 'clacoto_tool_dirs' in text.split('def roots')[0]:
        return
    file.write_text(text.replace('from pathlib import Path',
                                 'from pathlib import Path\n\n'
                                 'from clacoto.project.project import clacoto_tool_dirs', 1),
                    encoding='utf-8')


def _project_tools_migrate_move(root, src_rel: str, dst_rel: str) -> int:
    """`git mv src_rel dst_rel`; outside a git working tree — a move without git. 0 — git, -1 — without git, 1 — refusal.

    A vanished source is absent from the plan only when the step is already done — returning 0
    makes a repeated move empty (idempotence), not an error.
    """
    import subprocess

    src, dst = root / src_rel, root / dst_rel
    if not src.exists():
        return 0                                    # the step is already done — the move is idempotent
    if dst.parent != src.parent:                    # the entry point: the receiver is deeper — the directory is needed in advance
        dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(['git', '-C', str(root), 'mv', src_rel, dst_rel],
                              capture_output=True, text=True)
        if proc.returncode == 0:
            return 0
    except OSError:
        pass
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return -1
    except OSError:
        return 1


def _project_tools_migrate_bin_rm(root, cwd: str) -> None:
    """Remove the retired entry point whole: `git rm -r` over the folder, untracked leftovers next."""
    import shutil
    import subprocess

    bin_dir = root / CLACOTO_DIR / 'bin'
    try:
        subprocess.run(['git', '-C', cwd, 'rm', '-r', '-q', '--', f'{CLACOTO_DIR}/bin'],
                       capture_output=True)
    except OSError:
        pass
    if bin_dir.is_dir():
        shutil.rmtree(bin_dir, ignore_errors=True)
    entry_dir = root / 'bin'                       # the root emptied by the former entry point — out
    if entry_dir.is_dir() and not any(entry_dir.iterdir()):
        entry_dir.rmdir()


def _project_tools_migrate_rm(file, cwd: str) -> None:
    """Remove a file through git, or plainly outside git; stubbornness is no reason to fail the move."""
    import subprocess

    try:
        subprocess.run(['git', '-C', cwd, 'rm', '-q', str(file)], capture_output=True)
    except OSError:
        pass
    if file.exists():
        try:
            file.unlink()
        except OSError:
            pass


def _project_tools_setup_cmd(root: Path, rest: list) -> int:
    """`setup`: the scaffold plus a readiness checklist; the mechanics live in `clacoto.project.project_setup`."""
    try:
        from clacoto.project.project_setup import project_setup_main
    except ImportError as exc:  # without dotenv the doctor will not start — say so, do not dump a traceback
        checkout = config_root_layer_checkout(__file__)
        fix = (f'{sys.executable} -m pip install -r {checkout / "requirements-tools.txt"}'
               if checkout is not None else f'{sys.executable} -m pip install "clacoto[tools]"')
        print(f'setup is missing a dependency ({exc}): {fix}', file=sys.stderr)
        return 1
    return project_setup_main(root, rest)


def _project_tools_usage_cmd(project: str, root: Path, rest: list) -> int:
    """`usage [--days N] [--probe] [--top N] [--file FILE] [--weak] [--json] [--all-projects] [--roots DIR…] [--jaccard X] [--decisions] [--decide ID ACTION] [--apply ID] [--note …] [--pending] [--remove-days N] [--weights JSON] [--with-synthetic]` — flags over `project_tools_usage`."""
    ap = argparse.ArgumentParser(prog='project_tools usage',
                                 description='The run and search statistics of this project.')
    ap.add_argument('--days', type=int, default=0)
    ap.add_argument('--probe', action='store_true', help='check findability by the description')
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--file', default='')
    ap.add_argument('--weak', action='store_true',
                    help='show all missing-tool clusters, not only the top ones')
    ap.add_argument('--json', action='store_true',
                    help='machine output: the versioned whole tool-decisions report')
    ap.add_argument('--all-projects', action='store_true',
                    help='aggregate the whole machine journal, not only this project')
    ap.add_argument('--roots', nargs='+', default=[], metavar='DIR',
                    help='only events whose cwd lies under these directories (implies --all-projects)')
    ap.add_argument('--jaccard', type=float, default=None,
                    help='token-overlap threshold for grouping near-duplicate weak queries (default 0.6)')
    ap.add_argument('--decisions', action='store_true',
                    help='the full unified tool-decisions report (create/improve/fix/remove)')
    ap.add_argument('--decide', nargs=2, metavar=('ID', 'ACTION'), default=None,
                    help='settle a decision: accept | reject | later | done')
    ap.add_argument('--apply', metavar='ID', default='',
                    help='apply a memory improve_description proposal: edit the Search line, run the probe check')
    ap.add_argument('--note', default='', help='a note kept with --decide')
    ap.add_argument('--pending', action='store_true',
                    help='a cheap one-line summary of new decisions (for a hook)')
    ap.add_argument('--remove-days', type=int, default=60,
                    help='never-shown-never-run window for a retire candidate (default 60)')
    ap.add_argument('--weights', default='',
                    help='weight-formula knobs as JSON (half_life, project_bonus, minutes_weight)')
    ap.add_argument('--with-synthetic', action='store_true',
                    help='include synthetic records (bench probes, DSH card searches) in the stats and decisions')
    ap.add_argument('--signals-check', action='store_true',
                    help='probe the contributed-signals feed: sources, counts, import failures per mode')
    ns = ap.parse_args(rest)
    weights = json.loads(ns.weights) if ns.weights else None
    print(project_tools_usage(project, root, ns.days, ns.probe, ns.top, ns.file,
                              weak=ns.weak, as_json=ns.json, all_projects=ns.all_projects,
                              roots=ns.roots, jaccard=ns.jaccard, decisions=ns.decisions,
                              decide=ns.decide, note=ns.note, pending=ns.pending,
                              remove_days=ns.remove_days, weights=weights,
                              with_synthetic=ns.with_synthetic, apply=ns.apply,
                              signals_check=ns.signals_check))
    return 0














def _project_tools_core_package_dir() -> Path:
    """The core package directory: `src/clacoto` in a checkout, `site-packages/clacoto` installed."""
    return Path(__file__).resolve().parent.parent


def _project_tools_core_package_dirs() -> list:
    """The core's top-level package directories (`tool_`, `project`, the nested `clacoto`)."""
    base = _project_tools_core_package_dir()
    try:
        return sorted((p for p in base.iterdir()
                       if p.is_dir() and not p.name.startswith(('__', '.'))),
                      key=lambda p: p.name)
    except OSError:
        return []


def _project_tools_collection_rows() -> list:
    """All discovered tool collections in search order (other collections before clacoto-tools)."""
    try:
        from clacoto.tool_.tool_collections import tool_collections
        return tool_collections()
    except Exception:                        # noqa: BLE001 — no collections means core-only search
        return []


def _project_tools_collection_file(row: dict, dotted: str) -> Path | None:
    """The file of a `pkg.mod` address inside one collection root, or None."""
    target = Path(row['root']).joinpath(*dotted.split('.'))
    for candidate in (target.with_suffix('.py'), target / '__init__.py'):
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _project_tools_layer_module(file, package: str, root: Path) -> str:
    """The canonical module address of a file under a package root (`clacoto` or a collection)."""
    try:
        rel = Path(file).relative_to(root)
    except ValueError:
        return f'{package}.{Path(file).parent.name}.{Path(file).stem}'
    parts = [one for one in rel.with_suffix('').parts if one != '__init__']
    return '.'.join((package, *parts)) if parts else package


def _project_tools_short(flat: str, root) -> str:
    """A short run name: project tools first, then core packages, then collections in search order.

    Search: short run name, short cct address, resolve a tool name from its filename

    The project's own module always outweighs a layer namesake. After the split the core and
    each collection are separate package roots; a hit answers with its canonical module address
    (`clacoto.tool_.tool_find`, `clacoto_tools.config_.config_get`), never a bare short name.
    """
    for base in clacoto_tool_dirs(root):
        for pkg in _project_tools_pkg_dirs(base):
            for suffix in ('.py', '_.py'):
                for file in sorted(pkg.glob(f'{flat}{suffix}')):
                    if file.stem in PROJECT_TOOLS_SKIP:
                        continue
                    if base.name == CLACOTO_DIR and pkg.name in CLACOTO_ARTIFACT_DIRS:
                        continue
                    return f'{file.parent.name}.{file.stem}'
    core = _project_tools_core_package_dir()
    for pkg in _project_tools_core_package_dirs():
        for suffix in ('.py', '_.py'):
            for file in sorted(pkg.glob(f'{flat}{suffix}')):
                if file.stem in PROJECT_TOOLS_SKIP:
                    continue
                return _project_tools_layer_module(file, 'clacoto', core)
    for row in _project_tools_collection_rows():
        try:
            dirs = sorted((p for p in Path(row['root']).iterdir()
                           if p.is_dir() and not p.name.startswith(('__', '.'))),
                          key=lambda p: p.name)
        except OSError:
            dirs = []
        for pkg in dirs:
            for suffix in ('.py', '_.py'):
                for file in sorted(pkg.glob(f'{flat}{suffix}')):
                    if file.stem in PROJECT_TOOLS_SKIP:
                        continue
                    return _project_tools_layer_module(file, row['package'], Path(row['root']))
    return ''


def _project_tools_fold_renamed(name: str) -> str:
    """A run name with its renames folded: `project_.project_tools` → `project.project_tools`.

    The packages that lost their trailing underscore (docs/rule/naming.md) keep answering to
    the old short name; the namesake module folds too (`project_.project_` → `project.project`),
    and a module that moved inside its namespace (`ai_.ai_thread` →
    `ai_.framework.ai_framework_dispatch`). The fold is the layout shim's one function; a wheel
    without it leaves the name as it is.
    """
    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_fold_renamed
    except ImportError:
        return name
    return clacoto_alias_path_fold_renamed(name)


def _project_tools_layer_full(name: str, root) -> str:
    """The importable address of a dotted run name: project module, core package, else a collection.

    Search: canonical module address from a dotted name, cct full address, collection tool address

    A project module keeps its short address. A core module answers as `clacoto.<name>` (or the
    nested `clacoto.clacoto.<name>`); a collection module answers as `<package>.<name>` in search
    order, so a namesake in a higher collection wins. An old `clacoto.<moved pkg>` address keeps
    resolving through the compatibility finder, with its warning.
    """
    from clacoto.tool_.tool_collections import tool_collections_split
    collection, rest = tool_collections_split(name)
    if collection:
        rows = _project_tools_collection_rows()
        row = next((one for one in rows if one['name'] == collection), None)
        if row is None or '.' not in rest:
            return ''
        candidate = f'{row["package"]}.{rest}'
        return candidate if _project_tools_spec(candidate) is not None else ''

    try:
        from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_target
    except ImportError:
        clacoto_alias_path_target = lambda value: ''
    old_target = clacoto_alias_path_target(name)
    if old_target and _project_tools_spec(old_target) is not None:
        return old_target
    name = _project_tools_fold_renamed(name)
    flat = name.replace('-', '_')
    if _project_tools_file(flat, root):
        return flat
    if name.startswith('clacoto.'):
        if _project_tools_spec(name) is not None:
            return name
    core = _project_tools_core_package_dir()
    if not name.startswith('clacoto.') and name.split('.')[0] in {
            p.name for p in _project_tools_core_package_dirs()}:
        for full in (f'clacoto.{name}', f'clacoto.clacoto.{name}'):
            if _project_tools_spec(full) is not None:
                return full
    for row in _project_tools_collection_rows():
        if name.startswith(f'{row["package"]}.') and _project_tools_spec(name) is not None:
            return name
        candidate = f'{row["package"]}.{name}'
        if _project_tools_collection_file(row, name) is not None \
                and _project_tools_spec(candidate) is not None:
            return candidate
    if _project_tools_spec(name) is not None:
        return name
    return ''


def _project_tools_short_records(flat: str, records) -> str:
    """The same over the inventory as `_project_tools_short` over files: `flat`, then `flat_`."""
    for wanted in (flat, f'{flat}_'):
        for record in records:
            if record['name'] == wanted and record['package'] not in PROJECT_TOOLS_SKIP:
                return record['module']
    return ''


def _project_tools_file(flat: str, root) -> str:
    """The file of a full name `pkg.mod`: in the tool directories or in the project's `clacoto/`; empty — none."""
    parts = flat.replace('.', '/')
    for base in (*clacoto_tool_dirs(root), Path(root) / 'clacoto'):
        if (base / f'{parts}.py').is_file() or (base / parts / '__init__.py').is_file():
            return str(base / parts)
    return ''


def _project_tools_spec(module: str):
    """A module by its full name: a spec or None (importability from the entry point's PYTHONPATH)."""
    try:
        return importlib.util.find_spec(module)
    except (ImportError, ValueError, ModuleNotFoundError):
        return None




def _project_tools_event_mine(event: dict, labels: set, root) -> bool:
    """A journal event belongs to this project when its label is one of the project's names, or
    its `cwd` lies under the project root — the binding the statistics use even when the label
    is a folder name. No label match and no cwd (a foreign project's event): not mine."""
    if event.get('project') in labels:
        return True
    cwd = str(event.get('cwd') or '')
    if not cwd:
        return False
    try:
        Path(cwd).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    return True


_PROJECT_TOOLS_FIND_CLS: type | None = None


def _project_tools_default_find_cls() -> type:
    """The default search class — `ToolFindProject` over the tool roots plus the shared layer (once per process).

    Kept apart from the module body so that importing the backend (and with it the layer
    inventory) does not happen on every `cct list` or run: `find` and `usage` are the only
    commands that need the backend. The entry name is the shared one, `cct find`, so there
    is nothing to override `entry()` for.
    """
    global _PROJECT_TOOLS_FIND_CLS
    if _PROJECT_TOOLS_FIND_CLS is None:
        from clacoto.tool_.tool_find_project import ToolFindProject, tool_find_project_local_find

        class ProjectToolsFind(ToolFindProject):
            """A project's word search without its own search file: the tool roots plus the shared layer."""

            def __init__(self, root='.'):
                self._root = Path(root)

            def roots(self) -> list:
                """The project's tools — `.clacoto/` and the inherited `src/`; their subdirectories are the inventory's namespaces."""
                return clacoto_tool_dirs(self._root)

            def project_root(self):
                """The root this search was built for — its docs/ is the project page root."""
                return Path(self._root).resolve()

            def local(self, query: str, limit: int) -> list[dict]:
                """Hits over module docstrings — what the shared layer does not index."""
                return tool_find_project_local_find(query, root=self._root, limit=limit)

        _PROJECT_TOOLS_FIND_CLS = ProjectToolsFind
    return _PROJECT_TOOLS_FIND_CLS


# The resolver lives in the file leaf (`project_files.project_files_class_find`), and the leaf
# never imports this hub or the search floor — the default it answers with is registered here,
# once, at load: the same lazy class the `find`/`usage` commands have always built.
_project_files_class_default_register(lambda root: _project_tools_default_find_cls()(root))


# Deprecated doors of the local scorer: `project_tools_local_find` and its older twin
# `project_tools_find_local` moved to the tool_ floor as `tool_find_project_local_find` when
# the core edges were cut (`project` < `tool_`, docs/rule/ecosystem.md §1.1). The names keep answering
# here for callers outside the layer (a consumer project's clacoto_find imports them); the import
# stays lazy so `cct list`/run does not pay for the search backend. Both names answer the same
# object — the alias registry keeps the rows.
def __getattr__(name: str):
    if name in ('project_tools_local_find', 'project_tools_find_local'):
        from clacoto.tool_.tool_find_project import tool_find_project_local_find
        return tool_find_project_local_find
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


if __name__ == '__main__':
    sys.exit(project_tools_main())
