"""
Tool chain for a multi-step query: each step is searched separately, steps are coordinated by areas.

Search: tool chain for a multi step query, each step searched separately coordinated by areas, multi step search
Documentation: tool_find_chain

`tool_find` answers a question with a ranked list; a person asks several at once: "make the report
in plain language, then in PDF, then send it to the client in WhatsApp". A word-bag smears the
ranking — words of neighbouring steps drown the right ones (a step's own tool may not surface at
all). Here the query is cut into steps, and each gets its own search.

English-first (tool-search policy since 12.12.2026): steps are cut by English connectors and
punctuation — "then", "and then", "after that", "next", "finally" (the last two at a part
boundary), "→", "->", ";" always; the fallback-branch words "otherwise", "else", "or else",
"if not" and the `|` before an "otherwise" wording mark an alternative path. A soft comma or
"and" cuts only when each half is searched confidently on its own. Whether a part is an action
is decided by a compact English verb lexicon at its start plus two form rules (`-ing`, `re-`) —
no morphology tables.

Cyrillic input is the journal fallback, not a parallel engine: it cuts on the same punctuation
and on a short list of Russian connector WORDS ("потом", "затем", "иначе", "если нет", …) —
data, not endings — and its action test reads the existing ru→en dictionary (`tool_find_ru_en`)
through the same English verb lexicon. The 30-day journal (15.12.2026) kept ~100% Cyrillic
chain traffic, so the connectors stay; the Russian ending regexes and the stop list they needed
are gone.

Two refinements, both measured on three chains of 13 steps with a known answer:

* **Wordings via `|`**: `drop the officialese | plain human text; in PDF | …`.
  Each is searched separately, a step's candidates are decided by voting: first in how many
  wordings it surfaced, then the sum `1/(rank+1)`; documentation topics — after functions. First
  the right one 9/13 → 11/13, in the first two — 11/13 → 13/13. The rank sum without the wording
  count came out worse in the prototype — the key order is not accidental.
* **Area affinity** (`tool_find_affinity`): from each step's top the combination is chosen where
  neighbouring steps come from the more closely related namespace. Made for the "wrong area"
  error. ⚠ On the measurement it has not shown a benefit yet: both remaining errors are inside
  one area, and the cross-area one ("phone screenshot" called not from its own area) is already
  fixed by the voting. It did not worsen a single step; proof of benefit — on a larger set.

Stored recipes (`tool_/recipe/`) are searched BEFORE the step cut and printed as a separate block
on top: a ready chain for the task — an answer, a chain of steps — a draft.
Recipe staleness is kept by the liveness check at show time: a dead step is marked, not hidden.

    python3 -m tool_.tool_find_steps "report in plain language, then in PDF, then send in WhatsApp"
    python3 -m tool_.tool_find_steps "wake the screen | turn on the phone screen; take a screenshot | screen shot of the device"
    python3 -m tool_.tool_find_steps "probe the port | otherwise restart the worker"

⚠ Affinity does not tell apart tools of **one** area (`ssh_put` against `ssh_x`) — they share
neighbours. Against that — the wordings and two findings per step: in the first two the right one
stood in all 13 steps of the measurement.
"""
import itertools
import re
import os
import sys
import uuid
from collections import defaultdict
from pathlib import Path

# The file is also run by path (`python3 clacoto/tool_/tool_find_steps.py`). Then the file's
# directory lies first in the paths, and `import tool_` finds a neighbouring module instead of the package.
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

from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog_cli_mark
# `_ru_en_map` and `_stem` are tool_find internals on purpose: the Cyrillic action test reuses the
# dictionary and its stemming instead of growing a second Russian morphology here.
from clacoto.tool_.tool_find import (TOOL_FIND_CYRILLIC, _ru_en_map, _stem,
                                     tool_find, tool_find_query_groups, tool_find_semantic_needed,
                                     tool_find_weak)
from clacoto.tool_.tool_find_affinity import tool_find_affinity, tool_find_affinity_namespace, tool_find_affinity_pair
# The command scope of the roots resolution lives in the roots leaf; entering a chain entry opens
# it once and every nested search joins the same memo (see `_ROOTS_MEMO` in tool_find_roots).
from clacoto.tool_.tool_find_roots import _roots_scoped
from clacoto.tool_.tool_find_journal import tool_find_journal_chain
from clacoto.tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from clacoto.tool_.tool_find_verdict import (tool_find_verdict_choices, tool_find_verdict_confidence,
                                             tool_find_verdict_tail)
from clacoto.tool_.recipe.tool_recipe_block import tool_recipe_block_show

TOOL_FIND_STEPS_PER_STEP = 4        # findings per step in the output: 2→4 gave +5 pp of visibility on dev for one line (07.12.2026);
                                    # a step moved by affinity prints one more — the move does not crowd out its own findings
# The chain is a sketch by the closest word match, not a plan: the agent must see this
# (the owner's decision 07.12.2026: the costly error is not seeing a tool, not the step order).
TOOL_FIND_STEPS_CAVEAT = ('  ⚠ The chain is approximate, not binding: steps are cut by the query words, '
                          'a step tool is the closest match, not necessarily the best one. Read the docstring '
                          'and the "more:" lines; if not right — search the step on its own.')
# The same honesty for a chain the agent split itself: the steps are kept exactly as sent; the
# tool under each searched step is still only the closest match.
TOOL_FIND_STEPS_CAVEAT_AGENT = (
    '  ⚠ The chain is the split the agent sent, not a core guess; each searched step shows the '
    'closest matching tool, not necessarily the best one. Read the docstring and the "more:" '
    'lines; if not right — search the step on its own.')
# The one instruction every surface tells the agent: the step split is the agent's work, not a
# core heuristic. The skills, the find-first hook and the CLAUDE.md snippet carry the same text.
TOOL_FIND_STEPS_INSTRUCTION = (
    'Before searching, split the need into atomic actions yourself — one action per step; '
    'mark your own work (editing code, reasoning) as agent work; send the steps in one cct find call.')
