"""Whether the trainer on the farm is intact: patches and base in place — one command.

Search: ai-toolkit patch verdict, is the trainer patched and what dropped off, check the lora toolkit before training
Documentation: comfyui_trainer

ai-toolkit sits in the container not under git: the image rebuilds and quietly
loses the encoders patch (transformers 5.5 swallows subfolder in from_pretrained
and builds the model from the default config: CLIP 512 instead of the
checkpoint's 768, training then gives a generic face with no clear error) and
the model.safetensors symlinks the same loader demands. The check is two greps
over stable_diffusion_model.py plus a test of the base files; the caller is
whoever is about to run training.
"""
import subprocess

from clacoto_tools.comfyui_.trainer.comfyui_trainer_base import comfyui_trainer_wrap

COMFYUI_TRAINER_TOOLKIT_PATCH_MARKER = 'config=__import__'
COMFYUI_TRAINER_TOOLKIT_UNPATCHED = 'config_class'
# The ceiling for the checking ssh: a few greps — seconds, while a hung ssh to a
# sleeping farm holds the caller until the kernel TCP timeout.
COMFYUI_TRAINER_TOOLKIT_TIMEOUT = 120.0


def comfyui_trainer_toolkit_check(*, toolkit, base, farm_ssh, farm_container):
    """Return a verdict line on the trainer: the patch in place / what dropped off.

    Search: verdict on the ai-toolkit trainer, which patches are in place, toolkit health before training

    toolkit — the ai-toolkit catalog on the farm, base — the base catalog
    assembled by comfyui_trainer_base. The verdict "intact" means training can
    run; otherwise exactly what dropped off, to fix it before the first night
    build rather than after a morning generic face.
    """
    sh = subprocess.run(
        ['ssh', *str(farm_ssh).split(),
         comfyui_trainer_wrap(farm_container, 'bash -s', stdin=True)],
        input=(f"echo $(grep -ac '{COMFYUI_TRAINER_TOOLKIT_PATCH_MARKER}' "
               f"{toolkit}/toolkit/stable_diffusion_model.py) "
               f"$(grep -ac '{COMFYUI_TRAINER_TOOLKIT_UNPATCHED}' "
               f"{toolkit}/toolkit/stable_diffusion_model.py) "
               f"$(for d in text_encoder text_encoder_2; do test -e {base}/$d/model.safetensors "
               f"&& echo ok; done | wc -l)\n"),
        capture_output=True, text=True, check=True, errors='replace',
        timeout=COMFYUI_TRAINER_TOOLKIT_TIMEOUT).stdout.split()
    patched, unpatched, links = sh[0], sh[1], sh[2]
    bad = []
    if patched != '2':
        bad.append(f'the encoders patch ({COMFYUI_TRAINER_TOOLKIT_PATCH_MARKER}) in the file '
                   f'{patched}/2 — without it from_pretrained builds the model from the default config')
    if unpatched != '0':
        bad.append(f'unpatched places ({COMFYUI_TRAINER_TOOLKIT_UNPATCHED}) {unpatched} '
                   f'— from_pretrained without config= builds the model from the default config')
    if links != '2':
        bad.append(f'the base has {links}/2 model.safetensors symlinks — the loader demands them')
    return ('the trainer is intact: encoders patch 2/2, base symlinks 2/2'
            if not bad else 'dropped off: ' + '; '.join(bad))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='Check that the trainer on the farm is intact (encoders patch, base).')
    ap.add_argument('--toolkit', default='/opt/ComfyUI/tools/ai-toolkit')
    ap.add_argument('--base', default='/opt/ComfyUI/tools/flux1-diffusers')
    ap.add_argument('--farm-ssh', required=True)
    ap.add_argument('--farm-container', required=True)
    ns = ap.parse_args()
    try:
        print(comfyui_trainer_toolkit_check(toolkit=ns.toolkit, base=ns.base,
                                            farm_ssh=ns.farm_ssh,
                                            farm_container=ns.farm_container))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as err:
        raise SystemExit(f'error: {err}')
