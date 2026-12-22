"""Publish a local HTML page as a public GitHub Pages page.

Search: publish HTML as GitHub Pages, public page link dry run, secret scan before publishing, publish html page publicly on github pages gitlab pages, publish html page publicly on github pages.
Documentation: github_pages

The page lives with the author (a folder with html and images), and a guest
opens the link `https://OWNER.github.io/NAME/` — no account, no login, from a
phone. Public publishing is irreversible in the sense that the link has
already traveled: therefore by default the tool shows a **dry run** — the
target, the file list, sizes — and creates nothing until `--yes` is said.

## What is here

* `github_pages_publish` — build the page (doctype/lang/charset/viewport, robots,
  `.nojekyll`), scan text files for secrets and `--forbid` regexes,
  commit under the GitHub noreply address, create a public repository (or
  commit on top of its own), push over HTTPS via the gh credential helper,
  enable Pages, and wait until every file serves its new version.
* `github_pages_status` — read-only summary: whether the repository exists,
  is it public, does this tool's marker sit there, is Pages on and what url.

CLI:

    python -m github_.github_pages publish <directory or file.html> --repo NAME \
        [--title TEXT] [--lang ru] [--index-ok] [--forbid REGEX ...] [--yes]
    python -m github_.github_pages status --repo NAME

⚠ Publishing to a public repository makes the link public forever: everything
that entered the commit is visible to everyone and may have been cached.
Hence the dry run is the default mode, and `--yes` asks for explicit consent.

⚠ Push exactly over HTTPS with the `!gh auth git-credential` helper: SSH on this
machine falls off with "Permission denied (publickey)", and `set -e`-like
confidence checks no exit code — every step is checked, the first failure stops.

⚠ Images are not scanned for secrets: binary png/jpeg hold no lines that
`logging_secret_clean` can clean. Text files (html/css/js/json/svg/txt) are
scanned line by line, and a hit stops publication before a single git call.
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from clacoto_tools.logging_.logging_secret import logging_secret_clean
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# The marker in the repository root: the next run recognizes "its own" Pages repo
# by it and commits on top, and rejects a foreign one to avoid overwriting.
GITHUB_PAGES_MARKER = '.pages-publish'

# How many seconds to wait for Pages to build and start serving 200, and the step.
GITHUB_PAGES_WAIT_TIMEOUT = 180.0
GITHUB_PAGES_POLL_INTERVAL = 5.0

# Images and other binaries: copied, but not scanned for secrets. Everything else
# counts as text: an unknown extension is checked, not skipped in silence.
GITHUB_PAGES_IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico',
                          '.bmp', '.avif', '.woff', '.woff2', '.ttf', '.mp3',
                          '.mp4', '.webm'}

# Typical token shapes that `logging_secret_clean` will not extract itself.
GITHUB_PAGES_SECRET_PATTERNS = (
    re.compile(r'ghp_[A-Za-z0-9]{20,}'),                 # GitHub personal token
    re.compile(r'AKIA[0-9A-Z]{16}'),                     # AWS access key id
    re.compile(r'eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}'),  # JWT (header.…)
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),   # private key
)

# References that are not a local file (not copied into staging).
GITHUB_PAGES_EXTERNAL_REF = re.compile(r'^(?:[a-z][a-z0-9+.-]*:|//|#)', re.IGNORECASE)


class GithubPagesError(RuntimeError):
    """Publication stopped: the dry run cannot be shown, a step failed.

    The message always says **what** and **where** went wrong, but never prints
    """


def github_pages_publish(source, repo_name, title=None, index_ok=False, forbid=(),
                         lang='ru', yes=False, wait_timeout=GITHUB_PAGES_WAIT_TIMEOUT) -> dict:
    """Build an HTML page and publish it as a public GitHub Pages page.

    Search: publish html page publicly, github pages, gitlab pages, public link, page without login, open to other people, share a page, publish html page publicly on github pages gitlab pages, publish html page publicly on github pages

    By default (`yes=False`) it is a **dry run**: nothing is created or
    pushed; the target, the file list with sizes and a reminder that this
    will become public are printed. With `yes=True` — real publication: a git
    repository with the noreply address, a public GitHub repository (or a
    commit on top of its own), HTTPS push, enabling Pages, HTTP 200 per file.

    Args:
        source: the page directory (needs `index.html` or a single
            `*.html`) or a path to one `.html` file.
        repo_name: the repository name without owner (`NAME` in `OWNER/NAME`).
        title: the heading for `<title>` and the commit message; empty — `repo_name`.
        index_ok: True — allow search indexing; otherwise a
            `<meta name="robots" content="noindex,nofollow">`.
        forbid: regular expressions (case-insensitive); a match in any text
            file stops publication before the repository is created.
        lang: the `lang` value of `<html>` when wrapping without doctype; default `ru`.
        yes: False — a dry run; True — a real publication.
        wait_timeout: seconds to wait for Pages to start serving 200.

    Returns:
        dict: `{'dry_run', 'url', 'repo', 'files'}` — the dry run or the result.

    Raises:
        GithubPagesError: source not found, no html entry, a missing or
            escaping reference exists, a secret/`--forbid` hit was found, any
            git/gh/Pages step failed with a nonzero exit code.
    """
    source = Path(source)
    if not source.exists():
        raise GithubPagesError(f'source not found: {source}')

    title = title or repo_name
    stage, files = _pages_stage(source, title, index_ok, lang)
    try:
        _pages_scan(stage, list(forbid))
        owner, email = _pages_identity()
        repo_full = f'{owner}/{repo_name}'
        url = f'https://{owner}.github.io/{repo_name}/'

        if not yes:
            print(_pages_dry_report(url, stage, files))
            return {'dry_run': True, 'url': url, 'repo': repo_full, 'files': files}

        message = f'Publish page "{title}" via github_pages'
        repo_url = f'https://github.com/{repo_full}.git'
        info = _pages_repo_get(repo_full)
        if info is None:
            print(f'creating public repository {repo_full} …')
            _pages_run(['gh', 'repo', 'create', repo_full, '--public'])
            _pages_git_commit(stage, repo_url, owner, email, message)
            _pages_git_push(stage)
        else:
            if info.get('private'):
                raise GithubPagesError(
                    f'repository {repo_full} is not public — refusing (public '
                    f'publication needs --public; delete or rename it)')
            if not _pages_has_marker(repo_full):
                raise GithubPagesError(
                    f'{repo_full} is foreign: no marker {GITHUB_PAGES_MARKER} — '
                    f'this tool did not create it, refusing to overwrite')
            print(f'repository {repo_full} exists — committing on top …')
            _pages_git_commit(stage, repo_url, owner, email, message, existing=True)
            _pages_git_push(stage)

        print('enabling GitHub Pages …')
        _pages_enable(repo_full)
        print(f'waiting for {url} to start serving 200 …')
        _pages_wait_and_verify(url, stage, files, wait_timeout)
        print(f'done, the page is public: {url}')
        return {'dry_run': False, 'url': url, 'repo': repo_full, 'files': files}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def github_pages_status(repo_name) -> dict:
    """Read-only summary of a Pages repo: exists, public, ours, and what url.

    Search: github pages status, is pages enabled, what public url the page has, is my repo behind pages

    Args:
        repo_name: the repository name without owner (`NAME` in `OWNER/NAME`).

    Returns:
        dict: `{'repo', 'exists', 'public', 'marker', 'pages', 'url'}`.

    Raises:
        GithubPagesError: no such repository or the gh request failed.
    """
    owner, _ = _pages_identity()
    repo_full = f'{owner}/{repo_name}'
    info = _pages_repo_get(repo_full)
    if info is None:
        raise GithubPagesError(f'repository {repo_full} does not exist — run github_pages_publish first')

    pages = None
    try:
        pages = _pages_json(['gh', 'api', f'repos/{repo_full}/pages'])
    except GithubPagesError:
        pages = None

    result = {
        'repo': repo_full,
        'exists': True,
        'public': not info.get('private', True),
        'marker': _pages_has_marker(repo_full),
        'pages': bool(pages),
        'url': (pages or {}).get('html_url') or f'https://{owner}.github.io/{repo_name}/',
    }
    print('\n'.join(f'{key}: {value}' for key, value in result.items()))
    return result


def main(argv=None) -> int:
    """CLI entry: `publish` (dry run, or real with `--yes`) and `status`.

    Search: publish a page from the command line, github pages cli publish and status, dry run before publishing a page

    Args:
        argv: the argument list; None — take `sys.argv`.

    Returns:
        int: exit code — 0 success, 1 publication error, 2 wrong subcommand.
    """
    parser = ToolArgumentParser(
        description='Publish a local HTML page on GitHub Pages: a public link '
                    'openable without an account.')
    sub = parser.add_subparsers(dest='cmd')

    publish = sub.add_parser('publish', help='publish the page (dry run by default)')
    publish.add_argument('source', help='the page directory or a path to a .html file')
    publish.add_argument('--repo', required=True, help='repository name without owner (NAME)')
    publish.add_argument('--title', default=None, help='page title (default — the repository name)')
    publish.add_argument('--lang', default='ru', help='lang of <html> when wrapping without doctype (default ru)')
    publish.add_argument('--index-ok', action='store_true',
                         help='allow search indexing (otherwise noindex,nofollow)')
    publish.add_argument('--forbid', action='append', default=[],
                         help='regex of a forbidden word; a match stops publication (repeatable)')
    publish.add_argument('--yes', action='store_true',
                         help='real publication (without it — dry run only, nothing changes)')

    status = sub.add_parser('status', help='read-only summary of the Pages repository')
    status.add_argument('--repo', required=True, help='repository name without owner (NAME)')

    args = parser.parse_args(argv)

    try:
        if args.cmd == 'publish':
            github_pages_publish(args.source, args.repo, title=args.title,
                                 index_ok=args.index_ok, forbid=args.forbid,
                                 lang=args.lang, yes=args.yes)
            return 0
        if args.cmd == 'status':
            github_pages_status(args.repo)
            return 0
    except GithubPagesError as err:
        print(f'stopped: {err}', file=sys.stderr)
        return 1

    parser.print_help()
    return 2


# ── implementation details ──

def _pages_stage(source: Path, title: str, index_ok: bool, lang: str) -> tuple:
    """Build a clean staging directory: only index.html and what it links to.

    Returns `(stage_dir, files)`. Touches nothing on GitHub — this is pure
    local preparation: the html wrapper, a copy of every referenced file,
    `.nojekyll` and the marker. A missing or escaping reference is an error.
    """
    root = source if source.is_dir() else source.parent
    entry = _pages_entry(source)
    _pages_check_target(entry)
    entry_text = entry.read_text(encoding='utf-8', errors='replace')

    planned = {}   # relative path -> absolute source
    missing = []   # references that exist while the file does not
    pending = [entry]
    seen = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        text = current.read_text(encoding='utf-8', errors='replace')
        for ref in _pages_refs(current, text):
            if GITHUB_PAGES_EXTERNAL_REF.match(ref) or not re.split('[#?]', ref)[0].strip():
                continue
            if ref.startswith('/'):
                raise GithubPagesError(
                    f'reference "{ref}" in {current.name} from the site root — on Pages the page '
                    f'sits in a subdirectory, a relative address is needed')
            ref = urllib.parse.unquote(ref)
            rel = _pages_rel(root, current, ref)
            if rel is None:
                raise GithubPagesError(
                    f'reference "{ref}" in {current.name} leaves the page directory — '
                    f'such a file is not copied')
            target = root / rel
            if not target.is_file():
                missing.append(f'{current.name}: {ref}')
                continue
            _pages_check_target(target)
            if not target.resolve().is_relative_to(root.resolve()):
                raise GithubPagesError(f'file "{ref}" lies outside the page directory')
            if target == entry:
                continue
            planned.setdefault(rel, target)
            if target.suffix.lower() in ('.css', '.html', '.htm'):
                pending.append(target)

    if missing:
        raise GithubPagesError('the page links to missing files: '
                               + '; '.join(missing))

    stage = Path(tempfile.mkdtemp(prefix='github_pages_'))
    (stage / 'index.html').write_text(
        _pages_html_final(entry_text, title, lang, index_ok), encoding='utf-8')
    for rel, target in planned.items():
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target, dest)
    (stage / '.nojekyll').write_text('', encoding='utf-8')
    (stage / GITHUB_PAGES_MARKER).write_text(
        json.dumps({'tool': 'github_pages', 'title': title}, ensure_ascii=False),
        encoding='utf-8')

    files = ['index.html', GITHUB_PAGES_MARKER, '.nojekyll'] + sorted(planned)
    return stage, files


def _pages_dry_report(url: str, stage: Path, files: list) -> str:
    """The dry run text: the target, files with sizes, that this becomes public."""
    lines = [
        'DRY RUN — nothing is created and nothing is pushed.',
        'To publish for real, add --yes.',
        '',
        f'Target: {url}',
        'This will become public: anyone can open the page without an account',
        'and the link will travel — public publication is irreversible.',
        '',
        'Files (relative path and size):',
    ]
    for rel in files:
        size = (stage / rel).stat().st_size
        lines.append(f'  {size:>9} bytes  {rel}')
    lines += [
        '',
        'Images and binaries are not scanned for secrets — only text files',
        '(html/css/js/json/svg/txt) are, line by line.',
    ]
    return '\n'.join(lines)


def _pages_html_final(text: str, title: str, lang: str, index_ok: bool) -> str:
    """Final html: a full wrapper without doctype, or robots into an existing head.

    Without doctype we wrap it whole: doctype, `lang`, charset, viewport, title,
    `body{margin:0}` and robots (unless `index_ok`). With doctype — do not break
    the author, only add the robots meta to head if absent and not `index_ok`.
    """
    robots = '' if index_ok else '<meta name="robots" content="noindex,nofollow">'
    if '<!doctype' in text.lower():
        if robots and not re.search(r'name=["\']?robots', text, re.IGNORECASE):
            head = re.search(r'<head[^>]*>', text, re.IGNORECASE)
            if head:
                at = head.end()
                return text[:at] + '\n' + robots + text[at:]
            doctype = re.search(r'<!doctype[^>]*>', text, re.IGNORECASE)
            at = doctype.end() if doctype else 0
            return text[:at] + '\n' + robots + text[at:]
        return text

    body = text if text.strip().startswith('<') else f'<p>{text}</p>'
    return (
        '<!DOCTYPE html>\n'
        f'<html lang="{lang}">\n'
        '<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        + (robots + '\n' if robots else '')
        + ('' if re.search('<title', text, re.IGNORECASE)
           else f'<title>{html.escape(title)}</title>\n') +
        '<style>body{margin:0}</style>\n'
        '</head>\n'
        '<body>\n'
        f'{body}\n'
        '</body>\n'
        '</html>\n'
    )


def _pages_scan(stage: Path, forbid: list) -> None:
    """Scan text files line by line for secrets and `--forbid` regexes.

    A secret or a forbid match raises `GithubPagesError` with the file name and
    line number, **without printing the secret itself**. Images and binaries
    """
    patterns = []
    for raw in forbid:
        try:
            patterns.append((raw, re.compile(raw, re.IGNORECASE)))
        except re.error as err:
            raise GithubPagesError(f'--forbid "{raw}" is an invalid regular expression: {err}')

    for path in sorted(stage.rglob('*')):
        if not path.is_file() or path.suffix.lower() in GITHUB_PAGES_IMAGE_EXT:
            continue
        rel = path.relative_to(stage).as_posix()
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            raise GithubPagesError(
                f'{rel}: does not read as text, cannot be secret-checked — publication stopped')
        for number, line in enumerate(text.splitlines(), start=1):
            secret = logging_secret_clean(line) != line
            token = any(pattern.search(line) for pattern in GITHUB_PAGES_SECRET_PATTERNS)
            if secret or token:
                raise GithubPagesError(
                    f'{rel}:{number}: secret found — publication stopped '
                    f'(the value is not printed)')
            for raw, pattern in patterns:
                if pattern.search(line):
                    raise GithubPagesError(
                        f'{rel}:{number}: matched --forbid "{raw}" — publication stopped')


def _pages_json(cmd: list):
    """Run a gh command and parse its output as JSON; unclear output is an error."""
    try:
        return json.loads(_pages_run(cmd))
    except (GithubPagesError, ValueError) as err:
        raise GithubPagesError(f'{" ".join(cmd)}: unexpected output: {err}')


def _pages_identity() -> tuple:
    """(login, noreply-email) of the current gh account; the email is never real."""
    try:
        user = _pages_json(['gh', 'api', 'user'])
    except GithubPagesError as err:
        raise GithubPagesError(f'cannot read the gh account (login required: gh auth login): {err}')
    login = user.get('login')
    if not login:
        raise GithubPagesError('gh api user returned no login — check gh auth status')
    email = f"{user.get('id')}+{login}@users.noreply.github.com"
    return login, email


def _pages_repo_get(repo_full: str):
    """Repository information, or None if it does not exist (404)."""
    try:
        return _pages_json(['gh', 'api', f'repos/{repo_full}'])
    except GithubPagesError as err:
        if 'HTTP 404' in str(err):
            return None
        raise


def _pages_has_marker(repo_full: str) -> bool:
    """Whether `GITHUB_PAGES_MARKER` sits in the repo root (did this tool create it)."""
    try:
        _pages_run(['gh', 'api', f'repos/{repo_full}/contents/{GITHUB_PAGES_MARKER}'])
        return True
    except GithubPagesError:
        return False


def _pages_git_commit(stage: Path, repo_url: str, owner: str, email: str,
                      message: str, existing: bool = False) -> None:
    """Git repo in staging: init main, noreply author, commit; for existing — on top."""
    _pages_run(['git', '-C', str(stage), 'init', '-b', 'main'])
    _pages_run(['git', '-C', str(stage), 'config', 'user.name', owner])
    _pages_run(['git', '-C', str(stage), 'config', 'user.email', email])
    _pages_run(['git', '-C', str(stage), 'remote', 'add', 'origin', repo_url])
    if existing:
        # Commit on top of the current main: no force push, shared history kept.
        _pages_run(['git', '-C', str(stage), 'fetch', 'origin', 'main'])
        _pages_run(['git', '-C', str(stage), 'reset', '--soft', 'FETCH_HEAD'])
    _pages_run(['git', '-C', str(stage), 'add', '-A'])
    if not _pages_run(['git', '-C', str(stage), 'status', '--porcelain']).strip():
        raise GithubPagesError('the page did not change — nothing to publish')
    _pages_run(['git', '-C', str(stage), 'commit', '-m', message])


def _pages_git_push(stage: Path) -> None:
    """Push over HTTPS via the gh credential helper (SSH falls off on this machine)."""
    _pages_run(['git', '-C', str(stage),
                '-c', 'credential.helper=',
                '-c', 'credential.helper=!gh auth git-credential',
                'push', '-u', 'origin', 'main'])


def _pages_enable(repo_full: str) -> None:
    """Enable Pages from branch main at the root; 409 (already on) is not an error."""
    cmd = ['gh', 'api', '-X', 'POST', f'repos/{repo_full}/pages',
           '-f', 'source[branch]=main', '-f', 'source[path]=/']
    try:
        _pages_run(cmd)
    except GithubPagesError as err:
        if '409' not in str(err) and 'already' not in str(err).lower():
            raise


def _pages_wait_and_verify(url: str, stage: Path, files: list, timeout: float) -> str:
    """Wait until every file serves exactly what was published.

    ⚠ Code 200 is not enough: on an update the old page answers 200 at once, and
    the tool would report "done" about the previous version.
    """
    deadline = time.monotonic() + timeout
    for rel in (f for f in files if not f.startswith('.')):
        want = (stage / rel).read_bytes()
        address = url + urllib.parse.quote(rel)
        while _pages_http_body(address) != want:
            if time.monotonic() > deadline:
                raise GithubPagesError(
                    f'no new version of the file appeared within {timeout:.0f} s: {address}')
            time.sleep(GITHUB_PAGES_POLL_INTERVAL)
    return url


def _pages_entry(source: Path) -> Path:
    """The html entry: the file itself, or index.html in a directory, or the lone *.html."""
    if source.is_file():
        if source.suffix.lower() not in ('.html', '.htm'):
            raise GithubPagesError(f'a .html file or a directory was expected, got: {source}')
        return source
    index = source / 'index.html'
    if index.is_file():
        return index
    htmls = sorted(p for p in source.glob('*.html') if p.is_file())
    htmls += sorted(p for p in source.glob('*.htm') if p.is_file())
    if not htmls:
        raise GithubPagesError(f'directory {source} has neither index.html nor any *.html')
    if len(htmls) > 1:
        raise GithubPagesError(
            f'directory {source} has several html files — name the file or the '
            f'main one index.html: ' + ', '.join(p.name for p in htmls))
    return htmls[0]


def _pages_refs(current: Path, text: str) -> list:
    """The references a file holds: src/href in html, url(...) in css."""
    if current.suffix.lower() == '.css':
        return _pages_css_refs(text)
    collector = _PagesRefCollector()
    collector.feed(text)
    collector.close()
    return collector.refs


def _pages_css_refs(text: str) -> list:
    """The references from `url(...)` in css."""
    return re.findall(r'url\(\s*[\'"]?([^\'")]+)[\'"]?\s*\)', text)


def _pages_rel(root: Path, current: Path, ref: str):
    """Relative posix path from root for ref; None if it leaves the directory."""
    clean = ref.split('#')[0].split('?')[0].strip()
    if not clean:
        return None
    clean = clean.lstrip('/')
    candidate = os.path.normpath(str(current.parent / clean))
    rel = os.path.relpath(candidate, str(root))
    if rel.startswith('..'):
        return None
    return rel.replace(os.sep, '/')


def _pages_check_target(target: Path) -> None:
    """Reject symlinks and names like a key/secret (.env*, *key*, *secret*, *token*)."""
    if target.is_symlink():
        raise GithubPagesError(f'symbolic link is not accepted: {target.name}')
    low = target.name.lower()
    if low.startswith('.env') or any(word in low for word in ('key', 'secret', 'token')):
        raise GithubPagesError(f'file name looks like a key or secret: {target.name}')


def _pages_run(cmd: list) -> str:
    """Run a git/gh command and return stdout; a nonzero exit code is an error.

    ⚠ Every command is checked: `FileNotFoundError` (no gh/git) and a nonzero
    exit code become a `GithubPagesError` with the stderr tail, so publication
    stops at the first failure instead of driving over a fallen step.
    """
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError:
        raise GithubPagesError(f'command not found: {cmd[0]} (install it and retry)')
    except subprocess.CalledProcessError as err:
        tail = (err.stderr or err.stdout or '').strip()[:300]
        raise GithubPagesError(f'{" ".join(cmd)}: {tail}')
    return done.stdout


def _pages_http_body(url: str):
    """The body of a 200 answer past the cache; None — not 200 or no connection."""
    try:
        with urllib.request.urlopen(f'{url}?t={time.time_ns()}', timeout=10) as response:
            return response.read() if response.status == 200 else None
    except OSError:
        return None


class _PagesRefCollector(HTMLParser):
    """Collect all local src/href from html markup (the caller drops external)."""

    def __init__(self):
        super().__init__()
        self.refs = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if not value:
                continue
            if key in ('src', 'href', 'poster'):
                self.refs.append(value)
            elif key == 'srcset':
                self.refs += re.findall(r'(?:^|,\s)\s*([^\s,]\S*)', value)
            elif key == 'style':
                self.refs += _pages_css_refs(value)

    def handle_data(self, data):
        if self.lasttag == 'style':
            self.refs += _pages_css_refs(data)


if __name__ == '__main__':
    sys.exit(main())