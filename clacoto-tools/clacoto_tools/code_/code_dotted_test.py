"""Checks for `code_dotted`: the chain spells its dots, a non-name says empty — offline.

The walk answers what callers match against — name tables, reference lists — so
what gets checked is the exact dotted text, the bare name, and the empty answer
of everything not rooted in a name.
"""
import ast

from clacoto_tools.code_.code_dotted import code_dotted_name


def test_code_dotted_name_attribute_chain_spells_its_dots():
    """A call target `sys.exit` reads as the dotted text it is written with."""
    assert code_dotted_name(_func_of('sys.exit(1)')) == 'sys.exit'
    assert code_dotted_name(_func_of('self.store.save(x)')) == 'self.store.save'


def test_code_dotted_name_bare_name_is_itself():
    """A call on a plain name answers the name, no dots to add."""
    assert code_dotted_name(_func_of('run(x)')) == 'run'


def test_code_dotted_name_name_node_reads_its_id():
    """Not only call targets: a bare `Name` expression is a name too."""
    assert code_dotted_name(_expr_of('x')) == 'x'


def test_code_dotted_name_chain_rooted_in_a_call_is_no_name():
    """`f().x` walks back to a result, not a name — empty, there is nothing to match."""
    assert code_dotted_name(_expr_of('f().x')) == ''


def test_code_dotted_name_chain_rooted_in_an_element_is_no_name():
    """`a[0].b` walks back to an element — empty for the same reason."""
    assert code_dotted_name(_expr_of('a[0].b')) == ''


def test_code_dotted_name_stranger_input_answers_empty():
    """A literal, a constant or `None` instead of a node is simply not a name."""
    assert code_dotted_name(_expr_of('42')) == ''
    assert code_dotted_name(None) == ''


def test_old_address_is_the_same_function():
    """The old `clacoto.code_.code_dotted` address re-exports the one definition."""
    from clacoto.code_.code_dotted import code_dotted_name as old_name

    assert old_name is code_dotted_name


def _func_of(source: str):
    """The `func` node of the sole call in the source."""
    return ast.parse(source).body[0].value.func


def _expr_of(source: str):
    """The sole expression statement's value node."""
    return ast.parse(source).body[0].value
