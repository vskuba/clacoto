"""Private traces in text: a denylist from the machine plus detectors that always run.

Search: secret leak check; what must not leave the machine; private names gate.
Documentation: code_private

The repo is public; the machine that works on it is not. Two kinds of traces live
here: **names the owner knows** — brands, machines, handles — which no tool could
invent, and **shapes anyone can recognize** — a routable IPv4, an address with a
real domain. The first kind comes from a file that is NOT in the repo (it would
defeat its purpose); the second runs always, with or without that file.

## 1. The denylist file

`~/.config/clacoto/private-words.txt`, overridable by `CLACOTO_PRIVATE_WORDS_FILE`.
One entry per line: a bare word is matched as a substring, `/wrappers/` — as a
regular expression, `#` starts a comment. No file — the words part is skipped with
a note; the shape detectors do not wait for it. The precheck judges the list over
**every tracked file** (`code_private_tracked_files`), so a name that arrived
earlier cannot hide in an untouched file.

## 2. Shape detectors

**IPv4.** An address in the RFC 5737 documentation ranges (192.0.2/24,
198.51.100/24, 203.0.113/24) is exactly the style docs should use — quiet. An
address a browser could route to is a finding that stops: real infrastructure does
not belong in a public repo. Loopback is silence — `127.0.0.1` is how a dev server
is addressed, not a trace of infrastructure. Private/internal ranges only get a
`look` — a LAN example is a smell, not a leak. `CODE_PRIVATE_EXAMPLE_IPS` carries
the canonical public examples (a DNS resolver, `example.com`), which are teaching
matter, not infrastructure. A line spelling a PTR name (`…in-addr.arpa`) states
octet salads, not hosts — quiet.

**E-mail.** Anything at a real domain stops; `example.com/.net/.org`, the reserved
RFC 6761 TLDs (`.test`, `.invalid`, …), GitHub's `noreply` and the WhatsApp JID
notation are the sanctioned shapes; `a@2x.jpg` is a filename, `app@home.service`
a systemd unit, `git@github.com` ssh notation — none is a mailbox.

## 3. False positives the shapes must not produce

- `1.7.75.75` inside an SVG path (`-1.7.75.75`) — numbers, not an address: a
  dot-led or digit-led neighbor vetoes the match. Minified paths drop the spaces
  and glue coordinates into quads: a quad with a number right after it and forty
  characters of nothing but path data, decimals among them, before it is a drawing.
- `Chrome/141.0.0.0` — user-agent versions are shaped like addresses: a slash
  before and a tail of zeros after (`x.0.0.0`) means a version.
- octets over 255 (`2026.12.05`, a date) — not an address at all.
- `opencv-python-headless==5.1.0.95`, `version = "5.1.0.95"` — package releases
  carry four segments too: a constraint (`==`, `>=`, `<=`, `~=`, `!=`), an npm
  `@`, a `-`/`_`-led number or a `version =` line before the quad means a release
  number, not a host.
- `uv.lock`, `poetry.lock`, `Cargo.lock`, `package-lock.json` and
  `*requirements*.txt` are version registries: the IPv4 shape keeps off them by
  name. The other shapes (the e-mail, the denylist) still run in those files.
"""
import os
import re
import subprocess

from fnmatch import fnmatch
from pathlib import Path

CODE_PRIVATE_STOP = 'stop'
CODE_PRIVATE_LOOK = 'look'

# Where the owner's word list lives. ⚠ The file is deliberately outside the repo:
# listing the secrets inside the place they hide from would end the game at once.
CODE_PRIVATE_FILE_ENV = 'CLACOTO_PRIVATE_WORDS_FILE'
CODE_PRIVATE_FILE_DEFAULT = '~/.config/clacoto/private-words.txt'

# Git questions are local and fast; a hang must not hold a precheck standing on every deploy.
CODE_PRIVATE_GIT_TIMEOUT = 10.0

# Public addresses that are teaching examples, not infrastructure. `1.7.75.75`
# is the SVG-number example the shape vetoes are documented with.
CODE_PRIVATE_EXAMPLE_IPS = frozenset({'8.8.8.8', '1.1.1.1', '93.184.216.34',
                                      '93.184.216.99', '172.15.0.1', '1.7.75.75'})

