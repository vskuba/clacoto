"""Tests of the retro IN record hook: configured responses become deduped decision signals.

Search: retro IN hook tests, ingest retro block from response, configured channel in tests.
"""
from clacoto.hook_.claude_hook import claude_hook_retro_in as hook
from clacoto.clacoto.clacoto_retro import CLACOTO_RETRO_ASK
from clacoto_tools.config_.config_setting import config_setting_set
from clacoto.tool_ import tool_retro_signal as S








def test_hook_card_shape():
    """The IN check is a PostToolUse record card (card kind show), silent and cheap."""
    assert hook.HOOK['event'] == 'PostToolUse' and hook.HOOK['kind'] == 'show'
    assert hook.HOOK['matcher'] == '' and hook.HOOK['budget_ms'] == 100


def test_agent_answer_ingests_one_record_with_session_and_project():
    """The native Agent response is parsed and stored once as signals with attribution."""
    assert hook.claude_hook_retro_in(_event('Agent', {'prompt': 'x'}, _answer())) == {}
    records = S.tool_retro_signal_records()
    assert len(records) == 1
    assert records[0]['session'] == 's1' and records[0]['project'] == 'proj'
    assert [row['kind'] for row in S.tool_retro_signal_rows()] == ['searched_not_found',
                                                                  'suggestion']


def test_unconfigured_tool_and_instruction_echo_store_nothing():
    """No configured channel means no ingest; the instruction's own example is not a retro."""
    assert hook.claude_hook_retro_in(_event('Read', {'file_path': '/x'}, _answer())) == {}
    assert hook.claude_hook_retro_in(
        _event('Agent', {'prompt': 'x'}, CLACOTO_RETRO_ASK)) == {}
    assert S.tool_retro_signal_records() == []


def test_configured_bash_response_dedupes_on_content_hash():
    """A configured Bash command's retro is ingested once even when the response arrives twice."""
    _toy_channels()
    assert hook.claude_hook_retro_in(
        _event('Bash', {'command': "export CLACOTO_RETRO_OUT='x; y'; cd /x && toytask wait c1"},
                _answer())) == {}
    assert hook.claude_hook_retro_in(
        _event('Bash', {'command': 'toytask wait c1'}, _answer())) == {}
    assert len(S.tool_retro_signal_records()) == 1


def test_read_answer_file_channel_and_structured_response():
    """A Read channel matches the answer path; a structured response is scanned recursively."""
    _toy_channels()
    response = {'content': [{'type': 'text', 'text': _answer('answer file idea')}]}
    assert hook.claude_hook_retro_in(
        _event('Read', {'file_path': '/tmp/answer.txt'}, response)) == {}
    assert len(S.tool_retro_signal_records()) == 1
    assert S.tool_retro_signal_rows()[-1]['what'] == 'answer file idea'


def test_broken_input_and_response_never_raise():
    """A missing event, missing fields or an odd response still answers {}."""
    assert hook.claude_hook_retro_in({}) == {}
    assert hook.claude_hook_retro_in({'tool_name': 'Agent', 'tool_response': object()}) == {}
    assert hook.claude_hook_retro_in(
        {'tool_name': 'Agent', 'tool_input': None, 'tool_response': [[[{'x': 1}]]]}) == {}



def _event(tool, tool_input, response, *, session='s1', cwd='/tmp/proj'):
    return {'hook_event_name': 'PostToolUse', 'tool_name': tool, 'tool_input': tool_input,
            'tool_response': response, 'session_id': session, 'cwd': cwd}


def _answer(suggestion='add a fleet tool'):
    return ('done\n\n```retro\n'
            '{"searched_not_found": [{"query": "fleet uptime"}], '
            f'"suggestions": ["{suggestion}"]}}\n```')


def _toy_channels():
    assert config_setting_set({'retro.channels': [
        {'name': 'native', 'tool': 'Agent', 'out': '', 'in': '', 'out_field': 'prompt'},
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
         'in': '^toytask (wait|answer)'},
        {'name': 'answer', 'tool': 'Read', 'out': '', 'in': '^/tmp/answer'}]})['ok']
