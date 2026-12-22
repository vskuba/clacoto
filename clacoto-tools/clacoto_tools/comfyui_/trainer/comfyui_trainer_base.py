"""The trainer's diffusers base from a monolith: one safetensors → a base folder on the farm.

Search: assembling the base for training, diffusers folder from the monolith, run the trainer inside the container or on host
Documentation: comfyui_trainer

ai-toolkit reads the base as a diffusers folder (transformer/ text_encoder/
text_encoder_2/ vae/ tokenizer/ tokenizer_2/ scheduler/), while ComfyUI's
checkpoints are single files with comfy key names (qkv fused, indices
ldm-shifted). The function fits the monolith into the diffusers layout right on
the farm: key bodies are mapped by exact match against an empty model's
named_parameters, the name markup (qkv splits with explicit sizes,
block_N→resnets.N-1, attn_1→attentions.0, reshape for conv1×1) lives in the
converter's text; if they diverge it must not stay silent — SystemExit shows
exactly where. The weights stay as they were (fp8) — the loader does the cast.

The converter script lives here as text and is erased on the farm after the run:
the farm is production, not a warehouse.
"""
import subprocess

COMFYUI_TRAINER_BASE_REPO = ('https://huggingface.co/camenduru/FLUX.1-dev-diffusers'
                             '/resolve/main')
