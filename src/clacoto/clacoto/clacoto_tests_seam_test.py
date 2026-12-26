"""The core subscription's relay: a sandboxed run's suite events reach the real journal.

Search: core tests seam relay test, sandbox suite events persisted, envelope preserved relay,
synthetic child event stays synthetic, card run rejudged at the launch environment.

The OS sandbox swaps the child's `HOME` for a fresh temp dir and removes it after the run, so the
suite events the child's `record` wrote land in a journal that is about to die. The wrapper calls
the seam's `relay` before the removal; these tests prove the core subscriber moves the events to
the real target with the envelope facts intact (time, session, project, MAIN-checkout cwd), keeps
a synthetic child event synthetic, re-judges a live child event against the launch environment
(so a card session's run lands marked), skips when an env override already pointed the child at a
surviving target, and honors the journal's off switch. The end-to-end proof launches a real child
pytest through the sandbox wrapper and reads the relayed events back from the launch journal.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from clacoto.clacoto import clacoto_tests_seam as seam
from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_DIR_ENV, CLACOTO_JOURNAL_FILE_ENV,
                                             CLACOTO_JOURNAL_OFF_ENV)
from clacoto_tools.config_.config_env import (TOOL_USAGE_DSH_SHELL_ENV, TOOL_USAGE_PROBE_ENV,
                                        TOOL_USAGE_SESSION_ENV, TOOL_USAGE_SYNTHETIC_ENV)

SRC = Path(__file__).resolve().parents[2]


@pytest.fixture
def clean_env(monkeypatch):
    """A live launching environment: no journal override, no off switch, no synthetic marker."""
    for name in (CLACOTO_JOURNAL_FILE_ENV, CLACOTO_JOURNAL_DIR_ENV, CLACOTO_JOURNAL_OFF_ENV,
                 TOOL_USAGE_SYNTHETIC_ENV, TOOL_USAGE_PROBE_ENV, TOOL_USAGE_DSH_SHELL_ENV,
                 *TOOL_USAGE_SESSION_ENV):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_relay_moves_suite_events_preserving_the_envelope(tmp_path, clean_env):
    """The two suite kinds land in the real target with time, session, project, payload and the
    MAIN-checkout cwd intact; a foreign kind and a truncated payload are not moved."""
    child = tmp_path / 'child-home'
    main = tmp_path / 'main-checkout'
    main.mkdir()
    target = tmp_path / 'real' / 'events.jsonl'
    child_journal = child / '.cache' / 'clacoto' / 'journal' / 'events.jsonl'
    _write_journal(child_journal, [
        _event('tests.run', 1000.0, main),
        _event('tests.memory', 1001.5, main, payload={'repo': 'clacoto', 'total_mib': 2400.0}),
        _event('tool.run', 1002.0, main),                       # not a suite kind — stays out
        _event('tests.memory', 1003.0, main, payload={'truncated': True, 'bytes': 99999}),
    ])
    clean_env.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', target)
    seam.clacoto_tests_seam_relay(str(child), {'home': str(tmp_path / 'real'), 'cwd': str(main)})
    events = [json.loads(one) for one in target.read_text(encoding='utf-8').splitlines()]
    assert [e['kind'] for e in events] == ['tests.run', 'tests.memory']
    assert events[0]['t'] == 1000.0 and events[1]['t'] == 1001.5
    assert events[0]['session'] == 'sess-1' and events[0]['project'] == 'clacoto'
    assert events[0]['cwd'] == str(main)                        # the attribution stands
    assert events[1]['payload']['total_mib'] == 2400.0
    assert not events[0].get('synthetic')                       # a live child, a live launch


def test_relay_keeps_a_synthetic_child_event_synthetic(tmp_path, clean_env):
    """A child event marked synthetic stays synthetic even when the launch environment looks
    live and no record-alone rule decides it; the forced marker env is restored afterwards."""
    child = tmp_path / 'child-home'
    main = tmp_path / 'main-checkout'
    main.mkdir()
    target = tmp_path / 'real' / 'events.jsonl'
    _write_journal(child / '.cache' / 'clacoto' / 'journal' / 'events.jsonl',
                   [_event('tests.run', 1000.0, main, session='', synthetic=True, origin='probe')])
    clean_env.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', target)
    seam.clacoto_tests_seam_relay(str(child), {'home': str(tmp_path / 'real'), 'cwd': str(main)})
    events = [json.loads(one) for one in target.read_text(encoding='utf-8').splitlines()]
    assert len(events) == 1 and events[0]['synthetic'] is True
    assert os.environ.get(TOOL_USAGE_SYNTHETIC_ENV) is None     # the held marker was restored


def test_relay_rejudges_a_live_child_event_against_the_launch_env(tmp_path, clean_env):
    """A card session's run: the child wrote live (its env was dropped), but the launch
    environment carries the DSH shell marker — the relayed event lands synthetic, never live."""
    child = tmp_path / 'child-home'
    main = tmp_path / 'main-checkout'
    main.mkdir()
    target = tmp_path / 'real' / 'events.jsonl'
    _write_journal(child / '.cache' / 'clacoto' / 'journal' / 'events.jsonl',
                   [_event('tests.memory', 1000.0, main, session='')])
    clean_env.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', target)
    clean_env.setenv(TOOL_USAGE_DSH_SHELL_ENV, '1')
    seam.clacoto_tests_seam_relay(str(child), {'home': str(tmp_path / 'real'), 'cwd': str(main)})
    events = [json.loads(one) for one in target.read_text(encoding='utf-8').splitlines()]
    assert len(events) == 1 and events[0]['synthetic'] is True
    assert events[0]['origin'] == 'dsh-subagent'


def test_relay_skips_when_the_child_wrote_to_the_surviving_target(tmp_path, clean_env):
    """An env override pointed the child at the target itself: the events already stand there —
    the relay must not append them a second time."""
    child = tmp_path / 'child-home'
    main = tmp_path / 'main-checkout'
    main.mkdir()
    target = tmp_path / 'real' / 'events.jsonl'
    event = _event('tests.run', 1000.0, main)
    _write_journal(target, [event])                             # the child's direct write
    _write_journal(child / '.cache' / 'clacoto' / 'journal' / 'events.jsonl', [event])
    clean_env.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', None)
    clean_env.setenv(CLACOTO_JOURNAL_FILE_ENV, str(target))
    seam.clacoto_tests_seam_relay(str(child), {'home': str(tmp_path / 'real'), 'cwd': str(main)})
    events = [json.loads(one) for one in target.read_text(encoding='utf-8').splitlines()]
    assert len(events) == 1                                     # no double count


def test_relay_without_configure_resolves_from_the_context_home(tmp_path, clean_env):
    """The wrapper CLI path (no pytest configure ran): the target comes from the real home the
    context names, in the default journal layout."""
    child = tmp_path / 'child-home'
    main = tmp_path / 'main-checkout'
    main.mkdir()
    real = tmp_path / 'real-home'
    _write_journal(child / '.cache' / 'clacoto' / 'journal' / 'events.jsonl',
                   [_event('tests.run', 1000.0, main)])
    clean_env.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', None)
    seam.clacoto_tests_seam_relay(str(child), {'home': str(real), 'cwd': str(main)})
    target = real / '.cache' / 'clacoto' / 'journal' / 'events.jsonl'
    events = [json.loads(one) for one in target.read_text(encoding='utf-8').splitlines()]
    assert [e['kind'] for e in events] == ['tests.run']


def test_relay_honors_the_off_switch(tmp_path, clean_env):
    """`TOOL_USAGE_OFF=1` — the journal's one kill switch — stops the relay too."""
    child = tmp_path / 'child-home'
    main = tmp_path / 'main-checkout'
    main.mkdir()
    target = tmp_path / 'real' / 'events.jsonl'
    _write_journal(child / '.cache' / 'clacoto' / 'journal' / 'events.jsonl',
                   [_event('tests.run', 1000.0, main)])
    clean_env.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', target)
    clean_env.setenv(CLACOTO_JOURNAL_OFF_ENV, '1')
    seam.clacoto_tests_seam_relay(str(child), {'home': str(tmp_path / 'real'), 'cwd': str(main)})
    assert not target.exists()


