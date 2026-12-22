"""
Applications on the device: what is open, what is installed, start and stop.

Search: apps on the android device, start stop and install applications, what is open on the phone
Documentation: adb_control

The question «did the needed screen open at all?» is solved here with one command and without
a shot: `adb_app_current()` names the package and the activity. Vision and the screen map
(`adb_ui`) answer what is drawn on the screen — but will not tell a foreign application
over ours from our own.

The package name is the single reliable name of an application: the title on the screen
is translated, changes from version and repeats across different programs. An installed
application can also be pulled off the device whole (`adb_app_pull_apk`) — further on it is
dissected by `apk_.apk_`, without connecting the phone.
"""
import argparse
import os
import re
import shlex
import time

from clacoto_tools.adb_.adb_ import adb_run
from clacoto_tools.adb_.adb_file import adb_file_pull

# Waiting for the application on the foreground: a cold start of a heavy application is
# seconds, and polling more often than `dumpsys` goes is pointless.
ADB_APP_WAIT_TIMEOUT = 20.0
ADB_APP_WAIT_STEP = 0.5

# An install is not an instant command: the APK flows over usb/emulator for seconds,
# and the device does optimization on top; half a minute for it is just right.
ADB_APP_INSTALL_TIMEOUT = 120.0


def adb_app_current(serial: str = '') -> dict:
    """
    What is on the foreground now.

    Search: which app is in the foreground, what is open on the phone now, current foreground application

    Args:
        serial: the device; empty — the only connected one.

    Returns:
        `{'package': ..., 'activity': ...}`; an empty dict — there is no focus at all
        (the screen is off, a lock, a curtain over everything). This is not an error: the phone
        has the right to lie switched off.

    Raises:
        RuntimeError: adb let down.
    """
    out = adb_run('shell', 'dumpsys', 'window', serial=serial)
    for line in out.splitlines():
        if 'mCurrentFocus' not in line and 'mFocusedApp' not in line:
            continue
        found = _component_parse(line)
        if found:
            return found
    return {}


def adb_app_list(serial: str = '', query: str = '', system: bool = False) -> list[str]:
    """
    Names of the installed packages.

    Search: list installed packages on the device, which apps are installed, package names on the phone

    Args:
        serial: the device; empty — the only connected one.
        query: keep only the packages containing this substring.
        system: show the system ones too; by default only the ones
            the user installed — there are hundreds of system ones on a phone, and they are not searched in.

    Returns:
        The sorted list of package names.
    """
    args = ['shell', 'pm', 'list', 'packages'] + ([] if system else ['-3'])
    names = [line.partition(':')[2].strip() for line in adb_run(*args, serial=serial).splitlines()]
    return sorted(name for name in names if name and query.lower() in name.lower())


def adb_app_start(package: str, serial: str = '', activity: str = '') -> str:
    """
    Start the application (or its concrete screen) and return what was started.

    Search: launch an app on the phone, start an application or its screen, open an app by package

    An already open application is brought to the foreground, not started anew.

    Args:
        package: the package name.
        serial: the device; empty — the only connected one.
        activity: the activity inside the package — `.MainActivity` or a full name;
            empty — the screen the application assigned as the start one.

    Returns:
        The `package/activity` string for an explicit start, otherwise the package name.

    Raises:
        RuntimeError: the package is not on the device or the start was refused.
    """
    if activity:
        target = f'{package}/{activity}'
        out = adb_run('shell', 'am', 'start', '-n', target, serial=serial)
    else:
        target = package
        # monkey instead of `am start`: it finds the start activity itself, and its name
        # is the application's own and changes between versions.
        out = adb_run('shell', 'monkey', '-p', package,
                      '-c', 'android.intent.category.LAUNCHER', '1', serial=serial)
    _start_check(out, target)
    return target


