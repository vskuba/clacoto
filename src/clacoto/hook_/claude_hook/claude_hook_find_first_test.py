"""
Tests for the "search first" gate (`claude_hook_gate_find_first`).

The transcript is a real `.jsonl` in a temporary directory of the same shape that Claude
Code writes: an `assistant` line with `message.content[].type == 'tool_use'`. The time — a line stamp.
"""
import json
from datetime import datetime, timezone

import pytest

from clacoto.hook_.claude_hook.gate import claude_hook_gate_find_first as gate
from clacoto.hook_.claude_hook.gate.claude_hook_gate_find_first import (claude_hook_gate_find_first_check,
                                                      claude_hook_gate_find_first_format,
                                                      claude_hook_gate_find_first_kind)

NOW = 1_800_000_000.0


EARLIER = [('Bash', {'command': 'ls'}, 30)]
SEARCHED = [('Bash', {'command': 'PYTHONPATH=clacoto python -m clacoto.tool_.tool_find "query a database"'}, 120)]


class TestWhatItWatches:
    @pytest.mark.parametrize('tool, given, kind', [
        ('Write', {'file_path': '/p/src/a.py'}, 'code'),
        ('Edit', {'file_path': '/p/bin/run.sh'}, 'code'),
        ('Write', {'file_path': '/p/docs/a.md'}, ''),
        ('Write', {'file_path': '/tmp/claude-1/scratchpad/t.py'}, ''),
        # ⚠⚠ The road the session of 02.12.2026 took: editing code through Bash.
        ('Bash', {'command': "python3 - <<'EOF'\np='src/app/send.py'; s=open(p).read()\n"
                             "open(p,'w').write(s)\nEOF"}, 'code'),
        ('Bash', {'command': "sed -i 's/a/b/' src/x.py"}, 'code'),
        ('Bash', {'command': 'cat > tools/run.sh <<EOF\necho\nEOF'}, 'code'),
        ('Bash', {'command': 'ssh example-prod "docker exec app_mysql mysql -e \'SELECT 1\'"'},
         'a foreign machine'),
        ('Bash', {'command': 'gh run list -L 3'}, 'a foreign machine'),
        # Reading and running code — not a write.
        ('Bash', {'command': '.venv/bin/python -m pytest tests/test_x.py -q'}, ''),
        ('Bash', {'command': 'cat src/x.py | head'}, ''),
        ('Bash', {'command': 'python run.py > out.txt'}, ''),
    ])
    def test_kind(self, tool, given, kind):
        assert claude_hook_gate_find_first_kind({'tool_name': tool, 'tool_input': given}) == kind


class TestReadOnlyHeadsGoUnscanned:
    """Journal recon 2026-12-18: both real denies of 36 h were a `cd …` and a `pgrep …`
    whose arguments merely mentioned `ssh` — the whole-string scan judged the strings, not
    the acts, and each deny was paid off with a search nobody needed.

    """

    @pytest.mark.parametrize('command', [
        'cd /var/www/app && grep -c "ssh prod" deploy.conf',
        'pgrep -af "python|ssh" && ps aux | grep "ssh -N" | head',
        'cd /srv/app && cat logs/deploy.log',
        'git status && git log -1 && git diff HEAD~1',
        'FOO=bar ls -la',
    ])
    def test_a_look_with_ssh_inside_is_not_an_act(self, command):
        assert claude_hook_gate_find_first_kind(
            {'tool_name': 'Bash', 'tool_input': {'command': command}}) == ''

    @pytest.mark.parametrize('command, kind', [
        ('toy-board status --grep "ssh prod"', ''),
        ('toy-board run "ssh prod"', 'a foreign machine'),
        ('other-board status --grep "ssh prod"', 'a foreign machine'),
    ])
    def test_an_add_on_declares_the_looks_of_its_own_command(self, monkeypatch, command, kind):
        """The base names no command of an add-on: the words come from the registration."""
        monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions_cli_reads',
                            lambda: {'toy-board': ('status',)})
        assert claude_hook_gate_find_first_kind(
            {'tool_name': 'Bash', 'tool_input': {'command': command}}) == kind

    @pytest.mark.parametrize('command', [
        'ls; ssh prod uptime',
        "cat big.log | ssh host 'cat > x.py'",
        'grep x f.txt && python3 -c "open(\'a.py\',\'w\')"',
        'ps aux; tee src/app.py < /dev/null',
    ])
    def test_an_act_behind_a_read_only_head_is_still_named(self, command):
        """⚠ The skip forgives strings, never acts: one non-read-only head, or a write mark
        anywhere, and the full scan runs as before."""
        assert claude_hook_gate_find_first_kind(
            {'tool_name': 'Bash', 'tool_input': {'command': command}})