def test_sandboxed_suite_events_reach_the_launch_journal(tmp_path, monkeypatch):
    """The end-to-end proof: a real child pytest through the OS sandbox wrapper journals
    `tests.run` and `tests.memory` into the launch journal (the core's captured target, stood in
    here by a named test journal), even though the child's HOME was a fresh sandbox home the
    wrapper removes. The launch home is a plain temp dir — not pytest's synthetic tree — so the
    run is a real one, exactly like a person's or an integrate run.

    Search: sandboxed suite events relayed to the launch journal, ephemeral home not swallowed.
    """
    from clacoto_tools.tests_ import tests_sandbox as sandbox  # noqa: PLC0415
    launch = Path(tempfile.mkdtemp(prefix='clacoto-relay-launch-'))
    proj = launch / 'proj'
    proj.mkdir()
    (proj / 'conftest.py').write_text("pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n",
                                    encoding='utf-8')
    (proj / 'test_x.py').write_text('def test_a():\n    assert True\n', encoding='utf-8')
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', journal)
    # the marker rides along, so the wrapper spawns directly (no nested bwrap); a clean env
    # otherwise — no journal override, the child's target is its own ephemeral home
    env = {key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX_OFF')
           if key in os.environ}
    env.update({'HOME': str(launch), 'PYTHONPATH': str(SRC), 'PYTHONDONTWRITEBYTECODE': '1',
                'CLACOTO_PATH_ROOT': str(SRC.parent),
                'CLACOTO_TESTS_SANDBOX': os.environ.get('CLACOTO_TESTS_SANDBOX') or 'bwrap',
                'CLACOTO_TESTS_TRIGGER': 'integrate'})
    try:
        code = sandbox.tests_sandbox_run(
            [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
             str(proj / 'test_x.py')],
            home=str(launch), cwd=str(proj), env=env)
    finally:
        shutil.rmtree(launch, ignore_errors=True)
    assert code == 0
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    kinds = [e['kind'] for e in events]
    assert 'tests.run' in kinds and 'tests.memory' in kinds
    run = next(e for e in events if e['kind'] == 'tests.run')
    assert run['payload']['repo'] == 'proj'
    assert run['payload']['trigger'] == 'integrate'
    assert run['payload']['passed'] == 1


