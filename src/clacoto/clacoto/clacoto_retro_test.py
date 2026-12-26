"""Tests of the one retro contract: instruction, fenced parser, normalization and content hash.

Search: retro contract tests, retro parser tests, retro instruction shape tests.
"""
import os

from clacoto.clacoto import clacoto_retro as R
from clacoto_tools.config_.config_setting import config_setting_set


def test_instruction_carries_every_key_and_the_fence():
    """The instruction names the fenced retrofit block and all five lists the parser expects."""
    assert '```retro' in R.CLACOTO_RETRO_ASK
    for key in R.CLACOTO_RETRO_KEYS:
        assert key in R.CLACOTO_RETRO_ASK
    assert R.clacoto_retro_instruction().startswith('\n\n')
    assert R.clacoto_retro_instruction('') == R.CLACOTO_RETRO_ASK


def test_out_instruction_reads_the_env_marker():
    """The OUT instruction is the configured channel's env value with the caller's paragraph gap."""
    os.environ['CLACOTO_RETRO_OUT'] = 'CONTRACT'
    try:
        assert R.clacoto_retro_out_instruction() == '\n\nCONTRACT'
    finally:
        os.environ.pop('CLACOTO_RETRO_OUT', None)
    assert R.clacoto_retro_out_instruction() == ''


def test_extract_takes_the_first_fenced_block_and_ignores_neighbours():
    """Only an exact `retro` fence counts; a retrospective fence and prose are not a block."""
    text = _answer('{"suggestions": ["one"]}', pre='a ```retrospective block\n', post='after')
    assert R.clacoto_retro_extract(text) == '{"suggestions": ["one"]}'
    assert R.clacoto_retro_extract('```retrospective\n{}\n```') is None
    assert R.clacoto_retro_extract('no fence') is None


def test_extract_accepts_a_truncated_answer():
    """An opening fence with no closing one still yields the rest of the answer."""
    assert R.clacoto_retro_extract('details\n```retro\n{"suggestions": ["x"]}') \
        == '{"suggestions": ["x"]}'


def test_normalize_keeps_the_five_key_shape_and_coerces_items():
    """Normalization fills empty keys, drops non-dict entries and rounds minutes to whole minutes."""
    normalized = R.clacoto_retro_parse(_answer(
        '{"searched_not_found": [{"query": " q ", "what_i_did_instead": " wrote ", '
        '"proposed": {"name": "Toy", "namespace": "toy_", "scope": {"kind": "project"}}}], '
        '"hand_written": [{"what": "helper", "where": "x.py", "reusable": 1}], '
        '"gate_blocks": [{"gate": "gate", "why": "why", "resolved": "ok"}], '
        '"time_sinks": [{"what": "wait", "minutes": "2.6"}], '
        '"suggestions": ["  idea  ", "", 3]}'))
    assert set(normalized) == set(R.CLACOTO_RETRO_KEYS)
    miss = normalized['searched_not_found'][0]
    assert miss['query'] == 'q' and miss['what_i_did_instead'] == 'wrote'
    assert miss['proposed'] == {'name': 'Toy', 'namespace': 'toy_', 'scope': 'project'}
    # the old `gate_blocks` / `gate` input lands as `hook_blocks` / `hook`
    assert normalized['hook_blocks'] == [{'hook': 'gate', 'why': 'why', 'resolved': 'ok'}]
    assert normalized['hand_written'][0]['reusable'] is True
    assert normalized['time_sinks'][0]['minutes'] == 3
    assert normalized['suggestions'] == ['idea', '3']


def test_normalize_accepts_new_and_old_hook_blocks_together():
    """An answer with both keys merges them; the new `hook` field wins over the old `gate`."""
    normalized = R.clacoto_retro_parse(_answer(
        '{"hook_blocks": [{"hook": "new-hook", "why": "new why"}], '
        '"gate_blocks": [{"gate": "old-gate", "why": "old why", "resolved": "fixed"}]}'))
    assert normalized['hook_blocks'] == [
        {'hook': 'new-hook', 'why': 'new why', 'resolved': ''},
        {'hook': 'old-gate', 'why': 'old why', 'resolved': 'fixed'}]


def test_normalize_accepts_an_empty_object_and_drops_a_non_object():
    """`{}` is a valid empty retro; a JSON array or broken text is not a retro."""
    assert R.clacoto_retro_parse(_answer('{}')) == {key: [] for key in R.CLACOTO_RETRO_KEYS}
    assert R.clacoto_retro_parse('```retro\n[]\n```') is None
    assert R.clacoto_retro_parse('```retro\n{"a":\n```') is None


