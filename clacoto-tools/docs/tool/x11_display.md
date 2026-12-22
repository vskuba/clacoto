# x11_display — find the machine's X11 session for a headed browser

> Headless Chromium can be refused by a captcha because `navigator.webdriver` is true. A headed browser needs `DISPLAY` and `XAUTHORITY`, and a service's environment often has neither. `x11_display` finds them.

Search: find the x11 display of the machine, headed browser from a systemd service, xauthority for a headed launch, display empty fallback to x sockets

## 1. Purpose

`x11_display_find(env)` finds a working `DISPLAY`; `x11_display_is_open(display)` tests the X socket; `x11_xauthority_find(display, env)` finds the Xauthority file. `x11_display_env(profile_dir, display, xauthority, env)` returns an environment map and a profile directory for a headed launch. `x11_firefox_binary_find`, `x11_launch_args` and `x11_fingerprint_eval` help the browser side. The CLI has `env` and `probe`.

Use it when a headed browser is launched from a service or a daemon whose environment has an empty `DISPLAY`. It answers whether an X session exists at all.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.x11.x11 env
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.x11.x11 probe
```

`env` prints `DISPLAY`, `XAUTHORITY` and a temporary profile path; `probe` prints the display lookup, whether `:1` is open and the Xauthority lookup. From Python:

```python
from clacoto_tools.x11.x11 import x11_display_env

env, err = x11_display_env(profile_dir='')
if err:
    raise RuntimeError(err)
# use env['env'] for Popen and env['profile_dir'] for launchPersistentContext
```

## 3. How it works

`x11_display_find` uses `DISPLAY` from the given environment if the X socket answers; otherwise it tries the fallback display numbers and tests `127.0.0.1:6000+N`. `x11_display_is_open` parses `:N` or `host:N` for the number and connects to `127.0.0.1:6000+N` (the host part is not used). `x11_xauthority_find` checks `XAUTHORITY`, then the candidate paths for the current uid, including the gdm path. `x11_display_env` returns a copy of the environment with `DISPLAY`, `XAUTHORITY`, `MOZ_HEADLESS=0` and `DISPLAY_DIR` set, and a profile directory under the temporary root when none is given.

The session is taken from the user, not from the daemon's environment where `DISPLAY` is empty. The fingerprint probe reports `navigator.webdriver`, `window.chrome` and the plugin count, to distinguish a managed headless browser from a headed one.

## 4. Known problems

- **A daemon's environment can lack `DISPLAY`.** That is the normal case for a service; pass the user's session values or call `x11_display_env`.
- **No X listener means no headed browser.** The error names the tried displays; do not start fixing a profile that was never touched.
- **X11 over TCP must be enabled.** The probe connects to port 6000+N; a local-only X server fails it even when a GUI session exists.
- **The Xauthority path is per uid.** A service running as another user needs that user's path.
- **The temporary profile is a real directory.** It is a browser profile, not a throwaway config; clean it up or reuse a stable one.
- **A headed browser is not invisible.** It opens a window on the desktop and can be seen by the user.
- **Wayland is not X11.** A Wayland session may have XWayland; `xdotool` and X11 tools see only X11 windows.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          5eff3e76
x11           ca4e94b4
-->
