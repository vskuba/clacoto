# Testing Model — tests never run a real model

> A test never loads a real model — not bge-m3, not any model added next year. A test that
> ranks by meaning takes the `fake_encoder` fixture; the one exception is an explicit
> quality bench, marked `clacoto_real_encoder`. The shared isolation plugin carries the
> rule.

Search: tests never load a real model, fake encoder fixture, CLACOTO_TESTS_NO_REAL_MODEL, clacoto_real_encoder marker

## 1. Tests never run a real model

> **A test never loads a real model — not bge-m3, not any model added next year.** A test
> that ranks by meaning takes the **`fake_encoder`** fixture; the one exception is an
> explicit quality bench, marked **`clacoto_real_encoder`**. This is one rule for every repo
> of the ecosystem (the base layer and every extension), carried by the same shared
> isolation plugin ([testing isolation](testing_isolation.md) §3).

A real encoder is heavy: bge-m3 int8 ONNX is a ~1 GB load and ~18 s, and under the suite's
memory cap that load OOM-kills a worker. A test that warmed it for an incidental recipe or
a weak query was a latent crash, not a check of meaning. So the model is forbidden in tests
by construction:

1. **One env switch, set at session start.** The isolation plugin sets
   `CLACOTO_TESTS_NO_REAL_MODEL=1` in the environment (registered in
   `config_/config_env.py`). Every subprocess a test launches inherits it, so a live CLI
   smoke is covered too — no per-test `TOOL_RECIPE=0` / `TOOL_FIND_SEMANTIC=0` workaround is
   needed to keep the encoder cold.
2. **The encoder factory honors the switch.** `tool_.tool_find_semantic._semantic_encoder`
   (shared by the recipe search) refuses to load bge-m3 while the switch is on — it raises
   *before* importing onnxruntime, so no test process pays the load. The optional semantic
   top-up and the recipe block treat the refusal as their usual gentle "no embeddings"
   skip; the lexical search is untouched.
3. **A catch-all at the library boundary, not per-model.** `tests_/tests_model_guard.py`
   guards `onnxruntime.InferenceSession`, `sentence_transformers.SentenceTransformer` and
   `transformers` `from_pretrained`. A model added next year is covered without new code.
   The catch-all is cheap: it patches a library only once that library is imported (a lazy
   import hook), never importing a heavy lib just to patch it.
4. **Fail loudly, never silently.** With the switch on and no opt-in marker, an attempt to
   construct a real model raises `ClacotoRealModelForbiddenError` naming the fix: *"a real
   model in a test — use the fake_encoder fixture or mark clacoto_real_encoder"*. The test
   fails; nothing degrades silently.
5. **No real weights read.** The temporary home ([testing isolation](testing_isolation.md)
   §3) already redirects `Path.home()`; the plugin also points `HF_HOME`, `HF_HUB_CACHE` and
   `TRANSFORMERS_CACHE` into the temp home, so a library that looks weights up by its own
   env finds the empty temp cache, not the real `~/.cache`.
6. **A static line in the precheck.** `code_lint` rule `test_model_import` (T6): a
   `*_test.py` (or `conftest.py`) that imports `onnxruntime` / `transformers` /
   `sentence_transformers` at the module top is a **stop** unless the file carries the
   `clacoto_real_encoder` marker. A lazy import inside a guard test that verifies the
   refusal is not a module-top model import.

The fake encoder is deterministic: a normalized bag-of-words hashing vector per text (no
model, no numpy at import), stable run to run, with a `model_tag` the vector cache keys on.
Pass it as `encoder=` to the semantic index / hits / recipe search, or take the
`fake_encoder` fixture:

```python
def test_ranks_by_meaning(fake_encoder):
    hits = tool_find_semantic_hits('screen shot', roots=[proj], encoder=fake_encoder)
    assert hits[0]['name'] == 'cap_screen'
```

The one opt-in marker lifts the switch for a single marked bench test (monkeypatch restores
it afterwards), so the real encoder may load there — heavy, and only for an explicit
quality bench:

```python
@pytest.mark.clacoto_real_encoder
def test_real_encoder_quality_bench(): ...
```

## 2. Why

A real model load is slow, can OOM a worker, and checks the model rather than the meaning; a fake encoder keeps the test deterministic.

## 3. Example

❌ Importing `bge_m3` in a test and ranking real texts.
✅ Use the `fake_encoder` fixture; only a file marked `clacoto_real_encoder` loads a real model.