def test_parse_tolerates_prose_around_the_json_object():
    """A real answer may surround the JSON with prose; brace balance finds the object."""
    parsed = R.clacoto_retro_parse(_answer('here: {"suggestions": ["x"]} thank you'))
    assert parsed['suggestions'] == ['x']


def test_hash_is_canonical_over_key_order():
    """The content hash dedupes the same retro regardless of JSON key order."""
    one = R.clacoto_retro_parse(_answer('{"suggestions": ["a"], "searched_not_found": []}'))
    two = R.clacoto_retro_parse(_answer('{"searched_not_found": [], "suggestions": ["a"]}'))
    assert R.clacoto_retro_hash(one) == R.clacoto_retro_hash(two)
    assert R.clacoto_retro_hash(one) != R.clacoto_retro_hash({'suggestions': ['b']})



def test_extension_channels_are_appended_and_the_owner_wins_a_duplicate(monkeypatch):
    """Extension rows join the configured list; an owner row of the same name wins, bad rows drop."""
    _channels([
        {'name': 'native', 'tool': 'Agent', 'out': '', 'in': '', 'out_field': 'prompt'},
        {'name': 'toy', 'tool': 'Bash', 'out': '^owner-toy', 'in': '^owner-toy'},
    ])
    monkeypatch.setattr(R, '_clacoto_retro_extension_channels', lambda: [
        {'name': 'native', 'tool': 'Read', 'out': '', 'in': 'ignored'},
        {'name': 'toy', 'tool': 'Read', 'out': '', 'in': 'ignored'},
        {'name': 'ext-toy', 'tool': 'Bash', 'out': r'^ext-toy\s', 'in': r'^ext-toy\s'},
        {'name': 'bad-regex', 'tool': 'Bash', 'out': '('},
        {'tool': 'Read', 'in': 'ext-only', 'out_field': ''},
    ])
    rows = R._clacoto_retro_channels_get()
    assert [row['name'] for row in rows] == ['native', 'toy', 'ext-toy']
    assert rows[1]['tool'] == 'Bash' and rows[1]['out'] == '^owner-toy'
    assert rows[2] == {'name': 'ext-toy', 'tool': 'Bash', 'out': r'^ext-toy\s',
                       'in': r'^ext-toy\s', 'out_field': 'prompt'}


def test_channel_resolution_is_memoized_and_invalidated(monkeypatch):
    """The resolved channels are reused across calls and re-resolved when the source changes."""
    _channels([{'name': 'native', 'tool': 'Agent', 'out': '', 'in': '',
                'out_field': 'prompt'}])
    calls = []
    monkeypatch.setattr(R, '_clacoto_retro_extension_channels',
                        lambda: calls.append(1) or [{'name': 'toy', 'tool': 'Bash',
                                                     'out': '^toy', 'in': '^toy'}])
    first = R._clacoto_retro_channels_get()
    second = R._clacoto_retro_channels_get()
    assert [row['name'] for row in first] == ['native', 'toy']
    assert [row['name'] for row in second] == ['native', 'toy']
    assert len(calls) == 1                      # the second call is served from the cache
    monkeypatch.setattr(R, '_clacoto_retro_extension_channels',
                        lambda: calls.append(2) or [])
    third = R._clacoto_retro_channels_get()
    assert [row['name'] for row in third] == ['native']
    assert len(calls) == 2


def test_entry_point_retro_channels_reach_the_channel_reader(monkeypatch):
    """A pip-mode clacoto.extensions registration contributes its channels to the retro reader."""
    import importlib.metadata
    from clacoto.clacoto import clacoto_extensions as ce

    class _Point:
        name = 'toy-ext'

        def load(self):
            return {'contract': 1, 'name': 'toy-ext', 'min_base_version': '0.1',
                    'retro_channels': [
                        {'name': 'toy-ext', 'tool': 'Bash', 'out': r'^toytask\s',
                         'in': r'^toytask\s'},
                    ]}

    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group=None: [_Point()] if group == ce.CLACOTO_EXTENSIONS_GROUP else [])
    monkeypatch.setattr(
        'clacoto.clacoto.clacoto_stats_sections._plugin_retro_channels', lambda: [])
    rows = R._clacoto_retro_channels_get()
    assert [row['name'] for row in rows] == ['native', 'toy-ext']
    assert rows[1]['out'] == r'^toytask\s'




def _channels(value):
    assert config_setting_set({'retro.channels': value})['ok']


def _answer(block='{"searched_not_found": []}', *, pre='', post=''):
    return f'{pre}details\n\n```retro\n{block}\n```\n{post}'
