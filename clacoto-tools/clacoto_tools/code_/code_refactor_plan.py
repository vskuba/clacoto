"""
Pattern proposals: the minimal catalog pattern that resolves each finding — a plan, never an edit.

Search: minimal pattern proposal for a smell or a drifted instance, plan with files interfaces tests first and steps, propose the smallest device that carries the fix
Documentation: code_refactor

    from clacoto_tools.code_.code_refactor_plan import code_refactor_plan_report

    report = code_refactor_plan_report(['src/App'])
    report['plans']   # one plan per finding, ranked by value then risk:
    # {'id', 'kind' ('smell' | 'drift'), 'title', 'source', 'evidence', 'pattern', 'rung',
    #  'verdict', 'reuse', 'files', 'interfaces', 'tests_first', 'steps', 'risk', 'value',
    #  'risk_score'}

    python -m clacoto_tools.code_.code_refactor_plan src/App        # text report, top ten
    python -m clacoto_tools.code_.code_refactor_plan src/App --all  # every plan
    python -m clacoto_tools.code_.code_refactor_plan src/App --json # machine readable

Every finding becomes one plan. A smell finding climbs its ladder (`CODE_REFACTOR_SMELL_LADDERS`) —
leave as is first, then the cheapest device that fits the evidence, never the richest: a private
helper stops at the keyword arguments, a wide public constructor with many call sites reaches the
Builder. An inventory row with drifts proposes completing its shape. Every plan carries the files
to touch, the interfaces to add, the tests to write FIRST, the ordered steps, the risk and the
evidence that motivates it, plus two verdicts of its own:

- `verdict` — propose, or leave as is when the value is low or the risk is high; a leave plan
  still names the shape it grows into and pins the behavior with a characterization test.
- `reuse` — an existing device of the pattern: inventory instances whose shape IS the proposed
  pattern (file:symbol), each with the recognized role it plays. Nothing recognized yields an empty
  list — the plan builds a new seam, the risk note says so, and the score rises. The spot's own
  symbols are never a reuse entry; they are what the plan reshapes, not what it reuses.

A plan is input for a human approval — the run edits nothing. The read-only contract is the
same the inventory keeps: the analyzed tree is only parsed and read, never written; a run
over a tree leaves every file byte-identical. Exit code is always 0 — a file that cannot be
parsed simply yields no findings, never a crash.
"""
import argparse
import re
import sys
from pathlib import Path

from clacoto_tools.code_.code_tree import code_tree_facts
from clacoto_tools.code_.pattern.code_pattern import code_pattern_texts
from clacoto_tools.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG
from clacoto_tools.code_.pattern.code_pattern import CodePatternCtx
from clacoto_tools.code_.pattern.code_pattern_inventory import CODE_PATTERN_INVENTORY_TRUST, code_pattern_inventory
from clacoto_tools.code_.pattern.code_pattern_roles import code_pattern_roles_check
from clacoto_tools.code_.smell.code_smell import code_smell_detect

# The first rung every ladder shares: leave the spot as it is and pin its behavior — the verdict
# a low-value or high-risk plan lands on. The device rungs below climb from it, cheapest first.
CODE_REFACTOR_LEAVE_AS_IS = {
    'id': 'leave_as_is',
    'pattern': None,
    'name_en': 'Leave As Is',
    'why': 'The finding is below the bar where a new device pays for itself — the spot works, its '
           'shape is readable, and a characterization test pins the behavior until the evidence '
           'grows.',
    'test': 'A test that pins the current behavior of the spot — fails if the spot is reshaped '
            'without the behavior changing.',
    'risk_note': 'Nothing changes: the only risk is a slow-burning smell left unaddressed — the '
                 'next run re-measures and upgrades the rung when the evidence grows.',
}

