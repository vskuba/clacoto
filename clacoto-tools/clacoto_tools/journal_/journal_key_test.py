"""Tests for `journal_key`: the fingerprint — the same for the same error, different for another.

Pure text logic with no external world: striking out uuids, addresses and numbers,
the first line, truncation by column length.
"""
import hashlib
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path; we rearrange the paths the same
# way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

from clacoto.journal_.journal_key import journal_key, JOURNAL_KEY_MESSAGE_MAX

UUID_A = '3f2504e0-4f89-11d3-9a0c-0305e82c3301'
UUID_B = '2c1b3d4e-5f6a-7b8c-9d0e-1f2a3b4c5d6e'


# ————— changing pieces are struck out —————

def test_uuid_does_not_split_the_key():
    """Two uuids in the text — the same error: the journal folds them into one line."""
    assert journal_key(message=f'session {UUID_A} not found') == \
        journal_key(message=f'session {UUID_B} not found')


def test_uppercase_uuid_is_masked_too():
    """uuid case does not matter: the mask is case-insensitive."""
    assert journal_key(message=f'session {UUID_A.upper()} gone') == \
        journal_key(message=f'session {UUID_B} gone')


def test_memory_addresses_are_masked():
    """`at 0x7f…` would spread one error across lines — the address must be struck out."""
    assert journal_key(message='<Task 1> at 0x7f9c2a1b0> failed') == \
        journal_key(message='<Task 1> at 0x7faa00ff0> failed')


def test_three_digit_numbers_masked():
    """A task number is an id: "5219" and "5220" — one error, not two."""
    assert journal_key(message='task 5219 not found') == \
        journal_key(message='task 5220 not found')


def test_two_digit_numbers_stay_distinct():
    """Two digits are kept on purpose: "code 42" and "code 43" — different errors."""
    assert journal_key(message='failure, code 42') != \
        journal_key(message='failure, code 43')


def test_mixed_variables_collapse_to_one_key():
    """One error with id, address and duration — one whole fingerprint."""
    a = journal_key(message='task 5219 at 0x7f9ab1 done in 1234 ms')
    b = journal_key(message='task 5221 at 0x7fbb00 done in 987 ms')
    assert a == b


def test_cyrillic_message_is_stable():
    """UTF-8 goes into the error text without a crash and is also cleaned by the rules."""
    assert journal_key(message='задача 5219 упала: переполнение') == \
        journal_key(message='задача 5220 упала: переполнение')


# ————— message shape —————

def test_only_first_line_matters():
    """A glued traceback must not spread by addresses: take the first line."""
    a = journal_key(message='task 5219 not found\nTraceback...\n'
                            'File "/usr/lib/python3/site-packages/x.py", line 9, '
                            'in run at 0x7f11')
    b = journal_key(message='task 5220 not found\nTraceback...\n'
                            'File "/opt/other/y.py", line 77, in go at 0x7f22')
    assert a == b


def test_message_is_stripped():
    """Trailing spaces and line breaks are not an error distinction."""
    assert journal_key(message='  boom  \n') == journal_key(message='boom')


def test_message_beyond_column_is_dropped():
    """The fingerprint is computed on what fits the column: the tail beyond 2000 chars is no distinction."""
    tail_a = 'x' * JOURNAL_KEY_MESSAGE_MAX + '_tail_first'
    tail_b = 'x' * JOURNAL_KEY_MESSAGE_MAX + '_tail_second'
    assert journal_key(message=tail_a) == journal_key(message=tail_b)
    # the beginning, on the contrary, matters
    assert journal_key(message=tail_a) != \
        journal_key(message='y' * JOURNAL_KEY_MESSAGE_MAX + '_tail_first')


# ————— parts and key shape —————

def test_parts_are_kept_verbatim():
    """parts are keys, not prose: numbers in them are not struck out."""
    assert journal_key('task-5219', message='boom') != \
        journal_key('task-5220', message='boom')


def test_part_order_matters():
    """Different part order — different fingerprint: the join goes in place."""
    assert journal_key('server', 'uvicorn', message='boom') != \
        journal_key('uvicorn', 'server', message='boom')


def test_empty_and_none_inputs_are_the_same_key():
    """`None` and empty are one: None must not give a separate line anywhere."""
    assert journal_key(None, message=None) == journal_key('', message='')
    assert journal_key(message='') != journal_key('logger', message='')


def test_key_is_deterministic_32_hex():
    """32 hexadecimal characters and call repeatability — the column contract."""
    key = journal_key('job', message='boom 42')
    assert len(key) == 32 and all(one in '0123456789abcdef' for one in key)
    assert key == journal_key('job', message='boom 42')
    assert key == hashlib.md5('job|boom 42'.encode('utf-8')).hexdigest()
