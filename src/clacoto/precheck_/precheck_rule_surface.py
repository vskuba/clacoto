"""The `surface` precheck rule: one check, one answer.

Search: surface precheck rule, frozen surface import off the public face.
Documentation: deploy_precheck
"""
from clacoto.clacoto.code_.code_surface import code_surface_findings
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_surface(base: Path, going) -> list[dict]:
    """The frozen-surface line: an extension importing the base off its public face.

    Search: surface precheck rule, deploy precheck surface check.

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
        return [precheck_base.precheck_base_note('surface', 'the base repo is the surface itself — skipped')]
    if not precheck_base.precheck_base_code_dir_names(base, 'src', 'hooks', 'scripts', 'bin'):
        return [precheck_base.precheck_base_note('surface', 'no code directory to walk — skipped')]

    return [{'check': 'surface', 'level': one['level'],
             'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
             'what': one['what']}
            for one in code_surface_findings(base, base=precheck_base.precheck_base_base_ref(base))
            if precheck_base.precheck_base_going(base, one['file'], going)]

