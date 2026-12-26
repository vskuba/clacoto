"""The `dead` precheck rule: one check, one answer.

Search: dead precheck rule, names nobody reads, removed last caller.
Documentation: deploy_precheck
"""
import re
import subprocess
from clacoto.code_.code_dead import CODE_DEAD_GONE, code_dead
_WORD = re.compile(r'\w+')

from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK

def precheck_rule_dead(base: Path, going) -> list[dict]:
    """Names nobody reads — but only those that belong to this change.

    Search: dead precheck rule, deploy precheck dead check.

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
    srcs = [base / one for one in precheck_base.precheck_base_code_dir_names(base, *precheck_base.DEPLOY_PRECHECK_SRCS)]
    if not srcs:
        return [precheck_base.precheck_base_note('dead', f'{precheck_base.DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    files = going if going is not None else precheck_base.precheck_base_changed(base)
    dropped = _dropped(base)

    if not files and not dropped:
        return [precheck_base.precheck_base_note('dead', 'no departing changes visible — skipped')]

    out = []
    for src in srcs:
        for one in code_dead(str(src)):
            if one['verdict'] != CODE_DEAD_GONE:
                continue

            if precheck_base.precheck_base_short(base, one['file']) in files:
                why = 'introduced by this change'
            elif one['name'] in dropped:
                why = 'the change removed the last caller'
            else:
                continue

            out.append({'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
                        'what': f"{one['kind']} {one['name']} — {why}"})

    return out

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

    for args in (['diff', '-U0', f'{precheck_base.precheck_base_base_ref(base)}...HEAD'],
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

