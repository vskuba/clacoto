"""The `keys` precheck rule: one check, one answer.

Search: keys precheck rule, dict registry keys disappeared.
Documentation: deploy_precheck
"""
import ast
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK

def precheck_rule_keys(base: Path, going) -> list[dict]:
    """Keys that vanished from dict registries: on prod the value silently reverts to the default.

    Search: keys precheck rule, deploy precheck keys check.

    The projects' rule: a setting key is not renamed — a value set by a human lives
    in the database under the **old** name, and with a rename it is silently lost
    for the eye: the registry is intact, and the panel shows the default.

    ⚠ `look`, not `stop`: the shared layer does not know which dicts here are data
    (settings JSON, contracts) and which are temporary structures. A human checks it
    themselves; a paired "X disappeared — Y appeared" in the same dict is almost
    always a rename.
    """
    files = [one for one in (going if going is not None else precheck_base.precheck_base_changed(base))
             if one.endswith('.py')]
    if not files:
        return [precheck_base.precheck_base_note('keys', 'no departing python files — skipped')]

    out = []
    for one in files:
        try:
            now = _dicts((base / one).read_text(encoding='utf-8', errors='replace'))
        except (OSError, SyntaxError):
            continue

        for name, (line, was) in _dicts(precheck_base.precheck_base_show(base, one)).items():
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

