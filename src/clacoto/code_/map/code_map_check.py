"""
Schema model checks — findings visible on the picture and highlighted by the rendering.

The checks look only at the model (`code_map_model`), so they are the same for all languages:

| kind | level | what |
|-----|---------|-----|
| `drop` | crit | a check result (`bool`, `validate*`/`verify*`/`is*`) is dropped — the check decides nothing |
| `unsafe` | minor | an **input** data key (request, response, notification, body, JSON) is read without a presence check |
| `escape` | minor | exceptions are thrown and not caught before the entry — the caller decides the outcome (one row per scenario) |

⚠ `unsafe` is for input only: the program reads its own dicts by key legitimately, and on
`clacoto` the check without this filter gave 71 noise out of 71 (02.12). Input is recognized by variable
name (`CODE_MAP_CHECK_INPUT`), the mark is set by the model (`step['input']`); a key already
checked in this scenario (a guarded read, a condition with it) is read safely further.
⚠ A key is a pair (family, name), as in the model: the request's `threeD` is not checked by a condition on
the response's `threeD`. A key passed to another scenario (`step['shared']`) is no longer input.
⚠ `escape` is minor, not a risk: for a library a throw is a contract with the caller. It matters where
the calling framework turns any exception into an outcome (payment FAILED) — that is visible on the ribbon.

Finding: {'kind', 'level', 'scenario', 'text', 'file', 'line'}. Levels — `crit`, `warn`, `minor`.
"""
import re

CODE_MAP_CHECK_LEVELS = ('crit', 'warn', 'minor')
CODE_MAP_CHECK_INPUT = re.compile(
    r'(request|response|notification|payload|body|query|params|json|decode|input|event|message|'
    r'headers|form|post|webhook|callback)', re.I)


def code_map_check(model: dict) -> list:
    """
    Findings over the model — from severe to minor, no duplicates by (kind, file, line).

    Returns:
        [{'kind', 'level', 'scenario', 'text', 'file', 'line'}]
    """
    found, seen = [], set()

    def add(kind, level, scenario, text, file, line):
        # `escape` — one row per scenario: a shared throw (`ApiManager:255`) at two entries — two findings.
        key = (kind, file, line, scenario if kind == 'escape' else '')
        if key not in seen:
            seen.add(key)
            found.append({'kind': kind, 'level': level, 'scenario': scenario, 'text': text,
                          'file': file, 'line': line})

    for scenario in model['scenarios']:
        label = scenario['label']
        checked, escapes = set(), []
        for step in scenario['steps']:
            if step['kind'] == 'drop':
                add('drop', 'crit', label, f"result of {step['label']}() dropped — the check affects nothing",
                    step['file'], step['line'])
            elif step['kind'] == 'throw' and not step['caught']:
                escapes.append(step)
            elif step['kind'] == 'key' and step['op'] == 'read' and not step['shared']:
                # A key is a pair (family, name): the request's `threeD` and the response's `threeD` are not
                # checked by checking one, and "passed to another scenario" cannot be told by name alone.
                pair = (step['family'], step['label'])
                if step['safe'] or any(f"'{step['label']}'" in cond for cond in step['conds']):
                    checked.add(pair)
                elif pair not in checked and step['input']:
                    add('unsafe', 'minor', label, f"input data key '{step['label']}' is read without a presence check",
                        step['file'], step['line'])
        if escapes:
            names = sorted({step['label'] for step in escapes})
            add('escape', 'minor', label, f"escaping: {', '.join(names)} (places: {len(escapes)}) — the outcome "
                                          f"is decided by the caller", escapes[0]['file'], escapes[0]['line'])
    return sorted(found, key=lambda item: CODE_MAP_CHECK_LEVELS.index(item['level']))
