"""`dsh_plugin_hooks_test`: у факультативных групп выключатель — в sh, а не в json.

Тот же договор, что держит `clacoto`: `hooks/hooks.json` перечисляет все записи всегда,
а молчание группы значит, что `scripts/hook.sh` без переменной не поднял даже
интерпретатор. Значит, записать надо дважды: имя переменной каждой группы и маску её
файла стоят в запускателе, файл по пути из json жив.
"""
import fnmatch
import json
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def test_optional_hooks_are_gated_in_the_launcher():
    """Каждый хук json жив, его имя накрыто маской `case`, а за маской — свой выключатель."""
    launcher = (PLUGIN / 'scripts' / 'hook.sh').read_text(encoding='utf-8')
    gates = re.findall(r'\*/([^|\s)]+)', launcher)   # маски case: `*/<имя>*|*/...`
    assert gates
    assert '${CLACOTO_PLUGIN_DSH:-}' in launcher
    assert '${CLACOTO_PLUGIN_DESIGN_REVIEW:-}' in launcher

    data = json.loads((PLUGIN / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    commands = [entry['command'] for groups in data['hooks'].values()
                for group in groups for entry in group['hooks']]
    assert len(commands) == 8                       # все записи плагина: два gate'а ждут на PreToolUse
    for command in commands:
        relative = command.split('hook.sh" ', 1)[1]
        assert command.startswith('sh "${CLAUDE_PLUGIN_ROOT}/scripts/hook.sh" ')
        target = PLUGIN / relative
        assert target.is_file(), relative
        assert any(fnmatch.fnmatch(target.name, mask) for mask in gates), target.name
