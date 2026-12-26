"""
Tests of the shared-temp gate (`claude_hook_gate_shared_tmp`).

The incident of 19.12: a card ran `rm -rf /tmp/clacoto-tests-sandbox-* /var/tmp/clacoto-tests-sandbox-*`
and deleted the live run roots of three concurrent cards. Checked: the incident command itself is
refused — the command read as **argv words**, not substrings, so `echo rm -rf /tmp/*`, a grep
pattern and a comment pass; the family names (`clacoto-tests-sandbox-*`, `pytest-of-*`) and a
top-level glob under a shared root are refused at every reach (`sudo`, a shell's `-c`, `find
-delete`, python code), while a literal non-family path and the session's own scratch stay free —
files under the `/tmp/claude-<uid>` scratchpad included, its root refused; the valve releases in
both of its forms; the deny reason names the scratch. The valve and the temp trio are taken out of
the environment by the hermetic fixture, so the checks see the `env` they are given, not a leak.
"""
import json
import os
import subprocess
import sys

import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate_shared_tmp as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate_shared_tmp import (CLAUDE_GATE_SHARED_TMP_PASS,
                                                         claude_hook_gate_shared_tmp_check,
                                                         claude_hook_gate_shared_tmp_deletes,
                                                         claude_hook_gate_shared_tmp_format,
                                                         claude_hook_gate_shared_tmp_scratch)

PASS = 'CLAUDE_GATE_SHARED_TMP_PASS'
INCIDENT = 'rm -rf /tmp/clacoto-tests-sandbox-* /var/tmp/clacoto-tests-sandbox-*'

# The environment of the incident machine: no `TMPDIR` — the temp root is `/tmp`, shared.
SHARED = {'PATH': '/usr/bin'}
# The environment of a card that was given a private scratch: temp files land under it.
SCRATCH = {'PATH': '/usr/bin', 'TMPDIR': '/home/alice/.dsh/tmp/card-a/tmp'}
CARD_TMP = '/home/alice/.dsh/tmp/card-a/tmp'
# The short scratch shape: the card's private dir lives under `/tmp` itself.
CARD_SHORT = '/tmp/c-72fb158a'
SHORT = {'PATH': '/usr/bin', 'TMPDIR': CARD_SHORT}


class TestWhatCountsAsASharedDelete:
    @pytest.mark.parametrize('command', [
        INCIDENT,
        'rm -rf /tmp/*',
        'rm -rf /var/tmp/*',
        'rm -rf /tmp',
        'rm -rf /tmp/',
        'rm -rf /tmp/clacoto-tests-sandbox-x',
        'rm -rf /tmp/pytest-of-alice',
        'rm -rf /var/tmp/pytest-of-root-0',
        'sudo rm -rf /tmp/*',
        'FOO=1 rm -rf /var/tmp/build*',
        'bash -c "rm -rf /tmp/*"',
        "sh -c 'rm -rf /tmp/clacoto-tests-sandbox-*'",
        'cd repo && rm -rf /tmp/*',
        'rm -rf ./build; rm -rf /tmp/pytest-of-alice',
        "find /tmp -name 'clacoto-tests-sandbox-*' -delete",
        "find /var/tmp -depth -name 'pytest-of-*' -delete",
        "find /tmp/builds -name 'pytest-of-*' -delete",
        'find /var/tmp -delete',
        "python3 -c \"import shutil; shutil.rmtree('/tmp/pytest-of-root')\"",
        'python3 -c "import os; os.remove(\'/tmp/clacoto-tests-sandbox-x\')"',
        "python3 -c \"from pathlib import Path; import tempfile, shutil; "
        "shutil.rmtree(Path(tempfile.gettempdir()) / 'clacoto-tests-sandbox-x')\"",
        'rm -rf /tmp/build*',
        'unlink /tmp/pytest-of-alice',
        'rmdir /var/tmp/clacoto-tests-sandbox-9a1b',
    ])
    def test_a_sweep_of_the_shared_roots_is_found(self, command):
        assert claude_hook_gate_shared_tmp_deletes(command, own=[], env=SHARED), command

    @pytest.mark.parametrize('command', [
        'ls /tmp',
        'echo rm -rf /tmp/*',
        'echo "rm -rf /tmp/*"',
        'cat /tmp/notes.md',
        "grep -rn 'clacoto-tests-sandbox-' /tmp",
        '# rm -rf /tmp/*',
        "cat > clean.sh <<'EOF'\nrm -rf /tmp/*\nEOF",
        'rm -rf ./build',
        'rm -rf build',
        'rm -rf /home/alice/proj/tmp',
        'git clean -fd',
        'git rm --cached build/tmp',
        'find . -name "*.pyc" -delete',
        'find /home/alice/proj -name build -delete',
        'rm -rf /tmp/my-build',
        'rm /tmp/notes.md',
        'xargs rm < list.txt',
        'python -c "print(open(\'/tmp/pytest-of-root/x\').read())"',
    ])
    def test_a_mention_or_an_ordinary_path_is_not(self, command):
        assert not claude_hook_gate_shared_tmp_deletes(command, own=[], env=SHARED), command