class TestItHoldsUntilSearched:
    def test_code_without_search_is_held(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is True
        assert 'tool_find' in claude_hook_gate_find_first_format(got)

    def test_second_try_is_still_held(self, tmp_path):
        """⚠⚠ Not "once": a reminder here has already failed."""
        data = _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER))

        assert claude_hook_gate_find_first_check(data, now=NOW)['block'] is True
        assert claude_hook_gate_find_first_check(data, now=NOW)['block'] is True

    def test_a_fresh_search_lets_it_through(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER + SEARCHED)),
            now=NOW)

        assert got['block'] is False

    @pytest.mark.parametrize('search', [
        ('Bash', {'command': 'cd /p && bin/project_ai find "log in to prod"'}, 60),
        ('Bash', {'command': 'cd /p && cct find "log in to prod"'}, 60),
        ('Bash', {'command': 'cct tool_.tool_find "log in to prod"'}, 60),
        ('Bash', {'command': 'cd /var/www/app && bin/app find "log in to prod"'}, 60),
        ('Bash', {'command': 'cct find "log in to prod"'}, 60),
        ('Bash', {'command': '/srv/app/cct find "log in to prod"'}, 60),
        ('Bash', {'command': 'cd /p/proj && bin/proj find "log in to prod"'}, 60),
        ('Skill', {'skill': 'py-modules-first'}, 60),
        ('Skill', {'skill': 'clacoto-first'}, 60),
    ])
    def test_project_search_and_skill_count(self, tmp_path, search):
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': 'gh run list'}, _transcript(tmp_path, [search])), now=NOW)

        assert got['block'] is False

    def test_an_old_search_does_not_count(self, tmp_path):
        old = [('Bash', {'command': 'python -m clacoto.tool_.tool_find "x"'},
                gate.CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW + 60)]
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, old)), now=NOW)

        assert got['block'] is True


class TestTheHourIsNotByteLimited:
    """⚠⚠ Session of 10.12.2026, 16:32: a search 38 minutes before the call did not fit the 2 MB tail
    (the frame basis is a megabyte of base64 in a line), and the gate declared the search not made.
    The promised hour is an hour, whatever bytes lie in it."""

    def test_search_beyond_the_default_tail_is_still_seen(self, tmp_path):
        transcript = _transcript(tmp_path,
                                 [('Bash', {'command': 'project_ai/bin/project_ai find "publish a page"'}, 2280)]
                                 + _bulky(3 * 1024 * 1024))

        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': "sed -i 's/a/b/' src/app.py"}, transcript), now=NOW)

        assert got['block'] is False and got['why'] == 'search happened'

    def test_fat_transcript_without_search_is_still_held(self, tmp_path):
        """⚠ The tail grows not to weaken: without a search in the window the gate holds even at 3 MB."""
        transcript = _transcript(tmp_path, _bulky(3 * 1024 * 1024)
                                 + [('Bash', {'command': 'ls'}, 60)])

        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, transcript), now=NOW)

        assert got['block'] is True

    def test_search_older_than_the_hour_is_not_rescued_by_growth(self, tmp_path):
        """Tail growth does not cancel the window: a search half an hour ago is accepted, a search two hours ago — not."""
        transcript = _transcript(tmp_path, _bulky(3 * 1024 * 1024)
                                 + [('Bash', {'command': 'clacoto.tool_.tool_find "x"'},
                                     gate.CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW + 600),
                                    ('Bash', {'command': 'ls'}, 60)])

        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, transcript), now=NOW)

        assert got['block'] is True

    def test_window_too_deep_to_read_releases(self, tmp_path, monkeypatch):
        """⚠ Even at the tail ceiling the window edge was not reached — the gate lets go: holding what
        it did not see, it has no right to."""
        monkeypatch.setattr(gate, 'CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_MAX', 2 * 1024 * 1024)
        transcript = _transcript(tmp_path, _bulky(4 * 1024 * 1024) + [('Bash', {'command': 'ls'}, 60)])

        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, transcript), now=NOW)

        assert got['block'] is False and 'window is not fully visible' in got['why']


