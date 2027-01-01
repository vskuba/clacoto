"""Search memory M5: learned outcomes improve the tools — the decision material and the apply command.

Search: memory improves the tools, learned outcome decisions feed, improve description from memory,
create tool from repeated own code, avoid penalty proposal, apply a search line improvement,
redundant learned record fades, forget a memory record by id, edit the outcome phrase by id.
Documentation: tool_usage

The read side (`tool_find_memory`) shows what was learned; this module turns the trusted outcomes
into tool-improvement proposals for `cct usage` (design §1 P5). Nothing is auto-applied: every
decision is a proposal in the report. Three feeds:

* other-tool — the solver used tool T but the search did not put T confident on top: an
  `improve_description` proposal for T with the exact English words to add to its `Search:` line
  (taken from the queries that led to the outcome, values masked, no project data). Once T ranks
  confident for those queries by itself, the record is marked redundant (`local/`) and fades —
  memory must not become a crutch hiding a ranking that now works.
* own-code / shell repeated for one intent (a trusted record, or 3+ identical successful drafts) —
  a `create` proposal: a new tool with the record's Do/Look as the draft task, placed layer vs
  project by the tool-new skill rule (project ties → project; clearly generic → layer; doubt → project).
* Avoid — the search wrongly offered tool W for the intent: a small bounded (intent, tool) penalty
  in the ranking (`tool_find_memory`, demotes but never hides W) plus an `improve_description`
  proposal to clarify W so it stops being offered for this intent.

Applying an other-tool `improve_description` proposal is ONE command (`tool_usage_memory_apply`,
wired as `cct usage --apply <id>`): it appends the proposed words to T's `Search:` line and runs the
probe check; when T then ranks confident for the queries, the record is marked redundant. The trusted
pattern record is never rewritten by the apply — only the tool's docstring and the machine-local
redundant mark.

A person manages the records themselves by id (`tool_usage_memory_forget`, `tool_usage_memory_edit`
— the dashboard's `/action/memory` forwarders): forget removes the pattern and its local state,
edit replaces the Outcome phrase through the same lint the writer uses. Nothing else is auto-applied.
"""
import ast
import os
import re

from pathlib import Path

from clacoto.tool_.outcome.outcome import (OUTCOME_PLACEHOLDER, OutcomeRecord,
                                           outcome_lint, outcome_phrase, outcome_placeholders,
                                           outcome_stale_tools_all)
from clacoto.tool_.outcome.outcome_store import (outcome_store_dirs, outcome_store_local_drop,
                                                 outcome_store_local_list, outcome_store_local_load,
                                                 outcome_store_trusted_drop, outcome_store_trusted_load,
                                                 outcome_store_trusted_one, outcome_store_trusted_path,
                                                 outcome_store_trusted_save)
# The report halves of the usage family reach each other through the sections table, not through
# imports: this tile reads the decisions report and its naming rule from the table, and contributes
# its own apply step there (`tool_usage_sections`).
from clacoto.tool_.tool_usage_sections import tool_usage_sections_get

# A create proposal needs the intent solved by hand repeatedly: a trusted own-code/shell record
# (proven by a confirming line or two successful repeats — the M2 trust law) counts as 2+, an
# unproven draft needs three identical successful repeats before a tool is worth proposing.
TOOL_USAGE_MEMORY_CREATE_TRUSTED = 2
TOOL_USAGE_MEMORY_CREATE_DRAFTS = 3
# The proposed Search words are cut to this many phrases — a Search line stays a handful of intents.
TOOL_USAGE_MEMORY_WORDS_MAX = 4
# A memory record id: the intent id (`outcome_intent_id`) — 16 hex chars, the store's file stem.
TOOL_USAGE_MEMORY_INTENT_ID = re.compile(r'[0-9a-f]{16}')


def tool_usage_memory_records(root=None) -> list:
    """The project's trusted outcomes with their machine-local state, oldest intent first.

    Search: trusted outcomes for the decisions feed, learned records with local state, memory feed material

    Each item `{intent, data, record, state, redundant}`: `data` the trusted pattern dict, `record`
    the OutcomeRecord, `state` the `local/` evidence (counters, drafts, timestamps), `redundant`
    whether the record already faded (its tool ranks confident alone). No `.clacoto/` store — empty.
    Drafts are read separately by the create feed (`tool_usage_memory_drafts`); this is the trusted half.
    """
    from clacoto.tool_.tool_find_memory import tool_find_memory_redundant
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return []
    root = dirs[0]
    out = []
    for intent, data in sorted(outcome_store_trusted_load(root).items()):
        out.append({'intent': intent, 'data': data, 'record': OutcomeRecord.from_dict(data),
                    'state': outcome_store_local_load(root, intent) or {},
                    'redundant': tool_find_memory_redundant(root, intent)})
    return out