class TestTheScratch:
    def test_the_environment_temp_trio_are_scratch(self):
        assert claude_hook_gate_shared_tmp_scratch('', env=SCRATCH) == [CARD_TMP]

    def test_a_delete_inside_the_scratch_is_free(self):
        for command in (f'rm -rf {CARD_TMP}/*',
                        f'rm -rf "$TMPDIR"/clacoto-tests-sandbox-*',
                        f'rm -rf {CARD_TMP}/pytest-of-x/deep/down'):
            assert not claude_hook_gate_shared_tmp_deletes(command, own=[CARD_TMP], env=SCRATCH), \
                command

    def test_the_scratchpad_files_are_free_and_its_root_is_not(self):
        assert not claude_hook_gate_shared_tmp_deletes(
            'rm -rf /tmp/claude-1000/scratch-ab12', own=[], env=SHARED)
        assert claude_hook_gate_shared_tmp_deletes('rm -rf /tmp/claude-1000', own=[], env=SHARED)

    def test_the_incident_command_is_refused_even_with_a_scratch(self):
        got = claude_hook_gate_shared_tmp_check(INCIDENT, own=[CARD_TMP], env=SCRATCH)

        assert got['block'] is True
        assert got['paths'] == ['/tmp/clacoto-tests-sandbox-*', '/var/tmp/clacoto-tests-sandbox-*']

    def test_the_seam_adds_the_session_scratch(self, tmp_path, monkeypatch):
        """The `temp_scratch` extension point: the harness names the card's scratch, the gate obeys."""
        ext = tmp_path / 'claude_hook_ext_seamtest.py'
        ext.write_text(f'def temp_scratch(session_id):\n'
                       f'    return {str(tmp_path)!r} + "/scratch-" + str(session_id)\n',
                       encoding='utf-8')
        monkeypatch.syspath_prepend(str(tmp_path))
        sys.modules.pop('claude_hook_ext_seamtest', None)

        try:
            assert claude_hook_gate_shared_tmp_scratch(
                'card-b', env={'PATH': '/usr/bin'}) == [str(tmp_path / 'scratch-card-b')]
        finally:
            sys.modules.pop('claude_hook_ext_seamtest', None)


class TestScratchUnderASharedRoot:
    """The card's scratch may itself live under `/tmp` (`/tmp/c-<id>/`) — the own check wins first.

    What is under the card's own scratch is the card's, at any depth and under any family name;
    a glob that reaches a *sibling's* scratch is still a sweep of the shared root.
    """

    @pytest.mark.parametrize('command', [
        f'rm -rf {CARD_SHORT}',
        f'rm -rf {CARD_SHORT}/*',
        f'rm -rf {CARD_SHORT}/clacoto-tests-sandbox-ab1',
        f'rm -rf {CARD_SHORT}/clacoto-tests-sandbox-*',
        f'rm -rf {CARD_SHORT}/pytest-of-alice/pytest-0/test_x0',
        f'find {CARD_SHORT} -depth -name "pytest-of-*" -delete',
    ])
    def test_deleting_inside_the_scratch_is_free_wherever_it_lives(self, command):
        assert not claude_hook_gate_shared_tmp_deletes(command, own=[CARD_SHORT], env=SHORT), command

    @pytest.mark.parametrize('command', [
        'rm -rf /tmp/c-*',                                # every sibling card's scratch at once
        'rm -rf /tmp/c-72fb158a /var/tmp/clacoto-tests-sandbox-*',   # one's own plus someone else's
    ])
    def test_a_glob_beyond_the_scratch_is_refused(self, command):
        assert claude_hook_gate_shared_tmp_deletes(command, own=[CARD_SHORT], env=SHORT), command

    def test_the_incident_command_is_refused_with_a_scratch_under_tmp(self):
        got = claude_hook_gate_shared_tmp_check(INCIDENT, own=[CARD_SHORT], env=SHORT)

        assert got['block'] is True
        assert got['paths'] == ['/tmp/clacoto-tests-sandbox-*', '/var/tmp/clacoto-tests-sandbox-*']