# Shapes the layer's own tests use to teach the app — public-looking
# addresses and mail at invented domains. Exact matches only: a real leak of a
# real address is not in this set. The detector's own teaching addresses stay
# out of here on purpose — tests must see the real verdict; they go to the
# allowlist file instead.
CODE_PRIVATE_FIXTURES = frozenset({
    'a@b.co', 'email@site.com',
    'dup@x.com', 'fresh@x.com', 'same@x.com',
    'ivan.petrov7@gmail.com',            # the John Doe of the e-mail docs
    'bot@proj.iam.gserviceaccount.com',  # the service-account shape with a placeholder project
})

# What in the repo's own files is a fixture, not a leak: `path:line: reason`
# lines, both parts globbed — the same form the Cyrillic allowlist uses.
CODE_PRIVATE_ALLOW_DEFAULT = 'code_private_allow.txt'

# RFC 5737 documentation ranges — the sanctioned style for examples.
_CODE_PRIVATE_DOC_RANGES = ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24')

# An IPv4-looking row of digits; a digit, a dot or a hyphen before is a number
# in someone else's expression, not an address standing on its own.
_CODE_PRIVATE_IP = re.compile(r'(?<![\w.\-])((?:\d{1,3}\.){3}\d{1,3})(?!\d)')

# What stands before a quad inside minified SVG path data: numbers and path commands
# only, with decimals among them.
_CODE_PRIVATE_PATH_BEFORE = re.compile(r'(?=.*\.\d)[\d\s.,\-mlhvcsqtaz]{40}$', re.IGNORECASE)
_CODE_PRIVATE_PATH_AFTER = re.compile(r'[\s\-]\.?\d')

# An address with a real domain shape on the right of the @.
_CODE_PRIVATE_MAIL = re.compile(r'\b[A-Za-z0-9._%+\-]+@([A-Za-z0-9\-]+\.)+[A-Za-z]{2,}\b')

# Domains sanctioned as examples: documentation shapes, the reserved test TLDs,
# and `whatsapp.net` — the JID shape (`<phone>@s.whatsapp.net`) is protocol
# notation, a fixture form, not an address someone receives mail at.
_CODE_PRIVATE_MAIL_DOMAINS = ('example.com', 'example.net', 'example.org',
                              'example.edu', 'noreply.github.com',
                              'users.noreply.github.com', 'whatsapp.net')

# A dot after an @ that means a file, a systemd unit or a service shape, not a
# domain: `a@2x.jpg` is a file, `app@home.service` is a unit instance.
_CODE_PRIVATE_FILE_SUFFIXES = frozenset({'jpg', 'jpeg', 'png', 'gif', 'webp', 'svg',
                                         'bmp', 'ico', 'avif', 'css', 'js', 'py',
                                         'md', 'txt', 'html', 'json', 'zip', 'tar',
                                         'gz', 'pdf', 'mp4', 'webm',
                                         'service', 'socket', 'timer', 'target',
                                         'mount', 'scope', 'slice'})

# Reserved TLDs of RFC 6761 — a name that cannot receive mail cannot leak an address.
_CODE_PRIVATE_TEST_TLDS = frozenset({'test', 'invalid', 'localhost', 'example', 'local'})

# A version constraint or an npm-style `@` glued before the quad: four numbers
# there are a package release, not a host. A `-`/`_`-led number already wore the
# same veto before this list existed — the shape's lookbehind drops a match that
# starts after a digit, a dot, a hyphen or a word character.
_CODE_PRIVATE_VERSION_OPS = ('==', '>=', '<=', '~=', '!=', '@')

# A `version = "..."` line (the `"version":` and `__version__ =` spellings too):
# by convention the quoted row there is the package release, whatever shape it wears.
_CODE_PRIVATE_VERSION_LINE = re.compile(r'version_*["\']?\s*[:=]\s*["\']?\s*$', re.IGNORECASE)

# Lock and pin files are version registries: a quad on their lines is a release
# by trade. The IPv4 shape keeps off them by name; every other shape still runs.
_CODE_PRIVATE_PIN_FILE_GLOBS = ('uv.lock', 'poetry.lock', 'Cargo.lock',
                                'package-lock.json', '*requirements*.txt')


