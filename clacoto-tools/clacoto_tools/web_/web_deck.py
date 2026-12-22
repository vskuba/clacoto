"""Slide deck — acceptance in full: do the slides fit the viewport, does the navigation walk, a frame of each.

Search: slide deck acceptance in a browser, slides fit the viewport and navigation works, every slide measured and shot
Documentation: web_deck

The neighbor — `web_shot`: it takes one frame of one page. Decks, though, break
silently: a slide with a table grows taller than the viewport and the bottom row is cut
off without a single console error; the "next" button stops working after an edit, and
the deck shows slide 1 seven times in a row. Seven slides are not accepted by eye — here
each slide gets a frame, geometry, and a navigation answer in one run.

## What is here

* `web_deck_check` — over a deck file: the slide count, for each — a PNG frame, whether
  it fits (scroll against the viewport), and whether it really switched.

⚠ Navigation is looked for by two conventions: a global `show(k)` (typical of hand-rolled
ones) or k clicks on `<body>` (typical of click decks). A deck with hash navigation
without either falls under the click branch and may show the wrong slide — the row with
`visible` ≠ `k` will show that, fix the call for your deck.
⚠ The console and the network — not here: they belong to `web_drive`, here only geometry
and frames.
⚠ The "fits" verdict is counted by the bottom edge of the drawn leaves, not by the
document's `scrollHeight`: empty boxes (an svg `height:auto` leftover) inflate the doc's
height by hundreds of px without adding a single pixel to the frame — by the document
such slides forever "spill" off screen. The `phantom` row honestly tells these apart.
"""
import argparse
import json
import os
import tempfile

from clacoto_tools.web_.web_probe import web_probe
from clacoto_tools.web_.web_shot import web_shot_capture

# The deck acceptance viewport: a 16:9 projector/monitor; a slide that fits in here will
# fit in the presentation too, not only in my monitor.
WEB_DECK_SIZE = (1280, 720)

# Let the transition burn out before measuring: eighty ms is enough with a margin.
WEB_DECK_SETTLE = 80


def web_deck_check(deck: str, size=WEB_DECK_SIZE, shots: bool = True,
                   out_dir: str = '', chrome: str = '') -> dict:
    """Check a deck: every slide opened, measured and shot; a verdict per row.

    Search: check every slide of the deck, fit measure and shot per slide, deck acceptance verdicts

    Args:
        deck: the path to the deck's HTML file.
        size: the viewport's (width, height), pixel for pixel.
        shots: whether to take frames (skip them — faster, but you won't see the seam).
        out_dir: where to put the PNGs; empty — a temp directory (the path is returned).
        chrome: the path to the browser binary; empty — `web_shot`'s search.

    Returns:
        {'ok': all slides fit and switched, 'deck': the path, 'slides': n,
         'size': …, 'out': the frames' directory, 'rows': [{'k', 'visible', 'fits',
         'content_bottom', 'overflow': {'down','right'}, 'phantom', 'shot',
         'error'}]}
    """
    if not os.path.isfile(deck):
        return {'ok': False, 'deck': deck, 'slides': 0, 'size': list(size),
                'out': '', 'rows': [], 'error': 'the deck file was not found'}
    first = web_probe(deck, _deck_go(0) + _deck_measure(0), size=size,
                      chrome=chrome)
    n = int(first.get('n', 0)) if isinstance(first, dict) else 0
    if not n:
        return {'ok': False, 'deck': deck, 'slides': 0, 'size': list(size),
                'out': '', 'rows': [],
                'error': 'not a single <section> — is this a deck?'}
    out_dir = out_dir or tempfile.mkdtemp(prefix='deck_')
    rows = []
    for k in range(n):
        row = {'k': k, 'visible': -1, 'fits': False, 'content_bottom': 0,
               'overflow': {'down': 0, 'right': 0}, 'phantom': False,
               'shot': '', 'error': ''}
        try:
            got = web_probe(deck, _deck_go(k) + _deck_measure(k), size=size,
                            chrome=chrome)
            row['visible'] = int(got.get('vis', -1))
            row['content_bottom'] = int(got.get('cb', 0))
            down = int(got.get('sh', 0)) - int(got.get('ih', 0))
            right = int(got.get('sw', 0)) - int(got.get('iw', 0))
            row['overflow'] = {'down': max(down, 0), 'right': max(right, 0)}
            # The verdict by the bottom drawn edge, not by the document's height:
            # phantom boxes (svg height:auto for example) inflate scrollHeight without
            # inflating the frame — to the eye the content fits, but scrollHeight shouts.
            row['fits'] = row['content_bottom'] <= int(got.get('ih', 0)) + 2 \
                and right <= 2
            row['phantom'] = down > 2 and row['fits']
        except (FileNotFoundError, RuntimeError) as err:
            row['error'] = str(err)
        if shots and not row['error']:
            png = os.path.join(out_dir, f'slide-{k + 1:02d}.png')
            try:
                web_shot_capture(deck, png, size=size, inject_js=_deck_go(k, sync=True),
                                 chrome=chrome)
                row['shot'] = png
            except (FileNotFoundError, RuntimeError, ValueError) as err:
                row['error'] = str(err)
        rows.append(row)
    ok = all(not r['error'] and r['fits'] and r['visible'] == r['k'] for r in rows)
    return {'ok': ok, 'deck': deck, 'slides': n, 'size': list(size),
            'out': out_dir, 'rows': rows}


