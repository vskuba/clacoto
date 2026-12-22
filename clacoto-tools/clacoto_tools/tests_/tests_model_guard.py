"""The ecosystem guard: a test never runs a real model.

Search: real model guard for tests, fake encoder fixture, block onnxruntime in tests,
Documentation: tests_isolation
no real model in a test session, clacoto_real_encoder opt-in marker.

ONE env switch — `CLACOTO_TESTS_NO_REAL_MODEL=1` — set by the shared isolation plugin
(`clacoto_tools.tests_.tests_isolation`) at session start and inherited by every subprocess. While it is on:

* the layer's encoder factory (the core's `tool_.tool_semantic_encoder._semantic_encoder`, shared by the
  recipe search) refuses to load bge-m3 — it raises before importing onnxruntime, so no test process
  pays the ~1 GB model load;
* a catch-all at the LIBRARY BOUNDARY refuses any real model session — `onnxruntime.InferenceSession`,
  `sentence_transformers.SentenceTransformer`, `transformers` `from_pretrained` — so a model added
  next year is covered without new code, not just bge-m3.

The refusal is LOUD, never a silent skip: a clear error names the `fake_encoder` fixture and the one
opt-in marker `clacoto_real_encoder` (an explicit quality bench). The optional semantic top-up and
the recipe block treat the refusal as their usual gentle "no embeddings" skip — the lexical search
is untouched — but a direct attempt to construct a real model fails the test.

The catch-all is CHEAP: it patches a library only once that library is imported (a lazy import hook
on `sys.meta_path`), and never imports a heavy lib just to patch it. A library already imported at
install time is patched at once. With the switch off (production, or a marked bench) every wrapper
calls straight through to the real constructor — zero behavior change.

This module is stdlib-only at import: the guard is consulted on the encoder path, so importing it
must cost about a millisecond, not a model stack.

Placement (rule 8): the guard is part of the shared test isolation, a **universal tool** — it lives
here in `tests_`, not in the core, so the isolation plugin imports it without reaching into the core.
The functions keep the `clacoto_` layer namespace (the lint's own-prefix exception): they are the
ecosystem guard whatever module hosts them, and the core encoder factory imports them by these names.
The former core address the core's `clacoto_model_guard` folds here through the rename table.
"""
import importlib.abc
import os
import sys

# The one switch the isolation plugin sets at session start; subprocesses inherit it.
CLACOTO_TESTS_NO_REAL_MODEL_ENV = 'CLACOTO_TESTS_NO_REAL_MODEL'
# The one opt-in marker that lifts the switch for an explicit real-model quality bench.
CLACOTO_REAL_ENCODER_MARKER = 'clacoto_real_encoder'

CLACOTO_MODEL_GUARD_HINT = ('a real model in a test — use the fake_encoder fixture or mark '
                            'clacoto_real_encoder')

# Library entry points that construct a real model. Constructors are replaced by a guarded callable;
# `from_pretrained` classmethods are wrapped in place. A new model library is added here once.
_MODEL_CONSTRUCTORS = {
    'onnxruntime': ('InferenceSession',),
    'sentence_transformers': ('SentenceTransformer',),
}
_MODEL_FROM_PRETRAINED = {
    'transformers': ('AutoModel', 'AutoModelForCausalLM', 'AutoModelForSequenceClassification',
                     'AutoModelForTokenClassification', 'AutoTokenizer', 'PreTrainedModel'),
}
_MODEL_LIBS = frozenset(_MODEL_CONSTRUCTORS) | frozenset(_MODEL_FROM_PRETRAINED)


class ClacotoRealModelForbiddenError(AssertionError):
    """A real model load was attempted in a test session without the opt-in marker.

    An AssertionError so a test fails on it directly; the optional semantic top-up and the recipe
    block catch it as their usual gentle "no embeddings" skip, the lexical search untouched.
    """


def clacoto_model_guard_active() -> bool:
    """The switch is on: a test session forbids real models (the marker lifts it per test).

    Search: is the no real model switch on, test model guard active.
    """
    return os.environ.get(CLACOTO_TESTS_NO_REAL_MODEL_ENV, '').strip() == '1'


def clacoto_model_guard_forbid(what: str) -> None:
    """Raise the loud refusal naming the fixture and the marker — never a silent skip.

    Search: raise the real model refusal, forbid a real model in a test.
    """
    raise ClacotoRealModelForbiddenError(f'{what}: {CLACOTO_MODEL_GUARD_HINT}')


def clacoto_model_guard_fake_encoder(texts):
    """A deterministic fake encoder for tests that rank by meaning: `(texts) -> unit vectors`.

    A normalized bag-of-words hashing vector per text (64 dims, hashlib only — no model, no numpy
    at import): texts that share words land close, distinct texts apart, so cosine ranking is
    stable and reproducible run to run. Carries `model_tag` like the real encoder, so the vector
    cache keys on it. Pass it as `encoder=` to the semantic index / hits, or take the `fake_encoder`
    fixture the isolation plugin provides.

    Search: deterministic fake encoder, fake embedding vectors for tests, encoder without a model.
    """
    import hashlib

    vectors = []
    for text in texts:
        vec = [0.0] * 64
        for word in (text or '').lower().split():
            digest = int(hashlib.md5(word.encode('utf-8')).hexdigest(), 16)
            vec[digest % 64] += 1.0
        norm = sum(value * value for value in vec) ** 0.5 or 1.0
        vectors.append([value / norm for value in vec])
    return vectors