def code_private_words(path=None) -> dict:
    """The owner's denylist: {'path', 'present', 'words': [(entry, kind|compiled)], 'bad': [line]}.

    Search: load the private words file; is the denylist there.

    Args:
        path: explicit file; empty — the env override, then the default path.

    A bare line is a word (substring), `/.../` — a regular expression, `#` — a
    comment. A line that will not compile lands in `bad`, not an exception: one
    broken line must not cancel the whole check.
    """
    spot = path or os.environ.get(CODE_PRIVATE_FILE_ENV) or CODE_PRIVATE_FILE_DEFAULT
    spot = Path(spot).expanduser()
    out = {'path': str(spot), 'present': spot.is_file(), 'words': [], 'bad': []}
    if not out['present']:
        return out

    for raw in spot.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        if line.startswith('/') and line.endswith('/') and len(line) > 2:
            try:
                out['words'].append((line, re.compile(line[1:-1])))
            except re.error:
                out['bad'].append(line)
        else:
            out['words'].append((line, None))
    return out


def code_private_text(text: str, words=None, path=None) -> list[dict]:
    """Findings in one text: {'line', 'level', 'what'}; `words` — what `code_private_words` gave.

    Search: scan a text for private traces; denylist match on a string.

    `path` — where the text came from, if it is a file: a lock or pin list by
    name is exempt from the IPv4 shape (a quad there is a version), the rest of
    the shapes still judge it.
    """
    out = code_private_word_hits(text, words)
    out += _private_shape_findings(text, skip_ip=_private_pin_named(path))
    return out


def code_private_file(path, words=None) -> list[dict]:
    """Findings in one file; a binary (a NUL in the head) has no text to scan — empty.

    Search: private word findings in one file, is this file scannable text, scan a single file for the private list
    """
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return []
    if b'\0' in raw[:4096]:
        return []
    return code_private_text(raw.decode('utf-8', errors='replace'), words=words, path=path)


def code_private_allow(path=None) -> list:
    """The repo's own fixture allowlist: [(path glob, line glob, reason)]; a missing file is empty.

    Search: which private findings of the repo are its own fixtures.

    Args:
        path: explicit file; empty — `code_private_allow.txt` next to this module.

    Lines are `path:line: reason`; `#` starts a comment. A line glob of `*` covers
    the whole file — right for a file whose every line is fixture data.
    """
    spot = Path(path) if path else Path(__file__).with_name(CODE_PRIVATE_ALLOW_DEFAULT)
    out = []
    if not spot.is_file():
        return out
    for raw in spot.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split(':', 2)
        if len(parts) >= 2:
            out.append((parts[0], parts[1], parts[2].strip() if len(parts) > 2 else ''))
    return out


def code_private_allowed(rel: str, number, allow) -> bool:
    """Whether a finding (`rel`, line number) is covered by an allowlist entry.

    Search: is this finding on the allowlist, exception for a found private word, suppress one finding by rule
    """
    return any(fnmatch(rel, pat_path) and fnmatch(str(number), pat_line)
               for pat_path, pat_line, _ in allow)


def code_private_word_file(path, words=None) -> list[dict]:
    """Denylist-only findings in one file; a binary (a NUL in the head) has no text — empty.

    Search: private word findings in one file, scan one file for denylist words only

    ⚠ For the tracked-file sweep, where the shape detectors would judge the whole tree and
    the departing selection stays the honest scope of those shapes.
    """
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return []
    if b'\0' in raw[:4096]:
        return []
    return code_private_word_hits(raw.decode('utf-8', errors='replace'), words=words)