# ── the select hook: the sandbox budget plan asks, the core answers ─────────


def test_subscription_offers_the_select_hook():
    """The subscription dict carries `select`: the sandbox budget plan asks, the core answers.

    Search: core tests seam select subscription key, code_deps_tests wiring.
    """
    sub = seam.clacoto_tests_seam_subscription()
    assert callable(sub.get('select'))


def test_select_answers_with_the_code_deps_tests_decision(tmp_path):
    """The select hook runs the selector over the given root: a changed module gets its test back.

    Search: core tests seam select decision, selection over a synthetic tree.

    A synthetic mini-repo keeps the walk cheap: one module and its next-door test; the module
    is changed in the working tree, so the decision is a selection of exactly `a_test.py`, and
    the whole-tree count and base travel with it for the wrapper's `N of M` line.
    """
    repo = tmp_path / 'proj'
    repo.mkdir()
    (repo / 'a.py').write_text('import b  # noqa\n', encoding='utf-8')
    (repo / 'b.py').write_text('VALUE = 1\n', encoding='utf-8')
    (repo / 'a_test.py').write_text('def test_a():\n    assert True\n', encoding='utf-8')
    for n in range(10):                                # neutral modules: `b` stays a leaf, not a hub
        (repo / f'm{n:02d}.py').write_text('VALUE = 1\n', encoding='utf-8')
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    subprocess.run(['git', 'init', '-q', '-b', 'master', str(repo)], env=env, check=True)
    subprocess.run(['git', '-C', str(repo), 'add', '-A'], env=env, check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'base'], env=env, check=True)
    (repo / 'b.py').write_text('VALUE = 2\n', encoding='utf-8')

    got = seam.clacoto_tests_seam_select({'root': str(repo), 'base': 'master'})

    assert got['full'] is False and got['tests'] == ['a_test.py']
    assert got['test_files'] == 1 and got['base'] == 'master'


def test_configure_declares_the_checkout_trees_static(tmp_path, monkeypatch):
    """The layer root and the launch directory enter the static set; the memo may remember them.

    Search: core tests seam configure static trees, launch dir declared for the catalog memo.

    The walk of a committed checkout is seconds and every test repeats it; configure (once per
    worker, before the env drop) declares the two trees a suite does not edit between tests.
    The journal side of configure is neutralized here: this test is about the static set only.
    """
    import clacoto.tool_.tool_catalog as tc
    from pathlib import Path as _Path
    monkeypatch.setattr(tc, '_STATIC_ROOTS', set())
    monkeypatch.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', None)
    # configure reassigns both globals; restore both so a later test's check
    # still knows the launch target
    monkeypatch.setattr(seam, '_CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL', '')
    launch = tmp_path / 'launch'
    launch.mkdir()

    seam.clacoto_tests_seam_configure({'home': str(tmp_path / 'h'), 'cwd': str(launch)})

    assert str(tc.TOOL_CATALOG_ROOT) in {str(_Path(one).resolve()) for one in tc._STATIC_ROOTS}
    assert str(launch.resolve()) in tc._STATIC_ROOTS


