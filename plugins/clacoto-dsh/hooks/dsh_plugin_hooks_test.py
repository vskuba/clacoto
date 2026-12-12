"""`dsh_plugin_hooks_test`: exec-форма хуков и выключатели — в sh, а не в json.

Тот же договор, что держит `clacoto`: `hooks/hooks.json` перечисляет все записи всегда
в exec-форме (`command` — путь запускателя, путь хука — в `args`), а молчание группы
значит, что `scripts/hook.sh` без выключателя не поднял даже интерпретатор. Включённость
плагина — и есть выключатель его хуков; по-прежнему факультативна только застава дизайна:
её включают userConfig `design_review` (или устаревший env). Значит, записать надо
дважды: имя переменной заставы и маску её файла стоят в запускателе, файл по пути из
json жив и накрыт маской.
"""
import fnmatch
import json
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def test_hooks_are_exec_form_with_launcher_command():
    """Каждая запись — exec-форма: `command` запускатель, путь хука — в `args`."""
    data = json.loads((PLUGIN / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    entries = [entry for groups in data['hooks'].values() for group in groups
               for entry in group['hooks']]
    assert len(entries) == 8                       # все записи плагина: два gate'а ждут на PreToolUse
    for entry in entries:
        assert entry['command'] == '${CLAUDE_PLUGIN_ROOT}/scripts/hook.sh'
        assert entry.get('args'), entry            # путь хука — аргументом, а не в command


def test_optional_hooks_are_gated_in_the_launcher():
    """Маска case запускателя жива, а за ней застава дизайна со своим выключателем."""
    launcher = (PLUGIN / 'scripts' / 'hook.sh').read_text(encoding='utf-8')
    gates = re.findall(r'\*/([^|\s)]+)', launcher)   # маски case: `*/<имя>*|*/...`
    assert gates
    assert '${CLAUDE_PLUGIN_OPTION_DESIGN_REVIEW:-' in launcher   # ответ userConfig
    assert '${CLACOTO_PLUGIN_DESIGN_REVIEW:-' in launcher         # устаревший env всё ещё читается

    data = json.loads((PLUGIN / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    names = []
    for groups in data['hooks'].values():
        for group in groups:
            for entry in group['hooks']:
                target = PLUGIN / entry['args'][0]
                assert target.is_file(), entry['args'][0]
                names.append(target.name)
    # Факультативна только застава дизайна — она и накрыта маской case; остальные хуки
    # включены вместе с плагином и маски не требуют.
    assert 'claude_gate_design_review_live.py' in names
    assert any(fnmatch.fnmatch('claude_gate_design_review_live.py', mask) for mask in gates)