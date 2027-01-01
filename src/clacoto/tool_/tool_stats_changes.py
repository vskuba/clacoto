"""The date provenance behind the Tools page and its lifetime ledger (owner 19.12, 30.12).

Search: tool file first commit, tool last change commits in window, new updated tools provenance,
tool dates ledger, changed meta new improved, git log cached per repo head, shallow safe history,
run-first fallback for a file with no history.
Documentation: tool_report

Every run in the usage journal names a tool by its module address; a module lives in a file, a file
lives in a repository. For each tool the report saw running this collector resolves the file
(`clacoto_path_module_path` — the layer checkout, the plugin floors, the tool's own project root,
then a project's site-packages) and fills two kinds of provenance into the item meta.

The lifetime record (`changed`):

* A JSON ledger in the core's state folder (`~/.cache/clacoto/stats-tool-dates.json`, overridden by
  `TOOL_STATS_CHANGES_LEDGER`) keeps one row per tool module address:
  `{hash, born, changed, notes, rule}`. `notes` are the code-change commits behind the dates
  (newest first, at most five); the creating commit fills the list only for a `new` tool, never
  for an `improved` one. A row of the old format without `notes` is recomputed once, a row of an
  older `rule` is recomputed once under the current rule (keeping the earlier `born`), and a row
  with `notes`, the current rule and the same hash is reused with no git call. `hash` fingerprints
  CODE — the Python AST without docstrings, comments, positions
  and Import/ImportFrom nodes (a renamed binding still changes its Name uses and counts). A
  module file is judged by itself even when its address ends `_`: `release_.release_` hashes
  `release_/release_.py`, not its neighbours such as `release_prod.py`. The folder form covers
  only a real package without a same-named module file, hashing all its non-test `.py` files
  sorted by name; any other file hashes its bytes. The collector updates the ledger on every
  run, atomically
  under a side-file lock. The first run (no ledger file yet) leaves unknown dates `null` instead of
  declaring every tool new today. A new address takes history dates when a full checkout knows
  them, else `now` after the first run; a changed hash records the last code-change commit when
  history knows it, else `now`; an unchanged hash writes nothing. A tool moved to another address
  with the same code hash inherits the vanished address's row and is not new. Disappeared tools
  stay in the ledger. A row whose dates are null remembers the core release and is retried once a
  day, or immediately when that release differs after an update.
* History is only a helper for the first meeting and for a changed hash, and NEVER comes from a
  shallow repository (`git rev-parse --is-shallow-repository` true). Plugins and universal tools
  use a full checkout of the same package when the machine has one: the loop universal checkout
  setting, dependent-test roots, the checkouts releases ran from (the `cwd` of the journal's
  `deploy.release` events), marketplace sources and the project registry are matched by the
  package name in `pyproject.toml` and the path inside the package. The full checkouts the core
  knows as working checkouts — the universal setting, the core's own checkout when run from
  sources, and every marketplace whose source is a directory — seed a bounded sibling scan: their
  siblings and direct children, and the known checkout's own direct children. Cache copies,
  marketplace clones and registered user projects stay package-matching roots, never scan origins.
  `born` is the file's first commit (renames followed); `changed` is the last commit whose code
  fingerprint differs from its predecessor (a comments/docstrings-only or import-only commit does
  not count). A text-only change — two versions are AST-equal after every string constant is
  blanked — counts unless the same commit touches more than `TOOL_STATS_CHANGES_MASS_TOOLS` (10)
  tools of the repository whose code did not change (docstring-, comment-, import- or string-only
  together), counted over the files of the commit: those text-only entries are mass rewording,
  not an improvement. A pure move or rename with the same fingerprint never counts, and birth
  survives the rename through history. History is read at most 60 versions deep with one git log
  pass per repository plus a batched blob reader.
* Item meta gains `changed: {kind: 'new' | 'improved', at: <epoch>, notes: [...]}` (absent when
  nothing is known): `new` for the days of `badges.new_days` after the birth whatever changed since, and
  later when `changed` is absent or not later than `born + 1 day`, else `improved`; `at` is `born`
  of a new tool and `changed` of an improved one. Each note is `{at, commit, subject, body}` for one
  code-change commit (the first nine characters of its hash, the first line and the rest of the
  message, trailers dropped), newest first, at most five; the last one of a `new`
  tool is always its creating commit, marked `created`; without history a note is its date alone.

The window record (`added`/`commits`/`last`/`git`/`cids`) keeps its old names and meaning: one
cached `git log --since --until --name-status` pass over the window per repository and `git ls-files`
for the tracked set. An installed copy without usable git (site-packages, a plugin cache, a shallow
clone) takes those fields, and `repo`, from the matched full checkout — the same place its lifetime
dates come from. A shallow repository never contributes `added`: its boundary commit is not a
birth. The roster half still adds a never-run tool touched inside the window with `never_run` and
its origin; the ledger records its dates on every run whether or not it ran. A tool met inside its
first days is marked `listed` in the ledger and keeps a `never_run` row from then on, wherever
its copy is installed. A core module without a command of its own joins only by running: an inner part is not a tool.
A folder met for the first time (most of it unknown at once) gives no births without history.

Nothing else is written: reads are read-only, the per-repo window answer is cached in-process by
(repo, HEAD, window), and later runs only fingerprint files. The NEW/UPDATED verdict itself stays
per-interval on the page, so the model ships dates, not verdicts.
"""
import ast
import datetime
import fcntl
import hashlib
import json
import os
import subprocess
import tokenize
from pathlib import Path

from clacoto_tools.config_.config_setting import config_setting_get
from clacoto_tools.file_.file_write_atomic import file_write_atomic

# (repo, head, since, until) -> ({path: [(epoch, status)]}, {tracked paths}, shallow); a new HEAD
# or window invalidates the slot, a repeated refresh on the same HEAD costs nothing.
_changes_log_cache: dict = {}
# One file's commit list ships capped: the newest dates matter for "newest change first".
TOOL_STATS_CHANGES_COMMITS = 50
# The short commit ids a tool's row carries: enough to fold the window's bulk commits (a commit
# that touched 20+ tools) without shipping a whole history per row.
TOOL_STATS_CHANGES_CIDS = 12
# The lifetime ledger: the one state file this collector owns.
TOOL_STATS_CHANGES_LEDGER = '~/.cache/clacoto/stats-tool-dates.json'
TOOL_STATS_CHANGES_LEDGER_ENV = 'TOOL_STATS_CHANGES_LEDGER'
# How many versions of one file the history scan compares; born still names the real first commit.
TOOL_STATS_CHANGES_HISTORY_VERSIONS = 60
# How many commits a tool's `notes` carry, newest first; for a `new` tool the last of them is always
# the creating one.
TOOL_STATS_CHANGES_NOTES = 5
# A change within one day of birth still reads as `new` (the tool was being born, not matured).
TOOL_STATS_CHANGES_NEW_DAY = 86400
# A tool reads as `new` for this many calendar days, today included, whatever changed in it since.
TOOL_STATS_CHANGES_BADGE_DAYS = {'new': 7, 'improved': 7, 'recipe': 7}
TOOL_STATS_CHANGES_BADGE_DAYS_BOUNDS = (1, 365)
# A row with both dates null is retried at most this often, so history found later can fill it.
TOOL_STATS_CHANGES_NULL_RETRY = 86400
# The fingerprint rule of a ledger row; a row written under an older rule is recomputed once.
TOOL_STATS_CHANGES_RULE = 5
# More than this many tools changed text- or import-only in one commit is a mass rewrite.
TOOL_STATS_CHANGES_MASS_TOOLS = 10


def tool_stats_changes_badge_days() -> dict:
    """How many calendar days a thing carries the badges `{new, improved, recipe}` (default 7 each).

    Search: days of the new badge setting, how long a tool is new, improved badge days,
    how long a recipe is new, candidate processed days, proposal processed days.

    `new` and `improved` are the days of a tool (settings `badges.new_days`,
    `badges.improved_days`); `recipe` is the days a saved recipe is new (setting
    `badges.recipe_new_days`). The report carries all three in `meta.badge_days`, and the
    dashboard draws the badges from them. Beside them stand `candidate_processed`,
    `proposal_processed`, `error_processed` and `event_processed` — the days an answered
    candidate, proposal, tool error or event alert stays shown (settings
    `badges.candidate_processed_days`, `badges.proposal_processed_days`,
    `badges.error_processed_days`, `badges.event_processed_days`).
    """
    stored = {'new': config_setting_get('badges.new_days'),
              'improved': config_setting_get('badges.improved_days'),
              'recipe': config_setting_get('badges.recipe_new_days')}
    floor, ceiling = TOOL_STATS_CHANGES_BADGE_DAYS_BOUNDS
    out = {}
    for kind, default in TOOL_STATS_CHANGES_BADGE_DAYS.items():
        try:
            number = int(stored[kind])
        except (TypeError, ValueError):
            number = default
        out[kind] = max(floor, min(ceiling, number))
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions_candidate_processed_days,
                                                    tool_usage_decisions_error_processed_days,
                                                    tool_usage_decisions_event_processed_days,
                                                    tool_usage_decisions_proposal_processed_days)
    out['candidate_processed'] = tool_usage_decisions_candidate_processed_days()
    out['proposal_processed'] = tool_usage_decisions_proposal_processed_days()
    out['error_processed'] = tool_usage_decisions_error_processed_days()
    out['event_processed'] = tool_usage_decisions_event_processed_days()
    return out


