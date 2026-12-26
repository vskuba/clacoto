"""The `channels` precheck rule: one check, one answer.

Search: channels precheck rule, hard-coded literal of another owner.
Documentation: deploy_precheck
"""
from clacoto.clacoto.code_.code_channel import code_channel_findings
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_channels(base: Path, going) -> list[dict]:
    """The rule-9 channel guard: literals of another owner's paths, ports and env names.

    Search: channels precheck rule, deploy precheck channels check.

    ⚠ As in `layers` and `eco`, the rows are the departing files' in a normal run; `--whole`
    is the debt survey. A hard-coded path/port of another layer, or an env read no registry
    declares, is `stop` when its line is new or changed, `look` when existing (`docs/rule/ecosystem.md`
    §1.1 rule 9, §3.6). The declarations the guard judges come from `config_channel`: the base
    ledger, this repo's declaration file, installed distributions, and the machine's plugin
    registry — no extension name is known to the check itself.
    """
    if not precheck_base.precheck_base_code_dir_names(base, 'src', 'hooks', 'scripts', 'bin'):
        return [precheck_base.precheck_base_note('channels', 'no code directory to walk — skipped')]

    return [{'check': 'channels', 'level': one['level'],
             'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
             'what': f"{one['kind']} `{one['name']}`: {one['what']}"}
            for one in code_channel_findings(base, base=precheck_base.precheck_base_base_ref(base))
            if precheck_base.precheck_base_going(base, one['file'], going)]

