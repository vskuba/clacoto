"""Tests for the declarations of this repository: the core and the tools name their checks and data.

Search: repository checks declared test, repository data declared test, core and tools declarations.
"""
from clacoto_tools.check_.checks_record import CheckRecord, DataRecord


def test_this_repository_declares_nonempty_checks_and_data():
    """Both packages declare nonempty checks and data covering the required commands."""
    from clacoto.check_.checks import CHECKS
    from clacoto.data_.data import DATA
    from clacoto_tools.check_.checks import CHECKS as TOOL_CHECKS
    from clacoto_tools.data_.data import DATA as TOOL_DATA
    assert CHECKS and all(isinstance(one, CheckRecord) for one in CHECKS)
    assert DATA and all(isinstance(one, DataRecord) for one in DATA)
    assert TOOL_CHECKS and all(isinstance(one, CheckRecord) for one in TOOL_CHECKS)
    assert TOOL_DATA and all(isinstance(one, DataRecord) for one in TOOL_DATA)
    names = {one.name for one in (*CHECKS, *DATA, *TOOL_CHECKS, *TOOL_DATA)}
    assert {'find-empty', 'hook-event', 'settings', 'search-memory',
            'journal', 'statistics-journal'} <= names
