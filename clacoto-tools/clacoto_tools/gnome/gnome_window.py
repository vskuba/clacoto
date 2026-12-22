"""Bring a window forward by title in GNOME on Wayland — via the ClaudeWindow GNOME extension.

Search: raise a window by title on wayland, bring a gnome window to front, focus stealing protection workaround
Documentation: gnome_window

On Wayland a program can raise neither its own window nor someone else's (focus-stealing protection),
`xdotool` sees only X11 windows. The shell has the right: the extension
of the shell wrapper (`gnome/claude-window@local`) gives over D-Bus `Activate(title, class)` and `List()`.

```bash
PYTHONPATH=. python -m clacoto_tools.gnome.gnome_window list
PYTHONPATH=. python -m clacoto_tools.gnome.gnome_window activate «part of the title» [class]
```

⚠ An extension installed on Wayland the shell sees only after logging out of the session and
logging in again (`gnome/install.sh` of the wrapper repository). No extension — the calls answer «did not work»,
not fall.
"""
import json
import subprocess
import sys

# The extension address on the session bus.
GNOME_WINDOW_DEST = 'org.gnome.Shell'
GNOME_WINDOW_PATH = '/org/gnome/Shell/Extensions/ClaudeWindow'
GNOME_WINDOW_IFACE = 'org.gnome.Shell.Extensions.ClaudeWindow'


def gnome_window_activate(title: str, wmclass: str = '') -> bool:
    """Bring forward the window whose title contains `title` (and whose class — `wmclass`).

    Search: bring a window forward by title, activate a gnome window on wayland, raise a window by wmclass

    Returns:
        True — the window was found and raised; False — no window or no extension.
    """
    return _gnome_window_call('Activate', title, wmclass).strip() == '(true,)'


def gnome_window_list() -> list:
    """The session windows: `[{title, wmclass}]`; no extension — empty.

    Search: list windows of the gnome session, window titles and classes on wayland, which windows are open in gnome
    """
    out = _gnome_window_call('List').strip()
    if not out.startswith("('"):
        return []
    try:
        return json.loads(out[2:out.rindex("'")].encode().decode('unicode_escape').encode('latin-1').decode())
    except ValueError:
        return []


def _gnome_window_call(method: str, *args) -> str:
    try:
        return subprocess.run(['gdbus', 'call', '--session', '--dest', GNOME_WINDOW_DEST,
                               '--object-path', GNOME_WINDOW_PATH,
                               '--method', f'{GNOME_WINDOW_IFACE}.{method}', *args],
                              capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'list':
        for item in gnome_window_list():
            print(f"{item['wmclass']:<28} {item['title']}")
    elif len(sys.argv) > 2 and sys.argv[1] == 'activate':
        sys.exit(0 if gnome_window_activate(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '') else 1)
    else:
        print(__doc__)
        sys.exit(2)