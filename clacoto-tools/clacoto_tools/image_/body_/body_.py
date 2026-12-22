"""
A body passport: photo sources → vision model → a physique card (JSON).

Search: body passport from photos, vision model builds a physique card, describe a figure from pictures
Documentation: image_body

We do not measure the figure in pixels: the frame has no scale, and "ratios"
from a tilted camera drift more than the figure itself. So the passport is
categorical fields with a closed dictionary (BODY_CORE_FIELDS), and the model
evaluates only what is visible; height is never in the passport — from one
frame it is always invented.

How many photos: each is read separately, merged into one passport by mode per
field; when frames disagree the field becomes "not visible" instead of a
plausible invention. Frame caveats (framing/coverage) do not enter the compare
as features: they show why a field is "not visible" and which frame is to blame.
"""
import argparse
import asyncio
import json
from collections import Counter

# Checked fields and their dictionaries. Where the order matters (ORDERED) —
# body_compare checks neighboring values at half weight, such rows go by rising
# feature; outside ORDERED the value order is arbitrary, the compare is exact only.
BODY_CORE_FIELDS = {
    'silhouette': ['hourglass', 'pear', 'inverted triangle',
                   'rectangle', 'apple'],  # silhouette type
    'volume': ['slim', 'average', 'full'],  # fullness
    'build': ['slight', 'average', 'large'],  # build
    'waist': ['absent', 'slight', 'defined'],
    'shoulders_vs_hips': ['narrower', 'equal', 'wider'],
    'legs_vs_torso': ['shorter', 'equal', 'longer'],
    'muscle': ['smooth', 'defined'],
}
BODY_ORDERED = {'volume', 'build', 'waist', 'shoulders_vs_hips',
                'legs_vs_torso', 'muscle'}

# Frame caveats, ordered from "hurts the compare more" to "hurts less": when
# frames disagree, the most interfering reading wins (minimum index).
BODY_FRAME_FIELDS = {
    'framing': ['portrait', 'waist-up', 'knee-up', 'full-body'],
    'coverage': ['covering', 'loose', 'tight'],
}

BODY_NOT_VISIBLE = 'not visible'  # data: the model answers it verbatim

# Passports saved before the dictionaries went English carry Russian values on
# disk. The map is applied on read (body_compare normalizes both sides), so old
# files keep loading and comparing; new passports are written in English only.
BODY_LEGACY_VALUES = {  # cyrillic-key: legacy ru-to-en read map — the keys are the old persisted Russian values
    'песочные часы': 'hourglass', 'груша': 'pear',
    'перевернутый треугольник': 'inverted triangle',
    'прямоугольник': 'rectangle', 'яблоко': 'apple',
    'стройное': 'slim', 'среднее': 'average', 'полное': 'full',
    'хрупкое': 'slight', 'крупное': 'large',
    'отсутствует': 'absent', 'слажен': 'slight', 'выражен': 'defined',
    'уже': 'narrower', 'равны': 'equal', 'шире': 'wider',
    'короче': 'shorter', 'длиннее': 'longer',
    'гладко': 'smooth', 'рельефно': 'defined',
    'портрет': 'portrait', 'по пояс': 'waist-up', 'по колено': 'knee-up',
    'весь силуэт': 'full-body',
    'скрывающая': 'covering', 'свободная': 'loose', 'облегающая': 'tight',
    'не видно': BODY_NOT_VISIBLE,
}


async def body_passport(paths: list[str], model_name: str = '') -> dict:
    """Make a body passport from photo sources (one or several).

    Search: make a body passport from photos, physique card from photo sources, describe the body in json

    Each frame is read by the vision model strictly as JSON per the dictionaries
    BODY_CORE_FIELDS and BODY_FRAME_FIELDS; frames merge field by field (mode),
    on disagreement the field becomes "not visible" and lands in conflicts.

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
    from clacoto_tools.ai_.vision.ai_vision import ai_vision_describe  # lazy: the LLM stack is needed here only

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
    """A synchronous entry into `body_passport` — for CLI and scripts without their own loop.

    Search: synchronous body passport for cli, build the passport without an event loop, blocking body passport
    """
    return asyncio.run(body_passport(paths, model_name))


def body_legacy_normalize(passport: dict) -> dict:
    """A passport saved with the old Russian values → the English dictionaries.

    Search: old russian passport values to english, normalize a legacy body passport, migrate passport dictionaries

    Applied on read (body_compare normalizes both sides), so passports written
    before the dictionaries went English keep loading and comparing unchanged.
    Field names and unknown values pass through untouched; the map is value-wise
    (BODY_LEGACY_VALUES), the ordered rows keep their neighbor relations.
    """
    return {k: BODY_LEGACY_VALUES.get(v, v) for k, v in passport.items()}


def _body_prompt() -> str:
    """The model task: fields, closed dictionaries, "not visible" instead of guessing."""
    lines = '; '.join(f'{f}: {" | ".join(vals + [BODY_NOT_VISIBLE])}'
                      for f, vals in {**BODY_CORE_FIELDS, **BODY_FRAME_FIELDS}.items())
    return ('Assess the physique of the person in the photo. Answer ONLY with a JSON '
            'object, no explanations, with the fields: ' + lines + '. '
            f'Write "{BODY_NOT_VISIBLE}" verbatim when the frame cannot determine a '
            'field (portrait, clothing, angle). Invent nothing: never estimate height '
            'from a single frame — it is not in the field list.')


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
            # the worst of the frame readings: "not visible" is worse than any row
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
