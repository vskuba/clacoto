"""Field-validation errors — in human language.

Search: field validation errors in human language, pydantic error list to one phrase, readable message for bad input
Documentation: uvicorn_panel

FastAPI answers bad input with a list of objects: `[{"type": "string_too_short",
"loc": ["body", "password"], "msg": "String should have at least 1 character", …}]`.
For a client that is exhaustive, for a human it is not: the page honestly printed this
sheet straight into the login form.

Here it turns into one phrase: "Fill in the password". The same format as the other
refusals (`{"detail": "…"}`), so the page shows it as is, parsing nothing.

**A translation by meaning, not by the message dictionary.** We look at the error's type
and the field's name, not at pydantic's English text: the text changes from version to
version, the type and the path do not.
"""

from __future__ import annotations

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# fastapi (~60 MB RSS, logfire and requests behind it) at call time, not at import:
# Request and RequestValidationError live in annotations only (strings, via __future__);
# status and JSONResponse are used in the handler at run time. The public names stay.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Request': ('fastapi', 'Request'),
    'status': ('fastapi', 'status'),
    'RequestValidationError': ('fastapi.exceptions', 'RequestValidationError'),
    'JSONResponse': ('fastapi.responses', 'JSONResponse'),
})

# How a field is called for a human. What is not in the list is shown as is:
# "site_id" in the message is better than silence about where exactly the error is.
UVICORN_VALIDATION_FIELDS = {
    'username': 'login',
    'password': 'password',
    'login': 'login',
    'site_id': 'site',
    'note': 'note',
    'text': 'message text',
    'to': 'contact number',
    'seconds': 'listening time',
    'scenario_id': 'scenario',
    'session_id': 'browser session',
    'auto_answer': 'auto-answer',
    'auto_answer_only': 'contact list',
    'limit': 'count',
}

# What to say about each kind of error. `missing` and `string_too_short` with a lower
# bound of one character are the same thing for a human: the field is not filled in.
UVICORN_VALIDATION_TEXTS = {
    'missing': 'fill in the {field}',
    'string_too_short': 'fill in the {field}',
    'string_too_long': '{field}: value too long (at most {limit} characters)',
    'value_error': '{field}: invalid value',
    'int_parsing': '{field}: a number is required',
    'float_parsing': '{field}: a number is required',
    'bool_parsing': '{field}: "yes" or "no" required',
    'greater_than': '{field}: the value must be greater than {limit}',
    'greater_than_equal': '{field}: the value must be at least {limit}',
    'less_than_equal': '{field}: the value must be at most {limit}',
    'json_invalid': 'the request body did not parse as JSON',
}

# What we answer with when the error's kind is unfamiliar. A general phrase with the
# field's name is better than pydantic's English sheet.
UVICORN_VALIDATION_FALLBACK = '{field}: invalid value'

# How many errors we show. Past three a human does not read anyway, and a two-field
# form would not give that many.
UVICORN_VALIDATION_MAX = 3


def uvicorn_validation_message(errors: list) -> str:
    """A list of pydantic errors → one phrase for a human.

    Search: pydantic errors to one phrase for a human, bad input explained in words, which field is wrong and how
    """
    parts = []
    for error in (errors or [])[:UVICORN_VALIDATION_MAX]:
        text = _error_text(error)
        if text and text not in parts:
            parts.append(text)

    if not parts:
        parts = ['check that the fields are filled in']

    # The first letter capitalized — the phrase lands right in the form, not in the
    # middle of someone else's sentence.
    message = '; '.join(parts)

    return message[0].upper() + message[1:]


async def uvicorn_validation_handler(request: Request, exc: RequestValidationError):
    """The answer to bad input: the same `detail` as the other refusals have.

    Search: answer to bad input like other refusals, detail shaped validation error, unify validation response
    """
    _lazy('JSONResponse', 'status')
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        content={'detail': uvicorn_validation_message(exc.errors())})


def _error_text(error: dict) -> str:
    """One pydantic error → a phrase. If it cannot be parsed — a general one, but with the field's name."""
    field = _field_name(error.get('loc') or ())
    kind = str(error.get('type') or '')
    template = UVICORN_VALIDATION_TEXTS.get(kind, UVICORN_VALIDATION_FALLBACK)

    context = error.get('ctx') or {}
    limit = context.get('max_length', context.get('min_length', context.get('ge', context.get('gt', ''))))

    return template.format(field=field, limit=limit)


def _field_name(loc) -> str:
    """The field's human name from the error's path.

    The path arrives in full (`['body', 'password']`), and its first piece — "where
    exactly" (`body`, `query`, `path`) — a human does not need: they already see which
    form they are filling in.
    """
    parts = [str(part) for part in loc if str(part) not in ('body', 'query', 'path', 'header')]
    name = parts[-1] if parts else ''

    return UVICORN_VALIDATION_FIELDS.get(name, name or 'field')
