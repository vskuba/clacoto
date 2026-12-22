"""Tests of `uvicorn_validation`: a list of pydantic errors — one phrase in human words.

The module is pure, without network: what is checked is the translation by meaning (the
type + the field's name, not pydantic's English text), field names from the dictionary and
foreign ones as is, the cut-off after three, deduplication, the capitalized first letter
and the handler's `detail` answer."""
import asyncio
import json

import pytest

from clacoto_tools.uvicorn_.uvicorn_validation import (uvicorn_validation_handler,
                                         uvicorn_validation_message)


# ————— one error —————

def test_uvicorn_validation_missing_field_in_our_words():
    """`missing` — "Fill in the password": the name dictionary, not the English msg."""
    assert uvicorn_validation_message([_error('missing', 'body', 'password')]) \
        == 'Fill in the password'


def test_uvicorn_validation_too_short_is_missing():
    """An empty string and `string_too_short` are the same thing for a human."""
    assert uvicorn_validation_message(
        [_error('string_too_short', 'body', 'username', min_length=1)]) \
        == 'Fill in the login'


def test_uvicorn_validation_names_limit_of_length():
    """About a long value — with the numeric bound from ctx, not "too long" bare."""
    assert uvicorn_validation_message(
        [_error('string_too_long', 'body', 'note', max_length=200)]) \
        == 'Note: value too long (at most 200 characters)'


def test_uvicorn_validation_number_fields():
    """Not a number, below the bound — in words and with the name, bounds from ctx."""
    assert uvicorn_validation_message([_error('int_parsing', 'query', 'limit')]) \
        == 'Count: a number is required'
    assert uvicorn_validation_message(
        [_error('greater_than_equal', 'body', 'seconds', ge=0)]) \
        == 'Listening time: the value must be at least 0'
    assert uvicorn_validation_message(
        [_error('greater_than', 'body', 'seconds', gt=5)]) \
        == 'Listening time: the value must be greater than 5'


def test_uvicorn_validation_unfamiliar_kind_still_names_field():
    """The error's kind is unfamiliar — a general phrase, but with the field's name: silence is worse."""
    assert uvicorn_validation_message(
        [_error('extra_forbidden', 'body', 'site_id')]) == 'Site: invalid value'


def test_uvicorn_validation_broken_json_body():
    """The body is not JSON — about the body, not about a field: loc here is empty."""
    assert uvicorn_validation_message([_error('json_invalid', 'body')]) \
        == 'The request body did not parse as JSON'


# ————— field names and paths —————

def test_uvicorn_validation_drops_where_and_keeps_what():
    """`body`/`query`/`path`/`header` — "where", a human does not need it; an index — neither."""
    assert uvicorn_validation_message([_error('missing', 'header', 'site_id')]) \
        == 'Fill in the site'
    assert uvicorn_validation_message(
        [_error('missing', 'body', 'items', 0, 'to')]) == 'Fill in the contact number'


def test_uvicorn_validation_unknown_field_shown_as_is():
    """The field is not in the dictionary — show the technical name: it is better than "field"."""
    assert uvicorn_validation_message([_error('missing', 'body', 'custom_thing')]) \
        == 'Fill in the custom_thing'


def test_uvicorn_validation_without_field_name():
    """There is no name at all — "field", the phrase does not break off."""
    assert uvicorn_validation_message([_error('missing', 'body')]) \
        == 'Fill in the field'


# ————— a list of errors —————

def test_uvicorn_validation_joins_distinct_parts():
    """Several fields — one phrase over a semicolon, the order as in the answer."""
    got = uvicorn_validation_message([_error('missing', 'body', 'password'),
                                      _error('int_parsing', 'query', 'limit')])
    assert got == 'Fill in the password; count: a number is required'


def test_uvicorn_validation_dedups_repeats():
    """The same phrase twice does not grate on the eye: the duplicate is dropped."""
    got = uvicorn_validation_message([_error('missing', 'body', 'username'),
                                      _error('string_too_short', 'body', 'login',
                                             min_length=1)])
    assert got == 'Fill in the login'


def test_uvicorn_validation_stops_after_three():
    """Past three a human does not read — show the first ones, the rest silently overboard."""
    got = uvicorn_validation_message([_error('missing', 'body', 'password'),
                                      _error('int_parsing', 'query', 'limit'),
                                      _error('json_invalid', 'body'),
                                      _error('missing', 'body', 'site_id')])
    assert got.split('; ') == ['Fill in the password', 'count: a number is required',
                               'the request body did not parse as JSON']
    assert 'site' not in got.split('; ')


def test_uvicorn_validation_empty_says_something():
    """There is no list at all — not an empty string into the form, but a general phrase,
    capitalized like every other one."""
    assert uvicorn_validation_message([]) == 'Check that the fields are filled in'
    assert uvicorn_validation_message(None) == 'Check that the fields are filled in'


# ————— the answer —————

def test_uvicorn_validation_handler_returns_detail():
    """The answer — the same `{'detail': …}` as the other refusals: the page parses nothing."""
    exc = RequestValidationError([{'type': 'missing', 'loc': ['body', 'password'],
                                   'msg': 'Field required', 'input': None}])
    response = asyncio.run(uvicorn_validation_handler(None, exc))
    assert response.status_code == 422
    assert json.loads(response.body) == {'detail': 'Fill in the password'}


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays."""
    global RequestValidationError
    from fastapi.exceptions import RequestValidationError
    yield


def _error(kind, *loc, **ctx):
    error = {'type': kind, 'loc': list(loc), 'msg': 'English pydantic text'}
    if ctx:
        error['ctx'] = ctx
    return error