# The ladder per smell, cheapest rung first: `pattern` (a catalog id, or None for a rung that is
# a reshape of the spot itself), `name_en`, `why`, `test` (the failing test written first) and
# `risk_note`. One ladder per smell of `CODE_SMELL_CATALOG` — the test keeps the two registries in step.
CODE_REFACTOR_SMELL_LADDERS = {
    'long_parameter_list': [
        CODE_REFACTOR_LEAVE_AS_IS,
        {'id': 'keyword_args', 'pattern': None, 'name_en': 'Keyword Arguments',
         'why': 'A flat parameter list that outgrew the limit reads clearest as keyword-only '
                'arguments with defaults — the call sites name the axes they care about and the '
                'signature stops being positional order.',
         'test': 'A test that calls the spot with keywords and defaults — fails while the '
                 'signature is still a flat positional list.',
         'risk_note': 'Call sites keep working if the defaults mirror the old positions; the '
                      'change is local to the spot and its callers.'},
        {'id': 'parameter_object', 'pattern': 'parameter_object', 'name_en': 'Parameter Object',
         'why': 'A wide or default-heavy list is one concept with many axes: a parameter object '
                'carries the axes together, the spot takes one argument, and a new axis joins the '
                'object without touching the signature.',
         'test': 'A test that builds the parameter object and constructs the spot from it — fails '
                 'while the signature still lists every axis flat.',
         'risk_note': 'The object becomes a second vocabulary: every call site names it, so the '
                      'rename surface is the call sites — keep the old names as its fields.'},
        {'id': 'builder', 'pattern': 'builder', 'name_en': 'Builder',
         'why': 'A constructor with many optional axes is a telescoping constructor: the catalog '
                'Builder carries the same axes — step by step, with defaults that mirror the old '
                'parameters — and the signature stops growing with every new option.',
         'test': 'A test that constructs the product through the builder and asserts the result '
                 'equals the direct construction — fails while the signature is still a flat '
                 'parameter list.',
         'risk_note': 'The seam is local to the flagged class; callers keep working if the builder '
                      'defaults mirror the old parameters.'},
    ],
    'god_class': [
        CODE_REFACTOR_LEAVE_AS_IS,
        {'id': 'service_layer', 'pattern': 'service_layer', 'name_en': 'Service Layer',
         'why': 'A class that does too much needs homes for its capabilities: the Service Layer '
                'gives the split a shape — one service per capability, the god class shrinks to a '
                'coordinator of its participants.',
         'test': 'A test that an extracted service carries one capability and the god class no '
                 'longer references the extracted responsibility — fails while everything lives in '
                 'one class.',
         'risk_note': 'Splitting moves responsibilities: the dependency map shows the blast radius, '
                      'and every extracted service keeps its own tests through the steps.'},
    ],
    'feature_envy': [
        CODE_REFACTOR_LEAVE_AS_IS,
        {'id': 'move_method', 'pattern': None, 'name_en': 'Move Method',
         'why': 'a private or small method that reaches into one collaborator more than its own '
                'state belongs in that collaborator — the behavior moves, the envying class keeps '
                'its data and delegates',
         'test': 'a test that exercises the moved method through its new home and asserts the '
                 'result is unchanged — fails while the logic still lives in the envying class',
         'risk_note': 'the move is mechanical; the risk is callers that still expect the method on '
                      'the old class — a thin delegator keeps them working'},
        {'id': 'extract_function', 'pattern': None, 'name_en': 'Extract Function',
         'why': 'a method that reads a cluster of foreign members but owns little itself gives '
                'that cluster to a focused function — the method keeps its shape, the logic gets '
                'a home that reads the collaborator cleanly',
         'test': 'a test that calls the extracted function and asserts it reads the foreign '
                 'members and returns the same result — fails while the logic is inline',
         'risk_note': 'extraction is local; the risk is over-extracting — one function per '
                      'cluster, not one per member'},
        {'id': 'service_layer', 'pattern': 'service_layer', 'name_en': 'Service Layer',
         'why': 'A method that speaks another object\'s language belongs to that object\'s '
                'service: a service method operating on the envied collaborator (injected) puts '
                'the logic where its data is, and the envied class keeps its own vocabulary.',
         'test': 'A test that the envied behavior is exercised through the service with the '
                 'collaborator injected — fails while the method still reaches into foreign '
                 'members.',
         'risk_note': 'Moving the method changes call sites; the inventory rows of the affected '
                      'shapes keep the contract while the move happens.'},
    ],
    'shotgun_surgery': [
        CODE_REFACTOR_LEAVE_AS_IS,
        {'id': 'observer', 'pattern': 'observer', 'name_en': 'Observer',
         'why': 'Many modules change together because they are wired directly: an Observer seam — '
                'a dispatcher and a subscriber list — lets a change touch one module; the parse '
                'already shows the dispatch markers to reuse.',
         'test': 'A test that a change notifies subscribers through the seam without importing the '
                 'changed module — fails while the modules call each other directly.',
         'risk_note': 'An event seam trades direct calls for ordering: the plan keeps the old '
                      'direct path until the subscriber path is proven by tests.'},
    ],
    'duplicated_key_families': [
        CODE_REFACTOR_LEAVE_AS_IS,
        {'id': 'data_mapper', 'pattern': 'data_mapper', 'name_en': 'Data Mapper',
         'why': 'The same key family repeated across files is one representation without a home: '
                'a Data Mapper owns the conversion once (from_row / to_entity), and the copies '
                'become mapper calls.',
         'test': 'A test that both spots convert through the mapper and the key family appears in '
                 'one file only — fails while each file repeats the literal.',
         'risk_note': 'The mapper must keep both representations in step; its tests pin the '
                      'conversion before any call site moves.'},
    ],
}