# The marker of an agent-work step: `cct find "read x" "agent: edit the report"` or `--agent TEXT`.
TOOL_FIND_STEPS_AGENT_PREFIX = 'agent:'
TOOL_FIND_STEPS_PROBE = 3           # candidates when probing a part with a soft separator
TOOL_FIND_STEPS_POOL = 5            # findings per wording for the vote
TOOL_FIND_STEPS_CHOICE = 3          # step candidates among which the affinity chooses
TOOL_FIND_STEPS_AFFINITY = 0.1      # weight of neighbouring-step affinity (0–10) against the votes
TOOL_FIND_STEPS_PROJECT = 0.5       # bonus for a project finding (`project`) in the brute force: its own
                                    # namespace usually has no affinity with the neighbours, and without the
                                    # bonus a layer area's affinity would take the step from the project tool
TOOL_FIND_STEPS_MIN_WORDS = 2       # significant words in a part: fewer — not a task of its own
TOOL_FIND_STEPS_MIN_WORD = 3        # word length; shorter does not count as significant
TOOL_FIND_STEPS_ACTION = 0.5        # part coverage at which a part starting with an action is deemed
                                    # searchable on its own: the verb exception is a lower bar than STRONG
TOOL_FIND_STEPS_STRONG = 0.75       # part coverage at which its search is deemed confident:
                                    # midway between TOOL_FIND_STEPS_ACTION and full coverage
TOOL_FIND_STEPS_PUNCT = ' \t.,;:!?-–—()[]{}«»"\'…/\\|'   # the trailing `|` of "do A | otherwise B" is swept too

TOOL_FIND_STEPS_WORD = re.compile(r'[a-zа-яё]+')

# Imperative verbs, derived from data on 15.12.2026 (the owner's rule: a lexicon entry must
# have an observed case, not a guess from general grammar). Sources, in order:
#   - the first word of a layer docstring followed by "the/a/an" or a particle + "the" — the
#     house imperative style; an `-s`/`-es`/`-ies` form folds to its base when that base is
#     itself observed at a docstring start, otherwise the observed form stands as is;
#   - first words of English queries in the tool journal (286 of them, 15.12.2026) that are
#     verbs in the corpus style above;
#   - targets of `tool_find_ru_en.txt` entries whose Cyrillic lead word was observed in the
#     journal (look, say, update);
#   - verbs the step tests open a part with: capture, log, probe.
# A part starting with one of these is a task of its own, whatever it is glued to. Forms are
# folded by rule in `_verb_english` (`-ing`, `re-`), not enumerated; 3rd person `-s` is
# deliberately NOT folded — "edits of settings" is a noun, "Edits the file" does not start a
# task. Noun-ambiguous words ("record", "report" as a noun) are risky only in the WEAK band
# below STRONG, where the coverage floor and the not-worse-than-the-whole check guard the cut too.
TOOL_FIND_STEPS_VERBS = frozenset({
    'add', 'append', 'apply', 'approve', 'arms', 'ask', 'assemble', 'attach', 'audit', 'await',
    'bake', 'bindings', 'blur', 'break', 'broadcast', 'build', 'call', 'cancel', 'caption',
    'capture', 'carry', 'center', 'check', 'clear', 'click', 'close', 'collapse', 'collect',
    'compare', 'compute', 'configs', 'connect', 'create', 'crop', 'cut', 'decode', 'decrypt',
    'delete', 'deploy', 'describe', 'dismiss', 'download', 'drag', 'draw', 'drop', 'edit',
    'empties', 'encrypt', 'end', 'equip', 'execute', 'extend', 'extract', 'fetch', 'fill',
    'find', 'fix', 'flattens', 'fold', 'follow', 'forbid', 'forget', 'generate', 'get', 'give',
    'globals', 'glue', 'go', 'guess', 'initializes', 'insert', 'install', 'issue', 'join',
    'keep', 'kill', 'launch', 'lay', 'lift', 'list', 'log', 'look', 'make', 'mark', 'mask',
    'match', 'measure', 'merge', 'move', 'name', 'navigates', 'normalize', 'open', 'pack',
    'page', 'pair', 'parse', 'perform', 'pick', 'pin', 'poll', 'post', 'prepare', 'press',
    'print', 'probe', 'proofread', 'prune', 'publish', 'pull', 'push', 'put', 'queue', 'raise',
    'raster', 'read', 'rearrange', 'record', 'reduce', 'release', 'remember', 'remove',
    'render', 'reorder', 'replace', 'reset', 'resolve', 'restart', 'return', 'rewrite', 'run',
    'safeguard', 'save', 'say', 'scroll', 'search', 'see', 'select', 'send', 'serve', 'set',
    'shot', 'show', 'sign', 'skip', 'snapshot', 'spawns', 'split', 'stage', 'start', 'stitch',
    'stop', 'stores', 'streams', 'subscribe', 'substitute', 'summarize', 'sweep', 'switch',
    'take', 'tap', 'toggles', 'train', 'transfer', 'translate', 'turn', 'unfold', 'unpack',
    'update', 'updates', 'upload', 'validate', 'verify', 'wait', 'wake', 'walk', 'whois',
    'wire', 'write',
})

# Words that may stand in front of the action without being one themselves ("and then just
# send it"); skipped when looking for the first verb of a part. Observed cases only: `just`
# in the tests, «быстро» in front of a Russian verb in 9 journal queries (15.12.2026); the
# rest of the old list had no observed case anywhere.
TOOL_FIND_STEPS_FILLER = frozenset({'just', 'быстро'})

# Cyrillic concessive tails (fallback DATA, two words): «хоть/пусть» = "any way you like" —
# such a part refines the previous task, it is not a second task; its tail is not torn off
# even with strong coverage.
TOOL_FIND_STEPS_TAIL = frozenset({'хоть', 'пусть'})

# A lone conjunction at a part edge after the cut: "…, and then …" yields "…, and" — a dangling
# word is not a task, but it spoils the step label; swept only from the edges, conjunctions
# inside a part are not touched. «а/и/но/то» — the same for the Cyrillic fallback.
_TIDY_CONJUNCTION = re.compile(
    r'^(?:and|or|but|а|и|но|то)\s+|\s+(?:and|or|but|а|и|но|то)$', re.IGNORECASE)

