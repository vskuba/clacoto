"""Vision with a structured answer: image -> model -> parsed object.

Search: vision with a structured answer, image to parsed json not prose, tags and fields from a picture
Documentation: ai_vision

Separate from `ai_vision.py` because it answers a different question. That one gives
prose — to a human in the log, in a report, by eye. Here the answer is put into columns and
fields: shot description and tags, measurements, a list of what was found.

Turning prose into data is always the same, and assembling it anew in every
project is pointless: ask for JSON, strip the ```json framing and the chatter around,
parse, and on an unclear answer re-ask exactly once. Parsing is taken by
`json_from_string` — it was originally written for LLM answers and does not
count on their cleanliness.

⚠ **Fields are named in the request.** The model does not guess the schema: do not name the fields —
it will invent its own, and different ones each time. A "describe the photo" request gives now `caption`,
now `text`, now `summary`, and there will be nothing to fill the column with.

⚠ **An empty dict is never returned from here.** "The model could not" and "there is
nothing in the shot" are different outcomes, and the first must be a refusal: a quiet `{}`
lands in the database as a trustworthy "nothing" and is never revisited.

The whole topic — `clacoto-tools/docs/tool/ai_vision.md`.
"""

import asyncio

from clacoto_tools.ai_.vision.ai_vision import ai_vision_describe

# The format requirement is appended to the caller's request. A separate constant,
# because it is part of the contract, not part of the question: the question is changed by the caller,
# the format — not.
AI_VISION_JSON_DEMAND = (
    'Answer with a JSON object only, no explanations before or after and no markdown '
    'framing. Strings — in double quotes.'
)


async def ai_vision_json(image: bytes, prompt: str, model_name: str = '',
                         max_tokens: int = 2500, timeout: float = 180.0,
                         out: dict | None = None) -> dict:
    """Description, tags and other fields from an image — as ready JSON, not prose.

    Search: fields and tags from an image as json, structured answer of a vision model, parse the vision reply into an object

    For cases when the model answer is put into database columns: what is depicted,
    which tags, what was found. The prose of `ai_vision_describe` is unfit for this —
    it would have to be parsed on every caller's side.

    Args:
        image: image bytes of any format — normalized inside
            (`ai_vision_normalize`, see its note on RGBA-PNG).
        prompt: what we ask about. **Name the fields right here** — see the header.
        model_name: model with the service prefix; empty — as in `ai_vision_describe`.
        max_tokens: answer ceiling.
        timeout: seconds for **one** request; a re-ask costs as much again.
        out: `url` and `status` of the last request, as in `ai_vision_describe`.

    Returns:
        The parsed model answer object.

    Raises:
        RuntimeError: the model answered with a non-object even on the second try; the service
            refused or returned emptiness (from `ai_vision_describe`).
        ValueError: the service in the model name is unknown.

    ⚠ **Only a top-level object fits** (a `json_from_string` restriction).
    Need a list — ask for it **as a field**: `{"tags": [...]}`, not a bare array.

    ⚠ **A re-ask costs a second model call.** On a local machine this is
    seconds and not scary; on a paid service — double price for every
    unclear answer, and if such come in a row, the trouble is in the request, not the
    model: name the fields more precisely.
    """
    from clacoto_tools.json_.json_ import json_from_string

    ask = f'{prompt}\n\n{AI_VISION_JSON_DEMAND}'
    answer = await ai_vision_describe(image, ask, model_name, max_tokens, timeout, out)
    parsed = json_from_string(answer)

    if not parsed:
        # Re-ask naming the trouble: "return only JSON" into the void works
        # worse than the same request together with an indication that the previous answer
        # did not parse.
        again = (f'{ask}\n\nThe previous answer did not parse as JSON. '
                 f'Return only a JSON object, no explanations before or after.')
        answer = await ai_vision_describe(image, again, model_name, max_tokens, timeout, out)
        parsed = json_from_string(answer)

    if not parsed:
        raise RuntimeError(f'Vision: the model twice answered with a non-JSON object: {answer[:200]}')
    return parsed


def ai_vision_json_wait(image: bytes, prompt: str, model_name: str = '',
                        max_tokens: int = 2500, timeout: float = 180.0) -> dict:
    """Synchronous entry into `ai_vision_json` — for scripts, CLI and tests.

    Search: sync structured vision for scripts, blocking vision json call, structured image read from a script

    Must not be used inside the engine event loop: an own loop is not started
    when a foreign one already spins — there a direct `await ai_vision_json(...)`.
    """
    return asyncio.run(ai_vision_json(image, prompt, model_name, max_tokens, timeout))


if __name__ == '__main__':
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(
        description='Ask a vision model about an image and get JSON.',
        epilog="example: ai.vision.ai_vision_json shot.png 'fields: description, tags'")
    parser.add_argument('path', help='image file; `-` — bytes from stdin')
    parser.add_argument('prompt', nargs='+', help='request; name the fields in it')
    parser.add_argument('--model', default='', help='model with the service prefix')
    parser.add_argument('--tokens', type=int, default=2500, help='answer ceiling')
    parser.add_argument('--timeout', type=float, default=180.0, help='seconds per request')
    ns = parser.parse_args()

    raw = sys.stdin.buffer.read() if ns.path == '-' else open(ns.path, 'rb').read()
    try:
        got = ai_vision_json_wait(raw, ' '.join(ns.prompt), model_name=ns.model,
                                  max_tokens=ns.tokens, timeout=ns.timeout)
        print(json.dumps(got, ensure_ascii=False, indent=2))
    except (RuntimeError, ValueError, OSError) as err:
        raise SystemExit(f'error: {err}')
