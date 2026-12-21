"""The ecosystem no-real-model guard: the switch, the loud refusal, the fake, the marker, the static line.

Search: no real model guard tests, fake encoder fixture test, clacoto_real_encoder marker test,
test_model_import static rule test, encoder factory refuses real model in a test.

The guard lives in `tests_/tests_model_guard.py` and is installed by the shared isolation plugin
(`tests_.tests_isolation`) at session start. These tests prove the contract end to end: the switch is
set and inherited, the encoder factory and the library boundary refuse a real model loudly, the fake
encoder is deterministic, the one opt-in marker lifts the switch, and the precheck static line stops a
direct model import. Model libraries are imported lazily inside the tests that exercise the refusal —
a module-top model import would itself trip the static line (T6).
"""
import ast
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from clacoto_tools.tests_.tests_model_guard import (
    CLACOTO_REAL_ENCODER_MARKER, CLACOTO_TESTS_NO_REAL_MODEL_ENV,
    ClacotoRealModelForbiddenError, clacoto_model_guard_active,
    clacoto_model_guard_fake_encoder)
from clacoto.tool_ import tool_semantic_encoder as enc

ROOT = Path(__file__).resolve().parents[1]


def test_switch_is_set_for_the_session():
    """The isolation plugin set the no-real-model switch at session start; the guard reads it on."""
    assert os.environ.get(CLACOTO_TESTS_NO_REAL_MODEL_ENV) == '1'
    assert clacoto_model_guard_active()


def test_hf_cache_env_redirected_into_the_temp_home():
    """The huggingface cache env points into the temporary home, not the real ~/.cache."""
    for name in ('HF_HOME', 'HF_HUB_CACHE', 'TRANSFORMERS_CACHE'):
        value = os.environ.get(name, '')
        assert value.startswith(tempfile.gettempdir()), f'{name}={value} is not under the temp home'
        assert '.cache' in value and 'huggingface' in value


def test_fake_encoder_fixture_is_deterministic(fake_encoder):
    """The shared fake encoder is the deterministic one: stable, unit-norm, tagged, meaning-aware."""
    assert fake_encoder is clacoto_model_guard_fake_encoder
    texts = ['screen shot', 'database query', 'screen shot']
    first = fake_encoder(texts)
    assert first == fake_encoder(texts)                 # stable run to run
    assert first[0] == first[2] and first[0] != first[1]  # same text same vector, distinct apart
    assert abs(sum(v * v for v in first[0]) - 1.0) < 1e-9  # unit norm
    assert fake_encoder.model_tag == 'fake-encoder'
    # shared words land closer than unrelated ones (cosine), so ranking by meaning works
    a, b, c = fake_encoder(['screen shot', 'screen capture', 'database query'])
    dot = lambda u, v: sum(x * y for x, y in zip(u, v))
    assert dot(a, b) > dot(a, c)


def test_encoder_factory_refuses_the_real_model_in_process(monkeypatch):
    """A direct factory call with the switch on raises the loud refusal naming the fixture/marker."""
    monkeypatch.setattr(enc, '_PROCESS_ENCODER', None)   # clear the slot so the real load is attempted
    with pytest.raises(ClacotoRealModelForbiddenError, match='fake_encoder'):
        enc._semantic_encoder()


def test_library_boundary_blocks_inference_session():
    """The catch-all guards onnxruntime.InferenceSession: constructing a real session raises loudly."""
    import onnxruntime as ort   # lazy: the import hook guards the entry point under the switch

    with pytest.raises(ClacotoRealModelForbiddenError, match='clacoto_real_encoder'):
        ort.InferenceSession('does-not-exist.onnx')


def test_subprocess_inherits_the_switch_and_refuses():
    """A subprocess inherits the switch: the layer's encoder factory refuses there too (no model load)."""
    env = {**os.environ, 'PYTHONPATH': f'{ROOT}/src:{ROOT}'}
    proc = subprocess.run(
        [sys.executable, '-c',
         'from clacoto.tool_.tool_semantic_encoder import _semantic_encoder; _semantic_encoder()'],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode != 0
    assert 'fake_encoder' in proc.stderr and 'clacoto_real_encoder' in proc.stderr
    assert 'ClacotoRealModelForbiddenError' in proc.stderr


@pytest.mark.clacoto_real_encoder
def test_marked_bench_passes_through_the_guard(monkeypatch):
    """The opt-in marker lifts the switch: the factory proceeds past the guard to the real lookup.

    A quality bench opt-in: with the switch lifted the factory does NOT raise the guard error — it
    goes on to the real model lookup, which finds no model in the temporary home (FileNotFoundError).
    That proves the marker let it through; no real ~1 GB model is loaded here.
    """
    assert not clacoto_model_guard_active()              # the marker lifted the switch for this test
    monkeypatch.setattr(enc, '_PROCESS_ENCODER', None)
    with pytest.raises(FileNotFoundError):               # real lookup, temp home empty — not the guard
        enc._semantic_encoder()


def test_static_rule_stops_an_unmarked_model_import():
    """The precheck line (code_lint T6): a module-top model import without the marker is a stop."""
    from clacoto.code_ import code_lint

    src = '"""A test."""\nimport onnxruntime\n'
    findings = code_lint._test_model_check(ast.parse(src), Path('bad_test.py'), src)
    assert any(f['kind'] == 'test_model_import' and f['level'] == 'stop' for f in findings)


def test_static_rule_allows_a_marked_model_import():
    """A file carrying the clacoto_real_encoder marker may import the model library — no finding."""
    from clacoto.code_ import code_lint

    src = ('"""A bench."""\nimport onnxruntime\nimport pytest\n\n\n'
           '@pytest.mark.clacoto_real_encoder\ndef test_bench():\n    """A bench."""\n    assert True\n')
    assert code_lint._test_model_check(ast.parse(src), Path('bench_test.py'), src) == []
    assert CLACOTO_REAL_ENCODER_MARKER == 'clacoto_real_encoder'