# Hard separators always cut: they name a sequence of actions or a fallback branch, they cannot
# be confused with the subject of the query. "after that/this/which" cuts anywhere; a bare
# "after" does not cut at all — mid-part it is a word modifier ("check the logs after the
# rollout"), and a cut on it yields a junk step (the live miss of 05.12.2026, inherited by
# English). "next", "finally", "lastly", "afterwards" — only at a part boundary, mid-part they
# are ordinary words ("the next page", "next to the config"). "next to" is never a boundary.
# The Cyrillic block at the end is the journal fallback: connector words as data, no endings.
TOOL_FIND_STEPS_HARD = re.compile(
    r'and\s+then'
    r'|\bafter\s+(?:that|this|which)\b'
    r'|\b(?:then|otherwise|or\s+else|if\s+not)\b'
    r"|\bwhile\s+you\s*(?:['’]re|are)\s+at\s+it\b"
    # "else" alone, but not the pronoun tail of "anything/someone/where else" — there it is
    # part of the phrase, not a branch.
    r'|(?<!thing )(?<!where )(?<!body )(?<!who )(?<!what )(?<!one )(?<!one\s)(?<!ever )\belse\b'
    r'|(?:^|(?<=[,;])\s*)(?:next(?!\s+to\b)|finally|lastly|afterwards)\b'
    r'|->|→|;'
    # ——— Cyrillic fallback: the connector words of the journal corpus (data, not morphology) ———
    r'|\b(?:потом|иначе|заодно|попутно)\b'
    r'|\bа\s+после\b'
    r'|\bпосле\s+(?:этого|чего)\b'
    r'|\bесли\s+нет\b'
    r'|(?:^|(?<=[,;]))\s*(?:после|затем|далее)\b', re.IGNORECASE)

# Soft ones — the comma and the conjunction: cut only when each part is confidently searched on its own.
TOOL_FIND_STEPS_SOFT = re.compile(r',|\band\b|\bи\b', re.IGNORECASE)

TOOL_FIND_STEPS_VARIANT = '|'       # separator of one step's wordings


@_roots_scoped
def tool_find_steps_split(query: str, search=None) -> list[str]:
    """Split the query into steps: "do A, then B" — two separate questions for the search.

    Hard separators always cut: "then", "and then", "after that", "otherwise", "else", "or
    else", "if not", "→", "->", ";", the Cyrillic "потом"/"иначе"/"заодно"/"попутно" (case does
    not matter, whole words only). "next", "finally", "lastly", "afterwards" and the Cyrillic
    "затем", "далее", "после" cut only at a part boundary — at the start of the query or after a
    comma or semicolon — or in the phrases "after that", "после этого", "после чего". Soft ones
    (comma, the conjunction "and" / "и") cut only when each resulting part is searched
    confidently: no fewer than two significant words and the best `coverage` no lower than
    `TOOL_FIND_STEPS_STRONG`, no worse than the best of the whole piece — otherwise the parts
    stay glued. Exception: a part starting with an action (the English verb lexicon, or, for a
    Cyrillic part, a word the ru→en dictionary maps onto such a verb) is a task of its own, not
    a dependent word of someone else's phrase; its coverage of `TOOL_FIND_STEPS_ACTION` is enough,
    also no worse than the whole. "log in to the stage dashboard, find the transaction by uuid, take
    a screenshot for the report" — three actions and three steps; "check the build and model
    loading process on the server by ssh" — the second part starts with a noun and searches worse than
    the whole, the cut is glued (the W34 lesson).

    Args:
        query: what to do, possibly several actions in one line.
        search: callable `(text, limit=N) -> list[dict]` for the soft check;
            default `tool_find`.

    Returns:
        list[str]: steps in the query order; no steps — the list with the original query.
        A step's wordings (`a | b`) stay inside the step as a string.

    ⚠ "images and video" stays one step: one word per part — these are the words of one query,
    not two tasks; apart they are searched worse than together.

    ⚠ "check the logs after the rollout" stays one step: inside the part "after" is a word
    modifier ("logs — after what?"), not an order of actions; a cut on it produced a junk step
    "rollout" (05.12.2026).

    ⚠ "read the page, keep anything else for later" stays uncut at "else": after
    "anything/someone/where" the word belongs to the phrase, not to a fallback branch.

    ⚠ A step with wordings (`|`) is not cut by soft separators: a comma inside a wording — its
    own words, steps in such a query are separated by `;` or "then". A wording that begins with
    "otherwise" (`do A | otherwise B`) is the second step of a fallback branch, not a synonym:
    the hard "otherwise" cut reaches it before the `|` is read.
    """
    probe = _memoised_probe(search or tool_find)

    hard = [item for item in (_tidy(p) for p in TOOL_FIND_STEPS_HARD.split(query)) if item]
    steps: list[str] = []

    for piece in hard:
        soft = [item for item in (_tidy(p) for p in TOOL_FIND_STEPS_SOFT.split(piece)) if item]
        if TOOL_FIND_STEPS_VARIANT not in piece and len(soft) > 1:
            # A soft cut is worth it only when each part is searched confidently on its own
            # and no worse than the whole piece. Otherwise the cut loses the second part's
            # context from the first step — the live miss W34: "check the build and model
            # loading process on the server by ssh" cuts the first step away from the server
            # and ssh. A part starting with an action is a task, not a dependent word
            # (06.12.2026, a consumer dashboard): "log in to the stage dashboard, find the
            # transaction by uuid, take a screenshot for the report" was glued by the 0.75
            # rule itself, though the parts are three different tasks.
            bests = {part: _piece_best(part, probe) for part in soft}
            whole = _piece_best(piece, probe)
            if all(_piece_searchable(part, best, whole) for part, best in bests.items()):
                steps += list(bests)
                continue
        steps.append(piece)

    return steps if len(steps) != 1 else [query.strip()]


