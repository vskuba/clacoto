"""
Tests of the "search first" checkpoint (`claude_hook_gate_find_first`).

The transcript — a real `.jsonl` in the temporary directory of the same shape Claude Code
writes: an `assistant` row with `message.content[].type == 'tool_use'`. The time — the row's stamp.
"""
import json
from datetime import datetime, timezone

import pytest

from claude_hook.gate import claude_hook_gate_find_first as gate
from claude_hook.gate.claude_hook_gate_find_first import (claude_hook_gate_find_first_check,
                                                      claude_hook_gate_find_first_format,
                                                      claude_hook_gate_find_first_kind)

NOW = 1_800_000_000.0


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
    """Giant rows: a screen frame in the transcript — a megabyte of base64 in one row."""
    chunk = 512 * 1024

    return [('Write', {'file_path': '/tmp/kadr.png', 'content': 'A' * chunk}, 900)
            for _ in range(max(1, nbytes // chunk))]


def _call(tool: str, given: dict, transcript: str) -> dict:
    return {'tool_name': tool, 'tool_input': given, 'transcript_path': transcript,
            'session_id': 's'}


@pytest.fixture(autouse=True)
def _no_valve(monkeypatch):
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_FIND_FIRST_PASS, raising=False)


EARLIER = [('Bash', {'command': 'ls'}, 30)]
SEARCHED = [('Bash', {'command': 'PYTHONPATH=clacoto python -m tool_.tool_find "database query"'}, 120)]


class TestWhatItWatches:
    @pytest.mark.parametrize('tool, given, kind', [
        ('Write', {'file_path': '/p/src/a.py'}, 'code'),
        ('Edit', {'file_path': '/p/bin/run.sh'}, 'code'),
        ('Write', {'file_path': '/p/docs/a.md'}, ''),
        ('Write', {'file_path': '/tmp/claude-1/scratchpad/t.py'}, ''),
        # ⚠⚠ The road the session of 02.12.2026 took: editing code through Bash.
        ('Bash', {'command': "python3 - <<'EOF'\np='src/dating/send.py'; s=open(p).read()\n"
                             "open(p,'w').write(s)\nEOF"}, 'code'),
        ('Bash', {'command': "sed -i 's/a/b/' src/x.py"}, 'code'),
        ('Bash', {'command': 'cat > tools/run.sh <<EOF\necho\nEOF'}, 'code'),
        ('Bash', {'command': 'ssh rhapsody-prod "docker exec dating_mysql mysql -e \'SELECT 1\'"'},
         'foreign machine'),
        ('Bash', {'command': 'gh run list -L 3'}, 'foreign machine'),
        # Reading and running code is not writing.
        ('Bash', {'command': '.venv/bin/python -m pytest tests/test_x.py -q'}, ''),
        ('Bash', {'command': 'cat src/x.py | head'}, ''),
        ('Bash', {'command': 'python run.py > out.txt'}, ''),
    ])
    def test_kind(self, tool, given, kind):
        assert claude_hook_gate_find_first_kind({'tool_name': tool, 'tool_input': given}) == kind


class TestItHoldsUntilSearched:
    def test_code_without_search_is_held(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is True
        assert 'tool_find' in claude_hook_gate_find_first_format(got)

    def test_second_try_is_still_held(self, tmp_path):
        """⚠⚠ Not "one time": the reminder here has already not worked."""
        data = _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER))

        assert claude_hook_gate_find_first_check(data, now=NOW)['block'] is True
        assert claude_hook_gate_find_first_check(data, now=NOW)['block'] is True

    def test_a_fresh_search_lets_it_through(self, tmp_path):
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, EARLIER + SEARCHED)),
            now=NOW)

        assert got['block'] is False

    @pytest.mark.parametrize('search', [
        ('Bash', {'command': 'cd /p && bin/project_ai find "log into prod"'}, 60),
        ('Bash', {'command': 'cd /p && cct find "log into prod"'}, 60),
        ('Bash', {'command': 'cct tool_.tool_find "log into prod"'}, 60),
        ('Bash', {'command': 'cd /var/www/app && bin/cai find "log into prod"'}, 60),
        ('Bash', {'command': 'cct find "log into prod"'}, 60),
        ('Bash', {'command': '/srv/app/cct find "log into prod"'}, 60),
        ('Bash', {'command': 'cd /p/proj && bin/proj find "log into prod"'}, 60),
        ('Skill', {'skill': 'py-modules-first'}, 60),
        ('Skill', {'skill': 'clacoto-first'}, 60),
    ])
    def test_project_search_and_skill_count(self, tmp_path, search):
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': 'gh run list'}, _transcript(tmp_path, [search])), now=NOW)

        assert got['block'] is False

    def test_an_old_search_does_not_count(self, tmp_path):
        old = [('Bash', {'command': 'python -m tool_.tool_find "x"'},
                gate.CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW + 60)]
        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, _transcript(tmp_path, old)), now=NOW)

        assert got['block'] is True


