"""Tests of the bounded local hook record, its version stamps and the shown rows."""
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


def test_record_keeps_the_last_three_and_stage_captures_input(tmp_path, monkeypatch):
    """The local store is bounded to three entries; a staged input rides the newest entry."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    value = {'block': True, 'why': 'a pytest run outside the sandbox'}
    texts = [{'field': 'permissionDecisionReason', 'text': 'held'}]
    for index in range(5):
        widgets.clacoto_hook_widgets_stage('demo.module', value, 'plain')
        widgets.clacoto_hook_widgets_record('demo.module', texts, event='PreToolUse',
                                            check='demo', variant=f'v{index}')
    entries = widgets._clacoto_hook_widgets_read(
        widgets._clacoto_hook_widgets_path('demo.module'))
    assert len(entries) == 3
    assert entries[-1]['variant'] == 'v4'
    assert entries[-1]['input'] == value


def test_stage_records_both_versions(tmp_path, monkeypatch):
    """The record keeps the plugin and layer versions stamped at staging time."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    module = 'clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox'
    importlib.import_module(module)
    widgets.clacoto_hook_widgets_stage(module, {'block': True}, 'plain')
    widgets.clacoto_hook_widgets_record(module, [{'field': 'permissionDecisionReason', 'text': 'held'}],
                                        event='PreToolUse', check='demo')
    entry = widgets._clacoto_hook_widgets_read(
        widgets._clacoto_hook_widgets_path(module))[-1]
    assert entry['plugin_version']
    assert entry['layer_version']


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
