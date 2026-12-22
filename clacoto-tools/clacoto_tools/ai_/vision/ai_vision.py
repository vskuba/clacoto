"""
Vision: image -> model -> text, by raw HTTP bypassing pydantic-ai.

Search: vision image to text over raw http, ask a vision model what is in the image, one shot image description
Documentation: ai_vision

Two practical lessons, both grown on a live llama.cpp server.

**JPEG without alpha is mandatory.** Screen capture tools (Android
`screencap`, browser clipboard) give RGBA-PNG, and local mtmd servers
(llama.cpp) read neither it nor WebP: they answer
`400 "Failed to load image or audio file"`. Checked live on one shot:
JPEG — OK, WebP — that very 400. So any input is first brought to
RGB-JPEG — `ai_vision_normalize`, and only so it goes to the model.

**The model is addressed by name, as everywhere in `ai/`.** Address and key are taken from
the service strategy (`raw_endpoint`), vision works with any registry
provider, not only local. The model name is ordinary, with the service prefix:
`local/qwen-large`; its tail goes into the request body via the strategy's `raw_model` —
strict servers (vLLM) know only the name they raised the model under, and answer
the registry one with 404. Thinking is silenced by the strategy field
(`raw_body_no_thinking`): a thinking model feeds the answer budget
to the inner monologue and returns empty `content`.

The request is raw: pydantic-ai is excessive here — one question to one image,
one POST, one answer field.
"""
import argparse
import asyncio
import base64
import io
import sys

import httpx
from PIL import Image

from clacoto_tools.config_.config_ import config_get

# Default model if not named by the call or in `.env`: the size of our
# machine the projector (mmproj) is attached to. Override —
# `AI_VISION_MODEL_NAME`, the name as always, with the service prefix.
AI_VISION_DEFAULT_MODEL = 'local/qwen-large'

# Long-side limit. Local vision models take image tokens
# by frame area: a 1080x2400 shot inflates the prefill to thousands of tokens. 1600 px —
# a compromise: screen text reads, the run does not crawl.
AI_VISION_MAX_SIDE = 1600

# Default request; the caller almost always wants exactly detailed reading,
# not a monosyllabic "something is there".
AI_VISION_DEFAULT_PROMPT = (
    'Describe in detail what is depicted: transcribe all inscriptions exactly, '
    'buttons and fields — with their states. Do not invent what is unreadable.'
)


def ai_vision_normalize(image: bytes, max_side: int = AI_VISION_MAX_SIDE) -> bytes:
    """
    Bring an image of any format to RGB-JPEG suitable for vision models.

    Search: image to rgb jpeg for vision, shrink the long side for the model, prepare a picture for a vision request

    Removes the alpha channel (local servers reject RGBA-PNG shots and WebP —
    see the module header) and shrinks the long side to `max_side` — frame area
    is paid on local models.

    Args:
        image: input file bytes (PNG, JPEG, WebP — anything Pillow reads).
        max_side: long-side limit in pixels; 0 — do not shrink.

    Returns:
        JPEG bytes without alpha.
    """
    img = Image.open(io.BytesIO(image))
    img.load()

    if img.mode != 'RGB':
        img = img.convert('RGB')

    if max_side and max(img.size) > max_side:
        ratio = max_side / max(img.size)
        img = img.resize((round(img.width * ratio), round(img.height * ratio)), Image.LANCZOS)

    out = io.BytesIO()
    img.save(out, 'JPEG', quality=88)
    return out.getvalue()