def tool_stats_changes_ledger_path(path=None) -> Path:
    """The lifetime ledger path; an explicit argument, `TOOL_STATS_CHANGES_LEDGER`, or the default.

    Search: tool dates ledger path, changed dates state file, lifetime ledger location.
    """
    chosen = str(path or '').strip() or os.environ.get(TOOL_STATS_CHANGES_LEDGER_ENV, '') \
        or TOOL_STATS_CHANGES_LEDGER
    return Path(os.path.expanduser(str(chosen)))


def tool_stats_changes_collect(meta_map: dict, since: float, until: float,
                               cwds: dict | None = None, roster: list | None = None,
                               ledger_path=None) -> None:
    """Fill the per-tool provenance into the Tools item meta.

    Search: collect tool provenance dates, fill added commits last changed git into item meta,
    born and changed tools never run.

    Args:
        meta_map: the section's `items['tools']` meta map, keyed by the run key.
        since/until: the collection window's epoch bounds.
        cwds: {run key: a folder the tool ran in} — a project tool's file and a package file are
            resolved under their own repository, the layer's and an extension's need no hint.
        roster: [(key, absolute file, origin)] — the tool files the catalogs know, the layer's
            floors and the installed extensions'. A tool file git born or changed inside the
            window but the journal never saw running gets its meta row here (0 runs,
            `never_run`, the floor as `origin`): data bug 3 — the roster was built from runs, so
            fresh tools stayed invisible until their first event. The ledger records every roster
            tool's dates regardless of the window.
        ledger_path: a custom ledger file for tests; empty — the machine-wide state file.
    Failure-soft: a repo git cannot answer just leaves its tools without provenance.
    """
    if not meta_map and not roster:
        return
    cwds = cwds or {}
    now = int(float(until))
    ctx = _changes_context()
    ctx['now'] = now
    roster_entries = []
    for key, file, side in (roster or []):
        path = Path(str(file))
        if path.exists():
            roster_entries.append((key, path, side))
    resolved: dict = {}
    window_resolved: dict = {}
    for key in meta_map:
        found = _changes_module_file(key, cwds.get(key) or '')
        if found is not None:
            window_resolved[key] = found
            if found.exists():
                resolved[key] = found
            continue
        by_package = _changes_package_file(key, cwds.get(key) or '')
        if by_package is not None and by_package.exists() \
                and (by_package.is_file() or str(key).endswith('_')):
            window_resolved[key] = by_package
            resolved[key] = by_package
            continue
        by_roster = _changes_roster_file(key, roster_entries)
        if by_roster is not None:
            window_resolved[key] = by_roster
            resolved[key] = by_roster
    for key, path, _side in roster_entries:
        window_resolved.setdefault(key, path)
        resolved.setdefault(key, path)
    hashes: dict = {}
    for key, path in list(resolved.items()):
        try:
            hashes[key] = _changes_tool_hash(key, path)
        except OSError:
            resolved.pop(key, None)
    changed_meta: dict = {}
    listed: set = set()
    active_keys = set(meta_map) | {key for key, _path, _side in roster_entries}
    target = tool_stats_changes_ledger_path(ledger_path)
    lock_path = target.with_name(target.name + '.lock')
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_handle = open(lock_path, 'a+', encoding='utf-8')
    except OSError:
        lock_handle = None
        target = None
    if target is not None:
        with lock_handle:
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
            try:
                first_run = not target.exists()
                ledger = _changes_ledger_read(target)
                dirty = _changes_ledger_update(
                    ledger, resolved, hashes, active_keys, first_run, now, ctx,
                    _changes_first_met(ledger, roster_entries))
                for key, row in ledger.items():
                    if key not in resolved:
                        continue
                    meta = _changes_changed_meta(row.get('born'), row.get('changed'),
                                                 row.get('notes'), now)
                    if meta is not None:
                        changed_meta[key] = meta
                if _changes_mark_listed(ledger, roster_entries, now):
                    dirty = True
                listed = {key for key, row in ledger.items() if row.get('listed')}
                if dirty:
                    _changes_ledger_write(target, ledger)
            finally:
                fcntl.flock(lock_handle, fcntl.LOCK_UN)
    for key, meta in changed_meta.items():
        if key in meta_map:
            meta_map[key]['changed'] = meta
    _changes_fill_window(meta_map, window_resolved, since, until, roster_entries, changed_meta,
                         ctx, hashes)
    # A tool that was listed as new keeps its row without a single run (owner 01.01): an installed
    # copy has no git of its own, so the pass above names only the tools of a checkout.
    late = {key: {'origin': side, 'never_run': True, 'git': False, 'changed': changed_meta[key]}
            for key, _path, side in roster_entries
            if key in listed and key in changed_meta and key not in meta_map}
    if late:
        _changes_fill_window(late, window_resolved, since, until, [], changed_meta, ctx, hashes)
        meta_map.update(late)


def _changes_is_new(born, now) -> bool:
    """Whether a tool born at this moment is still inside its first days (`badges.new_days`)."""
    if born is None:
        return False
    age = datetime.date.fromtimestamp(now) - datetime.date.fromtimestamp(born)
    return age.days < tool_stats_changes_badge_days()['new']


def _changes_mark_listed(ledger: dict, roster_entries: list, now: int) -> bool:
    """Remember the known tools that are new now: they stay listed later. True when a row changed.

    A core module without a command of its own is left out: an inner part is not a tool, it joins
    by running.
    """
    core = Path(__file__).resolve().parents[1]
    marked = False
    for key, path, _side in roster_entries:
        row = ledger.get(key)
        if not row or row.get('listed') or not _changes_is_new(row.get('born'), now):
            continue
        if core in path.resolve().parents and not _changes_has_command(path):
            continue
        row['listed'] = marked = True
    return marked


def _changes_has_command(path: Path) -> bool:
    """Whether a module can be started by hand: it has its `if __name__ == '__main__'` block."""
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return False
    return any(line.startswith('if __name__ ==') for line in text.splitlines())


def _changes_first_met(ledger: dict, roster_entries: list) -> set:
    """The unknown tools of a folder the ledger meets for the first time.

    Most of such a folder is unknown at once, so its tools are not new: the ledger only never
    looked there. Without history their dates stay unknown, as in the first run of the ledger.
    """
    floors: dict = {}
    for key, path, _side in roster_entries:
        floors.setdefault(str(path.parents[key.count('.')]), []).append(key)
    out: set = set()
    for keys in floors.values():
        unknown = [key for key in keys if key not in ledger]
        if len(unknown) > TOOL_STATS_CHANGES_MASS_TOOLS and 2 * len(unknown) > len(keys):
            out.update(unknown)
    return out


def _changes_context() -> dict:
    """Per-collection caches: shallow answers, checkout roots, pyproject names, history logs."""
    return {'now': 0, 'shallow': {}, 'checkouts': None, 'pyprojects': {}, 'history': {},
            'sources': {}}


def _changes_changed_meta(born, changed, notes=None, now=None):
    """`changed: {kind, at, notes}` from the ledger dates, or None when neither is known.

    `notes` are the code-change commits behind the dates (newest first, at most five); a row
    without history carries `[]` and nothing else changes. A `new` tool is dated by its birth, and
    the note of its creating commit says `created`. Inside its first days a tool is `new`
    whatever changed in it; later a change that came after its first day makes it `improved`.
    """
    born = _changes_epoch(born)
    changed = _changes_epoch(changed)
    if born is None and changed is None:
        return None
    if changed is None or (now is not None and _changes_is_new(born, now)):
        kind = 'new'
    elif born is not None and changed <= born + TOOL_STATS_CHANGES_NEW_DAY:
        kind = 'new'
    else:
        kind = 'improved'
    at = born if kind == 'new' or changed is None else changed
    rows = _changes_notes_normalized(notes)
    if kind == 'improved':
        rows = [row for row in rows if row['at'] != born]
    if kind == 'new':
        rows = [{**row, 'created': True} if row['at'] == born else row for row in rows]
        if born is not None and not any(row.get('created') for row in rows):
            # No checkout with the history here: the birth is known, the text of its commit is not.
            rows = rows[:TOOL_STATS_CHANGES_NOTES - 1] + [
                {'at': born, 'commit': '', 'subject': '', 'body': '', 'created': True}]
    elif not rows:
        rows = [{'at': int(at), 'commit': '', 'subject': '', 'body': ''}]     # the date alone is known
    return {'kind': kind, 'at': int(at), 'notes': rows}


def _changes_epoch(value):
    """One ledger date as an integer epoch, None when absent or malformed."""
    if value is None or value == '':
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _changes_core_version() -> str:
    """The running core release: distribution metadata, else the plugin manifest; '' if neither."""
    try:
        from importlib import metadata  # noqa: PLC0415 — stdlib
        return str(metadata.version('clacoto') or '')
    except Exception:  # noqa: BLE001 — a source checkout may have no distribution row
        pass
    try:
        from clacoto.clacoto.clacoto_hook_widgets import (  # noqa: PLC0415 — optional seam
            clacoto_hook_widgets_layer_version)
        return str(clacoto_hook_widgets_layer_version() or '')
    except Exception:  # noqa: BLE001 — a version is optional
        return ''


