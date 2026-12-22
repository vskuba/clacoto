"""A JetBrains IDE terminal tab by title — bring it to the screen from any process.

Search: select a jetbrains terminal tab by title, bring an ide terminal to the screen, open a terminal tab in the project's ide
Documentation: jetbrains_tab

Works through the Claude Tab Switch plugin (ships with the shell wrapper, `jetbrains/claude-tab`): it hangs
`GET /api/claude-tab?title=…` on the IDE's built-in server. Every running IDE has its own
port — 63342, 63343, … in start order, so all of them are polled one after another.

```bash
PYTHONPATH=. python -m jetbrains_.jetbrains_tab select "Tab Title"
PYTHONPATH=. python -m jetbrains_.jetbrains_tab list
PYTHONPATH=. python -m jetbrains_.jetbrains_tab new FOLDER       # a tab with Claude Code
```

⚠ Without the plugin the IDE answers 404 at this address — for the caller that is "no tab".
⚠ The title is compared without the leading icons (the Claude Code spinner "✳", "⠂").
"""
import sys
import urllib.error
import urllib.parse
import urllib.request

# Built-in IDE server ports: the first one and how many consecutive ones to try.
JETBRAINS_TAB_PORT = 63342
JETBRAINS_TAB_PORTS = 10


def jetbrains_tab_select(title: str, project: str = '') -> str:
    """Select the terminal tab with this title in the IDE where it is open.

    Search: select the terminal tab with this title, raise a jetbrains tab from any process, focus an ide tab by name

    The matching is here, from the plugin's tab list, and the plugin gets the exact name of the found one:
    that way it can be changed without rebuilding the plugin or restarting the IDE.

    Args:
        project: the session's project (the folder name) — among identical tabs ("Claude Code" for all
            fresh sessions) the tab of this project is taken.

    ⚠ The tab header is shortened and **in the middle** ("Venues for…events of IT-projects") — the comparison
    is by the beginning and the end around the "…".

    Returns:
        The project name where the tab was found and selected; empty — it is in no IDE.
    """
    want = _jetbrains_tab_norm(title)
    found = [tab for tab in jetbrains_tab_list() if _jetbrains_tab_match(_jetbrains_tab_norm(tab['title']), want)]
    found.sort(key=lambda tab: tab['project'] != project)
    for tab in found:
        query = urllib.parse.urlencode({'title': tab['title']})
        answer = _jetbrains_tab_get(tab['port'], f'/api/claude-tab?{query}')
        if answer.startswith('selected '):
            return answer[len('selected '):]
    return ''


def jetbrains_tab_new(cwd: str) -> str:
    """Open a new terminal tab with Claude Code in the IDE where this folder's project is open.

    Search: open a new terminal tab with claude code, new ide tab in the folder's project, spawn a terminal in the right ide window

    First all IDEs are asked strictly — "do you have this folder's project open"; if none
    recognized the folder — the tab opens in the first alive IDE, in the last-focused project.

    Returns:
        The project name where the tab opened; empty — no IDE with the plugin.
    """
    return _jetbrains_tab_open('new', {'cwd': cwd})


def jetbrains_tab_attach(cwd: str, tmux_session: str, strict_only: bool = False) -> str:
    """Open a new terminal tab attached to a tmux session — in the IDE of this folder's project.

    Search: open a tab attached to a tmux session, terminal tab in the ide of this folder, attach tmux to an ide tab

    Needed when no tab shows the tmux session: this way it comes to the screen as its own
    tab instead of taking over someone else's (`tmux_focus(steal=False)`). The IDE is chosen as in
    `jetbrains_tab_new`: first strictly by folder, then the first alive one.

    ⚠ Requires the Claude Tab Switch plugin with the `/api/claude-tab/attach` address. An old one answers 404 —
    that is an empty answer here, not a tab with a new session.

    Args:
        strict_only: only the IDE where this folder's project is open; if there is none — empty, the tab
            is not opened in someone else's IDE (raising sessions after a reboot).

    Returns:
        The project name where the tab opened; empty — no IDE with such a plugin.
    """
    return _jetbrains_tab_open('attach', {'cwd': cwd, 'session': tmux_session}, strict_only)


def jetbrains_tab_list() -> list:
    """All terminal tabs of all IDEs with the plugin: `[{port, project, title}]`.

    Search: list terminal tabs of all ides, which ide has which tab open, ports of the claude tab switch plugin
    """
    rows = []
    for port in _jetbrains_tab_ports():
        for line in _jetbrains_tab_get(port, '/api/claude-tab/list').splitlines():
            project, _, title = line.partition('\t')
            rows.append({'port': port, 'project': project, 'title': title})
    return rows


def _jetbrains_tab_norm(text: str) -> str:
    # Without the Claude Code icons at the start (✳, spinner) and the spaces at the edges.
    text = text or ''
    start = 0
    while start < len(text) and not text[start].isalnum():
        start += 1
    return text[start:].strip()


def _jetbrains_tab_match(tab: str, want: str) -> bool:
    if not tab or not want:
        return False
    if tab == want:
        return True
    if '…' not in tab:
        return False
    head, tail = tab.split('…', 1)
    return len(head) + len(tail) >= 6 and want.startswith(head) and want.endswith(tail)


def _jetbrains_tab_ports() -> range:
    return range(JETBRAINS_TAB_PORT, JETBRAINS_TAB_PORT + JETBRAINS_TAB_PORTS)


def _jetbrains_tab_open(action: str, params: dict, strict_only: bool = False) -> str:
    # Opening a tab — the shared IDE walk for `new` and `attach`: first strictly (this
    # folder's project), then in the first alive IDE. The plugin's answer is "opened <project>".
    for strict in ('1',) if strict_only else ('1', '0'):
        query = urllib.parse.urlencode({**params, 'strict': strict})
        for port in _jetbrains_tab_ports():
            answer = _jetbrains_tab_get(port, f'/api/claude-tab/{action}?{query}')
            if answer.startswith('opened '):
                return answer[len('opened '):]
    return ''


def _jetbrains_tab_get(port: int, path: str) -> str:
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=3) as response:
            return response.read().decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError, ValueError):
        return ''


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'select':
        found = jetbrains_tab_select(sys.argv[2])
        print(found or 'no tab')
        sys.exit(0 if found else 1)
    if len(sys.argv) > 2 and sys.argv[1] == 'new':
        found = jetbrains_tab_new(sys.argv[2])
        print(found or 'no IDE with the plugin')
        sys.exit(0 if found else 1)
    if len(sys.argv) > 1 and sys.argv[1] == 'list':
        for item in jetbrains_tab_list():
            print(f"{item['port']}  {item['project']:<30} {item['title']}")
        sys.exit(0)
    print(__doc__)
    sys.exit(2)