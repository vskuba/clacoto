"""Tests for `deploy_hooks`: the registry read, the two directions of the wiring, the live verdict.

The repository under test is a `tmp_path` with a `hooks/hooks.json` and stub hook files: a stub is
a script that reads the event and does exactly what the test tells it — answers nothing, prints
text, blocks, dies. Every stub is a real process (`sys.executable`), because the point of the check
is what a process does. The check's measured beat comes from a fixed fake clock, never the weather
of the machine. Two stubs count their own starts into a file (`RUNS_HERE` names it), so a test can
see how many cold runs the check really made: three for a healthy hook, five when a stop is being
decided. The load the check asks about is answered by a quiet machine (`_quiet_machine`) — what a
verdict says about the weather must not depend on the weather outside the test. Nothing here reads
the layer's own `hooks/` tree — the layer's registry is exercised by the check itself in
`deploy_precheck`.
"""
import json
import sys

from pathlib import Path
from types import SimpleNamespace

import pytest

import clacoto.deploy_.deploy_hooks as dh
from clacoto.deploy_.deploy_hooks import (DEPLOY_HOOKS_LOOK, DEPLOY_HOOKS_STOP, _timing_of,
                                          deploy_hooks)

# The card is just under five fake-measured beats, where "too loose" begins, so neither the slow
# finding nor the loose-budget one rings on a stub that simply answers.
CARD_MS = 590


def test_a_hook_that_answers_is_not_a_finding(tmp_path):
    """The green case: a registered hook that exits 0 silently leaves the check with nothing to say."""
    found = deploy_hooks(_repo(tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py')],
                               {'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py':
                                _stub(_card('PostToolUse'), 'raise SystemExit(0)')}))
    assert found == []