def tool_usage_memory_drafts(root=None) -> list:
    """The project's unproven drafts with their repeat counters, for the create feed.

    Search: drafts for the create feed, repeated own code drafts, draft repeat counters

    Each item `{intent, state, record}` where the local state holds a finalized draft record. A
    draft is a hint, not learned — it never feeds the ranking or an improve proposal; only the
    create feed counts its repeats (3+ identical successful drafts → a tool proposal).
    """
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return []
    root = dirs[0]
    out = []
    for intent, state in outcome_store_local_list(root).items():
        record = state.get('record')
        if isinstance(record, dict) and record.get('outcome'):
            out.append({'intent': intent, 'state': state, 'record': OutcomeRecord.from_dict(record)})
    return out


def tool_usage_memory_target(module, bases=None) -> dict | None:
    """The representative function of a tool module: its file path, name and current Search line.

    Search: resolve a tool module to its file, the function to improve, target search line of a tool

    The function named after the module stem (`pkg.notify_send` → `notify_send`) is the tool's
    representative; without it the first public function of the module file. `bases` — the
    `tool_find._roots` list (None: the search's own roots). None — the module is not in the catalog.
    """
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    from clacoto.tool_.tool_find import _roots
    from clacoto.tool_.tool_usage import tool_usage_name_key
    target = tool_usage_name_key(module)
    stem = target.rsplit('.', 1)[-1]
    if bases is None:
        bases = _roots()[0]
    first = None
    for base in bases:
        for rec in base['records']:
            if rec.get('kind') != 'func':
                continue
            mod = tool_usage_name_key(tool_catalog_module_name(rec.get('where') or ''))
            if mod != target:
                continue
            cand = {'path': Path(base['base']) / rec['where'], 'name': rec['name'],
                    'search': str(rec.get('search') or ''), 'module': target}
            if rec['name'] == stem:
                return cand
            if first is None:
                first = cand
    return first


def tool_usage_memory_words_search(record, target=None) -> list:
    """The exact English words to add to a tool's Search line, from the queries that led to the outcome.

    Search: proposed search line words from queries, english intent words to add, no project data words

    The record's query wordings (and its Outcome) translated to English (`outcome_phrase`), values
    masked to placeholders and dropped (`outcome_placeholders`) so no project data rides into a layer
    tool's description. Phrases already covered by the tool's current Search line are not repeated;
    at most `TOOL_USAGE_MEMORY_WORDS_MAX` phrases, each with two or more content words. Empty — the
    tool already speaks every wording, nothing to add.
    """
    have = set()
    if target:
        for phrase in str(target.get('search') or '').split(';'):
            have.add(_memory_norm_phrase(phrase))
    out, seen = [], set()
    for wording in list(record.queries) + [record.outcome]:
        # lowercase before masking: a capitalized intent word must not be mistaken for a value
        text = outcome_placeholders(outcome_phrase(str(wording or '')).lower())
        words = [w for w in text.split() if not OUTCOME_PLACEHOLDER.match(w)]
        phrase = ' '.join(words).strip(' ,;:')
        if len(words) < 2:
            continue
        key = _memory_norm_phrase(phrase)
        if not key or key in have or key in seen:
            continue
        seen.add(key)
        out.append(phrase[:1].upper() + phrase[1:])
        if len(out) >= TOOL_USAGE_MEMORY_WORDS_MAX:
            break
    return out


