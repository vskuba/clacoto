"""Tests of the hook widgets contract reader, the bounded local record and the comparison marks."""
import importlib
import json
from types import SimpleNamespace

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
    spec = 'clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox:claude_hook_gate_test_sandbox_format'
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


def test_reader_lists_a_plugin_declaration_with_samples_and_no_render_claim(tmp_path, monkeypatch):
    """A plugin declaration is read with its samples; an unrecorded hook is `never` shown."""
    root = tmp_path / 'plugin'
    hooks_dir = root / 'hooks' / 'demo'
    hooks_dir.mkdir(parents=True)
    (hooks_dir / 'demo_plain.json').write_text('{}', encoding='utf-8')
    (hooks_dir / 'demo_plain.ans').write_text('plain', encoding='utf-8')
    (hooks_dir / 'hook_widgets.json').write_text(json.dumps({
        'hooks': [{
            'id': 'demo',
            'module': 'demo.module',
            'title': 'Demo',
            'what': 'A demo hook.',
            'events': ['PreToolUse'],
            'samples': [{
                'id': 'plain',
                'input': 'demo_plain.json',
                'golden': 'demo_plain.ans',
                'label': 'plain',
                'note': 'The plain look.',
            }],
        }],
        'agent_only': [{'hook': 'demo_agent', 'events': ['PostToolUse'], 'what': 'Agent only.'}],
        'silent': [{'hook': 'demo_quiet', 'events': ['PostToolUse'], 'what': 'Quiet.'}],
    }), encoding='utf-8')
    monkeypatch.setattr(widgets, '_clacoto_hook_widgets_plugins', lambda: [('demo', root)])
    catalog = widgets.clacoto_hook_widgets_catalog()
    hooks = {hook['id']: hook for hook in catalog['plugins'][0]['hooks']}
    assert hooks['demo']['approved'] is True
    assert hooks['demo']['samples']
    assert hooks['demo']['last']['status'] == 'never'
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


def test_stage_records_both_versions_and_compare_explains_plugin_skew(tmp_path, monkeypatch):
    """The record keeps the plugin and layer versions; an old printed plugin is a plain-word skew."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    module = 'clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox'
    spec = module + ':claude_hook_gate_test_sandbox_format'
    value = {'block': True, 'why': 'a pytest run outside the sandbox'}
    golden = str(getattr(importlib.import_module(module), 'claude_hook_gate_test_sandbox_format')(value))
    widgets.clacoto_hook_widgets_stage(module, value, 'plain')
    widgets.clacoto_hook_widgets_record(module, [{'field': 'permissionDecisionReason', 'text': golden}],
                                        event='PreToolUse', check='demo')
    entry = widgets.clacoto_hook_widgets_records(module)[-1]
    versions = widgets.clacoto_hook_widgets_versions('clacoto', spec)
    assert entry['plugin_version'] and entry['layer_version']
    assert entry['plugin_version'] == versions['current']
    assert entry['layer_version'] == versions['layer']
    stale = {**entry, 'plugin_version': '0.0.1'}
    answer = widgets.clacoto_hook_widgets_compare(spec, 'permissionDecisionReason', stale,
                                                   [{'id': 'plain'}], 'clacoto')
    assert answer['status'] == 'differs'
    assert '0.0.1' in answer['reason'] and 'reload plugins' in answer['reason']
    assert answer['versions']['printed'] == '0.0.1'


def test_compare_names_the_old_layer_when_old_data_has_no_bars(tmp_path, monkeypatch):
    """An old project-layer record differs on data even when the current renderer paints it as-is."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    spec = 'clacoto.hook_.claude_hook.claude_hook_recipe_show:claude_hook_recipe_show_format'
    old_input = {'shown': [{'kind': 'flat', 'query': 'take a page screenshot', 'steps': [
        {'text': 'take a page screenshot', 'lexical': 'web_shot', 'verdict': 'confident',
         'choices': [{'name': 'web_shot', 'summary': 'Take a screenshot of a page.'}]}]}],
        'total': 1, 'color': True, 'width': 100}
    golden = widgets.clacoto_hook_widgets_render(spec, old_input)
    record = {'texts': [{'field': 'systemMessage', 'text': golden}], 'input': old_input,
              'layer_version': '0.1.120'}
    answer = widgets.clacoto_hook_widgets_compare(spec, 'systemMessage', record,
                                                   [{'id': 'old-data'}], 'clacoto')
    assert answer['status'] == 'differs'
    assert 'older project layer' in answer['reason']
    assert 'no weight/confidence' in answer['reason']
    assert answer['versions']['wrote'] == '0.1.120'


