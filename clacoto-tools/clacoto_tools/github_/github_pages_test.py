"""Tests for `github_/github_pages.py`: dry run, secrets, forbid, build and git steps.

Network and git/gh are never touched: `_pages_run` and `_pages_wait_and_verify`
are replaced by a fake that logs every call into a list — the tests judge by
it what was done and what was not (no real repository, push, or write call).
"""
import json
import re
import shutil

import pytest

import clacoto_tools.github_.github_pages as gp


def test_dry_run_touches_nothing(tmp_path, monkeypatch, capsys):
    """Dry run: only `gh api user` is read, nothing created and nothing pushed."""
    calls = _fake(monkeypatch)
    result = gp.github_pages_publish(_site(tmp_path), 'demo')

    assert result['dry_run'] is True
    assert result['url'] == 'https://octocat.github.io/demo/'
    assert result['repo'] == 'octocat/demo'
    assert calls == [['gh', 'api', 'user']]  # the only read, not a single write

    out = capsys.readouterr().out
    assert 'DRY RUN' in out
    assert 'https://octocat.github.io/demo/' in out
    assert 'public' in out            # it says this will become public
    assert 'style.css' in out          # the file list with sizes
    assert 'not scanned' in out     # it says images are not checked for secrets


def test_secret_stops_publish(tmp_path, monkeypatch):
    """A secret in html stops before a single git call; file and line named, value not."""
    calls = _fake(monkeypatch)
    root = _site(tmp_path)
    (root / 'index.html').write_text(
        '<h1>Hi</h1>\n<script>var cfg = {"api_key": "supersecret123"};</script>\n',
        encoding='utf-8')

    with pytest.raises(gp.GithubPagesError) as err:
        gp.github_pages_publish(root, 'demo')

    message = str(err.value)
    assert re.search(r'index\.html:\d+: secret found', message)  # file and line are named
    assert 'supersecret123' not in message    # the value itself is not printed
    assert calls == []                        # the secret is checked before gh and git — nothing was called


def test_token_shape_stops_publish(tmp_path, monkeypatch):
    """A `ghp_…` shaped token with no name nearby is still a hit (shapes, not names)."""
    _fake(monkeypatch)
    root = _site(tmp_path)
    (root / 'style.css').write_text('/* ghp_abcdefghijklmnopqrstuvwx */', encoding='utf-8')

    with pytest.raises(gp.GithubPagesError, match='style.css:1'):
        gp.github_pages_publish(root, 'demo')


def test_forbid_stops_publish(tmp_path, monkeypatch):
    """A `--forbid` match (case-insensitive) stops before the repository is created."""
    calls = _fake(monkeypatch)
    root = _site(tmp_path)
    (root / 'index.html').write_text('<p>Report for 2024</p>', encoding='utf-8')

    with pytest.raises(gp.GithubPagesError, match='forbid'):
        gp.github_pages_publish(root, 'demo', forbid=['report'])

    assert calls == []  # not a single call: forbid is checked even before gh


def test_unreferenced_file_not_copied(tmp_path):
    """Staging copies only index.html and what the page links to."""
    stage, files = gp._pages_stage(_site(tmp_path), 'Demo', False, 'ru')
    try:
        assert not (stage / 'extra_unreferenced.txt').exists()  # nothing links to it
        assert (stage / 'index.html').exists()
        assert (stage / 'style.css').exists()                   # href from html
        assert (stage / 'pic.png').exists()                     # src from html
        assert (stage / 'bg.gif').exists()                      # url() inside css
        assert (stage / '.nojekyll').exists()
        assert (stage / gp.GITHUB_PAGES_MARKER).exists()
        assert sorted(files) == sorted(['index.html', 'style.css', 'pic.png', 'bg.gif',
                                        '.nojekyll', gp.GITHUB_PAGES_MARKER])
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def test_missing_referenced_file_errors(tmp_path):
    """A link to a missing file — an error listing what is missing."""
    root = _site(tmp_path)
    (root / 'index.html').write_text('<img src="ghost.png" alt="x">', encoding='utf-8')

    with pytest.raises(gp.GithubPagesError, match='ghost.png'):
        gp.github_pages_publish(root, 'demo')