def tool_usage_memory_tool_confident(module, queries, bases=None) -> bool:
    """Whether the tool ranks confident on top for every query BY ITSELF (the redundancy probe).

    Search: does the tool rank confident alone, redundancy probe check, tool confident for the queries

    The probe runs with the memory read side off (`TOOL_FIND_MEMORY=0`) so only real tools rank —
    the learned entry must not answer for the tool — and inside the probe scope so the verification
    searches stay out of the usage journal. Confident means the normal verdict calls the top hit
    confident AND the top hit is the tool (its module, its stem or its function name). Every query
    must pass; one miss — False. No queries — False (nothing to prove).
    """
    from clacoto.tool_.tool_find import tool_find, tool_find_confidence, tool_find_query_groups
    from clacoto.tool_.tool_usage import tool_usage_key, tool_usage_name_key, tool_usage_scope_probe
    wordings = [str(q) for q in (queries or []) if str(q).strip()]
    if not wordings:
        return False
    target = tool_usage_name_key(module)
    stem = target.rsplit('.', 1)[-1]
    roots = [one['base'] for one in bases] if bases else None
    was = os.environ.get('TOOL_FIND_MEMORY')
    os.environ['TOOL_FIND_MEMORY'] = '0'
    try:
        with tool_usage_scope_probe():
            for query in wordings:
                found = tool_find(query, limit=5, roots=roots)
                if not found:
                    return False
                verdict, _weight = tool_find_confidence(found, words=len(tool_find_query_groups(query)))
                if verdict != 'confident':
                    return False
                top = found[0]
                key = tool_usage_name_key(tool_usage_key(top))
                if key != target and key.rsplit('.', 1)[-1] != stem and top.get('name') != stem:
                    return False
        return True
    finally:
        if was is None:
            os.environ.pop('TOOL_FIND_MEMORY', None)
        else:
            os.environ['TOOL_FIND_MEMORY'] = was


def tool_usage_memory_redundant_check(root, intent, record, bases=None) -> bool:
    """Probe the record's Do tool; mark the record redundant when it now ranks confident alone.

    Search: mark a record redundant after probe, fade the learned record once its tool ranks, redundancy check

    The other-tool improvement law (design P5): once the used tool ranks confident for the record's
    queries by itself, the memory entry is redundant — marked in `local/` so the read side stops
    showing it first and stops indexing it. Returns whether the record is (now) redundant. A record
    with no tool Do step is never marked here. The mark is the only write; the pattern is untouched.
    """
    from clacoto.tool_.tool_find_memory import tool_find_memory_redundant, tool_find_memory_redundant_mark
    if tool_find_memory_redundant(root, intent):
        return True
    modules = _memory_do_modules(record)
    if not modules:
        return False
    if all(tool_usage_memory_tool_confident(mod, record.queries, bases) for mod in modules):
        tool_find_memory_redundant_mark(root, intent)
        return True
    return False


def tool_usage_memory_occurrences_create(record, state, trusted=False) -> int:
    """The repetition count of a hand-solved intent: trusted counts as 2+, a draft as its repeats.

    Search: create proposal repetition count, trusted own code counts two, draft repeats for create

    A trusted own-code/shell record is proven (a confirming line or two successful repeats — the M2
    law), so it counts as `TOOL_USAGE_MEMORY_CREATE_TRUSTED`; an unproven draft counts its identical
    successful repeats (`state['repeats']`). The create feed proposes a tool at 2+ trusted or 3+ drafts.
    """
    repeats = int(state.get('repeats') or 0)
    if trusted:
        return max(repeats, TOOL_USAGE_MEMORY_CREATE_TRUSTED)
    return repeats


def tool_usage_memory_place(record, root, bases=None, inventory=None) -> dict:
    """A suggested name and place for a new tool from a record, by the tool-new skill rule.

    Search: place a new tool layer or project, tool new place rule from a record, name and place suggestion

    The name is the object chain of the intent (`_suggest_name_place`, objects only, no action verb).
    The place follows skills/tool-new §1: a tool tied to project addresses lives in the project
    (`.clacoto/tools/`); one that survives a move to another project without edits lives in the layer
    (`src/clacoto/`); in doubt — project. A record whose Look references a project file (or whose Do
    names a project tool) is tied; a record with only layer-side references is generic; a record with
    no Look at all cannot prove universality, so it stays project. `{}` when no valid name forms.

    The universal scope exists only in maintainer mode (`loop.universal_checkout` set to a valid
    checkout); for a public user a generic record collapses to a project tool (the check lives in
    tool_loop_universal).
    """
    from clacoto.tool_.tool_loop_universal import tool_loop_universal_active

    # the decisions tile owns the naming rule and contributes it to the table; no silent miss:
    # without the tile the naming rule is absent, and an absent provider fails like the old
    # failed import did rather than quietly returning no suggestion.
    suggest = tool_usage_sections_get('decisions')['suggest_name'](record.outcome, 1)
    if not suggest:
        return {}
    name = suggest['name']
    namespace = name.split('_')[0]
    scope = 'project'
    look = [str(x) for x in record.look if str(x).strip()]
    if look and not _memory_project_tie(record, root, bases) and tool_loop_universal_active():
        scope = 'universal'
    place = (f'src/clacoto/{namespace}_/{name}.py' if scope == 'universal'
             else f'.clacoto/tools/{namespace}_/{name}.py')
    return {'name': name, 'place': place, 'scope': scope, 'rule': 'skills/tool-new/SKILL.md'}


