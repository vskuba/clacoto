"""Tests for the hook record: validation, spelling and discovery.

Search: hook record validation test, hook record discovery test, clacoto.hooks entry point.
"""
import importlib.metadata
from types import SimpleNamespace

import pytest

from clacoto.hook_.hook_record import HookRecord, hook_record_discover


def test_record_holds_defaults_for_the_optional_fields():
    """A minimal declaration gets the defaults: no tools, every host, 100 ms, 10 s."""
    record = _record()
    assert record.tools == () and record.hosts == ()
    assert record.budget_ms == 100 and record.timeout == 10.0
    assert record.cancel_once is False
    assert record.valve == '' and record.asks == '' and record.follow == ''
    assert record.does == '' and record.widget_on is False
    assert record.package == ''


def test_record_declares_outcomes_of_its_events():
    """outcomes= holds catalogue ids of its events; a wrong id names the allowed ones."""
    record = _record(outcomes=('permissionDecision: deny', 'no answer'))
    assert record.outcomes == ('permissionDecision: deny', 'no answer')
    assert _record().outcomes == ()
    with pytest.raises(ValueError, match='permissionDecision: deny'):
        _record(outcomes=('decision: block',))
    with pytest.raises(ValueError, match='repeated'):
        _record(outcomes=('no answer', 'no answer'))
    with pytest.raises(ValueError, match='outcomes'):
        _record(outcomes='no answer')


def test_record_declares_own_badges_as_triples():
    """badges= holds (id, word, colour) triples; a bad word or colour is refused."""
    record = _record(badges=(('confident', 'FOUND', 'green'),))
    assert record.badges == (('confident', 'FOUND', 'green'),)
    assert _record().badges == ()
    with pytest.raises(ValueError, match='badge'):
        _record(badges=(('confident', 'found', 'green'),))
    with pytest.raises(ValueError, match='badge'):
        _record(badges=(('confident', 'FOUND', 'red'),))
    with pytest.raises(ValueError, match='badge'):
        _record(badges=(('confident', 'FOUND'),))


def test_recipe_show_and_loop_declare_their_own_badges():
    """The two hooks with badges of their own declare them in the registry."""
    from clacoto.hook_.hook import HOOKS
    by_name = {}
    for record in HOOKS:
        by_name.setdefault(record.name, []).append(record)
    assert by_name['recipe_show'][0].badges == (
        ('confident', 'FOUND', 'green'), ('weak', 'NOT SURE', 'yellow'),
        ('none', 'NOT FOUND', 'pink'))
    assert by_name['loop'][0].badges == (
        ('create', 'CREATE', 'yellow'), ('improve', 'IMPROVE', 'yellow'),
        ('question', 'QUESTION', 'yellow'))
    assert all(record.badges == () for record in HOOKS
               if record.name not in ('recipe_show', 'loop'))


def test_record_refuses_bad_name_kind_and_run():
    """A bad name, an unknown kind or a run that is not '<module>:<function>' is refused."""
    with pytest.raises(ValueError, match='hook .*name'):
        _record(name='bad name')
    with pytest.raises(ValueError, match='hook .*kind'):
        _record(kind='speak')
    for run in ('demo_hooks', 'demo_hooks:', ':demo_hook', 'demo_hooks:demo:extra',
                'demo_hooks:demo-hook', 'demo..hooks:demo_hook', 'demo_hooks:9lives'):
        with pytest.raises(ValueError, match='hook .*run'):
            _record(run=run)


def test_record_refuses_bad_events_tools_hosts_and_limits():
    """Empty, unknown or repeated events, bad tools/hosts, bad limits are refused."""
    with pytest.raises(ValueError, match='hook .*events'):
        _record(events=())
    with pytest.raises(ValueError, match='hook .*events'):
        _record(events=('PreToolUse', 'PreToolUse'))
    with pytest.raises(ValueError, match='hook .*events'):
        _record(events=('PreToolUse', 'NoSuchEvent'))
    with pytest.raises(ValueError, match='hook .*events'):
        _record(events='PreToolUse')
    with pytest.raises(ValueError, match='hook .*tools'):
        _record(tools=('Bash', 'Bash'))
    with pytest.raises(ValueError, match='hook .*tools'):
        _record(tools=(' ',))
    with pytest.raises(ValueError, match='hook .*hosts'):
        _record(hosts='claude')
    with pytest.raises(ValueError, match='hook .*budget_ms'):
        _record(budget_ms=0)
    with pytest.raises(ValueError, match='hook .*budget_ms'):
        _record(budget_ms=True)
    with pytest.raises(ValueError, match='hook .*timeout'):
        _record(timeout=0)
    with pytest.raises(ValueError, match='hook .*cancel_once'):
        _record(cancel_once='yes')
    with pytest.raises(ValueError, match='hook .*valve'):
        _record(valve=1)
    with pytest.raises(ValueError, match='hook .*package'):
        _record(package='bad package')


def test_record_validates_does_and_widget_on():
    """`does` is one line of at most 80 characters; `widget_on` is a boolean, off by default."""
    record = _record(does='search for a ready tool before writing code', widget_on=True)
    assert record.does and record.widget_on is True
    with pytest.raises(ValueError, match='hook .*does'):
        _record(does='two\nlines')
    with pytest.raises(ValueError, match='hook .*does'):
        _record(does='x' * 81)
    with pytest.raises(ValueError, match='hook .*does'):
        _record(does=42)
    with pytest.raises(ValueError, match='hook .*widget_on'):
        _record(widget_on='yes')


