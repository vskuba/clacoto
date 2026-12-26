"""The channel guard tests: the zone matrix, the ports, the env lane, the stop/look split.

Search: code_channel tests, cross layer literal fixtures, rule 9 guard tests, port finding.

Hermetic by construction: `records` and `foreign` are injected, so no test reads the real
`~/.claude` registry or the installed distributions; the stop/look split runs on a temporary
git repository, mirroring `code_eco_test`.

"""
import subprocess
from pathlib import Path

from clacoto.clacoto.code_ import code_channel
from clacoto_tools.config_.config_channel import (CONFIG_CHANNEL_PATH, CONFIG_CHANNEL_PORT,
                                            CONFIG_ZONE_CORE, CONFIG_ZONE_PLUGIN,
                                            CONFIG_ZONE_TOOL, ConfigChannel)

FOREIGN_CORE = ConfigChannel(CONFIG_CHANNEL_PATH, '~/.cache/baseapp', 'the base cache',
                             'clacoto/clacoto_machine.py', CONFIG_ZONE_CORE, '<base>')
FOREIGN_PLUGIN = ConfigChannel(CONFIG_CHANNEL_PATH, '~/.local/state/clacoto-x', 'the x state',
                               'x/guard.py', CONFIG_ZONE_PLUGIN, 'clacoto-x')
OTHER_PORT = ConfigChannel(CONFIG_CHANNEL_PORT, '9411', 'the x server', 'x/server.py',
                           CONFIG_ZONE_PLUGIN, 'clacoto-x')
TOOL_PATH = ConfigChannel(CONFIG_CHANNEL_PATH, '/srv/toolshare', 'a tool folder',
                          'browser/browser_.py', CONFIG_ZONE_TOOL, '<base>')


def test_plugin_naming_a_foreign_port_is_a_finding(tmp_path):
    """The textbook site: a status line repeating the page server's declared port."""
    _chan_file(tmp_path, 'src/app/statusline.sh', 'URL=http://127.0.0.1:9411/stats\n')
    found = code_channel.code_channel_findings(tmp_path, records=[OTHER_PORT], foreign=())
    assert [(one['kind'], one['name'], one['level']) for one in found] == \
        [('port', '9411', 'stop')]


def test_owner_naming_its_own_port_is_quiet(tmp_path):
    """The tree that declared the port serves it at home: no finding for its own number."""
    (tmp_path / '.claude-plugin').mkdir(parents=True)
    _chan_file(tmp_path, '.claude-plugin/plugin.json', '{"name": "clacoto-x"}\n')
    _chan_file(tmp_path, 'src/x/server.py', 'PORT = 9411\n')
    found = code_channel.code_channel_findings(tmp_path, records=[OTHER_PORT], foreign=())
    assert found == []


def test_a_declared_port_nobody_owns_never_fires(tmp_path):
    """Digits no record declared are noise, not a channel: the guard judges declared values."""
    _chan_file(tmp_path, 'src/app/run.sh', 'APP_PORT=9999\n')
    found = code_channel.code_channel_findings(tmp_path, records=[OTHER_PORT], foreign=())
    assert found == []


