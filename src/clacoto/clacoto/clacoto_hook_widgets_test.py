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
    module = 'clacoto.hook_.claude_hook.claude_hook_test_sandbox'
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
        'clacoto.hook_.claude_hook.claude_hook_loop.json': {
            'module': 'clacoto.hook_.claude_hook.claude_hook_loop',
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
        'no_entries.json': {'module': 'clacoto.hook_.claude_hook.claude_hook_loop',
                            'entries': 'loop'},
        'good.json': {'module': 'clacoto.hook_.claude_hook.claude_hook_loop',
                      'entries': [_entry(100.0, 'loop', text='kept')]},
    }, [('clacoto', 'loop')])
    assert [(row['package'], row['name'], row['at']) for row in rows] == [('clacoto', 'loop', 100.0)]


def test_shown_without_a_store_folder_is_empty(tmp_path, monkeypatch):
    """No store folder yet means no rows, not an error."""
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path / 'missing'))
    assert widgets.clacoto_hook_widgets_shown() == []


def test_looks_maps_the_longest_name_and_skips_silent_failure_and_empty(tmp_path, monkeypatch):
    """`waiter_block` is `waiter`, not `wait`; silent, failure and empty looks drop out."""
    _looks_package(tmp_path, monkeypatch, {'wait': ['block', 'silent', 'failure'],
                                           'waiter': ['block']},
                   {'wait_silent.ans': '', 'wait_failure.ans': 'FAIL', 'wait_block.ans': 'WAIT BLOCK',
                    'waiter_block.ans': 'WAITER BLOCK', 'waiter_empty.ans': '   ',
                    'unknown_hook_state.ans': 'NO HOOK'})
    rows = _hook_looks()
    assert [(row['package'], row['name'], row['state'], row['text']) for row in rows] == [
        ('fakepkg', 'wait', 'block', 'WAIT BLOCK'),
        ('fakepkg', 'waiter', 'block', 'WAITER BLOCK')]


def test_looks_orders_by_registry_then_state_name(tmp_path, monkeypatch):
    """Registry order first, states by name inside one hook."""
    _looks_package(tmp_path, monkeypatch, {'zeta': ['b-state', 'a-state'],
                                           'alpha': ['z-state']},
                   {'zeta_b-state.ans': 'Z B', 'zeta_a-state.ans': 'Z A',
                    'alpha_z-state.ans': 'A Z'})
    rows = _hook_looks()
    assert [(row['name'], row['state']) for row in rows] == [
        ('zeta', 'a-state'), ('zeta', 'b-state'), ('alpha', 'z-state')]


def test_on_flag_marks_the_off_hook_in_shown_and_looks(tmp_path, monkeypatch):
    """`on` is False only for the `hooks.widgets_off` names, in both row kinds."""
    import clacoto_tools.config_.config_setting as _cfg
    monkeypatch.setattr(_cfg, 'config_setting_get', lambda key, default=None: ['fakepkg/wait'])
    _looks_package(tmp_path, monkeypatch, {'wait': ['block'], 'waiter': ['block']},
                   {'wait_block.ans': 'WAIT BLOCK', 'waiter_block.ans': 'WAITER BLOCK'})
    assert [(row['name'], row['on']) for row in _hook_looks()] == [
        ('wait', False), ('waiter', True)]
    rows = _shown_store(tmp_path, monkeypatch, {
        'clacoto.hook_.claude_hook.claude_hook_loop.json': {
            'module': 'clacoto.hook_.claude_hook.claude_hook_loop',
            'entries': [_entry(100.0, 'loop', 'auto-improve', text='kept')]},
    }, [('clacoto', 'loop')])
    # The shown store patches the registry, not the setting: `loop` is not in the off list.
    assert [(row['name'], row['on']) for row in rows] == [('loop', True)]


