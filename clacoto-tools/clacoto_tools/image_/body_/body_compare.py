"""
A compare of body passports: two passports → a 0..1 score with a per-field explanation.

Search: compare two body passports, similarity score with per field explanation, how alike are two figures
Documentation: image_body

The compare is not by embedding but field by field: "the silhouette matched,
the fullness is adjacent" — what a person reads with the eye and disputes; a
vector cosine explains no such words. A field undeterminable on at least one
side ("not visible" or empty) drops out of the compare, its weight is
redistributed over the rest — a portrait does not punish a candidate for
invisible hips.

Passports saved with the old Russian values are mapped to the English
dictionaries on read (body_legacy_normalize), so old files compare unchanged.
"""
import argparse
import json

from clacoto_tools.image_.body_.body_ import BODY_CORE_FIELDS, BODY_FRAME_FIELDS, BODY_ORDERED, \
    BODY_NOT_VISIBLE, body_legacy_normalize

# Field weights in the final score; the sum is one. Silhouette and fullness
# are what people come for; muscle and shoulders-hips are a nuance, their
# dispute is settled but makes no verdict.
BODY_COMPARE_WEIGHTS = {
    'silhouette': 0.30, 'volume': 0.20, 'build': 0.15, 'waist': 0.10,
    'shoulders_vs_hips': 0.10, 'legs_vs_torso': 0.10, 'muscle': 0.05,
}


def body_compare(a: dict, b: dict) -> dict:
    """Compare two body passports and return a score with a per-field explanation.

    Search: compare two body passports with a score, per field explanation of similarity, how close are these figures

    An exact value match — the field's whole weight, neighboring values of an
    ordered row (BODY_ORDERED) — half. Fields invisible on at least one side
    drop out of the compare, their weight is redistributed over the comparable.
    Both sides pass body_legacy_normalize first: a passport saved with the old
    Russian values compares exactly like its English twin.

    Args:
        a: the source passport (from `body_passport`, or a saved JSON file)
        b: the candidate passport (from `body_passport`, or a saved JSON file)

    Returns:
        success: always True but for error cases
        score: 0..1 over comparable fields; None — nothing to compare (both fieldless)
        fields: per field {field, a, b, points, weight} — what matched how
        caveats: the checked frame caveats where the frames differ (framing...)
        error: only when success=false
    """
    a, b = body_legacy_normalize(a), body_legacy_normalize(b)
    rows, used = [], 0.0
    for field, order in BODY_CORE_FIELDS.items():
        va, vb = a.get(field) or BODY_NOT_VISIBLE, b.get(field) or BODY_NOT_VISIBLE
        if BODY_NOT_VISIBLE in (va, vb):
            continue
        if va == vb:
            points = 1.0
        elif field in BODY_ORDERED and abs(order.index(va) - order.index(vb)) == 1:
            points = 0.5  # a neighbor on the scale: slim~average — no dispute, but no match either
        else:
            points = 0.0
        weight = BODY_COMPARE_WEIGHTS[field]
        used += weight
        rows.append({'field': field, 'a': va, 'b': vb,
                     'points': points, 'weight': round(weight, 3)})
    caveats = {f: [a.get(f), b.get(f)]
               for f in BODY_FRAME_FIELDS if a.get(f) and b.get(f)
               and a.get(f) != b.get(f)}
    return {'success': True,
            'score': round(sum(r['weight'] * r['points'] for r in rows) / used, 4)
            if used else None,
            'fields': rows, 'caveats': caveats}


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Compare two JSON body passports (the files body_ writes).')
    p.add_argument('a', help='the source passport (json file)')
    p.add_argument('b', help='the candidate passport (json file)')
    ns = p.parse_args()
    load = lambda path: json.loads(open(path, encoding='utf-8').read())
    print(json.dumps(body_compare(load(ns.a), load(ns.b)),
                     ensure_ascii=False, indent=1))
