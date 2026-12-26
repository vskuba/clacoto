"""
Tests of the stray-file gate (`claude_hook_gate_stray_file`).

The memory is pointed everywhere at `tmp_path`: the real `~/.cache/` is not touched.
The git questions run against a temp repo (`git init`, one tracked file, one ignore
rule); the global and system git config are switched off so a foreign excludes file
cannot turn a test target ignored. ImageMagick's `import` is stubbed: the suite must
not depend on what is installed on the machine.
"""
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate_stray_file as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate import CLAUDE_HOOK_GATE_SEEN_FOR
from clacoto.hook_.claude_hook.gate.claude_hook_gate_stray_file import (claude_hook_gate_stray_file_verdict,
                                                          claude_hook_gate_stray_file_format,
                                                          claude_hook_gate_stray_file_snapshot,
                                                          claude_hook_gate_stray_file_stop,
                                                          claude_hook_gate_stray_file_targets)

NOW = 1_800_000_000.0


@pytest.fixture
def repo():
    """A temp git repo: one tracked file, one ignore rule (`*.ign`), an empty subdir.

    ⚠ Outside /tmp (in /var/tmp): the gate exempts /tmp/** by design, so a repo under
    pytest's own tmp_path would make every target exempt and the block tests vacuous.
    """
    base = Path(tempfile.mkdtemp(prefix='stray_gate_repo_', dir='/var/tmp'))
    root = base / 'proj'
    root.mkdir()
    _git(root, 'init', '-q')
    (root / 'tracked.txt').write_text('x', encoding='utf-8')
    _git(root, 'add', 'tracked.txt')
    (root / '.gitignore').write_text('*.ign\n', encoding='utf-8')
    _git(root, 'add', '.gitignore')
    (root / 'sub').mkdir()

    yield root

    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture
def no_import(monkeypatch):
    """ImageMagick's `import` is absent: the import rule stays silent unless a test says otherwise."""
    monkeypatch.setattr(gate, '_import_is_imagemagick', lambda: False)


