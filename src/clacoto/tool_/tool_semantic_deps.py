"""Installing search by meaning: the two libraries and the model, once per machine.

Search: install semantic search, bge-m3 libraries and model install, onnxruntime tokenizers setup, semantic search readiness
Documentation: tool_find_semantic

The semantic top-up of `tool_find` needs `onnxruntime` and `tokenizers` in some
interpreter the encoder can use, plus the `gpahal/bge-m3-onnx-int8` model snapshot
in the Hugging Face cache. Until now nothing installed either — the search silently
stayed lexical. This module is the whole installation: `tool_semantic_deps_state`
says what is there (the encoder's own probes, no service, no model load) and
`tool_semantic_deps_run` does only what is missing, into the encoder's own
environment (`~/.local/share/clacoto-encoder/venv`). Everything runs locally, once
per machine: about 160 MB of libraries and about 560 MB of model.

    cct tool_.tool_semantic_deps            # state only, downloads nothing
    cct tool_.tool_semantic_deps --apply    # download what is missing
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import clacoto.tool_.tool_semantic_encoder as encoder
from clacoto.tool_.tool_semantic_encoder import TOOL_SEMANTIC_OWN_PY

# The model repository the snapshot in the HF cache is downloaded from.
TOOL_SEMANTIC_DEPS_MODEL_REPO = 'gpahal/bge-m3-onnx-int8'
# What the download costs, in megabytes: the libraries and the model, once per machine.
TOOL_SEMANTIC_DEPS_LIBRARIES_MB = 160
TOOL_SEMANTIC_DEPS_MODEL_MB = 560
# The command that does the installation (the `--apply` form; the plain form only reports).
TOOL_SEMANTIC_DEPS_COMMAND = 'cct tool_.tool_semantic_deps --apply'
# The libraries: the encoder needs the first two, the third downloads the model.
TOOL_SEMANTIC_DEPS_PACKAGES = ('onnxruntime>=1.20', 'tokenizers', 'huggingface_hub')


def tool_semantic_deps_state() -> dict:
    """What search by meaning has on this machine: the libraries, the model, and whether both are there.

    Search: semantic search state, are the semantic libraries and model installed, check search by meaning readiness

    Libraries mean some candidate interpreter of the encoder (its own choice, fresh
    probe) imports `onnxruntime` and `tokenizers`; the model means the snapshot the
    encoder itself looks for is really in the HF cache. Starts no service, loads no
    model.

    Returns:
        dict: `{'libraries': bool, 'model': bool, 'ready': bool}` — `ready` is both.
    """
    libraries = encoder.tool_semantic_encoder_python() is not None
    model = encoder.tool_semantic_encoder_model_snapshot() is not None
    return {'libraries': libraries, 'model': model, 'ready': libraries and model}


def tool_semantic_deps_run() -> list[dict]:
    """Download only what is missing; a failed step stops the rest.

    Search: install semantic search now, download the missing semantic libraries and model, semantic install steps

    Libraries go into the encoder's own environment (`uv venv` when `uv` is present,
    otherwise `python -m venv`), then `onnxruntime>=1.20` and `tokenizers`; the model
    comes with the `huggingface_hub` of that same environment.
    A second run on a ready machine does nothing.

    Returns:
        list[dict]: one step per operation, `{'name': str, 'ok': bool, 'reason': str}`
        in the order run; a failed step carries its last error line and the later
        steps are absent (empty when everything was already there).
    """
    state = tool_semantic_deps_state()
    if state['ready']:
        return []
    steps = []
    # The libraries may stand in an interpreter that cannot download: then the encoder's own environment is made too.
    if not state['libraries'] or not _tool_semantic_deps_can_download():
        steps += _tool_semantic_deps_libraries()
        if not all(step['ok'] for step in steps):
            return steps
    if not state['model']:
        steps.append(_tool_semantic_deps_model())
    return steps


def tool_semantic_deps_plan(state: dict) -> str:
    """What the plain command would download for this state, with the sizes and the exact command.

    Search: what semantic search download costs, semantic install plan and sizes, what would be downloaded for search by meaning

    Args:
        state: the dict of `tool_semantic_deps_state`.

    Returns:
        str: the download line and the `--apply` command; empty when `ready`.
    """
    parts = []
    total = 0
    if not state['libraries']:
        parts.append(f'libraries (about {TOOL_SEMANTIC_DEPS_LIBRARIES_MB} MB)')
        total += TOOL_SEMANTIC_DEPS_LIBRARIES_MB
    if not state['model']:
        parts.append(f'model (about {TOOL_SEMANTIC_DEPS_MODEL_MB} MB)')
        total += TOOL_SEMANTIC_DEPS_MODEL_MB
    if not parts:
        return ''
    return (f'would download: {", ".join(parts)} — about {total} MB in total, once per machine, '
            f'everything runs locally\nto install: {TOOL_SEMANTIC_DEPS_COMMAND}')


def _main(argv=None) -> int:
    """The command line: state only by default; `--apply` downloads what is missing.

    Search: semantic install command line, check semantic search without downloading, apply semantic search install

    Never asks anything interactively — the agent asks the human and passes `--apply`
    only on a yes. Exit 0 when ready, 1 when something is missing or failed.
    """
    parser = argparse.ArgumentParser(
        description='Search by meaning: report the state, or with --apply install what is missing.')
    parser.add_argument('--apply', action='store_true',
                        help='download what is missing (without it nothing is downloaded)')
    args = parser.parse_args(argv)
    if not args.apply:
        state = tool_semantic_deps_state()
        _tool_semantic_deps_print_state(state)
        plan = tool_semantic_deps_plan(state)
        if plan:
            print(plan)
        return 0 if state['ready'] else 1
    steps = tool_semantic_deps_run()
    if not steps:
        print('already ready: nothing to download')
    for step in steps:
        mark = '✅' if step['ok'] else '❌'
        print(f"{mark} {step['name']}" + (f" — {step['reason']}" if step['reason'] else ''))
    state = tool_semantic_deps_state()
    print('ready' if state['ready'] else 'not ready yet')
    return 0 if state['ready'] else 1


# --- the steps, private helpers at the end ---

def _tool_semantic_deps_libraries() -> list[dict]:
    """The libraries into the encoder's own environment: the venv first (when absent), then the install."""
    steps = []
    if not Path(TOOL_SEMANTIC_OWN_PY).exists():
        if shutil.which('uv'):
            create = ['uv', 'venv', str(_tool_semantic_deps_venv_dir())]
        else:
            create = [sys.executable, '-m', 'venv', str(_tool_semantic_deps_venv_dir())]
        step = _tool_semantic_deps_step('libraries: create environment', create, 'created')
        steps.append(step)
        if not step['ok']:
            return steps
    if shutil.which('uv'):
        install = ['uv', 'pip', 'install', '--python', str(TOOL_SEMANTIC_OWN_PY),
                   *TOOL_SEMANTIC_DEPS_PACKAGES]
    else:
        install = [str(TOOL_SEMANTIC_OWN_PY), '-m', 'pip', 'install', *TOOL_SEMANTIC_DEPS_PACKAGES]
    steps.append(_tool_semantic_deps_step('libraries', install, 'installed'))
    return steps


