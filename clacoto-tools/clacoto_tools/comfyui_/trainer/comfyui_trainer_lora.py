"""
Persona lora via training on the farm: trainer config from parameters → run on
the farm → lora pulled into the project.

Search: lora training run on the farm, is the trainer alive and what step is it on, lora training progress in steps and time
Documentation: comfyui_trainer

The driver knows nothing about girls: it gets a frames folder on the farm
(next to the frames — .txt sidecars with the persona's name), the path to the
base, paths to the vae and text encoders, and the training parameters. The
trainer on the farm is ai-toolkit (run.py): it reads the native comfy-e4m3
checkpoint of the base and keeps it as ONE quantized copy (quantize) — a second
copy does not exist in the GB10 unified memory. Frames are cached into latents
before the steps (cache_latents_to_disk), the encoders unload after the cache.

The farm produces, the project stores: the finished <name>.safetensors is pulled
into --out and erased on the farm, like frames in comfyui_gen.

Memory: a task that just barely fit drops the farm — before running a run, the
driver looks at the farm's MemAvailable and does not send when it does not fit.
"""
import argparse
import subprocess
import time
from pathlib import Path

import yaml
from clacoto_tools.comfyui_.trainer.comfyui_trainer_base import comfyui_trainer_wrap


COMFYUI_TRAINER_TIMEOUT = 36000.0  # 4000 steps on snapshots — hours, not minutes
COMFYUI_TRAINER_MEM_MARGIN = 4.0   # GiB of margin: for the live remainder of neighbor processes
# The ceiling for a short trip to the farm (place the config, ask memory, pull
# the lora). The training itself is not limited by it — it has its own
# COMFYUI_TRAINER_TIMEOUT; here it is about ssh, which without a ceiling hangs
# until the kernel TCP timeout.
COMFYUI_TRAINER_SSH_TIMEOUT = 600.0


