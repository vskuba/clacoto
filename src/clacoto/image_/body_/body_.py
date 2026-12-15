"""
A body passport: photo sources → vision model → a physique card (JSON).

We do not measure the figure in pixels: the frame has no scale, and "ratios"
from a tilted camera drift more than the figure itself. So the passport is
categorical fields with a closed dictionary (BODY_CORE_FIELDS), and the model
evaluates only what is visible; height is never in the passport — from one
frame it is always invented.

How many photos: each is read separately, merged into one passport by mode per
field; when frames disagree the field becomes «не видно» instead of a
plausible invention. Frame caveats (framing/coverage) do not enter the compare
as features: they show why a field is «не видно» and which frame is to blame.
"""
import argparse
import asyncio
import json
from collections import Counter

# Checked fields and their dictionaries. Where the order matters (ORDERED) —
# body_compare checks neighboring values at half weight, such rows go by rising
# feature; outside ORDERED the value order is arbitrary, the compare is exact only.
BODY_CORE_FIELDS = {
    'silhouette': ['песочные часы', 'груша', 'перевернутый треугольник',
                   'прямоугольник', 'яблоко'],  # silhouette type
    'volume': ['стройное', 'среднее', 'полное'],  # fullness
    'build': ['хрупкое', 'среднее', 'крупное'],  # build
    'waist': ['отсутствует', 'слажен', 'выражен'],
    'shoulders_vs_hips': ['уже', 'равны', 'шире'],
    'legs_vs_torso': ['короче', 'равны', 'длиннее'],
    'muscle': ['гладко', 'рельефно'],
}
BODY_ORDERED = {'volume', 'build', 'waist', 'shoulders_vs_hips',
                'legs_vs_torso', 'muscle'}

# Frame caveats, ordered from "hurts the compare more" to "hurts less": when
# frames disagree, the most interfering reading wins (minimum index).
BODY_FRAME_FIELDS = {
    'framing': ['портрет', 'по пояс', 'по колено', 'весь силуэт'],
    'coverage': ['скрывающая', 'свободная', 'облегающая'],
}

BODY_NOT_VISIBLE = 'не видно'  # data: the model answers it verbatim


async def body_passport(paths: list[str], model_name: str = '') -> dict:
    """Make a body passport from photo sources (one or several).

    Each frame is read by the vision model strictly as JSON per the dictionaries
    BODY_CORE_FIELDS and BODY_FRAME_FIELDS; frames merge field by field (mode),
    on disagreement the field becomes «не видно» and lands in conflicts.

    Args:
        paths: photo source files
        model_name: a model with the service prefix (`local/qwen-large`); empty —
            the default model from `ai_vision`

    Returns:
        success: whether at least one frame was read
        passport: the merged passport (core fields + caveats)
        frames: per-file markup {path, passport | error} — what each frame said
        conflicts: fields where frames disagreed ({field: [values]})
        error: only when success=false
    """
    from clacoto.ai_.vision.ai_vision import ai_vision_describe  # lazy: the LLM stack is needed here only

    async def one(path: str) -> dict:
        # we read a frame in two attempts: a network failure of the model
        # (ReadTimeout and other transport) is usually cured by a second request,
        # and a stubborn one stays one frame's error — nothing to lose for the run
        # over it, it goes to skipped.
        for retry in (False, True):
            try:
                raw = await ai_vision_describe(
                    open(path, 'rb').read(), _body_prompt(), model_name=model_name)
                return {'path': str(path), 'passport': _body_json(raw)}
            except Exception as err:
                if retry:
                    return {'path': str(path),
                            'error': f'{type(err).__name__}: {err}'}
                await asyncio.sleep(2)

    frames = list(await asyncio.gather(*[one(p) for p in paths]))
    read = [f['passport'] for f in frames if 'passport' in f]
    if not read:
        return {'success': False, 'error': 'not a single frame was read: '
                + '; '.join(f"{f['path']}: {f['error']}" for f in frames)}
    merged, conflicts = _body_merge(read)
    return {'success': True, 'passport': merged, 'frames': frames,
            'conflicts': conflicts}


def body_passport_wait(paths: list[str], model_name: str = '') -> dict:
    """A synchronous entry into `body_passport` — for CLI and scripts without their own loop."""
    return asyncio.run(body_passport(paths, model_name))


def _body_prompt() -> str:
    """The model task: fields, closed dictionaries, «не видно» instead of guessing."""
    lines = '; '.join(f'{f}: {" | ".join(vals + [BODY_NOT_VISIBLE])}'
                      for f, vals in {**BODY_CORE_FIELDS, **BODY_FRAME_FIELDS}.items())
    return ('Оцени телосложение человека на фото. Ответь ТОЛЬКО JSON-объектом '
            'без пояснений, полями: ' + lines + '. '
            f'Пиши «{BODY_NOT_VISIBLE}», когда поле по кадру не определить '
            '(портрет, одежда, ракурс). Ничего не додумывай: рост по одному '
            'кадру не оценивай вовсе — его в списке полей нет.')


def _body_json(text: str) -> dict:
    """Pull the passport out of the model answer: strip the ```json fence, parse the object."""
    body = text.strip().partition('{')[2].rpartition('}')[0]
    if not body:
        raise ValueError(f'the model did not answer JSON: {text[:120]!r}')
    try:
        data = json.loads('{' + body + '}')
    except json.JSONDecodeError as err:
        raise ValueError(f'the answer JSON did not parse: {err}') from err
    known = set(BODY_CORE_FIELDS) | set(BODY_FRAME_FIELDS)
    return {k: v for k, v in data.items() if k in known}


def _body_merge(profiles: list[dict]) -> tuple[dict, dict]:
    """Merge per-file passports: mode per field; core on disagreement — not visible.

    Caveats are not voted but taken by the worst frame reading: one covering
    frame devalues three tight ones — hence min by the caveat row index.
    """
    merged, conflicts = {}, {}
    for field, order in {**BODY_CORE_FIELDS, **BODY_FRAME_FIELDS}.items():
        vals = [p[field] for p in profiles if p.get(field)]
        if not vals:
            continue
        if len(set(vals)) > 1:
            conflicts[field] = sorted(set(vals))
        if len(set(vals)) == 1:
            merged[field] = vals[0]
        elif field in BODY_FRAME_FIELDS:
            # the worst of the frame readings: «не видно» is worse than any row
            # reading — a frame that shows nothing devalues the neighbors' reports.
            merged[field] = (BODY_NOT_VISIBLE if BODY_NOT_VISIBLE in vals
                             else min(vals, key=order.index))
        else:
            top = Counter(vals).most_common(2)
            merged[field] = (top[0][0] if len(top) == 1 or top[0][1] > top[1][1]
                             else BODY_NOT_VISIBLE)
    return merged, conflicts


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='A body passport from photos: frames → a merged JSON passport.')
    p.add_argument('path', nargs='+', help='photo source files')
    p.add_argument('--model', default='', help='a model with the service prefix, '
                                               'e.g. local/qwen-large')
    ns = p.parse_args()
    print(json.dumps(body_passport_wait(ns.path, ns.model),
                     ensure_ascii=False, indent=1))