def tool_usage_memory_apply(decision, root=None) -> dict:
    """Apply an other-tool improve_description proposal: edit the Search line, probe, mark redundant.

    Search: apply a search line improvement, one command improve description, edit search line and probe

    The one command behind `cct usage --apply <id>` (design P5, nothing auto-applied). It appends the
    proposal's exact words to the used tool's `Search:` line, invalidates the search caches, and runs
    the probe check; when the tool then ranks confident for the record's queries by itself, the memory
    record is marked redundant and fades. Only an other-tool memory improve proposal with words and a
    resolvable tool file is applicable — a clarify (Avoid) proposal or a non-memory decision answers
    with an error and changes nothing. Returns `{ok, path, added, confident, redundant, text, error}`.
    """
    from clacoto.tool_.tool_find_memory import tool_find_memory_redundant_mark
    memory = decision.get('memory') or {}
    out = {'ok': False, 'path': '', 'added': [], 'confident': False, 'redundant': False,
           'text': '', 'error': ''}
    if decision.get('kind') != 'improve_description' or memory.get('source') != 'other-tool':
        out['error'] = 'not an applicable other-tool improve_description proposal'
        return out
    words = decision.get('search_words') or []
    module = decision.get('module') or ''
    if not words or not module:
        out['error'] = 'the proposal carries no words or no target tool'
        return out
    bases = _memory_bases()
    target = tool_usage_memory_target(module, bases)
    if target is None or not target['path'].is_file():
        out['error'] = f'the tool {module} is not in the catalog'
        return out
    added = _memory_edit_search_line(target['path'], target['name'], words)
    if not added:
        out['error'] = f'no Search line found in {target["name"]} to extend'
        return out
    out['path'], out['added'] = str(target['path']), added
    _memory_invalidate(target['path'], bases)
    intent = memory.get('intent') or ''
    queries = decision.get('queries') or []
    confident = tool_usage_memory_tool_confident(module, queries, bases)
    out['confident'] = confident
    if confident and intent:
        dirs = outcome_store_dirs(root)
        if dirs is not None:
            tool_find_memory_redundant_mark(dirs[0], intent)
            out['redundant'] = True
    out['ok'] = True
    out['text'] = (f"added {len(added)} phrase(s) to {target['name']}'s Search line; "
                   + ('the tool now ranks confident — the learned record is redundant and fades'
                      if confident else 'the tool does not yet rank confident — the record stays'))
    return out


def tool_usage_memory_forget(intent, root=None) -> dict:
    """Forget a trusted memory record by its intent id — the pattern and its machine-local state.

    Search: forget a memory record by id, delete a trusted outcome, remove a learned record by id.

    The by-id forget behind the dashboard's `/action/memory?op=forget`: the trusted pattern file
    (`<intent>.json`) and the local state (draft counters, the redundant mark) are removed; the
    lock sidecar and every other record stay. The id is the record's intent id
    (`outcome_intent_id`, 16 hex chars). Failure-soft — a malformed id, a project without a
    memory store or an absent record answers `{ok: False, message, path}` with the reason.

    Args:
        intent: the memory record id (the store's file stem).
        root: the project root; None — resolved by the store (the main checkout of cwd).

    Returns:
        dict: `{ok, message, path}` — `path` the removed pattern file on success.
    """
    out = {'ok': False, 'message': '', 'path': ''}
    intent = str(intent or '').strip().lower()
    if not TOOL_USAGE_MEMORY_INTENT_ID.fullmatch(intent):
        out['message'] = f'not a memory record id: {intent!r}'
        return out
    dirs = outcome_store_dirs(root)
    if dirs is None:
        out['message'] = 'this project has no memory store (.clacoto/)'
        return out
    root = dirs[0]
    path = outcome_store_trusted_path(root, intent)
    if not path.is_file():
        out['message'] = f'no memory record {intent}'
        return out
    if not outcome_store_trusted_drop(root, intent):
        out['message'] = f'the memory record {intent} could not be removed'
        return out
    outcome_store_local_drop(root, intent)      # the pattern is gone; a stale local file is harmless
    out.update(ok=True, message=f'forgot memory record {intent}', path=str(path))
    return out