# Value weights: a smell's severity and a drift's kind say how much the finding costs; a rank
# orders plans by value down, then risk score up, then file and line — stable for the same tree.
CODE_REFACTOR_VALUE_BY_SEVERITY = {'high': 3, 'medium': 2, 'low': 1}
CODE_REFACTOR_VALUE_CONTRADICTION = 3
CODE_REFACTOR_VALUE_ABSENT = 2
# The verdict bar: a plan whose value sits at or below this leaves as is — the evidence is real
# but not worth a change yet. A high risk score leaves too, whatever the value.
CODE_REFACTOR_VERDICT_LOW_VALUE = 1
# Risk score bands: files + interfaces + steps up to these counts are low, then medium, else high.
# A one-file plan with one interface and the five steps scores 7 — the smallest plan is low.
CODE_REFACTOR_RISK_LOW_MAX = 7
CODE_REFACTOR_RISK_MEDIUM_MAX = 11
# The long_parameter_list ladder's evidence bars: a constructor with at least this many defaulted
# axes and at least this many call sites reaches the Builder; a spot with a private name or a test
# file stops at the first two rungs; a list of at least this many parameters (or one this
# default-heavy) reaches the parameter object.
CODE_REFACTOR_CONSTRUCTOR_NAMES = ('__init__', '__construct', 'constructor')
CODE_REFACTOR_BUILDER_DEFAULTS = 3
CODE_REFACTOR_BUILDER_CALL_SITES = 5
CODE_REFACTOR_PARAM_OBJECT_MIN = 8
CODE_REFACTOR_PRIVATE_CALL_SITES = 2
# The feature_envy ladder's evidence bars: a private method or one reaching for at most two
# foreign members moves into its one collaborator; a wider cluster owned by a method with at
# most one own member use is extracted into a focused function; the rest reaches a Service
# Layer. A method spanning several collaborators or an unknown one stays at Service Layer.
CODE_REFACTOR_ENVY_MOVE_MEMBERS = 2
CODE_REFACTOR_ENVY_LOW_OWN = 1
# A device plan with no existing instance of its pattern proposes a new seam: the risk rises by
# this much — a seam invented from nothing carries more risk than one built on an existing device.
CODE_REFACTOR_NEW_SEAM_RISK = 2
# Listing caps — a plan lists what fits a glance, the rest stays in the dict.
CODE_REFACTOR_REUSE_LIMIT = 6
CODE_REFACTOR_FILES_LIMIT = 8


def code_refactor_plan_report(paths) -> dict:
    """Propose the minimal pattern plan for every finding: smell findings and drifted rows.

    Search: one plan per smell finding and per drifted inventory row, ranked by value and risk

    Args:
        paths: files or directories with code (any language `code_tree_facts` reads).

    Returns:
        dict: `label` (paths joined), `files`, `langs`, `plans` — one per finding, ranked by
        value down then risk score up — and `counts` (`plans`, `by_kind`, `by_risk`, `by_verdict`).
        The run is read-only: nothing in the analyzed tree is written.
    """
    paths = list(paths if isinstance(paths, (list, tuple)) else [paths]) or ['.']
    inventory = code_pattern_inventory(paths)
    smells = code_smell_detect(paths)
    facts = code_tree_facts(paths)
    texts = code_pattern_texts(facts)
    ctx = CodePatternCtx(facts, texts)
    rows = inventory['rows']

    plans = []
    for row in rows:
        if row['drifts']:
            plans.append(_code_refactor_drift_plan(row, ctx, rows))
    for finding in smells['findings']:
        plans.append(_code_refactor_smell_plan(finding, ctx, rows))

    plans.sort(key=lambda plan: (-plan['value'], plan['risk_score'],
                                 plan['source']['file'], plan['source']['line']))
    for index, plan in enumerate(plans, start=1):
        plan['id'] = f'P-{index:02d}'

    counts = {'plans': len(plans), 'by_kind': {'smell': 0, 'drift': 0},
              'by_risk': {'low': 0, 'medium': 0, 'high': 0},
              'by_verdict': {'propose': 0, 'leave_as_is': 0}}
    for plan in plans:
        counts['by_kind'][plan['kind']] += 1
        counts['by_risk'][plan['risk']['level']] += 1
        counts['by_verdict'][plan['verdict']] += 1
    return {'label': ' · '.join(str(path) for path in paths) or '.',
            'files': inventory['files'], 'langs': inventory['langs'],
            'plans': plans, 'counts': counts}