def comfyui_trainer_lora(name, dataset, *, base, vae, rank, alpha,
                         lr, steps, seed, out, farm_ssh, farm_container,
                         toolkit='/opt/ComfyUI/tools/ai-toolkit',
                         python='/opt/ComfyUI/tools/aitk/bin/python',
                         output_dir='/opt/ComfyUI/output/train', timeout=None,
                         buckets=(512, 768, 1024), quantize=True, checkpointing=True,
                         on_step=None):
    """One run of training a lora; returns the path in the project.

    Search: one run of training a lora, start lora training on the farm, finished lora path in the project

    name — the lora's name (folder/file at the trainer and file in --out),
    dataset — the frames folder with sidecars ON THE FARM, base — the path to
    the base checkpoint on the farm. rank/alpha/lr/steps/seed — explicit
    numbers from the caller. The run blocks for long: while run.py writes steps,
    we wait here (the default timeout — hours).

    buckets — the frame sides the model trains on. ⚠ A 1024 bucket — four times
    more tokens than 512: on GB10 a step with it took 13–24 s against ~11 for
    512/768, and 4000 steps stretched into a day and a night. For a face
    512/768 is enough.

    quantize — the base in 8 bits (optimum-quanto): less memory, but every step
    unpacks the weights. checkpointing — recomputing activations on the backward
    pass instead of storing: less memory at the price of ~a third of extra
    compute. Both are trading speed for memory; on a GB10 with 120 GB of
    unified memory one can do without them.

    on_step — `on_step(dict)` every poll round when the trainer's log has a
    progress line: `{'step', 'total', 'passed', 'left'}` (seconds — as the
    trainer itself writes them). ⚠ The trainer's countdown, not the caller's:
    the caller could have restarted and attached to a training already running
    — and would have counted from zero.
    """
    if not buckets:
        raise ValueError('buckets is empty: nothing to train on')
    cfg = {
        'job': 'extension',
        'config': {
            'name': name,
            'process': [{
                'type': 'sd_trainer',
                'training_folder': output_dir,
                'device': 'cuda:0',
                'network': {'type': 'lora', 'linear': rank, 'linear_alpha': alpha},
                'save': {'dtype': 'float16', 'save_every': steps,
                         'max_step_saves_to_keep': 1},
                'datasets': [{'folder_path': dataset, 'caption_ext': 'txt',
                             'caption_dropout_rate': 0.05, 'shuffle_tokens': False,
                             'cache_latents_to_disk': True,
                             'resolution': [int(b) for b in buckets]}],
                'train': {
                    'batch_size': 1, 'steps': steps,
                    'gradient_accumulation_steps': 1, 'train_unet': True,
                    'train_text_encoder': False, 'gradient_checkpointing': bool(checkpointing),
                    'noise_scheduler': 'flowmatch', 'optimizer': 'adamw8bit',
                    'lr': lr, 'dtype': 'bf16', 'seed': seed,
                    'disable_sampling': True,
                    'ema_config': {'use_ema': True, 'ema_decay': 0.99},
                },
                'model': {'name_or_path': base, 'is_flux': True,
                          'quantize': bool(quantize), 'vae_path': vae},
            }],
        },
        'meta': {'name': name, 'version': '1.0'},
    }
    yml = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False)
    remote_cfg = f'{toolkit}/config/{name}.yaml'
    subprocess.run([*_ssh(farm_ssh),
                    comfyui_trainer_wrap(farm_container,
                                         f'bash -c "cat > {remote_cfg}"',
                                         stdin=True)],
                   input=yml.encode(), check=True, capture_output=True,
                   timeout=COMFYUI_TRAINER_SSH_TIMEOUT)
    # GB10 unified memory: does not fit with margin — refuse, not sending
    free = float(_sh(farm_ssh, farm_container,
                     'grep MemAvailable /proc/meminfo | tr -cd 0-9\\n').strip()) / 2**20
    need = COMFYUI_TRAINER_MEM_MARGIN
    if free < need:
        raise RuntimeError(f'the farm has {free:.0f} GiB free, the run needs '
                           f'≥{need:.0f} — not sending')
    if comfyui_trainer_lora_alive(name, farm_ssh, farm_container):
        print(f'trainer {name} is already alive on the farm — not starting a second')
    else:
        # ⚠⚠ The start is DETACHED from ssh: `setsid -f`, input from /dev/null.
        # With `nohup … &` the subshell stayed the trainer's parent with output
        # into the ssh channel: the start hung until COMFYUI_TRAINER_SSH_TIMEOUT
        # or broke with code 255 although the trainer DID manage to start — and
        # a live training got marked as a failure (nova: step 13 of 4000, then
        # step 92 of 1500).
        try:
            _sh(farm_ssh, farm_container,
                f'cd {toolkit} && setsid -f nohup {python} run.py config/{name}.yaml '
                f'< /dev/null > /tmp/{name}.log 2>&1; echo started')
        except subprocess.SubprocessError:
            # a broken start is not a failure yet: check whether the trainer is alive.
            time.sleep(20)
            if not comfyui_trainer_lora_alive(name, farm_ssh, farm_container):
                raise
    deadline = time.monotonic() + (timeout or COMFYUI_TRAINER_TIMEOUT)
    while True:  # the trainer's log is our /history: alive, writes steps, reached the end
        # ⚠ An ssh failure on one poll round is not a training failure: the
        # trainer lives on the farm on its own. We skip the round and ask again.
        # ⚠ The poll ITSELF is guarded, not a trial request before it: the
        # trial passed, the next ssh broke, and a live training (nova, step 654)
        # went into a failure again.
        try:
            found = _sh(farm_ssh, farm_container,
                        f'ls {output_dir}/{name}/*.safetensors 2>/dev/null; '
                        f"pgrep -f '[r]un.py config/{name}.yaml' >/dev/null "
                        f'&& echo alive || echo dead; '
                        f"tail -c 2000 /tmp/{name}.log 2>/dev/null | tr '\\r' '\\n' "
                        f"| grep -oE '[0-9]+/{steps} [[][^]]*[]]' | tail -1")
        except subprocess.SubprocessError:
            if time.monotonic() > deadline:
                raise
            time.sleep(30)
            continue
        got = comfyui_trainer_lora_progress(found)
        if on_step and got:
            try:
                on_step(got)
            except Exception:  # noqa: BLE001 — showing progress must not drop training
                pass
        lines = found.split()
        if any(l.endswith('.safetensors') for l in lines):
            remote = [l for l in lines if l.endswith('.safetensors')][-1]
            break
        if 'dead' in lines:  # the trainer died before saving
            raise RuntimeError(_sh(farm_ssh, farm_container,
                                   f'tail -c 2000 /tmp/{name}.log'))
        if time.monotonic() > deadline:
            raise TimeoutError('the trainer is alive but did not reach the weights within '
                               f'{timeout or COMFYUI_TRAINER_TIMEOUT} s')
        time.sleep(30)
    return _pull(farm_ssh, farm_container, remote, out, name)


def comfyui_trainer_lora_alive(name: str, farm_ssh: str, farm_container: str = '',
                               tries: int = 5, pause: float = 30.0) -> bool:
    """Whether the lora trainer `name` is alive on the farm; an ssh failure is a retry, not "no".

    Search: is the lora trainer alive on the farm, ssh trouble retried not a no, check the trainer process

    ⚠⚠ "Could not get through" ≠ "not alive". A "no" answer on an ssh failure
    led to the worst: the caller re-uploaded the dataset (`rm -rf`) from under a
    live training or declared it a failure. A slow farm breaks ssh with code 255
    regularly — hence `tries` attempts `pause` seconds apart, and only if none
    answered — the last attempt's exception: "I do not know" is decided by the
    caller.
    """
    err = None
    for i in range(max(1, tries)):
        try:
            return 'alive' in _sh(farm_ssh, farm_container,
                                f"pgrep -f '[r]un.py config/{name}.yaml' >/dev/null "
                                f"&& echo alive || echo dead")
        except subprocess.SubprocessError as e:
            err = e
            if i + 1 < tries:
                time.sleep(pause)
    raise err


