"""
Mask sensitive data (PAN/CVV/tokens) in log dumps and HTTP dumps.

Search: mask card numbers and tokens in dumps, pan and cvv never in a ticket, bearer tokens out of the llm dump
Documentation: data_mask

"Tickets and log dumps show PAN and CVV in plain text (`card_cvv2=145`,
`"cardExpireDate":"3024"`)" and "Bearer tokens leak to the LLM provider" —
before publishing a dump (to a ticket, a chat, an LLM) run the text through
`data_mask_text`: card numbers and CVV are cut by the mask, session tokens
(xoxc-/xoxd-/Bearer) too; secrets never leave the module: the fingerprint keeps
at most `value_prefix_len` characters of the value (default 10).

Masking rule: "first characters mask" — the value is replaced by a 4-character
prefix + `*` × the remainder + a 4-character tail; short values (≤8 chars) are
masked entirely. Key names (`x-api-key:`, `Authorization:`) stay clean — only
the value is cut.
"""
import json
import re
from pathlib import Path

# ── constants ──

DATA_MASK_MAX_VALUE = 10  # "truncate value to <=10 characters"
# Extensions that `data_mask_sweep` reads as text (PDF — separately, via its
# text layer); PNG and other rasters are not scanned: they have no text layer.
DATA_MASK_SWEEP_SUFFIXES = ('.html', '.htm', '.json', '.md', '.txt', '.log',
                            '.csv', '.pdf', '.py', '.sh', '.yaml', '.yml')
DATA_MASK_KEEP_PREFIX = 4
DATA_MASK_KEEP_SUFFIX = 4
DATA_MASK_PAN_RE = re.compile(
    r'(?<![-\w])(?:5[1-5]|4[0-9]|6011|6759|3755|9792|1556|50\d{2}|56\d{2}|65\d{2}|62\d{2})'
    r'\d{12,15}(?![-\d])')  # PAN by BIN prefixes Visa/MC/Discover/JCB/Amex/UMir
DATA_MASK_CVV_RE = re.compile(
    r'(?P<key>\b(?:card[_-]?cvv2?|cvv2?)\b[\'"]?\s*[=:]\s*[\'"]?)(?P<cvv>\d{3,4})',
    re.IGNORECASE)
DATA_MASK_TOKEN_RE = re.compile(
    r'(?P<key>\b(?:authorization|x-api-key-test|x-api-key|x-signature|x-idempotency-key'
    r'|x-app-signature|api[_ -]?key)\b\s*[=:]\s*[\'"]?)?'
    r'(?P<tok>\b(?:xox[a-z]-[A-Za-z0-9\-]{16,}|dc-[A-Za-z0-9.\-_]{16,}|hc-[A-Za-z0-9.\-_]{16,}'
    r'|ct-[A-Za-z0-9.\-_]{16,}|ssda-[A-Za-z0-9.\-_]{16,}|ss-[A-Za-z0-9.\-_]{16,}'
    r'|Bearer\s+[A-Za-z0-9._\-]{16,}|eyJ[A-Za-z0-9_\-]{9,}\.[A-Za-z0-9_\-]{9,}'
    r'\.[A-Za-z0-9._\-]{9,})|[Aa]uthorization[:=]\s*[\'"]?[Bb]earer\s+[A-Za-z0-9._\-]{16,})',
    re.IGNORECASE)