def tool_usage_memory_forget_gone(root=None, core_records=None) -> list:
    """Forget trusted records whose Do names a tool module gone from the whole catalog.

    Search: forget stale memory records, remove records whose Do tool is gone, clean up gone tools

    A trusted record is stale when a module in its Do steps exists in no default root of the
    store's project: the project's own tools (the main checkout and a linked worktree of the
    same repository), installed add-ons, every universal collection and the core. The stale
    record is removed through `tool_usage_memory_forget`, so its machine-local state and the
    universal pool mirror go with it; nothing is marked for re-learning.

    The catalogue is all-or-nothing: a missing, unreadable or empty root that should carry
    tools (a broken or half-installed environment) forgets nothing this run. A probe or bench
    run never forgets anything.

    Args:
        root: the project root; None — resolved by the store (the main checkout of cwd).
        core_records: the core catalog already scanned by a report build; None — read it here.

    Returns:
        list[dict]: `{intent, outcome, gone}` for every record really forgotten, oldest intent
        first; an empty list when there is no store or the catalogue is incomplete.
    """
    from clacoto.tool_.tool_usage import tool_usage_is_probe

    if tool_usage_is_probe():
        return []
    start = root
    dirs = outcome_store_dirs(root)
    if dirs is None:
        return []
    root = dirs[0]
    bases = _tool_usage_memory_catalog_bases(root, core_records, start)
    if bases is None:
        return []
    stored = outcome_store_trusted_load(root)
    if not stored:
        return []
    intents, records = [], []
    for intent, data in sorted(stored.items()):
        try:
            records.append(OutcomeRecord.from_dict(data))
        except Exception:                    # noqa: BLE001 — a broken record is not a forget target
            continue
        intents.append(intent)
    gone_all = outcome_stale_tools_all(records, bases)
    out = []
    for intent, record, gone in zip(intents, records, gone_all):
        if not gone:
            continue
        result = tool_usage_memory_forget(intent, root)
        if not result.get('ok'):
            continue                         # another search just forgot it, or the store moved
        out.append({'intent': intent, 'outcome': record.outcome, 'gone': list(gone)})
        _tool_usage_memory_gone_event(root, record, gone)
    return out


def _tool_usage_memory_gone_title(record, gone) -> str:
    """The event title for one forgotten record: the need, then the gone Do module(s)."""
    need = ''
    for query in getattr(record, 'queries', None) or ():
        if str(query).strip():
            need = str(query).strip()
            break
    if not need:
        need = str(getattr(record, 'outcome', '') or '').strip()
    tools = ', '.join(str(one) for one in gone if str(one)) or 'unknown'
    prefix, suffix = 'Search memory: "', f'" forgotten, its tool {tools} is gone'
    room = 200 - len(prefix) - len(suffix)
    if room < 1:
        tools = str(gone[0]) if gone else 'unknown'
        suffix = f'" forgotten, its tool {tools} is gone'
        room = 200 - len(prefix) - len(suffix)
    if room < 1:
        return f'Search memory: record forgotten, its tool {tools} is gone'[:200]
    return prefix + need[:room] + suffix


def _tool_usage_memory_gone_event(root, record, gone) -> None:
    """One info event in the core event journal for a record this run really forgot."""
    try:
        from clacoto.event_.event_note import event_note  # noqa: PLC0415
        event_note('Memory', 'info', _tool_usage_memory_gone_title(record, gone),
                   project=Path(root).name)
    except Exception:                        # noqa: BLE001 — an event fault never blocks forgetting
        pass


