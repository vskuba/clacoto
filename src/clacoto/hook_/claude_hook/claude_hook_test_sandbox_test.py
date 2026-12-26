"""
Tests of the test-sandbox gate (`claude_hook_gate_test_sandbox`).

A test run for Claude Code is an ordinary `Bash` run, so the gate stands on every command and wakes
only on the pytest marks. Checked: what counts as a pytest run and what is only a mention of
pytest — pytest as an **argv word**, not a substring: a heredoc body, a grep pattern and a comment
are mentions, a real pytest call outside the sandbox is held — the pass cases (through the wrapper,
opted out, released by the valve), the deny reason showing the wrapper command, the card agreeing
with the wiring, and the `__main__` shim answering on the pipe — a hold is a stop on `stderr`, a
pass is silence.

The valve is taken out of the environment by the hermetic fixture, so the command-valve tests see
the command itself, not a leak from the owner's environment.
"""
import json
import os
import subprocess
import sys

import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate_test_sandbox as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate_test_sandbox import (CLAUDE_HOOK_GATE_TEST_SANDBOX_PASS,
                                                      claude_hook_gate_test_sandbox_check,
                                                      claude_hook_gate_test_sandbox_format,
                                                      claude_hook_gate_test_sandbox_runs)

PASS = 'CLAUDE_GATE_TEST_SANDBOX_PASS'


class TestWhatCountsAsARun:
    @pytest.mark.parametrize('command', [
        'pytest src/',
        'pytest',
        'pytest -q -n 6',
        'python -m pytest src/',
        'python -m pytest -q',
        'py.test tests/',
        '.venv/bin/python -m pytest -q -p no:cacheprovider src/',
        'pytest tests/ && pytest src/',
        'cd repo && pytest -q',
        'FOO=1 pytest src/',
        'systemd-run --user --scope -q -p MemoryMax=2G -p MemorySwapMax=0 '
        'python -m pytest -q -n 6 --dist worksteal',
        'sh -c "pytest src/"',
        'bash -lc "pytest -q"',
        'cd repo && pytest -q\nls',
    ])
    def test_a_run_is_recognized(self, command):
        assert claude_hook_gate_test_sandbox_runs(command), command

    @pytest.mark.parametrize('command', [
        'pip install pytest',
        'pip show pytest',
        'which pytest',
        'pip freeze | grep pytest',
        'ls',
        'cat src/x.py',
        'git status',
        'make test',
        'python run.py',
        'mypytest src/',
        "cat > run.sh <<'EOF'\npytest -q\nEOF",
        "python - <<'PY'\nimport pytest\nprint(pytest.__version__)\nPY",
        'git log --grep=pytest',
        'rg pytest .',
        '# pytest runs tests',
        'echo "pytest is a tool"',
    ])
    def test_a_mention_is_not_a_run(self, command):
        assert not claude_hook_gate_test_sandbox_runs(command), command


class TestTheCheck:
    def test_a_plain_pytest_run_is_held(self):
        got = claude_hook_gate_test_sandbox_check('pytest src/')

        assert got['block'] is True
        assert 'outside the sandbox' in got['why']

    def test_a_run_through_the_wrapper_passes(self):
        got = claude_hook_gate_test_sandbox_check(
            'python -m clacoto_tools.tests_.tests_sandbox -- pytest src/')

        assert got['block'] is False
        assert 'wrapper' in got['why']

    def test_a_run_with_the_opt_out_passes(self):
        got = claude_hook_gate_test_sandbox_check('CLACOTO_TESTS_SANDBOX_OFF=1 pytest src/')

        assert got['block'] is False
        assert 'opted out' in got['why']

    def test_the_command_valve_releases_a_run(self):
        got = claude_hook_gate_test_sandbox_check(f'{PASS}=1 pytest src/')

        assert got['block'] is False
        assert PASS in got['why']

    def test_the_env_valve_releases_a_run(self, monkeypatch):
        """⚠ The valve is read in the environment too, not only on the command line."""
        monkeypatch.setenv(PASS, '1')

        assert claude_hook_gate_test_sandbox_check('pytest src/')['block'] is False

    def test_a_non_run_passes(self):
        got = claude_hook_gate_test_sandbox_check('pip install pytest')

        assert got['block'] is False
        assert 'not a pytest run' in got['why']

    def test_a_pytest_word_inside_a_heredoc_is_not_held(self):
        """A heredoc body is data, not a command: writing a script that runs pytest is no pytest run."""
        got = claude_hook_gate_test_sandbox_check("cat > run.sh <<'EOF'\npytest -q\nEOF")

        assert got['block'] is False
        assert 'not a pytest run' in got['why']

    def test_a_real_pytest_call_outside_the_sandbox_is_still_held(self):
        """The other side of the argv-word contract: a full systemd-run pytest call is a run, held."""
        got = claude_hook_gate_test_sandbox_check(
            'systemd-run --user --scope -q -p MemoryMax=2G -p MemorySwapMax=0 '
            'python -m pytest -q -n 6 --dist worksteal')

        assert got['block'] is True
        assert 'outside the sandbox' in got['why']