def code_private_tracked_files(base) -> list:
    """The paths a repository tracks (`git ls-files -z`); empty where git cannot answer.

    Search: tracked files of a repo, git ls-files list, which files does the index carry

    ⚠ A missing repository or git is an empty answer, not an exception: the caller falls
    back to the file set it already had, and the guard never dies on a folder without git.
    """
    try:
        got = subprocess.run(['git', '-C', str(base), 'ls-files', '-z'],
                             capture_output=True, timeout=CODE_PRIVATE_GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return []
    if got.returncode != 0:
        return []
    return [one for one in got.stdout.decode('utf-8', errors='replace').split('\0') if one]


def code_private_word_hits(text: str, words) -> list[dict]:
    """Denylist-only findings in a text: {'line', 'level', 'what'}; the shape detectors stay out.

    Search: match a text against the private words; denylist hits without shapes.

    ⚠ For callers that judge a single value (a commit author address) where the
    shapes would over-reach: a real-domain address is legal on a private repository,
    and only the owner's list forbids it there.
    """
    if not words:
        return []

    out, entries = [], words['words'] if isinstance(words, dict) else words
    for number, line in enumerate(text.splitlines(), 1):
        for entry, rx in entries:
            if rx is None:
                if entry in line:
                    out.append({'line': number, 'level': CODE_PRIVATE_STOP,
                                'what': f'private word `{entry}`'})
            elif rx.search(line):
                out.append({'line': number, 'level': CODE_PRIVATE_STOP,
                            'what': f'private pattern `{entry}`'})
    return out


def _private_shape_findings(text, skip_ip=False) -> list[dict]:
    """Detectors that need no config: routable IPv4 and real-domain e-mail; `skip_ip` — a lock/pin file."""
    import ipaddress

    docs = [ipaddress.ip_network(one) for one in _CODE_PRIVATE_DOC_RANGES]
    out = []

    for number, line in enumerate(text.splitlines(), 1):
        for hit in () if skip_ip else _CODE_PRIVATE_IP.finditer(line):
            if _private_ptr_shape(line):    # a PTR line states names, not hosts
                continue
            ip = _private_ipv4(hit)
            if ip is None or ip.is_loopback:
                continue
            if str(ip) in CODE_PRIVATE_EXAMPLE_IPS or hit.group(1) in CODE_PRIVATE_FIXTURES:
                continue
            if any(ip in net for net in docs) or _private_version(line, hit) or _private_svg_path(line, hit):
                continue
            level = CODE_PRIVATE_STOP if ip.is_global else CODE_PRIVATE_LOOK
            note = 'public IPv4 address' if ip.is_global else 'internal IPv4 address'
            out.append({'line': number, 'level': level, 'what': f'{note} `{hit.group(1)}`'})

        for hit in _CODE_PRIVATE_MAIL.finditer(line):
            if hit.group(0) in CODE_PRIVATE_FIXTURES:
                continue
            local, domain = hit.group(0).split('@', 1)
            if local.lower() == 'git':    # `git@github.com` is ssh notation, not a mailbox
                continue
            domain = domain.lower().rstrip('.')
            tld = domain.rsplit('.', 1)[-1]
            if tld in _CODE_PRIVATE_TEST_TLDS or tld in _CODE_PRIVATE_FILE_SUFFIXES:
                continue
            if not any(domain == good or domain.endswith('.' + good)
                       for good in _CODE_PRIVATE_MAIL_DOMAINS):
                out.append({'line': number, 'level': CODE_PRIVATE_STOP,
                            'what': f'e-mail at a real domain `{hit.group(0)}`'})

    return out


def _private_ipv4(hit):
    """The match as an address, or None: four octets over 255 are digits, not an address."""
    import ipaddress

    try:
        return ipaddress.ip_address(hit.group(1))
    except ValueError:
        return None


def _private_svg_path(line: str, hit) -> bool:
    """The quad is glued numbers of a minified SVG path: path data before it, a number after it."""
    return bool(_CODE_PRIVATE_PATH_AFTER.match(line, hit.end())
                and _CODE_PRIVATE_PATH_BEFORE.search(line[max(0, hit.start() - 40):hit.start()]))


def _private_ptr_shape(line: str) -> bool:
    """The line spells a PTR name (`…in-addr.arpa`): quads on it are octet salads."""
    return '.in-addr.arpa' in line.lower()


def _private_pin_named(path) -> bool:
    """A lock or pin file by name: its quads are releases by trade, the IPv4 shape keeps off."""
    return path is not None and any(fnmatch(Path(str(path)).name, one)
                                    for one in _CODE_PRIVATE_PIN_FILE_GLOBS)


def _private_version(line: str, hit) -> bool:
    """A quad in version clothes: a constraint or `@` before, a `version =` line,
    or the user-agent shape `Chrome/141.0.0.0` — a release, not a host."""
    before = line[:hit.start()]
    if any(before.endswith(op) for op in _CODE_PRIVATE_VERSION_OPS):
        return True
    if _CODE_PRIVATE_VERSION_LINE.search(before):
        return True
    return before.endswith('/') and hit.group(1).split('.')[-3:] == ['0', '0', '0']