def _code_refactor_smell_plan(finding: dict, ctx, rows) -> dict:
    """One smell finding → one plan: the ladder rung the evidence fits, its verdict, and the steps.

    The rung comes from `CODE_REFACTOR_SMELL_LADDERS` — the cheapest device that resolves the spot, not
    the richest. A device rung's roles are checked over the finding's own file (a synthesized
    instance of the pattern), so the interfaces are the catalog shape's real gaps; the reuse list
    names an existing inventory instance of the pattern, same-file first — an empty list means a
    new seam and the risk rises. A rung with no catalog device proposes the reshape itself; it has
    no reuse list — the spot's own symbols are what it reshapes, not what it reuses.
    """
    smell_id = finding['smell']
    evidence = finding['evidence']
    name = evidence.get('name') or finding['detail'].split(' — ')[0]
    method = evidence.get('method') or evidence.get('name') or name
    cls = evidence.get('class') or None
    if cls is None:
        holder = evidence.get('in') or ''
        cls = holder[len('class '):] if holder.startswith('class ') else None
    param_text = _code_refactor_param_text(finding, ctx)
    call_sites = _code_refactor_call_sites(name, cls, ctx.texts)
    walker = _code_refactor_walker_leave(smell_id, method, cls)
    rung = (CODE_REFACTOR_LEAVE_AS_IS if walker else
            _code_refactor_rung(smell_id, name, cls, finding['file'], param_text,
                          finding['measured'], call_sites, finding['severity'], finding, ctx))

    files = [finding['file']]
    for extra in (evidence.get('files') or
                  [partner['file'] for partner in evidence.get('partners') or []]):
        if extra not in files and len(files) < CODE_REFACTOR_FILES_LIMIT:
            files.append(extra)

    if rung['pattern'] is None:
        interfaces = [f"{rung['name_en']} — {rung['why']}"]
        reuse = []
    else:
        inst = {'id': rung['pattern'], 'classes': ctx.classes_in(finding['file']),
                'funcs': [func['name'] for func in ctx.facts['funcs']
                          if func['file'] == finding['file']],
                'file': finding['file'], 'line': finding['line'], 'evidence': []}
        checked = code_pattern_roles_check(rung['pattern'], inst, ctx)
        interfaces = [f"{role['role']} — {role['expect']}"
                      for role in checked['roles'] if not role['found']]
        if not interfaces:
            interfaces = [f"a {rung['name_en']} seam — {rung['why']}"]
        reuse = _code_refactor_reuse(rung['pattern'], finding['file'], rows)

    steps = _code_refactor_steps(rung, name, finding['file'], interfaces, reuse, smell_id, files[1:],
                           finding, ctx)
    tests_first = [rung['test']]
    value = CODE_REFACTOR_VALUE_BY_SEVERITY[finding['severity']]
    bump = CODE_REFACTOR_NEW_SEAM_RISK if (rung['pattern'] is not None and not reuse) else 0
    notes = rung['risk_note']
    if bump:
        notes += (' No existing device of this pattern in the neighborhood — a new seam: the risk '
                  'rises with it.')
    risk_score = _code_refactor_risk_score(files, interfaces, steps) + bump
    level = _code_refactor_level(risk_score)
    if walker:
        verdict = 'leave_as_is'
    else:
        verdict = ('propose' if value > CODE_REFACTOR_VERDICT_LOW_VALUE and level != 'high'
                   else 'leave_as_is')
    if verdict == 'leave_as_is':
        steps = _code_refactor_leave_steps(rung, name, finding['file'])
        tests_first = [CODE_REFACTOR_LEAVE_AS_IS['test']]
        risk_score = _code_refactor_risk_score(files, interfaces, steps) + bump
        level = _code_refactor_level(risk_score)
        notes += ' Verdict: leave as is — pin the behavior and revisit when the evidence grows.'
    return {
        'kind': 'smell',
        'title': f"{name} at {finding['file']}:{finding['line']} → {rung['name_en']}",
        'source': {'id': smell_id, 'file': finding['file'], 'line': finding['line'],
                   'detail': finding['detail']},
        'evidence': [{'file': finding['file'], 'line': finding['line'], 'id': smell_id,
                      'kind': 'smell', 'text': finding['detail']}],
        'pattern': {'id': rung['pattern'] or rung['id'], 'name_en': rung['name_en'],
                    'why': rung['why']},
        'rung': rung['id'],
        'verdict': verdict,
        'reuse': reuse,
        'files': files,
        'interfaces': interfaces,
        'tests_first': tests_first,
        'steps': steps,
        'risk': {'level': level, 'notes': notes},
        'value': value,
        'risk_score': risk_score,
    }