def test_escaping_and_dangerous_refs_rejected(tmp_path):
    """A link leaving the directory, a symlink and `.env*` — each its own error."""
    root = _site(tmp_path)
    (root / 'index.html').write_text('<img src="../outside.png">', encoding='utf-8')
    with pytest.raises(gp.GithubPagesError, match='leaves the page directory'):
        gp.github_pages_publish(root, 'demo')

    root2 = tmp_path / 'site2'
    root2.mkdir()
    (root2 / 'index.html').write_text('<img src="link.png">', encoding='utf-8')
    (root2 / 'real.png').write_bytes(b'\x89PNG')
    import os
    os.symlink(root2 / 'real.png', root2 / 'link.png')
    with pytest.raises(gp.GithubPagesError, match='symbolic link'):
        gp.github_pages_publish(root2, 'demo')

    root3 = tmp_path / 'site3'
    root3.mkdir()
    (root3 / 'index.html').write_text('<link href=".env.local" as="style">', encoding='utf-8')
    (root3 / '.env.local').write_text('X=1', encoding='utf-8')
    with pytest.raises(gp.GithubPagesError, match='key or secret'):
        gp.github_pages_publish(root3, 'demo')


def test_symlinked_entry_is_rejected(tmp_path):
    """The entry file gets the same target check: a symlinked index.html is refused."""
    root = tmp_path / 'site'
    root.mkdir()
    real = root / 'real.html'
    real.write_text('<h1>Hello</h1>', encoding='utf-8')
    import os
    os.symlink(real, root / 'index.html')

    with pytest.raises(gp.GithubPagesError, match='symbolic link'):
        gp._pages_stage(root, 'Demo', False, 'en')


def test_push_failure_stops_before_pages(tmp_path, monkeypatch):
    """A failed push stops publication before the Pages-enable call."""
    calls = _fake(monkeypatch, push_fails=True)

    with pytest.raises(gp.GithubPagesError):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    assert any('push' in cmd for cmd in calls)                    # push was tried
    assert not any(cmd[:3] == ['gh', 'api', '-X'] for cmd in calls)  # Pages was not enabled


def test_foreign_repo_refused(tmp_path, monkeypatch):
    """An existing foreign repo (no marker) — refusal, no push and no creation."""
    calls = _fake(monkeypatch, repo_exists=True, marker=False)

    with pytest.raises(gp.GithubPagesError, match='is foreign'):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    assert not any('push' in cmd for cmd in calls)
    assert not any(cmd[:2] == ['gh', 'repo'] for cmd in calls)


def test_private_repo_refused(tmp_path, monkeypatch):
    """An existing private repo — refusal: public publication requires public."""
    _fake(monkeypatch, repo_exists=True, private=True, marker=True)

    with pytest.raises(gp.GithubPagesError, match='is not public'):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)


def test_noreply_email_used(tmp_path, monkeypatch):
    """The commit goes under the GitHub noreply address, not the real user email."""
    calls = _fake(monkeypatch)
    gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    emails = [cmd[-1] for cmd in calls
              if len(cmd) > 3 and cmd[1] == '-C' and 'config' in cmd and 'user.email' in cmd]
    assert emails == ['42+octocat@users.noreply.github.com']


def test_own_repo_updated_on_top(tmp_path, monkeypatch):
    """Our repo (marker present) — commit on top: fetch + reset --soft, no force."""
    calls = _fake(monkeypatch, repo_exists=True, marker=True)
    gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    assert any('fetch' in cmd for cmd in calls)
    assert any('reset' in cmd and '--soft' in cmd for cmd in calls)
    assert not any('--force' in cmd for cmd in calls)
    assert not any(cmd[:2] == ['gh', 'repo'] for cmd in calls)  # not re-created