@_roots_scoped
def tool_find_steps(query: str, per_step: int = TOOL_FIND_STEPS_PER_STEP, root=None,
                    roots=None, search=None, affinity=None) -> dict:
    """Find a tool chain: one tool per step, steps coordinated by the affinity of areas.

    Args:
        query: what to do; cut into steps — `tool_find_steps_split`; a step's wordings —
            via `|`.
        per_step: no more than how many findings per step; a step moved by affinity gets one
            more: the moved peak does not push the step's own findings out of the output.
        root: clacoto root; empty — the one where this file lies.
        roots: extra project roots — the same meaning as `--root` in `tool_find`.
        search: callable `(text, limit=N) -> list[dict]`; default `tool_find` with the
            passed root/roots.
        affinity: `tool_find_affinity` table (tests); by default computed from the same roots
            and journal — only when there is more than one step.

    Returns:
        dict: `steps` — the list of `{'text', 'variants', 'found', 'weak', 'seen', 'moved'}`:
        `found` — the step's findings, the first one chosen for the chain; `seen` — in how many
        wordings it surfaced; `moved` — affinity changed the step's first place; `weak` — the
        step's output is not confident by `tool_find_weak` (the shared confidence floors and the
        coverage/lead rules) or there are no findings at all.

    ⚠ The chain is chosen by brute force over the top-`TOOL_FIND_STEPS_CHOICE` of each step: on
    six steps that is 729 combinations — instant; towards dozens of steps the brute force does
    not scale.
    """
    probe = _memoised_probe(search or (lambda text, limit: tool_find(text, limit=limit, root=root, roots=roots)))

    # Search memory M3, per step: the cache status of the step's search and the memory its intent
    # holds. The bases feed the staleness check and the "new since last time" fingerprint.
    from clacoto.tool_.tool_find import _roots
    from clacoto.tool_.tool_find_memory import tool_find_memory_cache_status, tool_find_memory_read
    bases = _roots(roots, root)[0]

    steps = []
    for text in tool_find_steps_split(query, search=probe):
        variants = [v for v in (_tidy(p) for p in text.split(TOOL_FIND_STEPS_VARIANT)) if v] or [text]
        pool, _ = _vote(variants, probe)
        read = tool_find_memory_read(text, bases)
        steps.append({'text': text, 'variants': variants, 'pool': pool,
                      'weak': not pool or tool_find_weak([entry['record'] for entry in pool],
                                                         words=len(tool_find_query_groups(text))),
                      'cache': tool_find_memory_cache_status(), 'memory': read['memory'],
                      'memory_read': read})

    if len(steps) > 1 and any(step['pool'] for step in steps):
        if affinity is None:
            affinity = tool_find_affinity(_affinity_roots(root, roots))
        _choose(steps, affinity)

    for step in steps:
        pool = step.pop('pool')
        # The affinity move adds a finding, it does not take a place in the printed list: the
        # step's own top-`per_step` stay under the moved peak, the original top one is the first
        # "more:". Otherwise the move pushed the step's strong own finding out of the output.
        limit = per_step + (1 if step.get('moved') else 0)
        step['found'] = [entry['record'] for entry in pool][:limit]
        step['seen'] = pool[0]['seen'] if pool else 0
        step.setdefault('moved', False)
    for number, step in enumerate(steps, 1):
        step['index'] = number
        step.setdefault('agent', False)
    return {'steps': steps, 'chain_id': uuid.uuid4().hex[:16],
            'split_by': 'connector' if len(steps) > 1 else 'single'}


def tool_find_steps_agent(text: str) -> tuple:
    """Read the agent-work marker from one step: `(is_agent, text)`; leading `agent:` is the mark.

    Search: agent work step marker, read an agent step, agent prefix in a find step
    """
    raw = str(text or '').strip()
    if raw.casefold().startswith(TOOL_FIND_STEPS_AGENT_PREFIX):
        return True, raw[len(TOOL_FIND_STEPS_AGENT_PREFIX):].strip()
    return False, raw


@_roots_scoped
def tool_find_steps_from_items(items: list, per_step: int = TOOL_FIND_STEPS_PER_STEP, root=None,
                               roots=None, search=None, affinity=None) -> dict:
    """Search explicit steps: several positional queries, agent work marked and kept in the chain.

    One positional query keeps the connector path (`tool_find_steps`). Here the agent has already
    split the need: every item is one step in its order; an item starting with `agent:` (or given
    with the `--agent` flag) is agent work — it stays in the chain and in its recipe, but is not
    searched, never misses and never becomes a candidate.

    Args:
        items: step strings (or `{'text', 'agent'}` dicts) in the agent's order.
        per_step: findings per searched step.
        root: clacoto root; empty — the one where this file lies.
        roots: extra project roots — the same meaning as `--root` in `tool_find`.
        search: callable `(text, limit=N) -> list[dict]`; default `tool_find` with the passed roots.
        affinity: `tool_find_affinity` table (tests); by default computed when two searched steps exist.

    Returns:
        dict: `chain_id`, `split_by` (`agent` when more than one item, else `single`) and `steps`
        with `index` (1-based), `text`, `agent`, `variants`, `found`, `weak`, `seen`, `moved`;
        an agent-work step has no `found` and no memory read. Every searched step is searched
        exactly as the connector path searches a step (wordings and affinity among searched steps).

    Search: search explicit agent steps, pre split chain with agent work, cct find several steps
    """
    from clacoto.tool_.tool_find import _roots
    from clacoto.tool_.tool_find_memory import tool_find_memory_cache_status, tool_find_memory_read

    probe = _memoised_probe(search or (lambda text, limit: tool_find(text, limit=limit, root=root, roots=roots)))
    bases = _roots(roots, root)[0]
    steps = []
    for item in items or []:
        if isinstance(item, dict):
            agent = bool(item.get('agent'))
            raw = str(item.get('text') or '')
        else:
            agent, raw = tool_find_steps_agent(item)
        raw = raw.strip()
        if not raw:
            continue
        number = len(steps) + 1
        if agent:
            steps.append({'text': raw, 'index': number, 'agent': True, 'variants': [raw],
                          'weak': False, 'cache': 'miss', 'memory': 'none',
                          'memory_read': {'memory': 'none'}, 'found': [], 'seen': 0, 'moved': False})
            continue
        variants = [v for v in (_tidy(p) for p in raw.split(TOOL_FIND_STEPS_VARIANT)) if v] or [raw]
        pool, _ = _vote(variants, probe)
        read = tool_find_memory_read(raw, bases)
        steps.append({'text': raw, 'index': number, 'agent': False, 'variants': variants,
                      'pool': pool, 'weak': not pool or tool_find_weak(
                          [entry['record'] for entry in pool],
                          words=len(tool_find_query_groups(raw))),
                      'cache': tool_find_memory_cache_status(), 'memory': read['memory'],
                      'memory_read': read})

    searched = [step for step in steps if not step.get('agent')]
    if len(searched) > 1 and any(step['pool'] for step in searched):
        if affinity is None:
            affinity = tool_find_affinity(_affinity_roots(root, roots))
        _choose(searched, affinity)

    for step in steps:
        if step.get('agent'):
            continue
        pool = step.pop('pool')
        limit = per_step + (1 if step.get('moved') else 0)
        step['found'] = [entry['record'] for entry in pool][:limit]
        step['seen'] = pool[0]['seen'] if pool else 0
        step.setdefault('moved', False)
    for step in steps:
        step.setdefault('agent', False)
    chain_id = uuid.uuid4().hex[:16]
    return {'steps': steps, 'chain_id': chain_id,
            'split_by': 'agent' if len(steps) > 1 else 'single'}