# ⚠ Comparison with the dump key is case-insensitive (`_DATA_MASK_SECRET_KEYS_LOWER`):
# `cardExpireDate` lived here in camelCase and never matched `key.lower()`.
# OAuth pairs (`accessToken`/`refreshToken`) are the token-endpoint response; the
# browser network writes them in the response body (caught on a GraphQL token
# request of the payment page).
DATA_MASK_SECRET_KEYS = ('card_cvv2', 'cvv2', 'cvv', 'cvc', 'cardExpireDate', 'card_expire_date',
                         'authorization', 'x-api-key', 'x-signature', 'x-api-key-test',
                         'apikey', 'api_key', 'x-app-signature', 'x-idempotency-key',
                         'accessToken', 'access_token', 'refreshToken', 'refresh_token',
                         'id_token', 'client_secret', 'password', 'secret',
                         # Callback signature key: status notifications are forged with
                         # it, and in brand dumps it lies openly in the `account` table.
                         'signature_key',
                         # Bare names from stage-environment settings: `token`,
                         # `api_token`, `encryption_key` and `signature` — the same as
                         # the composite keys above, just under a short name in the brand config.
                         'token', 'api_token', 'encryption_key', 'signature')
_DATA_MASK_SECRET_KEYS_LOWER = frozenset(key.lower() for key in DATA_MASK_SECRET_KEYS)

# ── public API of the module ──


def data_mask_find(text: 'str | bytes', value_prefix_len: int = DATA_MASK_MAX_VALUE) -> tuple:
    """Find PAN/CVV/tokens in a dump; return values truncated (≤10 characters).

    Search: find pan cvv and tokens in a dump, card data present in the text, truncated secrets found

    Args:
        text: dump text (str) or raw bytes (bytes — for `curl -v` dumps).
        value_prefix_len: how many value characters to keep in the fingerprint.

    Returns:
        ([{'kind', 'position', 'value_prefix_len', 'value_prefix'}], None) —
        full values are not exposed; or (None, 'error text').
    """
    if not isinstance(text, (str, bytes)):
        return None, f'text must be str|bytes, got {type(text).__name__}'
    if not 0 < value_prefix_len <= DATA_MASK_MAX_VALUE:
        return None, f'value_prefix_len={value_prefix_len} outside 1..{DATA_MASK_MAX_VALUE}'
    src = text if isinstance(text, str) else text.decode('latin-1')
    found = []
    for kind, pattern, group in (('PAN', DATA_MASK_PAN_RE, None),
                                 ('CVV', DATA_MASK_CVV_RE, 'cvv'),
                                 ('token', DATA_MASK_TOKEN_RE, 'tok')):
        for match in pattern.finditer(src):
            secret = match.group(group) if group else match.group(0)
            if not secret:
                continue
            found.append({'kind': kind, 'position': match.start(),
                          'value_prefix_len': min(len(secret), value_prefix_len),
                          'value_prefix': secret[:value_prefix_len]})
    return found, None


def data_mask_text(text: 'str | bytes') -> tuple:
    """Replace PAN/CVV/tokens in a dump with "first characters" (mask, not deletion).

    Search: mask pan cvv and tokens in text, first characters stay the rest hidden, secret values replaced not deleted

    Value → 4-character prefix + `*` × the remainder + 4-character tail; shorter
    than 8 characters — the whole mask. Key names (`x-api-key:`, `Authorization:`)
    stay clean, only the value is cut.

    Args:
        text: dump text (str) or raw bytes (bytes).

    Returns:
        (masked, None) of the same type as text; or (None, 'error text').
    """
    if not isinstance(text, (str, bytes)):
        return None, f'text must be str|bytes, got {type(text).__name__}'
    is_text = isinstance(text, str)
    src = text if is_text else text.decode('latin-1')
    masked = _data_mask_sub(DATA_MASK_PAN_RE, src)
    masked = _data_mask_sub(DATA_MASK_CVV_RE, masked, 'cvv')
    masked = _data_mask_sub(DATA_MASK_TOKEN_RE, masked, 'tok')
    return (masked if is_text else masked.encode('latin-1', 'ignore')), None