def _changes_ledger_read(target: Path) -> dict:
    """The ledger mapping `{address: {hash, born, changed, notes}}`; absent or broken reads as `{}`."""
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    for key, row in data.items():
        if not isinstance(key, str) or not isinstance(row, dict):
            continue
        digest = row.get('hash')
        if not isinstance(digest, str) or not digest:
            continue
        normalized = {'hash': digest, 'born': _changes_epoch(row.get('born')),
                      'changed': _changes_epoch(row.get('changed'))}
        rule = row.get('rule')
        if isinstance(rule, int) and not isinstance(rule, bool):
            normalized['rule'] = rule
        if 'notes' in row:
            # An old row without `notes` is recomputed once; a row with them reuses them.
            normalized['notes'] = _changes_notes_normalized(row.get('notes'))
        looked = _changes_epoch(row.get('looked'))
        if looked is not None:
            normalized['looked'] = looked
        core = row.get('core')
        if isinstance(core, str) and core:
            normalized['core'] = core
        if row.get('listed') is True:
            normalized['listed'] = True
        out[key] = normalized
    return out


def _changes_notes_normalized(value):
    """A stored notes list normalized to `{at, commit, subject, body}` dicts; anything else `[]`.

    An empty `commit` is a date whose commit no checkout here knows.
    """
    if not isinstance(value, list):
        return []
    out = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        at = _changes_epoch(entry.get('at'))
        commit = entry.get('commit')
        if at is None or not isinstance(commit, str):
            continue
        out.append({'at': at, 'commit': commit, 'subject': str(entry.get('subject') or ''),
                    'body': str(entry.get('body') or '')})
    return out


def _changes_ledger_write(target: Path, ledger: dict) -> None:
    """Write the ledger atomically at mode 0600; failure-soft (a report never breaks on state)."""
    try:
        file_write_atomic(str(target), json.dumps(ledger, ensure_ascii=False, indent=1,
                                                  sort_keys=True), mode=0o600)
    except (OSError, TypeError, ValueError):
        pass


def _changes_ledger_update(ledger: dict, resolved: dict, hashes: dict, active_keys: set,
                           first_run: bool, now: int, ctx: dict,
                           first_met: set = frozenset()) -> bool:
    """Bring every resolved tool's ledger row up to date; True when the file must be rewritten."""
    dirty = False
    need: dict = {}
    decisions: dict = {}
    core_version = _changes_core_version()
    for key in resolved:
        digest = hashes.get(key)
        if not digest:
            continue
        row = ledger.get(key)
        if row is not None and row.get('rule') != TOOL_STATS_CHANGES_RULE:
            # An older rule: recompute dates and notes once under the current rule, even when
            # the new fingerprint differs (a rule change is not a new code change).
            need[key] = 'rule'
            continue
        if row is not None and row.get('hash') == digest:
            if 'notes' not in row:
                # An old-format row: history is read once more to fill the notes.
                need[key] = 'notes'
                continue
            if row.get('born') is None and row.get('changed') is None:
                looked = _changes_epoch(row.get('looked'))
                version_changed = str(row.get('core') or '') != core_version
                if version_changed or looked is None \
                        or now - looked >= TOOL_STATS_CHANGES_NULL_RETRY:
                    need[key] = 'refill'
            continue
        if row is None:
            moved = _changes_moved_row(ledger, key, digest, active_keys)
            if moved is not None:
                decision = {'hash': digest, 'born': moved.get('born'),
                            'changed': moved.get('changed'),
                            'rule': TOOL_STATS_CHANGES_RULE}
                if 'notes' in moved:
                    decision['notes'] = moved.get('notes')
                if _changes_epoch(moved.get('looked')) is not None:
                    decision['looked'] = moved.get('looked')
                if moved.get('core') and decision['born'] is None \
                        and decision['changed'] is None:
                    decision['core'] = moved.get('core')
                decisions[key] = decision
            else:
                need[key] = 'new'
        else:
            need[key] = 'changed'
    if need:
        history = _changes_history_dates(need, resolved, hashes, ctx)
        for key, kind in need.items():
            digest = hashes[key]
            row = ledger.get(key)
            dates = history.get(key) or {}
            if kind == 'new':
                born = dates.get('born')
                changed = dates.get('changed')
                if not first_run and key not in first_met and born is None:
                    born = now
                decision = {'hash': digest, 'born': born, 'changed': changed,
                            'notes': dates.get('notes', []),
                            'rule': TOOL_STATS_CHANGES_RULE}
                if born is None and changed is None:
                    decision['looked'] = now
                    if core_version:
                        decision['core'] = core_version
                decisions[key] = decision
            elif kind == 'rule':
                if key in history:
                    born = dates.get('born')
                    old_born = row.get('born') if row else None
                    if born is not None and old_born is not None:
                        born = min(_changes_epoch(old_born), _changes_epoch(born))
                    else:
                        born = born if born is not None else old_born
                    changed = dates.get('changed')
                    notes = dates.get('notes', [])
                    is_new = changed is None or (born is not None
                                                 and changed <= born + TOOL_STATS_CHANGES_NEW_DAY) \
                        or _changes_is_new(born, ctx['now'])
                    if not is_new:
                        birth_commit = str(dates.get('birth_commit') or '')[:9]
                        if birth_commit:
                            notes = [note for note in notes
                                     if note.get('commit') != birth_commit]
                    decision = {'hash': digest,
                                'born': born,
                                'changed': changed,
                                'notes': notes,
                                'rule': TOOL_STATS_CHANGES_RULE}
                else:
                    decision = _changes_blind_row(row, digest, now)
                if decision['born'] is None and decision['changed'] is None:
                    decision['looked'] = now
                    if core_version:
                        decision['core'] = core_version
                decisions[key] = decision
            elif kind == 'refill':
                born = dates.get('born')
                changed = dates.get('changed')
                decision = {'hash': digest,
                            'born': born if born is not None else row.get('born'),
                            'changed': changed if changed is not None else row.get('changed'),
                            'notes': dates.get('notes', row.get('notes', [])),
                            'rule': TOOL_STATS_CHANGES_RULE}
                if decision['born'] is None and decision['changed'] is None:
                    decision['looked'] = now
                    if core_version:
                        decision['core'] = core_version
                decisions[key] = decision
            elif kind == 'notes':
                born = dates.get('born')
                changed = dates.get('changed')
                decision = {'hash': digest,
                            'born': born if born is not None else row.get('born'),
                            'changed': changed if changed is not None else row.get('changed'),
                            'notes': dates.get('notes', []),
                            'rule': TOOL_STATS_CHANGES_RULE}
                if decision['born'] is None and decision['changed'] is None:
                    decision['looked'] = now
                    if core_version:
                        decision['core'] = core_version
                decisions[key] = decision
            elif key not in history:
                decisions[key] = _changes_blind_row(row, digest, now)
            else:
                changed = dates.get('changed')
                if changed is None:
                    changed = now
                decisions[key] = {'hash': digest, 'born': row.get('born') if row else None,
                                  'changed': changed, 'notes': dates.get('notes', []),
                                  'rule': TOOL_STATS_CHANGES_RULE}
    for key, row in decisions.items():
        new_row = {'hash': row['hash'], 'born': _changes_epoch(row.get('born')),
                   'changed': _changes_epoch(row.get('changed')),
                   'rule': row.get('rule', TOOL_STATS_CHANGES_RULE)}
        if 'notes' in row:
            new_row['notes'] = _changes_notes_normalized(row.get('notes'))
        looked = _changes_epoch(row.get('looked'))
        if looked is not None:
            new_row['looked'] = looked
        core = row.get('core')
        if core and new_row['born'] is None and new_row['changed'] is None:
            new_row['core'] = str(core)
        if (ledger.get(key) or {}).get('listed'):
            new_row['listed'] = True
        if ledger.get(key) != new_row:
            ledger[key] = new_row
            dirty = True
    return dirty


def _changes_moved_row(ledger: dict, key: str, digest: str, active_keys: set):
    """A vanished row with the same code hash, for a tool that moved address; None when none.

    The vanished address is preferred over a still-active duplicate; among several candidates
    the oldest birth wins, so a copied address inherits the original tool's lifetime.
    """
    same = [(addr, row) for addr, row in ledger.items()
            if addr != key and row.get('hash') == digest
            and row.get('rule') == TOOL_STATS_CHANGES_RULE]
    if not same:
        return None
    vanished = [(addr, row) for addr, row in same if addr not in active_keys]
    pool = vanished or same
    pool.sort(key=lambda item: (item[1].get('born') if item[1].get('born') is not None
                                else 10 ** 18, item[0]))
    return pool[0][1]


def _changes_blind_row(row: dict, digest: str, now: float) -> dict:
    """The ledger row of a tool whose history no checkout here holds: nothing known is lost.

    Changed code gets a note with the date alone above the notes already known. The row keeps no
    current rule, so the first run that sees the history fills the texts in.
    """
    notes = list(row.get('notes') or [])
    changed = row.get('changed')
    if row.get('hash') != digest:
        changed = now
        notes.insert(0, {'at': int(now), 'commit': '', 'subject': '', 'body': ''})
    return {'hash': digest, 'born': row.get('born'), 'changed': changed,
            'notes': notes[:TOOL_STATS_CHANGES_NOTES], 'rule': 0}