# ── implementation details ──

def _deck_go(k: int, sync: bool = False) -> str:
    """The JS to go to slide k: show(k) where it exists, else k clicks on the body.

    sync — without await (for inject_js, which embeds as a plain script).
    """
    go = (f"var S=[].slice.call(document.querySelectorAll('section'));"
          f"if (typeof show==='function') show({k});"
          f"else for (var i=0;i<{k};i++) document.body.click();")
    if sync:
        return go
    return go + f"window.scrollTo(0,0);await new Promise(function (r) " \
                f"{{ setTimeout(r, {WEB_DECK_SETTLE}); }});"


def _deck_measure(k: int) -> str:
    """The measuring JS: the visible slide, the bottom drawn edge, and the deck's geometry."""
    return ("var vis=-1;S.forEach(function (s, i) {"
            "if (vis < 0 && s.offsetParent !== null && s.offsetHeight > 0) vis = i;});"
            "var cb=0;document.querySelectorAll('*').forEach(function (e) {"
            "if (e.childElementCount > 0) return;"
            "var r=e.getBoundingClientRect();"
            "if (r.height > 0 && r.bottom > cb && r.top < innerHeight) cb=r.bottom;});"
            "var de=document.documentElement;"
            f"return {{k: {k}, n: S.length, vis: vis, cb: Math.round(cb),"
            f" sh: de.scrollHeight, sw: de.scrollWidth, ih: innerHeight,"
            f" iw: innerWidth}};")


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('deck', help='the deck HTML file')
    _P.add_argument('--size', default='1280,720', help='viewport W x H')
    _P.add_argument('--no-shots', action='store_true', help='do not take frames')
    _P.add_argument('--out', default='', help='the directory for PNGs')
    _C = _P.parse_args()
    _res = web_deck_check(_C.deck, size=tuple(int(x) for x in _C.size.split(',')),
                          shots=not _C.no_shots, out_dir=_C.out)
    if 'error' in _res:
        raise SystemExit(f"error: {_res['error']}")
    for _r in _res['rows']:
        if _r['error']:
            print(f"  slide {_r['k'] + 1}: 🔴 {_r['error']}")
        else:
            mark = 'ok' if _r['fits'] and _r['visible'] == _r['k'] else '🔴'
            why = ('' if _r['fits'] else
                   f" spills by {_r['content_bottom'] - _res['size'][1]}px down,"
                   f" {_r['overflow']['right']}px sideways")
            if _r['phantom']:
                why += f" (the deck box is inflated by {_r['overflow']['down']}px," \
                       f" there is no drawing there)"
            nav = ('' if _r['visible'] == _r['k'] else
                   f" navigation showed slide {_r['visible'] + 1}")
            print(f"  slide {_r['k'] + 1}: {mark} visible={_r['visible'] + 1}"
                  f"{why}{nav}")
    print(f"{_res['slides']} slide(s), frames: {_res['out']}")
    raise SystemExit(min(sum(1 for r in _res['rows']
                             if r['error'] or not r['fits']
                             or r['visible'] != r['k']), 125))