def test_plugin_naming_a_base_core_folder_is_a_finding(tmp_path):
    """A plugin hard-coding the base's core cache folder copies what it should ask (rule 9)."""
    _chan_file(tmp_path, 'src/app/reader.py', 'SPOT = Path("~/.cache/baseapp/journal.jsonl")\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_CORE], foreign=())
    assert [(one['kind'], one['name'], one['level']) for one in found] == \
        [('path', '~/.cache/baseapp/journal.jsonl', 'stop')]


def test_the_base_naming_an_installed_plugin_is_a_finding(tmp_path):
    """Reverse knowledge on the literal side (rule 6): the base names a plugin's state folder."""
    _chan_file(tmp_path, 'src/clacoto/clacoto/clacoto_machine.py', '"""; the layer marker."""\n')
    _chan_file(tmp_path, 'src/clacoto/tool_/tool_usage.py',
          'TOKEN = Path.home() / ".local/state/clacoto-x/token"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_PLUGIN], foreign=())
    assert [one['name'] for one in found] == ['~/.local/state/clacoto-x/token']


def test_state_folder_shape_needs_no_declaration(tmp_path):
    """An installed plugin owns `~/.cache/<name>` by installation, even having declared nothing."""
    _chan_file(tmp_path, 'src/app/x.sh', 'cat "$HOME/.cache/clacoto-y/state.bin" 2>/dev/null\n')
    found = code_channel.code_channel_findings(tmp_path, records=[], foreign=('clacoto-y',))
    assert [one['name'] for one in found] == ['$HOME/.cache/clacoto-y/state.bin']


def test_the_tool_zone_is_shared_ground_inside_the_layer(tmp_path):
    """A tool folder named by core or by another tool is rules 1/2 at work: no finding."""
    _chan_file(tmp_path, 'src/clacoto/clacoto/uses_tool.py', 'D = "~/.cache/toolshare/x"\n')
    _chan_file(tmp_path, 'src/clacoto/browser/browser_.py', 'D = "~/.cache/toolshare/x"\n')
    tool_row = FOREIGN_CORE._replace(name='~/.cache/toolshare', zone=CONFIG_ZONE_TOOL)
    found = code_channel.code_channel_findings(tmp_path, records=[tool_row], foreign=())
    assert found == []


def test_a_new_config_env_row_forces_the_full_run_with_this_guard(monkeypatch):
    """A changed `config_env.py` row crosses into the core, so the fast way runs the full suite."""
    import ast  # noqa: PLC0415

    from clacoto.clacoto.code_ import code_deps_tests  # noqa: PLC0415
    root = Path(__file__).resolve().parents[4]
    rel = 'clacoto-tools/clacoto_tools/config_/config_env.py'
    current = (root / rel).read_text(encoding='utf-8')
    # The pre-image the selector compares against: the current source with ONE existing
    # record removed, so the row really was added to an existing definition.
    pre_image = current
    for node in ast.parse(current).body:
        if (isinstance(node, ast.Assign)
                and any(isinstance(one, ast.Name) and one.id == 'CONFIG_ENV_VARS'
                        for one in node.targets)):
            lines = current.splitlines(True)
            del lines[node.value.elts[0].lineno - 1:node.value.elts[0].end_lineno]
            pre_image = ''.join(lines)
            break
    else:
        raise AssertionError('CONFIG_ENV_VARS not found in config_env.py')
    real_ask = code_deps_tests.git_command_ask

    def ask(base, *args):
        if args and args[0] == 'show' and args[-1].endswith(':' + rel):
            return pre_image
        return real_ask(base, *args)

    monkeypatch.setattr(code_deps_tests, 'git_command_ask', ask)
    chosen = code_deps_tests.code_deps_tests_select(
        str(root), changed=[rel])
    assert chosen['full'] and chosen['scope'] == 'tools'
    assert any('config_env' in one for one in chosen['reasons'])
    assert str(Path(__file__).resolve()) in code_deps_tests.code_deps_tests_graph(str(root))['files']


def test_a_tool_file_naming_a_core_folder_stops(tmp_path):
    """The non-import universal→core reach (rule 2): a tool repeating a core-owned path."""
    _chan_file(tmp_path, 'src/clacoto/clacoto/clacoto_machine.py', '"""; the layer marker."""\n')
    _chan_file(tmp_path, 'src/clacoto/web_/grab.py', 'J = "~/.cache/baseapp/journal"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_CORE], foreign=())
    assert [one['level'] for one in found] == ['stop']


def test_a_core_file_naming_a_core_folder_is_quiet(tmp_path):
    """The owner at home: the core writing inside its declared folder needs no mark."""
    _chan_file(tmp_path, 'src/clacoto/clacoto/clacoto_journal.py', 'J = "~/.cache/baseapp/events"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_CORE], foreign=())
    assert found == []


def test_the_ledger_files_are_exempt(tmp_path):
    """The registry declares channels by carrying them: config_env/config_channel/env.json stay."""
    _chan_file(tmp_path, 'src/clacoto/config_/config_env.py',
          "V = ConfigEnvVar('X', 'p', default='~/.cache/baseapp')\n")
    _chan_file(tmp_path, 'src/clacoto/config_/config_channel.py', 'W = "~/.cache/baseapp"\n')
    _chan_file(tmp_path, '.clacoto/env.json', '[{"name": "X", "default": "~/.cache/baseapp"}]\n')
    _chan_file(tmp_path, 'src/app/consumer.py', 'X = "~/.cache/baseapp"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_CORE], foreign=())
    assert [Path(one['file']).name for one in found] == ['consumer.py']


def test_a_marked_line_waives_with_its_reason(tmp_path):
    """`channel-owner: why` keeps the deliberate literal visible and out of the findings."""
    _chan_file(tmp_path, 'src/app/pin.py',
          'URL = "http://localhost:9411/switch"  # channel-owner: pinning the foreign wire shape\n'
          'BAD = "http://localhost:9411/switch"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[OTHER_PORT], foreign=())
    assert [one['line'] for one in found] == [2]


def test_shell_env_lane_reads_the_untouched_languages(tmp_path):
    """An undeclared `CLACOTO_*` name in shell is the lane the Python lint cannot parse."""
    _chan_file(tmp_path, 'hooks/hook.sh', 'if [ -n "${CLACOTO_MINTED_NOW}" ]; then :; fi\n')
    found = code_channel.code_channel_findings(tmp_path, records=[], foreign=())
    assert [(one['kind'], one['name']) for one in found] == [('env', 'CLACOTO_MINTED_NOW')]


def test_shell_locals_and_foreign_namespaces_stay_quiet(tmp_path):
    """A word the script assigns itself, and another stack's variables, are not channels."""
    _chan_file(tmp_path, 'hooks/hook.sh',
          'CLACOTO_LOCAL=1\necho "$CLACOTO_LOCAL $JAVA_HOME $XDG_DATA_DIRS"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[], foreign=())
    assert found == []


def test_python_reads_are_the_lints_lane_except_tests(tmp_path):
    """A production py read belongs to `code_lint`; a TEST read — which the lint skips — lands here."""
    _chan_file(tmp_path, 'src/app/tool.py', 'import os\nV = os.environ.get("CLACOTO_MINTED_PROD")\n')
    _chan_file(tmp_path, 'src/app/tool_test.py',
          'import os\nV = os.environ.get("CLACOTO_MINTED_TEST")\n')
    found = code_channel.code_channel_findings(tmp_path, records=[], foreign=())
    assert [one['name'] for one in found] == ['CLACOTO_MINTED_TEST']


def test_committed_lines_are_look_touched_lines_stop(tmp_path):
    """The stop/look split against git: existing debt looks, a changed literal stops."""
    _chan_git_init(tmp_path)
    _chan_file(tmp_path, 'src/app/x.py', 'P = "~/.cache/baseapp/old"\n')
    _chan_git(tmp_path, 'add', '-A')
    _chan_git(tmp_path, 'commit', '-q', '-m', 'base')
    spot = tmp_path / 'src' / 'app' / 'x.py'
    spot.write_text(spot.read_text(encoding='utf-8') + 'Q = "~/.cache/baseapp/new"\n',
                    encoding='utf-8')
    found = code_channel.code_channel_findings(tmp_path, base='master',
                                               records=[FOREIGN_CORE], foreign=())
    assert {one['name']: one['level'] for one in found} == {
        '~/.cache/baseapp/old': 'look', '~/.cache/baseapp/new': 'stop'}


def test_a_nested_checkout_is_not_walked_twice(tmp_path):
    """A worktree under the tree is another repository: its literals are judged in itself."""
    _chan_file(tmp_path, 'src/app/x.py', 'P = "~/.cache/baseapp/here"\n')
    _chan_git_init(tmp_path / 'src' / 'nested')
    _chan_file(tmp_path / 'src' / 'nested' / 'app', 'y.py', 'P = "~/.cache/baseapp/there"\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_CORE], foreign=())
    assert [Path(one['file']).name for one in found] == ['x.py']


def test_format_counts_levels():
    """The report line names the total and the stops; emptiness says so in words."""
    assert code_channel.code_channel_findings_format([]) == \
        'No cross-layer literals; every env read is declared.'
    rows = [{'file': 'a.py', 'line': 1, 'kind': 'port', 'name': '9411', 'level': 'stop',
             'what': 'hard-coded port of another owner `clacoto-x`'},
            {'file': 'b.py', 'line': 2, 'kind': 'env', 'name': 'CLACOTO_Z', 'level': 'look',
             'what': 'env read no registry declares'}]
    text = code_channel.code_channel_findings_format(rows)
    assert '2 rule-9 channel finding(s), of them stop 1' in text
    assert 'port `9411`' in text and 'env `CLACOTO_Z`' in text


def test_channel_walk_finds_the_pyproject_top_level_package(tmp_path):
    """A plain library with no src/ floor is scanned through its top-level import package."""
    _chan_file(tmp_path, 'pyproject.toml', '[project]\nname = "clacoto-x"\n')
    _chan_file(tmp_path, 'clacoto_x/__init__.py', '')
    _chan_file(tmp_path, 'clacoto_x/reader.py',
               'SPOT = Path("~/.cache/baseapp/journal.jsonl")\n')
    found = code_channel.code_channel_findings(tmp_path, records=[FOREIGN_CORE], foreign=())
    assert [(one['kind'], one['name'], one['level']) for one in found] == \
        [('path', '~/.cache/baseapp/journal.jsonl', 'stop')]


def _chan_file(root: Path, rel: str, text: str) -> None:
    spot = root / rel
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')


def _chan_git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)


def _chan_git_init(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _chan_git(root, 'init', '-q')
    _chan_git(root, 'config', 'user.name', 'test')
    _chan_git(root, 'config', 'user.email', 'test@example.invalid')