def test_looks_rows_carry_off_text_for_hidden_short_and_unchanged(tmp_path, monkeypatch):
    """Off hides a message, shortens a supported block reason, and leaves an unsupported one."""
    _looks_package(tmp_path, monkeypatch,
                   {'hidden': ['shown'], 'blocker': ['block'], 'prompter': ['block']},
                   {'hidden_shown.ans': 'HIDDEN  [BADGE]  "subject"\nwhy',
                    'blocker_block.ans': 'BLOCK  [BADGE]  "subject"\nwhy\n→ command',
                    'prompter_block.ans': 'PROMPT  [BADGE]  "subject"\nwhy\n→ command'},
                   records={'hidden': {'events': ('PostToolUse',), 'kind': 'show'},
                            'blocker': {'events': ('Stop',), 'kind': 'gate'},
                            'prompter': {'events': ('UserPromptSubmit',), 'kind': 'gate'}})
    rows = {row['name']: row for row in _hook_looks()}
    assert rows['hidden']['off_text'] == ''
    assert rows['blocker']['off_text'] == 'BLOCK  [BADGE]  "subject"'
    assert rows['prompter']['off_text'] == 'PROMPT  [BADGE]  "subject"\nwhy\n→ command'


def test_looks_off_text_for_a_plain_reason_uses_the_first_sentence(tmp_path, monkeypatch):
    """A plain block reason has no look header: off_text is its first sentence."""
    _looks_package(tmp_path, monkeypatch, {'blocker': ['block']},
                   {'blocker_block.ans': 'First sentence. Second sentence.'},
                   records={'blocker': {'events': ('Stop',), 'kind': 'record'}})
    row = _hook_looks()[0]
    assert row['off_text'] == 'First sentence.'


def test_looks_off_text_hides_a_stop_show_message(tmp_path, monkeypatch):
    """A Stop show is a person message, not a block reason: off hides it."""
    _looks_package(tmp_path, monkeypatch, {'stop_show': ['shown']},
                   {'stop_show_shown.ans': 'SHOW  [BADGE]  "subject"\nwhy'},
                   records={'stop_show': {'events': ('Stop',), 'kind': 'show'}})
    row = _hook_looks()[0]
    assert row['off_text'] == ''


def test_looks_without_a_package_root_is_empty(tmp_path, monkeypatch):
    """A run module that cannot be found gives no rows, no exception."""
    import clacoto.hook_.hook_record as hook_record
    monkeypatch.setattr(hook_record, 'hook_record_discover',
                        lambda: {'records': [SimpleNamespace(
                            package='ghostpkg', name='ghost',
                            run='ghostpkg.hook_.check:check')], 'errors': []})
    assert widgets.clacoto_hook_widgets_looks() == []


def test_looks_on_this_machine_returns_core_samples_with_no_silent_or_failure():
    """The real registry: only speaking looks, every row a registered hook."""
    rows = _hook_looks()
    assert rows, 'the core samples must be found'
    assert all(row['package'] == 'clacoto' for row in rows)
    assert all(row['state'] not in ('silent', 'failure') and row['text'].strip() for row in rows)
    assert any(row['name'] == 'retro_out' and row['state'] == 'appended' for row in rows)
    assert any(row['name'] == 'outcome' and row['state'] == 'draft' for row in rows)
    assert all('off_text' in row for row in rows)
    retro = next(row for row in rows if row['name'] == 'retro_out' and row['state'] == 'appended')
    assert retro['off_text'] == ''
    loop = next(row for row in rows if row['name'] == 'loop')
    assert loop['off_text'] == loop['text'].split('\n', 1)[0]
    stats = next(row for row in rows if row['name'] == 'tool_stats')
    assert stats['off_text'] == stats['text']


def test_looks_common_sample_for_a_hook_without_looks(tmp_path, monkeypatch):
    """A hook without approved looks gets one common sample, state `common`, from its record."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    _looks_package(tmp_path, monkeypatch, {'bare_gate': []}, {},
                   records={'bare_gate': {'events': ('PreToolUse',), 'kind': 'gate',
                                          'does': 'holds the call', 'widget_on': True}})
    rows = _hook_looks()
    assert len(rows) == 1 and rows[0]['state'] == 'common' and rows[0]['on'] is True
    plain = _widget_terminal_plain(rows[0]['text'])
    assert '[DENY]' in plain.split('\n')[0] and '"holds the call"' in plain
    assert plain.split('\n')[1] == 'example: the call was stopped'


def test_looks_end_with_one_neutral_sample_per_role(tmp_path, monkeypatch):
    """Three rows without a package close the list, one badge each, and they are no hook."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    _looks_package(tmp_path, monkeypatch, {'bare_gate': []}, {})
    neutral = widgets.clacoto_hook_widgets_looks()[-3:]
    assert [(row['package'], row['name'], row['state']) for row in neutral] \
        == [('', 'example', 'common')] * 3
    plain = [_widget_terminal_plain(row['text']).split('\n') for row in neutral]
    assert [badge in lines[0] for badge, lines in
            zip(('[STOPPED]', '[TOLD AGENT]', '[NO ANSWER]'), plain)] == [True] * 3
    assert all(lines[0].startswith('EXAMPLE HOOK') and lines[1] == 'what happened, one line'
               for lines in plain)