def _tool_usage_memory_catalog_bases(root, core_records=None, start=None):
    """The whole default catalogue of a project's store; None when a root is broken.

    Search: whole memory catalogue, default roots for a stale check, project catalogue once

    The project's own tool roots are read from its main checkout and from the current linked
    worktree of the same repository, so a branch without a newer tool never wipes a record the
    main checkout still proves. Extensions, every collection (the default universal collection
    included) and the core are expected to exist and to yield tools; a missing, unreadable or
    empty one answers None — the caller must forget nothing.
    """
    from clacoto.project.project import clacoto_tool_dirs
    from clacoto.tool_.tool_collections import (TOOL_COLLECTIONS_DEFAULT_NAME, tool_collections)
    from clacoto.tool_.tool_find_roots import (TOOL_CATALOG_ROOT, tool_find_roots_extension_rows,
                                               tool_find_roots_has_namespaces, tool_find_roots_scan)

    rows, seen = [], set()

    def add(base, package=''):
        try:
            path = Path(base).resolve()
        except (OSError, TypeError, ValueError):
            return False
        if not path.is_dir() or not os.access(str(path), os.R_OK | os.X_OK):
            return False
        key = str(path)
        if key not in seen:
            seen.add(key)
            rows.append((path, package, key))
        return True

    try:
        checkouts = _tool_usage_memory_checkouts(root, start)
        for checkout in checkouts:
            for folder in clacoto_tool_dirs(checkout):
                try:
                    if not tool_find_roots_has_namespaces(Path(folder)):
                        continue
                except OSError:
                    return None
                if not add(folder):
                    return None
        extension_rows = tool_find_roots_extension_rows()
        for base, _name in extension_rows or ():
            if not add(base):
                return None
        collections = tool_collections()
        if not any(isinstance(one, dict)
                   and str(one.get('name') or '') == TOOL_COLLECTIONS_DEFAULT_NAME
                   for one in collections or ()):
            return None
        for collection in collections:
            if not isinstance(collection, dict) or not add(collection.get('root'),
                                                           str(collection.get('package') or '')):
                return None
        if not add(TOOL_CATALOG_ROOT):
            return None
    except Exception:                        # noqa: BLE001 — a broken environment: forget nothing
        return None

    core_key = str(Path(TOOL_CATALOG_ROOT).resolve())
    bases = []
    for path, package, key in rows:
        try:
            if key == core_key and core_records is not None:
                records = list(core_records)
            else:
                records = tool_find_roots_scan(path, package=package)
        except Exception:                    # noqa: BLE001 — unreadable root: forget nothing
            return None
        if not isinstance(records, list) or not records:
            return None
        bases.append({'base': path, 'tag': '', 'default': False, 'records': records,
                      'package': package})
    return bases


def _tool_usage_memory_checkouts(root, start=None) -> list:
    """The main checkout plus the current linked worktree, when both share this store.

    Search: memory catalogue checkouts, main checkout and linked worktree roots.
    """
    from clacoto.tool_.recipe.tool_recipe_files import tool_recipe_files_root_of
    from clacoto.tool_.tool_find_roots import tool_find_roots_git_toplevel

    main_root = Path(root).resolve()
    out = []

    def add(path):
        try:
            resolved = Path(path).resolve()
        except (OSError, TypeError, ValueError):
            return
        if resolved not in out:
            out.append(resolved)

    def same_store(path):
        try:
            return Path(tool_recipe_files_root_of(Path(path))).resolve() == main_root
        except Exception:                    # noqa: BLE001 — an unresolvable path is not this store
            return False

    add(main_root)
    starts = [Path.cwd()]
    if start is not None:
        try:
            starts.append(Path(start))
        except (OSError, TypeError, ValueError):
            pass
    for one in starts:
        try:
            top = tool_find_roots_git_toplevel(one)
        except Exception:                    # noqa: BLE001 — no git: the main root already counts
            top = None
        if top is not None and same_store(top):
            add(top)
    return out