def _changes_history_dates(need: dict, resolved: dict, hashes: dict, ctx: dict) -> dict:
    """{key: {born, changed}} from full, non-shallow git history for the tools that need it."""
    candidates: dict = {}
    all_places: dict = {}
    for key in need:
        path = resolved.get(key)
        if path is None:
            continue
        places = _changes_history_places(key, path, ctx)
        if not places:
            continue
        matched = [place for place in places
                   if _changes_place_matches_hash(key, hashes.get(key), place)]
        candidates[key] = matched or places
        all_places[key] = places
    if not candidates:
        return {}
    # History is needed for every place, not only the hash-matched ones: a hash match with no
    # commits (an untracked venv copy) must not starve a real checkout whose code moved on.
    by_repo: dict = {}
    for places in all_places.values():
        for place in places:
            repo, rel, folder = place
            by_repo.setdefault(repo, []).append((rel, folder))
    histories: dict = {}
    for repo, targets in by_repo.items():
        wanted = list(dict.fromkeys(targets))
        found = _changes_repo_history(Path(repo), wanted, ctx)
        for rel, folder in wanted:
            dates = found.get((rel, folder))
            if dates is not None:
                histories[(repo, rel, folder)] = dates
    out: dict = {}
    for key in candidates:
        pool = [place for place in candidates[key]
                if histories.get(place) and histories[place].get('depth')] or \
            [place for place in all_places[key]
             if histories.get(place) and histories[place].get('depth')] or all_places[key]
        best = None
        best_place = None
        best_score = None
        for place in pool:
            dates = histories.get(place)
            if dates is None:
                continue
            born = dates.get('born')
            depth = dates.get('depth') or 0
            score = (depth, -(born if born is not None else 10 ** 18))
            if best_score is None or score > best_score:
                best_score = score
                best = {'born': born, 'changed': dates.get('changed'),
                        'notes': dates.get('notes') or [],
                        'birth_commit': dates.get('birth_commit')}
                best_place = place
        if best is not None:
            out[key] = best
            if best_place is not None:
                ctx.setdefault('sources', {})[key] = best_place
    return out


def _changes_history_places(key: str, path: Path, ctx: dict) -> list:
    """All full non-shallow checkout places `(repo, rel, folder)` that could own this tool.

    The file's own checkout answers when it is not shallow. A plugin cache copy, a
    site-packages copy or a shallow checkout falls to full checkouts matched by the package
    name in `pyproject.toml` and the path inside the package. Several checkouts may declare the
    same package; the caller prefers one whose file matches the installed code hash, then the
    longer history.
    """
    target, folder = _changes_tool_target(key, path)
    places: list = []
    seen = set()

    def add(repo, rel: str) -> None:
        if repo is None or not _changes_history_usable(repo, ctx):
            return
        place = (str(repo), rel, folder)
        if place not in seen:
            seen.add(place)
            places.append(place)

    direct = _changes_repo_root(target.parent)
    if direct is not None:
        rel = os.path.relpath(str(target), str(direct)).replace(os.sep, '/')
        add(direct, rel)
    actual = _changes_package_identity(path, target, key)
    if actual is None:
        return places
    for root in _changes_candidate_roots(path, ctx):
        if not root.is_dir():
            continue
        for py_dir, name in _changes_candidate_pyprojects(root, ctx):
            if name != actual[0]:
                continue
            for cand in _changes_candidate_paths(py_dir, actual, target):
                if not cand.exists():
                    continue
                repo = _changes_repo_root(cand.parent if cand.is_file() else cand)
                if repo is None:
                    continue
                rel = os.path.relpath(str(cand), str(repo)).replace(os.sep, '/')
                add(repo, rel)
    return places


def _changes_window_place(key: str, path: Path, ctx: dict, digest: str = '',
                          skip_direct: bool = False, allow_full_checkout: bool = True):
    """The full checkout that supplies a tool's window fields, or None.

    A tool whose own file has usable git history reads it directly. An installed copy
    (site-packages, a plugin cache) or a shallow clone falls to the same matched full checkout
    the lifetime dates come from: the checkout selected by the history pass when it ran, else
    the first candidate whose code fingerprint matches the installed file. With
    `allow_full_checkout` off, only the file's own checkout (or a marketplace-clone mapping)
    answers — a roster row that only a matched checkout would date does not join the list.
    """
    target, folder = _changes_tool_target(key, path)
    direct = _changes_repo_root(target.parent)
    if direct is not None and not skip_direct:
        rel = os.path.relpath(str(target), str(direct)).replace(os.sep, '/')
        return (str(direct), rel, folder)
    if not skip_direct:
        mapped = _changes_git_file(path)
        if mapped is not None:
            repo, rel = mapped
            # A roster-only row takes the marketplace-clone mapping even when shallow
            # (the released rule); a run row prefers a full checkout over a shallow clone.
            if not allow_full_checkout or _changes_history_usable(Path(repo), ctx):
                return (str(repo), rel, folder)
    if not allow_full_checkout:
        return None
    chosen = (ctx.get('sources') or {}).get(key)
    if chosen is not None:
        return chosen
    places = _changes_history_places(key, path, ctx)
    if not places:
        return None
    if digest:
        matched = [place for place in places
                   if _changes_place_matches_hash(key, digest, place)]
        if matched:
            return matched[0]
    return places[0]

def _changes_place_matches_hash(key: str, digest, place) -> bool:
    """Whether the candidate checkout's file has the same code fingerprint as installed."""
    if not digest:
        return False
    repo, rel, _folder = place
    try:
        return _changes_tool_hash(key, Path(repo) / rel) == digest
    except OSError:
        return False


def _changes_history_usable(repo: Path, ctx: dict) -> bool:
    """True only when git explicitly says the repository is not shallow."""
    key = str(repo)
    if key in ctx['shallow']:
        return ctx['shallow'][key]
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    answer = git_command_ask(repo, 'rev-parse', '--is-shallow-repository').strip().lower()
    usable = answer == 'false'
    ctx['shallow'][key] = usable
    return usable


def _changes_candidate_dir(path: Path) -> bool:
    """A bounded sibling-directory candidate: a real folder, not hidden, not a worktree."""
    try:
        return (path.is_dir() and not path.is_symlink() and not path.name.startswith('.')
                and not (path / '.git').is_file())
    except OSError:
        return False