def test_looks_old_add_on_without_the_new_fields(tmp_path, monkeypatch):
    """An older add-on whose record has no `does`/`widget_on` still gets a common sample."""
    import clacoto.hook_.hook_record as hook_record
    package_root = tmp_path / 'oldpkg'
    module_dir = package_root / 'hook_'
    module_dir.mkdir(parents=True)
    (package_root / '__init__.py').write_text('', encoding='utf-8')
    (module_dir / '__init__.py').write_text('', encoding='utf-8')
    (module_dir / 'check.py').write_text('def check(data):\n    return {}\n', encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(hook_record, 'hook_record_discover',
                        lambda: {'records': [SimpleNamespace(
                            package='oldpkg', name='old_hook', kind='record',
                            events=('PostToolUse',),
                            run='oldpkg.hook_.check:check')], 'errors': []})
    rows = _hook_looks()
    assert len(rows) == 1 and rows[0]['state'] == 'common'
    assert rows[0]['on'] is False  # no declaration: the default is off


def test_looks_every_registered_hook_has_a_look():
    """Every hook of the running registry appears in the looks, common sample or own."""
    from clacoto.hook_.hook import HOOKS
    rows = _hook_looks()
    present = {row['name'] for row in rows if row['package'] == 'clacoto'}
    assert {record.name for record in HOOKS} <= present


def _hook_looks():
    """The looks of real hooks: the list without its closing neutral samples."""
    rows = widgets.clacoto_hook_widgets_looks()
    assert [row['package'] for row in rows[-3:]] == [''] * 3
    return rows[:-3]


def _looks_package(tmp_path, monkeypatch, registry, files, records=None):
    """An invented add-on package in tmp_path: registry records plus a widgets folder."""
    import clacoto.hook_.hook_record as hook_record
    package_root = tmp_path / 'fakepkg'
    module_dir = package_root / 'hook_' / 'claude_fake'
    widgets_dir = module_dir / 'widgets'
    widgets_dir.mkdir(parents=True)
    for parent in (package_root, package_root / 'hook_', module_dir):
        (parent / '__init__.py').write_text('', encoding='utf-8')
    (module_dir / 'check.py').write_text('def check(data):\n    return {}\n', encoding='utf-8')
    for name, text in files.items():
        (widgets_dir / name).write_text(text, encoding='utf-8')
    records = records or {}

    def one(name):
        meta = records.get(name) or {'events': ('Stop',), 'kind': 'gate'}
        return SimpleNamespace(package='fakepkg', name=name,
                               run='fakepkg.hook_.claude_fake.check:check',
                               events=meta.get('events', ('Stop',)),
                               kind=meta.get('kind', 'gate'),
                               does=meta.get('does', ''),
                               widget_on=meta.get('widget_on', True))

    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(hook_record, 'hook_record_discover',
                        lambda: {'records': [one(name) for name in registry], 'errors': []})


def _shown_store(tmp_path, monkeypatch, files, registry):
    """An invented store in tmp_path with a fixed registry; returns the shown() rows."""
    import clacoto.hook_.hook_record as hook_record
    monkeypatch.setenv(widgets.CLACOTO_HOOK_WIDGETS_DIR_ENV, str(tmp_path))
    monkeypatch.setattr(hook_record, 'hook_record_discover',
                        lambda: {'records': [SimpleNamespace(package=p, name=n, widget_on=True)
                                             for p, n in registry], 'errors': []})
    for name, content in files.items():
        (tmp_path / name).write_text(content if isinstance(content, str) else json.dumps(content),
                                     encoding='utf-8')
    return widgets.clacoto_hook_widgets_shown()


def _entry(at, check, variant='', event='Stop', text='line'):
    """One store entry as the dispatcher writes it."""
    return {'at': at, 'event': event, 'check': check, 'variant': variant,
            'texts': [{'field': 'systemMessage', 'text': text}]}