def test_a_registered_path_that_is_not_there_is_a_stop(tmp_path):
    """The wiring points at a file that is not in the tree — the check it names guards no call."""
    found = deploy_hooks(_repo(tmp_path, [('PostToolUse', 'Bash',
                                          'src/clacoto/hook_/claude_hook/claude_hook_stub_gone.py')], {}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'the file is not there' in found[0]['what']
    assert 'PostToolUse (Bash)' in found[0]['what']


def test_a_retired_group_argument_is_a_look(tmp_path):
    """A registry still calling the retired group route runs nothing — it is named, with the fix.

    Nothing is read here, not even the dispatcher file: the answer comes from the argument, and
    the file beside it may hold anything — a stale group table is as dead as the entry.
    """
    found = deploy_hooks(_repo(tmp_path, [('PreToolUse', 'Bash', 'pre-bash')], {}))
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert 'pre-bash' in found[0]['where']
    assert 'retired' in found[0]['what']


def test_an_argument_that_is_neither_group_nor_file_is_a_look(tmp_path):
    """An argument the launcher would route somewhere else is asked about by name, not guessed."""
    found = deploy_hooks(_repo(tmp_path, [('Stop', '', 'what_runs_here')], {}))
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert 'what_runs_here' in found[0]['where']


def test_the_session_argument_runs_no_hook(tmp_path):
    """`session` is plumbing the launcher calls itself — the check does not run it as a hook."""
    found = deploy_hooks(_repo(tmp_path, [('SessionStart', '', 'session')], {}))
    assert found == []


def test_a_hook_file_nothing_registers_is_a_look(tmp_path):
    """A hook on disk no registry calls does nothing; it is debt, and it is named."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py': _stub(_card('PostToolUse')),
         'src/clacoto/hook_/claude_hook/claude_hook_stub_orphan.py': _stub(_card('Stop'))}))
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert 'claude_hook_stub_orphan.py' in found[0]['where']
    assert 'a hook file no registry calls' in found[0]['what']


def test_a_hook_its_package_registers_is_not_debt(tmp_path):
    """An add-on lists its checks in `hook_/hook.py`; only the file no record names is reported."""
    found = deploy_hooks(_repo(tmp_path, [], {
        'src/clacoto_toy/hook_/hook.py': "HOOKS = [Record(run='clacoto_toy.hook_.claude_hook.claude_hook_stub_ok:x')]\n",
        'src/clacoto_toy/hook_/claude_hook/claude_hook_stub_ok.py': _stub(_card('Stop')),
        'src/clacoto_toy/hook_/claude_hook/claude_hook_stub_orphan.py': _stub(_card('Stop'))}))
    assert [one['where'].rpartition('/')[2] for one in found] == ['claude_hook_stub_orphan.py']


def test_a_card_of_another_event_than_the_registry_is_a_stop(tmp_path):
    """The card and the wiring disagree about where the hook stands — the answer lands unread."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py': _stub(_card('Stop'))}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'its card says `Stop`' in found[0]['what']


def test_the_files_without_a_card_are_counted_once(tmp_path):
    """A card is the hook's own registration; a pile of files without one is a single debt."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_one.py'),
                   ('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_two.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_one.py': _stub(),
         'src/clacoto/hook_/claude_hook/claude_hook_stub_two.py': _stub()}))
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert '2 registered hook files carry no HOOK card' in found[0]['what']


def test_a_hook_that_raises_is_one_finding_and_the_check_goes_on(tmp_path):
    """A broken hook is a row, not a crashed check: the run continues to the next file."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_boom.py'),
                   ('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_boom.py': _stub(_card('PostToolUse'),
                                                             'raise RuntimeError("no field")'),
         'src/clacoto/hook_/claude_hook/claude_hook_stub_ok.py': _stub(_card('PostToolUse'))}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'claude_hook_stub_boom.py' in found[0]['where']
    assert 'RuntimeError' in found[0]['what']


def test_exit_code_one_is_a_stop(tmp_path):
    """Exit 1 is the code the protocol has no meaning for — a hook that dies on its own."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_one.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_one.py':
         _stub(_card('PostToolUse'), 'raise SystemExit(1)')}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'the protocol allows 0 and 2' in found[0]['what']


def test_a_blocking_hook_that_blocks_the_sample_event_is_not_a_finding(tmp_path):
    """A gate that stops the made-up call works: it read the event and answered. The kind
    comes from the card, not the file name — this file has no `_gate_` in its stem."""
    found = deploy_hooks(_repo(
        tmp_path, [('PreToolUse', 'Write|Edit', 'src/clacoto/hook_/claude_hook/claude_hook_deploy_stub.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_deploy_stub.py':
         _stub(_card('PreToolUse', kind='gate'), _block('deny'))}))
    assert found == []


def test_a_legacy_named_file_with_a_show_card_exits_two_as_a_stop(tmp_path):
    """The reverse: `_gate_` in the file name, `show` in the card — the card wins."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_gate_stub.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_gate_stub.py':
         _stub(_card('PostToolUse', kind='show'), _block('deny'))}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'a show has nothing to stop' in found[0]['what']


def test_a_show_that_exits_two_is_a_stop(tmp_path):
    """A `show` has nothing to stop; exiting 2 means it tried to be a gate."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_show.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_show.py':
         _stub(_card('PostToolUse'), _block('deny'))}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'a show has nothing to stop' in found[0]['what']


def test_an_answer_that_is_not_json_is_a_stop(tmp_path):
    """Claude Code parses stdout as JSON; a hook that prints prose is a hook that breaks the call."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_text.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_text.py':
         _stub(_card('PostToolUse'), 'print("do this differently")\n    raise SystemExit(0)')}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'what is not JSON' in found[0]['what']