def _code_refactor_drift_plan(row: dict, ctx, rows) -> dict:
    """One drifted inventory row → one plan: fill the missing roles of its shape, reusing its own symbols.

    The pattern is the row's shape (a dialect resolves to its parent); the interfaces are the
    roles the inventory could not find; the tests come first, one per missing role. The reuse list
    names the row's own found symbols — the instance is the device the plan builds on — then the
    other inventory rows of the same shape, same-file first.
    """
    pattern = next((item for item in CODE_PATTERN_CATALOG if item['id'] == row['shape']), None) \
        or {'id': row['shape'], 'name_en': row['name_en'], 'why': f"complete the {row['name_en']} shape"}
    gaps = [role for role in row['roles'] if not role['found']]
    files = _code_refactor_files(row)
    companions_text = f" and its companions ({', '.join(files[1:4])})" if files[1:] else ''
    interfaces = [f"{role['role']} — {role['expect']}" for role in gaps] \
        or [f"keep the {pattern['name_en']} shape — every role is filled"]
    tests_first = [f"Write a test for the {role['role']} role of the {pattern['name_en']} — it "
                   f"fails while the role is missing." for role in gaps] \
        or [f"Keep the {pattern['name_en']} shape tested — the row stays complete."]
    reuse = _code_refactor_reuse(pattern['id'], row['file'], rows)
    gap_names = '; '.join(role['role'] for role in gaps[:4]) + ('…' if len(gaps) > 4 else '')
    first = (f"Write a test per missing role: {gap_names} — each fails while its role is unfilled."
             if gaps else f"Pin the {pattern['name_en']} roles with a test — the drifts say what "
                          f"the shape expects.")
    second = (f"Add the missing roles to {row['file']}{companions_text} — {gap_names}; the found "
              f"roles keep their symbols and the drifts name what they expect."
              if gaps else f"Keep the {pattern['name_en']} shape in {row['file']}{companions_text} "
                           f"— the drifts name what disagrees; the found roles keep their symbols.")
    steps = [
        first,
        second,
        f"Reconcile the {pattern['name_en']} drifts in {row['file']} — the shapes agree, the row's "
        f"completeness rises and the drifts are gone; the confidence rule keeps its own wording.",
        f"Re-run the inventory: the {row['name_en']} row shows the roles filled — a plan is done "
        f"when its own tests pass.",
        'Checks between steps: the base precheck and this plugin\'s suite; a step that cannot go '
        'green is reported, not forced.',
    ]
    contradiction = any(drift['kind'] == 'contradiction' for drift in row['drifts'])
    value = (CODE_REFACTOR_VALUE_CONTRADICTION if contradiction else CODE_REFACTOR_VALUE_ABSENT) \
        + (1 if row['completeness'] < CODE_PATTERN_INVENTORY_TRUST else 0)
    risk_score = _code_refactor_risk_score(files, interfaces, steps)
    level = _code_refactor_level(risk_score)
    notes = (f"The plan completes the {pattern['name_en']} shape at {row['file']} — the missing "
             f"roles are the interfaces and the found symbols are kept; the drifts resolve and "
             f"the confidence rule rises with them.")
    verdict = 'propose' if level != 'high' else 'leave_as_is'
    if verdict == 'leave_as_is':
        leave_rung = {'id': pattern['id'], 'name_en': pattern['name_en'],
                      'test': f"A role test for the {pattern['name_en']} shape — fails while a "
                              f"role is missing."}
        steps = _code_refactor_leave_steps(leave_rung, row['name_en'], row['file'])
        tests_first = [CODE_REFACTOR_LEAVE_AS_IS['test']]
        risk_score = _code_refactor_risk_score(files, interfaces, steps)
        level = _code_refactor_level(risk_score)
        notes += ' Verdict: leave as is — the shape costs more to complete than the drift is worth.'
    return {
        'kind': 'drift',
        'title': f"{row['name_en']} at {row['file']}:{row['line']} — complete the "
                 f"{pattern['name_en']} shape",
        'source': {'id': row['id'], 'file': row['file'], 'line': row['line'],
                   'detail': f"{row['completeness']}% complete, {len(row['drifts'])} drifts"},
        'evidence': [{'file': drift['evidence'].get('file') or row['file'],
                      'line': drift['evidence'].get('line') or row['line'],
                      'id': drift['id'], 'kind': 'drift', 'text': drift['text']}
                     for drift in row['drifts']],
        'pattern': {'id': pattern['id'], 'name_en': pattern['name_en'],
                    'why': f"The {pattern['name_en']} shape needs its missing roles filled — the "
                           f"row drifts until they are."},
        'rung': pattern['id'],
        'verdict': verdict,
        'reuse': reuse,
        'files': files,
        'interfaces': interfaces,
        'tests_first': tests_first,
        'steps': steps,
        'risk': {'level': level, 'notes': notes},
        'value': value,
        'risk_score': risk_score,
    }


def _code_refactor_rung(smell_id: str, name: str, cls, file: str, param_text: str,
                  measured: int, call_sites: int, severity: str, finding: dict = None,
                  ctx=None) -> dict:
    """The ladder rung the evidence fits: the cheapest device that resolves the spot — never the richest.

    A low-severity spot leaves as is; a long parameter list climbs by evidence — a wide public
    constructor with many call sites reaches the Builder, a private helper or a test file stops at
    the first two rungs, a wide or default-heavy list reaches the parameter object, and a flat list
    that outgrew the limit gets keyword-only arguments. Feature envy picks move, extract or the
    Service Layer from the method's private/small shape, its foreign-member cluster and its own
    member uses; the other smells reach their sole device rung.
    """
    ladder = CODE_REFACTOR_SMELL_LADDERS[smell_id]
    if smell_id != 'long_parameter_list':
        if severity == 'low':
            return ladder[0]
        if smell_id == 'feature_envy' and finding is not None and ctx is not None:
            return _code_refactor_feature_envy_rung(ladder, finding, ctx)
        return ladder[-1]
    defaults = param_text.count('=')
    if name in CODE_REFACTOR_CONSTRUCTOR_NAMES and defaults >= CODE_REFACTOR_BUILDER_DEFAULTS \
            and call_sites >= CODE_REFACTOR_BUILDER_CALL_SITES:
        return ladder[-1]
    stem = Path(file).stem
    if name.startswith('_') or stem.endswith('_test') or stem.startswith('test'):
        return ladder[0] if call_sites <= CODE_REFACTOR_PRIVATE_CALL_SITES else ladder[1]
    if measured >= CODE_REFACTOR_PARAM_OBJECT_MIN or defaults >= CODE_REFACTOR_BUILDER_DEFAULTS:
        return ladder[2]
    return ladder[1]


