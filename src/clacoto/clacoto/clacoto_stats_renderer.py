"""
The stats renderer seam: the base discovers the installed page renderer, it never names one.

Search: stats renderer entry point, discover installed page renderer, stats html delegate seam,
renderer registration contract, console script render fallback.

The base owns the report model; the HTML page belongs to a renderer extension. The dependency
rule is base ← extensions (`docs/ecosystem.md`): the base does not name, import or depend on any
extension — it **discovers** whatever renderer is installed through the standard Python
entry-point group `clacoto.stats_renderer` and, for plugin installs without a pip dist, the
sidecar `.clacoto/stats_renderer.json` at a plugin root. This mirrors
`clacoto_stats_sections` (the report-section seam) one-for-one: same failure-soft discipline,
same versioned contract, same two discovery sources.

A renderer registers one entry point resolving to a registration dict (contract 1), or a
callable `(model, path) -> path` used directly as the page writer:

    [project.entry-points."clacoto.stats_renderer"]
    my_renderer = "my_extension.stats:renderer"

    renderer = {
        "contract": 1,
        "page": stats_write,             # (model, path) -> the written path
        "legacy": stats_legacy_html,     # (collect dict) -> an HTML string (optional)
        "cli": "my-extension",           # console script for the out-of-venv fallback (optional)
    }

`page` writes the self-contained page for the versioned report model and returns the path;
`legacy` renders the legacy `tool_stats_collect` dict (the `/tool-stats html` hook path);
`cli` names the renderer's own console script, used as a last resort when the renderer lives
in another interpreter's venv: the model goes to it as a temp JSON
(`<cli> --model FILE [--html OUT]`, with `--quiet` never passed — its suppression of the
path line must not blind the caller) and the page path comes back on a `HTML: <path>` stdout
line — the CLI protocol declared here, so a renderer that speaks it needs nothing else.

The sidecar declares the same object declaratively (a plugin install registers no entry
points; the hourly self-refresh would silently lose the page otherwise):

    {"contract": 1, "path": "src", "module": "my_extension.stats_", "page": "renderer"}

`path` is a plugin-relative directory added to `sys.path` for the import (it must stay inside
the plugin); `page` names either a registration dict or a page-writer callable at that address.
Only ENABLED installed plugins are read (the `clacoto_path` settings decision). A sidecar
renderer with a `cli` (or whose import stumbles while the CLI exists on PATH) still renders
through the console protocol.

Discovery and rendering are failure-soft (the `claude_plugin_ext` rule): a missing, broken or
throwing entry point degrades to "not present"; no renderer at all answers `''` from the page
helpers — the caller prints ONE clear install line rather than rendering nothing silently.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_stats_renderer   # what is discovered
"""
import importlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

# The standard entry-point group a renderer extension declares its page writer under.
CLACOTO_STATS_RENDERER_GROUP = 'clacoto.stats_renderer'
# The registration-schema version this reader understands.
CLACOTO_STATS_RENDERER_CONTRACT = 1
# How long a sidecar import + attribute read may run before it degrades to "not present".
CLACOTO_STATS_RENDERER_IMPORT_TIMEOUT_S = 3.0
# The plugin-root sidecar a Claude Code plugin install declares its renderer in (no pip dist,
# no entry points there): `{"contract": 1, "path", "module", "page", ...}`.
CLACOTO_STATS_RENDERER_SIDECAR = os.path.join('.clacoto', 'stats_renderer.json')


def clacoto_stats_renderer() -> dict | None:
    """The installed page renderer as one normalized registration; None when nothing is installed.

    Search: discover the stats renderer, renderer registrations entry point, plugin sidecar renderer.

    Sources, in order: the `clacoto.stats_renderer` entry-point group (the pip mode is canonical),
    then the sidecars of enabled installed plugins (the plugin mode). A callable registration is
    read as the page writer itself.

    Returns:
        dict|None: `{contract, name, page, legacy, cli}` — `page`/`legacy` callables (None when
        unresolved), `cli` the renderer's console-script name ('' when it declares none); a
        resolved `cli` alone is a usable renderer (the console protocol). None — no renderer at
        all. Failure-soft: a broken registration is "not present", never an exception.
    """
    for point in _entry_points():
        registration = _load(point)
        norm = _normalize(registration, getattr(point, 'name', ''))
        if norm is not None:
            return norm
    for norm in _plugin_sidecar_renderers():
        if norm is not None:
            return norm
    return None