@_roots_scoped
def tool_find_steps_text(result: dict, roots=None, query: str = '', sem: bool = False) -> str:
    """The step-by-step output in the same text the CLI prints: steps, votes, weak places.

    Search: step by step output as the cli prints, steps votes and weak places, render the multi step search

    Args:
        result: what `tool_find_steps()` returned. Along the way of printing it is enriched with
            data for the search journal: at the chain level — `saved_recipe` — the top recipe
            finding (`tool_recipe_block_show` or empty); the journal computes the step choices
            from the findings.
        roots: extra project roots — for the semantic top-up "by meaning:" block
            (`tool_find_semantic_hits`); empty — the top-up takes only the shared layer.
        query: the original query as a whole — for the stored-recipes block after the tools
            (`tool_recipe_block_show`); empty — the recipes are searched by the glued step texts.
        sem: an explicit call of the top-up on every step (`--sem`, like `--all`); by default the
            top-up is called lazily (`tool_find_semantic_needed`) — weak steps only.

    Returns:
        str: the header "Chain of N steps:" with `TOOL_FIND_STEPS_CAVEAT` — an honest warning that
        the chain is a sketch, not a plan; per step — a line with the chosen finding (confidence
        percent, hook verdict mark, CLI mark, "in K/N wordings"), below — a run line when the
        finding has a `run` field (project roots), and "wraps: …" when the finding wraps a found
        function; further below — "more:" lines for the rest; an empty step — "— nothing found",
        a choice by affinity — "↺ by affinity with neighbouring steps". A weak or ambiguous step
        prints the numbered choices and the instruction (`tool_find_choices`). Under each step —
        the "by meaning:" block (`tool_find_semantic_block`): up to three embedding findings the
        step's lexical output did not show; with project roots the block splits in halves — local
        (up to three) and layer (up to two). The top-up is called lazily: a step with confident
        lexicon does not warm the encoder, and instead of the skipped blocks one line "by meaning
        — `--sem`" is printed under the chain. After all steps and before the semantic hint — the
        relevant live recipes (`tool_recipe_block_show`), at most two.

    ⚠ Printing enriches `result` with data (`saved_recipe` at the chain level): the search
    journal (`tool_/tool_find_journal.py`) reads it after printing and computes the choices from
    the step findings, so both the text and the record speak about the same search.
    """
    steps = result['steps']
    lines = []

    # Search memory M3: the bases feed each step's "new since last time" fingerprint check.
    from clacoto.tool_.tool_find import _roots, tool_find_confidence, tool_find_query_groups
    from clacoto.tool_.tool_find_memory import tool_find_memory_lines
    bases = _roots(roots)[0]

    # The recipes are searched once, but printed AFTER the chain's tools: a saved chain is an
    # addition to the ranked sketch, never the first thing that hides it.
    whole = query or ' '.join(step['text'] for step in steps)
    recipe_block, saved = tool_recipe_block_show(whole, roots=roots)
    result['saved_recipe'] = saved  # the best recipe — data for the journal, the print does not show it

    lines.append(f'Chain of {len(steps)} {_count_form(len(steps))}:')
    lines.append(TOOL_FIND_STEPS_CAVEAT_AGENT if result.get('split_by') == 'agent'
                 else TOOL_FIND_STEPS_CAVEAT)

    lazy_skipped = False        # at least one step answered confidently — a line about `--sem` under the chain

    for number, step in enumerate(steps, 1):
        label = ' | '.join(step.get('variants') or [step['text']])
        query_text = (step.get('variants') or [step['text']])[0]

        if step.get('agent'):
            step['verdict'] = 'agent'
            step['weak'] = False
            lines.append(f'  {number}. "{label}" — agent work (not searched)')
            continue

        # The step's learned memory — above its chosen finding (search memory M3): a trusted record
        # for the step's intent prints its Outcome block first; a draft — one unconfirmed line.
        read = step.get('memory_read') or {'memory': step.get('memory') or 'none'}
        verdict, _weight = tool_find_confidence(step.get('found') or [],
                                                words=len(tool_find_query_groups(query_text)))
        step['verdict'] = verdict
        step['weak'] = verdict != 'confident'
        lines.extend(tool_find_memory_lines(read, step.get('found') or [], verdict, bases))

        if not step['found']:
            lines.append(f'  {number}. "{label}" — nothing found')
        else:
            top = step['found'][0]
            if verdict == 'none':
                confidence = tool_find_verdict_confidence(top)
                closest = f' {confidence:.0f}%' if confidence is not None else ''
                head = f'  {number}. "{label}" → not found ⚠ (closest: {top["name"]}{closest})'
            else:
                head = f"  {number}. \"{label}\" → {top['name']}"
                if top['kind'] == 'func':
                    head += tool_catalog_cli_mark(top)
                mark = '✓' if verdict == 'confident' else '?'
                head += f' {mark} {tool_find_verdict_tail(top).strip()}'
            if len(step.get('variants') or []) > 1:
                head += f"  in {step.get('seen', 0)}/{len(step['variants'])} wordings"
            if step.get('moved'):
                head += '  ↺ by affinity with neighbouring steps'
            lines.append(head)
            lines.extend(tool_find_verdict_choices(query_text, step['found'], verdict))

            # the run command — when there is one: the `run` field is carried by project-root
            # records, the shared layer has none, and `python3 -m …` under every other step is noise.
            if top.get('run'):
                lines.append(f'       run: {top["run"]}')
            if top.get('wraps'):
                lines.append(f'       wraps: {top["wraps"]}')

            for extra in step['found'][1:]:
                tail = extra['where'] + (f":{extra['name']}" if extra['kind'] == 'func' else '')
                lines.append(f'       more: {tail}')

        # The semantic top-up — after the step's lexical output, keeping its order: the
        # block appends embedding findings the step's words did not show. Called lazily
        # (`tool_find_semantic_needed`): on the step's confident lexicon the encoder does not
        # warm up at all — the skip is marked by one line under the chain.
        if tool_find_semantic_needed(step['found'], forced=sem):
            sem_hits = tool_find_semantic_hits(query_text,
                                               shown=[hit.get('name', '') for hit in step['found']],
                                               roots=roots)
            block = tool_find_semantic_block_text(sem_hits)
            if block:
                lines.append(block)
        else:
            lazy_skipped = True

    if lazy_skipped:            # steps where the top-up was not called — one reference line to the flag
        hint = tool_find_semantic_hint()
        if hint:
            lines.append(hint)

    if recipe_block:
        lines.append(recipe_block)

    return '\n'.join(lines)


