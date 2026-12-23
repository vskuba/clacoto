"""The docs_tie fingerprint of a tool module, computed from its text.

Search: code_hash validator, check code_hash, code_hash helper
"""
import ast
import functools
import hashlib
import json
import re

_DOC_LINE = re.compile(r'^\s*Documentation:\s*(.*?)\s*$')
_JS_CSS_SUFFIXES = ('.js', '.mjs', '.css')


def code_hash(file):
    """Return the eight-character docs_tie fingerprint, or None when the file cannot be read.
    
    Search: code_hash validator, check code_hash, code_hash helper
    """
    text = file.anywhere
    suffix = file.path.suffix.lower()
    if suffix == '.py':
        return _python_hash(text)
    if suffix in _JS_CSS_SUFFIXES:
        return _first_comment_hash(text)
    return None


@functools.cache
def _python_hash(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    parts = _python_parts(tree, text)
    return _digest(parts)


@functools.cache
def _first_comment_hash(text):
    comment = _first_comment(text, text.lower().endswith('.css'))
    return _digest({'doc': _canonical_doc(comment or '')})


def _digest(parts):
    data = json.dumps(parts, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(data).hexdigest()[:8]


def _python_parts(tree, source):
    functions, classes = [], []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and not node.name.startswith('_'):
            functions.append({
                'name': node.name,
                'async': isinstance(node, ast.AsyncFunctionDef),
                'args': _arg_signature(node.args),
                'returns': ast.unparse(node.returns) if node.returns is not None else '',
                'doc': _canonical_doc(ast.get_docstring(node, clean=True) or ''),
            })
        elif isinstance(node, ast.ClassDef) and not node.name.startswith('_'):
            methods = []
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and not member.name.startswith('_'):
                    methods.append({
                        'name': member.name,
                        'async': isinstance(member, ast.AsyncFunctionDef),
                        'args': _arg_signature(member.args),
                        'returns': ast.unparse(member.returns) if member.returns is not None else '',
                        'doc': _canonical_doc(ast.get_docstring(member, clean=True) or ''),
                    })
            classes.append({
                'name': node.name,
                'bases': [ast.unparse(one) for one in node.bases],
                'doc': _canonical_doc(ast.get_docstring(node, clean=True) or ''),
                'methods': sorted(methods, key=lambda one: one['name']),
            })
    functions.sort(key=lambda one: one['name'])
    classes.sort(key=lambda one: one['name'])
    options, commands = [], []
    parser_seen, add_help = False, True
    wants_argparse = (not source or any(marker in source for marker in
                      ('ArgumentParser', 'add_argument', 'add_parser')))
    if wants_argparse:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else (
                func.id if isinstance(func, ast.Name) else '')
            if attr == 'ArgumentParser' or attr.endswith('ArgumentParser'):
                parser_seen = True
                for keyword in node.keywords:
                    if keyword.arg == 'add_help' and isinstance(keyword.value, ast.Constant) \
                            and keyword.value.value is False:
                        add_help = False
            elif attr == 'add_parser':
                if node.args and isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str):
                    commands.append(node.args[0].value)
            elif attr == 'add_argument':
                opts = []
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                            and arg.value.startswith('-'):
                        opts.append(arg.value)
                settings = {}
                for keyword in node.keywords:
                    if keyword.arg in ('action', 'nargs', 'default', 'choices',
                                       'required', 'dest'):
                        settings[keyword.arg] = ast.unparse(keyword.value)
                if opts:
                    options.append({'opts': sorted(opts), 'settings': settings})
    if parser_seen and add_help:
        options.append({'opts': ['--help'], 'settings': {'implicit': 'True'}})
    options.sort(key=lambda one: json.dumps(one, sort_keys=True))
    doc = _canonical_doc(ast.get_docstring(tree, clean=True) or '')
    return {'doc': doc, 'functions': functions, 'classes': classes,
            'options': options, 'commands': sorted(commands)}


def _arg_signature(args):
    def one_arg(node, default=None):
        text = node.arg
        if node.annotation is not None:
            text += ': ' + ast.unparse(node.annotation)
        if default is not None:
            text += '=' + ast.unparse(default)
        return text

    parts = []
    positional = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for index, (node, default) in enumerate(zip(positional, defaults)):
        if index == len(args.posonlyargs) and args.posonlyargs:
            parts.append('/')
        parts.append(one_arg(node, default))
    if args.vararg is not None:
        parts.append('*' + one_arg(args.vararg))
    elif args.kwonlyargs:
        parts.append('*')
    kw_defaults = dict(zip([node.arg for node in args.kwonlyargs], args.kw_defaults))
    for node in args.kwonlyargs:
        parts.append(one_arg(node, kw_defaults.get(node.arg)))
    if args.kwarg is not None:
        parts.append('**' + one_arg(args.kwarg))
    return '(' + ', '.join(parts) + ')'


def _canonical_doc(doc):
    lines = [line for line in str(doc or '').splitlines()
             if not _DOC_LINE.match(line)]
    return '\n'.join(lines).strip()


def _first_comment(source, css):
    text = source.lstrip('\ufeff')
    if css:
        match = re.search(r'/\*.*?\*/', text, re.S)
        return match.group(0)[2:-2] if match else None
    if text.startswith('#!'):
        newline = text.find('\n')
        if newline >= 0:
            text = text[newline + 1:]
    patterns = [re.compile(r'/\*.*?\*/', re.S),
                re.compile(r'(?m)^[ \t]*//.*(?:\n[ \t]*//.*)*')]
    matches = [found for pattern in patterns if (found := pattern.search(text))]
    if not matches:
        return None
    match = min(matches, key=lambda one: one.start())
    comment = match.group(0)
    if comment.startswith('//'):
        return '\n'.join(re.sub(r'^\s*// ?', '', line)
                         for line in comment.splitlines())
    return comment[2:-2]