def tool_usage_memory_edit(intent, outcome='', root=None) -> dict:
    """Edit the Outcome phrase of a trusted memory record by its intent id.

    Search: edit a memory record by id, change the outcome phrase, correct a learned record.

    The by-id edit behind the dashboard's `/action/memory?op=edit`: replaces the record's Outcome
    phrase with `outcome` (one imperative English line), lints the edited record (`outcome_lint`,
    the writer's own validator) and writes it back through the store's atomic save. The Kind,
    Do/Look steps and query match keys stay as they were — a phrase edit never rewrites the proven
    steps. Failure-soft — a malformed id, a missing store/record, an empty phrase or a STOP lint
    finding answers `{ok: False, message, path}` naming the reason; nothing is written then.

    Args:
        intent: the memory record id (the store's file stem).
        outcome: the new Outcome phrase.
        root: the project root; None — resolved by the store (the main checkout of cwd).

    Returns:
        dict: `{ok, message, path}` — `path` the written pattern file on success.
    """
    out = {'ok': False, 'message': '', 'path': ''}
    intent = str(intent or '').strip().lower()
    if not TOOL_USAGE_MEMORY_INTENT_ID.fullmatch(intent):
        out['message'] = f'not a memory record id: {intent!r}'
        return out
    text = ' '.join(str(outcome or '').split())
    if not text:
        out['message'] = 'no new Outcome phrase'
        return out
    dirs = outcome_store_dirs(root)
    if dirs is None:
        out['message'] = 'this project has no memory store (.clacoto/)'
        return out
    root = dirs[0]
    data = outcome_store_trusted_one(root, intent)
    if data is None:
        out['message'] = f'no memory record {intent}'
        return out
    record = OutcomeRecord.from_dict(data)
    record.outcome = text
    stops = [one for one in outcome_lint(record, root) if one['level'] == 'stop']
    if stops:
        out['message'] = 'the edited record does not lint: ' + '; '.join(one['what'] for one in stops[:3])
        return out
    if not outcome_store_trusted_save(root, intent, record):
        out['message'] = f'the memory record {intent} could not be written'
        return out
    out.update(ok=True, message=f'edited memory record {intent}',
               path=str(outcome_store_trusted_path(root, intent)))
    return out


def tool_usage_memory_sections() -> dict:
    """What this tile contributes to the usage table: the memory proposal's apply step.

    Search: memory apply section provider, the usage hub reads the memory tile.

    The usage hub's `--apply` runs the probe check of one memory proposal, which is this tile's
    business; the hub reads it from the table instead of importing the tile (the tile reads the
    usage journal, so the import would close the circle). The naming rule the proposal needs
    comes from the decisions tile the same way.
    """
    return {'memory': {'apply': tool_usage_memory_apply}}


# ── private helpers ──


def _memory_bases():
    from clacoto.tool_.tool_find import _roots
    return _roots()[0]


def _memory_norm_phrase(phrase) -> str:
    """A phrase folded for dedup: lowercased, punctuation stripped, whitespace collapsed."""
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(phrase or '').lower()).split())


def _memory_do_modules(record) -> list:
    """The tool modules a record's Do steps name (the used tools); empty for a words-only Do."""
    from clacoto.tool_.outcome.outcome import OUTCOME_DO_MODULE
    out = []
    for step in record.do:
        for name in OUTCOME_DO_MODULE.findall(str(step)):
            if name not in out:
                out.append(name)
    return out


def _memory_project_tie(record, root, bases=None) -> bool:
    """Whether a record is tied to this project: a Look project file or a Do project tool.

    A Look reference that exists under the project root but not under any shared-layer base is a
    project address; a Do module that resolves to a project (non-layer) tool is one too. Either tie
    keeps the new tool in the project (tool-new §1). No tie — the record may be generic.
    """
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    from clacoto.tool_.tool_usage import tool_usage_name_key
    if bases is None:
        bases = _memory_bases()
    layer = {str(Path(one['base']).resolve()) for one in bases if one.get('default')}
    root = Path(root) if root else Path.cwd()
    for ref in record.look:
        text = str(ref).strip()
        if not text:
            continue
        path = Path(text)
        if not path.is_absolute():
            path = root / text
        resolved = str(path.resolve())
        if path.exists() and not any(resolved.startswith(lb + os.sep) or resolved == lb for lb in layer):
            return True
    for mod in _memory_do_modules(record):
        target = tool_usage_memory_target(mod, bases)
        if target is None:
            continue
        resolved = str(target['path'].resolve())
        if not any(resolved.startswith(lb + os.sep) or resolved == lb for lb in layer):
            return True
    return False