def clacoto_stats_renderer_page(model: dict, path: str = '') -> str:
    """The model as the HTML page through the discovered renderer; '' when none is installed.

    Search: render stats model via discovered renderer, stats page delegate, renderer console protocol.

    Args:
        model: the versioned report model (`tool_stats_model`).
        path: an explicit file path; empty — the renderer's own default page location.

    Returns:
        str: the written page path ('' when no renderer is installed, or it stumbled).
    """
    registration = clacoto_stats_renderer()
    if registration is None:
        return ''
    return _page_of(registration, model, path)


def clacoto_stats_renderer_legacy(data: dict) -> str:
    """The legacy collect dict as an HTML page through the discovered renderer; '' when none.

    Search: legacy stats collect via renderer, hook tool-stats html delegate seam.

    Args:
        data: a `tool_stats_collect` dictionary (the hook's `/tool-stats html|pdf` path).

    Returns:
        str: a full HTML document, or '' when no installed renderer offers a legacy render.
    """
    registration = clacoto_stats_renderer()
    if registration is None:
        return ''
    if registration['legacy'] is None:
        return ''
    try:
        return str(registration['legacy'](data))
    except Exception:                                   # noqa: BLE001 — a broken renderer is absent
        return ''


def _entry_points() -> list:
    """The entry points of the renderer group; [] when no metadata backend or a broken install."""
    try:
        return list(importlib.metadata.entry_points(group=CLACOTO_STATS_RENDERER_GROUP))
    except Exception:                                   # noqa: BLE001 — discovery is failure-soft
        return []


def _load(point):
    """The registration object behind one entry point; None when it stumbles."""
    try:
        return point.load()
    except Exception:                                   # noqa: BLE001 — a broken extension is absent
        return None


def _normalize(registration, name: str = '') -> dict | None:
    """A registration dict (or a bare page-writer callable) as the normalized shape; None if unusable."""
    if callable(registration):
        registration = {'page': registration}
    if not isinstance(registration, dict):
        return None
    if registration.get('contract', CLACOTO_STATS_RENDERER_CONTRACT) != CLACOTO_STATS_RENDERER_CONTRACT:
        return None
    page = registration.get('page')
    legacy = registration.get('legacy')
    cli = str(registration.get('cli') or '')
    page = page if callable(page) else None
    legacy = legacy if callable(legacy) else None
    if page is None and legacy is None and not cli:
        return None
    return {'contract': CLACOTO_STATS_RENDERER_CONTRACT, 'name': str(name or ''),
            'page': page, 'legacy': legacy, 'cli': cli}


def _page_of(registration: dict, model: dict, path: str = '') -> str:
    """One page write through a normalized registration: the importable page, else the CLI protocol."""
    if registration['page'] is not None:
        try:
            return str(registration['page'](model, path))
        except Exception:                               # noqa: BLE001 — a stumbling renderer is absent
            pass
    if registration['cli']:
        return _render_via_console(registration['cli'], model, path)
    return ''


def _render_via_console(exe_name: str, model: dict, path: str = '') -> str:
    """Render through a renderer's console script: a temp model JSON in, the page path out.

    Search: render stats via renderer console script, subprocess renderer html render,
    out of venv page writer fallback.

    The declared CLI protocol (module docstring): `<exe> --model FILE [--html OUT]` and no
    `--quiet` — the renderer must print its page path on an `HTML: <path>` line (its summary,
    if any, is captured here and discarded).

    Returns:
        str: the written page path; '' when the script is absent, failed or answered no path.
    """
    exe = shutil.which(exe_name)
    if not exe:
        return ''
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as tmp:
        json.dump(model, tmp, ensure_ascii=False)
        model_path = tmp.name
    try:
        cmd = [exe, '--model', model_path]
        if path:
            cmd += ['--html', path]
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            return ''
        if path:
            return os.path.abspath(os.path.expanduser(path))
        for line in (done.stdout or '').splitlines():
            if line.startswith('HTML: '):
                return line.split(': ', 1)[1]
        return ''
    except Exception:                                   # noqa: BLE001 — the fallback is optional
        return ''
    finally:
        try:
            os.unlink(model_path)
        except OSError:
            pass


