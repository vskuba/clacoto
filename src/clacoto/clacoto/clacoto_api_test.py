"""Checks for `clacoto_api`: the level is a live integer, the frozen names resolve, the check speaks.

Search: clacoto_api tests, api level check, frozen names live, session start mismatch line.
"""
import importlib

from clacoto.clacoto import clacoto_api as ca


def test_level_is_a_positive_integer():
    """The API level is one integer, at least 1 — the compatibility contract's anchor."""
    assert isinstance(ca.CLACOTO_API_LEVEL, int)
    assert ca.CLACOTO_API_LEVEL >= 1


def test_every_frozen_name_resolves_at_its_address():
    """A frozen name an extension may import must exist — freezing a dead name is a lie."""
    for one in ca.CLACOTO_API_NAMES:
        module, attr = one.split(':')
        mod = importlib.import_module(module)
        assert hasattr(mod, attr), f'frozen name is gone: {one}'


def test_frozen_names_are_unique_and_well_formed():
    """One address per name; every entry is `module:name`, no duplicates."""
    assert len(set(ca.CLACOTO_API_NAMES)) == len(ca.CLACOTO_API_NAMES)
    for one in ca.CLACOTO_API_NAMES:
        assert one.count(':') == 1 and all(one.split(':')), one


def test_check_is_empty_when_the_extension_fits():
    """A level at or below the installed one needs no line."""
    assert ca.clacoto_api_check(ca.CLACOTO_API_LEVEL, 'ext') == ''
    assert ca.clacoto_api_check(ca.CLACOTO_API_LEVEL - 1, 'ext') == ''
    assert ca.clacoto_api_check(0, 'ext') == ''


def test_check_none_is_no_requirement():
    """None means the extension declares nothing — compatible, no line."""
    assert ca.clacoto_api_check(None, 'ext') == ''


def test_check_names_the_mismatch_and_the_update():
    """A too-new level is one clear line: who, what is needed, what is installed, what to update."""
    line = ca.clacoto_api_check(ca.CLACOTO_API_LEVEL + 1, 'my-extension')
    assert 'my-extension' in line
    assert str(ca.CLACOTO_API_LEVEL + 1) in line and str(ca.CLACOTO_API_LEVEL) in line
    assert 'update the base' in line
    assert '\n' not in line                          # one line, never a traceback


def test_check_unreadable_declaration_is_reported_not_raised():
    """A junk min_api_level is itself one line — never silence, never a crash."""
    line = ca.clacoto_api_check('not-a-number', 'ext')
    assert 'ext' in line and 'min_api_level' in line
    assert ca.clacoto_api_check(object(), 'ext')     # any junk degrades to a line, not an exception


def test_the_dashboard_seams_are_frozen_names():
    """The reports folder and the About readers stay on the frozen face the dashboard imports."""
    for one in ('clacoto.clacoto.clacoto_report:clacoto_report_reports_dir',
                'clacoto.docs_.docs_about:docs_about_html',
                'clacoto.docs_.docs_about:docs_about_packaged'):
        assert one in ca.CLACOTO_API_NAMES, one


def test_the_retro_signal_reader_is_a_frozen_name():
    """The Subagents plugin reads core retro signals only through this frozen address."""
    assert 'clacoto.tool_.tool_retro_signal:tool_retro_signal_records' in ca.CLACOTO_API_NAMES


def test_the_journal_register_is_a_frozen_name():
    """An extension registers its journal kinds only through this frozen address."""
    assert 'clacoto.clacoto.clacoto_journal:clacoto_journal_register' in ca.CLACOTO_API_NAMES


def test_the_registry_records_reader_is_a_frozen_name():
    """The session plugin reads installed plugin copies only through this frozen address."""
    assert 'clacoto.clacoto.clacoto_extensions:clacoto_plugin_registry_records' in ca.CLACOTO_API_NAMES


def test_cli_prints_the_level_and_names(capsys):
    """The CLI prints the level and every frozen name."""
    assert ca._main([]) == 0
    out = capsys.readouterr().out
    assert f'CLACOTO_API_LEVEL = {ca.CLACOTO_API_LEVEL}' in out
    for one in ca.CLACOTO_API_NAMES:
        assert one in out


def test_hook_events_api_gives_events_badges_hooks_and_own():
    """clacoto_hook_events: 35 events, outcome badges, registered hooks, own badges."""
    from clacoto.hook_.hook_event import clacoto_hook_events
    data = clacoto_hook_events()
    assert len(data['events']) == 35
    pre_tool = next(row for row in data['events'] if row['name'] == 'PreToolUse')
    assert [one['id'] for one in pre_tool['outcomes']] == [
        'permissionDecision: deny', 'permissionDecision: ask',
        'permissionDecision: allow', 'permissionDecision: defer',
        'updatedInput', 'additionalContext', 'no answer']
    assert pre_tool['outcomes'][0]['badge'] == {'word': 'STOPPED', 'colour': 'pink'}
    assert pre_tool['outcomes'][0]['own'] is False
    assert {'package': 'clacoto', 'name': 'find_first'} in pre_tool['hooks']
    own = {(row['name'], row['id']) for row in data['own']}
    assert ('recipe_show', 'confident') in own and ('loop', 'create') in own
    hooks = {(row['package'], row['name']): row for row in data['hooks']}
    assert hooks[('clacoto', 'find_first')]['events']['PreToolUse'] \
        == ['permissionDecision: deny', 'no answer']
    assert hooks[('clacoto', 'recipe_show')]['events']['PostToolUse'] \
        == ['confident', 'weak', 'none']
    assert hooks[('clacoto', 'tool_stats')]['events']['UserPromptSubmit'] \
        == ['decision: block', 'no answer']
    for row in data['events']:
        for outcome in row['outcomes']:
            assert outcome['badge']['word'] and outcome['badge']['colour']


def test_every_frozen_name_has_its_level():
    """The lint table knows the level of every frozen name: without it an add-on may ask too old a core."""
    from clacoto.release_rule_.release_rule_api import _LINT_API_LEVELS
    known = {name for names in _LINT_API_LEVELS.values() for name in names}
    assert sorted(set(ca.CLACOTO_API_NAMES) - known) == []
    assert max(_LINT_API_LEVELS) == ca.CLACOTO_API_LEVEL


def test_hook_events_give_badges_per_hook_and_default_samples():
    """hooks rows carry badges in event/outcome order; samples cover default-widget hooks."""
    from clacoto.hook_.hook_event import clacoto_hook_events
    data = clacoto_hook_events()
    by_name = {row['name']: row for row in data['hooks']}
    deploy = by_name['deploy']['badges']
    assert [row['outcome'] for row in deploy] == [
        'permissionDecision: deny', 'permissionDecision: allow', 'no answer']
    assert deploy[0] == {'event': 'PreToolUse', 'outcome': 'permissionDecision: deny',
                          'word': 'STOPPED', 'colour': 'pink', 'on': True, 'own_badge': False}
    own = by_name['recipe_show']['badges']
    assert [(row['outcome'], row['own_badge']) for row in own] == [
        ('confident', True), ('weak', True), ('none', True)]
    assert all(row['on'] for row in data['hooks'][0]['badges'])
    samples = data['samples']
    assert samples, 'default-widget hooks give samples'
    for sample in samples:
        assert set(sample) == {'outcome', 'word', 'colour', 'events', 'hooks', 'text'}
        assert sample['text'] and '[' + sample['word'] + ']' in sample['text']
    assert any(sample['outcome'] == 'no answer' and sample['word'] == 'SAVED'
               for sample in samples)
