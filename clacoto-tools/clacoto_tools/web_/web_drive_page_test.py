"""Tests of the page shell `web_drive_page`: login, markup, start — offline.

`web_drive_eval` is intercepted at the entrance: we look at what JS script the run was
assembled from and from what start URL. The account from `.env` is substituted — real
environment files are not read.
"""
import json

from clacoto_tools.web_ import web_drive_page


def test_login_credentials_read_at_call_time(monkeypatch):
    """The password is taken from config at call time and lands in the login body as JSON."""
    calls = _capture(monkeypatch)
    web_drive_page.web_drive_page('https://panel.example.com/admin', 'return 1')
    src, script, kw = calls[0]
    assert '"username": "admin"' in script and '"password": "s3cret"' in script
    assert script.count('method: \'POST\'') == 1


def test_start_page_is_login_endpoint_under_account(monkeypatch):
    """The browser is seated on the login handler, not on the target: a redirect without a session is a trap."""
    calls = _capture(monkeypatch)
    web_drive_page.web_drive_page('https://panel.example.com/admin/users?q=1', 'return 1')
    src, script, kw = calls[0]
    assert src == 'https://panel.example.com/auth/login'
    assert script.count(json.dumps('https://panel.example.com/admin/users?q=1',
                                   ensure_ascii=False)) == 1
    assert kw['size'] == (1080, 2400)


def test_login_false_skips_auth_and_starts_on_target(monkeypatch):
    """A page without a login (login=False): no POST at all, the start page is the target itself."""
    calls = _capture(monkeypatch)
    web_drive_page.web_drive_page('https://pub.example/page', 'return 1', login=False)
    src, script, kw = calls[0]
    assert src == 'https://pub.example/page'
    assert 'method: \'POST\'' not in script


def test_explicit_login_dict_overrides_env(monkeypatch):
    """A passed account lives its own life: env is not polled, the login url comes from the dict."""
    calls = _capture(monkeypatch, creds={})
    web_drive_page.web_drive_page(
        'https://panel.example.com/admin', 'return 1',
        login={'username': 'u2', 'password': 'p2', 'url': '/login'})
    src, script, kw = calls[0]
    assert '"username": "u2"' in script and '"url": "/login"' not in script
    assert "'/login'" in script or '"/login"' in script  # the login address inside the fetch
    assert src == 'https://panel.example.com/auth/login'  # the start — by login_url


def test_explicit_init_skips_autodetect_scan(monkeypatch):
    """`init` is given — the module and the argument are spelled out, autodetect by the markup is absent."""
    calls = _capture(monkeypatch)
    web_drive_page.web_drive_page(
        'https://panel.example/admin', 'return 1',
        init={'file': '/static/js/page.js', 'name': 'initPage', 'argument': 7})
    src, script, kw = calls[0]
    assert 'const src = "/static/js/page.js", nm = "initPage", ia = 7;' in script
    assert 'matchAll' not in script


def test_init_without_argument_is_undefined(monkeypatch):
    """The argument was not passed — init is called with undefined, not with null and not with ''."""
    calls = _capture(monkeypatch)
    web_drive_page.web_drive_page(
        'https://panel.example/admin', 'return 1',
        init={'file': '/a.js', 'name': 'boot'})
    assert 'ia = undefined;' in calls[0][1]


def test_autodetect_scan_used_when_init_absent(monkeypatch):
    """Without init the fallback autodetect lives in the script (a regex over the page's imports)."""
    calls = _capture(monkeypatch)
    web_drive_page.web_drive_page('https://panel.example/admin', 'return 1')
    assert 'import\\s*\\{([^}]+)' in calls[0][1]


def test_user_script_is_appended_after_boot(monkeypatch):
    """The script's body travels verbatim after the shell: the last piece is it."""
    calls = _capture(monkeypatch)
    body = 'return document.title;'
    web_drive_page.web_drive_page('https://panel.example/admin', body)
    assert calls[0][1].endswith(body)


def _capture(monkeypatch, creds=None):
    """Catches web_drive_eval's arguments; config_get yields a test account."""
    calls = []
    monkeypatch.setattr(web_drive_page, 'web_drive_eval',
                        lambda src, script, **kw: calls.append((src, script, kw)))
    env = creds or {'ADMIN_USERNAME': 'admin', 'ADMIN_PASSWORD': 's3cret'}
    monkeypatch.setattr(web_drive_page, 'config_get',
                        lambda key, default='': env.get(key, default))
    return calls
