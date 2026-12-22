"""
The machine's X11 session: find DISPLAY/XAUTHORITY and equip a headed browser's environment.

Search: find the x11 display of the machine, headed browser from a systemd service, chromium refuses captcha in headless, xauthority for the daemon
Documentation: x11_display

Headless "as-managed" Chromium gets a captcha refusal (navigator.webdriver=true —
a blunt refusal without an error), and so does headless Firefox from a Playwright
build: a regular headed browser is needed, and headed requires an X server.
Without DISPLAY/XAUTHORITY a `launchPersistentContext` launch without headless
hangs on "Timed out while looking for a matching extension", and the agent starts
fixing a profile it never touched.

The session is taken from the user (DISPLAY=:1, XAUTHORITY=/run/user/<uid>/gdm/
Xauthority), not from the daemon's env where DISPLAY is empty: hence "DISPLAY is
empty — so there is no X11 session" instead of a false "headed is unfit".
"""
import os
import socket

# ── constants ──

X11_DISPLAY_FALLBACKS = (':1', ':0')  # fallback when DISPLAY is empty: the gdm session sits on :1
X11_XAUTH_CANDIDATES = ('/run/user/{uid}/gdm/Xauthority', '/run/gdm/Xauthority',
                        '/run/lightdm/Xauthority', '/home/{user}/.Xauthority')
X11_TMP_PROFILE_ROOT = '/tmp/.clacoto-x11-profile'  # temporary profiles of headed browsers

# ── the module's public API ──


def x11_display_find(env: dict = None) -> tuple:
    """Find DISPLAY: from env, and where empty — via fallback X sockets by N.

    Search: find the display of the desktop, which display has the x server, display empty fallback to x sockets

    Args:
        env: the process environment (os.environ by default).

    Returns:
        (display, None) or (None, 'error text').
    """
    environ = dict(os.environ) if env is None else env
    display = (environ.get('DISPLAY') or '').strip()
    if display and x11_display_is_open(display)[0]:
        return display, None
    for guess in X11_DISPLAY_FALLBACKS:
        if x11_display_is_open(guess)[0]:
            return guess, None
    return None, ('no X11 session: DISPLAY is empty, and on ' + ', '.join(X11_DISPLAY_FALLBACKS) +
                  ' there is no listener :6000+N — a headed browser cannot start, work headless')


def x11_display_is_open(display: str) -> tuple:
    """Whether the X server is open: a TCP connect to :6000+N (X11-over-TCP, as in Xlib).

    Search: is the x server alive, open tcp connect to display port, check a display answers

    Args:
        display: DISPLAY of the form ':1' or 'host:1'.

    Returns:
        (bool, None) or (None, 'error text').
    """
    num, err = x11_display_num(display)
    if err:
        return None, err
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        return sock.connect_ex(('127.0.0.1', 6000 + num)) == 0, None
    except OSError as err:
        return None, f'X socket :{6000 + num} unreachable: {err}'
    finally:
        sock.close()


def x11_xauthority_find(display: str = '', env: dict = None) -> tuple:
    """Find the Xauthority file: the daemon's env, then candidates by uid (env is crooked).

    Search: find the xauthority file, x cookies of another user by uid, xauth path for a headed launch

    Args:
        display: DISPLAY of the form ':1' (not used yet; the server name is not looked up
            in the file); empty — any.
        env: the process environment (os.environ by default).

    Returns:
        (path, None) or (None, 'error text').
    """
    environ = dict(os.environ) if env is None else env
    if environ.get('XAUTHORITY') and os.path.isfile(environ['XAUTHORITY']):
        return environ['XAUTHORITY'], None
    uid = os.getuid()
    for cand in X11_XAUTH_CANDIDATES:
        path = cand.format(uid=uid, user=os.environ.get('USER', ''))
        if os.path.isfile(path):
            return path, None
    return None, ('Xauthority file not found: tried ' +
                  ', '.join(c.format(uid=os.getuid(), user=os.environ.get('USER', ''))
                            for c in X11_XAUTH_CANDIDATES))


