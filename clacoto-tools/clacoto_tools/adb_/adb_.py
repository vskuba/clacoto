"""
An Android device over adb: screen shots and their reading.

Search: android device over adb, screenshot the phone and read it, control a phone from python
Documentation: adb_device

The module is deliberately separate from `ai/vision/ai_vision`: adb is about the device, not
about models. The connection is one and it is also the reason the shot cannot be handed over «as
is»: `screencap` returns RGBA-PNG, which local vision servers
reject (the `ai_vision` header), so `adb_capture` normalizes the frame to JPEG
right away, on the exit from adb.

Everything through `adb` from PATH. The device — either by serial, or the only
connected one; with several adb does not guess but requires `serial` — a shot from
the wrong phone costs more than an error in silence.

Here too is the common bottom of the package — `adb_run` and `adb_run_bytes`: the neighbouring
modules (`adb_ui`, `adb_input`, `adb_app`, `adb_log`) differ by the command, not by
the way to call it, and each does not need its own `subprocess.run`.
"""
import argparse
import re
import subprocess

# Ceiling for one adb command. Seconds: `screencap` on a big screen goes
# noticeably longer than `devices`, but all of it is single seconds — a command that went over
# half a minute did not think, it hung.
ADB_TIMEOUT = 30.0

# The device passport — in one command. The marker between the answers is needed because
# `getprop` of a nonexistent property prints an empty line, and without
# a separator the answers slide: the model ends up being the Android version.
ADB_INFO_MARK = '<|>'
ADB_INFO_SHELL = ('getprop ro.product.model; echo -n "<|>";'
                  ' getprop ro.build.version.release; echo -n "<|>";'
                  ' getprop ro.build.version.sdk; echo -n "<|>";'
                  ' wm size; echo -n "<|>"; wm density')

# `ai_vision` is connected lazily, inside the functions, — not with the module header:
# a screen shot is needed in lean projects without an LLM stack either, and `ai_vision`
# through the provider registry pulls `pydantic_ai` (checked on a consumer project: without
# it even `adb_capture` fell, although no model was sniffed there anyway).


def adb_devices() -> list[str]:
    """
    Serials of the connected devices, without the offline lines.

    Search: list connected android devices, which phones are attached by adb, serials of online devices

    An empty list — adb is alive, but there are no phones (or USB-debug is not on).

    Raises:
        RuntimeError: `adb` is not installed or the server does not answer.
    """
    out = adb_run('devices')
    serials = []
    for line in out.splitlines()[1:]:  # the first line is the header «List of devices attached»
        serial, _, state = line.partition('\t')
        if state.strip() == 'device':
            serials.append(serial.strip())
    return serials


def adb_capture(serial: str = '', max_side: int = 0) -> bytes:
    """
    Take the current screen of the device — ready RGB-JPEG for vision models.

    Search: take a phone screen; phone screen screenshot; device screen screenshot.

    The bytes are already without alpha and, if wished, reduced: they can be sent to `ai_vision`
    or saved as they are.

    Args:
        serial: the device; empty — the only connected one.
        max_side: the ceiling of the long side, 0 — leave the resolution of the shot
            (however, normalization without `max_side` still removes the alpha,
            otherwise the frame from adb is unreadable by vision servers).

    Returns:
        JPEG bytes.

    Raises:
        RuntimeError: adb/the device let down or the output does not look like a PNG.
    """
    from clacoto_tools.ai_.vision.ai_vision import ai_vision_normalize
    png = _screencap_png(serial)
    return ai_vision_normalize(png, max_side=max_side)


def adb_capture_save(path: str, serial: str = '') -> str:
    """
    Take the screen of the device and save it to a file; return the file path.

    Search: save the device screen to a file, write the capture to a png path, store the screen image on disk

    Args:
        path: where to write (`.jpg` by meaning; the extension is not checked).
        serial: the device; empty — the only connected one.
    """
    with open(path, 'wb') as fh:
        fh.write(adb_capture(serial=serial))
    return path


