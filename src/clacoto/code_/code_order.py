"""
Order as a code fact: where in the file each of the pieces first appears.

Search: order as a code fact, where each piece first appears, check pieces follow the required order
Documentation: code_move

There are places where the order of lines is a subject truth, not a taste: a queue that the
worker takes from top to bottom, a panel that must show the views in the worker's order.
Such an edit is told apart from a defect by one step of a test — the check "the view literal
appears earlier than the next one". By hand it looked like `body.index(...)` in the middle
of a test and broke on the first quote.

The tool makes the step with one call: the file and the list "what before what" — the answer
"where what first appeared" and the verdict. The order is checked by APPEARANCE in the file
— not by the program's work: it is about the source the edit is made on.
"""
import argparse
from pathlib import Path


def code_order(paths, items: list) -> dict:
    """The order of pieces in files: where each one first appears, and whether it matches the ordered one.

    Search: check the order of pieces in files, does the file follow the given item order, where is each section first mentioned

    Args:
        paths: a file or a list of files to search in (literals are sought as text).
        items: the pieces in "earlier — later" order (literals, names, keys).

    Returns:
        {'ok': bool, 'places': [{'item', 'file', 'line'}], 'missed': [pieces not
        found]}: `places` — where each piece appears first, `ok` — that the lines go in
        the ordered sequence. ⚠ Seeks by text: if the literal stands in a docstring above
        the assembly place, the "first occurrence" is exactly the docstring; the order is
        then checked by the assembly place, not by the whole module.
    """
    files = [Path(p) for p in (paths if isinstance(paths, (list, tuple))
                               else [paths])]
    lines = []
    for f in files:
        for number, line in enumerate(f.read_text(encoding='utf-8')
                                      .splitlines(), 1):
            lines.append((f.name, number, line))
    places, missed = [], []
    for item in items:
        at = [i for i, (_, _, text) in enumerate(lines) if item in text]
        if at:
            i = at[0]
            places.append({'item': item, 'file': lines[i][0], 'line': lines[i][1],
                           'at': i})
        else:
            missed.append(item)
    ok = [p['at'] for p in places] == sorted(p['at'] for p in places)
    for p in places:
        p.pop('at')
    return {'ok': ok, 'places': places, 'missed': missed}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The order of pieces in the file: where what first appears and '
                    'whether it matches the ordered one.')
    ap.add_argument('paths', nargs='+', help='files to search in')
    ap.add_argument('--then', action='append', required=True, metavar='PIECE',
                    help='piece; repeated several times — earlier, later')
    ns = ap.parse_args()
    verdict = code_order(ns.paths, ns.then)
    for p in verdict['places']:
        print(f'  {p["item"]!r}: {p["file"]}:{p["line"]}')
    for missed in verdict['missed']:
        print(f'  {missed!r}: NOT FOUND')
    if verdict['ok'] and not verdict['missed']:
        print('order matches')
    else:
        raise SystemExit(2)
