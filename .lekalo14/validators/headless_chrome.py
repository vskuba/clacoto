"""A headless Chrome start goes through the one owned launcher.

Search: headless_chrome validator, check headless_chrome, direct Chrome start
"""
import re

_ALLOWED = {'clacoto-tools/clacoto_tools/web_/web_headless.py', 'clacoto-tools/clacoto_tools/web_/web_headless_test.py'}
_LAUNCH = re.compile(
    r'subprocess\.(?:run|Popen|check_output|check_call|call)\s*\('
    r'|\bspawn(?:Sync)?\s*\('
    r'|\bexecFile(?:Sync)?\s*\('
    r'|\bexec\s*\(')
_HEADLESS = re.compile(r'--headless(?:=|\b)')
_BROWSER = re.compile(r'chrome|chromium|web_shot', re.IGNORECASE)
BAD = [
    {'tests/sample_browser_check.js': "const {spawn} = require('child_process');\n"
                                      "spawn(chrome, ['--headless=new', 'about:blank']);\n"},
    {'src/sample/tool_.py': "import subprocess\n\n\n"
                            "def open_page():\n"
                            "    subprocess.run(['google-chrome', '--headless=new'])\n"},
]


def headless_chrome(file):
    """Report a direct process start of headless Chrome instead of the owned launcher.

    Search: headless chrome validator, check headless_chrome, direct Chrome start
    """
    rel = str(file.path).replace('\\', '/')
    if rel in _ALLOWED:
        return True
    text = file.anywhere
    if not _HEADLESS.search(text):
        return True
    launch = _LAUNCH.search(text)
    if launch is None or not _BROWSER.search(text):
        return True
    line = text.count('\n', 0, launch.start()) + 1
    return (f'line {line}: a headless Chrome start goes through the owned launcher, '
            f'found a direct process start')