def adb_screen_describe(prompt: str = '', serial: str = '', model_name: str = '') -> str:
    """
    See the screen of the device: describe with a vision model what is on it now.

    Search: describe what is on the phone screen, vision model reads the device screen, what does the phone show now

    The shortest path to the model's eyes: frame -> JPEG -> answer. Reading the interface
    with the model's eyes — not the same as getting the frame itself (`adb_capture`).

    Args:
        prompt: the question about the screen; empty — a detailed description with transcription.
        serial: the device; empty — the only connected one.
        model_name: the vision model with the service prefix; empty — the default
            from `AI_VISION_MODEL_NAME` / the local model.

    Returns:
        The text of the screen description.
    """
    from clacoto_tools.ai_.vision.ai_vision import ai_vision_describe_wait
    return ai_vision_describe_wait(adb_capture(serial=serial), prompt=prompt,
                                   model_name=model_name)


def adb_screen_size(serial: str = '') -> tuple[int, int]:
    """
    The screen size in pixels — `(width, height)`.

    Search: screen size in pixels of the device, width and height of the phone screen, resolution of the android screen

    Needed by everyone who counts coordinates as fractions of the screen: phones differ,
    and hardcoded numbers mean a gesture to the wrong place on the very first other device.

    Args:
        serial: the device; empty — the only connected one.

    Raises:
        RuntimeError: adb let down or the `wm size` answer was not parsed.
    """
    out = adb_run('shell', 'wm', 'size', serial=serial)
    # «Physical size: 1080x2400», and with scaling on below it also
    # «Override size: …» — we take the last named one, it is the one that acts.
    return _sizes(out)


def adb_device_info(serial: str = '') -> dict:
    """
    The device passport: model, Android version, resolution, density.

    Search: device model and android version, phone passport resolution density, what device is this

    Taken live before any dp/px computation and hardcoded nowhere: the numbers
    of the previous session or a foreign phone silently become a lie, and the resolution override
    the user turns on when he wants, even under running code
    (`clacoto-tools/docs/tool/adb_hardware.md`).

    Args:
        serial: the device; empty — the only connected one.

    Returns:
        `{'model', 'android', 'sdk', 'width', 'height', 'density'}`: the sizes and
        density — integers, the model and versions — strings; a nonexistent property
        is returned as an empty string (the modest `getprop` answers `?`).

    Raises:
        RuntimeError: adb let down or the `wm size`/`wm density` output was not parsed.

    ⚠ Everything is taken with **one** `adb shell` command, not five: every adb call
    is a separate process and a trip to the daemon (≈50 ms in vain, more on a
    busy device), and the passport is asked before every dp/px computation.
    The answers are separated by a marker so that an empty `getprop` does not slide onto the
    neighbouring line.
    """
    out = adb_run('shell', ADB_INFO_SHELL, serial=serial)
    parts = out.split(ADB_INFO_MARK)
    if len(parts) < 5:
        raise RuntimeError(f'adb shell (passport): the answer was not parsed: '
                           f'{out.strip()[:200]}')
    width, height = _sizes(parts[3])
    return {'model': _prop(parts[0]),
            'android': _prop(parts[1]),
            'sdk': _prop(parts[2]),
            'width': width,
            'height': height,
            'density': _density(parts[4])}


def adb_run(*args: str, serial: str = '', timeout: float = ADB_TIMEOUT) -> str:
    """
    Call adb and return the stdout as text — the common entrance for the whole package.

    Search: run an adb command and get text, call adb from python, common adb entrance

    Args:
        *args: the arguments after `adb` — `('shell', 'input', 'tap', '10', '20')`.
        serial: the device; empty — the only connected one.
        timeout: seconds for the command.

    Returns:
        the stdout unchanged.

    Raises:
        RuntimeError: `adb` is not installed, did not answer within `timeout` or returned
            a nonzero code.
    """
    proc = _adb_exec(args, serial, timeout, text=True)
    if proc.returncode != 0:
        # adb writes the reason to stderr or to stdout («error: device offline»),
        # so we take whichever is nonempty — otherwise we get an error without text.
        why = (proc.stderr or proc.stdout or '').strip()
        raise RuntimeError(f"adb {' '.join(args)}: {why[:200]}")
    return proc.stdout