def _code_refactor_feature_envy_rung(ladder, finding: dict, ctx) -> dict:
    """Move a private/small one-collaborator method, extract a wider cluster, else Service Layer.

    The evidence is the method name, the distinct foreign members and the own member uses. A
    collaborator is one recognized class whose methods cover all the foreign members; a method
    spanning several or no recognized class cannot name a move target and takes the Service Layer.
    """
    evidence = finding.get('evidence') or {}
    members = evidence.get('foreign_members') or []
    own = evidence.get('own_uses') or 0
    method = evidence.get('method') or ''
    envying = evidence.get('class') or ''
    if not members:
        return ladder[-1]
    wanted = set(members)
    collaborators = [name for name in sorted(ctx.classes)
                     if name != envying
                     and wanted <= set(ctx.classes[name].get('method_names') or [])]
    if len(collaborators) != 1:
        return ladder[-1]
    if method.startswith('_') or len(members) <= CODE_REFACTOR_ENVY_MOVE_MEMBERS:
        return ladder[1]
    if own <= CODE_REFACTOR_ENVY_LOW_OWN:
        return ladder[2]
    return ladder[-1]


def _code_refactor_call_sites(name: str, cls, texts) -> int:
    """How many places call the spot — word-boundary hits across the tree, minus the declaration."""
    return max(0, len(_code_refactor_call_site_locs(cls or name, texts)) - 1)


def _code_refactor_call_site_locs(needle, texts, decl=None) -> list:
    """Where the spot is used — (file, line) of every word-boundary hit, the declaration excluded.

    The needle is the class or function name; `decl` is the (file, line) of the declaration, which
    is dropped so the list holds call sites only. Line numbers count newlines before each match.
    """
    if not needle:
        return []
    pattern = re.compile(rf'\b{re.escape(needle)}\b')
    locs = []
    for file, text in texts.items():
        for match in pattern.finditer(text):
            line = text.count('\n', 0, match.start()) + 1
            if decl and (file, line) == decl:
                continue
            locs.append((file, line))
    return locs


def _code_refactor_param_names(evidence: dict) -> list:
    """The parameter names a long list carries — the carrier's fields, minus the receiver."""
    return [name for name in (evidence.get('params') or [])
            if name not in ('self', 'this', 'cls')]


def _code_refactor_envied(members: list, envying, ctx) -> str:
    """The class the envied members belong to — the best method-name match, or '' when unclear.

    The envying class is excluded; ties go to the alphabetically first class. A member name that
    matches no class leaves the envied class unnamed — the step then speaks of the collaborator.
    """
    if not members:
        return ''
    member_set = set(members)
    best, best_hits = '', 0
    for name in sorted(ctx.classes):
        if name == envying:
            continue
        hits = len(set(ctx.classes[name].get('method_names') or []) & member_set)
        if hits > best_hits:
            best, best_hits = name, hits
    return best if best_hits else ''


def _code_refactor_camel(text: str) -> str:
    """snake_case or a class name to CamelCase — the base of a proposed carrier name."""
    parts = [part for part in re.split(r'[_\s]+', text.strip()) if part]
    return ''.join(part[:1].upper() + part[1:] for part in parts)


def _code_refactor_walker_leave(smell_id: str, method: str, cls) -> bool:
    """A private method of an AST walker or visitor that reads node members is fine as it is.

    Walkers and visitors exist to touch node members — that is their job, not feature envy. A
    private method doing so needs no device: leave it and pin the behavior with a characterization
    test until the evidence says otherwise.
    """
    return (smell_id == 'feature_envy' and bool(cls) and method.startswith('_')
            and ('Walker' in cls or 'Visitor' in cls))


def _code_refactor_param_text(finding: dict, ctx) -> str:
    """The raw signature text of the flagged spot — the code map's own `params` string."""
    for func in ctx.facts['funcs']:
        if func['file'] == finding['file'] and func['line'] == finding['line']:
            return func.get('params') or ''
    name = finding['evidence'].get('name') or ''
    for func in ctx.facts['funcs']:
        if func['file'] == finding['file'] and func['name'] == name:
            return func.get('params') or ''
    return ''