async def ai_vision_describe(image: bytes, prompt: str = '', model_name: str = '',
                             max_tokens: int = 2500, timeout: float = 180.0,
                             out: dict | None = None) -> str:
    """
    Ask the vision model what is in the image — one run, no history.

    Search: what is in this image one shot, ask the vision model about a picture, describe an image with a prompt

    Normalizes the image to JPEG (see the module header), takes address and key from
    the service strategy by the model name prefix.

    Args:
        image: image bytes (any Pillow-readable format).
        prompt: question about the image; empty — detailed description with transcription.
        model_name: model with the service prefix — `local/qwen-large`; empty —
            `AI_VISION_MODEL_NAME` from the environment, then `local/qwen-large`.
        max_tokens: answer ceiling. 1200 did not survive detailed reading of a whole
            phone screen — the model describes every folder with a paragraph; the ceiling
            is generous, it does not slow a short answer, and the server context
            (local — 131072) accepts it with room.
        timeout: seconds for the whole request; a local model on a big image
            thinks slowly, the generous default timeout is not accidental.
        out: `url` (where the request went) and `status` (answer code) are put here —
            the run log needs them, and they live nowhere else: the address
            here diverges from the model name, and the code no one but this request
            knows. Set on refusal too — a break must also be visible.

    Returns:
        The model answer text.

    Raises:
        ValueError: the service in the model name is unknown or the address not found.
        RuntimeError: the service answered with an error or an empty answer.
    """
    name = str(model_name or config_get('AI_VISION_MODEL_NAME') or AI_VISION_DEFAULT_MODEL)
    # The provider registry is heavy (`pydantic_ai` rides through it), and it is needed
    # only here, at the model call; `ai_vision_normalize` lives without it
    # in lean environments where the LLM stack was not installed.
    from clacoto_tools.ai_.provider.ai_provider_registry import ai_provider_registry_get

    model_clean = name.partition('/')[2]  # ask the strategy for the address by full name, the request gets the name from the strategy's raw_model
    provider = ai_provider_registry_get(name)
    if not provider:
        raise ValueError(f"Vision: model service '{name}' not found in the provider registry.")

    base_url, api_key = provider.raw_endpoint(model_clean)
    if not base_url:
        raise ValueError(f"Vision: no address for model '{name}' — check .env "
                         f"(for the local server — LLM_<SIZE>_API_URL).")

    body = {
        'model': provider.raw_model(model_clean),
        'max_tokens': max_tokens,
        'temperature': 0.2,
        'messages': [{'role': 'user', 'content': [
            {'type': 'text', 'text': prompt or AI_VISION_DEFAULT_PROMPT},
            {'type': 'image_url', 'image_url': {
                'url': 'data:image/jpeg;base64,'
                       + base64.b64encode(ai_vision_normalize(image)).decode()}},
        ]}],
    }
    body.update(provider.raw_body_no_thinking())

    base_urls = [base_url]
    fallback_url = str(config_get('LLM_VISION_API_URL_FALLBACK') or '').strip()
    if fallback_url:
        base_urls.append(fallback_url)

    for attempt, base in enumerate(base_urls):
        url = f'{base.rstrip("/")}/chat/completions'
        if out is not None:
            out['url'] = url   # before the request: on a network break at least the target is visible
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, json=body,
                                         headers={'Authorization': f'Bearer {api_key}'})
            break
        except (httpx.ConnectError, httpx.ConnectTimeout):   # switched off; a slow answer is not a reason
            if attempt == len(base_urls) - 1:
                raise

    if out is not None:
        out['status'] = resp.status_code   # and failure too: the log survives not only success

    if resp.status_code != 200:
        raise RuntimeError(
            f"Vision: model '{name}' answered {resp.status_code}: {resp.text[:300]}")

    content = ((resp.json().get('choices') or [{}])[0].get('message') or {}).get('content') or ''
    if not content.strip():
        raise RuntimeError(f"Vision: model '{name}' returned an empty answer "
                           f"(did thinking eat the whole budget?).")
    return content


def ai_vision_describe_wait(image: bytes, prompt: str = '', model_name: str = '',
                            max_tokens: int = 2500, timeout: float = 180.0) -> str:
    """
    Synchronous entry into `ai_vision_describe` — for scripts, CLI and tests.

    Search: sync image description for scripts, describe an image from a script or cli, blocking vision call

    Must not be used inside the engine event loop: an own loop is not started
    when a foreign one already spins — there a direct `await ai_vision_describe(...)`.
    """
    return asyncio.run(ai_vision_describe(image, prompt, model_name, max_tokens, timeout))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Read an image from disk with a vision model.',
        epilog='the question goes last, keys — before the path: '
               'describe --tokens 400 shot.png what is on the screen')
    parser.add_argument('command', choices=['describe', 'normalize'])
    parser.add_argument('path', help='image file; `-` — bytes from stdin')
    parser.add_argument('--out', default='', help='where to save the JPEG (normalize)')
    parser.add_argument('--model', default='', help='model with the service prefix, e.g. local/qwen-large')
    parser.add_argument('--tokens', type=int, default=2500, help='answer ceiling')
    parser.add_argument('--timeout', type=float, default=180.0, help='seconds for the whole request')
    parser.add_argument('prompt', nargs='*', help='question about the image (describe)')
    ns = parser.parse_args()

    raw = sys.stdin.buffer.read() if ns.path == '-' else open(ns.path, 'rb').read()

    try:
        if ns.command == 'normalize':
            jpeg = ai_vision_normalize(raw)
            if ns.out:
                open(ns.out, 'wb').write(jpeg)
                print(f'{ns.out}: {len(jpeg)} JPEG bytes')
            else:
                sys.stdout.buffer.write(jpeg)
        else:
            print(ai_vision_describe_wait(raw, ' '.join(ns.prompt),
                                          model_name=ns.model,
                                          max_tokens=ns.tokens, timeout=ns.timeout))
    except (RuntimeError, ValueError, OSError) as err:
        raise SystemExit(f'error: {err}')
