"""The group of a found tool: its word, its colour and the refusal of a wrong setting."""
import pytest

from clacoto.hook_ import hook_tool_group as G


def test_the_group_is_read_from_the_record_or_from_the_address():
    """Every origin has its word; an old record still knows a universal tool; the rest stays silent."""
    assert [G.hook_tool_group({'origin': one}) for one in ('project', 'layer', 'extension', 'package')] \
        == ['project', 'universal', 'plugin', 'package']
    assert G.hook_tool_group({'tool': 'clacoto_tools.web_.web_shot'}) == 'universal'
    assert G.hook_tool_group({'tool': 'db_.db_query'}) == '' and G.hook_tool_group({}) == ''


def test_a_chosen_colour_wins_and_a_broken_one_is_ignored(monkeypatch):
    """The setting changes only the groups it names with a real colour."""
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        lambda key: {'project': 'pink', 'plugin': 'no such', 'other': 'blue'})
    assert G.hook_tool_group_colours() == {'project': 'pink', 'universal': 'violet', 'plugin': 'orange', 'package': 'yellow'}


@pytest.mark.parametrize('value, part', [({}, ''), ({'project': 'pink'}, ''), ('{"plugin": "gray"}', ''),
                                         ('[', 'JSON object'), ([], 'JSON object'), ({'mine': 'pink'}, 'one of project'),
                                         ({'project': 'red'}, 'one of pink')])
def test_the_setting_is_checked(value, part):
    """A wrong group or colour is refused with the list of the right ones."""
    error = G.hook_tool_group_error(value)
    assert (part in error) if part else error == ''
