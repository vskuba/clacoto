"""Cyrillic prose in a Clacoto page: pages are written in English only.

Search: page_cyrillic validator, check page_cyrillic, page_cyrillic helper
"""
import re
from pathlib import Path

_CYRILLIC = re.compile('[\u0430-\u044f\u0451\u0410-\u042f\u0401]')
_INLINE = re.compile(r'`[^`]*`')
_FENCE = re.compile(r'^\s*(`{3,}|~{3,})\s*(\S*)')
_SYNCED = re.compile(r'\n*<!--\s*docs_lint:synced\b((?:(?!-->).)*)-->\s*\Z', re.S)

BAD = {
    'src/clacoto/sample.md': '# Sample \u2014 a page\n\n\u041f\u0440\u0438\u0432\u0435\u0442, world.\n',
}


def page_cyrillic(file):
    """Report Cyrillic prose in a Clacoto page, outside code blocks and inline code.

    Search: page_cyrillic validator, check page_cyrillic, page_cyrillic helper
    """
    root = Path(file.root)
    if not any((root / one).is_dir() for one in (
            'src/clacoto', 'clacoto-tools/clacoto_tools', '.clacoto/core/src/clacoto')):
        return True
    text = file.anywhere
    text = _SYNCED.sub('\n', text).rstrip() + '\n'
    out = []
    fence = ''
    for number, line in enumerate(text.splitlines(), 1):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark.group(1).startswith(fence):
                fence = ''
            continue
        if mark:
            fence = mark.group(1)
            continue
        if _CYRILLIC.search(_INLINE.sub('', line)):
            out.append(f'line {number}: no Cyrillic text in a Clacoto page, found Cyrillic prose')
    return '\n'.join(out) if out else True