class TestTheCheck:
    def test_the_incident_command_is_refused(self):
        got = claude_hook_gate_shared_tmp_check(INCIDENT, own=[], env=SHARED)

        assert got['block'] is True
        assert 'shared temp' in got['why']

    def test_an_ordinary_command_passes(self):
        got = claude_hook_gate_shared_tmp_check('ls /tmp', own=[], env=SHARED)

        assert got['block'] is False
        assert 'no delete' in got['why']

    def test_the_command_valve_releases_a_delete(self):
        got = claude_hook_gate_shared_tmp_check(f'{PASS}=1 rm -rf /tmp/*', own=[], env=SHARED)

        assert got['block'] is False
        assert PASS in got['why']

    def test_the_env_valve_releases_a_delete(self, monkeypatch):
        """⚠ The valve is read in the environment too, not only on the command line."""
        monkeypatch.setenv(PASS, '1')

        assert claude_hook_gate_shared_tmp_check('rm -rf /tmp/*', own=[], env=SHARED)['block'] is False


class TestTheFormat:
    def test_the_deny_reason_names_the_scratch_and_the_valve(self):
        verdict = claude_hook_gate_shared_tmp_check(INCIDENT, own=[CARD_TMP], env=SCRATCH)

        said = claude_hook_gate_shared_tmp_format(verdict)

        assert CARD_TMP in said
        assert PASS in said
        assert verdict['why'] in said

    def test_without_a_known_scratch_the_reason_shows_mktemp(self):
        said = claude_hook_gate_shared_tmp_format(
            claude_hook_gate_shared_tmp_check('rm -rf /tmp/*', own=[], env=SHARED))

        assert 'mktemp' in said


class TestTheHookAnswer:
    def test_the_incident_command_is_denied_with_a_reason(self):
        got = gate.claude_hook_gate_shared_tmp(
            {'tool_name': 'Bash', 'tool_input': {'command': INCIDENT}, 'session_id': 'session-x'})

        assert got['permissionDecision'] == 'deny'
        assert 'clacoto-tests-sandbox' in got['permissionDecisionReason']

    def test_an_ordinary_command_is_silent(self):
        got = gate.claude_hook_gate_shared_tmp(
            {'tool_name': 'Bash', 'tool_input': {'command': 'ls /tmp'}, 'session_id': 'session-x'})

        assert got == {}

    def test_a_delete_in_the_env_scratch_is_silent(self, monkeypatch):
        monkeypatch.setenv('TMPDIR', CARD_TMP)

        got = gate.claude_hook_gate_shared_tmp(
            {'tool_name': 'Bash', 'tool_input': {'command': f'rm -rf "$TMPDIR"/*'}})

        assert got == {}


class TestTheCard:
    def test_the_card_says_what_the_wiring_says(self):
        """The card must agree with the EVENTS table and the valve the gate reads."""
        assert gate.HOOK['event'] == 'PreToolUse'
        assert gate.HOOK['matcher'] == 'Bash'
        assert gate.HOOK['kind'] == 'gate'
        assert gate.HOOK['valve'] == gate.CLAUDE_GATE_SHARED_TMP_PASS


class TestTheShim:
    def test_the_pipe_in_the_answer_out(self):
        """The `__main__` shim answers on the pipe: a refusal is a stop on `stderr`, a pass is silence."""
        env = dict(os.environ)
        env.pop(PASS, None)

        held = subprocess.run([sys.executable, gate.__file__],
                              input=json.dumps({'tool_name': 'Bash', 'tool_input': {
                                  'command': INCIDENT}}),
                              capture_output=True, text=True, env=env)
        assert held.returncode == 2
        assert 'shared temp' in held.stderr

        quiet = subprocess.run([sys.executable, gate.__file__],
                               input=json.dumps({'tool_name': 'Bash', 'tool_input': {
                                   'command': 'ls /tmp'}}),
                               capture_output=True, text=True, env=env)
        assert quiet.returncode == 0
        assert quiet.stdout.strip() == ''

        mentioned = subprocess.run([sys.executable, gate.__file__],
                                   input=json.dumps({'tool_name': 'Bash', 'tool_input': {
                                       'command': 'echo rm -rf /tmp/*'}}),
                                   capture_output=True, text=True, env=env)
        assert mentioned.returncode == 0
        assert mentioned.stdout.strip() == ''


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """The checks are given their `env` explicitly; nothing of the owner's environment leaks in."""
    monkeypatch.delenv(PASS, raising=False)
    for key in ('TMPDIR', 'TEMP', 'TMP'):
        monkeypatch.delenv(key, raising=False)