COMFYUI_TRAINER_BASE_SCRIPT = '''import json
import re
import struct
import urllib.request
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import save_file

SRC = '__SRC__'
DST = Path('__DST__')
REPO = '__REPO__'

with open(SRC, 'rb') as f:
    n = struct.unpack('<Q', f.read(8))[0]
    HDR = {k: v for k, v in json.loads(f.read(n)).items() if k != '__metadata__'}
KEYS = list(HDR)
sh = lambda k: HDR[k]['shape']

dl = sorted({int(re.search(r'double_blocks\\.(\\d+)\\.', k).group(1)) for k in KEYS if 'double_blocks' in k})
sl = sorted({int(re.search(r'single_blocks\\.(\\d+)\\.', k).group(1)) for k in KEYS if 'single_blocks' in k})

from diffusers import FluxTransformer2DModel, AutoencoderKL, FluxPipeline
from transformers import CLIPTextModel, T5EncoderModel, CLIPVisionModel
from transformers import CLIPConfig, T5Config

tf = FluxTransformer2DModel(
    num_layers=len(dl), num_single_layers=len(sl),
    attention_head_dim=sh('model.diffusion_model.double_blocks.0.img_attn.qkv.weight')[1] // 24,
    num_attention_heads=24,
    in_channels=sh('model.diffusion_model.img_in.weight')[1],
    joint_attention_dim=sh('model.diffusion_model.txt_in.weight')[1],
    pooled_projection_dim=sh('model.diffusion_model.vector_in.in_layer.weight')[1],
    guidance_embeds=True)

R = {
    'img_mod.lin': (['norm1'], None), 'txt_mod.lin': (['norm1_context'], None),
    'img_attn.norm.query_norm': (['attn.norm_q'], None), 'img_attn.norm.key_norm': (['attn.norm_k'], None),
    'txt_attn.norm.query_norm': (['attn.norm_added_q'], None), 'txt_attn.norm.key_norm': (['attn.norm_added_k'], None),
    'img_attn.qkv': (['attn.to_q', 'attn.to_k', 'attn.to_v'], (3072, 3072, 3072)),
    'txt_attn.qkv': (['attn.add_q_proj', 'attn.add_k_proj', 'attn.add_v_proj'], (3072, 3072, 3072)),
    'img_attn.proj': (['attn.to_out.0'], None), 'txt_attn.proj': (['attn.to_add_out'], None),
    'img_mlp.0': (['ff.net.0.proj'], None), 'img_mlp.2': (['ff.net.2'], None),
    'txt_mlp.0': (['ff_context.net.0.proj'], None), 'txt_mlp.2': (['ff_context.net.2'], None),
    'norm.query_norm': (['attn.norm_q'], None), 'norm.key_norm': (['attn.norm_k'], None),
    'modulation.lin': (['norm.linear'], None),
    'linear1': (['attn.to_q', 'attn.to_k', 'attn.to_v', 'proj_mlp'], (3072, 3072, 3072, 12288)),
    'linear2': (['proj_out'], None)}
TOP = {
    'img_in': (['x_embedder'], False), 'txt_in': (['context_embedder'], False),
    'time_in.in_layer': (['time_text_embed.timestep_embedder.linear_1'], False),
    'time_in.out_layer': (['time_text_embed.timestep_embedder.linear_2'], False),
    'vector_in.in_layer': (['time_text_embed.text_embedder.linear_1'], False),
    'vector_in.out_layer': (['time_text_embed.text_embedder.linear_2'], False),
    'guidance_in.in_layer': (['time_text_embed.guidance_embedder.linear_1'], False),
    'guidance_in.out_layer': (['time_text_embed.guidance_embedder.linear_2'], False),
    'final_layer.adaLN_modulation.1': (['norm_out.linear'], False),
    'final_layer.linear': (['proj_out'], False)}

def get(path):
    return json.loads(urllib.request.urlopen(f'{REPO}/{path}', timeout=20).read())

def convert(pfx, rules, tgt, out, cfg, subs_=None):
    out.mkdir(parents=True, exist_ok=True)
    if (out / 'diffusion_pytorch_model.safetensors').exists():
        print(out.name, 'already ready'); return
    srcs = {k[len(pfx):]: k for k in KEYS if k.startswith(pfx)}
    got = {}
    with safe_open(SRC, framework='pt') as f:
        for body, src in srcs.items():
            m = re.match(r'(double|single)_blocks\\.(\\d+)\\.(.*)', body)
            core, tail = body.rsplit('.', 1)
            if m:
                pb = f"{'transformer' if m.group(1) == 'double' else 'single_transformer'}_blocks.{m.group(2)}."
                k = m.group(3).rsplit('.', 1)[0]
                if k not in R:
                    raise SystemExit(f'no rule found: {body}')
                dsts = [pb + d for d in R[k][0]]
                sizes = R[k][1]
            elif core in TOP:
                dsts = list(TOP[core][0])
                sizes = TOP[core][1]
            elif subs_ is not None:
                dsts, sizes = [subs_(body)], False
            elif body in rules:
                dsts, sizes = rules[body]
            else:
                dsts, sizes = [body], False
            t = f.get_tensor(src)
            parts = [p.clone() for p in torch.split(t, sizes, 0)] if sizes else [t] * len(dsts)
            for d, part in zip(dsts, parts):
                cand = [p for p in tgt if p == d or p.startswith(d + '.') or p.endswith('.' + d)]
                full = next((p for p in cand if p.rsplit('.', 1)[-1] == body.rsplit('.', 1)[-1]), cand[0] if cand else None)
                if full is None or full in got:
                    if full is None and rules is not R:
                        print('extra (not a model parameter):', body); continue
                    raise SystemExit(f'no parameter for {body} -> {dsts}')
                if tuple(tgt[full].shape) != tuple(part.shape):
                    if part.numel() == tgt[full].numel():
                        part = part.reshape(tgt[full].shape)
                    else:
                        raise SystemExit(f'shape {body}->{full}: {tuple(part.shape)} vs {tuple(tgt[full].shape)}')
                got[full] = part
    miss = set(tgt) - set(got)
    if miss:
        raise SystemExit(f'not covered {len(miss)}, e.g. {sorted(miss)[:3]}')
    (out / 'config.json').write_text(json.dumps(cfg, indent=2))
    save_file(got, out / 'diffusion_pytorch_model.safetensors')
    print(out.name, len(got), 'parameters')

def cd(c):
    return dict(c.to_dict() if hasattr(c, 'to_dict') else c)

def subs(body):
    m = re.match(r'^(encoder|decoder)\\.(up|down)\\.(\\d+)\\.(.*)$', body)
    if m:
        side, ud, i, rest = m.groups()
        i = 3 - int(i) if ud == 'up' else int(i)
        rest = rest.replace('block.', 'resnets.').replace('nin_shortcut', 'conv_shortcut')
        body = f'{side}.{ud}_blocks.{i}.' + rest
    for pat, rep in [(r'\\.mid\\.block_(\\d+)\\.', lambda m: f'.mid_block.resnets.{int(m.group(1)) - 1}.'),
                     (r'\\.mid\\.attn_\\d+\\.norm\\b', '.mid_block.attentions.0.group_norm'),
                     (r'\\.mid\\.attn_\\d+\\.([qkv])\\b', r'.mid_block.attentions.0.to_\\1'),
                     (r'\\.mid\\.attn_\\d+\\.proj_out', '.mid_block.attentions.0.to_out.0'),
                     (r'\\.norm_out\\.', '.conv_norm_out.'),
                     (r'\\.up_blocks\\.(\\d+)\\.upsample\\.', r'.up_blocks.\\1.upsamplers.0.'),
                     (r'\\.down_blocks\\.(\\d+)\\.downsample\\.', r'.down_blocks.\\1.downsamplers.0.')]:
        body = re.sub(pat, rep, body)
    return body.replace('nin_shortcut', 'conv_shortcut')

vcfg = get('vae/config.json')
vcfg.pop('_class_name', None); vcfg.pop('_diffusers_version', None)
ccfg = get('text_encoder/config.json')
tcfg = get('text_encoder_2/config.json')
vae = AutoencoderKL(**{k: v for k, v in vcfg.items() if not k.startswith('_')})
clip = CLIPTextModel(CLIPConfig(**{k: v for k, v in ccfg.items() if not k.startswith('_')}))
t5 = T5EncoderModel(T5Config(**{k: v for k, v in tcfg.items() if not k.startswith('_')}))

convert('model.diffusion_model.', R, dict(tf.named_parameters()), DST / 'transformer', cd(tf.config))
convert('text_encoders.clip_l.transformer.', {}, dict(clip.named_parameters()), DST / 'text_encoder',
        cd(clip.config))
convert('text_encoders.t5xxl.transformer.', {}, dict(t5.named_parameters()), DST / 'text_encoder_2',
        {k: v for k, v in cd(t5.config).items() if k != '_name_or_path'})
convert('vae.', {}, dict(vae.named_parameters()), DST / 'vae', {**vcfg, '_class_name': 'AutoencoderKL'}, subs)

(DST / 'scheduler').mkdir(parents=True, exist_ok=True)
(DST / 'scheduler/scheduler_config.json').write_text(json.dumps(get('scheduler/scheduler_config.json'), indent=2))

RAW = ['tokenizer/vocab.json', 'tokenizer/merges.txt', 'tokenizer/tokenizer_config.json',
       'tokenizer/special_tokens_map.json', 'tokenizer_2/tokenizer_config.json',
       'tokenizer_2/tokenizer.json', 'tokenizer_2/special_tokens_map.json', 'tokenizer_2/spiece.model']
for p in RAW:
    try:
        body = urllib.request.urlopen(f'{REPO}/{p}', timeout=20).read()
    except Exception as e:
        print('no', p, str(e)[:40]); continue
    (DST / p).parent.mkdir(parents=True, exist_ok=True)
    (DST / p).write_bytes(body)
    print(p, len(body))
# transformers demands model.safetensors — our file lies as diffusers keeps it
for d in ('text_encoder', 'text_encoder_2'):
    t = DST / d / 'diffusion_pytorch_model.safetensors'
    if t.exists() and not (DST / d / 'model.safetensors').exists():
        (DST / d / 'model.safetensors').symlink_to(t.name)
print('done:', DST)
'''


