# jetbrains_tab — a JetBrains terminal tab by title

> Every running JetBrains IDE has its own built-in server port. `jetbrains_tab` finds the tab with a title and brings it to the screen through the Claude Tab Switch plugin.

Search: select a jetbrains terminal tab by title, bring an ide terminal to the screen, open a terminal tab in the project ide, list ide tabs

## 1. Purpose

`jetbrains_tab_select(title, project)` asks each running IDE's plugin to activate a terminal tab matching the title; `jetbrains_tab_new(cwd)` opens a tab running Claude Code in a folder; `jetbrains_tab_list()` lists the tabs; `jetbrains_tab_attach(cwd, tmux_session, strict_only)` attaches an existing tmux session. The CLI has `select`, `list` and `new`.

Use it when a terminal tab in an IDE must be shown from another process. It needs the Claude Tab Switch plugin on the IDE's built-in server.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.jetbrains.jetbrains_tab list
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.jetbrains.jetbrains_tab select 'Tab Title'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.jetbrains.jetbrains_tab new /path/to/project
```

`list` prints port, project and tab title; `select` takes a title; `new` takes a folder. The subcommands take bare words after the command name, with no flags. The title comparison ignores leading icons such as the Claude Code spinner.

## 3. How it works

The plugin hangs `GET /api/claude-tab?title=...` on the IDE's built-in server. Each running IDE listens on its own port (63342, 63343, and so on in start order); the module polls the ports in sequence, asks for the list and matches the title. A shortened title carrying `…` matches by its head and tail (together at least six characters). The matched tab is selected through the plugin, which answers with the project name; no match returns an empty string. `new` sends a request that opens a terminal tab in the given folder, and `attach` connects an existing tmux session to a tab.

The IDE must be running with the plugin. Without the plugin the IDE answers 404 at that address, which looks like “no tab”; the module reports the same empty result.

## 4. Known problems

- **The plugin is required.** Without it the IDE answers 404; the caller sees “no tab”, not an installation hint.
- **The port range is a guess by start order.** Several IDEs are polled one after another; a firewall or a different port can hide one.
- **A title is compared after stripping leading icons.** A title that is only an icon has nothing left to match.
- **The IDE must be running.** A closed project has no server to ask.
- **The tab is a terminal tab.** An editor tab or a tool window is not selected by this plugin.
- **Pass no flags.** An unrecognised first word prints the usage and returns status 2.
- **A new tab runs Claude Code.** Use `select` for an existing tab; `new` is for a new working folder.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          886772d5
jetbrains_tab 18f8b596
-->