def _changes_candidate_roots(path: Path, ctx: dict) -> list:
    """Full-checkout roots the core knows: universal setting, dependents, marketplaces, projects,
    plus siblings and direct children of every known working checkout (universal, core's own
    source checkout, and directory marketplaces), bounded to those two levels.

    Working checkouts are the checkouts the core actually runs from or that a directory
    marketplace points at. Cache copies, marketplace clones and registered user projects are
    known for package matching, but are never origins of the sibling scan.
    """
    if ctx['checkouts'] is None:
        roots = []
        seen = set()
        working = []
        working_seen = set()

        def usable(value) -> Path | None:
            if not value:
                return None
            try:
                root = Path(str(value)).expanduser()
            except (OSError, TypeError, ValueError):
                return None
            if not root.is_dir() or root.is_symlink() or (root / '.git').is_file():
                return None
            return root

        def add(value) -> None:
            root = usable(value)
            if root is None:
                return
            key = str(root)
            if key not in seen:
                seen.add(key)
                roots.append(root)

        def add_working(value) -> None:
            root = usable(value)
            if root is None:
                return
            key = str(root)
            if key not in working_seen:
                working_seen.add(key)
                working.append(root)
                add(root)

        universal_value = ''
        try:
            from clacoto.tool_.tool_loop_universal import (  # noqa: PLC0415 — optional seam
                UNIVERSAL_CHECKOUT_SETTING)
            universal_value = str(config_setting_get(UNIVERSAL_CHECKOUT_SETTING, default='') or '')
            add_working(universal_value)
        except Exception:  # noqa: BLE001 — missing settings never cost history already known
            pass
        try:
            from clacoto.deploy_.deploy_dependent import deploy_dependent_roots  # noqa: PLC0415
            for root in deploy_dependent_roots():
                add(root)
        except Exception:  # noqa: BLE001 — dependent discovery is best effort
            pass
        try:
            from clacoto.project.project_registry import project_registry_list  # noqa: PLC0415
            for row in project_registry_list():
                add(row.get('root') if isinstance(row, dict) else '')
        except Exception:  # noqa: BLE001 — a broken registry adds no checkout
            pass
        try:
            from clacoto.clacoto.clacoto_journal import clacoto_journal_load  # noqa: PLC0415
            released = sorted({str(row.get('cwd') or '')
                               for row in clacoto_journal_load(kind='deploy.release')})
            for root in released:
                add_working(root)
        except Exception:  # noqa: BLE001 — no journal, no release checkout
            pass
        home = Path(os.environ.get('CLAUDE_CONFIG_DIR')
                    or (Path.home() / '.claude')).expanduser()
        try:
            marketplaces = json.loads(
                (home / 'plugins' / 'known_marketplaces.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            marketplaces = {}
        if isinstance(marketplaces, dict):
            for market, data in marketplaces.items():
                if not isinstance(data, dict):
                    continue
                source = data.get('source')
                if isinstance(source, dict) and source.get('source') == 'directory':
                    add_working(source.get('path'))
                add(data.get('installLocation'))
                add(home / 'plugins' / 'marketplaces' / str(market))
        try:
            from clacoto_tools.config_.config_root import (  # noqa: PLC0415 — worktree -> main
                config_root_layer_checkout, config_root_main_root)
            layer_checkout = config_root_layer_checkout()
            if layer_checkout is not None:
                layer_root = Path(layer_checkout).expanduser()
                if layer_root.is_dir() and 'site-packages' not in layer_root.parts \
                        and 'dist-packages' not in layer_root.parts:
                    try:
                        core_root = Path(config_root_main_root(layer_root))
                    except Exception:  # noqa: BLE001 — a standalone checkout scans itself
                        core_root = layer_root
                    add_working(core_root)
        except Exception:  # noqa: BLE001 — the sibling scan is a best-effort extra
            pass
        for origin in working:
            try:
                origin_clean = origin.resolve()
                children = sorted(origin.iterdir())
            except OSError:
                continue
            for child in children:
                if _changes_candidate_dir(child):
                    add(child)
            try:
                parent = origin.parent
                siblings = sorted(parent.iterdir())
            except OSError:
                siblings = []
            for child in siblings:
                if not _changes_candidate_dir(child):
                    continue
                try:
                    if child.resolve() == origin_clean:
                        continue
                except OSError:
                    continue
                add(child)
                try:
                    grandchildren = sorted(child.iterdir())
                except OSError:
                    grandchildren = []
                for grand in grandchildren:
                    if _changes_candidate_dir(grand):
                        add(grand)
        ctx['checkouts'] = roots
    roots = list(ctx['checkouts'])
    parts = list(path.parts)
    if 'plugins' in parts and 'cache' in parts:
        i, j = parts.index('cache'), parts.index('plugins')
        if i > j and len(parts) > i + 2:
            market = parts[i + 1]
            clone = Path(*parts[:j + 1]) / 'marketplaces' / market
            if clone.is_dir() and clone not in roots:
                roots.append(clone)
    return roots

def _changes_candidate_pyprojects(root: Path, ctx: dict) -> list:
    """[(package root, normalized pyproject name)] for one candidate root; each read once."""
    key = str(root)
    if key in ctx['pyprojects']:
        return ctx['pyprojects'][key]
    found = []
    pyproject = root / 'pyproject.toml'
    if pyproject.is_file():
        try:
            import tomllib  # noqa: PLC0415 — stdlib on the supported interpreters
            data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
        except (OSError, ValueError, ImportError):
            data = {}
        project = data.get('project') if isinstance(data, dict) else None
        name = str(project.get('name') or '') if isinstance(project, dict) else ''
        if name:
            found.append((root, _changes_name_key(name)))
    ctx['pyprojects'][key] = found
    return found


def _changes_name_key(name: str) -> str:
    """PEP-503-ish package key: hyphenated and underscored names are one package."""
    return str(name or '').strip().lower().replace('-', '_').replace('.', '_')


def _changes_package_identity(path: Path, target: Path, key: str):
    """(normalized package name, actual place info) for matching a candidate full checkout."""
    for base in [path.parent, *path.parent.parents]:
        pyproject = base / 'pyproject.toml'
        if pyproject.is_file():
            try:
                import tomllib  # noqa: PLC0415 — stdlib on the supported interpreters
                data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
            except (OSError, ValueError, ImportError):
                continue
            project = data.get('project') if isinstance(data, dict) else None
            name = str(project.get('name') or '') if isinstance(project, dict) else ''
            if name:
                try:
                    rel = target.relative_to(base).as_posix()
                except ValueError:
                    rel = ''
                return (_changes_name_key(name), {'kind': 'relative', 'rel': rel})
    parts = list(path.parts)
    for marker in ('site-packages', 'dist-packages'):
        if marker in parts:
            i = parts.index(marker)
            if i + 2 < len(parts):
                top = parts[i + 1]
                rest = '/'.join(parts[i + 2:])
                if target != path:
                    try:
                        rest = target.relative_to(Path(*parts[:i + 1]) / top).as_posix()
                    except ValueError:
                        pass
                return (_changes_name_key(top), {'kind': 'package', 'top': top,
                                                'rest': rest})
    pieces = str(key or '').split('.')
    if len(pieces) > 1:
        top = pieces[0]
        rest = '/'.join(pieces[1:]) + '.py'
        return (_changes_name_key(top), {'kind': 'package', 'top': top, 'rest': rest})
    return None


def _changes_candidate_paths(py_dir: Path, actual, target: Path) -> list:
    """Concrete paths in a matched candidate package root that could hold the same tool."""
    _name, info = actual
    if info.get('kind') == 'relative':
        rel = info.get('rel') or ''
        return [py_dir / rel] if rel else []
    top = info.get('top') or ''
    rest = info.get('rest') or ''
    return [py_dir / top / rest, py_dir / 'src' / top / rest]


_CHANGES_FILE_HASH_CACHE: dict = {}


def _changes_file_hash(file: Path) -> str:
    """One installed file's fingerprint, cached by (path, mtime, size) so repeat runs only stat."""
    try:
        stat = file.stat()
    except OSError:
        stat = None
    cache_key = None
    if stat is not None:
        cache_key = (str(file), stat.st_mtime_ns, stat.st_size)
        hit = _CHANGES_FILE_HASH_CACHE.get(cache_key)
        if hit is not None:
            return hit
    try:
        raw = file.read_bytes()
    except OSError:
        return ''
    digest = _changes_python_hash_bytes(raw) if file.suffix == '.py' \
        else hashlib.sha256(raw).hexdigest()
    if cache_key is not None:
        if len(_CHANGES_FILE_HASH_CACHE) > 20000:
            _CHANGES_FILE_HASH_CACHE.clear()
        _CHANGES_FILE_HASH_CACHE[cache_key] = digest
    return digest


def _changes_tool_target(key: str, path: Path):
    """`(target, is_folder)` for one tool address and its resolved path.

    A module file is judged by itself even when its address ends `_`: `release_.release_` is
    the file `release_/release_.py`, not its folder with the neighbour `release_prod.py`.
    A package folder with a same-named module is judged by that module too; only a package
    without such a module file hashes its whole non-test `.py` tree.
    """
    if path.is_dir():
        namesake = path / f'{path.name}.py'
        if namesake.is_file():
            return namesake, False
        return path, True
    return path, False


def _changes_tool_hash(key: str, path: Path) -> str:
    """Code fingerprint: AST for a Python file, sorted .py files for a real package, bytes else."""
    target, folder = _changes_tool_target(key, path)
    if folder:
        return _changes_folder_hash(target)
    return _changes_file_hash(target)


def _changes_folder_hash(folder: Path) -> str:
    """Hash every non-test `.py` under a folder, sorted by relative name."""
    rows = []
    try:
        files = sorted(folder.rglob('*.py'),
                       key=lambda one: one.relative_to(folder).as_posix())
    except OSError:
        files = []
    for file in files:
        rel = file.relative_to(folder).as_posix()
        if _changes_is_test(rel):
            continue
        rows.append(f'{rel}\0{_changes_file_hash(file)}')
    return hashlib.sha256('\n'.join(rows).encode('utf-8')).hexdigest()


def _changes_is_test(rel: str) -> bool:
    """Whether a relative path belongs to tests (excluded from a folder tool's code hash)."""
    parts = [one for one in str(rel).replace('\\', '/').split('/') if one]
    if any(one in ('tests', 'test') for one in parts[:-1]):
        return True
    name = parts[-1] if parts else ''
    return name.endswith('_test.py') or name.startswith('test_')


_CHANGES_PY_HASH_CACHE: dict = {}
_CHANGES_PY_FINGERPRINT_CACHE: dict = {}


class _ChangesCodeStripper(ast.NodeTransformer):
    """Drop docstrings and every Import/ImportFrom statement from a Python tree in one pass."""

    def __init__(self, collect_imports: bool = False):
        self.collect_imports = collect_imports
        self.imports: list = []

    @staticmethod
    def strip_docstring(node) -> None:
        if node.body and isinstance(node.body[0], ast.Expr) \
                and isinstance(node.body[0].value, ast.Constant) \
                and isinstance(node.body[0].value.value, str):
            node.body.pop(0)

    def visit_Module(self, node):
        self.strip_docstring(node)
        return self.generic_visit(node)

    def visit_ClassDef(self, node):
        self.strip_docstring(node)
        return self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self.strip_docstring(node)
        return self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node):
        self.strip_docstring(node)
        return self.generic_visit(node)

    def visit_Import(self, node):
        if self.collect_imports:
            self.imports.append(ast.dump(node, annotate_fields=True, include_attributes=False))
        return None

    def visit_ImportFrom(self, node):
        if self.collect_imports:
            self.imports.append(ast.dump(node, annotate_fields=True, include_attributes=False))
        return None


def _changes_python_tree(raw: bytes):
    """Parse Python bytes with their declared encoding."""
    lines = raw.splitlines(keepends=True)
    try:
        encoding = tokenize.detect_encoding(iter(lines).__next__)[0]
    except (StopIteration, SyntaxError):
        encoding = 'utf-8'
    text = raw.decode(encoding, errors='replace')
    return ast.parse(text)


def _changes_python_hash_bytes(raw: bytes) -> str:
    """SHA-256 of the Python AST with docstrings, imports and positions removed."""
    hit = _CHANGES_PY_HASH_CACHE.get(raw)
    if hit is not None:
        return hit
    try:
        tree = _changes_python_tree(raw)
        _ChangesCodeStripper().visit(tree)
        dumped = ast.dump(tree, annotate_fields=True, include_attributes=False)
        digest = hashlib.sha256(dumped.encode('utf-8')).hexdigest()
    except (SyntaxError, IndentationError, ValueError, UnicodeError):
        digest = hashlib.sha256(raw).hexdigest()
    if len(_CHANGES_PY_HASH_CACHE) > 10000:
        _CHANGES_PY_HASH_CACHE.clear()
    _CHANGES_PY_HASH_CACHE[raw] = digest
    return digest


def _changes_python_fingerprints(raw: bytes):
    """`(code, text, imports)` digests: code ignores imports/docstrings/positions, text at
    top of that blanks every string constant, imports is the dump of the import statements."""
    hit = _CHANGES_PY_FINGERPRINT_CACHE.get(raw)
    if hit is not None:
        return hit
    try:
        tree = _changes_python_tree(raw)
        stripper = _ChangesCodeStripper(collect_imports=True)
        stripper.visit(tree)
        imports_digest = hashlib.sha256(
            '\n'.join(stripper.imports).encode('utf-8')).hexdigest()
        code = hashlib.sha256(
            ast.dump(tree, annotate_fields=True, include_attributes=False)
            .encode('utf-8')).hexdigest()
        _changes_blank_strings(tree)
        text = hashlib.sha256(
            ast.dump(tree, annotate_fields=True, include_attributes=False)
            .encode('utf-8')).hexdigest()
    except (SyntaxError, IndentationError, ValueError, UnicodeError):
        code = hashlib.sha256(raw).hexdigest()
        text = code
        imports_digest = ''
    result = (code, text, imports_digest)
    if len(_CHANGES_PY_FINGERPRINT_CACHE) > 10000:
        _CHANGES_PY_FINGERPRINT_CACHE.clear()
    _CHANGES_PY_FINGERPRINT_CACHE[raw] = result
    return result


def _changes_change_kind(before: bytes, after: bytes) -> str:
    """`text`, `import`, `code` or `same` for two versions of one Python file."""
    first = _changes_python_fingerprints(before)
    second = _changes_python_fingerprints(after)
    if first[0] != second[0]:
        return 'text' if first[1] is not None and first[1] == second[1] else 'code'
    if first[2] is not None and second[2] is not None and first[2] != second[2]:
        return 'import'
    return 'same'


def _changes_blank_strings(tree) -> None:
    """Replace every string constant value with an empty string in place."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            node.value = ''


def _changes_roster_file(key: str, roster_entries: list):
    """Resolve a historical/alias key through the roster's own module files."""
    if not roster_entries:
        return None
    exact = None
    matches = []
    for rkey, path, _side in roster_entries:
        if rkey == key:
            exact = path
            break
        if key.endswith('.' + rkey) or rkey.endswith('.' + key):
            matches.append((rkey, path))
    if exact is not None:
        return exact
    if not matches:
        return None
    first = key.split('.', 1)[0]
    scored = []
    for rkey, path in matches:
        score = len(rkey.split('.'))
        if first and first in str(path):
            score += 100
        scored.append((score, rkey, path))
    scored.sort(key=lambda row: (row[0], row[1]))
    if len(scored) > 1 and scored[-1][0] == scored[0][0]:
        return None
    return scored[-1][2]


def _changes_package_file(key: str, cwd: str):
    """A package tool's installed module under the project's venv site-packages."""
    parts = str(key or '').split('.')
    if len(parts) < 2 or not cwd:
        return None
    bases = []
    root = Path(cwd)
    for pattern in ('.venv/lib/python*/site-packages', 'venv/lib/python*/site-packages',
                    'lib/python*/site-packages', '.venv/lib64/python*/site-packages',
                    'site-packages'):
        try:
            bases.extend(sorted(root.glob(pattern)))
        except OSError:
            pass
    for base in bases:
        for module in (parts, parts[:-1]):
            if not module:
                continue
            candidate = base.joinpath(*module)
            if candidate.with_suffix('.py').is_file():
                return candidate.with_suffix('.py')
            if candidate.is_dir():
                return candidate
    return None


def _changes_repo_history(repo: Path, targets: list, ctx: dict) -> dict:
    """{(rel, is_folder): {born, changed, notes, depth}} for all targets in one repo.

    `born` and `changed` are exactly the first fingerprint difference (newest first) as before;
    `notes` carries up to `TOOL_STATS_CHANGES_NOTES` code-change commits, newest first, plus the
    creating commit when fewer code changes are found. A text-only change (strings alone) counts
    unless the same commit is text-only or import-only for more than
    `TOOL_STATS_CHANGES_MASS_TOOLS` tools of the repository. Commit messages are fetched with
    one git call for the whole repository.
    """
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    out = git_command_ask(repo, 'log', '--no-merges', '-M',
                          '--format=COMMIT%x09%H%x09%at', '--name-status')
    files = {rel for rel, is_folder in targets if not is_folder}
    folders = {rel for rel, is_folder in targets if is_folder}
    detail = _changes_repo_versions_detail(out, files, folders)
    specs = []
    seen_specs = set()

    def add_spec(spec: str) -> None:
        if spec not in seen_specs:
            seen_specs.add(spec)
            specs.append(spec)

    file_rows = {}
    for rel, rows in detail['files'].items():
        file_rows[rel] = []
        for commit, at, path_at_commit in rows:
            spec = f'{commit}:{path_at_commit}'
            add_spec(spec)
            file_rows[rel].append((at, spec, commit))
    folder_rows = {}
    for rel in sorted(detail['folders']):
        rows = []
        for commit, at in detail['folders'][rel]:
            names = git_command_ask(repo, 'ls-tree', '-r', '-z', '--name-only', commit,
                                    '--', rel)
            folder_dir = rel.rstrip('/') + '/'
            file_specs = []
            for path in sorted(one for one in names.split('\0') if one):
                if not path.startswith(folder_dir) or not path.endswith('.py'):
                    continue
                sub = path[len(folder_dir):]
                if _changes_is_test(sub):
                    continue
                spec = f'{commit}:{path}'
                add_spec(spec)
                file_specs.append((sub, spec))
            rows.append((at, commit, file_specs))
        folder_rows[rel] = rows
    blobs = _changes_git_blobs(repo, specs)
    transitions: dict = {}
    file_seen: dict = {}
    for rel, rows in file_rows.items():
        seq = []
        prev = None
        seen = False
        for at, spec, commit in rows:
            content = blobs.get(spec)
            if content is None:
                continue
            seen = True
            if Path(rel).suffix == '.py':
                code, text, _imports = _changes_python_fingerprints(content)
            else:
                code = hashlib.sha256(content).hexdigest()
                text = None
            if prev is not None and prev[0] != code:
                text_only = prev[1] is not None and text is not None and prev[1] == text
                seq.append({'commit': prev[2], 'at': prev[3], 'text_only': text_only})
            prev = (code, text, commit, at)
        transitions[(rel, False)] = seq
        file_seen[rel] = seen
    folder_seen: dict = {}
    for rel, rows in folder_rows.items():
        seq = []
        prev = None
        seen = False
        for at, commit, file_specs in rows:
            seen = True
            parts_code = []
            parts_text = []
            for sub, spec in file_specs:
                content = blobs.get(spec)
                if content is None:
                    code = text = ''
                else:
                    code, text_fp, _imports = _changes_python_fingerprints(content)
                    text = text_fp if text_fp is not None else code
                parts_code.append(f'{sub}\0{code}')
                parts_text.append(f'{sub}\0{text}')
            fp = hashlib.sha256('\n'.join(parts_code).encode('utf-8')).hexdigest()
            text_fp = hashlib.sha256('\n'.join(parts_text).encode('utf-8')).hexdigest()
            if prev is not None and prev[0] != fp:
                seq.append({'commit': prev[2], 'at': prev[3],
                            'text_only': prev[1] == text_fp})
            prev = (fp, text_fp, commit, at)
        transitions[(rel, True)] = seq
        folder_seen[rel] = seen
    candidate = {entry['commit'] for seq in transitions.values()
                 for entry in seq if entry['text_only']}
    mass = _changes_mass_commits(repo, candidate, detail.get('commits', {}))
    out_dates: dict = {}

    # Versions are newest-first: collect every kept fingerprint difference (newest first) up to
    # the notes cap — the first difference is `changed`, exactly as before, but the walk goes on
    # for the notes behind it. A new tool always ends with its creating commit, however many
    # changes followed it.
    def note_pairs(diffs, seen, birth_commit, birth_at, kind_new):
        named = kind_new and seen and birth_commit
        pairs = [pair for pair in diffs if not named or pair[0] != birth_commit]
        if not named:
            return pairs[:TOOL_STATS_CHANGES_NOTES]
        return pairs[:TOOL_STATS_CHANGES_NOTES - 1] + [(birth_commit, birth_at)]

    def kept(seq):
        return [(entry['commit'], entry['at']) for entry in seq
                if not (entry['text_only'] and entry['commit'] in mass)]

    def kind_new(born, changed):
        return changed is None or (born is not None
                                   and changed <= born + TOOL_STATS_CHANGES_NEW_DAY) \
                        or _changes_is_new(born, ctx['now'])

    for rel, rows in file_rows.items():
        diffs = kept(transitions[(rel, False)])
        born = detail['oldest_files'].get(rel)
        changed = diffs[0][1] if diffs else None
        out_dates[(rel, False)] = {
            'born': born,
            'changed': changed,
            'depth': len(rows),
            'birth_commit': detail['oldest_file_commits'].get(rel),
            'commits': note_pairs(diffs, file_seen.get(rel, False),
                                  detail['oldest_file_commits'].get(rel), born,
                                  kind_new(born, changed)),
        }
    for rel, rows in folder_rows.items():
        diffs = kept(transitions[(rel, True)])
        born = detail['oldest_folders'].get(rel)
        changed = diffs[0][1] if diffs else None
        out_dates[(rel, True)] = {
            'born': born,
            'changed': changed,
            'depth': len(rows),
            'birth_commit': detail['oldest_folder_commits'].get(rel),
            'commits': note_pairs(diffs, folder_seen.get(rel, False),
                                  detail['oldest_folder_commits'].get(rel), born,
                                  kind_new(born, changed)),
        }
    wanted_ids = list(dict.fromkeys(commit for entry in out_dates.values()
                                    for commit, _at in entry['commits']))
    messages = _changes_commit_messages(repo, wanted_ids)
    for entry in out_dates.values():
        notes = []
        for commit, at in entry.pop('commits'):
            subject, body = _changes_message_parts(messages.get(commit, ''))
            notes.append({'at': int(at), 'commit': commit[:9], 'subject': subject,
                          'body': body})
        entry['notes'] = notes
    return out_dates


def _changes_mass_commits(repo: Path, candidates: set, commits: dict) -> set:
    """Commits in `candidates` touching more than the mass limit of tools without code changes.

    The count covers every non-test `.py` file of the commit whose code did not change
    (docstring-, comment-, import- or string-only together), not only the tools asked for.
    """
    if not candidates:
        return set()
    specs: list = []
    seen: set = set()

    def add_spec(spec: str) -> None:
        if spec not in seen:
            seen.add(spec)
            specs.append(spec)

    pairs: dict = {}
    for commit in sorted(candidates):
        info = commits.get(commit)
        if not info:
            continue
        rows = []
        for status, old, new in info.get('touched', []):
            kind = status[:1]
            if kind == 'R':
                old_path = old
            elif kind == 'M':
                old_path = new
            else:
                continue
            if not new.endswith('.py') or _changes_is_test(new):
                continue
            old_spec = f'{commit}^:{old_path}'
            new_spec = f'{commit}:{new}'
            add_spec(old_spec)
            add_spec(new_spec)
            rows.append((old_spec, new_spec))
        pairs[commit] = rows
    blobs = _changes_git_blobs(repo, specs)
    mass = set()
    for commit, rows in pairs.items():
        count = 0
        for old_spec, new_spec in rows:
            before = blobs.get(old_spec)
            after = blobs.get(new_spec)
            if before is None or after is None:
                continue
            if _changes_change_kind(before, after) != 'code':
                count += 1
        if count > TOOL_STATS_CHANGES_MASS_TOOLS:
            mass.add(commit)
    return mass


# Trailer lines a commit message carries that are not body prose.
_CHANGES_TRAILERS = ('Co-Authored-By:', 'Signed-off-by:', 'Removes test:')


def _changes_commit_messages(repo: Path, commit_ids: list) -> dict:
    """{commit: raw message} for all ids in ONE `git log --no-walk` call (NUL/FS separators)."""
    if not commit_ids:
        return {}
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam
    out = git_command_ask(repo, 'log', '--no-walk', '--format=%H%x00%B%x1e', *commit_ids)
    found = {}
    for chunk in out.split('\x1e'):
        if '\x00' not in chunk:
            continue
        cid, message = chunk.split('\x00', 1)
        cid = cid.strip()
        if cid:
            found[cid] = message
    return found


def _changes_message_parts(message: str):
    """(subject, body) from a raw commit message: first line, capped, trailers dropped.

    Subject at most 200 characters, body at most 1000; blank edges stripped; `body` is `''`
    when there is none.
    """
    lines = message.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return '', ''
    subject = lines[0].strip()[:200]
    body_lines = [line for line in lines[1:]
                  if not line.startswith(_CHANGES_TRAILERS)]
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    while body_lines and not body_lines[-1].strip():
        body_lines.pop()
    return subject, '\n'.join(body_lines)[:1000]


def _changes_repo_versions_detail(out: str, files: set, folders: set) -> dict:
    """Versions for files `(commit, at, path)` and folders `(commit, at)` from one log text."""
    file_versions = {rel: [] for rel in files}
    folder_versions = {rel: [] for rel in folders}
    oldest_files = {rel: None for rel in files}
    oldest_folders = {rel: None for rel in folders}
    oldest_file_commits = {rel: '' for rel in files}
    oldest_folder_commits = {rel: '' for rel in folders}
    ids_by_path = {rel: {rel} for rel in files}
    stamp = None
    commit = ''
    touched = []
    commits: dict = {}

    def finish() -> None:
        if stamp is None:
            return
        if commit:
            commits[commit] = {'at': stamp, 'touched': list(touched)}
        touched_paths = []
        for status, old, new in touched:
            touched_paths.extend([old, new])
            if status == 'R':
                moved = ids_by_path.pop(new, set())
                if moved:
                    for tid in list(moved):
                        if len(file_versions[tid]) < TOOL_STATS_CHANGES_HISTORY_VERSIONS:
                            file_versions[tid].append((commit, stamp, new))
                        oldest_files[tid] = stamp
                        oldest_file_commits[tid] = commit
                    ids_by_path.setdefault(old, set()).update(moved)
            elif status in ('A', 'M'):
                ids = ids_by_path.get(new)
                if ids:
                    for tid in list(ids):
                        if len(file_versions[tid]) < TOOL_STATS_CHANGES_HISTORY_VERSIONS:
                            file_versions[tid].append((commit, stamp, new))
                        oldest_files[tid] = stamp
                        oldest_file_commits[tid] = commit
        clean = [one for one in touched_paths if one]
        for rel in folders:
            prefix = rel.rstrip('/') + '/'
            if any(one == rel or one.startswith(prefix) for one in clean):
                if len(folder_versions[rel]) < TOOL_STATS_CHANGES_HISTORY_VERSIONS:
                    folder_versions[rel].append((commit, stamp))
                oldest_folders[rel] = stamp
                oldest_folder_commits[rel] = commit

    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        if len(parts) >= 3 and parts[0] == 'COMMIT':
            finish()
            touched = []
            commit = parts[1]
            try:
                stamp = int(parts[2])
            except ValueError:
                stamp = None
            continue
        if stamp is None:
            continue
        status = parts[0]
        if status[:1] == 'R' and len(parts) >= 3:
            touched.append(('R', parts[1], parts[2]))
        elif status[:1] in ('A', 'M') and len(parts) >= 2:
            touched.append((status[:1], parts[1], parts[1]))
    finish()
    return {'files': file_versions, 'folders': folder_versions,
            'oldest_files': oldest_files, 'oldest_folders': oldest_folders,
            'oldest_file_commits': oldest_file_commits,
            'oldest_folder_commits': oldest_folder_commits, 'commits': commits}


def _changes_git_blobs(repo: Path, specs: list) -> dict:
    """Read all requested `commit:path` blobs through one `git cat-file --batch` process."""
    if not specs:
        return {}
    payload = ''.join(spec + '\n' for spec in specs).encode('utf-8')
    try:
        done = subprocess.run(['git', 'cat-file', '--batch'], cwd=str(repo), input=payload,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
        raw = done.stdout
    except OSError:
        return {}
    out = {}
    pos = 0
    for spec in specs:
        newline = raw.find(b'\n', pos)
        if newline < 0:
            break
        header = raw[pos:newline].decode('utf-8', 'replace')
        pos = newline + 1
        parts = header.split()
        if len(parts) >= 3 and parts[1] in ('blob', 'tree', 'commit'):
            try:
                size = int(parts[2])
            except ValueError:
                break
            content = raw[pos:pos + size]
            pos += size
            if raw[pos:pos + 1] == b'\n':
                pos += 1
            out[spec] = content
        else:
            out[spec] = None
    return out


def _changes_fill_window(meta_map: dict, resolved: dict, since: float, until: float,
                         roster_entries: list, changed_meta: dict, ctx: dict,
                         hashes: dict) -> None:
    """The in-window fields (`added`/`commits`/`last`/`git`/`repo`/`cids`) into the item meta.

    Installed copies without usable git take these fields from the matched full checkout the
    lifetime dates come from. Targets are grouped by repository so one git log answers every
    tool of that repository.
    """
    by_repo: dict = {}

    def add_target(key: str, path: Path, digest: str, side=None,
                   allow_full_checkout: bool = True) -> None:
        place = _changes_window_place(key, path, ctx, digest,
                                      allow_full_checkout=allow_full_checkout)
        if place is None:
            return
        repo, rel, _folder = place
        by_repo.setdefault(repo, []).append((key, rel, side, path, digest))

    for key in meta_map:
        found = resolved.get(key)
        if found is not None:
            add_target(key, found, hashes.get(key, ''))
    for key, file, side in roster_entries:
        if key not in meta_map:
            # Here a roster-only row joins the list only on its own git (or a marketplace-clone
            # mapping); a tool listed as new joins later, by its ledger row.
            add_target(key, Path(str(file)), hashes.get(key, ''), side,
                       allow_full_checkout=False)

    def apply(groups: dict, allow_fallback: bool) -> None:
        fallback: dict = {}
        for repo, pairs in groups.items():
            answer = _changes_repo_log(repo, since, until)
            if answer is None:
                continue
            rows, tracked, shallow = answer
            ctx.setdefault('shallow', {})[str(Path(repo))] = not shallow
            if shallow and allow_fallback:
                for key, rel, side, path, digest in pairs:
                    alt = _changes_window_place(key, path, ctx, digest, skip_direct=True,
                                                allow_full_checkout=side is None)
                    if alt is None:
                        fallback.setdefault(repo, []).append((key, rel, side, path, digest))
                        continue
                    alt_repo, alt_rel, _folder = alt
                    if alt_repo == repo:
                        fallback.setdefault(repo, []).append((key, rel, side, path, digest))
                        continue
                    fallback.setdefault(alt_repo, []).append(
                        (key, alt_rel, side, path, digest))
                continue
            _apply_window_answer(meta_map, repo, pairs, rows, tracked, shallow, changed_meta)
        if fallback and allow_fallback:
            apply(fallback, False)

    apply(by_repo, True)


def _apply_window_answer(meta_map: dict, repo: str, pairs: list, rows: dict, tracked: set,
                         shallow: bool, changed_meta: dict) -> None:
    """Fill one repository's window answer into its tool rows (and roster-only rows)."""
    for key, rel, side, _path, _digest in pairs:
        events = rows.get(rel) or []
        repo_name = _changes_package_name(Path(repo) / rel, repo)
        if side is not None:
            if not events:
                continue
            meta = {'origin': side, 'git': True, 'never_run': True, 'repo': repo_name}
            if not shallow:
                added = sorted(ts for ts, _s, _c in events if _s[:1] == 'A')
                if added:
                    meta['added'] = added[0]
            _fill_changes(meta, events)
            if key in changed_meta:
                meta['changed'] = changed_meta[key]
            meta_map[key] = meta
            continue
        meta = meta_map[key]
        meta['git'] = rel in tracked or bool(events)
        meta['repo'] = repo_name
        if not shallow:
            added = sorted(ts for ts, _s, _c in events if _s[:1] == 'A')
            if added:
                meta['added'] = added[0]
        if events:
            _fill_changes(meta, events)

def _fill_changes(meta: dict, events: list) -> None:
    """The window's commits of one file into the meta: dates (`commits`/`last`, newest first,
    capped) and the short commit ids (`cids`) — the id is what lets the roster fold a bulk
    change: tools whose `cids` share one id were touched by the SAME commit (owner 20.12)."""
    stamps = sorted(((ts, cid) for ts, _s, cid in events if ts), reverse=True)
    meta['commits'] = sorted(ts for ts, _c in stamps[:TOOL_STATS_CHANGES_COMMITS])
    if stamps:
        meta['last'] = stamps[0][0]
        seen: list = []
        for _ts, cid in stamps:
            if cid and cid not in seen:
                seen.append(cid)
        meta['cids'] = seen[:TOOL_STATS_CHANGES_CIDS]


def _changes_git_file(path: Path):
    """(repo root, path relative to it) for a tool file; None when no git checkout owns it.

    Search: tool file to its repository, plugin install cache dir to marketplace clone.

    The file's own checkout answers first. A version dir of a plugin install
    (`…/plugins/cache/<market>/<plugin>/<version>/…`) is a copy, not a repository — the clone
    the install came from is: `…/plugins/marketplaces/<market>/…` carries the same tree (a
    single-plugin marketplace holds the floors at its root, a multi-plugin one under the
    plugin's folder). The shape names the layout; no plugin is hard-coded.
    """
    repo = _changes_repo_root(path.parent)
    if repo is not None:
        return repo, os.path.relpath(str(path), str(repo)).replace(os.sep, '/')
    parts = list(path.parts)
    if 'plugins' not in parts or 'cache' not in parts:
        return None
    i, j = parts.index('cache'), parts.index('plugins')
    if i <= j or len(parts) <= i + 4:
        return None
    market, plugin, tail = parts[i + 1], parts[i + 2], parts[i + 4:]
    base = Path(*parts[:j + 1]) / 'marketplaces' / market
    if _changes_repo_root(base) is None:
        return None
    for rel in ('/'.join([plugin, *tail]), '/'.join(tail)):
        if (base / rel).is_file():
            return base, rel
    return None


def _changes_module_file(key: str, cwd: str = ''):
    """The file a run key names: the tool's own project roots first, then the layer floors.

    Search: resolve run key to module file, project tool file lookup.

    A key is a module address (`tool_.tool_find`) or a function address (`tool_find.tool_find`):
    the last segment is tried as the function too. None — no file answers (the caller skips it).
    A project tool lives under `.clacoto/tools`, `.clacoto`, or the legacy roots — the project's
    tool directories, not the project root itself, are the cores the module resolver reads.
    """
    try:
        from clacoto_tools.path import clacoto_path_module_path  # noqa: PLC0415 — the layout seam
    except ImportError:
        return None
    roots: list = []
    if cwd:
        top = _changes_repo_root(Path(cwd))
        if top is not None:
            try:
                from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
                package = Path(config_root_project(cwd, git_root=top)['project_root'])
            except Exception:                # noqa: BLE001 — project resolution is failure-soft
                package = top
            try:
                from clacoto.project.project import clacoto_tool_dirs  # noqa: PLC0415
                roots.extend(str(one) for one in clacoto_tool_dirs(package))
            except Exception:                # noqa: BLE001 — project resolution is failure-soft
                pass
            roots.append(str(package))     # a project tool lives in its own package first
    roots.append(None)                 # then the layer checkout and the plugin floors
    folder_key = str(key).endswith('_')
    for core in roots:
        for cand in ([key, key.rsplit('.', 1)[0]] if '.' in key else [key]):
            try:
                hit = clacoto_path_module_path(cand, core)
            except Exception:                    # noqa: BLE001 — resolution is context, never fatal
                hit = None
            if hit is None:
                continue
            path = Path(str(hit))
            if folder_key or not path.is_dir():
                return path
    return _changes_installed_module_file(key, folder_key)


def _changes_installed_module_file(key: str, folder_key: bool):
    """Resolve a run key under the installed core or tools package without importing it.

    Journal keys lost one package prefix (`clacoto.` or `clacoto_tools.`), and the installed
    core has a nested `clacoto` subpackage; try the key as given and with each package prefix
    under the installed package root, following the same `.py` / package-folder rules.
    """
    candidates = []
    for module in (key, 'clacoto.' + key, 'clacoto_tools.' + key):
        if module and module not in candidates:
            candidates.append(module)
    roots = []
    try:
        import clacoto as core_pkg  # noqa: PLC0415 — its file names the installed core root
        core_file = getattr(core_pkg, '__file__', None)
        if core_file:
            roots.append(('clacoto', Path(core_file).resolve().parent))
    except Exception:                    # noqa: BLE001 — no installed core, no fallback
        pass
    try:
        import clacoto_tools.path as tools_path  # noqa: PLC0415 — the installed universal package
        tools_file = getattr(tools_path, '__file__', None)
        if tools_file:
            roots.append(('clacoto_tools', Path(tools_file).resolve().parent))
    except Exception:                    # noqa: BLE001 — no installed tools, no fallback
        pass
    for module in candidates:
        parts = [part for part in str(module).split('.') if part]
        if not parts:
            continue
        for prefix, root in roots:
            if parts[0] == prefix:
                rel = parts[1:]
            elif prefix == 'clacoto':
                rel = parts
            else:
                continue
            if not rel:
                continue
            target = root.joinpath(*rel)
            if target.with_suffix('.py').is_file():
                return target.with_suffix('.py')
            if folder_key and target.is_dir() and (target / '__init__.py').is_file():
                return target
    return None


def _changes_repo_root(folder: Path):
    """Walk up to the folder that owns the git repository of this file (a worktree dir counts).

    Search: file to its git repo, nearest checkout directory.

    The git root stays the log and path-consistency scope: `git log --name-status`
    reports repository-relative paths. The project root is resolved separately for
    project-tool lookup and the `repo` column (`_changes_package_name`).
    A package installed into an environment that stands inside a project is not that project's
    file: the walk ends at its `site-packages`.
    """
    folder = Path(folder)
    for base in [folder, *folder.parents]:
        if (base / '.git').exists():
            return base
        if base.name in ('site-packages', 'dist-packages'):
            return None
    return None


def _changes_package_name(path: Path, repo) -> str:
    """The project root's folder name for the `repo` column, else the git repository name."""
    try:
        from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
        place = config_root_project(path, git_root=repo)
        return Path(place['project_root']).name
    except Exception:                    # noqa: BLE001 — label fallback stays safe
        return Path(repo).name


def _changes_repo_log(repo: Path, since: float, until: float):
    """({path: [(epoch, status, short-cid)]} over the window, {tracked}, shallow); None when git refuses.

    The answer is cached per (repo, HEAD, window): the hourly refresh reads git ONCE per repository.
    A shallow repository answers `shallow=True`, which suppresses `added`: its boundary commit is
    not a birth.
    """
    from clacoto_tools.git_.git_command import git_command_ask  # noqa: PLC0415 — the git seam, lazily
    head = git_command_ask(repo, 'rev-parse', 'HEAD')
    if not head:
        return None                        # not a repository (or git refused) — nothing to read
    key = (str(repo), head, int(since), int(until))
    if key in _changes_log_cache:
        return _changes_log_cache[key]
    shallow = git_command_ask(repo, 'rev-parse', '--is-shallow-repository').strip().lower() \
        == 'true'
    out = git_command_ask(repo, 'log', '--no-merges', f'--since=@{int(since)}',
                          f'--until=@{int(until)}', '--pretty=format:%H%x09%at', '--name-status')
    rows: dict = {}
    stamp = None
    cid = ''
    for line in out.splitlines():
        if not line.strip():
            continue
        head_parts = line.split('\t')
        if len(head_parts) == 2 and len(head_parts[0]) == 40:
            try:
                stamp = int(head_parts[1])
            except ValueError:
                stamp = None
            cid = head_parts[0][:8]        # the short id the roster folds bulk changes by
            continue
        if stamp is None:
            continue
        parts = line.split('\t')
        status = parts[0]
        if len(parts) >= 3 and status[:1] in ('R', 'C'):
            # a rename/edit of the NEW path: the file's history follows it (not a fresh birth)
            rows.setdefault(parts[2], []).append((stamp, status, cid))
        elif len(parts) >= 2 and status[:1] in ('A', 'M'):
            rows.setdefault(parts[1], []).append((stamp, status, cid))
    listing = git_command_ask(repo, 'ls-files', '-z', '--full-name')
    tracked = {p for p in listing.split('\0') if p}
    answer = (rows, tracked, shallow)
    _changes_log_cache[key] = answer
    if len(_changes_log_cache) > 16:       # the refresh touches few repos; the cache must not roam
        _changes_log_cache.clear()
        _changes_log_cache[key] = answer
    return answer