# ── implementation details ──

def tool_find_steps_cli_prepare(argv: list) -> list:
    """Turn `--agent TEXT` / `--agent=TEXT` flags into positional `agent: TEXT` steps, in place.

    Argparse consumes options and loses their position; the agent's step order is data, so the
    flag is rewritten before parsing. The returned list is ready for an argparse `query` nargs='*'.

    Search: prepare find cli agent flags, keep agent step order in argv
    """
    out = []
    items = list(argv or [])
    i = 0
    while i < len(items):
        arg = str(items[i])
        if arg == '--agent':
            if i + 1 < len(items):
                out.append(TOOL_FIND_STEPS_AGENT_PREFIX + ' ' + str(items[i + 1]))
                i += 2
                continue
            out.append(arg)
            i += 1
            continue
        if arg.startswith('--agent='):
            out.append(TOOL_FIND_STEPS_AGENT_PREFIX + ' ' + arg.split('=', 1)[1])
            i += 1
            continue
        out.append(items[i])
        i += 1
    return out


def tool_find_steps_cli_items(argv: list) -> list:
    """The explicit step items from parsed positional `query` strings, in their order.

    Search: explicit step items from cli query, build steps from positional args
    """
    return [str(one) for one in (argv or []) if str(one).strip()]


def tool_find_steps_cli_explicit(items: list) -> bool:
    """Whether the CLI positional strings are the agent's explicit steps, not an old word list.

    One quoted phrase — or the legacy word-by-word invocation of the connector cut (many bare
    words, no phrase, no `agent:` marker) — stays on the old single-query/connector path. Several
    quoted phrases, or an `agent:` marker, are explicit steps in the order the agent sent them.

    Search: explicit steps cli decision, pre split query detection
    """
    items = list(items or [])
    return bool(items) and (any(tool_find_steps_agent(one)[0] for one in items)
                            or (len(items) > 1 and any(len(str(one).split()) > 1 for one in items)))


def _tidy(text: str) -> str:
    """Separator tails at the part edges: spaces, punctuation and a dangling lone
    conjunction — ", and then" is cut at "and then", and "and" is left hanging as one word
    at the edge; removing the conjunction, we also remove the comma it hid behind."""
    text = text.strip().strip(TOOL_FIND_STEPS_PUNCT).strip()
    text = _TIDY_CONJUNCTION.sub('', text).strip()
    return text.strip(TOOL_FIND_STEPS_PUNCT).strip()


def _memoised_probe(probe, memo: dict | None = None):
    """The same wording at the same limit, searched once per chain: split and vote share it.

    A soft part probed for the cut and the same wording voted for a step, or
    one wording repeated in two steps, cost one search, not two — the
    prepared corpus behind `tool_find` already makes the repeat cheap, but
    a fake or a slow search in tests still pays once. Each call gets its own
    list; the record dicts are shared, as a second `tool_find` would return
    the same inventory rows.
    """
    memo = {} if memo is None else memo

    def call(text, limit=None, **kw):
        key = (text, limit, tuple(sorted(kw.items())))
        if key not in memo:
            memo[key] = list(probe(text, limit=limit, **kw)) if limit is not None else list(probe(text, **kw))
        return list(memo[key])

    return call


def _piece_best(piece: str, probe) -> float:
    """Best coverage of the part's findings; 0.0 — if there are few words (not a task of its own) or no findings."""
    if _words_count(piece) < TOOL_FIND_STEPS_MIN_WORDS:
        return 0.0
    return max((r.get('coverage', 0.0) for r in probe(piece, limit=TOOL_FIND_STEPS_PROBE)),
               default=0.0)


def _piece_searchable(piece: str, best: float, whole: float) -> bool:
    """The part is searched on its own: no worse than the whole and either confident (not below
    STRONG) or — when it starts with an action rather than a dependent word — not below the verb
    bar (TOOL_FIND_STEPS_ACTION). The concessive tail on "хоть/пусть" is a refinement of the previous
    task, not a second task: it is not searched separately and not cut, however strong its coverage
    looks."""
    if best < whole:
        return False
    words = TOOL_FIND_STEPS_WORD.findall(piece.lower().replace('ё', 'е'))
    if words and words[0] in TOOL_FIND_STEPS_TAIL:
        return False
    if best >= TOOL_FIND_STEPS_STRONG:
        return True
    return best >= TOOL_FIND_STEPS_ACTION and _starts_with_action(piece)


