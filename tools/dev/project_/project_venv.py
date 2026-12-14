"""
The virtual environment of a project: setup creates `.venv` and installs the dependencies itself.

"Just run pip install -r requirements.txt" is a dead end: the core is thin, while the hooks, the
doctor and half of the tools live on top of `requirements-tools.txt` (python-dotenv is there too).
The instruction "install it yourself" works exactly for someone who already knows what to install;
a clean install on a bare system python died at `No module named 'dotenv'` — including setup
itself. So the dependencies are put in place by `setup`, not by a person:

* there is no `.venv` — create one (`uv venv` if uv is in PATH, otherwise `python3 -m venv`) and
  install `requirements-tools.txt`;
* `.venv` exists and the dependencies import — do nothing (the second run takes seconds);
* `.venv` exists, the dependencies are missing — install them into it without recreating it;
* `.venv` is a symlink (a linked checkout) or `CLACOTO_PYTHON` is set — only report it: setup does
  not touch a foreign environment.

An install refusal is a separate red line and a non-zero setup return code; the files are laid out
all the same. It prints every action before doing it.

The dev mode of a pip install lives here too: `pth-install` writes `clacoto.pth` pointing at a
layer checkout into a venv's site-packages — the same activation the wheel's `.pth` does
(`pip install -e` itself is refused by the build hook: it would lay no floors); `pth-remove`
takes the file back.

    python3 -m project_.project_venv [root]        # show what is up with .venv
    python3 -m project_.project_venv pth-install [--layer <checkout>] [--venv <dir>]
    python3 -m project_.project_venv pth-remove [--venv <dir>]

The module is deliberately on bare stdlib: system python3 calls it, which holds nothing yet — the
install begins with it.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from clacoto_boot import CLACOTO_BOOT_PTH, clacoto_boot_pth_text
from project_.project_ import clacoto_submodule_dirs, clacoto_tool_dirs

# The Clacoto directory: it gives the path to requirements-tools.txt wherever the project stands.
PROJECT_VENV_MODULES_DIR = Path(__file__).resolve().parents[3]
# What we install: the tools of the layer (dotenv, PIL, numpy, …) — not the thin requirements.txt core.
PROJECT_VENV_REQUIREMENTS = PROJECT_VENV_MODULES_DIR / 'requirements-tools.txt'
# The venv name in the project root — bin.sh.tmpl, the hooks and `project_python` read it.
PROJECT_VENV_DIR = '.venv'
PROJECT_VENV_PYTHON = '.venv/bin/python'
# The "are the dependencies alive" probe: the layer + the packages without which half of the modules do not import.
# The first entry is the layer itself: it catches an interpreter that is too old for PYTHONPATH.
PROJECT_VENV_PROBE_MODULES = ('dotenv', 'PIL', 'numpy', 'cryptography', 'Crypto')
PROJECT_VENV_PROBE = '''
import sys
missing = []
for name in sys.argv[1:]:
    try:
        __import__(name)
    except Exception as exc:
        missing.append(f'{name}: {exc}')
if missing:
    print('; '.join(missing))
    sys.exit(1)
'''
# Installing a package takes minutes (pydantic-ai, mcp); a pip that hangs forever hangs setup too.
PROJECT_VENV_TIMEOUT = 1800.0


def project_venv_ensure(root='.', no_venv=False, say=None) -> dict:
    """
    Bring the `.venv` of a project to life: create it, install into it, or only report it.

    Search: create the project venv; install the clacoto dependencies; a clacoto
    install without pip by hand.

    The rules are in the file header. It is idempotent: a live `.venv` passes the probe and stays
    as it is; a foreign environment (`CLACOTO_PYTHON`, a `.venv` symlink) is not created, not
    deleted and not extended.

    Args:
        root: the project root.
        no_venv: create nothing and install nothing (`setup --no-venv`); a diagnosis only.
        say: where to print the actions; the process stderr by default.

    Returns:
        dict: {'state': 'skipped' | 'external' | 'symlink' | 'ok' | 'created' |
                       'installed' | 'broken' | 'failed',
               'python': the path to the venv interpreter (or ''),
               'lines': [the lines of what was done/reported],
               'error': the red refusal line or '',
               'reboot': whether to restart setup under the new interpreter already}.
    """
    say = say or (lambda text: print(text, file=sys.stderr, flush=True))
    root = Path(root).resolve()
    venv = root / PROJECT_VENV_DIR
    py = root / PROJECT_VENV_PYTHON
    out = {'state': '', 'python': str(py), 'lines': [], 'error': '', 'reboot': False}

    def report(line):
        out['lines'].append(line)
        say(line)

    env_py = os.environ.get('CLACOTO_PYTHON', '').strip()
    if no_venv:
        out['state'] = 'skipped'
        report('+ --no-venv: I create no .venv and install no dependencies')
        return out
    if env_py:
        out['state'] = 'external'
        out['python'] = env_py                    # they work with it — the .venv path from the scaffold does not count
        report(f'+ CLACOTO_PYTHON={env_py}: I leave the venv alone, the dependencies are the interpreter side')
        return out
    if venv.is_symlink():
        ok, detail = project_venv_probe(str(py) if py.is_file() else '', root)
        out['state'] = 'symlink'
        report(f'+ {venv.name} is a symlink (a linked checkout): I install nothing into it'
               + ('' if ok else f', and the dependencies do not import ({detail})'))
        return out
    if not venv.exists():
        report('+ there is no .venv — I create the project environment and install its dependencies')
        if not _project_venv_create(root, py, report):
            out['state'] = 'failed'
            out['error'] = (f'the .venv was not created: {out["lines"][-1]} — the fix: '
                            'python3 -m venv .venv && .venv/bin/python3 -m pip install -r '
                            f'{PROJECT_VENV_REQUIREMENTS} (or put uv into PATH)')
            return out
        out['state'] = 'created'
        out['reboot'] = True
        return out
    if not (py.is_file() and os.access(py, os.X_OK)):
        out['state'] = 'broken'
        out['error'] = (f'the .venv exists but {PROJECT_VENV_PYTHON} does not execute — I neither recreate '
                        f'nor delete it: fix it yourself (python3 -m venv --clear {PROJECT_VENV_DIR}) '
                        'or remove the directory and repeat setup')
        return out
    ok, detail = project_venv_probe(str(py), root)
    if ok:
        out['state'] = 'ok'                       # a live venv: the second run goes without an install
        return out
    report(f'+ the existing .venv lacks dependencies ({detail}) — I install into it')
    if not _project_venv_install(py, report):
        out['state'] = 'failed'
        out['error'] = (f'the dependencies did not install into the .venv: {out["lines"][-1]} — the fix: '
                        f'.venv/bin/python3 -m pip install -r {PROJECT_VENV_REQUIREMENTS}')
        return out
    out['state'] = 'installed'
    out['reboot'] = True
    return out


def project_venv_probe(py: str, root='.'):
    """Whether the dependencies of the layer are alive in this interpreter: an import probe with the PYTHONPATH of an entry point.

    Args:
        py: the path to python; empty — False for certain.
        root: the project root (its `.clacoto` and `clacoto` go into the PYTHONPATH of the probe).

    Returns:
        tuple: (bool, the refusal reason) — ''.
    """
    if not py or not (Path(py).is_file() and os.access(py, os.X_OK)):
        return False, 'the interpreter does not execute'
    root = Path(root).resolve()
    env = dict(os.environ, PYTHONPATH=':'.join(       # wherever the layer lies, there it goes into PYTHONPATH
        [str(d) for d in clacoto_tool_dirs(root) + clacoto_submodule_dirs(root)]
        + [str(PROJECT_VENV_MODULES_DIR)]))
    try:
        done = subprocess.run([py, '-c', PROJECT_VENV_PROBE, *PROJECT_VENV_PROBE_MODULES],
                              capture_output=True, text=True, timeout=120, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f'the probe did not start: {exc}'
    if done.returncode != 0:
        detail = done.stdout.strip() or (done.stderr.strip().splitlines() or [''])[-1]
        return False, detail or f'the return code {done.returncode}'
    return True, ''


def project_venv_pth_install(layer=None, venv=PROJECT_VENV_DIR, say=None) -> dict:
    """
    Point a venv at a layer checkout: write `clacoto.pth` into its site-packages (the dev mode).

    Search: dev mode pip install; link a layer checkout into a venv; write clacoto.pth.

    `pip install -e` does not work for the layer: setuptools' editable path never runs the build
    hook, so no floors are laid and the imports die. This explicit step replaces it: the `.pth`
    puts the checkout root on `sys.path` at every interpreter start and runs the boot
    (`clacoto_boot`) — the floors land after the existing entries, exactly like the wheel's `.pth`.
    Edits in the checkout are live at the next start, no reinstall. Idempotent: an identical file
    is left as it is.

    Args:
        layer: the layer checkout root (the directory holding `clacoto_path.py`);
            empty — this layer's own checkout.
        venv: the virtual environment directory; its `lib/python*/site-packages` receives the file.
        say: where to print the actions; the process stderr by default.

    Returns:
        dict: {'state': 'written' | 'ok' | 'failed',
               'pth': the written file's path (or ''),
               'lines': [the lines of what was done/reported],
               'error': the red refusal line or ''}.
    """
    say = say or (lambda text: print(text, file=sys.stderr, flush=True))
    out = {'state': '', 'pth': '', 'lines': [], 'error': ''}

    def report(line):
        out['lines'].append(line)
        say(line)

    layer = Path(layer).resolve() if layer else PROJECT_VENV_MODULES_DIR
    if not (layer / 'clacoto_path.py').is_file():
        out['state'] = 'failed'
        out['error'] = f'{layer} is not a layer checkout: no clacoto_path.py in it'
        report(f'+ {out["error"]}')
        return out
    site = _project_venv_site_packages(Path(venv).resolve())
    if site is None:
        out['state'] = 'failed'
        out['error'] = (f'{venv} has no site-packages (lib/python*/site-packages) — '
                        'create the venv first: python3 -m venv ' + str(venv))
        report(f'+ {out["error"]}')
        return out
    pth = site / CLACOTO_BOOT_PTH
    text = clacoto_boot_pth_text(str(layer))
    out['pth'] = str(pth)
    if pth.is_file() and pth.read_text(encoding='utf-8') == text:
        out['state'] = 'ok'
        report(f'+ {pth} already points at {layer}')
        return out
    pth.write_text(text, encoding='utf-8')
    out['state'] = 'written'
    report(f'+ {pth} -> {layer}')
    return out


def project_venv_pth_remove(venv=PROJECT_VENV_DIR, say=None) -> dict:
    """
    Take the dev-mode `clacoto.pth` out of a venv: the checkout stops being the layer there.

    Search: remove clacoto.pth; unlink a layer checkout from a venv; undo pth-install.

    Only the file this layer writes is touched (`clacoto.pth` in the venv's site-packages);
    a missing file is not an error — the state says `absent`. The wheel install of the same
    name is a different file in a different venv: `pip uninstall clacoto` removes that one.

    Args:
        venv: the virtual environment directory.
        say: where to print the actions; the process stderr by default.

    Returns:
        dict: {'state': 'removed' | 'absent' | 'failed',
               'pth': the file's path (or ''),
               'lines': [the lines of what was done/reported],
               'error': the red refusal line or ''}.
    """
    say = say or (lambda text: print(text, file=sys.stderr, flush=True))
    out = {'state': '', 'pth': '', 'lines': [], 'error': ''}

    def report(line):
        out['lines'].append(line)
        say(line)

    site = _project_venv_site_packages(Path(venv).resolve())
    if site is None:
        out['state'] = 'failed'
        out['error'] = f'{venv} has no site-packages (lib/python*/site-packages)'
        report(f'+ {out["error"]}')
        return out
    pth = site / CLACOTO_BOOT_PTH
    out['pth'] = str(pth)
    if not pth.is_file():
        out['state'] = 'absent'
        report(f'+ {pth} is not there — nothing to remove')
        return out
    pth.unlink()
    out['state'] = 'removed'
    report(f'+ {pth} removed')
    return out


# ----------------------------------------------------------------------- below

def _project_venv_create(root: Path, py: Path, report) -> bool:
    """Create `.venv` and put requirements-tools.txt into it; False — the refusal line was already said."""
    uv = shutil.which('uv')
    if uv:
        report(f'  {uv} venv {root / PROJECT_VENV_DIR}')
        if subprocess.run([uv, 'venv', str(root / PROJECT_VENV_DIR)],
                          capture_output=True, text=True).returncode != 0:
            report('uv venv did not pass')
            return False
        return _project_venv_install(py, report, uv=uv)
    base = shutil.which('python3') or sys.executable
    report(f'  {base} -m venv {root / PROJECT_VENV_DIR}')
    done = subprocess.run([base, '-m', 'venv', str(root / PROJECT_VENV_DIR)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        report('python3 -m venv did not pass: ' + _project_venv_tail(done))
        return False
    return _project_venv_install(py, report)


def _project_venv_install(py: Path, report, uv: str = '') -> bool:
    """requirements-tools.txt into the venv interpreter: uv if it can, otherwise the pip of that python."""
    uv = uv or (shutil.which('uv') or '')
    if uv:                                    # uv venv creates a venv without pip — uv itself installs
        cmd = [uv, 'pip', 'install', '--python', str(py), '-r', str(PROJECT_VENV_REQUIREMENTS)]
    else:
        cmd = [str(py), '-m', 'pip', 'install', '-r', str(PROJECT_VENV_REQUIREMENTS)]
    report('  ' + ' '.join(cmd) + '   # this takes minutes, it is not hung')
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=PROJECT_VENV_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        report(f'the install failed: {exc}')
        return False
    if done.returncode != 0:
        report('pip did not pass: ' + _project_venv_tail(done))
        return False
    return True


def _project_venv_tail(done) -> str:
    """The last meaningful line of a process refusal — without a traceback over half the screen."""
    lines = [one for one in (done.stderr or done.stdout or '').strip().splitlines() if one.strip()]
    return lines[-1] if lines else f'the return code {done.returncode}'


def _project_venv_site_packages(venv: Path):
    """The venv's site-packages by the standard layout; None — no such directory.

    The layout is the venv module's own (`lib/pythonX.Y/site-packages`, `lib64` on some
    distributions, `Lib/site-packages` on Windows) — no interpreter run is needed, so the
    answer is the same on a machine where the venv's python does not execute yet.
    """
    for pattern in ('lib/python*/site-packages', 'lib64/python*/site-packages',
                    'Lib/site-packages'):
        hits = sorted(venv.glob(pattern))
        if hits:
            return hits[0]
    return None


if __name__ == '__main__':
    argv = sys.argv[1:]
    if argv and argv[0] in ('pth-install', 'pth-remove'):
        parser = argparse.ArgumentParser(
            prog=f'project_venv {argv[0]}',
            description='the dev mode of a pip install: clacoto.pth pointing at a layer checkout')
        parser.add_argument('--venv', default=PROJECT_VENV_DIR,
                            help='the virtual environment directory (default: .venv)')
        if argv[0] == 'pth-install':
            parser.add_argument('--layer', default=str(PROJECT_VENV_MODULES_DIR),
                                help='the layer checkout root (default: this checkout)')
        args = parser.parse_args(argv[1:])
        got = (project_venv_pth_install(args.layer, args.venv) if argv[0] == 'pth-install'
               else project_venv_pth_remove(args.venv))
        print(f"state={got['state']} pth={got['pth']}")
        sys.exit(1 if got['error'] else 0)
    got = project_venv_ensure(argv[0] if argv else '.')
    print(f"state={got['state']} reboot={got['reboot']} python={got['python']}")
    sys.exit(1 if got['error'] else 0)