def test_shown_keeps_the_newest_entry_of_each_variant_newest_first(tmp_path, monkeypatch):
    """A stale entry of a variant loses to the newest, other variants stay, newest first."""
    rows = _shown_store(tmp_path, monkeypatch, {
        'clacoto_addon.hook_.gate.addon_gate_delegate.json': {
            'module': 'clacoto_addon.hook_.gate.addon_gate_delegate',
            'entries': [_entry(100.0, 'delegate', 'auto-improve', text='old'),
                        _entry(200.0, 'delegate', 'auto-improve', text='new'),
                        _entry(150.0, 'delegate', 'plain', text='other variant')]},
    }, [('clacoto-addon', 'delegate')])
    assert [(row['package'], row['name'], row['variant'], row['at']) for row in rows] == [
        ('clacoto-addon', 'delegate', 'auto-improve', 200.0),
        ('clacoto-addon', 'delegate', 'plain', 150.0)]
    assert rows[0]['texts'] == [{'field': 'systemMessage', 'text': 'new'}]
    assert rows[0]['event'] == 'Stop'


def test_shown_drops_packages_and_names_the_registry_does_not_know(tmp_path, monkeypatch):
    """A retired module name and an unregistered check drop out, the known hook stays."""
    rows = _shown_store(tmp_path, monkeypatch, {
        'old_addon.gate.addon_gate_delegate.json': {
            'module': 'old_addon.gate.addon_gate_delegate',
            'entries': [_entry(300.0, 'delegate', text='retired')]},
        'clacoto.hook_.claude_hook.gate.claude_hook_gate_loop.json': {
            'module': 'clacoto.hook_.claude_hook.gate.claude_hook_gate_loop',
            'entries': [_entry(100.0, 'loop', 'auto-improve', text='kept'),
                        _entry(200.0, 'ghost', text='not registered')]},
    }, [('clacoto', 'loop')])
    assert [(row['package'], row['name'], row['variant']) for row in rows] == [
        ('clacoto', 'loop', 'auto-improve')]


def test_shown_skips_a_broken_file_and_keeps_the_good_ones(tmp_path, monkeypatch):
    """A file that is not JSON, not an object or has no entries list is skipped silently."""
    rows = _shown_store(tmp_path, monkeypatch, {
        'broken.json': '{not json',
        'not_object.json': '[1, 2]',
        'no_entries.json': {'module': 'clacoto.hook_.claude_hook.gate.claude_hook_gate_loop',
                            'entries': 'loop'},
        'good.json': {'module': 'clacoto.hook_.claude_hook.gate.claude_hook_gate_loop',
                      'entries': [_entry(100.0, 'loop', text='kept')]},
    }, [('clacoto', 'loop')])
    assert [(row['package'], row['name'], row['at']) for row in rows] == [('clacoto', 'loop', 100.0)]


def test_shown_without_a_store_folder_is_empty(tmp_path, monkeypatch):
    """No store folder yet means no rows, not an error."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path / 'missing'))
    assert widgets.clacoto_hook_widgets_shown() == []


def _shown_store(tmp_path, monkeypatch, files, registry):
    """An invented store in tmp_path with a fixed registry; returns the shown() rows."""
    import clacoto.hook_.hook_record as hook_record
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    monkeypatch.setattr(hook_record, 'hook_record_discover',
                        lambda: {'records': [SimpleNamespace(package=p, name=n) for p, n in registry],
                                 'errors': []})
    for name, content in files.items():
        (tmp_path / name).write_text(content if isinstance(content, str) else json.dumps(content),
                                     encoding='utf-8')
    return widgets.clacoto_hook_widgets_shown()


def _entry(at, check, variant='', event='Stop', text='line'):
    """One store entry as the dispatcher writes it."""
    return {'at': at, 'event': event, 'check': check, 'variant': variant,
            'texts': [{'field': 'systemMessage', 'text': text}]}
