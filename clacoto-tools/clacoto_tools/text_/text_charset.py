"""Project alphabet: Cyrillic only in comments, no CJK characters anywhere.

Search: project alphabet check, cyrillic only in comments, foreign characters where they should not be
Documentation: text_charset

Everyone in the project knows the language rule, but no single `re` can check
it: in these repositories comments are Russian, strings are English, HTML must
be entirely clean, and once a CJK character slipped into a comment — on a
Cyrillic background a tofu box just looks like "one more character". The scan
was hand-written from scratch every time; this module gives it a home.

## A letter's meaning depends on the file's role

| File | What is checked | Finding |
|------|-----------------|---------|
| `.py` | strings outside docstrings | Cyrillic (strings that reach the eye are English) |
| `.py` | comments and docstrings | CJK only: Cyrillic here is normal |
| `.html` | the whole file, down to `<style>` | Cyrillic and CJK |
| `.sql` | syntax (strings and comments split out by `sql_split_masked`) | Cyrillic and CJK |
| `.sql`, `.md`, `.js`, `.css`, `.json`, `.yml` | the whole text | CJK — a trace of pasting from a foreign source |

## ⚠ The measure is a foreign alphabet, not "any byte above 0x7F"

Dashes, curly quotes, `°`, `×` are typography, not language: an em dash in an
English string is not a violation, and a filter on any byte above 0x7F would
chase them all out. Only letters of foreign scripts are judged: the Cyrillic
block `U+0400–U+04FF` (the whole block, as in `text_cyrillic`: `[а-я]` loses
`ё`) and kana/hanzi/hangul together with CJK punctuation and fullwidth ASCII.

## ⚠ `strings_ascii` does not judge everywhere

Cyrillic in strings is a violation in panel-style projects where all
user-facing text is English. Where Russian text is the product itself (a bot,
a mailing), strings must not be judged — `strings_ascii=False`.

## What the module does NOT do

**It does not judge identifiers** — `code_cyrillic` looks for Cyrillic in
names, where it belongs. **It does not look for typos and glue-ups** — that is
`tool_typo`; the overlap is one (CJK in prose) and it is deliberate: here the
judge is the file's role, not the text. **It does not fix.** A human edits
what is found: a pasted CJK character inside a Russian word is fixed by
deletion, and a Russian string in html is fixed by translation — both need a
look.
"""
import argparse
import ast
import bisect
import io
import re
import sys
import tokenize
from pathlib import Path

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto_tools.sql_.sql_split import sql_split_masked
from clacoto_tools.text_.text_cyrillic import TEXT_CYRILLIC_RE

# Kana, hanzi, hangul, CJK punctuation and fullwidth ASCII — the same set
# tool_typo judges by: a CJK character in code is always a paste trace.
TEXT_CHARSET_CJK = re.compile('[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf'
                              '\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff'
                              '\uff01-\uff5e]')

# A string built entirely of foreign-script characters and dashes is a letter
# class definition (ranges listed right in the regex), not text that reaches
# the eye.
TEXT_CHARSET_CLASSISH = re.compile(r'^[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf'
                                  r'\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff'
                                  r'\uff01-\uff5e\^\]\[-]+$')
TEXT_CHARSET_MD_CODE = re.compile(r'`[^`\n]*`|```[\s\S]*?```')

TEXT_CHARSET_PY = ('.py',)
TEXT_CHARSET_HTML = ('.html', '.htm')
TEXT_CHARSET_SQL = ('.sql',)
TEXT_CHARSET_FLAT = ('.md', '.js', '.css', '.json', '.yml', '.yaml', '.txt')
TEXT_CHARSET_ALL = TEXT_CHARSET_PY + TEXT_CHARSET_HTML + TEXT_CHARSET_SQL + TEXT_CHARSET_FLAT


def text_charset(root: str = '.', strings_ascii: bool = True) -> list[dict]:
    """Find foreign alphabets where they should not be.

    Search: find foreign alphabets in a project, cjk and stray cyrillic scan, which files carry the wrong alphabet

    Args:
        root: root directory; traversal with `file_walk` skips.
        strings_ascii: judge Cyrillic in Python strings outside docstrings;
            `False` for projects where Russian text is the product.

    Returns:
        List of findings `{'file', 'line', 'col', 'kind', 'snippet'}`; `kind` —
        `cjk` | `cyrillic` | `cyrillic-string`. An empty list means the alphabet is clean.

    ⚠⚠ Strings are judged by the tree, not by text: Cyrillic in a `docstring`
    is normal, the same Cyrillic in `raise ValueError('нет данных')` is a
    violation, and the two cannot be told apart by eye across a file. Hence a
    syntax error in a file — silence: the parser has nothing to judge and
    nothing to shout about.

    ⚠ The column of a Python string — the start of the literal, not of the
    character itself: for f-strings and multi-part strings the AST offset is
    no more honest.

    ⚠ Submodules and minified vendor (`.min.js`, `.min.css`) are not judged:
    foreign code is fixed at its own home, and a minified blob cannot be read
    by eye. Submodules are taken from the root's `.gitmodules` — they have
    their own owner and their own pass.
    """
    findings: list[dict] = []
    walk_skip = tuple(FILE_WALK_SKIP) + _submodule_skips(root)
    for path in file_walk(root, suffixes=TEXT_CHARSET_ALL, skip=walk_skip):
        try:
            text = Path(path).read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        if Path(path).name.endswith(('.min.js', '.min.css')):
            continue
        suffix = Path(path).suffix.lower()
        if suffix in TEXT_CHARSET_PY:
            findings += _python(path, text, strings_ascii)
        elif suffix in TEXT_CHARSET_HTML:
            findings += _raw(path, text, cyrillic=True)
        elif suffix in TEXT_CHARSET_SQL:
            findings += _raw(path, text, cyrillic=False)
            # Outside strings and comments only names and keywords remain:
            # Cyrillic in them is already foreign syntax, not text.
            findings += _raw(path, sql_split_masked(text), cyrillic=True, kinds=('cyrillic',))
        elif suffix == '.md':
            # Backticked code and fenced blocks are quotes, not prose: a
            # document describing a class of CJK characters does not violate it.
            findings += _raw(path, TEXT_CHARSET_MD_CODE.sub(lambda m: ' ' * len(m.group()), text),
                             cyrillic=False)
        else:
            findings += _raw(path, text, cyrillic=False)
    return findings


