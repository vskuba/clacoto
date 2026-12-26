"""One end-to-end test of the whole tool loop in a sandbox with a fake clock and subagents.

Search: end-to-end tool loop test, base clacoto loop e2e, fake subagent retro flow.

The test drives the real entry points: `bin/cct`, the core PreToolUse/PostToolUse retro hooks, the
retro OUT/IN contract, the outcome-memory capture hooks, the Stop creation hook and the stats model.
Only the model encoder (the test model guard's deterministic fake), the clock and the subagents are
fake; no real model is ever named.
"""
import calendar
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

WORKTREE = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
TMP_ROOT = os.environ.get('TMPDIR') or '/tmp'


DAY1 = calendar.timegm((2026, 12, 20, 10, 0, 0, 0, 0, 0))
DAY2 = calendar.timegm((2026, 12, 21, 9, 0, 0, 0, 0, 0))
DAY3 = calendar.timegm((2026, 12, 22, 9, 0, 0, 0, 0, 0))


class Sandbox:
    """One temporary home, project and PATH for the whole flow."""

    def __init__(self, root):
        self.root = root
        self.home = root / 'home'
        self.project = root / 'acme'
        self.bin_dir = root / 'bin'
        self.clock_dir = root / 'clock'
        self.scripts = root / 'scripts'
        self.cache_dir = root / 'cache'
        self.answer = root / 'answer.txt'
        self.tool_agent = self.scripts / 'fake_tool_agent.py'
        self.fakeagent = self.bin_dir / 'fakeagent'
        self.usage_file = root / 'usage.jsonl'
        self.journal_file = root / 'events.jsonl'
        self.settings_file = root / 'settings.json'
        for folder in (self.home, self.project / '.clacoto' / 'tools' / 'demo_',
                       self.bin_dir, self.clock_dir, self.scripts, self.cache_dir):
            folder.mkdir(parents=True, exist_ok=True)
        self.write_clock()
        self.write_fakeagent()
        self.write_tool_agent()
        self.write_demo_tool()
        self.init_git()

    def write_clock(self):
        (self.clock_dir / 'sitecustomize.py').write_text(
            '"""Fake clock for the loop end-to-end subprocesses."""\n'
            'import os\n'
            'import time\n'
            '_raw = os.environ.get("CLACOTO_E2E_NOW")\n'
            'if _raw:\n'
            '    _now = float(_raw)\n'
            '    time.time = lambda: _now\n'
            '    time.time_ns = lambda: int(_now * 1_000_000_000)\n'
            'try:\n'
            '    from clacoto_tools.config_.config_setting import ConfigSetting, config_setting_register\n'
            '    from clacoto.settings_.settings import settings_registration\n'
            '    rows = [ConfigSetting.from_dict(row) for row in\n'
            '            settings_registration()["settings"]]\n'
            '    config_setting_register(rows)\n'
            'except Exception:\n'
            '    pass\n',
            encoding='utf-8')

    def write_fakeagent(self):
        self.fakeagent.write_text(
            '#!/bin/sh\n'
            'set -eu\n'
            'if [ -z "${CLACOTO_RETRO_OUT:-}" ]; then\n'
            '  echo "fakeagent: CLACOTO_RETRO_OUT is missing" >&2\n'
            '  exit 2\n'
            'fi\n'
            'case "$CLACOTO_RETRO_OUT" in\n'
            '  *RETROSPECTIVE*searched_not_found*) ;;\n'
            '  *) echo "fakeagent: the retro contract did not reach the task" >&2; exit 2 ;;\n'
            'esac\n'
            'cat "$CLACOTO_E2E_SANDBOX/answer.txt"\n',
            encoding='utf-8')
        self.fakeagent.chmod(0o755)

    def write_tool_agent(self):
        self.tool_agent.write_text(
            '"""A fake subagent that turns the ready task into a real project or universal tool."""\n'
            'import os\n'
            'import re\n'
            'import subprocess\n'
            'import sys\n'
            'from pathlib import Path\n'
            'import time\n'
            '\n'
            'root = Path.cwd()\n'
            'task = sys.stdin.read()\n'
            'place = name = ""\n'
            'for line in task.splitlines():\n'
            '    if line.startswith("Suggested place:"):\n'
            '        place = line.split(":", 1)[1].strip()\n'
            '    elif line.startswith("Suggested name:"):\n'
            '        name = line.split(":", 1)[1].strip()\n'
            'if not name or not re.fullmatch(r"[a-z][a-z0-9_]*", name):\n'
            '    raise SystemExit(f"bad tool name: {name!r}")\n'
            'if not (place.startswith(".clacoto/tools/") or place.startswith("src/clacoto/")) or not place.endswith(".py"):\n'
            '    raise SystemExit(f"bad tool place: {place!r}")\n'
            'target = root / place\n'
            'if target.stem != name:\n'
            '    raise SystemExit(f"place stem does not match the tool name: {place!r} vs {name!r}")\n'
            'target.parent.mkdir(parents=True, exist_ok=True)\n'
            'target.write_text(\n'
            '    f\'"""Grommet saddle tally — count grommets on a saddle.\\n\'\n'
            '    f\'\\n\'\n'
            '    f\'Search: grommet saddle tally, count grommets on a saddle, \'\n'
            '    f\'tally grommets on a saddle.\\n\'\n'
            '    f\'\\n\'\n'
            '    f\'    cct {name}\\n\'\n'
            '    f\'"""\\n\'\n'
            '    f\'def {name}():\\n\'\n'
            '    f\'    """Count the grommets on a saddle."""\\n\'\n'
            '    f\'    return 42\\n\'\n'
            '    f\'\\n\'\n'
            '    f\'if __name__ == "__main__":\\n\'\n'
            '    f\'    print("grommets: 42")\\n\',\n'
            '    encoding="utf-8")\n'
            'when = f"@{int(time.time())}"\n'
            'env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,\n'
            '       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}\n'
            'subprocess.run(["git", "-c", "user.name=Loop E2E", "-c", "user.email=loop@e2e",\n'
            '                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",\n'
            '                "add", place], cwd=str(root), env=env, check=True)\n'
            'subprocess.run(["git", "-c", "user.name=Loop E2E", "-c", "user.email=loop@e2e",\n'
            '                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",\n'
            '                "commit", "-qm", "add project tool", "--", place],\n'
            '               cwd=str(root), env=env, check=True)\n'
            'print(place)\n',
            encoding='utf-8')

    def write_demo_tool(self):
        (self.project / '.clacoto' / 'tools' / 'demo_' / 'demo_idle.py').write_text(
            '"""Demo idle tool for the loop end-to-end test.\n\n'
            'Search: demo idle, demo idle check.\n\n'
            '    cct demo_idle\n'
            '"""\n\n'
            'def demo_idle():\n'
            '    """Demo idle check."""\n'
            '    return 0\n\n'
            'if __name__ == "__main__":\n'
            '    print("demo")\n',
            encoding='utf-8')

    def git_env(self, now):
        when = f'@{int(now)}'
        env = {**os.environ, 'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when,
               'GIT_AUTHOR_NAME': 'Loop E2E', 'GIT_AUTHOR_EMAIL': 'loop@e2e',
               'GIT_COMMITTER_NAME': 'Loop E2E', 'GIT_COMMITTER_EMAIL': 'loop@e2e',
               'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull}
        return env

    def init_git(self):
        env = self.git_env(DAY1)
        subprocess.run(['git', 'init', '-q'], cwd=str(self.project), env=env, check=True)
        subprocess.run(['git', 'add', '-A'], cwd=str(self.project), env=env, check=True)
        subprocess.run(['git', '-c', 'user.name=Loop E2E', '-c', 'user.email=loop@e2e',
                        '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                        'commit', '-qm', 'fixture'], cwd=str(self.project), env=env, check=True)

    def env(self, now=None, session=None):
        """The environment every real entry point sees; a fresh fake clock per call."""
        env = {
            'PATH': str(self.bin_dir) + os.pathsep + os.environ.get('PATH', '/usr/bin:/bin'),
            'HOME': str(self.home),
            'XDG_CONFIG_HOME': str(self.home / '.config'),
            'XDG_CACHE_HOME': str(self.home / '.cache'),
            'XDG_DATA_HOME': str(self.home / '.local' / 'share'),
            'TMPDIR': TMP_ROOT,
            'TZ': 'UTC',
            'LANG': os.environ.get('LANG') or 'C.UTF-8',
            'LC_ALL': os.environ.get('LC_ALL') or 'C.UTF-8',
            'PYTHONPATH': os.pathsep.join(
                [str(self.clock_dir), str(WORKTREE / 'src'), str(WORKTREE),
                 str(WORKTREE / 'clacoto-tools')]),   # the tools of this tree, not the installed copy
            'CLACOTO_SETTINGS_FILE': str(self.settings_file),
            'TOOL_USAGE_FILE': str(self.usage_file),
            'CLACOTO_JOURNAL_FILE': str(self.journal_file),
            'TOOL_CATALOG_CACHE_DIR': str(self.cache_dir / 'catalog'),
            'CLACOTO_PYTHON': PYTHON,
            'CLACOTO_PLUGIN_PYTHON': PYTHON,
            'CLACOTO_TESTS_NO_REAL_MODEL': '1',
            'CLACOTO_E2E_SANDBOX': str(self.root),
        }
        if now is not None:
            env['CLACOTO_E2E_NOW'] = str(float(now))
        if session:
            env['CLAUDE_CODE_SESSION_ID'] = session
        return env

    def audit_env(self, monkeypatch):
        """Put the parent process on the same sandbox for the in-process model checks."""
        values = self.env(DAY1, session='s1')
        for key, value in values.items():
            monkeypatch.setenv(key, value)
        for key in ('CLACOTO_E2E_NOW', 'CLAUDE_CODE_SESSION_ID', 'CLACOTO_USAGE_PROBE',
                    'TOOL_USAGE_SYNTHETIC', 'DSH_SHELL', 'DSH_SESSION_ID', 'TOOL_USAGE_OFF',
                    'CLACOTO_JOURNAL_READ', 'TOOL_FIND_ROOTS_ENV'):
            monkeypatch.delenv(key, raising=False)

    def cct(self, *args, now, session=None):
        return subprocess.run([str(WORKTREE / 'bin' / 'cct'), *args],
                              cwd=str(self.project), env=self.env(now, session),
                              text=True, capture_output=True, timeout=90)

    def hook(self, rel, event, now, session=None):
        script = WORKTREE / 'src' / 'clacoto' / 'hook_' / 'claude_hook' / rel
        return subprocess.run([PYTHON, str(script)], cwd=str(self.project),
                              input=json.dumps(event), env=self.env(now, session),
                              text=True, capture_output=True, timeout=90)

    def stop_offer(self, event, now, session=None, timeout=120):
        """Call the loop Stop hook until it offers, waiting for a background worker.

        The first call may start the detached worker and release the turn; later calls at the
        same fake time reuse that worker's stored verdict. A call already answered by a ready
        verdict returns on the first attempt.
        """
        deadline = time.monotonic() + timeout
        answer = None
        while time.monotonic() < deadline:
            answer = self.hook('gate/claude_hook_gate_loop.py', event, now, session)
            if answer.returncode != 0:
                return answer
            time.sleep(0.1)
        return answer

    def decisions(self, now):
        got = self.cct('usage', '--decisions', '--json', now=now)
        assert got.returncode == 0, got.stderr
        return json.loads(got.stdout)

    def settings(self, values):
        from clacoto_tools.config_.config_setting import (ConfigSetting, config_setting_register,
                                                           config_setting_set)
        from clacoto.settings_.settings import settings_registration
        rows = [ConfigSetting.from_dict(row) for row in
                settings_registration()['settings']]
        config_setting_register(rows)
        answer = config_setting_set(values)
        assert answer['ok'], answer
        return answer


def test_the_whole_tool_loop_from_a_miss_to_a_found_and_run_tool(tmp_path, monkeypatch):
    """The loop: miss -> memory -> retro signals -> mature decision -> ask -> tool -> found/run."""
    sb = Sandbox(tmp_path / 'e2e')
    sb.audit_env(monkeypatch)
    # The loop mechanics, not the default confidence floor: this scenario's project tools
    # sit in the 60–75% band that the owner's 80% default calls a weak candidate.
    sb.settings({'search.found_min_percent': 60.0})
    from clacoto.clacoto.clacoto_extensions import clacoto_extensions_usage_signal_providers
    from clacoto_tools.config_.config_retro import config_retro_channels_get
    from clacoto.tool_.tool_stats import tool_stats_model
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions_signals,
                                                    tool_usage_decisions_signals_check)
    from clacoto.tool_.outcome.outcome_base import outcome_base_intent_id as outcome_intent_id

    # The default channels name the native Agent only; the sandbox adds a fake shell channel.
    defaults = config_retro_channels_get()
    assert [row['name'] for row in defaults] == ['native']
    assert 'dsh' not in json.dumps(defaults).lower()
    sb.settings({'retro.channels': [
        {'name': 'fakeagent', 'tool': 'Bash', 'out': r'^fakeagent\s', 'in': r'^fakeagent\s'}]})
    assert [row['name'] for row in config_retro_channels_get()] == ['fakeagent']

    # 1. The need misses the catalog and is recorded as a weak find.
    initial = sb.cct('find', 'grommet saddle tally test', now=DAY1, session='s1')
    assert initial.returncode == 0, initial.stderr
    assert 'grommet_saddle_tally' not in initial.stdout
    finds = [e for e in _journal_events(sb.usage_file)
             if e.get('kind') == 'find' and e.get('query') == 'grommet saddle tally test']
    assert len(finds) == 1 and finds[0]['weak'] is True
    assert finds[0]['session'] == 's1' and finds[0]['project'] == 'acme'

    # 2. The Stop outcome-draft hook captures the hand solution into the project's local memory.
    slug = re.sub(r'[^A-Za-z0-9]', '-', str(sb.project.resolve()))
    transcript = sb.home / '.claude' / 'projects' / slug / 's1.jsonl'
    transcript.parent.mkdir(parents=True, exist_ok=True)
    when = datetime.fromtimestamp(DAY1 + 60, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    transcript.write_text(json.dumps({
        'type': 'assistant', 'timestamp': when,
        'message': {'content': [{'type': 'tool_use', 'name': 'Write',
                                 'input': {'file_path': str(sb.project / 'scratch.py'),
                                           'content': 'by hand'}}]}}) + '\n', encoding='utf-8')
    record = sb.hook('claude_hook_outcome_draft.py',
                     {'hook_event_name': 'Stop', 'session_id': 's1', 'cwd': str(sb.project)},
                     DAY1 + 16 * 60, 's1')
    assert record.returncode == 0, record.stderr
    local_states = [json.loads(path.read_text(encoding='utf-8'))
                    for path in (sb.project / '.clacoto' / 'memory' / 'local').glob('*.json')]
    draft = next(state for state in local_states
                 if state.get('query') == 'grommet saddle tally test')
    assert draft['final'] is True and draft['record']['kind'] == 'own-code'
    assert not (sb.project / '.clacoto' / 'memory' / f'{outcome_intent_id("grommet saddle tally test")}.json').exists()
    gate = sb.hook('gate/claude_hook_gate_outcome.py',
                   {'hook_event_name': 'Stop', 'session_id': 's1', 'cwd': str(sb.project)},
                   DAY1 + 17 * 60, 's1')
    assert gate.returncode == 2
    assert 'grommet saddle tally' in gate.stderr and 'cct find --note' in gate.stderr
    silent = sb.hook('gate/claude_hook_gate_outcome.py',
                     {'hook_event_name': 'Stop', 'session_id': 's1', 'cwd': str(sb.project)},
                     DAY1 + 18 * 60, 's1')
    assert silent.returncode == 0

    # 3. A mature candidate is visible in the report; the Stop hook offers it as a project tool
    #    (ordinary mode: the universal scope collapses to a project tool, no universal offer).
    layer_file = WORKTREE / 'src' / 'clacoto' / 'clacoto' / 'clacoto_retro.py'
    note = ('Outcome: Export the weekly sales chart to PNG\n'
            'Kind: own-code\n'
            'Do: write the chart export by hand\n'
            f'Look: {layer_file}')
    note_run = sb.cct('find', '--note', 'export the weekly sales chart to png', note, now=DAY1 + 20 * 60)
    assert note_run.returncode == 0, note_run.stderr
    assert 'Trusted record written' in note_run.stdout
    # Two more misses lift the grommet candidate to the minimum threshold of 3; the trusted
    # chart memory stays at its trusted count of 2 until it repeats.
    for offset in (21, 23):
        extra_miss = sb.cct('find', 'grommet saddle tally test',
                            now=DAY1 + offset * 60, session='s1')
        assert extra_miss.returncode == 0, extra_miss.stderr
    sb.settings({'loop.create_min_occurrences': 3, 'loop.create_min_sessions': 1,
                 'loop.create_min_days': 1, 'loop.min_weight': 0.0})
    universal_probe = sb.stop_offer(
        {'hook_event_name': 'Stop', 'session_id': 'u1', 'cwd': str(sb.project)},
        DAY1 + 25 * 60, 'u1')
    assert universal_probe.returncode == 2, universal_probe.stderr
    universal_text = json.loads(universal_probe.stdout)['additionalContext']
    assert 'project tool candidate' in universal_text
    assert 'create a project tool for' in universal_text
    asks_file = sb.home / '.cache' / 'clacoto' / 'usage' / 'loop-asks.json'
    assert asks_file.exists() and 'u1' in json.loads(asks_file.read_text(encoding='utf-8'))['sessions']
    sb.settings({'loop.create_min_occurrences': 3, 'loop.create_min_sessions': 2,
                 'loop.create_min_days': 2, 'loop.min_weight': 1.0})

    # 4. The configured channel's OUT hook adds the contract; the fake subagent answers; the IN
    # hook ingests three paraphrases across two sessions and two days.
    first_answer = _send_retro(sb, 'grommet saddle tally test', DAY1 + 30 * 60, 's1')
    _send_retro(sb, 'saddle grommets tally test', DAY1 + 60 * 60, 's2')
    _send_retro(sb, 'tally grommet saddle count test', DAY2, 's2')
    records = _signals(sb)
    assert len(records) == 3
    assert [row['session'] for row in records] == ['s1', 's2', 's2']
    assert {row['project'] for row in records} == {'acme'}
    assert [int(row['ts']) for row in records] == [DAY1 + 30 * 60, DAY1 + 60 * 60, DAY2]
    assert len({row['key'] for row in records}) == 3
    # The same block delivered again (other session, later day) is deduped by content hash and
    # does not re-attribute the first arrival.
    duplicate = sb.hook('claude_hook_retro_in.py', {
        'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
        'tool_input': {
            'command': 'fakeagent ask "tally grommets on a saddle: grommet saddle tally test"'},
        'session_id': 's9', 'cwd': str(sb.project),
        'tool_response': {'stdout': first_answer, 'stderr': '', 'interrupted': False}},
        DAY2 + 5 * 60, 's9')
    assert duplicate.returncode == 0, duplicate.stderr
    records = _signals(sb)
    assert len(records) == 3
    assert records[0]['session'] == 's1' and records[0]['project'] == 'acme'
    assert records[0]['ts'] == DAY1 + 30 * 60

    # 5. The three retro signals mature one PROJECT create candidate at the default thresholds.
    report = sb.decisions(DAY2 + 10 * 60)
    creates = [d for d in report['decisions'] if d['kind'] == 'create']
    target = next(d for d in creates
                  if (d.get('suggest') or {}).get('place') == '.clacoto/tools/grommet_/grommet_saddle_tally.py')
    assert target['suggest']['scope'] == 'project'
    # The initial weak find, its two extra misses and the three retro paraphrases fold into
    # one candidate.
    assert target['occurrences'] == 6 and target['sessions'] == 2 and target['days'] == 2
    assert target['projects'] == 1 and target['weight'] >= 1.0
    assert report['scope'] == 'project' and report['archive_days'] == 30
    # The chart candidate collapses to a project tool in ordinary mode; nothing universal is offered.
    chart = [d for d in creates if 'weekly sales chart' in d['title'].lower()]
    assert chart and chart[0]['suggest']['scope'] == 'project'
    assert not [d for d in creates if (d.get('suggest') or {}).get('scope') == 'universal']

    # Only the core retro store feeds these signals; no extension provider is installed.
    assert clacoto_extensions_usage_signal_providers() == []
    signal_rows = tool_usage_decisions_signals()
    assert len(signal_rows) == 3 and {row['source'] for row in signal_rows} == {'retro'}
    check = tool_usage_decisions_signals_check()
    assert not [p for p in check['providers'] if p['mode'] in ('entry point', 'plugin sidecar')]

    # The core loop modules name no subagent system; the IN hook only stores signals, never a
    # trusted outcome or a direct decision feed.
    for rel in ('src/clacoto/clacoto/clacoto_retro.py',
                'src/clacoto/tool_/tool_retro_signal.py',
                'src/clacoto/tool_/tool_loop_creation.py',
                'src/clacoto/hook_/claude_hook/claude_hook_retro_in.py',
                'src/clacoto/hook_/claude_hook/gate/claude_hook_gate_retro_out.py',
                'src/clacoto/hook_/claude_hook/gate/claude_hook_gate_loop.py'):
        assert 'dsh' not in (WORKTREE / rel).read_text(encoding='utf-8').lower(), rel
    retro_spec = importlib.util.find_spec('clacoto_tools.config_.config_retro')
    assert retro_spec and retro_spec.origin
    assert 'dsh' not in Path(retro_spec.origin).read_text(encoding='utf-8').lower(), retro_spec.origin
    in_hook = (WORKTREE / 'src/clacoto/hook_/claude_hook/claude_hook_retro_in.py').read_text(encoding='utf-8')
    assert 'outcome_from_retro' not in in_hook and 'usage_signals' not in in_hook

    # 6. Stop creates directly by default: the default auto path needs no human ask and
    #    still throttles the session; the two switches stay independent.
    primary = {'hook_event_name': 'Stop', 'session_id': 'p1', 'cwd': str(sb.project)}
    auto = sb.stop_offer(primary, DAY2 + 15 * 60, 'p1')
    assert auto.returncode == 2
    auto_reason = json.loads(auto.stdout)['additionalContext']
    assert '1 project tool candidate ready' in auto_reason
    assert ('create a project tool for grommet_saddle_tally directly, without asking'
            in auto_reason)
    assert 'Create the project tool directly' in auto_reason
    assert 'do not ask the user first' in auto_reason
    assert 'tool-new' in auto_reason and 'Suggested name: grommet_saddle_tally' in auto_reason
    assert 'Suggested place: .clacoto/tools/grommet_/grommet_saddle_tally.py' in auto_reason
    assert 'Scope: project' in auto_reason and target['id'] in auto_reason
    assert 'commit in the project checkout' in auto_reason
    assert 'yes / later / never' not in auto_reason
    assert 'Project mode does not create universal (layer) tools' in auto_reason
    again = sb.hook('gate/claude_hook_gate_loop.py', primary, DAY2 + 45 * 60, 'p1')
    assert again.returncode == 0
    asks = json.loads(asks_file.read_text(encoding='utf-8'))['sessions']
    assert len(asks['p1']['asks']) == 1 and asks['p1']['decisions'] == [target['id']]

    # Explicit ask still works when the owner turns the project switch off.
    sb.settings({'loop.create_mode': 'ask'})
    asked = sb.stop_offer(
        {'hook_event_name': 'Stop', 'session_id': 'k1', 'cwd': str(sb.project)},
        DAY2 + 16 * 60, 'k1')
    assert asked.returncode == 2
    asked_text = json.loads(asked.stdout)['additionalContext']
    assert 'create a project tool for grommet_saddle_tally? yes / later / never' in asked_text
    assert 'Ask the user first' in asked_text
    sb.settings({'loop.create_mode': 'auto'})

    # The throttle settings: interval, daily cap, minimum weight, quiet hours.
    interval = {'hook_event_name': 'Stop', 'session_id': 'i1', 'cwd': str(sb.project)}
    assert sb.stop_offer(interval, DAY2 + 20 * 60, 'i1').returncode == 2
    assert sb.stop_offer(interval, DAY2 + 20 * 60 + 61 * 60, 'i1').returncode == 2
    asks = json.loads(asks_file.read_text(encoding='utf-8'))['sessions']
    assert len(asks['i1']['asks']) == 2

    daily = {'hook_event_name': 'Stop', 'session_id': 'd1', 'cwd': str(sb.project)}
    sb.settings({'loop.daily_max': 1})
    assert sb.stop_offer(daily, DAY2 + 25 * 60, 'd1').returncode == 2
    assert sb.hook('gate/claude_hook_gate_loop.py', daily, DAY2 + 26 * 60 + 61 * 60, 'd1').returncode == 0
    sb.settings({'loop.daily_max': 3})

    light = {'hook_event_name': 'Stop', 'session_id': 'w1', 'cwd': str(sb.project)}
    sb.settings({'loop.min_weight': 1000.0})
    assert sb.hook('gate/claude_hook_gate_loop.py', light, DAY2 + 20 * 60, 'w1').returncode == 0
    sb.settings({'loop.min_weight': 1.0})

    quiet = {'hook_event_name': 'Stop', 'session_id': 'q1', 'cwd': str(sb.project)}
    sb.settings({'loop.quiet_hours': '09:00-11:00'})
    assert sb.hook('gate/claude_hook_gate_loop.py', quiet, DAY2 + 20 * 60, 'q1').returncode == 0
    sb.settings({'loop.quiet_hours': ''})
    asks = json.loads(asks_file.read_text(encoding='utf-8'))['sessions']
    # Fix 3 (live audit 2026-12-21): a check that reached the report and offered nothing stamps
    # `empty_t` + `empty_seen` (checked-and-empty) with no asks; a suppression BEFORE the report
    # (quiet hours) leaves no row at all — absence of a stamp is not proof the loop was awake.
    assert 'q1' not in asks
    assert asks['w1']['asks'] == [] and asks['w1']['empty_t'] and asks['w1']['empty_seen'] >= 1
    verdicts = [e for e in _journal_events(sb.journal_file) if e.get('kind') == 'loop.verdict']
    assert all(e['payload']['reason'] for e in verdicts)      # every line names its reason
    by_session_last: dict = {}
    for one in verdicts:
        by_session_last[one['session']] = one['payload']
    assert by_session_last['w1']['reason'] == 'none-matured'
    assert by_session_last['q1']['reason'] == 'quiet-hours'
    assert by_session_last['d1']['reason'] == 'daily-max'
    assert by_session_last['i1']['reason'] == 'fired'
    assert by_session_last['i1']['name'] == 'grommet_saddle_tally'

    # 7. The default auto path needs no human step: the fake subagent follows the direct
    #    creation instruction and writes + commits the project tool without an ask.
    made = subprocess.run([PYTHON, str(sb.tool_agent)], cwd=str(sb.project),
                          input=auto_reason, env=sb.env(DAY2 + 16 * 60), text=True,
                          capture_output=True, timeout=60)
    assert made.returncode == 0, made.stderr
    tool_path = sb.project / '.clacoto' / 'tools' / 'grommet_' / 'grommet_saddle_tally.py'
    assert tool_path.is_file()
    assert 'Search: grommet saddle tally' in tool_path.read_text(encoding='utf-8')
    commit_ts = int(DAY2 + 16 * 60)

    # 8. The new paraphrase finds the new tool and runs it; the run is journaled.
    paraphrase = sb.cct('find', 'tally grommets on a saddle', now=DAY3, session='s1')
    assert paraphrase.returncode == 0, paraphrase.stderr
    assert 'grommet_saddle_tally' in paraphrase.stdout
    final_find = [e for e in _journal_events(sb.usage_file)
                  if e.get('kind') == 'find' and e.get('query') == 'tally grommets on a saddle']
    assert final_find and final_find[-1]['weak'] is False
    assert any('grommet_saddle_tally' in str(hit) for hit in final_find[-1].get('hits') or [])
    ran = sb.cct('grommet_saddle_tally', now=DAY3 + 5 * 60, session='s1')
    assert ran.returncode == 0, ran.stderr
    assert 'grommets: 42' in ran.stdout
    final_run = [e for e in _journal_events(sb.usage_file) if e.get('kind') == 'run']
    assert final_run and 'grommet_saddle_tally' in final_run[-1]['name']
    assert final_run[-1]['rc'] == 0 and final_run[-1]['project'] == 'acme'

    # 9. The dashboard/stats MODEL sees the tool as created in the window (git birth + run).
    model = tool_stats_model(
        days=90, project='acme', root=str(sb.project), now=DAY3 + 10 * 60,
        usage_path=str(sb.usage_file),
        recipes_path=str(sb.cache_dir / 'recipes.jsonl'),
        missing_path=str(sb.cache_dir / 'missing.jsonl'),
        journal_path=str(sb.journal_file),
        tokens_cache_path=str(sb.cache_dir / 'tokens.json'),
        outcome_cache_path=str(sb.cache_dir / 'outcomes.json'),
        time_cache_path=str(sb.cache_dir / 'time.json'),
        catalog=[], roster=[])
    tools_section = next(section for section in model['sections'] if section['id'] == 'tools')
    rows = {key: row for key, row in tools_section['items']['tools'].items()
            if 'grommet_saddle_tally' in key}
    assert rows, tools_section['items']['tools']
    row = next(iter(rows.values()))
    assert row['git'] is True and row['added'] == commit_ts and row['commits'] == [commit_ts]
    # Ordinary mode: the retro section carries no universal candidates widget or layout slot.
    retro = next(section for section in model['sections'] if section['id'] == 'retro')
    assert not [w for w in retro['widgets'] if w['id'] in ('universal', 'universal_list')]
    assert all('universal_list' not in value for value in retro['layout'].values()
               if isinstance(value, list))

    # 10. Shown-not-run improve needs three shows over a mature window; the hook's default is 3.
    show = sb.cct('find', 'demo idle', now=DAY1 + 45 * 60, session='m1')
    assert show.returncode == 0 and 'demo_idle' in show.stdout
    shown = [e for e in _journal_events(sb.usage_file)
             if e.get('kind') == 'find' and e.get('query') == 'demo idle']
    assert shown and 'demo_idle' in str(shown[-1].get('hits') or '')
    template = dict(shown[-1])
    # Two more reads of the same shown row reach the threshold (the real event's shape kept).
    with sb.usage_file.open('a', encoding='utf-8') as out:
        out.write(json.dumps(dict(template, t=int(DAY2 + 30 * 60), session='m2')) + '\n')
    early = sb.decisions(DAY3 + 10 * 60)
    improves = [d for d in early['decisions']
                if d['kind'] == 'improve_description' and 'demo_idle' in d['key']]
    assert improves == [], improves
    with sb.usage_file.open('a', encoding='utf-8') as out:
        out.write(json.dumps(dict(template, t=int(DAY3 + 20 * 60), session='m3')) + '\n')
    matured = sb.decisions(DAY3 + 25 * 60)
    improves = [d for d in matured['decisions']
                if d['kind'] == 'improve_description' and 'demo_idle' in d['key']]
    assert len(improves) == 1 and improves[0]['occurrences'] == 3
    improve_id = improves[0]['id']

    # 11. A decision with no new signal for 30 days is archived out of the active list.
    archived = sb.decisions(DAY3 + 31 * 86400)
    assert archived['archive_days'] == 30
    assert improve_id in {d['id'] for d in archived['archived']}
    assert improve_id not in {d['id'] for d in archived['decisions']}
    assert 'archived' in archived['counts'] and archived['counts']['archived'] >= 1


def _install_fake_dsh_plugin(sb):
    """An enabled, clacoto-dependent plugin whose sidecar declares the DSH retro channels."""
    install = sb.home / '.claude' / 'plugins' / 'cache' / 'clacoto-dsh' / '0.1.35'
    (install / '.claude-plugin').mkdir(parents=True)
    (install / '.clacoto').mkdir()
    (install / 'scripts').mkdir()
    (install / '.claude-plugin' / 'plugin.json').write_text(json.dumps({
        'name': 'clacoto-dsh', 'version': '0.1.35', 'dependencies': ['clacoto@clacoto']}),
        encoding='utf-8')
    (install / '.clacoto' / 'stats_sections.json').write_text(json.dumps({
        'contract': 1,
        'retro_channels': [
            {'name': 'toy-board', 'tool': 'Bash',
             'out': r'^toy-board (new|ask)\b',
             'in': r'^toy-board (wait|answer|history|collect)\b'},
            {'name': 'toy-answer-file', 'tool': 'Read', 'out': '',
             'in': r'dsh-wait-|/answer'},
        ],
    }), encoding='utf-8')
    claude = sb.home / '.claude'
    (claude / 'plugins').mkdir(parents=True, exist_ok=True)
    (claude / 'settings.json').write_text(json.dumps(
        {'enabledPlugins': {'clacoto-dsh@clacoto-dsh': True}}), encoding='utf-8')
    (claude / 'plugins' / 'installed_plugins.json').write_text(json.dumps({'plugins': {
        'clacoto-dsh@clacoto-dsh': [{'installPath': str(install), 'version': '0.1.35'}]}}),
        encoding='utf-8')


def test_toy_board_answers_reach_the_core_retro_store_and_the_retro_page(tmp_path, monkeypatch):
    """The plugin sidecar's channels catch a fake toy-board answer with no owner settings row."""
    sb = Sandbox(tmp_path / 'e2e-dsh-channels')
    sb.audit_env(monkeypatch)
    _install_fake_dsh_plugin(sb)
    from clacoto.clacoto.clacoto_retro import _clacoto_retro_channels_get
    from clacoto.tool_.tool_stats import tool_stats_model

    rows = {row['name']: row for row in _clacoto_retro_channels_get()}
    assert {'native', 'toy-board', 'toy-answer-file'} <= set(rows)
    assert rows['toy-board']['in'] == r'^toy-board (wait|answer|history|collect)\b'

    # OUT: a configured Bash channel gets the contract marker even though the owner set no row.
    command = 'toy-board new /acme "tally grommets" --ask "tally the grommets"'
    out = sb.hook('gate/claude_hook_gate_retro_out.py', {
        'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
        'tool_input': {'command': command}, 'session_id': 's1', 'cwd': str(sb.project)},
        DAY1, 's1')
    assert out.returncode == 0, out.stderr
    updated = json.loads(out.stdout)['hookSpecificOutput']['updatedInput']['command']
    assert updated.startswith('export CLACOTO_RETRO_OUT=') and updated.endswith(command)

    # IN: a toy-board wait output (the board answer reaches the main agent through Bash).
    sb.answer.write_text(_retro_answer('grommet saddle tally'), encoding='utf-8')
    answer = sb.answer.read_text(encoding='utf-8')
    in_event = {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                'tool_input': {'command': 'toy-board wait c1'}, 'session_id': 's1',
                'cwd': str(sb.project),
                'tool_response': {'stdout': answer, 'stderr': '', 'interrupted': False}}
    got = sb.hook('claude_hook_retro_in.py', in_event, DAY1 + 60, 's1')
    assert got.returncode == 0, got.stderr
    records = _signals(sb)
    assert len(records) == 1
    assert records[0]['session'] == 's1'
    assert records[0]['items']['searched_not_found'][0]['query'] == 'grommet saddle tally'

    # IN through history and a Read of the answer file use the same plugin channel rows.
    history = {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
               'tool_input': {'command': 'toy-board history c1'}, 'session_id': 's1',
               'cwd': str(sb.project),
               'tool_response': {'stdout': _retro_answer('saddle grommets tally'),
                                 'stderr': '', 'interrupted': False}}
    assert sb.hook('claude_hook_retro_in.py', history, DAY1 + 120, 's1').returncode == 0
    read_file = {'hook_event_name': 'PostToolUse', 'tool_name': 'Read',
                 'tool_input': {'file_path': '/tmp/dsh-wait-abc/answer.md'}, 'session_id': 's1',
                 'cwd': str(sb.project),
                 'tool_response': {'content': _retro_answer('tally grommets on saddle')}}
    assert sb.hook('claude_hook_retro_in.py', read_file, DAY1 + 180, 's1').returncode == 0
    assert len(_signals(sb)) == 3

    # Retro page: the core store is what the report counts.
    model = tool_stats_model(
        days=90, root=str(sb.project), now=DAY1 + 240,
        usage_path=str(sb.usage_file),
        recipes_path=str(sb.cache_dir / 'recipes.jsonl'),
        missing_path=str(sb.cache_dir / 'missing.jsonl'),
        journal_path=str(sb.journal_file),
        tokens_cache_path=str(sb.cache_dir / 'tokens.json'),
        outcome_cache_path=str(sb.cache_dir / 'outcomes.json'),
        time_cache_path=str(sb.cache_dir / 'time.json'),
        catalog=[], roster=[])
    retro_section = next(section for section in model['sections']
                         if section['id'] == 'retro')
    day_bucket = retro_section['data']['2026-12-20']['acme']
    assert day_bucket['records'] == 3, retro_section['data']


def test_threshold_seven_waits_for_the_seventh_miss(tmp_path, monkeypatch):
    """Threshold 7: six misses do not hook; the seventh miss triggers the creation hook."""
    sb = Sandbox(tmp_path / 'threshold-seven')
    sb.audit_env(monkeypatch)
    sb.settings({'search.found_min_percent': 60.0,
                 'loop.create_min_occurrences': 7, 'loop.create_min_sessions': 1,
                 'loop.create_min_days': 1, 'loop.min_weight': 0.0, 'loop.ask_every': 1})
    for index in range(6):
        miss = sb.cct('find', 'grommet saddle tally test', now=DAY1 + index * 60, session='s1')
        assert miss.returncode == 0, miss.stderr
    early = sb.hook('gate/claude_hook_gate_loop.py',
                    {'hook_event_name': 'Stop', 'session_id': 't6', 'cwd': str(sb.project)},
                    DAY1 + 10 * 60, 't6')
    assert early.returncode == 0, early.stderr
    seventh = sb.cct('find', 'grommet saddle tally test', now=DAY1 + 11 * 60, session='s1')
    assert seventh.returncode == 0, seventh.stderr
    late = sb.stop_offer(
        {'hook_event_name': 'Stop', 'session_id': 't7', 'cwd': str(sb.project)},
        DAY1 + 12 * 60, 't7')
    assert late.returncode == 2, late.stderr
    assert '1 project tool candidate ready' in json.loads(late.stdout)['additionalContext']


def test_the_tool_loop_maintainer_mode_offers_universal_tools(tmp_path, monkeypatch):
    """Maintainer mode: a universal-shaped need is offered as a universal tool in the checkout."""
    sb = Sandbox(tmp_path / 'maintainer')
    sb.audit_env(monkeypatch)

    # A universal-tools checkout with the marker.
    checkout = tmp_path / 'universal'
    (checkout / '.git').mkdir(parents=True)
    (checkout / 'universal_tools.json').write_text('{"marker": true}', encoding='utf-8')
    sb.settings({'loop.universal_checkout': str(checkout),
                 'loop.create_min_occurrences': 3, 'loop.create_min_sessions': 1,
                 'loop.create_min_days': 1, 'loop.min_weight': 0.0, 'loop.ask_every': 1})

    # A universal-shaped need: a generic look that is not project-tied. The drafted intent
    # already repeated twice, and the human note confirms it as the third occurrence.
    from clacoto.tool_.outcome.outcome_base import outcome_base_intent_id as outcome_intent_id
    intent = outcome_intent_id('export the weekly sales chart to png')
    local = sb.project / '.clacoto' / 'memory' / 'local' / f'{intent}.json'
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(json.dumps({
        'intent': intent, 'query': 'export the weekly sales chart to png',
        'repeats': 3, 'worked': True, 'final': True, 't': DAY1}), encoding='utf-8')
    layer_file = WORKTREE / 'src' / 'clacoto' / 'clacoto' / 'clacoto_retro.py'
    note = ('Outcome: Export the weekly sales chart to PNG\n'
            'Kind: own-code\n'
            'Do: write the chart export by hand\n'
            f'Look: {layer_file}\n')
    note_run = sb.cct('find', '--note', 'export the weekly sales chart to png', note, now=DAY1)
    assert note_run.returncode == 0, note_run.stderr

    # The report classifies the need as a universal tool.
    report = sb.decisions(DAY1 + 60)
    creates = [d for d in report['decisions'] if d['kind'] == 'create']
    chart = [d for d in creates if 'weekly sales chart' in d['title'].lower()]
    assert chart and chart[0]['suggest']['scope'] == 'universal'

    # The Stop hook offers the universal tool, naming the checkout.
    asked = sb.stop_offer(
        {'hook_event_name': 'Stop', 'session_id': 'm1', 'cwd': str(sb.project)},
        DAY1 + 90 * 60, 'm1')
    assert asked.returncode == 2
    reason = json.loads(asked.stdout)['additionalContext']
    assert 'universal tool candidate' in reason
    assert str(checkout) in reason
    assert 'create a universal tool' in reason
    assert 'yes / later / never' in reason
    assert 'never push or publish' in reason

    # Universal auto is its own switch: direct creation in the checkout, commit, and no publish.
    sb.settings({'loop.universal_create_mode': 'auto'})
    direct = sb.stop_offer(
        {'hook_event_name': 'Stop', 'session_id': 'm-auto', 'cwd': str(sb.project)},
        DAY1 + 100 * 60, 'm-auto')
    assert direct.returncode == 2
    direct_reason = json.loads(direct.stdout)['additionalContext']
    assert 'create a universal tool' in direct_reason
    assert 'directly, without asking' in direct_reason
    assert 'Create the universal (layer) tool directly' in direct_reason
    assert 'commit in the universal-tools checkout on a new branch' in direct_reason
    assert 'Never push or publish' in direct_reason
    assert 'publishing the public repository stays a manual step' in direct_reason
    assert 'yes / later / never' not in direct_reason
    sb.settings({'loop.universal_create_mode': 'ask'})

    # An ABSENT checkout path (the live case of 2026-12-21: the setting named a deleted card
    # worktree) is maintainer mode OFF: the stop offers the project tool as ever, ONE stderr line
    # names the absent path, and no stale "staying project-only" warning rides the block reason.
    sb.settings({'loop.universal_checkout': str(tmp_path / 'not-a-checkout')})
    probe = sb.stop_offer(
        {'hook_event_name': 'Stop', 'session_id': 'm2', 'cwd': str(sb.project)},
        DAY1 + 120 * 60, 'm2')
    assert probe.returncode == 2
    probe_reason = json.loads(probe.stdout)['additionalContext']
    assert 'create a project tool for' in probe_reason
    assert 'universal tool candidate' not in probe_reason
    assert 'staying project-only' not in probe_reason
    assert 'clacoto loop:' in probe.stderr and 'does not exist' in probe.stderr


def _retro_answer(query):
    block = {
        'searched_not_found': [{'query': query,
                                'what_i_did_instead': 'tallied the grommets by hand'}],
        'hand_written': [], 'gate_blocks': [], 'time_sinks': [], 'suggestions': []}
    return 'Done: tallied the grommets by hand.\n\n```retro\n' + json.dumps(block) + '\n```\n'


def _signals(sb):
    target = sb.home / '.cache' / 'clacoto' / 'usage' / 'retro-signals.jsonl'
    if not target.is_file():
        return []
    return [json.loads(line) for line in target.read_text(encoding='utf-8').splitlines() if line]


def _journal_events(path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def _send_retro(sb, query, now, session):
    sb.answer.write_text(_retro_answer(query), encoding='utf-8')
    command = f'fakeagent ask "tally grommets on a saddle: {query}"'
    out_event = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
                 'tool_input': {'command': command}, 'session_id': session,
                 'cwd': str(sb.project)}
    out = sb.hook('gate/claude_hook_gate_retro_out.py', out_event, now, session)
    assert out.returncode == 0, out.stderr
    answer = json.loads(out.stdout)
    updated = answer['hookSpecificOutput']['updatedInput']['command']
    assert updated.startswith('export CLACOTO_RETRO_OUT=')
    assert updated.endswith(command)
    ran = subprocess.run(updated, shell=True, cwd=str(sb.project),
                         env=sb.env(now, session), text=True, capture_output=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    in_event = {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                'tool_input': {'command': updated}, 'session_id': session,
                'cwd': str(sb.project),
                'tool_response': {'stdout': ran.stdout, 'stderr': ran.stderr,
                                  'interrupted': False}}
    got = sb.hook('claude_hook_retro_in.py', in_event, now, session)
    assert got.returncode == 0, got.stderr
    return ran.stdout
