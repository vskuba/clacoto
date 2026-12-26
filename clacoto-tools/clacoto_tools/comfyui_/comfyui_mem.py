"""
How much memory a graph asks for: a short run with peak polling.

Search: how much memory a graph asks for, measure gpu peak with a short run, set the mem gate by measurement not by eye
Documentation: comfyui_gen

`_mem` in the workflow header is the check that decides whether to send the task
to the farm or refuse. Setting it by eye is forbidden: too low — the task drops
the farm together with other processes (GB10 unified memory), too high — the
graph is never sent. And there is nowhere to learn it: ComfyUI does not report
the peak, the run's history does not remember it.

The module plugs the hole the only honest way: it runs the graph and polls
`/system_stats` meanwhile. The peak = how much was free before minus how much was
left at the worst moment.

Training is measured with a SHORT run: the dataset's activations and latents are
allocated in the very first steps, and eight steps show the same peak as four
thousand — in minutes instead of hours. Hence a training graph's step count must
be the `__STEPS__` marker.

⚠ The measurement goes bottom-up. A run that does not fit does not "return an
error": it drops the farm's process. Hence the ladder starts plainly small and
stops before the limit — a predicted peak above `COMFYUI_MEM_STOP` of total
memory means the next step is not run.
"""
import argparse
import json
import threading
import time

import httpx

# How often to ask the farm about free memory, s. More often — the peak is truer, but
# system_stats on a busy farm does not answer instantly.
COMFYUI_MEM_POLL = 2.0
# The share of total memory above which the ladder's next step is not run.
COMFYUI_MEM_STOP = 0.9


def comfyui_mem_probe(run, base, poll=COMFYUI_MEM_POLL):
    """Run `run()` and return the farm's memory peak; the measurement dict.

    Search: measure the memory peak of a graph, run once and poll gpu peak, what does this workflow cost in memory

    `run` — callable without arguments: sending the graph (`comfyui_gen_batch`,
    `comfyui_gen_train` — anything that blocks until the run ends). While it
    works, a background thread polls `/system_stats`.

    Returns `{'total','free_before','free_min','peak','seconds','polls'}`, all in
    GiB: `peak` — how much the graph took beyond what was occupied before it.
    That is exactly the `_mem` candidate (plus the `COMFYUI_GEN_MEM_MARGIN`).
    """
    total, free0 = _mem_stats(base)
    seen = [free0]
    stop = threading.Event()

    def watch():
        while not stop.wait(poll):
            try:
                seen.append(_mem_stats(base)[1])
            except (httpx.HTTPError, KeyError, ValueError):
                pass          # the farm is busy or restarting — not our business

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    started = time.monotonic()
    try:
        result = run()
    finally:
        stop.set()
        t.join(timeout=poll * 2)
    low = min(seen)
    return {'total': round(total, 1), 'free_before': round(free0, 1),
            'free_min': round(low, 1), 'peak': round(free0 - low, 1),
            'seconds': round(time.monotonic() - started, 1),
            'polls': len(seen), 'result': result}


def comfyui_mem_fits(peak, total, stop=COMFYUI_MEM_STOP):
    """Whether to run the ladder's next step: the verdict and the margin.

    Search: does the next ladder step fit in memory, verdict and margin for the step, check the run by measured peak
    """
    return {'fits': peak < total * stop, 'headroom': round(total * stop - peak, 1),
            'limit': round(total * stop, 1)}


def _mem_stats(base):
    """(total, free) of the farm's memory in GiB."""
    s = httpx.get(f'{base}/system_stats', timeout=15).json()['system']
    return s['ram_total'] / 2 ** 30, s['ram_free'] / 2 ** 30


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        prog='comfyui_mem', description='the memory peak of the farm under a graph: measurement instead of guessing')
    ap.add_argument('command', choices=['stats', 'train'],
                    help='stats — what is now; train — a short training run with measurement')
    ap.add_argument('--base', default='http://127.0.0.1:8188')
    ap.add_argument('--workflow', default='', help='train: the API-JSON with the __STEPS__ marker')
    ap.add_argument('--files', nargs='*', default=[], help='train: the dataset frames')
    ap.add_argument('--persona', default='', help='train: the dataset caption')
    ap.add_argument('--budget', default='512x512', help='train: the frame area budget')
    ap.add_argument('--steps', type=int, default=8, help='train: steps in the measuring run')
    ap.add_argument('--poll', type=float, default=COMFYUI_MEM_POLL)
    ns = ap.parse_args()
    try:
        if ns.command == 'stats':
            total, free = _mem_stats(ns.base)
            print(json.dumps({'total': round(total, 1), 'free': round(free, 1)},
                             ensure_ascii=False))
            raise SystemExit
        if not (ns.workflow and ns.files and ns.persona):
            raise SystemExit('train needs --workflow, --files and --persona')
        from clacoto_tools.comfyui_.comfyui_gen import comfyui_gen_train
        w, h = (int(v) for v in ns.budget.lower().split('x'))
        got = comfyui_mem_probe(
            lambda: comfyui_gen_train(ns.workflow, ns.files, base=ns.base,
                                    caption=ns.persona, budget=(w, h),
                                    steps=ns.steps),
            ns.base, poll=ns.poll)
        got.pop('result', None)
        got.update(comfyui_mem_fits(got['peak'], got['total']))
        got.update({'frames_count': len(ns.files), 'budget': ns.budget, 'steps_count': ns.steps})
        print(json.dumps(got, ensure_ascii=False))
    except (httpx.HTTPError, OSError, RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')
