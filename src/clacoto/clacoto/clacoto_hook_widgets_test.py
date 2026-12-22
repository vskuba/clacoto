"""Tests of the hook widgets contract reader, the bounded local record and the comparison marks."""
import importlib

from clacoto.clacoto import clacoto_hook_widgets as widgets


def test_human_texts_never_mix_additional_context_and_dropped_allow():
    """Only systemMessage and a deny/block reason are human; additionalContext and allow are not."""
    answer = {
        'systemMessage': 'human line',
        'hookSpecificOutput': {'additionalContext': 'agent only'},
        'permissionDecision': 'allow',
        'permissionDecisionReason': 'allow reason is dropped by the merge',
    }
    assert widgets.clacoto_hook_widgets_human_texts(answer) == [
        {'field': 'systemMessage', 'text': 'human line'}]

    deny = {'permissionDecision': 'deny', 'permissionDecisionReason': 'no',
            'hookSpecificOutput': {'additionalContext': 'agent only'}}
    assert widgets.clacoto_hook_widgets_human_texts(deny) == [
        {'field': 'permissionDecisionReason', 'text': 'no'}]


def test_record_keeps_the_last_three_and_compare_marks_every_state(tmp_path, monkeypatch):
    """The local store is bounded to three entries; comparison says match, differs, never, no sample."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    spec = 'claude_hook.gate.claude_hook_gate_test_sandbox:claude_hook_gate_test_sandbox_format'
    value = {'block': True, 'why': 'a pytest run outside the sandbox'}
    rendered = str(getattr(importlib.import_module(spec.split(':')[0]),
                           spec.split(':')[1])(value))
    texts = [{'field': 'permissionDecisionReason', 'text': rendered}]
    for index in range(5):
        widgets.clacoto_hook_widgets_stage('demo.module', value, 'plain')
        widgets.clacoto_hook_widgets_record('demo.module', texts, event='PreToolUse',
                                            check='demo', variant=f'v{index}')
    entries = widgets.clacoto_hook_widgets_records('demo.module')
    assert len(entries) == 3
    assert entries[-1]['variant'] == 'v4'
    assert entries[-1]['input'] == value

    samples = [{'id': 'plain'}]
    match = widgets.clacoto_hook_widgets_compare(spec, 'permissionDecisionReason',
                                                 entries[-1], samples)
    assert match['status'] == 'match' and match['differing'] == []

    changed = {**entries[-1], 'texts': [{'field': 'permissionDecisionReason',
                                         'text': 'another line'}]}
    differs = widgets.clacoto_hook_widgets_compare(spec, 'permissionDecisionReason',
                                                   changed, samples)
    assert differs['status'] == 'differs'
    assert differs['differing']

    assert widgets.clacoto_hook_widgets_compare(spec, '', None, samples)['status'] == 'never'
    assert widgets.clacoto_hook_widgets_compare(spec, '', entries[-1], [])['status'] == 'no_sample'


def test_reader_lists_the_core_declaration_with_samples_and_no_render_claim():
    """The core declaration is read with its samples; an unrecorded hook is `never` shown."""
    catalog = widgets.clacoto_hook_widgets_catalog()
    core = next(group for group in catalog['plugins'] if group['plugin'] == 'clacoto')
    hooks = {hook['id']: hook for hook in core['hooks']}
    assert hooks['find_first']['approved'] is True
    assert hooks['find_first']['samples']
    assert hooks['find_first']['last']['status'] == 'never'
    assert catalog['agent_only']
    assert catalog['silent']


def test_discovered_tables_classify_gate_human_and_additional_context_agent_only(tmp_path):
    """A plugin without a declaration is read as data: a gate is human, additionalContext is agent-only."""
    root = tmp_path / 'plugin'
    (root / 'hooks' / 'demo').mkdir(parents=True)
    (root / 'hooks' / 'demo' / 'demo_hook.py').write_text(
        "DEMO_HOOK_CHECKS = {\n"
        "    'demo_gate': {'file': 'hooks/demo/demo_gate.py', 'module': 'demo.gate',\n"
        "                  'func': 'demo_gate', 'tools': (), 'kind': 'gate'},\n"
        "    'demo_note': {'file': 'hooks/demo/demo_note.py', 'module': 'demo.note',\n"
        "                  'func': 'demo_note', 'tools': (), 'kind': 'show'},\n"
        "}\n"
        "DEMO_HOOK_EVENTS = {('Stop', ''): ('demo_gate', 'demo_note')}\n",
        encoding='utf-8')
    (root / 'hooks' / 'demo' / 'demo_gate.py').write_text(
        "def demo_gate(event):\n    return {'decision': 'block', 'reason': 'held'}\n",
        encoding='utf-8')
    (root / 'hooks' / 'demo' / 'demo_note.py').write_text(
        "def demo_note(event):\n    return {'hookSpecificOutput': {'additionalContext': 'note'}}\n",
        encoding='utf-8')
    group = widgets._clacoto_hook_widgets_discovered(root, 'demo')
    assert [hook['id'] for hook in group['hooks']] == ['demo_gate']
    assert group['hooks'][0]['samples'] == []
    assert [one['hook'] for one in group['agent_only']] == ['demo_note']