def adb_app_stop(package: str, serial: str = '') -> None:
    """
    Stop the application whole (`force-stop`).

    Search: force stop an application, kill the app on the device, stop an app completely

    The data and the settings stay in place — only the unsaved in the current session
    is lost, like when closing from the recents list. The person's open applications
    are not put out by this: the screen they were looking at will disappear.

    Args:
        package: the package name.
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'am', 'force-stop', package, serial=serial)


def adb_app_clear(package: str, serial: str = '', confirm: bool = False) -> str:
    """
    Reset the application data (`pm clear`) — irrecoverably, to the state of a fresh installer.

    Search: reset app data to fresh install, clear application data irrecoverably, pm clear the app

    Needed rarely and in one place: the WebView HTTP cache survives `install -r`, and
    after reinstalling the APK the page keeps showing the old webp — the tone of the
    measurement is compared not with the bytes that lie in the new package. `pm clear`
    cleans the cache together with everything else; raising everything afterwards is one
    `adb_cdp_restart`. On a personal phone — never run it: together with the cache the
    accounts, settings and local data are erased, there is no rollback. Therefore a call
    without `confirm=True` refuses — a miss by eye should not reach here even through the CLI.

    Args:
        package: the package name.
        serial: the device; empty — the only connected one.
        confirm: confirmation that the data on the device is not a pity.

    Returns:
        The command output (`Success`).

    Raises:
        ValueError: without confirm=True — the function is not for casual calls.
        RuntimeError: the package is not found or the reset did not succeed (no Success in the output).
    """
    if not confirm:
        raise ValueError(
            f'pm clear {package} erases all the application data irrecoverably — '
            'repeat the call with confirm=True, and do not do it at all on a personal phone')
    out = adb_run('shell', 'pm', 'clear', package, serial=serial)
    if 'Success' not in out:
        raise RuntimeError(f'pm clear {package} did not answer Success: {out.strip()[:200]}')
    return out


def adb_app_wait(package: str, serial: str = '', timeout: float = ADB_APP_WAIT_TIMEOUT) -> dict:
    """
    Wait until the application turns up on the foreground.

    Search: wait until an app reaches the foreground, wait for the app to open, block until the app is up

    Put right after `adb_app_start`: the start command returns instantly, and the first
    screen is drawn for seconds — a tap in this gap goes into the void.

    Args:
        package: the package name.
        serial: the device; empty — the only connected one.
        timeout: seconds to wait.

    Returns:
        The same as `adb_app_current`.

    Raises:
        TimeoutError: the application did not come forward within `timeout`.
    """
    deadline = time.monotonic() + timeout
    current = {}
    while time.monotonic() < deadline:
        current = adb_app_current(serial=serial)
        if current.get('package') == package:
            return current
        time.sleep(ADB_APP_WAIT_STEP)
    seen = current.get('package') or 'there is no focus'
    raise TimeoutError(f'«{package}» did not come to the foreground within {timeout:g} s (now {seen})')


def adb_app_version(package: str, serial: str = '') -> dict:
    """
    The version of an installed application and the install dates.

    Search: version and install dates of an app, what version is installed, app version on the device

    Args:
        package: the package name.
        serial: the device; empty — the only connected one.

    Returns:
        `{'package', 'version', 'code', 'installed', 'updated'}`; unknown fields — empty strings.

    Raises:
        RuntimeError: the package is not found on the device.
    """
    out = adb_run('shell', 'dumpsys', 'package', package, serial=serial)
    fields = {'package': package}
    for name, pattern in (('version', r'versionName=(\S+)'), ('code', r'versionCode=(\d+)'),
                          ('installed', r'firstInstallTime=(.+)'), ('updated', r'lastUpdateTime=(.+)')):
        found = re.search(pattern, out)
        fields[name] = found.group(1).strip() if found else ''
    if not fields['version'] and not fields['code']:
        raise RuntimeError(f'package «{package}» was not found on the device')
    return fields


def adb_app_install(apk: str, serial: str = '', downgrade: bool = False,
                    timeout: float = ADB_APP_INSTALL_TIMEOUT) -> str:
    """
    Install the APK on the device.

    Search: install an apk on the device, push and install an app, sideload an apk

    `adb install` writes the failure to the ordinary output and returns a nonzero code;
    `adb_run` on nonzero throws its own error without parsing — here the output
    is decoded into a human hint (`_install_error`).

    Args:
        apk: the path to the APK on the machine.
        serial: the device; empty — the only connected one.
        downgrade: install over a newer version too (`-d`) — otherwise a rebuild with the same
            versionCode is refused as a downgrade.
        timeout: seconds for the install (transferring a big APK is slow).

    Returns:
        The adb output (`Success` in the last line on success).

    Raises:
        ValueError: the file is not on the machine.
        RuntimeError: the install was refused — the text carries the hint what to do.
    """
    if not os.path.exists(apk):
        raise ValueError(f"APK {apk} was not found on the machine")
    args = ['install', '-r', '-t'] + (['-d'] if downgrade else []) + [apk]
    try:
        out = adb_run(*args, serial=serial, timeout=timeout)
    except RuntimeError as err:
        # adb writes «Failure [...]» sometimes to stdout and sometimes to stderr — adb_run
        # already gathered the nonempty into the message, unfold it with a hint.
        why = _install_error(str(err))
        raise RuntimeError(f'install {os.path.basename(apk)}: {why}') from None
    why = _install_error(out)
    if why:
        raise RuntimeError(f'install {os.path.basename(apk)}: {why}')
    return out


def adb_app_pull_apk(package: str, out_dir: str = '/tmp/apk', serial: str = '') -> list:
    """
    Pull the APKs of an installed application from the device to the machine.

    Search: pull installed apks off the device, extract the apk of an app, download the app package from the phone

    `pm path` lists all the files of the package: a modern application comes with a base.apk
    with a tail of `split_config.*.apk`, and the resources — icons, screen-density drawable —
    lie not in base but in the splits. Therefore the whole set is pulled, not the first file:
    an inspection «how the original is assembled» by one base leaves holes that look like «the resource is missing».

    Args:
        package: the package name.
        out_dir: the directory on the machine, created.
        serial: the device; empty — the only connected one.

    Returns:
        The paths of the pulled APKs on the host; base.apk first, the splits behind it.

    Raises:
        RuntimeError: the package is not on the device or the transfer did not succeed.
    """
    # `pm path` of a nonexistent package exits with a nonzero code, and adb_run
    # would throw an error without text (pm writes the reason not to stdout). The code is
    # damped by the tail `true`, so the empty answer becomes the normal path to a clear error.
    out = adb_run('shell', f'pm path {shlex.quote(package)} || true', serial=serial)
    remote = [line.partition(':')[2].strip() for line in out.splitlines()]
    remote = [p for p in remote if p.endswith('.apk')]
    if not remote:
        raise RuntimeError(f'package «{package}» was not found on the device (pm path is empty)')
    # The splits are named split_*; the sorting puts the main APK of the answer first.
    remote.sort(key=lambda p: (os.path.basename(p) != 'base.apk', p))
    return [adb_file_pull(p, out_dir, serial=serial, timeout=ADB_APP_INSTALL_TIMEOUT)
            for p in remote]


def _component_parse(line: str) -> dict:
    """
    The package and the activity from a dumpsys line, if they are there.

    These lines carry either `Window{… package/activity}`, or `null`, or a system window
    without an activity (a curtain, a keyboard) — from the last ones there is nothing to take.
    """
    found = re.search(r'([A-Za-z][\w.]+\.[\w.]+)/([\w.]+)', line)
    if not found:
        return {}
    package, activity = found.group(1), found.group(2)
    # The short form `package/.Screen` — the package's own activity, unfold it.
    return {'package': package, 'activity': package + activity if activity.startswith('.') else activity}


def _start_check(out: str, target: str) -> None:
    """
    Did the start succeed?

    Both `am start` and `monkey` tell about a failure with a **zero code** and a word in the
    output — silently trusting the return code here is not allowed. Their words differ:
    `am` writes `Error:`, `monkey` — «No activities found to run» (this is how a package
    without a start screen looks: a service, a plugin, a typo in the name).
    """
    marks = ('error:', 'exception', 'no activities found', 'aborted')
    if any(mark in out.lower() for mark in marks):
        raise RuntimeError(f'start «{target}»: {out.strip()[:200]}')


def _install_error(out: str) -> str:
    """
    Decode the install output: empty — success, otherwise — the reason with a hint.

    `adb install` is half silent about a failure by the return code: it writes
    `Failure [...]` to both stdout and stderr. Two troubles from it are cured by an argument
    or a second step, and guessing them without a hint is a couple of googlings:
    a version downgrade (`-d`) and mismatched signatures (pull the old package).
    """
    if 'Success' in out:
        return ''
    low = out.lower()
    if 'downgrade' in low:
        return (out.strip()[:200] + ' — a rebuild with an old versionCode: repeat with '
                'downgrade=True (or raise the versionCode in config.xml)')
    if 'signature' in low or 'update_incompatible' in low:
        return (out.strip()[:200] + ' — the signatures differ (built with another key): pull the old '
                'package: adb uninstall <package>, then install anew')
    return out.strip()[:300]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Device applications: current, list, start, stop, '
                    'version, install, pull APK.',
        epilog='list --query telegram | start com.example | install app-debug.apk [-d] | '
               'pull-apk com.example.gov --out /tmp/apk | clear com.example --confirm')
    parser.add_argument('command', choices=['current', 'list', 'start', 'stop', 'wait',
                                            'version', 'install', 'pull-apk', 'clear'])
    parser.add_argument('package', nargs='?', default='', help='the package name (the APK path for install)')
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--activity', default='', help='the activity for start')
    parser.add_argument('--query', default='', help='the name substring for list')
    parser.add_argument('--system', action='store_true', help='include the system packages in list')
    parser.add_argument('--downgrade', action='store_true',
                        help='allow a version downgrade (install -d)')
    parser.add_argument('--confirm', action='store_true',
                        help='for clear: confirmation that the application data is not a pity to erase')
    parser.add_argument('--out', default='/tmp/apk', help='the directory for pull-apk')
    ns = parser.parse_args()

    try:
        if ns.command == 'current':
            found = adb_app_current(serial=ns.serial)
            print('{package} / {activity}'.format(**found) if found else 'there is no foreground')
        elif ns.command == 'list':
            print('\n'.join(adb_app_list(serial=ns.serial, query=ns.query, system=ns.system)))
        elif ns.command == 'start':
            print(adb_app_start(ns.package, serial=ns.serial, activity=ns.activity))
        elif ns.command == 'stop':
            adb_app_stop(ns.package, serial=ns.serial)
        elif ns.command == 'wait':
            print('{package} / {activity}'.format(**adb_app_wait(ns.package, serial=ns.serial)))
        elif ns.command == 'install':
            print(adb_app_install(ns.package, serial=ns.serial, downgrade=ns.downgrade))
        elif ns.command == 'pull-apk':
            print('\n'.join(adb_app_pull_apk(ns.package, ns.out, serial=ns.serial)))
        elif ns.command == 'clear':
            print(adb_app_clear(ns.package, serial=ns.serial, confirm=ns.confirm).strip())
        else:
            print('{package} {version} ({code}), updated {updated}'.format(
                **adb_app_version(ns.package, serial=ns.serial)))
    except (RuntimeError, TimeoutError, ValueError) as err:
        raise SystemExit(f'error: {err}')