def _starts_with_action(text: str) -> bool:
    """The first significant word of the part is an action. English: a verb of
    `TOOL_FIND_STEPS_VERBS` (adverbs of `TOOL_FIND_STEPS_FILLER` before it are stepped over),
    with the two form rules of `_verb_english`. Cyrillic: the word is looked up in the ru→en
    dictionary of `tool_find` and the mapped words go through the SAME English lexicon — one
    dictionary read, no Russian morphology. Nouns, articles and unknown words never pass."""
    for word in TOOL_FIND_STEPS_WORD.findall(text.lower().replace('ё', 'е')):
        if word in TOOL_FIND_STEPS_FILLER:
            continue
        if TOOL_FIND_CYRILLIC.search(word):
            pairs = _ru_en_map()
            mapped = pairs.get(word) or pairs.get(_stem(word)) or ''
            return any(_verb_english(token) for token in mapped.split())
        return _verb_english(word)
    return False


def _verb_english(word: str) -> bool:
    """A lexicon verb, its `-ing` gerund ("making"→"make", "checking"→"check") or its
    `re-` twin ("reopen"→"open"). 3rd-person `-s` is not folded on purpose: at a part start
    it is usually the plural noun ("edits of settings", "checks pass"), not an order."""
    return (word in TOOL_FIND_STEPS_VERBS
            or word.endswith('ing') and (word[:-3] in TOOL_FIND_STEPS_VERBS
                                         or word[:-3] + 'e' in TOOL_FIND_STEPS_VERBS)
            or word.startswith('re') and word[2:] in TOOL_FIND_STEPS_VERBS)


def _words_count(text: str) -> int:
    """Words of letters no shorter than `TOOL_FIND_STEPS_MIN_WORD` (`ё` → `е`, as in search)."""
    return sum(1 for word in TOOL_FIND_STEPS_WORD.findall(text.lower().replace('ё', 'е'))
               if len(word) >= TOOL_FIND_STEPS_MIN_WORD)


def _vote(variants: list, probe) -> tuple:
    """The step's candidates by wording vote; return (pool in decreasing order, best coverage).

    The order key — first in how many wordings the candidate surfaced, then the sum of
    `1/(rank+1)`: that is how on the measurement the right one stood in the first two in all 13 steps.
    Documentation topics go after functions: a chain step is a tool, and a topic with common words
    ("report", "screen") would otherwise take its place and steer the choice.
    """
    votes, seen, records = defaultdict(float), defaultdict(int), {}
    best = 0.0
    for variant in variants:
        for rank, record in enumerate(list(probe(variant, limit=TOOL_FIND_STEPS_POOL))[:TOOL_FIND_STEPS_POOL]):
            key = (record.get('where'), record.get('name'))
            votes[key] += 1 / (rank + 1)
            seen[key] += 1
            records.setdefault(key, record)
            best = max(best, record.get('coverage', 0.0))
    order = sorted(votes, key=lambda k: (records[k].get('kind') == 'topic', -seen[k], -votes[k]))
    return [{'record': records[k], 'votes': votes[k], 'seen': seen[k]} for k in order], best


def _choose(steps: list, affinity: dict) -> None:
    """The combination of step tops with the greatest sum of votes and neighbour affinity;
    one record does not stand for two steps at once; the chosen — to the front of the pool."""
    options = [[e for e in step['pool'] if e['record'].get('kind') != 'topic'][:TOOL_FIND_STEPS_CHOICE]
               or step['pool'][:1] or [None] for step in steps]

    def total(combo):
        # ⚠ `seen` in the score is mandatory: the pool order is first `seen`, then the votes;
        # without it the first from one wording (vote 1.0) outran the one surfaced in all (0.5)
        # and the brute force moved the step even inside one area, where the affinity is equal
        score = sum(entry['seen'] + entry['votes'] for entry in combo if entry)
        # A project finding gets a bonus: the neighbouring steps' affinity (up to 1.0) must not
        # drown it — its own namespace has no affinity of its own, and a project tool's votes
        # are usually higher for the same intention
        score += TOOL_FIND_STEPS_PROJECT * sum(
            1 for entry in combo if entry and entry['record'].get('project'))
        for left, right in zip(combo, combo[1:]):
            if left and right:
                score += TOOL_FIND_STEPS_AFFINITY * tool_find_affinity_pair(
                    tool_find_affinity_namespace(left['record']),
                    tool_find_affinity_namespace(right['record']), affinity)
        return score

    # ⚠ One record — one step: the affinity inside one area is maximal (10), and without
    # this filter a neighbouring step's record from the same area beat the step's strong own
    # finding and stood for two steps at once (the "plain words" and "as PDF" steps — both
    # on pdf_report_build, though the first has its own #1 — text_humanize).
    def distinct(combo):
        keys = [(e['record'].get('where'), e['record'].get('name')) for e in combo if e]
        return len(set(keys)) == len(keys)

    # ⚠ All steps may yield the same record (a project with one tool): then the `distinct`
    # filter crosses out every combination — take the first without the distinctness requirement
    combos = list(itertools.product(*options))
    unique = [combo for combo in combos if distinct(combo)]
    best = max(unique or combos[:1], key=total)
    for step, entry in zip(steps, best):
        if entry and step['pool'] and entry is not step['pool'][0]:
            # remove+insert(0): the moved one stands at the peak, the original top one drops
            # exactly to the first "more:" — the step's own findings shift by one position but
            # are not thrown out of the printed list (a live example: G07.2 «run the script on
            # all nodes» — the peak deploy_precheck, while web_drive_page and ssh_fleet_run
            # stay in "more:").
            step['pool'].remove(entry)
            step['pool'].insert(0, entry)
            step['moved'] = True