def comfyui_trainer_wrap(container: str, cmd: str, stdin: bool = False) -> str:
    """The command for the farm: inside the container or straight on the host.

    Search: command for the farm wrapped for container, run trainer inside or on the host, wrap a command for the training farm

    ⚠ An empty `container` means "the tool sits ON THE HOST". It happens:
    ai-toolkit is a separate `run.py` with its own venv, it needs no ComfyUI, and
    spinning a container just for it is pointless. Earlier an empty name gave
    `docker exec -i  bash -s` — docker complained about the empty argument, and
    the refusal looked like "the farm is unavailable".

    `stdin=True` — the command is fed a script through the stream (`bash -s`),
    and the container needs the `-i` flag, otherwise docker closes the input.
    """
    name = str(container or '').strip()
    if not name:
        return cmd
    return f'docker exec {"-i " if stdin else ""}{name} {cmd}'


def comfyui_trainer_base(src, dst, *, farm_ssh, farm_container,
                        python='/opt/ComfyUI/tools/aitk/bin/python',
                        repo=COMFYUI_TRAINER_BASE_REPO):
    """Assemble the base's diffusers folder from the monolith; return the assembled catalog.

    Search: assemble the base diffusers folder, unpack the monolith into diffusers, assembled base catalog for training

    src — a single safetensors on the farm (comfy key names), dst — the base
    catalog on the same farm (created; an already ready part is not rewritten),
    repo — the mirror of configs/tokenizers (a gated repository will not do —
    both the configs and the Tokenizer files here are downloaded without a
    token). The run blocks the call for minutes: this is a 17 GiB weight
    conversion, not a background task.
    """
    script = (COMFYUI_TRAINER_BASE_SCRIPT
              .replace('__SRC__', src).replace('__DST__', str(dst))
              .replace('__REPO__', repo))
    r = subprocess.run(
        ['ssh', *str(farm_ssh).split(),
         comfyui_trainer_wrap(farm_container,
                              'bash -c "cat > /tmp/comfyui_trainer_base.py"',
                              stdin=True)],
        input=script.encode(), check=True, capture_output=True)

    def _run(cmd):
        return subprocess.run(cmd, capture_output=True, text=True,
                              check=True, errors='replace').stdout

    # ⚠ The runs go through `comfyui_trainer_wrap`, like the upload: with an empty
    # container (the tool on the host) a direct `docker exec {farm_container}` gave
    # `docker exec  python …` — docker complained about the empty argument.
    out = _run(['ssh', *str(farm_ssh).split(), comfyui_trainer_wrap(
        farm_container, f'{python} /tmp/comfyui_trainer_base.py')])
    _run(['ssh', *str(farm_ssh).split(), comfyui_trainer_wrap(
        farm_container, f'rm -f /tmp/comfyui_trainer_base.py')])
    print(out)
    return str(dst)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='Assemble the base diffusers folder for the trainer from a single safetensors.')
    ap.add_argument('src', help='a single safetensors on the farm')
    ap.add_argument('dst', help='the base catalog on the farm')
    ap.add_argument('--python', default='/opt/ComfyUI/tools/aitk/bin/python')
    ap.add_argument('--repo', default=COMFYUI_TRAINER_BASE_REPO)
    ap.add_argument('--farm-ssh', required=True)
    ap.add_argument('--farm-container', required=True)
    ns = ap.parse_args()
    try:
        print(comfyui_trainer_base(ns.src, ns.dst, farm_ssh=ns.farm_ssh,
                                   farm_container=ns.farm_container,
                                   python=ns.python, repo=ns.repo))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as err:
        raise SystemExit(f'error: {err}')
