"""
A series of screen frames at equal intervals — raw material for speed measurements.

Search: burst of screen frames for speed measurement, measure app launch speed by frames, timed screenshot series
Documentation: adb_burst

A single `adb_capture` answers «what is on the screen now», but on questions like
«at what speed does the ticker run» it stumbles: at least two frames with a
known gap are needed, and a manual loop over `screencap` forgets three things this
module does. First — honest timestamps: the `interval` between
launches is not equal to the frame gap (`screencap` itself takes half a second to a second),
so next to every file a `t` is written, taken at the actual moment the bytes arrive,
and Δt for the speed is taken from them, not from «interval × number». Second —
dead frames: a dark screen (sleep, overlay, transition animation) looks like
«the content stands still»; a frame with almost zero luma **and** almost zero
dispersion is marked `dark` — a dark application theme gives dispersion, screen
sleep does not, and the speed is not counted over marked frames. Third — a short
interval would lie: `screencap` at Δt below ~1 s often returns the same
buffer, the correlation will say «stands still» where the ticker passed 30 px; for a running
ticker the interval is taken ≥ 3 s.

The shot itself is `_screencap_png` from `adb_`: a bare PNG, without normalization to
JPEG (measurements need the byte-exact pixel, not the recompressed one).

The second scenario — an application launch (`adb_burst_launch`): a series with an action
in the middle, when `screenrecord` is unavailable. On HyperOS after a USB reconnection
it writes ~0.3 s and stays silent without a permissions dialog (the mobile recording is limited
by policy, not by adb rights) — a burst of `screencap` at ~0.3 s per frame catches the
launch windows no worse, and `adb_burst_timeline` turns the series into a table
«what is on the screen per frame»: the bbox of the dark content, the colors at the control points,
the frame-change marker. This answers questions like «the splash held 2.4 s or
1.1» without ffmpeg at all; the system boundary is checked with the `Displayed` line
from the log (`adb_log_read`).
"""
import argparse
import glob
import json
import os
import time

import numpy as np
from PIL import Image

from clacoto_tools.adb_.adb_ import _screencap_png, adb_run

# Thresholds of a «dead» frame: the mean tone and the spread over the channels. A screen sleep —
# almost black and uniform; a dark application theme is dark, but its pixels
# differ (text, icons), the dispersion will not bury it.
ADB_BURST_DARK_LUMA = 20.0
ADB_BURST_DARK_STD = 2.0


def adb_burst_capture(n=10, interval=3.0, outdir='/tmp/adb_burst',
                      serial='', during='') -> dict:
    """
    Take `n` screen frames at an interval; return the list of frames with the marks.

    Search: capture n frames at an interval, burst of screenshots with marks, timed frame series of the screen

    The pause between the shots is exactly `interval` seconds, but the frame itself takes
    up to a second — the actual gap is taken from `t`, not from `interval`.

    Args:
        n: how many frames (≥ 2, otherwise there is nothing to measure).
        interval: the pause between the shots, seconds.
        outdir: the directory for the frames (is created).
        serial: the device; empty — the only connected one.
        during: one shell line on the device, launched once right away
            after the first frame — the first frame stays «before the action». The line
            must return quickly (`am start …`, `input tap …`); a long
            command will shift the rhythm of the series, but the `t` marks from this do not become any less
            honest — Δt is still taken from them.

    Returns:
        {'dir', 'interval', 'frames': [{'file', 't', 'luma', 'std',
        'dark'}], 'dark': the list of the dark frame indexes}. `t` — the unix-time
        of receiving the bytes; Δt between the frames — `frames[i+1]['t'] -
        frames[i]['t']`. The same dict is written as `manifest.json` in outdir —
        by it `adb_burst_timeline` and the CLI `timeline` find the frames and the marks
        after the shoot finishes.

    Raises:
        RuntimeError: adb/the device failed (a screen sleep is most often visible
            here: `screencap` on a lock screen will error, it will not return
            a black frame) or the `during` command fell through.
        ValueError: n < 2.
    """
    if n < 2:
        raise ValueError(f'n={n}: the series needs at least two frames')
    os.makedirs(outdir, exist_ok=True)
    frames = []
    for i in range(n):
        png = _screencap_png(serial)
        t = time.time()
        path = os.path.join(outdir, f'frame_{i:03d}.png')
        with open(path, 'wb') as fh:
            fh.write(png)
        a = np.asarray(Image.open(path).convert('RGB'), dtype=np.float64)
        luma, std = float(a.mean()), float(a.std())
        dark = luma < ADB_BURST_DARK_LUMA and std < ADB_BURST_DARK_STD
        frames.append({'file': path, 't': round(t, 3), 'luma': round(luma, 1),
                       'std': round(std, 1), 'dark': dark})
        if i == 0 and during:
            # the action — after the «before» frame; synchronously: it must
            # raise its errors from here, not lose them in the background.
            adb_run('shell', during, serial=serial, timeout=30)
        if i < n - 1:
            time.sleep(interval)
    result = {'dir': outdir, 'interval': interval, 'frames': frames,
              'dark': [i for i, f in enumerate(frames) if f['dark']]}
    if during:
        result['during'] = during
    with open(os.path.join(outdir, 'manifest.json'), 'w', encoding='utf-8') as fh:
        json.dump(result, fh, ensure_ascii=False)
    return result