def test_configure_is_soft_on_a_dead_launch_dir(tmp_path, monkeypatch):
    """A launch directory that does not exist marks nothing and breaks nothing.

    Search: core tests seam static trees dead cwd, soft marking failure.
    """
    import clacoto.tool_.tool_catalog as tc
    monkeypatch.setattr(tc, '_STATIC_ROOTS', set())
    monkeypatch.setattr(seam, '_CLACOTO_TESTS_SEAM_JOURNAL', None)
    # configure reassigns both globals; restore both so a later test's check
    # still knows the launch target
    monkeypatch.setattr(seam, '_CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL', '')

    seam.clacoto_tests_seam_configure({'home': str(tmp_path), 'cwd': str(tmp_path / 'gone')})

    assert str(tc.TOOL_CATALOG_ROOT) in tc._STATIC_ROOTS
    assert len(tc._STATIC_ROOTS) == 1          # only the layer root — the gone dir was refused


def test_the_catalog_memo_is_declared_scoped():
    """The core declares `_CATALOG_MEMO` with the `'basetemp'` scope — and keeps `_ROOTS_SCAN` plain.

    Search: catalog memo basetemp scope declaration, roots scan stays fully cleared.

    The scope is the reviewable split: a self-verifying cache survives for the static trees, a
    cache without content marks of its own (the scan index) is cleared whole — it cannot tell a
    moved tree from a still one, so doubt stays the reason to clear.
    """
    dict_table, _lru, _single, ctx_table = seam.clacoto_tests_seam_caches()
    memo = [entry for entry in dict_table if entry[0] == 'clacoto.tool_.tool_catalog']
    assert memo == [('clacoto.tool_.tool_catalog', '_CATALOG_MEMO', 'basetemp')]
    scan = [entry for entry in dict_table if entry[1] == '_ROOTS_SCAN']
    assert scan and all(len(entry) == 2 for entry in scan)


def test_the_search_memory_contexts_are_declared_for_the_reset():
    """The last-rank and cache-status context vars ride the whole worker unless declared: the
    land failure of 20.12 (an M4 test's learned row printed inside another test's fake card)
    is pinned here — the core declares both, the status entry carries its 'miss' default.

    Search: memory contextvars declared for the per-test reset.
    """
    _dict, _lru, _single, ctx = seam.clacoto_tests_seam_caches()
    assert ('clacoto.tool_.tool_find_memory', '_LAST_RANK') in ctx
    assert ('clacoto.tool_.tool_find_memory', '_CACHE_STATUS', 'miss') in ctx


def test_the_catalog_memo_survives_the_real_reset(monkeypatch, request):
    """End to end over the declared tables: the checkout memo stands, a temp-tree memo goes out.

    Search: catalog memo survives per-test reset, tmp inventory purged by the reset.

    The core declares the memo with the `'basetemp'` scope, the universal reset reads the run's
    temp tree from the session: a dead tmp root must not accumulate, the inventory of the
    checkout is the same for every test and pays its walk once per worker.
    """
    import clacoto.tool_.tool_catalog as tc
    from clacoto_tools.tests_ import tests_isolation
    basetemp = tests_isolation.tests_isolation_basetemp(request)
    assert basetemp.endswith(os.sep) and Path(basetemp).is_dir()

    # memo keys are resolved tree paths — the purge matches its resolved root against them
    dead = str((Path(basetemp) / 'p0' / 'test0').resolve())
    monkeypatch.setattr(tc, '_CATALOG_MEMO', {'/checkout/tree': {'entries': []},
                                              dead: {'entries': []}})
    tests_isolation.tests_isolation_cache_reset(basetemp=basetemp)
    assert '/checkout/tree' in tc._CATALOG_MEMO
    assert dead not in tc._CATALOG_MEMO


# ── implementation details ──────────────────────────────────────────────────


def _write_journal(path: Path, events: list) -> None:
    """Raw envelope lines — the child journal as the sandboxed session left it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in events),
                    encoding='utf-8')


def _event(kind, t, cwd, **extra):
    envelope = {'v': 1, 't': t, 'kind': kind, 'session': 'sess-1', 'project': 'clacoto',
                'cwd': str(cwd), 'payload': {'repo': 'clacoto', 'suite': 'full'}}
    envelope.update(extra)
    return envelope
