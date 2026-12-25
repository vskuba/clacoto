"""Tests for the old address of `code_dotted`: the function lives in clacoto-tools now."""
from clacoto.code_.code_dotted import code_dotted_name
from clacoto_tools.code_.code_dotted import code_dotted_name as moved_name


def test_old_address_is_the_same_function():
    """The old `clacoto.code_.code_dotted` address re-exports the one definition."""
    assert code_dotted_name is moved_name