def data_mask_json(obj: 'dict | list | tuple') -> tuple:
    """Walk a dict/list dump (JSON parse) and mask secret fields and token strings.

    Search: mask secret fields in a json dump, walk dict and list masking tokens, clean a parsed payload before sharing

    For strings it applies data_mask_text; for keys from DATA_MASK_SECRET_KEYS
    it replaces the value with `***` (a "cvv2"/"x-api-key" key is already a secret marker).

    Args:
        obj: parsed JSON dump (dict/list/tuple/scalars).

    Returns:
        (masked, None) — a masked copy, the original obj is untouched;
        or (None, 'error text').
    """
    if not isinstance(obj, (dict, list, tuple)):
        return None, f'obj must be dict|list|tuple, got {type(obj).__name__}'

    def _walk(node):
        if isinstance(node, dict):
            out = {}
            for key, val in node.items():
                if str(key).lower() in _DATA_MASK_SECRET_KEYS_LOWER and isinstance(val, str) and val:
                    out[key] = '*' * min(len(val), 6)
                else:
                    out[key] = _walk(val)
            return out
        if isinstance(node, (list, tuple)):
            return type(node)(_walk(val) for val in node)
        if isinstance(node, str):
            masked, err = data_mask_text(node)
            return node if err else masked
        return node

    return _walk(obj), None


def data_mask_values(source) -> tuple:
    """List of forbidden values: from a file (JSON array or line by line) or from a ready list.

    Search: forbidden values from a file or list, the secret value blocklist, load values that must never appear

    Args:
        source: path to a values file or the values iterable itself.

    Returns:
        ([str, …], None); or (None, 'error text') — an empty values list is an
        error, not PASS: there is nothing to check against.
    """
    if isinstance(source, (str, Path)):
        text = Path(source).read_text(encoding='utf-8')
        try:
            data = json.loads(text)
            vals = [str(v) for v in data] if isinstance(data, list) else [str(data)]
        except json.JSONDecodeError:
            vals = [line.strip() for line in text.splitlines() if line.strip()]
    else:
        vals = [str(v) for v in source]
    vals = [v for v in vals if v]
    return (vals, None) if vals else (None, 'value list is empty: nothing to compare against')


def data_mask_sweep_text(text: str, values) -> tuple:
    """Are forbidden values present in the text; return them truncated (≤10 characters).

    Search: are forbidden values in this text, leak check of a single text, which secrets appear truncated

    A safety net after the masker: the masker fixes values by key NAME, while
    here the values themselves from settings are passed in (stage-environment
    keys, signatures) — whether any of them matched, regardless of how it got
    into the text.

    Args:
        text: artifact text (HTML, JSON spec, concatenated PDF text).
        values: real values that must not appear in the text.

    Returns:
        ([{'value', 'count'}], None) — the value in the report is truncated to
        `DATA_MASK_MAX_VALUE` so the check report itself leaks nothing;
        or (None, 'error text').
    """
    vals, err = data_mask_values(values)
    if err:
        return None, err
    if not isinstance(text, str):
        return None, f'text must be str, got {type(text).__name__}'
    hits = [{'value': value[:DATA_MASK_MAX_VALUE], 'count': text.count(value)}
            for value in vals if value in text]
    return hits, None


