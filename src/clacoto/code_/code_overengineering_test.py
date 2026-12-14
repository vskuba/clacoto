"""Tests of overengineering signs on fixture files (no network)."""
import textwrap

from clacoto.code_.code_overengineering import code_overengineering, code_overengineering_format


def test_passthrough_wrapper_found(tmp_path):
    """An old name kept as a wrapper after a rename — a second name for one action."""
    found = _scan(tmp_path, '''
        from other import report_send

        def report_daily_send(chat_id, period):
            """Send the report."""
            return report_send(chat_id, period)
    ''')
    assert _kinds(found) == [('passthrough', 'report_daily_send')]


def test_wrapper_that_adds_value_or_is_a_door_is_not_passthrough(tmp_path):
    """Its own value, a protocol dunder, and a public door to a private implementation — not findings."""
    found = _scan(tmp_path, '''
        def a(x):
            return b(x, 1)

        def c(x):
            return _impl(x)

        class Ctx:
            async def __aexit__(self, *exc):
                return await self._ctx.__aexit__(*exc)

        def _impl(x):
            return x
    ''')
    assert [one for one in found if one['kind'] == 'passthrough'] == []


def test_fixed_param_never_overridden_and_always_same(tmp_path):
    """An option nobody uses, and a parameter that is always passed the same."""
    found = _scan(tmp_path, '''
        def run():
            _crop('a')
            _crop('b')
            _face(1, mode='fast')
            _face(2, mode='fast')

        def _crop(path, quality=55):
            return path, quality

        def _face(x, mode='slow'):
            return x, mode
    ''')
    names = [one['name'] for one in found if one['kind'] == 'fixed_param']
    assert names == ['_crop(quality)', '_face(mode)']


def test_fixed_param_skips_none_variables_and_public(tmp_path):
    """`None` is a substitution point for tests, a variable means different values, a public one cannot be judged."""
    found = _scan(tmp_path, '''
        def run(size):
            _cli()
            _face(size)
            _face(size)
            public()

        def _cli(argv=None):
            return argv

        def _face(det=640):
            return det

        def public(x=1):
            return x
    ''')
    assert [one for one in found if one['kind'] == 'fixed_param'] == []


def test_single_impl_abstraction_counts_heirs_in_root(tmp_path):
    """An ABC with one heir — a finding; with two — not; a null-object from `pass` — not an abstraction."""
    found = _scan(tmp_path, '''
        from abc import ABC, abstractmethod

        class Lonely(ABC):
            @abstractmethod
            def go(self): ...

        class Shared(ABC):
            @abstractmethod
            def go(self): ...

        class Quiet:
            def info(self, *a):
                pass
    ''', extra={'impl.py': '''
        from mod import Lonely, Shared

        class OnlyOne(Lonely):
            def go(self): return 1

        class First(Shared):
            def go(self): return 1

        class Second(Shared):
            def go(self): return 2
    '''})
    single = [one for one in found if one['kind'] == 'single_impl']
    assert [one['name'] for one in single] == ['Lonely']
    assert 'OnlyOne' in single[0]['hint']


def test_class_as_function(tmp_path):
    """`__init__` and one method — state for the sake of a single call."""
    found = _scan(tmp_path, '''
        class Sender:
            def __init__(self, chat):
                self.chat = chat

            def send(self, text):
                return self.chat, text
    ''')
    assert _kinds(found) == [('class_as_function', 'Sender')]


def test_broken_file_skipped_and_format(tmp_path):
    """An unparseable file does not break the run; the empty report is said in words."""
    assert _scan(tmp_path, 'def (:\n') == []
    assert code_overengineering_format([]) == 'No signs were found.'


def _scan(tmp_path, code, name='mod.py', extra=None):
    """Put the code in a file and run the tool over the directory."""
    (tmp_path / name).write_text(textwrap.dedent(code), encoding='utf-8')

    for other, text in (extra or {}).items():
        (tmp_path / other).write_text(textwrap.dedent(text), encoding='utf-8')

    return code_overengineering([tmp_path / name], root=tmp_path)


def _kinds(found):
    return sorted((one['kind'], one['name']) for one in found)
