"""
The virtual environment of a project: setup creates `.venv` and installs the dependencies itself.

Search: project virtual environment setup, venv with layer dependencies installed, one command to a working venv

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

The dev mode of a pip install is the standard editable install: `pip install -e <checkout>`
works natively (PEP 660) now that the layer is a plain src-layout package — edits in the
checkout are live at the next start, no reinstall and no path bootstrap.

    python3 -m clacoto.project.project_venv [root]        # show what is up with .venv

The module is deliberately on bare stdlib: system python3 calls it, which holds nothing yet — the
install begins with it.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from clacoto.project.project import CLACOTO_MODULES_DIR, clacoto_submodule_dirs, clacoto_tool_dirs

# The Clacoto directory: it gives the path to requirements-tools.txt wherever the project stands.
PROJECT_VENV_MODULES_DIR = CLACOTO_MODULES_DIR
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

    Search: are the layer dependencies alive in this interpreter, import probe of the venv, is this venv ready for the layer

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


if __name__ == '__main__':
    argv = sys.argv[1:]
    got = project_venv_ensure(argv[0] if argv else '.')
    print(f"state={got['state']} reboot={got['reboot']} python={got['python']}")
    sys.exit(1 if got['error'] else 0)