def data_mask_sweep(paths, values, reader=None) -> tuple:
    """Are forbidden values present in artifacts: files and trees; PDF text comes from the `reader`.

    Search: forbidden values across files and trees, secret leak sweep of artifacts, pdf text layer checked for secrets

    A shared safety net for builders (the `media_/http_/http_card` card, the
    `pdf_.pdf_report` report) and a "manual run before publishing": PNG is not
    scanned (no text layer), the inputs are scanned — JSON specs, HTML, Markdown, and
    PDF. Trees are walked with `file_walk` — without `.venv` and service branches.

    Args:
        paths: files and/or directories (list elements or a string).
        values: real values that must not appear in the artifacts.
        reader: a callable `reader(path) -> str` that extracts text from PDF files
            (the `pdf_` package passes its own `pdf_text`); None — a PDF is read
            as raw bytes and scanned as text.

    Returns:
        ({'scanned': int, 'hits': [{'file', 'value', 'count'}]}, None) — PASS
        is an empty `hits`; or (None, 'error text').
    """
    from clacoto_tools.file_.file_walk import file_walk  # lazy: data_ does not pull file_ into the core

    vals, vals_err = data_mask_values(values)
    if vals_err:
        return None, vals_err
    if isinstance(paths, (str, bytes, Path)):
        paths = [paths]
    files = []
    for one in paths:
        path = Path(one)
        if path.is_dir():
            files.extend(file_walk(path, DATA_MASK_SWEEP_SUFFIXES))
        elif path.is_file():
            files.append(path)
        else:
            return None, f'no such path: {path}'
    # one file could arrive twice (explicitly and inside a directory) — scan it once
    files = list(dict.fromkeys(Path(f).resolve() for f in files))
    scanned, hits = 0, []
    for f in files:
        if str(f).lower().endswith('.pdf') and reader is not None:
            text = reader(str(f))  # the caller's text extractor (the `pdf_` package passes pdf_text)
        else:
            text = Path(f).read_bytes().decode('utf-8', 'replace')
        found, err = data_mask_sweep_text(text, vals)
        if err:
            return None, err
        scanned += 1
        hits.extend({**hit, 'file': str(f)} for hit in found)
    return {'scanned': scanned, 'hits': hits}, None



# ── implementation details ──


def _data_mask_sub(pattern: 're.Pattern', text: str, group: str = None) -> str:
    """Replace the values under group `group` with a masked prefix+`*`+tail.

    Args:
        pattern: compiled regex with a secret group (or without — the secret is the whole match).
        text: dump text.
        group: name of the secret group; None — the secret is the whole match (PAN, key tokens).

    Returns:
        masked text.
    """

    def repl(match):
        secret = match.group(group) if group else match.group(0)
        if not secret:
            return match.group(0)
        if len(secret) <= DATA_MASK_KEEP_PREFIX + DATA_MASK_KEEP_SUFFIX:
            masked = '*' * len(secret)
        else:
            masked = (secret[:DATA_MASK_KEEP_PREFIX]
                      + '*' * (len(secret) - DATA_MASK_KEEP_PREFIX - DATA_MASK_KEEP_SUFFIX)
                      + secret[-DATA_MASK_KEEP_SUFFIX:])
        if group is None:
            return masked
        head = match.group(0)[:match.start(group) - match.start(0)]
        tail = match.group(0)[match.end(group) - match.start(0):]
        return head + masked + tail

    return pattern.sub(repl, text)


if __name__ == '__main__':
    import argparse
    import json
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('find', 'mask', 'sweep'), help='what to show')
    _P.add_argument('--path', default=['-'], nargs='+',
                    help='dump file ('' — stdin) or, for sweep, files/directories')
    _P.add_argument('--values', default='', metavar='FILE',
                    help='sweep: list of forbidden values (JSON array or line by line)')
    _C = _P.parse_args()
    if _C.cmd == 'sweep':
        _vals, _err = data_mask_values(_C.values)
        if _vals is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        _got, _err = data_mask_sweep(_C.path, _vals)
        if _got is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _h in _got['hits']:
            print(f"FAIL {_h['file']}: {_h['value']}… x{_h['count']}")
        print(f"{'FAIL' if _got['hits'] else 'PASS'}: files checked {_got['scanned']}, "
              f"values {len(_vals)}")
        raise SystemExit(1 if _got['hits'] else 0)
    if _C.cmd == 'find':
        _text = open(_C.path[0], 'rb').read() if _C.path[0] != '-' else sys.stdin.buffer.read()
        _rows, _err = data_mask_find(_text)
        if _rows is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        for _r in _rows:
            print(f"offset={_r['position']:<10} {_r['kind']:<6} "
                  f"value={_r['value_prefix']!r}… ({_r['value_prefix_len']} chars)")
    else:
        _text = open(_C.path[0], 'r', encoding='utf-8').read() if _C.path[0] != '-' \
            else sys.stdin.read()
        _masked, _err = data_mask_text(_text)
        if _masked is None:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        sys.stdout.write(_masked)
    raise SystemExit(0)