def test_html_wrapped_without_doctype():
    """Without doctype — a wrapper: lang, charset, viewport, robots, title, margin."""
    html = gp._pages_html_final('<h1>Hi</h1>', 'Demo', 'ru', index_ok=False)
    assert html.startswith('<!DOCTYPE html>')
    assert '<html lang="ru">' in html
    assert '<meta charset="utf-8">' in html
    assert 'viewport' in html
    assert 'noindex,nofollow' in html
    assert '<title>Demo</title>' in html
    assert 'body{margin:0}' in html
    assert '<h1>Hi</h1>' in html  # the original content is preserved


def test_html_doctype_variants():
    """With doctype — the author is untouched; robots is added unless --index-ok."""
    wrapped = gp._pages_html_final(
        '<!DOCTYPE html>\n<html><head><title>t</title></head><body>x</body></html>',
        'Demo', 'ru', index_ok=False)
    assert 'noindex,nofollow' in wrapped

    free = gp._pages_html_final(
        '<!DOCTYPE html>\n<html><head><title>t</title></head><body>x</body></html>',
        'Demo', 'ru', index_ok=True)
    assert 'robots' not in free


def test_single_file_entry(tmp_path):
    """A lone html file — the same build, the entry becomes index.html."""
    root = tmp_path / 'one'
    root.mkdir()
    (root / 'page.html').write_text('<link href="a.css">', encoding='utf-8')
    (root / 'a.css').write_text('x{}', encoding='utf-8')

    stage, files = gp._pages_stage(root / 'page.html', 'One', True, 'en')
    try:
        assert (stage / 'index.html').exists()   # the entry is renamed to index.html
        assert (stage / 'a.css').exists()        # the referenced file is copied
        assert 'robots' not in (stage / 'index.html').read_text(encoding='utf-8')
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def test_cli_status_and_publish(tmp_path, monkeypatch, capsys):
    """CLI: publish without --yes — dry run (code 0); status prints the summary."""
    _fake(monkeypatch, repo_exists=True, marker=True)
    assert gp.main(['publish', str(_site(tmp_path)), '--repo', 'demo']) == 0
    out = capsys.readouterr().out
    assert 'DRY RUN' in out

    assert gp.main(['status', '--repo', 'demo']) == 0
    out = capsys.readouterr().out
    assert 'octocat/demo' in out


def test_cli_without_command_returns_2(capsys):
    """Without a subcommand — the hint and exit code 2."""
    assert gp.main([]) == 2
    assert 'publish' in capsys.readouterr().out


def test_unchanged_page_is_not_pushed(tmp_path, monkeypatch):
    """A repeat with no changes — a clear refusal, no empty commit and no push."""
    calls = _fake(monkeypatch, repo_exists=True, marker=True, unchanged=True)
    with pytest.raises(gp.GithubPagesError, match='did not change'):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)
    assert not any('push' in cmd for cmd in calls)


def test_waits_for_new_content_not_just_200(tmp_path, monkeypatch):
    """The old page answers 200 at once — we wait for the new content exactly."""
    (tmp_path / 'index.html').write_bytes(b'new')
    bodies = [b'old', None, b'new']
    monkeypatch.setattr(gp, '_pages_http_body', lambda url: bodies.pop(0))
    monkeypatch.setattr(gp, 'GITHUB_PAGES_POLL_INTERVAL', 0)
    gp._pages_wait_and_verify('https://x/', tmp_path, ['index.html', '.nojekyll'], 5)
    assert bodies == []

    monkeypatch.setattr(gp, '_pages_http_body', lambda url: b'old')
    with pytest.raises(gp.GithubPagesError, match='new version'):
        gp._pages_wait_and_verify('https://x/', tmp_path, ['index.html'], 0)


def test_unreadable_and_unknown_files_do_not_slip_past_scan(tmp_path):
    """An unknown extension is checked; an unreadable file stops publication."""
    root = _site(tmp_path)
    (root / 'index.html').write_text('<a href="notes.cfg">x</a>', encoding='utf-8')
    (root / 'notes.cfg').write_text('ghp_abcdefghijklmnopqrstuvwx', encoding='utf-8')
    with pytest.raises(gp.GithubPagesError, match='notes.cfg:1'):
        gp.github_pages_publish(root, 'demo')

    (root / 'notes.cfg').write_bytes(b'\xff\xfe\x00\x81')
    with pytest.raises(gp.GithubPagesError, match='read as text'):
        gp.github_pages_publish(root, 'demo')