def adb_burst_launch(package: str, n: int = 10, interval: float = 0.3,
                     activity: str = '', outdir: str = '/tmp/adb_burst_launch',
                     serial='') -> dict:
    """
    A cold application launch as a series of frames: stop → «before» frame → start →
    launch frames every ~`interval`.

    Search: cold app launch as a frame series, measure startup from stop to first frame, launch speed burst

    What to measure the splash and the first screens with when `screenrecord` is unavailable or
    limited (HyperOS after a USB reconnection writes ~0.3 s). The frequency
    ~0.3 s/frame is the ceiling of `exec-out screencap`, it is enough to catch windows of
    0.3–0.5 s; the absolute timings are checked against the `Displayed` line of the log.

    Args:
        package: the package name, for example `com.example.dia`.
        n: how many frames (the first — «before the start»).
        interval: the pause between the frames; with the price of `screencap` a frame lands
            every ~0.3–0.45 s.
        activity: the component `.Main`/`com.x.MainActivity` — sent as `am start
            -n package/activity`; empty — a launcher intent via `monkey`.
        outdir: the directory for the frames and `manifest.json`.
        serial: the device; empty — the only connected one.

    Returns:
        like `adb_burst_capture`, plus 'package' and 'start' (the launch command).

    Raises:
        RuntimeError: the application did not come up / adb failed.
    """
    from clacoto_tools.adb_.adb_app import adb_app_stop  # the import cycle does not breed: adb_app does not know about burst
    adb_app_stop(package, serial=serial)
    start = (f'am start -n {package}/{activity}' if activity else
             f'monkey -p {package} -c android.intent.category.LAUNCHER 1')
    result = adb_burst_capture(n=n, interval=interval, outdir=outdir,
                               serial=serial, during=start)
    result['package'] = package
    result['start'] = start
    return result


def adb_burst_timeline(frames, band=None, probes=(), luma_max: float = 60.0,
                       min_px: int = 3000, shift_px: int = 10) -> list:
    """
    Lay the series of frames into a table of metrics: where the dark object is and what
    color it is — per frame, with a change marked `shift`.

    Search: frames into a metrics table, where the dark object is per frame, timeline of a burst

    The raw material — the question «how long the plaque/splash held and what replaced it»:
    by eye over 20 PNG the answer cannot be gathered, but the numbers come together in one line.
    The dark content is searched in the band `band`, because for the whole screen there are
    enough dark pixels (status bar, text) and the bbox would drift from them. A frame without
    the object (`box=None`) — a neighbour page, a fading screen, anything:
    its color tells it apart, that is why both are returned.

    Args:
        frames: the frames — a list of dicts from `adb_burst_capture`/`launch` or
            just the PNG paths (then there is no `t`, and the shifts are given without time).
        band: (y0, y1, x0, x1) the band of the dark content search, pixels;
            empty — the whole frame.
        probes: the control points ((y, x), ...) — the frame color at them, RGB.
        luma_max: which pixel counts as dark (the mean over the channels).
        min_px: fewer than this many dark pixels — there is no object (`box=None`).
        shift_px: a bbox jump bigger than this on any of the axes/sizes — a frame
            change, the row gets shift=True.

    Returns:
        a list of the rows {'file', 't', 'box': {'w','h','cx','cy'}|None,
        'colors': [(r,g,b), ...], 'shift': bool} in the frame order.
    """
    rows = []
    prev_box = None
    for one in frames:
        path = one['file'] if isinstance(one, dict) else one
        t = one.get('t') if isinstance(one, dict) else None
        a = np.asarray(Image.open(path).convert('RGB'), dtype=np.float64)
        lum = a.mean(axis=2)
        y0, y1, x0, x1 = band if band else (0, lum.shape[0], 0, lum.shape[1])
        y1, x1 = min(y1, lum.shape[0]), min(x1, lum.shape[1])
        ys, xs = np.nonzero(lum[y0:y1, x0:x1] < luma_max)
        box = None
        if ys.size >= min_px:
            box = {'w': int(xs.max() - xs.min() + 1), 'h': int(ys.max() - ys.min() + 1),
                   'cy': int((ys.max() + ys.min()) / 2) + y0,
                   'cx': int((xs.max() + xs.min()) / 2) + x0}
        colors = [tuple(int(c) for c in a[y, x][:3]) for (y, x) in probes]
        shift = (box is None) != (prev_box is None) or bool(
            box and prev_box and any(abs(box[k] - prev_box[k]) > shift_px
                                     for k in ('w', 'h', 'cx', 'cy')))
        rows.append({'file': os.path.basename(path), 't': t, 'box': box,
                     'colors': colors, 'shift': shift})
        prev_box = box
    return rows


