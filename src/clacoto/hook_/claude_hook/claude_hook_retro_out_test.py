"""Tests of the retro OUT gate: configured channels get the one contract via updatedInput.

Search: retro OUT hook tests, append retro contract to subagent task, configured channel out tests.
"""
from clacoto.hook_.claude_hook.gate import claude_hook_gate_retro_out as gate
from clacoto.clacoto.clacoto_retro import CLACOTO_RETRO_ASK
from clacoto_tools.config_.config_setting import config_setting_set






def test_hook_card_shape():
    """The OUT check is a PreToolUse gate under its valve card."""
    assert gate.HOOK['event'] == 'PreToolUse' and gate.HOOK['kind'] == 'gate'
    assert gate.HOOK['valve'] == 'CLAUDE_GATE_RETRO_OUT_PASS'
    assert gate.HOOK['budget_ms'] == 100


def test_native_agent_prompt_gets_the_contract():
    """The default native Agent channel appends the contract to its prompt and keeps other fields."""
    answer = gate.claude_hook_gate_retro_out(
        _event('Agent', {'prompt': 'do the task', 'model': 'x'}))
    updated = answer['hookSpecificOutput']['updatedInput']
    assert updated['prompt'] == 'do the task\n\n' + CLACOTO_RETRO_ASK
    assert updated['model'] == 'x'
    assert answer['hookSpecificOutput']['hookEventName'] == 'PreToolUse'


def test_unconfigured_tool_and_marked_prompt_stay_untouched():
    """A tool no channel names is not rewritten; an already-marked prompt is not duplicated."""
    assert gate.claude_hook_gate_retro_out(_event('Write', {'file_path': '/x', 'content': 'c'})) == {}
    prompt = 'do it\n\n' + CLACOTO_RETRO_ASK
    assert gate.claude_hook_gate_retro_out(_event('Agent', {'prompt': prompt})) == {}


def test_configured_bash_command_gets_the_env_prefix():
    """A configured shell channel carries the contract through CLACOTO_RETRO_OUT."""
    _toy_channels()
    answer = gate.claude_hook_gate_retro_out(_event('Bash', {'command': 'toytask new x'}))
    command = answer['hookSpecificOutput']['updatedInput']['command']
    assert command.startswith('export CLACOTO_RETRO_OUT=')
    assert '; toytask new x' in command
    assert CLACOTO_RETRO_ASK.replace("'", "'\"'\"'") in command
    # Already marked: no second prefix.
    assert gate.claude_hook_gate_retro_out(_event('Bash', {'command': command})) == {}


def test_prefix_before_the_configured_command_still_matches():
    """Setup prefixes are cut before the channel regex runs, so `cd … && toytask` is caught."""
    _toy_channels()
    answer = gate.claude_hook_gate_retro_out(
        _event('Bash', {'command': 'cd /x && mkdir -p /t && toytask new y'}))
    command = answer['hookSpecificOutput']['updatedInput']['command']
    assert command.startswith('export CLACOTO_RETRO_OUT=')
    assert '; cd /x && mkdir -p /t && toytask new y' in command


def test_in_only_read_channel_does_not_rewrite_the_read():
    """A Read channel with no prompt field stays an IN-only channel: no bogus prompt is added."""
    _toy_channels()
    assert gate.claude_hook_gate_retro_out(_event('Read', {'file_path': '/tmp/answer.txt'})) == {}


def test_custom_out_field_is_appended():
    """A channel may name the task field of a non-shell tool."""
    assert config_setting_set({'retro.channels': [
        {'name': 'dispatch', 'tool': 'Dispatch', 'out': '', 'in': '', 'out_field': 'task'}]})['ok']
    answer = gate.claude_hook_gate_retro_out(_event('Dispatch', {'task': 'go'}))
    assert 'CLACOTO_RETRO_ASK' not in str(answer)
    assert answer['hookSpecificOutput']['updatedInput']['task'].endswith(CLACOTO_RETRO_ASK)



def _event(tool, tool_input):
    return {'hook_event_name': 'PreToolUse', 'tool_name': tool, 'tool_input': tool_input}


def _toy_channels():
    assert config_setting_set({'retro.channels': [
        {'name': 'native', 'tool': 'Agent', 'out': '', 'in': '', 'out_field': 'prompt'},
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
         'in': '^toytask (wait|answer)'},
        {'name': 'answer', 'tool': 'Read', 'out': '', 'in': '^/tmp/answer'}]})['ok']
