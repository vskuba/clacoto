"""The `api` precheck rule: one check, one answer.

Search: api precheck rule, frozen API names and level move together.
Documentation: deploy_precheck
"""
import ast
import subprocess
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP

def precheck_rule_api(base: Path, going) -> list[dict]:
    """The frozen public names and the API level move together (`docs/rule/ecosystem_versioning.md` §1).

    Search: api precheck rule, deploy precheck api check.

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
        return [precheck_base.precheck_base_note('api', f'no {rel} — skipped')]
    now = _api_decl(spot.read_text(encoding='utf-8'))
    got = subprocess.run(['git', '-C', str(base), 'show', f'{precheck_base.precheck_base_base_ref(base)}:{rel}'],
                         capture_output=True, text=True, check=False)
    if got.returncode != 0:
        return [precheck_base.precheck_base_note('api', f'no {precheck_base.precheck_base_base_ref(base)} copy of {rel} — not compared')]
    before = _api_decl(got.stdout)
    if now is None or before is None:
        return [precheck_base.precheck_base_note('api', 'the level/names declarations did not parse — not compared')]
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

