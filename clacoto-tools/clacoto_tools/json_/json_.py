"""Parse an LLM answer into JSON without trusting its cleanliness.

Search: extract json from an llm answer, parse a model response with chatter, cut an object out of markdown fences
Documentation: json_out

`json_from_string` cuts everything before the first `{` and trims the tail by brace
balance, so chatter around the object and ```json fences do not break the parse. The
reverse half — printing an object for a human — is `json_out`.
"""
import json
import traceback

from clacoto_tools.logging_.logging_ import logger_info


def json_from_string(string: str, raise_on_error: bool = False) -> dict:
    """Extract a JSON object from an LLM response without trusting its cleanliness.

    Search: extract json from an llm answer, parse a model response with chatter, cut an object out of markdown fences

    The model precedes the object with chatter ("Done, blah-blah. {…}"), wraps it
    in ```json and appends text after the closing brace. The function cuts everything
    before the first `{` and drops the tail by brace balance.

    Args:
        string: response text; a ready `dict` is returned as is.
        raise_on_error: raise an exception instead of a quiet `{}`.

    Returns:
        dict: the parsed object; on failure — an empty dict.

    ⚠ Works for an **object only**. A top-level array and primitives count as an
    error and yield `{}` — silently, unless `raise_on_error` is set.
    """
    # 1. If a dict already arrived, return it right away
    if isinstance(string, dict):
        return string

    # 2. If a non-string arrived (e.g. None, int, list)
    if not isinstance(string, str):
        if raise_on_error:
            raise ValueError(f"Expected a string or dict, got type: {type(string).__name__}")
        return {}

    try:
        # Strip extra whitespace at the edges before parsing
        string_clean = string.strip()
        if not string_clean:
            return {}

        # An LLM often precedes the object with text: "Done, blah-blah. {"plan": ...}",
        # which is a parser error from the very first character. Cut everything before
        # the first '{' — the ```json wrapper goes away too, and the text after the
        # object is picked up by the 'Extra data' branch below.
        if not string_clean.startswith('{'):
            brace_pos = string_clean.find('{')
            if brace_pos > 0:
                string_clean = string_clean[brace_pos:]

        parsed = json.loads(string_clean, strict=False)

        # Guarantee that the parse result is exactly a dict
        if isinstance(parsed, dict):
            return parsed

        # If an array [ ... ] or a primitive was parsed
        error_msg = f"Expected a JSON object (dict), got {type(parsed).__name__}."
        if raise_on_error:
            raise TypeError(error_msg)

        logger_info(f"⚠️ {error_msg} Text: {string}")
        return {}

    except json.JSONDecodeError as e:
        # An LLM often appends text after the JSON — find the matching closing '}'
        # for the first '{'. This covers: `{"plan": {...}}\n\nCheck: ...`
        if 'Extra data' in str(e):
            depth = 0
            match_end = -1
            in_string = False
            escape_next = False
            for i, ch in enumerate(string_clean):
                if escape_next:
                    escape_next = False
                    continue
                if ch == '\\':
                    escape_next = True
                    continue
                if ch == '"' and not escape_next:
                    in_string = not in_string
                    continue
                if in_string:
                    continue
                if ch == '{':
                    depth += 1
                elif ch == '}':
                    depth -= 1
                    if depth == 0:
                        match_end = i
                        break
            if match_end > 0:
                try:
                    parsed = json.loads(string_clean[:match_end+1], strict=False)
                    if isinstance(parsed, dict):
                        return parsed
                except Exception:
                    pass

        backtrace = traceback.format_exc()
        logger_info(
            f"❌ Failed to parse json: {e}, string: {string}\n"
            f"Full traceback:\n{backtrace}"
        )

        # If the flag is set, re-raise the error
        if raise_on_error:
            raise

        return {}