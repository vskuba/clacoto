"""The universal test-isolation seam: discovery, the subscriber contract, failure-soft degradation.

Search: tests seam discovery test, core subscription found in checkout, seam emit failure soft,
seam caches merge test, absent subscriber degrades softly.

The seam (`tests_seam`) is how the universal isolation plugin reaches the core without importing it:
the core subscribes through the `clacoto.tests_seam` entry-point group, discovered installed
(metadata) or, in a source checkout, from the layer's own `pyproject.toml`. These tests prove the
contract — discovery finds the core subscription, configure/emit/relay hand the context, the event
and the sandbox child home to the subscriber, the cache tables merge, a raising subscriber never
breaks the caller, and an absent subscriber degrades softly. The end-to-end journal write through
the real subscription is proved by `tests_isolation_test` (a real session writes one `tests.run` to
the named journal) and by `clacoto_tests_seam_test` (a sandboxed session's events are relayed out
of the ephemeral home into the launch journal).
"""
import pytest

from clacoto_tools.tests_ import tests_seam


@pytest.fixture
def seam_state(monkeypatch):
    """A clean seam cache for one test: subscriptions and merged caches reset, restored afterwards."""
    monkeypatch.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', None)
    monkeypatch.setattr(tests_seam, '_TESTS_SEAM_CACHES', None)
    return monkeypatch


def test_discovery_finds_the_core_subscription_in_a_checkout(seam_state):
    """In a source checkout the seam reads the core subscription from the layer's pyproject.toml.

    Search: tests seam checkout discovery, core subscription found from pyproject.
    """
    subs = tests_seam.tests_seam_discover()
    if not subs:
        pytest.skip('the core subscription is not installed in this tools-only checkout')
    assert subs, 'the core subscription must be discovered in the layer checkout'
    assert any(callable(s.get('record')) for s in subs)
    assert any(callable(s.get('configure')) for s in subs)
    assert any(isinstance(s.get('caches'), (tuple, list)) for s in subs)


def test_checkout_points_are_found_in_the_repository_around_the_tools(monkeypatch, tmp_path):
    """The tools lie in a folder of the core's repository: its manifest answers, not only their own.

    Search: tests seam monorepo, entry points one folder above the tools.
    """
    tools = tmp_path / 'clacoto-tools'
    tools.mkdir()
    (tools / 'pyproject.toml').write_text('[project]\nname = "tools"\n', encoding='utf-8')
    (tmp_path / 'pyproject.toml').write_text(
        '[project.entry-points."clacoto.tests_seam"]\ncore = "core.seam:subscription"\n', encoding='utf-8')
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout', lambda path: tools)
    assert [point.value for point in tests_seam._tests_seam_checkout_points()] == ['core.seam:subscription']


def test_configure_hands_the_launch_context_to_the_subscriber(seam_state):
    """configure passes the context dict to every subscriber's configure hook.

    Search: tests seam configure context handed to subscriber.
    """
    seen = []
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS',
                       [{'configure': lambda ctx: seen.append(ctx)}])
    tests_seam.tests_seam_configure({'home': '/h', 'cwd': '/c'})
    assert seen == [{'home': '/h', 'cwd': '/c'}]


def test_emit_hands_the_event_to_the_subscriber(seam_state):
    """emit passes kind, payload and context to every subscriber's record hook.

    Search: tests seam emit event handed to subscriber record.
    """
    seen = []
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS',
                       [{'record': lambda k, p, c: seen.append((k, p, c))}])
    tests_seam.tests_seam_emit('tests.run', {'repo': 'x'}, {'home': '/h', 'cwd': '/c'})
    assert seen == [('tests.run', {'repo': 'x'}, {'home': '/h', 'cwd': '/c'})]


def test_relay_hands_the_child_home_to_the_subscriber(seam_state):
    """relay passes the ephemeral child home and the real-home context to every subscriber.

    Search: tests seam relay child home handed to subscriber.
    """
    seen = []
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS',
                       [{'relay': lambda home, ctx: seen.append((home, ctx))}])
    tests_seam.tests_seam_relay('/tmp/fresh', {'home': '/real', 'cwd': '/repo'})
    assert seen == [('/tmp/fresh', {'home': '/real', 'cwd': '/repo'})]