def x11_display_env(profile_dir: str = '', display: str = '', xauthority: str = '',
                    env: dict = None, tmp_profile_root: str = X11_TMP_PROFILE_ROOT) -> tuple:
    """Equip the env for a headed launch: DISPLAY+XAUTHORITY into os.environ and a profile in tmp.

    Search: env for a headed browser launch, display and xauthority in one map, profile dir in tmp for a real browser

    Returns an env map for subprocess.Popen(env=...) and the profile path; the same
    profile goes into `launchPersistentContext(profile_dir, headless=False)`.

    Args:
        profile_dir: persistent profile directory; empty — create a temporary one.
        display: DISPLAY; empty — find it.
        xauthority: Xauthority path; empty — find it.
        env: the base environment (os.environ by default).
        tmp_profile_root: root of temporary profiles.

    Returns:
        ({'env': dict, 'display': str, 'xauthority': str, 'profile_dir': str}, None)
        or (None, 'error text').
    """
    environ = dict(os.environ) if env is None else dict(env)
    if not display:
        display, err = x11_display_find(environ)
        if err:
            return None, err
    opened, err = x11_display_is_open(display)
    if err:
        return None, err
    if not opened:
        return None, f'no X server on DISPLAY {display} — headed will not start'
    if not xauthority:
        xauthority, err = x11_xauthority_find(display, environ)
        if err:
            return None, err
    if not profile_dir:
        profile_dir = os.path.join(tmp_profile_root, 'firefox')
    if not os.path.isdir(profile_dir):
        try:
            os.makedirs(profile_dir, exist_ok=True)
            os.chmod(profile_dir, 0o700)
        except OSError as err:
            return None, f'temporary profile could not be created ({profile_dir}): {err}'
    environ.update({'DISPLAY': display, 'XAUTHORITY': xauthority,
                    'MOZ_HEADLESS': '0', 'DISPLAY_DIR': profile_dir})
    return {'env': environ, 'display': display, 'xauthority': xauthority,
            'profile_dir': profile_dir}, None


def x11_display_num(display: str) -> tuple:
    """Parse DISPLAY into the screen number: ':1' → 1, 'host:1' → 1 (port :6001).

    Search: parse display into a screen number, which tcp port does the display use, colon one to port six thousand one

    Args:
        display: DISPLAY of the form ':1' or 'host:1'.

    Returns:
        (int, None) or (None, 'error text').
    """
    for tail in reversed((display or '').split(':')):
        num = tail.split('/')[0].split('.')[0]  # ':N.screen' — the screen after the dot, the number before it
        if num.isdigit():
            return int(num), None
    return None, f'DISPLAY {display!r} has no screen number (form :N)'


def x11_firefox_binary_find(root: str = '') -> tuple:
    """Find the Playwright-Firefox binary across the build directories (ms-playwright).

    Search: find the playwright firefox binary, ms playwright browser path on disk, where is the installed firefox build

    Args:
        root: search root; empty — PLAYWRIGHT_BROWSERS_PATH, ~/.cache/ms-playwright.

    Returns:
        (path, None) or (None, 'error text').
    """
    roots = [r for r in (os.environ.get('PLAYWRIGHT_BROWSERS_PATH', ''), root,
                         os.path.expanduser('~/.cache/ms-playwright')) if r]
    for walk_root in roots:
        for dir_root, dirs, files in os.walk(walk_root):
            if 'firefox' in files and os.access(os.path.join(dir_root, 'firefox'), os.X_OK):
                return os.path.join(dir_root, 'firefox'), None
    return None, f'Firefox binary not found ({", ".join(roots)})'


def x11_launch_args(profile_dir: str, env: dict = None, firefox_binary: str = '',
                     extra_args: tuple = ()) -> tuple:
    """Equip the headed-Firefox argv for a profile-directory: `-no-remote -profile DIR`.

    Search: argv for headed firefox with a profile, no remote profile directory flags, launch firefox into a profile dir

    Args:
        profile_dir: persistent profile directory.
        env: environment from x11_display_env; empty — equip it.
        firefox_binary: binary path; empty — find it.
        extra_args: argv tail (-url flags and the like).

    Returns:
        (argv-list, None) or (None, 'error text').
    """
    if not firefox_binary:
        firefox_binary, err = x11_firefox_binary_find()
        if err:
            return None, err
    environ = dict(os.environ) if env is None else dict(env)
    if not environ.get('DISPLAY'):
        display, err = x11_display_find(environ)
        if err:
            return None, err
        environ['DISPLAY'] = display
    argv = [firefox_binary, '-no-remote', '-profile', profile_dir]
    if environ.get('DISPLAY'):
        argv += ['-display', environ['DISPLAY']]
    return argv + list(extra_args) + ['about:blank'], None


def x11_fingerprint_eval() -> str:
    """Return a JS probe distinguishing an automated browser from a live one.

    Search: js probe for an automated browser, navigator webdriver fingerprint test, does the page detect a bot browser

    'navigator.webdriver=true' in managed Chromium is a blunt captcha refusal
    without an error; the probe measures webdriver+chrome+plugins, and the
    difference is visible through it.

    Returns:
        str — an expression for page.evaluate/browser_run_code_unsafe.
    """
    return ("(() => ({webdriver: !!navigator.webdriver, chrome: !!window.chrome, "
            "plugins: navigator.plugins.length}))()")


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('env', 'probe'), help='what to show')
    _C = _P.parse_args()
    if _C.cmd == 'env':
        _env, _err = x11_display_env()
        if _err:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        print(f"DISPLAY={_env['display']} XAUTHORITY={_env['xauthority']} "
              f"profile={_env['profile_dir']}")
    else:
        print(x11_display_find(), x11_display_is_open(':1'), x11_xauthority_find())
    raise SystemExit(0)