class TestTargetParsing:
    """The parser alone: no git, no memory — what the command would write and where."""

    @pytest.mark.parametrize('command, target', [
        ('echo hi > err', '/repo/err'),
        ('echo hi >> err2', '/repo/err2'),
        ('python -X importtime x.py 2> it.txt', '/repo/it.txt'),
        ('cmd &> both.log', '/repo/both.log'),
        ('cmd &>> both.log', '/repo/both.log'),
        ('echo x >out.txt', '/repo/out.txt'),
        ('cmd >| forced.txt', '/repo/forced.txt'),
        ('cmd >& both.txt', '/repo/both.txt'),
        ('cat a | tee log.txt', '/repo/log.txt'),
        ('cat a | tee -a log.txt', '/repo/log.txt'),
        ('curl -o page.html http://x', '/repo/page.html'),
        ('curl -opage.html http://x', '/repo/page.html'),
        ('curl --output page.html http://x', '/repo/page.html'),
        ('curl --output=page.html http://x', '/repo/page.html'),
        ('wget -O page.html http://x', '/repo/page.html'),
        ('wget --output-document=page.html http://x', '/repo/page.html'),
        ('pandoc a.md -o out.html', '/repo/out.html'),
        ('gs -sOutputFile=out.pdf in.pdf', '/repo/out.pdf'),
        ('gs -o out.pdf in.pdf', '/repo/out.pdf'),
        ('ffmpeg -y -i in.mp4 out.mp4', '/repo/out.mp4'),
        ('convert in.png out.png', '/repo/out.png'),
        ('magick in.png out.png', '/repo/out.png'),
        ('script typescript.log', '/repo/typescript.log'),
        ('script -c "ls" out.log', '/repo/out.log'),
        ('/usr/bin/curl -o page.html http://x', '/repo/page.html'),
    ])
    def test_output_forms(self, command, target):
        assert _targets(command) == [('output', target)]

    @pytest.mark.parametrize('command, target', [
        ('cd sub && echo x > f.txt', '/repo/sub/f.txt'),
        ('cd sub; cmd 2> e', '/repo/sub/e'),
        ('cd sub\ncmd > f', '/repo/sub/f'),
        ('pushd sub && cmd > f', '/repo/sub/f'),
        ('cd /elsewhere && cmd > f', '/elsewhere/f'),
        ('FOO=bar cd sub && cmd > f', '/repo/sub/f'),
        ('mkdir -p deep/dir && cmd > deep/dir/f.txt', '/repo/deep/dir/f.txt'),
        ('(cd sub && cmd > f)', '/repo/sub/f'),
        ('cd sub && cd .. && cmd > f', '/repo/f'),
    ])
    def test_cd_prefix_moves_the_effective_directory(self, command, target):
        assert _targets(command) == [('output', target)]

    @pytest.mark.parametrize('command', [
        'ls',
        'python -c "import os"',
        'echo "a > b"',
        "echo 'a > b'",
        'cmd 2>&1',
        'cmd >&2',
        'diff <(sort a) <(sort b)',
        'tee < in.txt',
        'echo unclosed " quote > f',
        'cat <<EOF\n> not_a_target\nEOF',
        "cat <<'EOF'\n> not_a_target\nEOF",
        'cat <<< "a > b"',
        'echo x > $UNSET_VAR_ZZ9/f.txt',
        'echo x > `echo dyn`.txt',
    ])
    def test_nothing_to_judge(self, command):
        assert _targets(command) == []

    def test_heredoc_redirect_on_the_operator_line_still_counts(self):
        assert _targets('cat <<EOF > real.txt\n> not_a_target\nEOF') == [('output', '/repo/real.txt')]

    def test_input_redirect_word_is_not_an_argument(self):
        assert _targets('convert < in.png out.png') == [('output', '/repo/out.png')]

    def test_fd_prefix_is_not_an_argument(self):
        assert _targets('tee 2> f') == [('output', '/repo/f')]

    def test_same_target_twice_is_one_episode(self):
        assert _targets('cmd > f 2> f') == [('output', '/repo/f')]

    def test_env_and_tilde_expand(self, monkeypatch, tmp_path):
        monkeypatch.setenv('TMPDIR', str(tmp_path))
        assert _targets('echo x > $TMPDIR/t.txt') == [('output', str(tmp_path / 't.txt'))]
        assert _targets('echo x > ~/up.txt') == [('output', str(Path.home() / 'up.txt'))]

    @pytest.mark.parametrize('command, cwd', [
        ('import tool_', '/repo'),
        ('FOO=bar import tool_', '/repo'),
        ('cd sub && import shot.png', '/repo/sub'),
        ('ls; import shot.png', '/repo'),
    ])
    def test_import_in_command_position(self, command, cwd):
        assert _targets(command) == [('import', cwd)]

    @pytest.mark.parametrize('command', ['python -c "import os"', 'echo import', 'grep import f.py'])
    def test_import_not_in_command_position_is_not_the_rule(self, command):
        assert _targets(command) == []


