"""`browser_scenario_rows` tests: row-by-row stitching of a list — offline, no browser.

The locator is a substitute: rows and fields are given by a map of values, and what gets checked first is —
a field is tied to its own row, not stitched by position. Real Playwright is not
needed here: all the collecting logic is in the walk of rows, the decision "record or junk", and reading
text/attribute/nested list.
"""
import asyncio

import clacoto_tools.browser.scenario.browser_scenario_rows as rows_mod
from clacoto_tools.browser.scenario.browser_scenario import BrowserScenarioField
from clacoto_tools.browser.scenario.browser_scenario_rows import browser_scenario_rows_collect


# ————— emptiness and waiting —————

def test_absent_list_is_an_empty_answer_not_an_error():
    """Not a single row — an empty list: "there are no records" is the same answer as "there are three"."""
    assert _collect(_rows([], wait_fail=True), [_field('t', '.title')]) == []
    assert _collect(_rows([]), [_field('t', '.title')]) == []


def test_first_row_is_waited_once_not_every_row():
    """We wait for the list to appear once: a wait per row would stretch the step."""
    log = []
    locator = _rows([{'.title': _Target(text='one', log=log, tag='1')},
                     {'.title': _Target(text='two', log=log, tag='2')}])
    _collect(locator, [_field('t', '.title')])
    assert len(locator.waits) == 1, 'wait_for must be exactly one for the whole list'
    assert log == ['1', '2']


# ————— stitching: a field belongs to its own row —————

def test_fields_come_from_their_own_row_not_by_position():
    """Two rows, two fields: the values do not drift apart — the stitching is structural."""
    locator = _rows([{'.name': _Target(text='first'), '.city': _Target(text='Kyiv')},
                     {'.name': _Target(text='second'), '.city': _Target(text='Lviv')}])
    got = _collect(locator, [_field('name', '.name'), _field('city', '.city')])
    assert got == [{'name': 'first', 'city': 'Kyiv'}, {'name': 'second', 'city': 'Lviv'}]


def test_text_is_read_stripped():
    """A field's text is taken with whitespace trimmed — the markup's indents do not ride into the data."""
    got = _collect(_rows([{'.t': _Target(text='  title\n  ')}]),
                   [_field('t', '.t')])
    assert got == [{'t': 'title'}]


# ————— mandatory: a record or junk —————

def test_row_without_mandatory_field_is_not_a_record():
    """A header/separator fit the row selector, but the mandatory field is absent — not a record."""
    locator = _rows([{'.title': _Target(text='Product'), '.price': _Target(text='10')},
                     {'.title': _Target(text=''), '.price': _Target(text='price')},   # header
                     {'.title': _Target(text='Another'), '.price': _Target(text='20')}])
    got = _collect(locator, [_field('title', '.title', mandatory=True),
                             _field('price', '.price')])
    assert got == [{'title': 'Product', 'price': '10'}, {'title': 'Another', 'price': '20'}]


def test_mandatory_absent_field_stops_reading_the_row():
    """The mandatory field is absent in a row — the fields after it are not read: the row is rejected."""
    log = []
    locator = _rows([{'.a': _Target(text='x', log=log, tag='a1'),
                      '.b': _Target(text='', log=log, tag='b1')},
                     {'.a': _Target(text='y', log=log, tag='a2'),
                      '.b': _Target(text='there', log=log, tag='b2')}])
    got = _collect(locator, [_field('a', '.a'), _field('b', '.b', mandatory=True),
                             _field('c', '.c')])
    assert got == [{'a': 'y', 'b': 'there', 'c': ''}]
    assert log == ['a1', 'b1', 'a2', 'b2'], 'after the refusal there is nothing to read c in the first row'


def test_optional_absent_field_is_an_empty_value():
    """No optional field in a row — an empty string in the record, not a refusal and not a dropped row."""
    got = _collect(_rows([{'.t': _Target(text='item')}]),
                   [_field('t', '.t'), _field('note', '.note')])
    assert got == [{'t': 'item', 'note': ''}]


# ————— attributes and form fields —————

def test_attribute_field_reads_the_attribute():
    got = _collect(_rows([{'.a': _Target(attr='https://x/img.png  ')}]),
                   [_field('a', '.a', attribute='href')])
    assert got == [{'a': 'https://x/img.png'}]


def test_value_attribute_reads_the_form_field():
    """`attribute == 'value'` — a form field's value, read by input_value, not by an attribute."""
    got = _collect(_rows([{'.i': _Target(inp=' ivan@example.com ')}]),
                   [_field('e', '.i', attribute='value')])
    assert got == [{'e': 'ivan@example.com'}]


def test_absent_attribute_becomes_empty_string():
    """No attribute — an empty string, not None: the journal and the comparisons read strings."""
    got = _collect(_rows([{'.a': _Target(attr=None)}]),
                   [_field('a', '.a', attribute='href')])
    assert got == [{'a': ''}]