def test_a_hook_over_its_budget_is_a_finding(tmp_path):
    """The card says how long the hook may take; the fake clock is past twice it on every run."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_slow.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_slow.py':
         _stub(_card('PostToolUse', ms=20), 'raise SystemExit(0)')}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'of its budget' in found[0]['what']
    assert 'fastest of the 5 cold runs took 150 ms' in found[0]['what']
    assert found[0]['timing']


def test_a_slow_moment_the_fastest_run_denies_is_a_look_not_a_stop():
    """The shape of the 2026-12-18 false hold: three slow samples, two fast ones beside them.
    The median carries the finding past the stop line, the fastest of the five runs denies a
    broken hook — the deploy moves, the number stays named. The samples are given: a real start
    is as slow as the machine is busy."""
    confirming = iter([(True, 12.0), (True, 14.0)])
    found = _timing_of('hooks/x.py', 'PostToolUse', 50, [300.0, 310.0, 320.0], lambda: next(confirming))
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert 'fastest of the 5 cold runs took 12 ms' in found[0]['what']
    assert 'not reproducible, not a stop' in found[0]['what']
    assert next(confirming, None) is None


def test_a_stop_under_load_is_a_look_naming_the_load_and_spending_nothing_more(tmp_path, monkeypatch):
    """A busy machine owns the seconds of every process: the stop drops to a `look` naming the
    load and the number, and no further start is spent on it — on a loaded machine they would
    all be loaded, the reason is already named."""
    monkeypatch.setattr('clacoto.deploy_.deploy_hooks._load_per_cpu', lambda: 2.0)
    monkeypatch.setenv('RUNS_HERE', str(tmp_path / 'runs.txt'))
    spot = _repo(tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_loud.py')],
                 {'src/clacoto/hook_/claude_hook/claude_hook_stub_loud.py':
                  _tally_stub(_card('PostToolUse', ms=20))})
    found = deploy_hooks(spot)
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert 'measured under load 2.0 per cpu — not a stop' in found[0]['what']
    assert 'ms' in found[0]['what']                       # the number itself, not silenced
    assert len((tmp_path / 'runs.txt').read_text(encoding='utf-8')) == 3


def test_a_clean_hook_still_costs_the_three_runs_it_always_costed(tmp_path, monkeypatch):
    """The robustness money is spent only where a stop is being made: the healthy path runs
    the hook exactly as many times as it did before, and says nothing."""
    monkeypatch.setenv('RUNS_HERE', str(tmp_path / 'runs.txt'))
    _repo(tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_count.py')],
          {'src/clacoto/hook_/claude_hook/claude_hook_stub_count.py': _tally_stub(_card('PostToolUse'))})
    found = deploy_hooks(tmp_path)
    assert found == []
    assert len((tmp_path / 'runs.txt').read_text(encoding='utf-8')) == 3


def test_a_budget_looser_than_the_measurement_is_a_look(tmp_path):
    """The other direction of the same ruler: a card that budgets ten times what the hook
    measured could wave through any regression — a `look`, with both numbers named."""
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_loose.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_loose.py':
         _stub(_card('PostToolUse', ms=60000), 'raise SystemExit(0)')}))
    assert _levels(found) == [DEPLOY_HOOKS_LOOK]
    assert 'budget too loose to detect regressions' in found[0]['what']
    assert '60000 ms' in found[0]['what'] and 'median' in found[0]['what']


def test_the_event_arrives_as_the_matcher_names_it(tmp_path):
    """The sample event is built from the wiring: a hook on `Write|Edit` is handed a `Write`."""
    # The stub exits 3 only if the event is the one the matcher promised, so the finding proves it.
    body = ('if event.get("tool_name") == "Write":\n'
            '        raise SystemExit(3)\n'
            '    raise SystemExit(0)')
    found = deploy_hooks(_repo(
        tmp_path, [('PreToolUse', 'Write|Edit', 'src/clacoto/hook_/claude_hook/claude_hook_stub_read.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_read.py': _stub(_card('PreToolUse', 'Write|Edit'), body)}))
    assert _levels(found) == [DEPLOY_HOOKS_STOP]
    assert 'exited 3' in found[0]['what']


def test_the_hooks_run_under_a_home_of_their_own(tmp_path):
    """The run writes into a temporary `HOME` — the check must not leave notes in the real one."""
    marker = Path.home() / 'deploy-hooks-probe-marker'
    marker.unlink(missing_ok=True)
    body = '(Path.home() / "deploy-hooks-probe-marker").write_text("x", encoding="utf-8")\n' \
           '    raise SystemExit(0)'
    found = deploy_hooks(_repo(
        tmp_path, [('PostToolUse', 'Bash', 'src/clacoto/hook_/claude_hook/claude_hook_stub_home.py')],
        {'src/clacoto/hook_/claude_hook/claude_hook_stub_home.py': _stub(_card('PostToolUse'), body)}))
    assert found == []
    assert not marker.exists()


def test_without_a_registry_the_check_says_what_it_skipped(tmp_path):
    """A repository with no `hooks/hooks.json` is not a hook tree: a note, no findings."""
    (tmp_path / 'hooks').mkdir()
    found = deploy_hooks(tmp_path)
    assert [one['level'] for one in found] == ['']
    assert 'skipped' in found[0]['what']


def test_a_registry_that_does_not_read_is_a_note(tmp_path):
    """A broken `hooks.json` says so once; the check does not fall over on it."""
    spot = _repo(tmp_path, [], {'hooks/hooks.json': '{"hooks": {'})
    assert [one['level'] for one in deploy_hooks(spot)] == ['']


def _repo(root: Path, rows: list, sources: dict) -> Path:
    """A repository that looks like a hook tree: `hooks/hooks.json` and the files it names."""
    wiring = {}

    for event, matcher, arg in rows:
        wiring.setdefault(event, []).append(
            {'matcher': matcher,
             'hooks': [{'type': 'command',
                        'command': '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', 'args': [arg]}]})

    spot = root / 'hooks'
    spot.mkdir(parents=True, exist_ok=True)
    (spot / 'hooks.json').write_text(json.dumps({'hooks': wiring}), encoding='utf-8')

    for rel, source in sources.items():
        one = root / rel
        one.parent.mkdir(parents=True, exist_ok=True)
        one.write_text(source, encoding='utf-8')

    return root


def _card(event: str, matcher: str = 'Bash', kind: str = 'show', ms: int = CARD_MS) -> str:
    """The `HOOK` card line a stub carries."""
    return f"HOOK = {{'event': {event!r}, 'matcher': {matcher!r}, 'kind': {kind!r}, " \
           f"'budget_ms': {ms}}}"


def _block(word: str) -> str:
    """The body of a hook that stops the call the protocol's own way."""
    return ('import json\n    print(json.dumps({"permissionDecision": '
            f'{word!r}, "permissionDecisionReason": "the stub said so"}}))\n'
            '    raise SystemExit(2)')


