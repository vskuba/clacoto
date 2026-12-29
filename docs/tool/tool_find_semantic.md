# Tool Find Semantic — the "by meaning" top-up and the shared encoder

> Lexical search compares words; the semantic top-up completes the answer with up to three findings
> the lexical output did not show. It never reorders the lexical result, and it is optional: without
> the encoder the search stays lexical.

Search: semantic search top-up, by meaning, bge-m3 encoder, shared semantic encoder, semantic cache, semantic measurement

## 1. Purpose and commands — the top-up

The semantic top-up does not reorder the output; it completes it. Under the output of each chain
step and under the flat search a short block is printed: up to three embedding findings the lexical
output did not show, with address and a description line:

```text
  by meaning:
      🔧 adb_capture  [clacoto]  0.75  — Capture the current device screen — ready for vision models as RGB-JPEG.
```

The model is `bge-m3` int8 ONNX (1024 dimensions, CPU, onnxruntime + tokenizers): one vector per
first docstring line and per `Search:` phrase. In a project search the block splits by halves: local
findings first (up to three), then the shared layer (up to two) — the layer is many times bigger and
would take every place of a single shared list. The model is multilingual (XLM-RoBERTa, over 100
languages including Russian), so a Russian query is encoded directly; the semantic path needs no
ru→en dictionary. The top-up is optional: no dependencies or model, or a load failure, skips the
block after the encoder's bounded wait, with one stderr line per process saying the answer is
lexical-only and why: the libraries are not installed, or the service did not answer in time.

The model is the Hugging Face snapshot `gpahal/bge-m3-onnx-int8` (~560 MB), looked up at
`~/.cache/huggingface/hub/models--gpahal--bge-m3-onnx-int8`. The two libraries, about 160 MB,
stand in an environment of their own, one for the machine. Install both with one command —
the plain form only reports the state and downloads nothing, `--apply` does the download
(about 720 MB in total, once per machine, everything runs locally):

```bash
python -m clacoto.tool_.tool_semantic_install            # state only
python -m clacoto.tool_.tool_semantic_install --apply    # download what is missing
```

By hand, as an alternative:

```bash
hf download gpahal/bge-m3-onnx-int8
uv venv ~/.local/share/clacoto-encoder/venv
uv pip install --python ~/.local/share/clacoto-encoder/venv/bin/python onnxruntime tokenizers
```

Turn off: `TOOL_FIND_SEMANTIC=0`. The top-up can be called manually:
`python3 -m clacoto.tool_.tool_find_semantic "grab a picture from the phone"`.

## 2. The shared encoder

One encoder for the whole machine: `clacoto.tool_.tool_semantic_encoder` is a small service over an
owner-only unix socket in `~/.cache/clacoto-semantic/`, spawned lazily on the first need, idle-exit
after `TOOL_SEMANTIC_SERVICE_IDLE_MIN` minutes (default 15), one instance via a lock file. Every
consumer — `cct find` in any project, the recipe search — asks it through a small client instead of
loading its own copy; a project without onnxruntime/tokenizers still gets the semantic block.

The client falls back to the in-process model where the deps are importable, and returns `None`
when nothing is there, after at most `TOOL_SEMANTIC_SERVICE_WAIT` seconds (default 2) of waiting for
an absent service. The lexical search stands on its own either way.

| Knob | Meaning |
|------|---------|
| `TOOL_SEMANTIC_SERVICE=0` | service off; everyone encodes in-process |
| `TOOL_SEMANTIC_SERVICE_PY` | the interpreter it spawns from; empty — `~/.local/share/clacoto-encoder/venv`, then the base plugin's environment |
| `TOOL_SEMANTIC_SERVICE_SOCK` | socket path override (tests) |
| `TOOL_SEMANTIC_SERVICE_WAIT` | spawn wait bound, default 2 s |
| `TOOL_SEMANTIC_SERVICE_IDLE_MIN` | idle exit, default 15 min |

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_semantic_encoder --status
PYTHONPATH=. python3 -m clacoto.tool_.tool_semantic_encoder --serve
PYTHONPATH=. python3 -m clacoto.tool_.tool_semantic_encoder --stop
PYTHONPATH=. python3 -m clacoto.tool_.tool_semantic_encoder --sock /path/to/sock --idle-min 5
```

The service is lazy: the first search that needs it starts it. `--status` shows whether the socket
and the model are up. A stale socket is replaced on the next spawn; a lock keeps one instance per
machine.

## 3. Lazy call and cache

The model and index cost about 1.8 s on a warm process, and they warm up even when the lexis already
answered confidently. The top-up is called conditionally (`tool_find_semantic_needed`): only when
fewer than three findings are shown (the card is not full), or the verdict is not confident
(`tool_find_weak` — the same `search.found_min_percent` law, not a second threshold) — or when asked
explicitly with `--sem`. On a confident lexis the block is replaced by one line "by
meaning — `--sem`"; a warm `tool_find` fits in about 0.5 s instead of about 2.5 s. A row without a
normalized confidence is never confident, so a purely local answer calls the top-up too. The hint is
not printed when the meaning is off; when the encoder is unreachable, `--sem` is replaced by one line
naming the base plugin as the owner.

Vectors are cached on disk at `~/.cache/tool_find_semantic/vectors.npz` by text hash — only changed
docstrings are re-encoded; the file is stamped with the model tag, a vector of another model is
ignored. A vendored copy of `clacoto` inside a project is not indexed as a
separate root: it is the same library as the shared layer, and its vectors would drown the project's
own tools.

Why (measurement on a blind set of queries): the visibility of the needed tool among the shown
outputs grew from 62% to 72% on clacoto and from 76% to 94% on a project. The ranks of the lexical
output do not change — the block is appended from below, so the benchmarks stay green.

## 4. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_semantic_install
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_semantic "grab a picture from the phone"
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_semantic_measure --project clacoto --top 3
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_semantic_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_semantic_encoder_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_semantic_install_test.py -q
```

## 5. Known problems

The encoder is optional: without its dependencies or model, the search stays lexical. The top-up
never reorders the lexical findings, and a disk fault in the cache is silent.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1336a518
tool_find_semantic 4b1494e7
tool_find_semantic_measure 838c2847
tool_semantic_encoder 28525b59
tool_semantic_install 06870dc2
-->