def comfyui_trainer_lora_progress(text: str) -> dict | None:
    """The ai-toolkit progress line (tqdm) → `{'step', 'total', 'passed', 'left'}`.

    Search: lora training progress in steps and time left, parse the tqdm line of the trainer, how far is the training

    `1212/1500 [3:03:00<38:10,  7.95s/it, …]` → step 1212 of 1500, 10980 s
    passed, 2290 s left. No line or unparsable — None.
    """
    import re
    m = re.search(r'(\d+)/(\d+) \[([\d:]+)<([\d:?]+)', text or '')
    if not m:
        return None

    def sec(t):
        if '?' in t:
            return None
        n = 0
        for part in t.split(':'):
            n = n * 60 + int(part)
        return n
    return {'step': int(m.group(1)), 'total': int(m.group(2)),
            'passed': sec(m.group(3)), 'left': sec(m.group(4))}


def _ssh(host):
    """`ssh` with the address split into command arguments; the address may carry flags.

    ⚠ The `host` string is split by spaces, not substituted whole. Otherwise
    the caller has nowhere to pass `-i key` and `-o …`, and they are mandatory
    where there is no own `~/.ssh/config` or it is foreign by permissions:
    inside the container the process runs as root, and the passed-through config
    belongs to the person outside — ssh rejects such a file BEFORE it even looks
    at the flags.
    """
    return ['ssh', *str(host).split()]


def _sh(host, container, sh):
    return subprocess.run([*_ssh(host), comfyui_trainer_wrap(container, f'sh -c "{sh}"')],
                          capture_output=True, text=True, check=True,
                          errors='replace',
                          timeout=COMFYUI_TRAINER_SSH_TIMEOUT).stdout


def _pull(host, container, remote, out, name):
    """The farm's lora — into the project under the persona's name and erased on the farm.

    ⚠ `capture_output` and `stdout` DO NOT live together: `subprocess.run`
    throws `ValueError: stdout and stderr arguments may not be used with
    capture_output`. The pull fell ALWAYS that way, while `open(p, "wb")`
    managed to create an empty file — and it looked like a finished lora. One
    training (2 h 17 min of the farm) was lost just so: a stub was taken for the
    weights, and the run folder was erased right after.

    Hence only `stderr` here, and the output goes straight into the file. And
    the run folder is erased ONLY when the file is non-empty: while there are no
    weights, they must stay on the farm — it is the only place they can still be
    fetched from.
    """
    p = f'{out}/{name}.safetensors'
    with open(p, 'wb') as f:
        got = subprocess.run([*_ssh(host), comfyui_trainer_wrap(container, f'cat {remote}')],
                             check=True, stderr=subprocess.PIPE, stdout=f,
                             timeout=COMFYUI_TRAINER_SSH_TIMEOUT)
    if not Path(p).stat().st_size:
        raise RuntimeError(f'the lora came off empty: {remote} '
                           f'({got.stderr.decode(errors="replace").strip()})')
    _sh(host, container, f'rm -rf {remote.rsplit("/", 1)[0]}')  # the run folder
    return p


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Train a persona lora on the farm (ai-toolkit, one quantized base).')
    ap.add_argument('--name', required=True, help='the lora name (file in --out)')
    ap.add_argument('--dataset', required=True, help='the frames folder with sidecars on the farm')
    ap.add_argument('--base', required=True, help='the base checkpoint on the farm')
    ap.add_argument('--vae', required=True, help='ae.safetensors on the farm')
    ap.add_argument('--rank', type=int, default=16)
    ap.add_argument('--alpha', type=int, default=16)
    ap.add_argument('--lr', type=float, default=4e-4)
    ap.add_argument('--steps', type=int, default=4000)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--buckets', default='512,768,1024',
                    help='frame sides comma-separated; 1024 is four times dearer than 512')
    ap.add_argument('--no-quantize', action='store_true', help='the base in bf16, without quanto')
    ap.add_argument('--no-checkpointing', action='store_true',
                    help='without gradient checkpointing: faster, but more memory')
    ap.add_argument('--out', required=True, help='the loras catalog in the project')
    ap.add_argument('--farm-ssh', required=True)
    ap.add_argument('--farm-container', default='',
                    help='the trainer container; empty — the trainer sits on the host')
    ns = ap.parse_args()
    Path(ns.out).mkdir(parents=True, exist_ok=True)
    try:
        print(comfyui_trainer_lora(ns.name, ns.dataset, base=ns.base, vae=ns.vae,
                                  rank=ns.rank,
                                  alpha=ns.alpha, lr=ns.lr, steps=ns.steps,
                                  seed=ns.seed, out=ns.out, farm_ssh=ns.farm_ssh,
                                  buckets=[int(b) for b in ns.buckets.split(',')],
                                  quantize=not ns.no_quantize,
                                  checkpointing=not ns.no_checkpointing,
                                  farm_container=ns.farm_container))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as err:
        raise SystemExit(f'error: {err}')