def _tool_semantic_deps_model() -> dict:
    """The model snapshot, downloaded by the encoder's own environment."""
    return _tool_semantic_deps_step('model', [
        str(TOOL_SEMANTIC_OWN_PY), '-c', 'from huggingface_hub import snapshot_download; '
                                         f"snapshot_download('{TOOL_SEMANTIC_DEPS_MODEL_REPO}')"], 'downloaded')


def _tool_semantic_deps_can_download() -> bool:
    """Whether the encoder's own environment has the library that downloads; no `hf` of the machine is trusted."""
    return Path(TOOL_SEMANTIC_OWN_PY).exists() and _tool_semantic_deps_run(
        [str(TOOL_SEMANTIC_OWN_PY), '-c', 'import huggingface_hub'])[0]


def _tool_semantic_deps_venv_dir() -> Path:
    """The encoder's own environment directory: the parent of the `bin` holding its interpreter."""
    return Path(TOOL_SEMANTIC_OWN_PY).parents[1]


def _tool_semantic_deps_step(name: str, argv: list, success_reason: str) -> dict:
    """Run one command as a step: `ok` by its exit code, the reason its last error line (or the success word)."""
    ok, reason = _tool_semantic_deps_run(argv)
    return {'name': name, 'ok': ok, 'reason': reason if not ok else success_reason}


def _tool_semantic_deps_run(argv: list) -> tuple[bool, str]:
    """Run one command capturing its output; the last non-empty line of stderr (else stdout) on a failure."""
    try:
        result = subprocess.run(argv, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f'{type(exc).__name__}: {exc}'
    if result.returncode == 0:
        return True, ''
    for output in (result.stderr, result.stdout):
        lines = [line for line in output.splitlines() if line.strip()]
        if lines:
            return False, lines[-1].strip()
    return False, f'exit {result.returncode}'


def _tool_semantic_deps_print_state(state: dict) -> None:
    """Print the three state lines: libraries, model, ready — plain words, no service started."""
    print(f"libraries: {'ready' if state['libraries'] else 'missing'}")
    print(f"model: {'ready' if state['model'] else 'missing'}")
    print(f"ready: {'yes' if state['ready'] else 'no'}")


if __name__ == '__main__':
    sys.exit(_main())