def adb_run_bytes(*args: str, serial: str = '', timeout: float = ADB_TIMEOUT) -> bytes:
    """
    The same as `adb_run`, but the stdout is returned as bytes.

    Search: run adb and get raw bytes, binary stdout of an adb call, adb output as bytes

    For binary output (`exec-out screencap`, `exec-out tar`): in text
    mode the re-encoding spoils the bytes irreversibly.
    """
    proc = _adb_exec(args, serial, timeout, text=False)
    if proc.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: "
                           f"{proc.stderr.decode(errors='replace').strip()[:200]}")
    return proc.stdout


def _screencap_png(serial: str = '') -> bytes:
    """Bare PNG from `adb exec-out screencap -p`; exec-out — so the line breaks do not spoil the binary."""
    png = adb_run_bytes('exec-out', 'screencap', '-p', serial=serial)
    if not png.startswith(b'\x89PNG'):
        raise RuntimeError('adb screencap: the output does not look like a PNG (device asleep? screen shielded?)')
    return png


def _prop(chunk: str) -> str:
    """The property from a chunk of the common answer; the missing one adb gives as '?' — reduced to an empty string."""
    value = chunk.strip()
    return '' if value == '?' else value


def _sizes(chunk: str) -> tuple[int, int]:
    """The size from the chunk with `wm size`; the last named pair acts (Override is older than Physical)."""
    sizes = re.findall(r'size:\s*(\d+)x(\d+)', chunk)
    if not sizes:
        raise RuntimeError(f'adb wm size: the answer was not parsed: {chunk.strip()[:200]}')
    return int(sizes[-1][0]), int(sizes[-1][1])


def _density(chunk: str) -> int:
    """The density from the chunk with `wm density`; the same Physical/Override pair — the last one acts."""
    densities = re.findall(r'density:\s*(\d+)', chunk)
    if not densities:
        raise RuntimeError(f'adb wm density: the answer was not parsed: {chunk.strip()[:200]}')
    return int(densities[-1])


def _adb_exec(args: tuple, serial: str, timeout: float, text: bool):
    """The actual launch: assembling the command and turning environment refusals into a clear error."""
    try:
        return subprocess.run(_adb_cmd(serial) + list(args),
                              capture_output=True, timeout=timeout, text=text)
    except FileNotFoundError:
        raise RuntimeError('adb not found in PATH — install android-tools (the package with platform-tools)')
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"adb {' '.join(args)}: did not answer within {timeout:g} s — "
                           f"the device is busy or the command never finishes on its own (logcat without -d)")


def _adb_cmd(serial: str) -> list[str]:
    """The adb command with `-s` when the serial is named; there is nothing to check for uniqueness — adb sorts it out itself and fails loudly itself."""
    return ['adb'] + (['-s', serial] if serial else [])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Android device shots and their description.',
        epilog='the question goes last, the flags — before it: describe --model local/qwen-large what is on the screen')
    parser.add_argument('command', choices=['devices', 'info', 'size', 'capture', 'describe'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--out', default='/tmp/adb_screen.jpg', help='where to save the shot (capture)')
    parser.add_argument('--model', default='', help='the vision model, e.g. local/qwen-large')
    parser.add_argument('--json', action='store_true',
                        help='machine output (info): the passport numbers are read by scripts')
    parser.add_argument('prompt', nargs='*', help='the question about the screen (describe)')
    ns = parser.parse_args()

    try:
        if ns.command == 'devices':
            print('\n'.join(adb_devices()) or 'no devices')
        elif ns.command == 'info':
            info = adb_device_info(serial=ns.serial)
            if ns.json:
                import json
                print(json.dumps(info, ensure_ascii=False))
            else:
                print(f"model: {info['model'] or '?'}; Android {info['android'] or '?'} "
                      f"(SDK {info['sdk'] or '?'}); "
                      f"{info['width']}x{info['height']} @ {info['density']} dpi")
        elif ns.command == 'size':
            print('{}x{}'.format(*adb_screen_size(serial=ns.serial)))
        elif ns.command == 'capture':
            print(adb_capture_save(ns.out, serial=ns.serial))
        else:
            print(adb_screen_describe(' '.join(ns.prompt), serial=ns.serial, model_name=ns.model))
    except (RuntimeError, FileNotFoundError) as err:
        raise SystemExit(f"error: {err}")