# ── implementation details ───────────────────────────────────────────────────

def _python(path: str, text: str, strings_ascii: bool) -> list[dict]:
    """Strings outside docstrings — with AST eyes; comments — with tokenizer eyes."""
    out: list[dict] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out  # a file that does not parse is judged by another module
    docs = set()
    doc_nodes = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, 'body', ())
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docs.add(id(body[0].value))
                doc_nodes.append(body[0].value)
    # A docstring is prose: Cyrillic in it is normal, but a CJK character is a trace there too.
    for node in doc_nodes:
        found = TEXT_CHARSET_CJK.search(node.value)
        if found:
            out.append({'file': path, 'line': node.lineno, 'col': node.col_offset, 'kind': 'cjk',
                        'snippet': node.value[max(0, found.start() - 8):found.start() + 8]})
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            # One finding per literal: the finding is about the string, not the letter —
            # otherwise the message drowns in repeats of the same window.
            classish = bool(TEXT_CHARSET_CLASSISH.fullmatch(node.value))
            for pattern, kind in ((TEXT_CHARSET_CJK, 'cjk'), (TEXT_CYRILLIC_RE, 'cyrillic-string')):
                if kind == 'cyrillic-string' and not strings_ascii:
                    continue
                if classish and kind == 'cjk':
                    continue  # a letter class definition, not text
                found = pattern.search(node.value)
                if found:
                    out.append({'file': path, 'line': node.lineno, 'col': node.col_offset, 'kind': kind,
                                'snippet': node.value[max(0, found.start() - 8):found.start() + 8]})
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            for found in TEXT_CHARSET_CJK.finditer(token.string):
                out.append({'file': path, 'line': token.start[0], 'col': token.start[1],
                            'kind': 'cjk',
                            'snippet': token.string[max(0, found.start() - 8):found.start() + 8]})
    return out


def _raw(path: str, text: str, cyrillic: bool, kinds: tuple = ()) -> list[dict]:
    """Cyrillic/CJK over text as it stands, with source line numbers."""
    out, seen = [], set()
    # The mask from sql_split_masked preserves lengths and newlines, so its
    # positions map to source line numbers with no bookkeeping.
    break_points = [m.start() for m in re.finditer('\n', text)]
    checks = [(TEXT_CHARSET_CJK, 'cjk')]
    if cyrillic:
        checks.append((TEXT_CYRILLIC_RE, kinds[0] if kinds else 'cyrillic'))
    for pattern, kind in checks:
        for found in pattern.finditer(text):
            # The column comes from `_pos`: it counts from the start of THIS
            # line, while `break_points[line-1]` with 1-based `line` pokes at
            # the previous newline — the column goes negative, and in a file
            # without `\n` — IndexError.
            line, col = _pos(break_points, found.start())
            if (line, kind) in seen:
                continue  # the finding is about the line, not the letter
            seen.add((line, kind))
            out.append({'file': path, 'line': line, 'col': col, 'kind': kind,
                        'snippet': text[max(0, found.start() - 8):found.start() + 8]})
    return out


def _pos(break_points: list, offset: int) -> tuple:
    """Offset to (line, column): binary search over the newline positions."""
    line = bisect.bisect_right(break_points, offset)
    start = break_points[line - 1] + 1 if line else 0
    return line + 1, offset - start


def _submodule_skips(root: str) -> tuple:
    """Top-level names of submodules from the root's `.gitmodules`: a foreign contract has its own judge."""
    try:
        text = (Path(root) / '.gitmodules').read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        return ()
    return tuple(Path(m).parts[0] for m in re.findall(r'^\s*path\s*=\s*(.+)$', text, re.M)
                 if Path(m).parts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Project alphabet: where foreign letters appeared.')
    parser.add_argument('root', nargs='?', default='.', help='root directory')
    parser.add_argument('--no-strings', dest='strings', action='store_false',
                        help='do not judge Cyrillic in strings (project with Russian text)')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    hits = text_charset(args.root, strings_ascii=args.strings)
    if args.json:
        import json
        print(json.dumps(hits, ensure_ascii=False, indent=2, default=str))
    elif not hits:
        print('clean')
    else:
        for hit in hits:
            print(f"{hit['file']}:{hit['line']}:{hit['col']} {hit['kind']} «{hit['snippet']}»")
    sys.exit(1 if hits else 0)