clacoto_model_guard_fake_encoder.model_tag = 'fake-encoder'


def clacoto_model_guard_patch_module(module) -> list:
    """Guard the model entry points of an already-imported library module; return what was patched.

    Idempotent: a wrapped entry point is marked and never wrapped twice. With the switch off the
    wrappers call straight through, so patching is safe even outside a test session.

    Search: guard a model library entry point, patch onnxruntime InferenceSession in tests.
    """
    name = (getattr(module, '__name__', '') or '').split('.')[0]
    patched = []
    for attr in _MODEL_CONSTRUCTORS.get(name, ()):
        orig = getattr(module, attr, None)
        if orig is None or getattr(orig, '_clacoto_model_guarded', False):
            continue
        setattr(module, attr, _clacoto_guarded_constructor(orig, f'{name}.{attr}'))
        patched.append(f'{name}.{attr}')
    for attr in _MODEL_FROM_PRETRAINED.get(name, ()):
        cls = getattr(module, attr, None)
        method = getattr(cls, 'from_pretrained', None)
        if cls is None or method is None or getattr(method, '_clacoto_model_guarded', False):
            continue
        setattr(cls, 'from_pretrained',
                staticmethod(_clacoto_guarded_constructor(method, f'{name}.{attr}.from_pretrained')))
        patched.append(f'{name}.{attr}.from_pretrained')
    return patched


def clacoto_model_guard_install() -> None:
    """Install the catch-all: patch already-imported model libs and hook future imports.

    Called by the isolation plugin at session start. Cheap and idempotent — the import hook only
    acts on the model-library names, every other import passes straight through.

    Search: install the model guard import hook, library catch-all at session start.
    """
    for name in _MODEL_LIBS:
        module = sys.modules.get(name)
        if module is not None:
            clacoto_model_guard_patch_module(module)
    if not any(isinstance(finder, _ClacotoModelGuardFinder) for finder in sys.meta_path):
        sys.meta_path.insert(0, _ClacotoModelGuardFinder())


def clacoto_model_guard_uninstall() -> None:
    """Remove the import hook (the patched entry points still call through with the switch off).

    Search: remove the model guard import hook, restore the import machinery.
    """
    sys.meta_path[:] = [finder for finder in sys.meta_path
                        if not isinstance(finder, _ClacotoModelGuardFinder)]


def clacoto_model_guard_hf_env(home) -> dict:
    """The huggingface cache env mapping into the temporary home, so no real weights are read.

    `HOME` already redirects `Path.home()`; a library that looks weights up by `HF_HOME` /
    `TRANSFORMERS_CACHE` instead follows these. The caller (the isolation plugin's temporary-home
    fixture) applies the mapping per test through `monkeypatch`, so it is restored afterwards.

    Search: huggingface cache env into the temp home, HF_HOME TRANSFORMERS_CACHE redirect.
    """
    base = os.path.join(str(home), '.cache', 'huggingface')
    return {'HF_HOME': base, 'HF_HUB_CACHE': os.path.join(base, 'hub'), 'TRANSFORMERS_CACHE': base}


def _clacoto_guarded_constructor(orig, label):
    """Wrap a model constructor / `from_pretrained`: raise the loud refusal while the switch is on."""
    def wrapper(*args, **kwargs):
        if clacoto_model_guard_active():
            clacoto_model_guard_forbid(label)
        return orig(*args, **kwargs)

    wrapper._clacoto_model_guarded = True
    wrapper._clacoto_orig = orig
    wrapper.__name__ = getattr(orig, '__name__', label.rsplit('.', 1)[-1])
    return wrapper


class _ClacotoGuardLoader(importlib.abc.Loader):
    """Delegates to the real loader, then guards the model entry points once the module executes."""

    def __init__(self, real, fullname):
        self._real = real
        self._fullname = fullname

    def create_module(self, spec):
        create = getattr(self._real, 'create_module', None)
        return create(spec) if create is not None else None

    def exec_module(self, module):
        self._real.exec_module(module)
        clacoto_model_guard_patch_module(module)


class _ClacotoModelGuardFinder(importlib.abc.MetaPathFinder):
    """A lazy import hook: when a model library is imported, wrap its loader to guard the entry points.

    Only the model-library names are touched; every other import returns None at once (cheap). The
    real spec is found through the other finders, so the normal import machinery is unchanged.
    """

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in _MODEL_LIBS or not clacoto_model_guard_active():
            return None
        for finder in sys.meta_path:
            if finder is self:
                continue
            find = getattr(finder, 'find_spec', None)
            if find is None:
                continue
            spec = find(fullname, path, target)
            if spec is not None and spec.loader is not None:
                spec.loader = _ClacotoGuardLoader(spec.loader, fullname)
                return spec
        return None
