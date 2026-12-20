"""Tests of the one retro contract: instruction, fenced parser, normalization and content hash.

Search: retro contract tests, retro parser tests, retro instruction shape tests.
"""
import os

from clacoto.clacoto import clacoto_retro as R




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
    assert normalized['hand_written'][0]['reusable'] is True
    assert normalized['time_sinks'][0]['minutes'] == 3
    assert normalized['suggestions'] == ['idea', '3']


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



def _answer(block='{"searched_not_found": []}', *, pre='', post=''):
    return f'{pre}details\n\n```retro\n{block}\n```\n{post}'