def adb_burst_timeline_text(rows) -> str:
    """
    The `adb_burst_timeline` table as text: `+t` from the first frame, the bbox, the colors
    of the probes, `SHIFT` on the frame-change rows. For the CLI and for answering the user
    with numbers without retelling every PNG.

    Search: burst timeline as text, frame table with time bbox colors, render the launch timeline

    """
    t0 = next((r['t'] for r in rows if r['t'] is not None), None)
    lines = []
    for r in rows:
        when = f'{r["t"] - t0:+6.2f}s' if r['t'] is not None and t0 is not None else '   ?   '
        box = (f'{r["box"]["w"]}x{r["box"]["h"]}@({r["box"]["cx"]},{r["box"]["cy"]})'
               if r['box'] else '—')
        colors = ' '.join(f'({r0},{g},{b})' for r0, g, b in r['colors'])
        lines.append(f'{when}  {r["file"]:<16} {box:<20} {colors}'
                     + ('  SHIFT' if r['shift'] else ''))
    return '\n'.join(lines)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A series of screen shots: cadence series for the speed, launch — '
                    'an application launch as a series, timeline — a table of metrics per frame.')
    ap.add_argument('command', nargs='?', default='capture',
                    choices=['capture', 'launch', 'timeline'],
                    help='capture (the default) | launch PACKAGE | timeline [DIRECTORY]')
    ap.add_argument('target', nargs='?', default='',
                    help='launch: the package name; timeline: the series directory (by default --outdir)')
    ap.add_argument('--n', type=int, default=10, help='frames (≥ 2)')
    ap.add_argument('--interval', type=float, default=3.0,
                    help='the pause between the shots, s (for a running ticker ≥ 3; launch — 0.3)')
    ap.add_argument('--outdir', default='/tmp/adb_burst', help='the frames directory')
    ap.add_argument('--serial', default='', help='the device; by default the only one')
    ap.add_argument('--during', default='',
                    help='capture: a shell line on the device after the first frame')
    ap.add_argument('--activity', default='', help='launch: the component instead of the launcher intent')
    ap.add_argument('--band', type=int, nargs=4, metavar=('Y0', 'Y1', 'X0', 'X1'),
                    default=None, help='timeline: the band of the dark content search')
    ap.add_argument('--probe', action='append', default=[], metavar='Y,X',
                    help='timeline: a control color point (several are allowed)')
    ns = ap.parse_args()
    try:
        if ns.command == 'capture':
            r = adb_burst_capture(n=ns.n, interval=ns.interval, outdir=ns.outdir,
                                  serial=ns.serial, during=ns.during)
        elif ns.command == 'launch':
            if not ns.target:
                raise ValueError('launch requires a package name')
            r = adb_burst_launch(ns.target, n=ns.n,
                                 interval=0.3 if ns.interval == 3.0 else ns.interval,
                                 activity=ns.activity,
                                 outdir=ns.outdir if ns.outdir != '/tmp/adb_burst'
                                 else '/tmp/adb_burst_launch',
                                 serial=ns.serial)
        else:
            d = ns.target or ns.outdir
            manifest = os.path.join(d, 'manifest.json')
            if os.path.exists(manifest):
                with open(manifest, encoding='utf-8') as fh:
                    frames = json.load(fh)['frames']
            else:  # a series without a manifest: the frames by name, the times are unknown
                frames = sorted(glob.glob(os.path.join(d, '*.png')))
            probes = [tuple(int(v) for v in p.split(',')) for p in ns.probe]
            print(adb_burst_timeline_text(
                adb_burst_timeline(frames, band=ns.band, probes=probes)))
            raise SystemExit(0)
        span = r['frames'][-1]['t'] - r['frames'][0]['t']
        print(f"{r['dir']}: frames {len(r['frames'])}, spread {span:.1f} s, "
              f"dark {len(r['dark'])}"
              + (f" (indexes {r['dark']})" if r['dark'] else ''))
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')