def _code_refactor_files(row: dict) -> list:
    """The files a drift plan touches: the row's own file first, then the drift evidence files."""
    files = [row['file']]
    for drift in row['drifts']:
        extra = drift['evidence'].get('file')
        if extra and extra not in files and len(files) < CODE_REFACTOR_FILES_LIMIT:
            files.append(extra)
    return files


def _code_refactor_reuse(pattern_id: str, spot_file: str, rows) -> list:
    """The existing devices the plan reuses: recognized instances of the proposed pattern only.

    A reuse entry comes from an inventory row whose shape IS the proposed pattern — the same file
    first, then the same directory, then the rest of the tree — and carries the recognized role the
    instance plays. Nothing recognized yields an empty list: the plan builds a new seam, the risk
    note says so and the score rises. The spot's own symbols are never a reuse entry — they are
    what the plan reshapes, not what it reuses.
    """
    reuse = []
    seen = set()
    spot_dir = str(Path(spot_file).parent)

    def _near(item):
        return (item['file'] != spot_file, str(Path(item['file']).parent) != spot_dir,
                item['file'], item['line'])

    for row in sorted(rows, key=_near):
        if row['shape'] != pattern_id:
            continue
        symbol = row['classes'][0] if row['classes'] else row['name_en']
        if symbol in seen:
            continue
        seen.add(symbol)
        roles = [role['role'] for role in row['roles'] if role['found']]
        reuse.append({'symbol': symbol, 'file': row['file'], 'line': row['line'],
                      'role': ', '.join(roles) if roles else pattern_id})
        if len(reuse) >= CODE_REFACTOR_REUSE_LIMIT:
            break
    return reuse


def _code_refactor_steps(rung: dict, name: str, file: str, interfaces: list, symbols: list,
                   smell_id: str, companions: list, finding: dict, ctx) -> list:
    """The ordered steps of a propose verdict — concrete for the two workhorse smells.

    A parameter object names its fields and call sites; a feature-envy move names the envied class
    and the foreign members. Other rungs keep the generic shape: the failing test first, then the
    seam over the reuse symbols (a device rung) or the reshape of the spot (a rung with no catalog
    device), then the checks. A step that cannot go green is reported, not forced.
    """
    if smell_id == 'long_parameter_list' and rung['id'] == 'parameter_object':
        return _code_refactor_param_object_steps(rung, finding, ctx)
    if smell_id == 'feature_envy' and rung['id'] != CODE_REFACTOR_LEAVE_AS_IS['id']:
        return _code_refactor_feature_envy_steps(rung, finding, ctx)
    reuse = ', '.join(symbol['symbol'] for symbol in symbols[:3]) or 'the code at the spot'
    companions_text = f" and its companions ({', '.join(companions[:3])})" if companions else ''
    if rung['pattern'] is None:
        return [
            f"Write the failing test first: {rung['test']}",
            f"Reshape the {name} spot in {file} — {rung['why']} — keeping {reuse}.",
            f"Check the shape: the {smell_id} finding is gone or the spot reads in the "
            f"{rung['name_en']} form.",
            'Checks between steps: the base precheck and this plugin\'s suite; a step that cannot '
            'go green is reported, not forced.',
        ]
    interface_step = f"Add the interfaces: {'; '.join(interfaces[:3])}" \
        + ('…' if len(interfaces) > 3 else '')
    return [
        f"Write the failing test first: {rung['test']}",
        interface_step,
        f"Add the {rung['name_en']} seam in {file}{companions_text} — {rung['why']} — reusing "
        f"{reuse} instead of a parallel device.",
        f"Check the shape: the {smell_id} finding is gone and the {rung['name_en']} roles stay "
        f"filled.",
        'Checks between steps: the base precheck and this plugin\'s suite; a step that cannot go '
        'green is reported, not forced.',
    ]


def _code_refactor_param_object_steps(rung: dict, finding: dict, ctx) -> list:
    """Concrete steps for the parameter object rung — the carrier, its fields, the call sites.

    The step names the parameters the carrier bundles, proposes the carrier name from the spot, and
    counts the call sites that change so the human sees the blast radius before approving.
    """
    evidence = finding['evidence']
    holder = evidence.get('in') or ''
    cls = holder[len('class '):] if holder.startswith('class ') else None
    name = evidence.get('name') or finding['detail'].split(' — ')[0]
    params = _code_refactor_param_names(evidence)
    base = cls if (name in CODE_REFACTOR_CONSTRUCTOR_NAMES and cls) else (name or cls or 'Spot')
    carrier = _code_refactor_camel(base) + 'Params'
    locs = _code_refactor_call_site_locs(cls or name, ctx.texts,
                                   decl=(finding['file'], finding['line']))
    top = ', '.join(f'{file}:{line}' for file, line in locs[:5]) or 'the call sites of the spot'
    fields = ', '.join(params[:8]) + ('…' if len(params) > 8 else '') if params else 'the values'
    count = len(params)
    return [
        f"Write the failing test first: {rung['test']}",
        f"Add the carrier `{carrier}` in {finding['file']}: bundle the {count} parameter(s) "
        f"({fields}) into one small data object — each becomes a field; call sites that pass a "
        f"stable subset together hint at natural field groups.",
        f"Repoint the {len(locs)} call site(s) to the carrier — {top}. `{name}` then reads the "
        f"values from one `{carrier}` argument instead of {count} positional parameters.",
        f"Check the shape: the long_parameter_list finding is gone — `{name}` takes `{carrier}` "
        f"and the signature stays short and stable as values are added or removed.",
        'Checks between steps: the base precheck and this plugin\'s suite; a step that cannot go '
        'green is reported, not forced.',
    ]