class TestTheFormat:
    def test_the_deny_reason_shows_the_wrapper_and_the_opt_out(self):
        verdict = claude_hook_gate_test_sandbox_check('pytest src/')

        said = claude_hook_gate_test_sandbox_format(verdict)

        assert 'clacoto_tools.tests_.tests_sandbox' in said
        assert 'CLACOTO_TESTS_SANDBOX_OFF' in said
        assert verdict['why'] in said


class TestTheHookAnswer:
    def test_a_pytest_run_is_denied_with_a_reason(self):
        got = gate.claude_hook_gate_test_sandbox(
            {'tool_name': 'Bash', 'tool_input': {'command': 'pytest src/'}})

        assert got['permissionDecision'] == 'deny'
        assert 'tests_sandbox' in got['permissionDecisionReason']

    def test_a_run_through_the_wrapper_is_silent(self):
        got = gate.claude_hook_gate_test_sandbox(
            {'tool_name': 'Bash', 'tool_input': {
                'command': 'python -m clacoto_tools.tests_.tests_sandbox -- pytest src/'}})

        assert got == {}

    def test_a_non_run_is_silent(self):
        got = gate.claude_hook_gate_test_sandbox(
            {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}})

        assert got == {}


class TestTheCard:
    def test_the_card_says_what_the_wiring_says(self):
        """The card must agree with the EVENTS table and the valve the gate reads."""
        assert gate.HOOK['event'] == 'PreToolUse'
        assert gate.HOOK['matcher'] == 'Bash'
        assert gate.HOOK['kind'] == 'gate'
        assert gate.HOOK['valve'] == gate.CLAUDE_HOOK_GATE_TEST_SANDBOX_PASS


class TestTheShim:
    def test_the_pipe_in_the_answer_out(self):
        """The `__main__` shim answers on the pipe: a hold is a stop on `stderr`, a pass is silence."""
        env = dict(os.environ)
        env.pop(PASS, None)

        held = subprocess.run([sys.executable, gate.__file__],
                              input=json.dumps({'tool_name': 'Bash', 'tool_input': {
                                  'command': 'pytest src/'}}),
                              capture_output=True, text=True, env=env)
        assert held.returncode == 2
        assert 'tests_sandbox' in held.stderr

        quiet = subprocess.run([sys.executable, gate.__file__],
                               input=json.dumps({'tool_name': 'Bash', 'tool_input': {
                                   'command': 'python -m clacoto_tools.tests_.tests_sandbox -- pytest src/'}}),
                               capture_output=True, text=True, env=env)
        assert quiet.returncode == 0
        assert quiet.stdout.strip() == ''

        heredoc = subprocess.run([sys.executable, gate.__file__],
                                 input=json.dumps({'tool_name': 'Bash', 'tool_input': {
                                     'command': "cat > run.sh <<'EOF'\npytest -q\nEOF"}}),
                                 capture_output=True, text=True, env=env)
        assert heredoc.returncode == 0
        assert heredoc.stdout.strip() == ''


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """No valve in the environment: the command-valve tests see the command itself, not a leak."""
    monkeypatch.delenv(PASS, raising=False)