def _memory_edit_search_line(path, func_name, words) -> list:
    """Append the words to a function's `Search:` docstring line; the phrases actually added.

    The target function's docstring is located by AST (so a neighbouring function's Search line is
    never touched); the new phrases are appended to its `Search:` line, comma-separated, deduped
    against the phrases already there. A docstring without a Search line gets one before its closing
    quote, separated by a blank line so the catalog reads no continuation. Returns the added phrases
    (empty — nothing to add or no docstring); the file is written in place.
    """
    try:
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    node = next((n for n in tree.body
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name), None)
    if node is None or not node.body:
        return []
    doc = node.body[0]
    if not (isinstance(doc, ast.Expr) and isinstance(doc.value, ast.Constant)
            and isinstance(doc.value.value, str)):
        return []
    lines = source.splitlines(keepends=True)
    start, end = doc.lineno - 1, doc.end_lineno
    block = lines[start:end]
    from clacoto.tool_.tool_catalog import TOOL_CATALOG_SEARCH_ROW
    index = next((i for i, line in enumerate(block) if TOOL_CATALOG_SEARCH_ROW.match(line)), None)
    if index is None:
        new_block = _memory_insert_search_line(block, words)
        if new_block is None:
            return []
        lines[start:end] = new_block
        path.write_text(''.join(lines), encoding='utf-8')
        return list(words)
    # The Search line may close the docstring on the same line (`...name."""`): keep the closing
    # quote after the appended phrases, never outside the string.
    raw = block[index]
    newline = '\n' if raw.endswith('\n') else ''
    core = raw[:-1] if newline else raw
    close = re.search(r'("""|\'\'\')\s*$', core)
    suffix = close.group(1) if close else ''
    body_part = core[:close.start()] if close else core
    match = TOOL_CATALOG_SEARCH_ROW.match(body_part)
    indent = re.match(r'\s*', body_part).group(0)
    body = match.group(1)
    existing = {_memory_norm_phrase(p) for p in body.replace(',', ';').split(';')}
    added = [w for w in words if _memory_norm_phrase(w) not in existing]
    if not added:
        return []
    tail = body.rstrip().rstrip('.')
    block[index] = f'{indent}Search: {tail}, {", ".join(added)}{suffix}{newline}'
    lines[start:end] = block
    path.write_text(''.join(lines), encoding='utf-8')
    return added

def _memory_insert_search_line(block, words) -> list | None:
    """A docstring block with a fresh `Search:` line added; None when there is no docstring to extend.

    A one-line docstring is expanded to three lines (summary, Search, closing quote); a multi-line
    one gets the Search line plus a blank line inserted before its closing quote, so the catalog's
    continuation read stops at the blank and never swallows the closing quote as a phrase.
    """
    if not block:
        return None
    indent = re.match(r'\s*', block[0]).group(0)
    phrase = f'{indent}Search: {", ".join(words)}\n'
    if len(block) == 1:
        stripped = block[0].strip()
        quote = '"""' if stripped.startswith('"""') else "'''"
        inner = stripped[3:]
        if inner.endswith(quote):
            inner = inner[:-3]
        inner = inner.strip()
        return [f'{indent}{quote}{inner}\n', phrase, f'{indent}{quote}\n']
    new = list(block)
    new[len(new) - 1:len(new) - 1] = [phrase, '\n']
    return new


def _memory_invalidate(path, bases=None):
    """Drop the process search caches after a tool edit so the probe ranks the fresh inventory.

    The file-based catalog cache invalidates itself by the edited file's stamp; the process caches
    (the roots inventory memo `tool_find_roots.TOOL_FIND_ROOTS_SCAN`, the fingerprint memo) must be
    cleared by hand or the probe would rank the pre-edit inventory. The find code version is
    unchanged (only a tool docstring moved).
    """
    from clacoto.tool_ import tool_find_memory as mem_mod
    from clacoto.tool_ import tool_find_roots as roots_mod
    roots_mod.TOOL_FIND_ROOTS_SCAN.clear()
    mem_mod._FP_MEMO.clear()


def _main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_usage_memory --apply ID` — apply one improve_description proposal."""
    import argparse
    import json
    ap = argparse.ArgumentParser(prog='python3 -m tool_.tool_usage_memory',
                                 description='Apply a memory improve_description proposal: edit the '
                                             'Search line and run the probe check.')
    ap.add_argument('--apply', metavar='ID', default='', help='the decision id to apply')
    ap.add_argument('--json', action='store_true', help='machine output')
    args = ap.parse_args(argv)
    if not args.apply:
        ap.print_help()
        return 2
    from clacoto.tool_.tool_usage import tool_usage_load
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions_find,
                                                    tool_usage_decisions_member_view)
    report = tool_usage_sections_get('decisions')['report'](tool_usage_load(), [], light=False)
    decision = tool_usage_decisions_find(report, args.apply)
    if decision is None or (decision.get('status') and decision.get('status') != 'new'):
        print(f'no active decision {args.apply}')
        return 2
    result = tool_usage_memory_apply(tool_usage_decisions_member_view(decision, args.apply))
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result['text'] or result['error'])
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    import sys
    sys.exit(_main())