def _code_refactor_feature_envy_steps(rung: dict, finding: dict, ctx) -> list:
    """Concrete steps for a feature-envy rung — the envied class and the foreign members.

    The step names the envied class (inferred from the foreign members) and the top members the
    envying method reaches for, then the cheapest move the rung proposes.
    """
    evidence = finding['evidence']
    cls = evidence.get('class') or ''
    method = evidence.get('method') or finding['detail'].split(' — ')[0]
    members = evidence.get('foreign_members') or []
    envied = _code_refactor_envied(members, cls, ctx) or 'the collaborator that owns these members'
    members_text = ', '.join(members[:5]) + ('…' if len(members) > 5 else '') or 'the foreign members'
    if rung['id'] == 'move_method':
        move = (f"Move `{cls}::{method}` to `{envied}` — it already reaches for {members_text} "
                f"more than its own state. `{envied}` gains the behavior; `{cls}` keeps its own "
                f"fields and delegates.")
    elif rung['id'] == 'extract_function':
        move = (f"Extract the foreign logic of `{cls}::{method}` into a focused function that "
                f"reads {members_text} from `{envied}` — `{cls}::{method}` keeps its shape and "
                f"delegates to it.")
    else:
        move = (f"Introduce an `{envied}` service that owns {members_text}; `{cls}::{method}` "
                f"becomes a thin caller of the service instead of reaching into the members.")
    return [
        f"Write the failing test first: {rung['test']}",
        move,
        f"Keep `{cls}::{method}` readable after the move — the envying class holds its own data "
        f"and the {rung['name_en']} carries the behavior the members imply.",
        f"Check the shape: the feature_envy finding is gone — `{cls}::{method}` treats "
        f"{members_text} as its own behavior, not as a stranger's.",
        'Checks between steps: the base precheck and this plugin\'s suite; a step that cannot go '
        'green is reported, not forced.',
    ]


def _code_refactor_leave_steps(rung: dict, name: str, file: str) -> list:
    """The ordered steps of a leave-as-is verdict — pin the behavior, leave the code, record for the next run."""
    target = ('no new device pays for itself yet' if rung['id'] == CODE_REFACTOR_LEAVE_AS_IS['id']
              else f"the {rung['name_en']} shape is what the spot grows into")
    return [
        f"Write the characterization test first: {CODE_REFACTOR_LEAVE_AS_IS['test']}",
        f"Leave the code as it is — {target} (the spot: {name} at {file}).",
        'Record the finding for the next run — when the evidence grows past the bar the ladder '
        'upgrades the rung.',
    ]


def _code_refactor_risk_score(files: list, interfaces: list, steps: list) -> int:
    """The plan's risk score: files + interfaces + steps — the work a human approves in one glance."""
    return len(files) + len(interfaces) + len(steps)


def _code_refactor_level(score: int) -> str:
    """The risk band a score lands in: low, medium, then high."""
    if score <= CODE_REFACTOR_RISK_LOW_MAX:
        return 'low'
    if score <= CODE_REFACTOR_RISK_MEDIUM_MAX:
        return 'medium'
    return 'high'


def _main(argv) -> int:
    """The command line: the ranked plans as text or JSON — top ten by default, --all for every plan."""
    parser = argparse.ArgumentParser(
        prog='code_refactor_plan',
        description='Propose the minimal catalog pattern for every smell finding and every drifted '
                    'pattern instance — one plan per finding, ranked by value and risk. A plan is a '
                    'proposal for human approval; the run edits nothing.',
        epilog='Exit code is always 0 — a file that cannot be parsed simply yields no plans.')
    parser.add_argument('paths', nargs='*', default=['.'],
                        help='files or directories to scan (default: the current directory)')
    parser.add_argument('--json', action='store_true', help='print the report as JSON')
    parser.add_argument('--all', action='store_true',
                        help='show every plan in the text report, not only the top ten')
    args = parser.parse_args(argv)
    from clacoto_tools.code_ import code_refactor_report
    report = code_refactor_plan_report(args.paths)
    if args.json:
        print(code_refactor_report.code_refactor_report_json(report))
    else:
        show = None if args.all else code_refactor_report.CODE_REFACTOR_REPORT_SHOW_LIMIT
        print(code_refactor_report.code_refactor_report_text(report, show=show))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))