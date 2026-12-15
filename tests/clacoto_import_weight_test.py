"""The weight of imports: the layer's packages import light, the test guards hold.

Every xdist worker collects every test file, so anything a package or a test module
imports at module top lands in all workers at once. The full suite must fit a small
container (peak RSS well under 3 GB with `-n 8`), so the heavy optional stacks stay
behind run-time imports. These tests pin the rule:

* importing every `clacoto` package (and the browser pool) loads no forbidden heavy
  library — torch, diffusers, cv2, playwright, qdrant_client, pydantic_ai and the rest;
* the root conftest's cache reset really clears the path-keyed process caches;
* the real bge-m3 encoder is forbidden for the whole test session;
* OpenCV's OpenCL runtime stays disabled: on a GPU machine the first ORB call otherwise
  loads libcuda and keeps ~100 MB RSS in every worker that touches cv2.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]    # the repo root: this file lives in `tests/`

# The heavy optional stacks: none of them may arrive with a package import. numpy and
# Pillow are core requirements (requirements.txt) and are not on the list.
FORBIDDEN_EAGER_IMPORTS = (
    'torch', 'diffusers', 'transformers', 'tensorflow', 'sentence_transformers',
    'cv2', 'playwright', 'qdrant_client', 'fastembed', 'pydantic_ai',
    'anthropic', 'openai', 'onnxruntime', 'tokenizers', 'scipy', 'pandas', 'matplotlib',
    'aiomysql',
)

_IMPORT_ALL_SCRIPT = '''
import importlib
import sys
from pathlib import Path

repo = sys.argv[1]
sys.path.insert(0, repo)
import clacoto_path  # lays out the layers

base = Path(repo) / 'src' / 'clacoto'
names = sorted(entry.name for entry in base.iterdir()
               if not entry.name.startswith(('__', '.'))
               and (entry.is_dir() or entry.name.endswith('.py')))
for name in names:
    module = name[:-3] if name.endswith('.py') else name
    try:
        importlib.import_module('clacoto.' + module)
    except ImportError as exc:
        # panel_ is a deliberate migration stub: its __init__ raises with the new address.
        if module != 'panel_' or 'moved' not in str(exc):
            raise
import clacoto.browser.browser_pool  # the pool module: playwright must stay behind start()

forbidden = sys.argv[2].split(',')
loaded = [one for one in forbidden if one in sys.modules]
if loaded:
    raise SystemExit('forbidden eager imports: ' + ', '.join(loaded))
print(len(names))
'''


def test_package_imports_load_no_heavy_library():
    """Importing every clacoto package in a clean process loads no forbidden stack.

    A subprocess, not this one: the rest of the suite legitimately loads cv2 and
    playwright at run time, and `sys.modules` here cannot tell the two apart.
    """
    result = subprocess.run(
        [sys.executable, '-c', _IMPORT_ALL_SCRIPT, str(REPO),
         ','.join(FORBIDDEN_EAGER_IMPORTS)],
        capture_output=True, text=True, timeout=120, cwd=str(REPO))
    assert result.returncode == 0, result.stdout + result.stderr
    assert int(result.stdout.strip()) >= 90    # every package really went through the import


def test_cache_reset_clears_the_path_keyed_caches():
    """The conftest reset drops a seeded root inventory: a tmp_path root must not accumulate."""
    import conftest
    import clacoto.tool_.tool_find as tf

    tf._ROOTS_SCAN['/nonexistent/mem-hunt-root'] = [{'name': 'fake'}]
    cleared = conftest.clacoto_test_cache_reset()
    assert '/nonexistent/mem-hunt-root' not in tf._ROOTS_SCAN
    assert 'clacoto.tool_.tool_find._ROOTS_SCAN' in cleared


def test_real_semantic_encoder_is_forbidden_in_tests():
    """The session guard holds: the encoder slot raises instead of loading bge-m3 (~1 GB)."""
    import clacoto.tool_.tool_find_semantic as sem

    with pytest.raises(AssertionError, match='must not load in tests'):
        sem._SEMANTIC_ENCODER(['a query'])


def test_opencv_opencl_stays_disabled_in_tests():
    """The conftest sets OPENCV_OPENCL_RUNTIME=disabled before any cv2 import: the GPU
    runtime costs ~100 MB RSS per worker on a machine with an NVIDIA driver, and the
    synthetic test frames gain nothing from it (identical keypoints and matches).
    """
    assert os.environ.get('OPENCV_OPENCL_RUNTIME') == 'disabled'