class TestTheHourIsNotByteLimited:
    """⚠⚠ Session 10.12.2026, 16:32: a search 38 minutes before the call did not fit into
    the 2 MB tail (the frame's base — a megabyte of base64 in a row), and the checkpoint declared
    the search not done. The promised hour is an hour, however many bytes lie in it."""

    def test_search_beyond_the_default_tail_is_still_seen(self, tmp_path):
        transcript = _transcript(tmp_path,
                                 [('Bash', {'command': 'project_ai/bin/project_ai find "publish the page"'}, 2280)]
                                 + _bulky(3 * 1024 * 1024))

        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': "sed -i 's/a/b/' src/app.py"}, transcript), now=NOW)

        assert got['block'] is False and got['why'] == 'a search already happened'

    def test_fat_transcript_without_search_is_still_held(self, tmp_path):
        """⚠ The tail grows not to loosen: without a search in the window the checkpoint holds even at 3 MB."""
        transcript = _transcript(tmp_path, _bulky(3 * 1024 * 1024)
                                 + [('Bash', {'command': 'ls'}, 60)])

        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, transcript), now=NOW)

        assert got['block'] is True

    def test_search_older_than_the_hour_is_not_rescued_by_growth(self, tmp_path):
        """The tail growth does not cancel the window: a search half an hour ago is accepted, two hours ago — not."""
        transcript = _transcript(tmp_path, _bulky(3 * 1024 * 1024)
                                 + [('Bash', {'command': 'tool_.tool_find "x"'},
                                     gate.CLAUDE_HOOK_GATE_FIND_FIRST_WINDOW + 600),
                                    ('Bash', {'command': 'ls'}, 60)])

        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, transcript), now=NOW)

        assert got['block'] is True

    def test_window_too_deep_to_read_releases(self, tmp_path, monkeypatch):
        """⚠ The edge of the window was not reached even at the tail's ceiling — the checkpoint releases:
        holding what it has not seen, it has no right to."""
        monkeypatch.setattr(gate, 'CLAUDE_HOOK_GATE_FIND_FIRST_TAIL_MAX', 2 * 1024 * 1024)
        transcript = _transcript(tmp_path, _bulky(4 * 1024 * 1024) + [('Bash', {'command': 'ls'}, 60)])

        got = claude_hook_gate_find_first_check(
            _call('Write', {'file_path': '/p/src/a.py'}, transcript), now=NOW)

        assert got['block'] is False and 'the window is not visible' in got['why']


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


class TestItNamesTheReadyTool:
    """If the checkpoint holds the way to a foreign machine — it is rude not to say what to replace it with."""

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
        """A dump is not a query: forcing a query replacement is wrong, the string stays generic."""
        got = claude_hook_gate_find_first_check(
            _call('Bash', {'command': 'docker exec db mysqldump main > dump.sql'},
                  _transcript(tmp_path, EARLIER)), now=NOW)

        assert got['block'] is True and got['instead'] == ''
