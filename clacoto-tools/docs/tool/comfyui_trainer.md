# Training on the ComfyUI farm — monolith base, trainer patches, idempotent start

> The farm makes, the project stores. A person's frames are run by `comfyui_gen` (the workflow in
> API form sits with the person, `__PROMPT__`/`__ANCHOR__`/`__SEED__` markers, the score/pass verdict
> in the manifest), the base for the trainer is assembled by `comfyui_trainer_base`
> (a single safetensors → a diffusers catalog), whether the trainer is alive on the farm is answered by
> `comfyui_trainer_toolkit_check`, the training itself is run by `comfyui_trainer_lora`.
> The farm for everyone — a call parameter (`farm_ssh`/`farm_container`), the modules
> know neither hosts nor persons.

Search: lora training on the comfyui farm, diffusers base from a safetensors monolith, trainer patch check, start trainer and read its journal

## 1. Purpose

Assemble a trainer base, patch a monolith and start training on the ComfyUI farm idempotently.

## 2. Commands

```bash
python3 -m clacoto_tools.comfyui_.trainer.comfyui_trainer_toolkit --toolkit <directory> --base <base> --farm-ssh <host> --farm-container <container>
python3 -m clacoto_tools.comfyui_.trainer.comfyui_trainer_base <monolith> <directory> --farm-ssh <host> --farm-container <container>
```

## 3. How it works

### 3.1 The trainer's base: monolith → diffusers folder

ai-toolkit reads the base as a folder (`transformer/ text_encoder/ vae/ tokenizer*/`),
while ComfyUI's checkpoints are single files with comfy key names (merged
`qkv`, `block_N` indices with an offset). The converter maps key bodies by exact
match with `named_parameters()` of an empty model, and the name markup (qkv splits with
explicit sizes, `block_N→resnets.N-1`, reshape for conv1×1) it knows from maps in
the script's text; if it diverges — `SystemExit` with the key name, not silence.
Configs and tokenizers download from an ungated mirror (a gated repository requires
a token, and configs are needed before any token).

### 3.2 Encoders: the model config — always explicit

transformers 5.5 **swallows `subfolder`** in `from_pretrained` and builds
the model from the default config: CLIP 512 when the checkpoint has 768. The feature — training
runs an hour and yields a generic face without a single error in the log. The cure is a
`config=CLIPConfig(**json)` patch in `stable_diffusion_model.py`; it comes off silently on
image rebuild — which is why `comfyui_trainer_toolkit_check` before
training is mandatory.

### 3.3 The trainer is a guest in the container

ai-toolkit lies in the container not under git: the edits (the §3.2 patch, the
`model.safetensors` symlinks) — also not under git. The start is idempotent: a live trainer is not
started a second time (two copies of ~35 GiB on the GB10's unified memory — OOM for the whole
farm), and the trainer writes weights straight into `{name}/` — there is no separate `weights/`.

### 3.4 The run and the journals

The workflow carries a top-level `_mem` key — the appetite in GiB; `comfyui_gen` will not send
/prompt if less than `_mem` + 0.3 GiB is free, while `comfyui_trainer_lora` does not read `_mem`
and refuses to start when the farm's `MemAvailable` is below 4 GiB. The shots arrive without EXIF and with
hash names (sha256[:32]); seed+1000 on a failed minute is decided by the caller.
Farm logs come with `\r` (tqdm) and mixed with binary junk: read with
`errors='replace'`, progress — after `tr '\r' '\n'`.

### 3.5 Checklist before training

- [ ] `comfyui_trainer_toolkit_check` → "trainer intact" (patch 2/2, symlinks 2/2)
- [ ] the base assembled by `comfyui_trainer_base`, the catalog matches training's `--base`
- [ ] the farm's `MemAvailable` ≥ 4 GiB for the lora trainer, and free memory ≥ `_mem` + 0.3 GiB
      for a frame workflow (unified memory — someone else's process fits into your estimate)
- [ ] a trainer is already alive on the farm — do not raise a second one

### 3.6 Checking

```bash
python3 -m clacoto_tools.comfyui_.trainer.comfyui_trainer_toolkit --toolkit <directory> --base <base> \
       --farm-ssh <host> --farm-container <container>        # verdict "trainer intact"
python3 -m clacoto_tools.comfyui_.trainer.comfyui_trainer_base <monolith> <directory> --farm-ssh <host> --farm-container <container>
python3 -m clacoto_tools.comfyui_.trainer.comfyui_trainer_lora --name <name> --dataset <dir> --base <base> \
       --vae <vae> --out <dir> --farm-ssh <host>           # training
python3 -m clacoto_tools.comfyui_.comfyui_gen run --workflow <workflow.json> --out <dir>  # a person's frame
```

## 4. Known problems

1. **`subfolder` silently does not work** (§3.2) — the model from the default config,
   training yields a not-a-face, silence in the log; check before, not after a night.
2. **the trainer has no `weights/`** — the glob `'**/weights/*.safetensors'` silently finds
   nothing; the file lies in `{name}/` directly.
3. **The `model.safetensors` symlinks** in text_encoder/{,2} are required by the loader
   itself (the file lies as diffusers expects) — without them the base does not load.
4. **A mirror without a token**: configs/tokenizers are taken from an ungated copy
   of the same checkpoint, otherwise 401 on the very first download.
5. **Progress with `\r`** — `grep step` over the raw log sees one line;
   `tr '\r' '\n'` first.
6. **the e4m3 → bf16 cast is exact** — the converter does not spoil the weights; looking for
   "quality loss" in the conversion is pointless, the matter is the encoders (§3.2) or the dataset.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2cda06bc
comfyui_trainer_base 946f3e47
comfyui_trainer_lora 20875068
comfyui_trainer_toolkit 5fd5c2f1
-->