class TestWhatIsStray:
    def test_untracked_target_in_the_repo_is_cancelled(self, repo, tmp_path, no_import):
        got = _check('echo x > err.txt', repo, tmp_path)

        assert got['block'] is True
        assert got['found'][0]['target'] == str(repo / 'err.txt')

    def test_tracked_target_passes(self, repo, tmp_path, no_import):
        got = _check('echo x > tracked.txt', repo, tmp_path)

        assert got['block'] is False

    def test_ignored_target_passes(self, repo, tmp_path, no_import):
        assert _check('echo x > debug.ign', repo, tmp_path)['block'] is False

    @pytest.mark.parametrize('target', ['.clacoto/report/run.md', 'project_ai/report/run.md'])
    def test_artifact_dirs_pass(self, repo, tmp_path, no_import, target):
        assert _check(f'echo x > {target}', repo, tmp_path)['block'] is False

    @pytest.mark.parametrize('target', ['/tmp/probe.txt', '/dev/null', '/dev/stdout', '/dev/stderr'])
    def test_temp_and_device_pass(self, repo, tmp_path, no_import, target):
        assert _check(f'echo x > {target}', repo, tmp_path)['block'] is False

    def test_tmpdir_passes(self, repo, tmp_path, monkeypatch, no_import):
        monkeypatch.setenv('TMPDIR', str(tmp_path / 'scratch'))
        assert _check(f'echo x > {tmp_path}/scratch/probe.txt', repo, tmp_path)['block'] is False

    def test_outside_a_git_repo_passes(self, tmp_path, no_import):
        plain = tmp_path / 'plain'
        plain.mkdir()
        assert _check('echo x > f.txt', plain, tmp_path)['block'] is False

    def test_absolute_target_inside_the_repo_is_cancelled(self, repo, tmp_path, no_import):
        got = _check(f'echo x > {repo}/err.txt', tmp_path, tmp_path)

        assert got['block'] is True

    def test_cd_into_subdir_resolves_against_it(self, repo, tmp_path, no_import):
        got = _check('cd sub && echo x > f.txt', repo, tmp_path)

        assert got['block'] is True
        assert got['found'][0]['target'] == str(repo / 'sub' / 'f.txt')

    def test_no_targets_passes_without_git(self, repo, tmp_path, no_import):
        got = _check('ls', repo, tmp_path)

        assert got['block'] is False
        assert got['why'] == 'no output targets'

    def test_valve_passes(self, repo, tmp_path, monkeypatch, no_import):
        monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS, '1')
        got = _check('echo x > err.txt', repo, tmp_path)

        assert got['block'] is False
        assert gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS in got['why']

    def test_command_valve_passes(self, repo, tmp_path, no_import):
        """⚠ The prefix on the command itself: the hook's environment never sees it, the text does."""
        got = _check(f'{gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS}=1 echo x > err.txt', repo, tmp_path)

        assert got['block'] is False
        assert gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS in got['why']


class TestItHoldsOnlyOnce:
    def test_second_identical_attempt_passes(self, repo, tmp_path, no_import):
        assert _check('echo x > err.txt', repo, tmp_path)['block'] is True
        again = _check('echo x > err.txt', repo, tmp_path)

        assert again['block'] is False
        assert again['why'] == 'targets are exempt or already shown'

    def test_another_target_is_cancelled_again(self, repo, tmp_path, no_import):
        assert _check('echo x > err.txt', repo, tmp_path)['block'] is True
        assert _check('echo x > err2.txt', repo, tmp_path)['block'] is True

    def test_memory_expires_after_a_day(self, repo, tmp_path, no_import):
        assert _check('echo x > err.txt', repo, tmp_path)['block'] is True
        later = NOW + CLAUDE_HOOK_GATE_SEEN_FOR + 60
        assert _check('echo x > err.txt', repo, tmp_path, now=later)['block'] is True

    def test_episode_closes_when_the_target_turns_tracked(self, repo, tmp_path, no_import):
        """The file became a project file — the episode is dropped, not kept by budget."""
        assert _check('echo x > err.txt', repo, tmp_path)['block'] is True
        (repo / 'err.txt').write_text('x', encoding='utf-8')
        _git(repo, 'add', 'err.txt')

        assert _check('echo x > err.txt', repo, tmp_path)['block'] is False
        assert json.loads(_seen(tmp_path).read_text(encoding='utf-8')) == {}

        _git(repo, 'rm', '--cached', '-q', 'err.txt')
        assert _check('echo x > err.txt', repo, tmp_path)['block'] is True

    def test_import_is_cancelled_once_too(self, repo, tmp_path, monkeypatch):
        monkeypatch.setattr(gate, '_import_is_imagemagick', lambda: True)

        assert _check('import tool_', repo, tmp_path)['block'] is True
        assert _check('import tool_', repo, tmp_path)['block'] is False


class TestImportRule:
    def test_imagemagick_import_is_cancelled_with_the_explanation(self, repo, tmp_path, monkeypatch):
        monkeypatch.setattr(gate, '_import_is_imagemagick', lambda: True)
        got = _check('import tool_', repo, tmp_path)
        said = claude_hook_gate_stray_file_format(got)

        assert got['block'] is True
        assert 'ImageMagick' in said
        assert "python -c 'import" in said

    def test_a_foreign_import_is_not_ours(self, repo, tmp_path, no_import):
        assert _check('import tool_', repo, tmp_path)['block'] is False

    def test_no_import_on_path(self, monkeypatch):
        monkeypatch.setattr(gate.shutil, 'which', lambda name: None)

        assert gate._import_is_imagemagick() is False

    @pytest.mark.parametrize('version, expected', [
        ('Version: ImageMagick 6.9.11', True),
        ('some other import tool 1.0', False),
    ])
    def test_the_probe_is_evidence_based(self, monkeypatch, version, expected):
        monkeypatch.setattr(gate.shutil, 'which', lambda name: '/usr/bin/import')
        monkeypatch.setattr(gate.subprocess, 'run',
                            lambda *a, **k: subprocess.CompletedProcess(a, 0, version, ''))

        assert gate._import_is_imagemagick() is expected