class TestItNeverBreaksWork:
    def test_prose_passes(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/README.md'}, _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is False

    def test_no_transcript_passes(self):
        got = claude_hook_gate_find_first_check(
            {'tool_name': 'Write', 'tool_input': {'file_path': '/p/a.py'}}, now=NOW)

        assert got['block'] is False

    def test_valve_passes(self, tmp_path, monkeypatch):
        monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_FIND_FIRST_PASS, '1')
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is False

    def test_command_valve_passes_a_bash_call(self, tmp_path):
        """⚠ The prefix on the command itself: the hook's environment never sees it, the text does."""
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': f'{gate.CLAUDE_HOOK_GATE_FIND_FIRST_PASS}=1 '
                                      'ssh prod docker exec app mysql -e "SELECT 1"'},
                  _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is False
        assert gate.CLAUDE_HOOK_GATE_FIND_FIRST_PASS in got['why']


class TestItNamesTheReadyTool:
    """If the gate holds the road to a foreign machine — it is unkind not to say what to replace with."""

    def test_mysql_via_docker_shows_the_query_tool(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': 'docker exec app mysql -e "SELECT 1"'},
                  _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is True
        assert 'project_db "SELECT …" --env' in claude_hook_gate_find_first_format(got)

    def test_code_block_adds_no_replacement(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is True and got['instead'] == ''
        assert 'project_db' not in claude_hook_gate_find_first_format(got)

    def test_ops_without_ready_tool_stays_generic(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': 'gh run list -L 3'}, _transcript(tmp_path, EARLIER)),
            now=NOW)

        assert got['block'] is True and got['instead'] == ''
        assert 'tool_find' in claude_hook_gate_find_first_format(got)

    def test_mysqldump_takes_no_bait(self, tmp_path):
        """A dump is not a query: forcing a query substitution is wrong, the line stays generic."""
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': 'docker exec db mysqldump main > dump.sql'},
                  _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is True and got['instead'] == ''


def _stamp(ago_sec: float) -> str:
    return datetime.fromtimestamp(NOW - ago_sec, tz=timezone.utc).isoformat().replace('+00:00', 'Z')


def _transcript(tmp_path, calls: list) -> str:
    """A transcript from calls `(name, input, ago_sec)`."""
    path = tmp_path / 'session.jsonl'
    rows = [{'type': 'user', 'message': {'content': 'hello'}, 'timestamp': _stamp(9999)}]
    for name, given, ago in calls:
        rows.append({'type': 'assistant', 'timestamp': _stamp(ago),
                     'message': {'content': [{'type': 'tool_use', 'name': name, 'input': given}]}})
    path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n')

    return str(path)


def _bulky(nbytes: int) -> list:
    """Giant lines: a screen frame in the transcript is a megabyte of base64 in one line."""
    chunk = 512 * 1024

    return [('Write', {'file_path': '/tmp/kadr.png', 'content': 'A' * chunk}, 900)
            for _ in range(max(1, nbytes // chunk))]


def _call(tool: str, given: dict, transcript: str) -> dict:
    return {'tool_name': tool, 'tool_input': given, 'transcript_path': transcript,
            'session_id': 's'}


@pytest.fixture(autouse=True)
def _no_valve(monkeypatch):
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_FIND_FIRST_PASS, raising=False)