def test_inline_style_srcset_and_poster_are_collected(tmp_path):
    """Images from <style>, srcset and poster ride along too; anchors and ?query do not hinder."""
    root = _site(tmp_path)
    (root / 'index.html').write_text(
        '<style>body{background:url(bg.gif)}</style><a href="#top">x</a><a href="?a=1">y</a>'
        '<img srcset="pic.png 1x, two%20x.png 2x"><video poster="p.jpg"></video>', encoding='utf-8')
    for name in ('two x.png', 'p.jpg'):
        (root / name).write_bytes(b'1')
    stage, files = gp._pages_stage(root, 'Demo', False, 'ru')
    shutil.rmtree(stage, ignore_errors=True)
    assert {'bg.gif', 'pic.png', 'two x.png', 'p.jpg'} <= set(files)


def test_own_title_is_kept():
    """The page title is not doubled; a foreign one is escaped."""
    assert gp._pages_html_final('<title>Mine</title>', 'Demo', 'ru', False).count('<title') == 1
    assert '<title>a&lt;b</title>' in gp._pages_html_final('<p>x</p>', 'a<b', 'ru', False)


def test_gh_failure_is_not_missing_repo(monkeypatch):
    """A network failure is an error, not "the repository does not exist"."""
    def broken(cmd):
        raise gp.GithubPagesError('repos/octocat/demo404: timeout')
    monkeypatch.setattr(gp, '_pages_run', broken)
    with pytest.raises(gp.GithubPagesError):
        gp._pages_repo_get('octocat/demo404')


def _site(tmp_path):
    """The page directory: index.html + style.css + two images + one extra file."""
    root = tmp_path / 'site'
    root.mkdir()
    (root / 'index.html').write_text(
        '<h1>Hello</h1>\n'
        '<link rel="stylesheet" href="style.css">\n'
        '<img src="pic.png" alt="x">\n', encoding='utf-8')
    (root / 'style.css').write_text('body { background: url(bg.gif); }', encoding='utf-8')
    (root / 'pic.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * 20)
    (root / 'bg.gif').write_bytes(b'GIF89a' + b'0' * 20)
    (root / 'extra_unreferenced.txt').write_text('nobody links to this file', encoding='utf-8')
    return root


def _fake(monkeypatch, repo_exists=False, private=False, marker=False, push_fails=False,
          unchanged=False):
    """Replace `_pages_run`/`_pages_wait_and_verify` with a fake logging calls into `calls`."""
    calls = []

    def run(cmd):
        calls.append(list(cmd))
        if cmd[:3] == ['gh', 'api', 'user']:
            return json.dumps({'id': 42, 'login': 'octocat'})
        if cmd[:2] == ['gh', 'repo']:
            return ''
        if cmd[:2] == ['gh', 'api']:
            spot = cmd[2]
            if spot == 'repos/octocat/demo/contents/' + gp.GITHUB_PAGES_MARKER:
                if marker:
                    return json.dumps({'name': gp.GITHUB_PAGES_MARKER})
                raise gp.GithubPagesError('gh: Not Found (HTTP 404)')
            if spot == 'repos/octocat/demo':
                if repo_exists:
                    return json.dumps({'private': private})
                raise gp.GithubPagesError('gh: Not Found (HTTP 404)')
            return ''
        if 'status' in cmd:
            return '' if unchanged else 'A  index.html\n'
        if 'push' in cmd and push_fails:
            raise gp.GithubPagesError('push: remote rejected')
        return ''

    monkeypatch.setattr(gp, '_pages_run', run)
    monkeypatch.setattr(gp, '_pages_wait_and_verify', lambda *args: None)
    return calls
