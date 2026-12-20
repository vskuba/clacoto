"""Memory-peak measurement tests — offline: `/system_stats` is substituted, no farm.

The `comfyui_mem_probe` run is deterministic: the poll returns a preset ladder of
values, and `run()` waits for the needed number of polls — no real pauses or
races. `comfyui_mem_fits` is pure ladder arithmetic: the `stop` bound is strict.
"""
import time

import httpx
import pytest

import clacoto_tools.comfyui_.comfyui_mem as mem_mod
from clacoto_tools.comfyui_.comfyui_mem import comfyui_mem_fits, comfyui_mem_probe


def test_probe_peak_is_worst_moment(monkeypatch):
    """100 → 92.5 → 95: peak 7.5 GiB, free_min 92.5, the run result passed through."""
    state = _script(monkeypatch, [(120.0, 100.0), (120.0, 92.5), (120.0, 95.0)])

    def run():
        # The counter counts call starts, not recorded values: the 4th start means the
        # 3rd value is already in `seen` — the probe's short join cannot lose it under load.
        _wait_for(state, 4)
        return 'ok'

    got = comfyui_mem_probe(run, 'http://farm:8188', poll=0.01)
    assert got['total'] == 120.0 and got['free_before'] == 100.0
    assert got['free_min'] == 92.5 and got['peak'] == 7.5
    assert got['result'] == 'ok' and got['polls'] >= 3


def test_probe_survives_dropped_poll(monkeypatch):
    """One poll threw an HTTPError — the thread swallows it, the peak counts by the live ones."""
    state = _script(monkeypatch, [(120.0, 100.0), httpx.ConnectError('busy'),
                                  (120.0, 90.0), (120.0, 91.0)])

    def run():
        _wait_for(state, 4)

    got = comfyui_mem_probe(run, 'http://farm:8188', poll=0.01)
    assert got['peak'] == 10.0 and got['free_min'] == 90.0


def test_probe_releases_run_exception(monkeypatch):
    """run() threw — the exception goes out, the watcher is stopped, not hung."""
    state = _script(monkeypatch, [(120.0, 100.0)])

    def run():
        raise RuntimeError('the graph fell')

    with pytest.raises(RuntimeError, match='the graph fell'):
        comfyui_mem_probe(run, 'http://farm:8188', poll=0.01)


def test_mem_stats_converts_bytes_to_gib(monkeypatch):
    """`_mem_stats` — GiB from system_stats bytes, the address is exactly base + /system_stats."""
    seen = []

    class _R:
        def json(self):
            return {'system': {'ram_total': 128 * 2 ** 30,
                               'ram_free': 40 * 2 ** 30}}

    def fake_get(url, timeout=None):
        seen.append(url)
        return _R()

    monkeypatch.setattr(mem_mod.httpx, 'get', fake_get)
    assert mem_mod._mem_stats('http://10.0.0.9:8188') == (128.0, 40.0)
    assert seen == ['http://10.0.0.9:8188/system_stats']


# ————— comfyui_mem_fits —————

def test_fits_below_limit_with_headroom():
    """The peak is plainly below 90% of total memory — go, the margin is named."""
    assert comfyui_mem_fits(50.0, 100.0) == {'fits': True, 'headroom': 40.0,
                                             'limit': 90.0}


def test_fits_refuses_above_limit_with_negative_headroom():
    """The peak is above the bound — the ladder is stopped, the margin is negative."""
    assert comfyui_mem_fits(95.0, 100.0) == {'fits': False, 'headroom': -5.0,
                                            'limit': 90.0}


def test_fits_boundary_is_strict():
    """Right on the bound — we already do not go (\"before the limit\")."""
    assert comfyui_mem_fits(90.0, 100.0)['fits'] is False


def test_fits_custom_stop_moves_the_ceiling():
    """A custom stop — the ceiling and the verdict are recomputed from it."""
    assert comfyui_mem_fits(80.0, 100.0, stop=0.7) == {'fits': False,
                                                      'headroom': -10.0,
                                                      'limit': 70.0}


def _script(monkeypatch, values):
    """The `_mem_stats` substitute: a ladder of answers in GiB, after the end — the last repeats.

    The call counter is available to the caller: `run()` uses it to know how much was polled.
    """
    state = {'n': 0}

    def fake(base=''):
        i = state['n']
        state['n'] = i + 1
        v = values[min(i, len(values) - 1)]
        if isinstance(v, Exception):
            raise v
        return v

    monkeypatch.setattr(mem_mod, '_mem_stats', fake)
    return state


def _wait_for(state, n, timeout=2.0):
    """Wait for exactly n calls to the stats — without live pauses for the whole measurement."""
    deadline = time.monotonic() + timeout
    while state['n'] < n and time.monotonic() < deadline:
        time.sleep(0.002)
    assert state['n'] >= n, 'the background polling did not start'