def _stub(card: str = '', body: str = 'raise SystemExit(0)') -> str:
    """A hook file that is nothing but what the test tells it: reads the event, sleeps the
    beat — so the measured median says the beat and not the machine, — does the body."""
    return ('"""The stub of a hook, for the live check."""\n'
            'import json\nimport os\nimport sys\n\n'
            'from pathlib import Path\n\n'
            f'{card}\n\n'
            'def claude_hook_stub(event: dict) -> dict:\n'
            '    """Nothing: the stub answers through its exit code."""\n'
            '    return {}\n\n'
            'if __name__ == "__main__":\n'
            '    event = json.load(sys.stdin)\n'
            f'    {body}\n')


# The load the check asks about, answered quiet for every test — unless the test itself
# names another machine (see `test_a_stop_under_load_is_a_look_naming_the_load_and_spending_nothing_more`).

@pytest.fixture(autouse=True)
def _fake_hook_clock(monkeypatch):
    """Measure every cold run as the same exact 150 ms, never the machine's weather."""
    clock = {'now': 0.0}

    def monotonic():
        clock['now'] += 0.15
        return clock['now']

    monkeypatch.setattr(dh, 'time', SimpleNamespace(monotonic=monotonic))


@pytest.fixture(autouse=True)
def _quiet_machine(monkeypatch):
    """The weather outside the test is not a witness: unless a test says otherwise, the machine
    the check asks about its load answers quiet — a timing verdict must not depend on the load of
    whatever else the box is running while the suite runs."""
    monkeypatch.setattr('clacoto.deploy_.deploy_hooks._load_per_cpu', lambda: 0.0)


def _levels(found: list) -> list:
    """The levels of the findings, sorted — the assertion is about what the check reports."""
    return sorted(one['level'] for one in found if one['level'])


def _tally_stub(card: str) -> str:
    """A stub that counts its own starts: `RUNS_HERE` names a file to which every process adds
    one `x`, so the test sees how many cold runs the check made. The first three starts sleep
    the beat, the ones after answer at once — the shape of a weather moment that passes, should
    the check come back for more."""
    return ('"""The counted stub of a hook, for the live check."""\n'
            'import json\nimport os\nimport sys\n\n'
            'from pathlib import Path\n\n'
            f'{card}\n\n'
            'def claude_hook_stub(event: dict) -> dict:\n'
            '    """Nothing: the stub answers through its exit code."""\n'
            '    return {}\n\n'
            'if __name__ == "__main__":\n'
            '    event = json.load(sys.stdin)\n'
            '    tally = Path(os.environ["RUNS_HERE"])\n'
            '    tally.write_text("x" if not tally.is_file() else\n'
            '                     tally.read_text(encoding="utf-8") + "x", encoding="utf-8")\n'
            '    raise SystemExit(0)\n')