def test_broken_field_gives_empty_not_crash():
    """Reading a field fell (the node detached) — an empty value, the collect goes on."""
    got = _collect(_rows([{'.t': _Target(text='ok'), '.bad': _Target(fail=True)},
                          {'.t': _Target(text='more'), '.bad': _Target(text='fine')}]),
                   [_field('t', '.t'), _field('bad', '.bad')])
    assert got == [{'t': 'ok', 'bad': ''}, {'t': 'more', 'bad': 'fine'}]


# ————— nested lists —————

def test_nested_fields_stay_inside_their_row():
    """A field that is a list: the nested records belong to their own row, not to the neighbor."""
    locator = _rows([
        {'.n': _Target(text='house'),
         '.g': [{'.s': _Target(text='pic1')}, {'.s': _Target(text='pic2')}]},
        {'.n': _Target(text='cottage'), '.g': [{'.s': _Target(text='pic3')}]},
    ])
    photo = _field('s', '.s')
    got = _collect(locator, [_field('n', '.n'), _field('g', '.g', fields=[photo])])
    assert got == [{'n': 'house', 'g': [{'s': 'pic1'}, {'s': 'pic2'}]},
                   {'n': 'cottage', 'g': [{'s': 'pic3'}]}]


def test_empty_nested_list_is_not_mandatory_failure():
    """An empty nested list — for mandatory that is empty: the row is not a record."""
    locator = _rows([{'.n': _Target(text='no gallery'), '.g': []},
                     {'.n': _Target(text='there'), '.g': [{'.s': _Target(text='f')}]}])
    got = _collect(locator, [_field('n', '.n'),
                             _field('g', '.g', mandatory=True, fields=[_field('s', '.s')])])
    assert got == [{'n': 'there', 'g': [{'s': 'f'}]}]


def test_depth_zero_does_not_recurse():
    """Zero depth — we do not go down: the nested field reads as an ordinary one and gives empty."""
    locator = _rows([{'.n': _Target(text='house'), '.g': [{'.s': _Target(text='pic')}]},
                     ])
    got = _collect(locator, [_field('n', '.n'),
                             _field('g', '.g', fields=[_field('s', '.s')])], depth=0)
    assert got == [{'n': 'house', 'g': ''}]


# ————— the cap on the number of rows —————

def test_rows_are_capped_at_the_limit(monkeypatch):
    """A feed with load-more must not be dragged whole: no more than the cap of rows is taken."""
    monkeypatch.setattr(rows_mod, 'BROWSER_SCENARIO_ROWS_LIMIT', 3)
    locator = _rows([{'.t': _Target(text=str(i))} for i in range(6)])
    got = _collect(locator, [_field('t', '.t')])
    assert len(got) == 3 and [r['t'] for r in got] == ['0', '1', '2']


class _Target:
    """One node inside a row: it reads as text, an attribute, or a form field."""

    def __init__(self, text=None, attr=None, inp=None, fail=False, log=None, tag=''):
        self.text, self.attr, self.inp, self.fail = text, attr, inp, fail
        self.log, self.tag = log, tag

    async def inner_text(self, timeout=0):
        self._touch()
        return self.text or ''

    async def get_attribute(self, name, timeout=0):
        self._touch()
        return self.attr

    async def input_value(self, timeout=0):
        self._touch()
        return self.inp

    def _touch(self):
        if self.fail:
            raise RuntimeError('element detached')
        if self.log is not None:
            self.log.append(self.tag)


class _Locator:
    """A substitute locator: `.first.wait_for`, count, `.nth`, `.locator` inside a row.

    The elements are either maps of rows `{selector: specification}` or one `_Target`
    (a field's locator). `.locator(sel)` inside a row hands out a nested list, a field, or
            an empty locator — "the row does not have this".
    """

    def __init__(self, items, wait_fail=False):
        self.items = items
        self.waits = []
        self._wait_fail = wait_fail
        self.first = _First(self)

    async def count(self):
        return len(self.items)

    def nth(self, index):
        return _Locator._Row(self.items[index])

    class _Row:
        def __init__(self, mapping):
            self.mapping = mapping

        def locator(self, selector):
            spec = self.mapping.get(selector)
            if spec is None:
                return _Locator([])
            if isinstance(spec, list):
                return _Locator(spec)
            return _Locator([spec])


class _First:
    """The locator's `.first`: in Playwright that is a locator too — readable like any other."""

    def __init__(self, owner):
        self.owner = owner
        self.head = owner.items[0] if owner.items else None

    async def wait_for(self, timeout=0):
        self.owner.waits.append(timeout)
        if self.owner._wait_fail or not self.owner.items:
            raise TimeoutError('the rows did not appear')

    async def inner_text(self, **kw):
        return await self.head.inner_text(**kw)

    async def get_attribute(self, name, **kw):
        return await self.head.get_attribute(name, **kw)

    async def input_value(self, **kw):
        return await self.head.input_value(**kw)


def _rows(mapping_list, wait_fail=False):
    return _Locator(mapping_list, wait_fail=wait_fail)


def _field(name, selector, **kw):
    return BrowserScenarioField(name=name, selector=selector, **kw)


def _collect(locator, fields, timeout=99, depth=3):
    return asyncio.run(browser_scenario_rows_collect(locator, fields, timeout, depth))
