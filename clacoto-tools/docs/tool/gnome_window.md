# gnome_window — raise a window by title on GNOME Wayland

> On Wayland a program cannot raise its own window or another's; `xdotool` sees only X11 windows. `gnome_window` asks the GNOME shell extension to activate a window by title.

Search: raise a window by title on wayland, bring a gnome window to front, focus stealing protection workaround, list gnome windows

## 1. Purpose

`gnome_window_list()` returns the session's windows as `[{title, wmclass}]`. `gnome_window_activate(title, wmclass)` brings forward the window whose title contains `title` and whose class matches `wmclass` when given. The CLI has `list` and `activate`.

Use it from a script that needs to show a window on a Wayland desktop. It requires the ClaudeWindow GNOME extension installed and enabled for the shell.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.gnome.gnome_window list
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.gnome.gnome_window activate 'part of the title'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.gnome.gnome_window activate 'part of the title' org.example.App
```

`list` prints the window class and title; `activate` takes a title substring and an optional window class. `gnome_window` reads bare words from `sys.argv`; it defines no flags.

## 3. How it works

The extension exposes `Activate(title, class)` and `List()` on the session bus at `org.gnome.Shell.Extensions.ClaudeWindow`. The module calls it with `gdbus call --session` and parses the reply. `List` returns a JSON array of windows; `Activate` returns true when the shell found and raised the window. The shell has the right to raise a window; a normal Wayland client does not.

An extension installed on Wayland is seen by the shell only after logging out of the session and back in. Without the extension the D-Bus call fails and the functions return an empty list or false, not an exception.

## 4. Known problems

- **The extension must be installed and active.** Without it the calls answer “did not work”; install it and re-login.
- **A title substring can match several windows.** Pass the window class to disambiguate; the first matching window is raised.
- **Wayland only.** On X11, `xdotool` is the usual tool; this module talks to the GNOME shell extension.
- **The session bus must be reachable.** A service without the user's bus cannot call the extension.
- **A re-login is needed after installing the extension.** A running shell does not pick it up immediately.
- **The title is the window's current title.** A document title change changes the match.
- **`--help` is treated as a title word.** The tool prints its usage and exits with status 2 instead of parsing a flag.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e55b3efa
gnome_window  c67ac567  unverified
-->