def test_emit_and_configure_are_failure_soft(seam_state):
    """A subscriber that raises never breaks the caller — the seam swallows the failure.

    Search: tests seam failure soft, raising subscriber does not break the suite.
    """
    def boom(*args):
        raise RuntimeError('subscriber broke')
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS',
                       [{'configure': boom, 'record': boom, 'relay': boom}])
    # must not raise — the seam swallows the subscriber's failure and returns None
    assert tests_seam.tests_seam_configure({'home': '/h', 'cwd': '/c'}) is None
    assert tests_seam.tests_seam_emit('tests.run', {}, {'home': '/h', 'cwd': '/c'}) is None
    assert tests_seam.tests_seam_relay('/tmp/fresh', {'home': '/h', 'cwd': '/c'}) is None


def test_caches_merge_the_subscriber_tables(seam_state):
    """The merged cache tables concatenate every subscriber's dict/lru/singleton/contextvar tables.

    The old triple shape stays accepted — a subscriber that has not grown a contextvar table
    contributes nothing there; a fourth table concatenates like the others.

    Search: tests seam caches merge subscriber tables.
    """
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', [
        {'caches': ((('m.a', '_D'),), (('m.b', ('_l',)),), (('m.c', '_S'),),
                    (('m.e', '_VAR'),))},
        {'caches': ((('m.d', '_D2'),), (), ())},          # the triple: still a valid declaration
        {'record': lambda *a: None},                      # no caches: contributes nothing
    ])
    dict_t, lru_t, singleton_t, ctx_t = tests_seam.tests_seam_caches()
    assert dict_t == (('m.a', '_D'), ('m.d', '_D2'))
    assert lru_t == (('m.b', ('_l',)),)
    assert singleton_t == (('m.c', '_S'),)
    assert ctx_t == (('m.e', '_VAR'),)


def test_absent_subscriber_degrades_softly(seam_state):
    """With no subscription the seam is a no-op: configure/emit do nothing, caches are empty.

    Search: tests seam absent subscriber degrades softly, empty caches no write.
    """
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', [])
    tests_seam.tests_seam_configure({'home': '/h', 'cwd': '/c'})   # no-op, no raise
    tests_seam.tests_seam_emit('tests.run', {}, {'home': '/h', 'cwd': '/c'})   # no-op, no raise
    tests_seam.tests_seam_relay('/tmp/fresh', {'home': '/h', 'cwd': '/c'})   # no-op, no raise
    assert tests_seam.tests_seam_caches() == ((), (), (), ())


def test_a_broken_entry_point_is_skipped(seam_state):
    """An entry point whose module cannot load is skipped, never raised — discovery stays soft.

    Search: tests seam broken entry point skipped, discovery failure soft.
    """
    import importlib.metadata
    bad = importlib.metadata.EntryPoint(name='bad', value='clacoto_tools.no_such_module:attr',
                                        group=tests_seam.TESTS_SEAM_GROUP)
    seam_state.setattr(tests_seam, '_tests_seam_entry_points', lambda: [bad])
    assert tests_seam.tests_seam_discover() == []


def test_select_hands_the_tree_to_the_subscriber_and_returns_its_dict(seam_state):
    """`select` passes root/base as context and answers with the first subscriber's dict.

    Search: tests seam select decision dict, first subscriber wins.
    """
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', [
        {'select': lambda ctx: None},                       # no answer: the next one is asked
        {'select': lambda ctx: {'full': False, 'tests': [ctx['base'] + '_test.py']}},
        {'select': lambda ctx: {'full': True}},             # never reached: the first dict won
    ])
    got = tests_seam.tests_seam_select('/repo', 'master')
    assert got == {'full': False, 'tests': ['master_test.py']}


def test_select_is_failure_soft(seam_state):
    """A raising subscriber, a non-dict answer and no subscriber at all all mean: no answer.

    Search: tests seam select failure soft, no answer keeps the run.
    """
    def boom(ctx):
        raise RuntimeError('the selector broke')
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS',
                       [{'select': boom}, {'select': lambda ctx: 'not a dict'}])
    assert tests_seam.tests_seam_select('/repo', 'master') == {}
    seam_state.setattr(tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', [])
    assert tests_seam.tests_seam_select('/repo', 'master') == {}