def _affinity_roots(root, roots) -> list:
    """Roots for the affinity: project ones if given, plus the shared layer."""
    extra = [roots] if isinstance(roots, (str, Path)) else list(roots or [])
    return [*extra, root or TOOL_CATALOG_ROOT]


def _count_form(count: int) -> str:
    """Plural of the step counter for the chain header: "1 step", "2 steps"."""
    return 'step' if count == 1 else 'steps'


def _project_probe():
    """A chain inside a project is searched by the project search — the same law as the project entry.

    `cct tool_.tool_find_steps` is the shared entry: without the substitution it probes the plain
    `tool_find`, and what only the local index sees (the scored rows of its own modules,
    `ToolFindProject._halves`) does not reach the step — the step takes a layer function instead of
    the project one that `cct find` calls on the same words. When the current directory is a project
    with tools in `.clacoto` (in the unmigrated ones — in `src`), the probes are given to the
    project search (`chain_probe`, without a journal: the chain journal is kept by `_main`). No
    project — None, the probes stay shared.

    ⚠ The resolver is read from the file leaf (`project_files_class_find`), not from the
    dispatcher: `project_tools` sits above this floor's chain and its hub imports the search
    backend — through it the ring `project_tools` → `tool_find_project` → this module would
    close again. The leaf takes a declared class without importing the floor; the default the
    dispatcher builds (a project without its own search file) stays the dispatcher's, and here
    its absence is a miss, not an error: the probes stay shared. A failure is not a search
    failure either way.
    """
    try:
        from clacoto.project.project import (CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                                       PROJECT_LEGACY_TOOLS_DIR)
        from clacoto.project.project_files import project_files_class_find
        from clacoto.tool_.tool_find import _auto_roots

        for src in _auto_roots():
            if Path(src).name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR):
                finder = project_files_class_find(Path(src).parent)
                return finder.chain_probe() if finder is not None else None
    except Exception:
        return None
    return None


def _main(argv=None) -> None:
    """CLI: `python3 -m tool_.tool_find_steps "query" [--per-step N] [--root DIR] [--sem]`.

    Several positional arguments are explicit steps in the agent's order; `--agent TEXT` marks
    agent work (kept in the chain, not searched). One positional query keeps the connector path.
    Inside a project (the auto-root `.clacoto` is visible) the step probes are given to the
    project search — `_project_probe`, the same order law as `cct find`.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='A multi-step query — a tool chain: the query is cut into steps '
                    '("then", ";", "otherwise"), a step may have several wordings via "|".')
    ap.add_argument('query', nargs='*', help='one query, or several steps in order')
    ap.add_argument('--per-step', type=int, default=TOOL_FIND_STEPS_PER_STEP, metavar='N',
                    help='how many findings to show per step')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='project directory whose subdirectories are namespaces; repeatable')
    ap.add_argument('--sem', action='store_true',
                    help='call the semantic top-up on every step, not only on weak ones '
                         '(default — weak ones only)')
    ns = ap.parse_args(tool_find_steps_cli_prepare(
        list(argv) if argv is not None else sys.argv[1:]))

    items = tool_find_steps_cli_items(ns.query)
    explicit = tool_find_steps_cli_explicit(items)
    if explicit:
        result = tool_find_steps_from_items(items, per_step=ns.per_step, roots=ns.root,
                                            search=None if ns.root else _project_probe())
        query = ' '.join(tool_find_steps_agent(one)[1] for one in items)
    else:
        query = ' '.join(items)
        # Inside a project the probes go to the project search: the lifting of its own module
        # reaches the step. With explicit `--root` the probes stay shared: the project class knows
        # nothing about those roots.
        result = tool_find_steps(query, per_step=ns.per_step, roots=ns.root,
                                 search=None if ns.root else _project_probe())
    print(tool_find_steps_text(result, roots=ns.root, sem=ns.sem))
    tool_find_journal_chain(query, result)  # the print has already enriched `result` with data for the journal
    _log(result)


def _log(result: dict) -> None:
    """Every step — a `find` event of the `tool_usage` journal: the search counter and `tool_find_grow` see it.

    `shown` holds what the step actually printed: the peak and the "more:" lines in order (a
    function — with its own name), not only the passable modules in `hits`: the analysis sees what
    the agent SAW, not what survived the compression. The record does not grow beyond the printed list.

    ⚠ Without this the chain is invisible to the journal: `tool_find` writes the event only from its
    own CLI, and here it is called as a function. The write never throws.
    """
    from clacoto.tool_.tool_find import _closest_choices, _offered_choices, tool_find_confidence, tool_find_query_groups
    from clacoto.tool_.tool_usage import TOOL_USAGE_HITS, tool_usage_func_key, tool_usage_key, tool_usage_log
    for step in result['steps']:
        if step.get('agent'):
            continue
        found = step.get('found', [])
        keys = list(dict.fromkeys(k for k in (tool_usage_key(f) for f in found) if k))[:TOOL_USAGE_HITS]
        shown = [tool_usage_func_key(f) if f.get('kind') == 'func'
                 else tool_usage_key(f) or str(f.get('where') or '') for f in found]
        best = max((f.get('coverage', 0.0) for f in found), default=0.0)
        top = float((found[0] if found else {}).get('weight') or 0.0)
        verdict = step.get('verdict')
        if verdict not in ('confident', 'weak', 'none'):
            verdict, _weight = tool_find_confidence(
                found, words=len(tool_find_query_groups(str(step.get('text') or ''))))
        tool_usage_log('find', 'tool_find_steps', query=step['text'], hits=keys, n=len(found),
                       best=round(best, 2), weak=verdict != 'confident', verdict=verdict,
                       top_weight=round(top, 2), repo=Path.cwd().name,
                       shown=[s for s in shown if s],
                       offered=_offered_choices(step['text'], found, verdict),
                       closest=_closest_choices(found, verdict),
                       chain_id=str(result.get('chain_id') or ''),
                       step_index=int(step.get('index') or 0), step=str(step.get('text') or ''),
                       split_by=str(result.get('split_by') or ''))


if __name__ == '__main__':
    _main()