def test_widget_on_table_off_then_on_then_declaration(monkeypatch):
    """The one rule: `hooks.widgets_off` wins, then `hooks.widgets_on`, then `widget_on`."""
    import clacoto_tools.config_.config_setting as _cfg
    from clacoto.clacoto import clacoto_hook_widgets as widgets
    table = {'hooks.widgets_off': [], 'hooks.widgets_on': []}
    monkeypatch.setattr(_cfg, 'config_setting_get', lambda key, default=None: table[key])
    assert widgets.clacoto_hook_widget_on('clacoto', 'find_first', True) is True
    assert widgets.clacoto_hook_widget_on('clacoto', 'find_first', False) is False
    table['hooks.widgets_on'] = ['clacoto/find_first']
    assert widgets.clacoto_hook_widget_on('clacoto', 'find_first', False) is True
    table['hooks.widgets_off'] = ['clacoto/find_first']
    assert widgets.clacoto_hook_widget_on('clacoto', 'find_first', True) is False
    table['hooks.widgets_off'] = []
    assert widgets.clacoto_hook_widget_on('clacoto', 'other', True) is True


def test_record_normalises_lists_to_tuples():
    """Lists are accepted as declarations and stored as tuples."""
    record = _record(events=['Stop'], tools=['Bash'], hosts=['claude'])
    assert record.events == ('Stop',) and record.tools == ('Bash',)
    assert record.hosts == ('claude',)


@pytest.fixture
def no_core(monkeypatch):
    """The core of these samples declares nothing: only the sample packages are discovered."""
    from clacoto.hook_ import hook
    monkeypatch.setattr(hook, 'HOOKS', [])


def test_the_running_core_is_in_without_an_entry_point(monkeypatch):
    """A checkout, or a plugin copy newer than its environment: the hooks of the core still stand, first."""
    from clacoto.hook_.hook import HOOKS
    monkeypatch.setattr(importlib.metadata, 'entry_points', lambda group: [])
    records = hook_record_discover()['records']
    assert [one.name for one in records] == [one.name for one in HOOKS]
    assert {one.package for one in records} == {'clacoto'}


def test_discovery_attaches_distribution_name_and_reports_bad_spelling(monkeypatch, no_core):
    """Discovery attaches point.dist.name and reports an entry point with the wrong spelling."""
    good = [_record(name='one')]
    bad = [_record(name='two')]
    points = [
        _Point('sample_pkg.hook_.hook:HOOKS', good, dist='sample-pkg'),
        _Point('other_pkg.hook_.hook:WRONG', bad, dist='other-pkg'),
    ]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.hooks' else [])
    got = hook_record_discover()
    assert [one.name for one in got['records']] == ['one']
    assert got['records'][0].package == 'sample-pkg'
    assert got['errors'][0]['package'] == 'other-pkg'
    assert 'entry point must be' in got['errors'][0]['reason']


def test_discovery_without_dist_falls_back_to_the_module(monkeypatch, no_core):
    """Without a distribution, the package is read from the entry point's module path."""
    points = [_Point('legacy_pkg.hook_.hook:HOOKS', [_record(name='one')])]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.hooks' else [])
    got = hook_record_discover()
    assert got['records'][0].package == 'legacy_pkg'
    assert got['errors'] == []


def test_discovery_names_an_unreadable_record(monkeypatch, no_core):
    """A malformed row is reported by package and by its own hook name."""
    points = [_Point('sample_pkg.hook_.hook:HOOKS', [{'name': 'broken-row'}], dist='sample-pkg')]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.hooks' else [])
    got = hook_record_discover()
    assert got['records'] == []
    assert got['errors'][0]['package'] == 'sample-pkg'
    assert 'broken-row' in got['errors'][0]['reason']


def test_discovery_keeps_the_first_of_a_repeated_name_event(monkeypatch, no_core):
    """A repeated (name, event) inside one package keeps the first record and is an error."""
    first = _record(name='one', events=('PreToolUse',))
    again = _record(name='one', events=('PreToolUse',), kind='record')
    other = _record(name='one', events=('Stop',), kind='record')
    points = [_Point('sample_pkg.hook_.hook:HOOKS', [first, again, other], dist='sample-pkg')]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.hooks' else [])
    got = hook_record_discover()
    assert [(one.name, one.kind) for one in got['records']] == \
        [('one', 'gate'), ('one', 'record')]
    assert got['errors'] == [{'package': 'sample-pkg',
                              'reason': "hook 'one' repeats event 'PreToolUse'"}]


def test_discovery_keeps_list_order(monkeypatch, no_core):
    """The order of a list is the order of running: discovery preserves it."""
    points = [_Point('sample_pkg.hook_.hook:HOOKS',
                     [_record(name='second'), _record(name='first')], dist='sample-pkg')]
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group: points if group == 'clacoto.hooks' else [])
    got = hook_record_discover()
    assert [one.name for one in got['records']] == ['second', 'first']


class _Point:
    def __init__(self, value, payload, dist=''):
        self.value = value
        self.name = value.partition(':')[0]
        self.dist = SimpleNamespace(name=dist) if dist else None
        self._payload = payload

    def load(self):
        return self._payload


def _record(**overrides):
    row = {'name': 'demo', 'events': ('PreToolUse',), 'kind': 'gate',
           'run': 'demo_hooks:demo_hook'}
    row.update(overrides)
    return HookRecord(**row)