def _plugin_sidecars() -> list:
    """`(install_path, sidecar_data)` for every enabled installed plugin with a readable renderer sidecar.

    The registry and the enabled decision are the `clacoto_path` helpers (the same ones the
    sections seam and the plugin floors read) — a wheel ships no `clacoto_path`, so the import
    is failure-soft: no plugin mode.
    """
    try:
        from clacoto_path import (_plugin_depends_on_clacoto,  # noqa: PLC0415 — the plugin-mode seam
                                  _plugin_install_entries, clacoto_path_plugin_enabled)
    except ImportError:
        return []
    out, seen = [], set()
    try:
        entries = _plugin_install_entries(os.path.expanduser('~'))
    except Exception:                                   # noqa: BLE001 — a broken registry is "no plugins"
        return []
    for name, install in entries:
        if install in seen:
            continue
        seen.add(install)
        try:
            if not _plugin_depends_on_clacoto(install) or not clacoto_path_plugin_enabled(name):
                continue
            with open(os.path.join(install, CLACOTO_STATS_RENDERER_SIDECAR), encoding='utf-8') as fh:
                data = json.load(fh)
        except Exception:                               # noqa: BLE001 — any plugin failure degrades alone
            continue
        if isinstance(data, dict) and data.get('contract') == CLACOTO_STATS_RENDERER_CONTRACT:
            out.append((install, data))
    return out


def _plugin_sidecar_renderers() -> list:
    """Normalized renderer registrations from the installed enabled plugins' sidecars."""
    return [_normalize(_sidecar_page(install, data), name=install)
            for install, data in _plugin_sidecars()]


def _sidecar_page(install: str, data: dict) -> dict:
    """The sidecar declaration as a registration dict: the importable `page`, plus its `cli`."""
    registration = {'contract': CLACOTO_STATS_RENDERER_CONTRACT,
                    'cli': str(data.get('cli') or '')}
    module_name, attr = str(data.get('module') or ''), str(data.get('page') or '')
    floor = _sidecar_inside(install, data.get('path'))
    if floor is None or not module_name or not attr:
        return registration
    held: list = []

    def fetch():
        sys.path.insert(0, str(floor))
        try:
            module = importlib.import_module(module_name)
            held.append(getattr(module, attr))
        except Exception:                               # noqa: BLE001 — a broken module is absent;
            pass                                        # a raw thread exception would only be noise
        finally:
            try:
                sys.path.remove(str(floor))             # the window is the import, not the session
            except ValueError:
                pass

    worker = threading.Thread(target=fetch, daemon=True)
    worker.start()
    worker.join(CLACOTO_STATS_RENDERER_IMPORT_TIMEOUT_S)
    if held:
        value = held[0]
        if callable(value) and not isinstance(value, dict):
            registration['page'] = value
        elif isinstance(value, dict):
            registration.update({k: v for k, v in value.items() if k in ('page', 'legacy', 'cli')})
    return registration


def _sidecar_inside(install: str, rel):
    """A sidecar path resolved inside the plugin root; None when absolute, escaping or empty."""
    if not rel:
        return None
    try:
        floor = (Path(install) / str(rel)).resolve()
        root = Path(install).resolve()
    except OSError:
        return None
    return floor if floor.is_dir() and root in floor.parents else None


def _main(argv) -> int:
    """CLI: print the discovered renderer (discovery only — no render)."""
    registration = clacoto_stats_renderer()
    print(f'renderer group {CLACOTO_STATS_RENDERER_GROUP!r}, contract {CLACOTO_STATS_RENDERER_CONTRACT}, '
          f'sidecar {CLACOTO_STATS_RENDERER_SIDECAR!r}')
    if registration is None:
        print('  no stats renderer installed')
        return 0
    print(f"  name: {registration['name'] or '(unnamed)'}")
    print(f"  page: {'yes' if registration['page'] is not None else 'no'}")
    print(f"  legacy: {'yes' if registration['legacy'] is not None else 'no'}")
    print(f"  cli: {registration['cli'] or '(none)'}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