class TestWhatItSays:
    def test_silent_when_passing(self):
        assert claude_hook_gate_stray_file_format({'block': False, 'found': []}) == ''

    def test_names_the_target_and_the_temp_way_out(self):
        said = claude_hook_gate_stray_file_format(
            {'block': True, 'found': [{'kind': 'output', 'key': '/p/err', 'target': '/p/err'}]})

        assert 'stray-file gate' in said
        assert '/p/err' in said
        assert '/tmp/err' in said
        assert 'Retrying the same command passes' in said
        assert gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS in said

    def test_scratch_dir_from_the_env_is_suggested(self, monkeypatch):
        monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_STRAY_FILE_SCRATCH_ENV, '/tmp/claude-1000/s/scratchpad')
        said = claude_hook_gate_stray_file_format(
            {'block': True, 'found': [{'kind': 'output', 'key': '/p/err', 'target': '/p/err'}]})

        assert '/tmp/claude-1000/s/scratchpad/err' in said


class TestStopBackstop:
    def test_new_file_is_named_once(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        (repo / 'err.txt').write_text('x', encoding='utf-8')

        said = self._stop(repo, tmp_path)

        assert said['fresh'] == ['err.txt']
        assert self._stop(repo, tmp_path) == {}          # the second stop releases the turn

    def test_no_baseline_takes_one_and_stays_silent(self, repo, tmp_path, no_import):
        (repo / 'err.txt').write_text('x', encoding='utf-8')

        assert self._stop(repo, tmp_path) == {}          # cannot judge what was not seen

        (repo / 'err2.txt').write_text('x', encoding='utf-8')
        assert self._stop(repo, tmp_path)['fresh'] == ['err2.txt']  # from now on the baseline exists
        # a day later the baseline rotted: retaken silently, nothing is named
        assert self._stop(repo, tmp_path, now=NOW + CLAUDE_HOOK_GATE_SEEN_FOR + 60) == {}

    def test_nothing_new_is_silent(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)

        assert self._stop(repo, tmp_path) == {}

    def test_ignored_new_file_is_silent(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        (repo / 'debug.ign').write_text('x', encoding='utf-8')

        assert self._stop(repo, tmp_path) == {}

    def test_artifact_new_file_is_silent(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        (repo / '.clacoto' / 'report').mkdir(parents=True)
        (repo / '.clacoto' / 'report' / 'run.md').write_text('x', encoding='utf-8')

        assert self._stop(repo, tmp_path) == {}

    def test_stop_hook_active_releases_the_turn(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        (repo / 'err.txt').write_text('x', encoding='utf-8')

        assert self._stop(repo, tmp_path, stop_hook_active=True) == {}

    def test_valve_silences_the_reminder(self, repo, tmp_path, monkeypatch, no_import):
        self._snapshot(repo, tmp_path)
        (repo / 'err.txt').write_text('x', encoding='utf-8')
        monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS, '1')

        assert self._stop(repo, tmp_path) == {}

    def test_outside_a_git_repo_is_silent(self, tmp_path, no_import):
        plain = tmp_path / 'plain'
        plain.mkdir()
        (plain / 'f.txt').write_text('x', encoding='utf-8')

        assert self._stop(plain, tmp_path) == {}

    def test_no_session_id_is_silent(self, repo, tmp_path, no_import):
        data = {'cwd': str(repo), 'hook_event_name': 'Stop'}

        assert claude_hook_gate_stray_file_stop(data, seen_path=_seen(tmp_path)) == {}

    def test_cleaned_litter_closes_the_episode(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        (repo / 'err.txt').write_text('x', encoding='utf-8')
        assert self._stop(repo, tmp_path) != {}

        (repo / 'err.txt').unlink()
        assert self._stop(repo, tmp_path) == {}

        (repo / 'err2.txt').write_text('x', encoding='utf-8')
        assert self._stop(repo, tmp_path)['fresh'] == ['err2.txt']  # a new episode is named again

    def test_snapshot_is_taken_only_at_the_first_prompt(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        (repo / 'err.txt').write_text('x', encoding='utf-8')
        self._snapshot(repo, tmp_path)                   # the second prompt must not move the baseline

        assert self._stop(repo, tmp_path)['fresh'] == ['err.txt']

    def test_long_list_is_cut_with_a_count(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)

        for i in range(gate.CLAUDE_HOOK_GATE_STRAY_FILE_LIST + 5):
            (repo / f'f{i}.txt').write_text('x', encoding='utf-8')

        said = self._stop(repo, tmp_path)

        assert '… and 5 more' in gate.claude_hook_gate_stray_file_stop_format(said)

    def test_another_repo_retakes_the_baseline(self, repo, tmp_path, no_import):
        self._snapshot(repo, tmp_path)
        other = tmp_path / 'other'
        other.mkdir()
        _git(other, 'init', '-q')
        (other / 'f.txt').write_text('x', encoding='utf-8')

        assert self._stop(other, tmp_path) == {}

    def _data(self, repo, **extra):
        return {'session_id': 's1', 'cwd': str(repo), 'hook_event_name': 'Stop', **extra}

    def _stop(self, repo, tmp_path, now=NOW, **extra):
        return claude_hook_gate_stray_file_stop(self._data(repo, **extra),
                                                seen_path=_seen(tmp_path), now=now)

    def _snapshot(self, repo, tmp_path, now=NOW):
        claude_hook_gate_stray_file_snapshot(self._data(repo), seen_path=_seen(tmp_path), now=now)


class TestHookView:
    """The stem function — what the harness calls; the default memory is in tmp too."""

    def test_event_warns_once_then_passes(self, repo, no_import):
        data = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                'tool_input': {'command': 'echo x > err.txt'}, 'cwd': str(repo)}
        answer = gate.claude_hook_gate_stray_file(data)

        assert answer['permissionDecision'] == 'deny'
        assert 'stray-file gate' in answer['permissionDecisionReason']
        assert gate.claude_hook_gate_stray_file(data) == {}

    def test_broken_event_stays_silent(self):
        """No command, no keys, not even a dict — the answer is empty, never a crash."""
        assert gate.claude_hook_gate_stray_file({}) == {}
        assert gate.claude_hook_gate_stray_file(None) == {}

    def test_prompt_event_takes_the_baseline(self, repo, no_import):
        payload = {'hook_event_name': 'UserPromptSubmit', 'session_id': 's1', 'cwd': str(repo)}

        assert gate.claude_hook_gate_stray_file(payload) == {}
        (repo / 'err.txt').write_text('x', encoding='utf-8')

        stop = {'hook_event_name': 'Stop', 'session_id': 's1', 'cwd': str(repo)}
        answer = gate.claude_hook_gate_stray_file(stop)
        assert answer['decision'] == 'block' and 'err.txt' in answer['reason']
        assert gate.claude_hook_gate_stray_file(stop) == {}

    def test_other_tool_passes(self, repo, no_import):
        payload = {'tool_name': 'Read', 'tool_input': {'file_path': 'x'}, 'cwd': str(repo)}

        assert gate.claude_hook_gate_stray_file(payload) == {}

    def test_the_card_says_what_the_wiring_says(self):
        """The card must agree with hooks.json and the valve the gate reads."""
        assert gate.HOOK['event'] == 'PreToolUse'
        assert gate.HOOK['matcher'] == 'Bash'
        assert gate.HOOK['kind'] == 'gate'
        assert gate.HOOK['valve'] == gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS

    @pytest.fixture(autouse=True)
    def _seen_in_tmp(self, tmp_path, monkeypatch):
        monkeypatch.setattr(gate, 'CLAUDE_HOOK_GATE_STRAY_FILE_SEEN', _seen(tmp_path))


class TestDynamicCwd:
    """A `cd` whose target the gate can name moves the directory; one it cannot — nothing is judgeable.

    A fixture from the real-command check: a `cd $WT` into a scratch work tree was resolved
    against a literal `…/$WT` inside the repo and cancelled a committed migration write.
    """

    @pytest.fixture
    def far_home(self, monkeypatch):
        """A HOME outside /tmp: a target landing there proves the directory was followed."""
        base = Path(tempfile.mkdtemp(prefix='stray_gate_home_', dir='/var/tmp'))

        monkeypatch.setenv('HOME', str(base))
        monkeypatch.setenv('USERPROFILE', str(base))

        yield base

        shutil.rmtree(base, ignore_errors=True)

    def test_cd_expands_an_environment_variable(self, monkeypatch):
        monkeypatch.setenv('STRAY_WT_DIR', '/srv/elsewhere')

        assert _targets('cd $STRAY_WT_DIR && cmd > out') == [('output', '/srv/elsewhere/out')]
        assert _targets('cd ${STRAY_WT_DIR} && cmd > out') == [('output', '/srv/elsewhere/out')]

    def test_cd_expands_the_tilde(self, far_home):
        assert _targets('cd ~/work && cmd > out') == [('output', str(far_home / 'work' / 'out'))]

    @pytest.mark.parametrize('command', ['cd && cmd > out', 'cd "" && cmd > out'])
    def test_cd_alone_goes_home(self, far_home, command):
        assert _targets(command) == [('output', str(far_home / 'out'))]

    @pytest.mark.parametrize('command', [
        'cd $STRAY_UNSET_VAR_ZZ9 && cmd > out',
        'cd $(mktemp -d) && cmd > out',
        'cd `mktemp -d` && cmd > out',
        'WT=/srv/scratch/wt && cd $WT && cmd > out',        # set inside the command: invisible to the hook
    ])
    def test_unresolvable_cd_exempts_relative_targets(self, command):
        assert _targets(command) == []

    def test_unresolvable_cd_still_judges_absolute_targets(self):
        assert _targets('cd $STRAY_UNSET_VAR_ZZ9 && cmd > /abs/place/x.txt') == \
               [('output', '/abs/place/x.txt')]

    def test_a_later_resolvable_cd_restores_judgement(self, monkeypatch):
        monkeypatch.setenv('STRAY_WT_DIR', '/repo/sub')          # absolute: known even after a lost cwd

        assert _targets('cd $STRAY_UNSET_VAR_ZZ9 && cd $STRAY_WT_DIR && cmd > out') == \
               [('output', '/repo/sub/out')]
        assert _targets('cd sub && cd $STRAY_UNSET_VAR_ZZ9 && cmd > out') == []

    def test_cd_into_the_repo_by_variable_cancels_in_the_right_directory(self, repo, tmp_path,
                                                                         monkeypatch, no_import):
        monkeypatch.setenv('STRAY_WT_DIR', str(repo / 'sub'))
        got = _check('cd $STRAY_WT_DIR && echo x > f.txt', repo, tmp_path)

        assert got['block'] is True
        assert got['found'][0]['target'] == str(repo / 'sub' / 'f.txt')

    def test_worktree_scratch_via_an_in_command_variable_passes(self, repo, tmp_path, no_import):
        """The check's fixture (neutral names): the migration landed in a /tmp work tree, not the repo."""
        wt = '/tmp/claude-sess/scratchpad/accounts-branch'
        command = (f'cd {repo} && WT={wt} && git worktree add -q -b feature/ticket-2209-flag $WT '
                   f'origin/master && cd $WT && '
                   f"sed -e 's/Version1/Version2/' src/Migrations/Version1.php > "
                   f'src/Migrations/Version2.php && git diff')

        assert _check(command, repo, tmp_path)['block'] is False

    def test_the_hook_home_is_never_touched(self, repo, tmp_path, no_import, monkeypatch):
        fake_home = Path(tempfile.mkdtemp(prefix='stray_gate_home_', dir='/var/tmp'))
        monkeypatch.setenv('HOME', str(fake_home))
        monkeypatch.setenv('USERPROFILE', str(fake_home))

        assert _check('echo x > err.txt', repo, tmp_path)['block'] is True
        assert not (fake_home / '.claude').exists()
        assert not (fake_home / '.cache').exists()
        assert (tmp_path / 'seen.json').exists()

        shutil.rmtree(fake_home, ignore_errors=True)

    def test_import_after_an_unresolvable_cd_keeps_a_stable_key(self):
        assert _targets('cd $STRAY_UNSET_VAR_ZZ9 && import shot.png') == [('import', '')]


class TestPlaceholderTemplates:
    """Doc templates are not paths: `cct tool <ref> --flag x` must not look like a redirect.

    Tokenized as written, `<ref>` splits into a `<` input and a `>` output operator, and the
    next word (`--title`, `.json`, a stray `<`) becomes a phantom stray file in the project.
    """

    @pytest.mark.parametrize('command', [
        "cct provider_exchange <ref> --title 'check status' --last 3",
        'cct provider_exchange <ref> --shot /tmp/exchange.png',
        'cct logs rollout stage <serviceName> --json',
        'cct sentry_ rollout deposit --after <deployed_at> --window 1h',
        'cct dashboard_shot --env stage --brand ACME --page deposits --open-tx <uuid> '
        '--tab request-log --out /tmp/tx.png',
        'cct dashboard_tx <uuid> --env stage',
        'cct logs tx <uuid|external_id> --env stage --from now-7d',
        'cct brand-api refund --account ACME --env stage --deposit-tx <deposit uuid> '
        '--amount 100 --provider-uuid <clearer uuid>',
        'cct dashboard_snapshot diff ~/.cache/app/snapshots/<file>.json',
        'cct dashboard_snapshot restore ~/.cache/app/snapshots/<file>.json --apply',
        'cct dash-gql apm settings --account ACME --uuid <apm> --processor acme-payments '
        '--settings API_TOKEN=...',
        'cct dash-gql refund-provider create --account ACME --payment-provider-info '
        '<uuid of the form> --deposit-provider <clearer>',
        'cct crypto-callback --env stage --apm <apm uuid> --order <order uuid> --status '
        'confirming --currency usdt20 --amount 9699.4 --cid 3610011',
        'cct rabbit_dlq purge stage <vhost> <q_dl> --expect N --yes   # drain N, without --yes a preview',
        'cct rabbit_dlq resend stage apm <q_dl> --limit 5 --yes',
        'cct report_spec TICKET-1700 "Author Name" <tx> <tx> --provider "[ACME] Pay" '
        '--out /tmp/rep/spec.json',
        'cct <module> [arguments]',
    ])
    def test_doc_template_gives_no_targets(self, command):
        assert _targets(command) == []

    @pytest.mark.parametrize('command', [
        'cmd > <out.json>',
        'cmd >> {file}',
        'cmd 2> <err.log>',
    ])
    def test_a_placeholder_as_the_target_itself_is_no_target(self, command):
        assert _targets(command) == []

    def test_the_true_positive_survives_the_placeholder_neutralization(self):
        """`cct logs tx <uuid> … --json > trace.json` — the redirect is real and still litter."""
        assert _targets('cct logs tx <uuid> --env prod --json > trace.json') == \
               [('output', '/repo/trace.json')]

    def test_the_doc_true_positive_cancels_once_then_passes(self, repo, tmp_path, no_import):
        command = 'cct logs tx 42eff45a-0000-0000-0000-000000000000 --env prod --json > trace.json'

        assert _check(command, repo, tmp_path)['block'] is True
        assert _check(command, repo, tmp_path)['block'] is False
        assert _check(command.replace('> trace.json', '> /tmp/trace.json'), repo, tmp_path)['block'] is False

    def test_spaced_redirects_around_a_placeholder_still_count(self):
        assert _targets('cmd < input.txt > out.txt') == [('output', '/repo/out.txt')]
        assert _targets('cct tool <ref> --out x > out.txt') == [('output', '/repo/out.txt')]

    def test_a_heredoc_line_with_a_redirect_is_not_a_placeholder(self):
        assert _targets('cat <<EOF > real.txt\n<placeholder> in the body\nEOF') == \
               [('output', '/repo/real.txt')]

    def test_the_adjacent_redirect_pair_is_the_known_miss(self):
        """`sort <old>new` is byte-identical to a placeholder pair — the documented trade-off."""
        assert _targets('sort <old>new') == []


class TestJournalFacts:
    """The gate's own facts to the unified journal: the cancel, the baseline, the reminder.

    The dispatcher journals *that* this gate denied (kind `gate.decision`); these rows say
    what only the gate can see — the targets themselves. Paths and counts: the command text
    that produced them never lands here.
    """

    def test_the_cancel_names_its_targets(self, repo, tmp_path, no_import, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))

        verdict = _check('echo x > err.txt && cat err.txt', repo, tmp_path)

        assert verdict['block']
        events = _journal_rows(journal)

        assert len(events) == 1 and events[0]['kind'] == 'gate.stray_file'
        assert events[0]['payload']['fact'] == 'cancel_once'
        assert events[0]['payload']['files'] == [str(repo / 'err.txt')]
        assert events[0]['payload']['n'] == 1
        assert 'echo' not in journal.read_text(encoding='utf-8')     # the command stays out

    def test_the_baseline_counts_the_unseen(self, repo, tmp_path, no_import, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
        (repo / 'already.txt').write_text('x', encoding='utf-8')

        claude_hook_gate_stray_file_snapshot(self._data(repo), seen_path=_seen(tmp_path), now=NOW)

        events = _journal_rows(journal)

        assert len(events) == 1 and events[0]['kind'] == 'gate.stray_file'
        assert events[0]['payload']['fact'] == 'baseline'
        assert events[0]['payload']['root'] == str(repo)
        assert events[0]['payload']['n'] == 1                          # `already.txt` was not seen

    def test_the_reminder_names_the_fresh_files(self, repo, tmp_path, no_import, monkeypatch):
        journal = tmp_path / 'events.jsonl'
        monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
        claude_hook_gate_stray_file_snapshot(self._data(repo), seen_path=_seen(tmp_path), now=NOW)
        (repo / 'err.txt').write_text('x', encoding='utf-8')

        said = claude_hook_gate_stray_file_stop(self._data(repo, name='Stop'),
                                                seen_path=_seen(tmp_path), now=NOW)

        assert said['fresh'] == ['err.txt']
        facts = [one for one in _journal_rows(journal) if one['payload']['fact'] == 'reminder']

        assert len(facts) == 1
        assert facts[0]['payload']['files'] == ['err.txt']           # the reminder names, the fact records
        assert facts[0]['payload']['root'] == str(repo)

        again = claude_hook_gate_stray_file_stop(self._data(repo, name='Stop'),
                                                 seen_path=_seen(tmp_path), now=NOW)

        assert again == {}                                             # the second stop adds no fact

    @staticmethod
    def _data(repo, name='UserPromptSubmit'):
        return {'session_id': 's1', 'cwd': str(repo), 'hook_event_name': name}


# ————— private fixtures and helpers: below all public ones (rule/code_layout.md, §1) —————


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """No valve, no foreign memory place, no scratch suggestion, no foreign git config."""
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_STRAY_FILE_PASS, raising=False)
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_STRAY_FILE_SCRATCH_ENV, raising=False)
    monkeypatch.delenv('CLAUDE_GATE_SPOT_DIR', raising=False)
    monkeypatch.delenv('TMPDIR', raising=False)
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', '/dev/null')
    monkeypatch.setenv('GIT_CONFIG_SYSTEM', '/dev/null')


def _git(root, *args):
    """One git command in the temp repo; a failure is a test failure, not a silent pass."""
    subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True)


def _seen(tmp_path) -> Path:
    return tmp_path / 'seen.json'


def _check(command, cwd, tmp_path, now=NOW) -> dict:
    return claude_hook_gate_stray_file_verdict(command, str(cwd), seen_path=_seen(tmp_path), now=now)


def _journal_rows(path) -> list:
    """The journal file's events, in order; [] when nothing was written."""
    if not path.is_file():
        return []

    return [json.loads(one) for one in path.read_text(encoding='utf-8').splitlines() if one]


def _targets(command, cwd='/repo') -> list:
    return [(one['kind'], one.get('target') or one.get('cwd'))
            for one in claude_hook_gate_stray_file_targets(command, cwd)]
