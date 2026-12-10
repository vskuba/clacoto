"""Тесты `github_/github_pages.py`: пробный прогон, секреты, forbid, сборка и git-шаги.

Сеть и git/gh не дёргаются вовсе: `_pages_run` и `_pages_wait_and_verify` подменяются
фейком, который пишет каждый вызов в список — по нему тесты и судят, что сделано
и чего не сделано (ни одного реального репозитория, пуша и вызова записи GitHub).
"""
import json
import re
import shutil

import pytest

import github_.github_pages as gp


def test_dry_run_touches_nothing(tmp_path, monkeypatch, capsys):
    """Пробный прогон: только чтение `gh api user`, ничего не создано и не запушено."""
    calls = _fake(monkeypatch)
    result = gp.github_pages_publish(_site(tmp_path), 'demo')

    assert result['dry_run'] is True
    assert result['url'] == 'https://vasyl.github.io/demo/'
    assert result['repo'] == 'vasyl/demo'
    assert calls == [['gh', 'api', 'user']]  # единственное чтение, ни одной записи

    out = capsys.readouterr().out
    assert 'ПРОБНЫЙ ПРОГОН' in out
    assert 'https://vasyl.github.io/demo/' in out
    assert 'публичн' in out            # сказано, что станет публичным
    assert 'style.css' in out          # список файлов с размерами
    assert 'не сканируются' in out     # сказано, что картинки на секреты не смотрят


def test_secret_stops_publish(tmp_path, monkeypatch):
    """Секрет в html — остановка до единого git-вызова; имя файла и строка названы, значение нет."""
    calls = _fake(monkeypatch)
    root = _site(tmp_path)
    (root / 'index.html').write_text(
        '<h1>Hi</h1>\n<script>var cfg = {"api_key": "supersecret123"};</script>\n',
        encoding='utf-8')

    with pytest.raises(gp.GithubPagesError) as err:
        gp.github_pages_publish(root, 'demo')

    message = str(err.value)
    assert re.search(r'index\.html:\d+: найден секрет', message)  # файл и строка названы
    assert 'supersecret123' not in message    # само значение не напечатано
    assert calls == []                        # секрет проверяется до gh и git — ничего не вызвано


def test_token_shape_stops_publish(tmp_path, monkeypatch):
    """Токен в форме `ghp_…` без имени рядом — всё равно находка (формы, а не имена)."""
    _fake(monkeypatch)
    root = _site(tmp_path)
    (root / 'style.css').write_text('/* ghp_abcdefghijklmnopqrstuvwx */', encoding='utf-8')

    with pytest.raises(gp.GithubPagesError, match='style.css:1'):
        gp.github_pages_publish(root, 'demo')


def test_forbid_stops_publish(tmp_path, monkeypatch):
    """Совпадение с `--forbid` (регистронезависимо) — остановка до создания репозитория."""
    calls = _fake(monkeypatch)
    root = _site(tmp_path)
    (root / 'index.html').write_text('<p>Отчёт за 2024 год</p>', encoding='utf-8')

    with pytest.raises(gp.GithubPagesError, match='forbid'):
        gp.github_pages_publish(root, 'demo', forbid=['отчёт'])

    assert calls == []  # ни одного вызова: forbid проверяется ещё до gh


def test_unreferenced_file_not_copied(tmp_path):
    """В staging копируются только index.html и то, на что страница ссылается."""
    stage, files = gp._pages_stage(_site(tmp_path), 'Demo', False, 'ru')
    try:
        assert not (stage / 'extra_unreferenced.txt').exists()  # ни на что не ссылается
        assert (stage / 'index.html').exists()
        assert (stage / 'style.css').exists()                   # href из html
        assert (stage / 'pic.png').exists()                     # src из html
        assert (stage / 'bg.gif').exists()                      # url() внутри css
        assert (stage / '.nojekyll').exists()
        assert (stage / gp.GITHUB_PAGES_MARKER).exists()
        assert sorted(files) == sorted(['index.html', 'style.css', 'pic.png', 'bg.gif',
                                        '.nojekyll', gp.GITHUB_PAGES_MARKER])
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def test_missing_referenced_file_errors(tmp_path):
    """Ссылка на отсутствующий файл — ошибка со списком недостающего."""
    root = _site(tmp_path)
    (root / 'index.html').write_text('<img src="ghost.png" alt="x">', encoding='utf-8')

    with pytest.raises(gp.GithubPagesError, match='ghost.png'):
        gp.github_pages_publish(root, 'demo')


def test_escaping_and_dangerous_refs_rejected(tmp_path):
    """Ссылка, уходящая из каталога, симлинк и `.env*` — каждая своя ошибка."""
    root = _site(tmp_path)
    (root / 'index.html').write_text('<img src="../outside.png">', encoding='utf-8')
    with pytest.raises(gp.GithubPagesError, match='уходит из каталога'):
        gp.github_pages_publish(root, 'demo')

    root2 = tmp_path / 'site2'
    root2.mkdir()
    (root2 / 'index.html').write_text('<img src="link.png">', encoding='utf-8')
    (root2 / 'real.png').write_bytes(b'\x89PNG')
    import os
    os.symlink(root2 / 'real.png', root2 / 'link.png')
    with pytest.raises(gp.GithubPagesError, match='символическая ссылка'):
        gp.github_pages_publish(root2, 'demo')

    root3 = tmp_path / 'site3'
    root3.mkdir()
    (root3 / 'index.html').write_text('<link href=".env.local" as="style">', encoding='utf-8')
    (root3 / '.env.local').write_text('X=1', encoding='utf-8')
    with pytest.raises(gp.GithubPagesError, match='ключ или секрет'):
        gp.github_pages_publish(root3, 'demo')


def test_push_failure_stops_before_pages(tmp_path, monkeypatch):
    """Неудачный push — публикация встаёт до вызова включения Pages."""
    calls = _fake(monkeypatch, push_fails=True)

    with pytest.raises(gp.GithubPagesError):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    assert any('push' in cmd for cmd in calls)                    # push пробовали
    assert not any(cmd[:3] == ['gh', 'api', '-X'] for cmd in calls)  # Pages не включали


def test_foreign_repo_refused(tmp_path, monkeypatch):
    """Существующий чужой репозиторий (без метки) — отказ, без push и без создания."""
    calls = _fake(monkeypatch, repo_exists=True, marker=False)

    with pytest.raises(gp.GithubPagesError, match='чужой'):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    assert not any('push' in cmd for cmd in calls)
    assert not any(cmd[:2] == ['gh', 'repo'] for cmd in calls)


def test_private_repo_refused(tmp_path, monkeypatch):
    """Существующий приватный репозиторий — отказ: публичная публикация требует public."""
    _fake(monkeypatch, repo_exists=True, private=True, marker=True)

    with pytest.raises(gp.GithubPagesError, match='не публичный'):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)


def test_noreply_email_used(tmp_path, monkeypatch):
    """Коммит идёт под noreply-адресом GitHub, а не под настоящим email пользователя."""
    calls = _fake(monkeypatch)
    gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    emails = [cmd[-1] for cmd in calls
              if len(cmd) > 3 and cmd[1] == '-C' and 'config' in cmd and 'user.email' in cmd]
    assert emails == ['42+vasyl@users.noreply.github.com']


def test_own_repo_updated_on_top(tmp_path, monkeypatch):
    """Свой репозиторий (есть метка) — докоммит поверх: fetch + reset --soft, без force."""
    calls = _fake(monkeypatch, repo_exists=True, marker=True)
    gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)

    assert any('fetch' in cmd for cmd in calls)
    assert any('reset' in cmd and '--soft' in cmd for cmd in calls)
    assert not any('--force' in cmd for cmd in calls)
    assert not any(cmd[:2] == ['gh', 'repo'] for cmd in calls)  # не создавали заново


def test_html_wrapped_without_doctype():
    """Без doctype — обёртка: lang, charset, viewport, robots, title, margin."""
    html = gp._pages_html_final('<h1>Hi</h1>', 'Demo', 'ru', index_ok=False)
    assert html.startswith('<!DOCTYPE html>')
    assert '<html lang="ru">' in html
    assert '<meta charset="utf-8">' in html
    assert 'viewport' in html
    assert 'noindex,nofollow' in html
    assert '<title>Demo</title>' in html
    assert 'body{margin:0}' in html
    assert '<h1>Hi</h1>' in html  # исходное содержимое сохранено


def test_html_doctype_variants():
    """С doctype — не трогаем автора; robots добавляется, если не --index-ok."""
    wrapped = gp._pages_html_final(
        '<!DOCTYPE html>\n<html><head><title>t</title></head><body>x</body></html>',
        'Demo', 'ru', index_ok=False)
    assert 'noindex,nofollow' in wrapped

    free = gp._pages_html_final(
        '<!DOCTYPE html>\n<html><head><title>t</title></head><body>x</body></html>',
        'Demo', 'ru', index_ok=True)
    assert 'robots' not in free


def test_single_file_entry(tmp_path):
    """Один html-файл без каталога index.html — тот же сбор, вход становится index.html."""
    root = tmp_path / 'one'
    root.mkdir()
    (root / 'page.html').write_text('<link href="a.css">', encoding='utf-8')
    (root / 'a.css').write_text('x{}', encoding='utf-8')

    stage, files = gp._pages_stage(root / 'page.html', 'One', True, 'en')
    try:
        assert (stage / 'index.html').exists()   # вход переименован в index.html
        assert (stage / 'a.css').exists()        # ссылочный файл скопирован
        assert 'robots' not in (stage / 'index.html').read_text(encoding='utf-8')
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def test_cli_status_and_publish(tmp_path, monkeypatch, capsys):
    """CLI: publish без --yes — пробный прогон (код 0); status печатает сводку."""
    _fake(monkeypatch, repo_exists=True, marker=True)
    assert gp.main(['publish', str(_site(tmp_path)), '--repo', 'demo']) == 0
    out = capsys.readouterr().out
    assert 'ПРОБНЫЙ ПРОГОН' in out

    assert gp.main(['status', '--repo', 'demo']) == 0
    out = capsys.readouterr().out
    assert 'vasyl/demo' in out


def test_cli_without_command_returns_2(capsys):
    """Без подкоманды — подсказка и код возврата 2."""
    assert gp.main([]) == 2
    assert 'publish' in capsys.readouterr().out


def test_unchanged_page_is_not_pushed(tmp_path, monkeypatch):
    """Повтор без изменений — внятный отказ, без пустого коммита и push."""
    calls = _fake(monkeypatch, repo_exists=True, marker=True, unchanged=True)
    with pytest.raises(gp.GithubPagesError, match='не изменилась'):
        gp.github_pages_publish(_site(tmp_path), 'demo', yes=True)
    assert not any('push' in cmd for cmd in calls)


def test_waits_for_new_content_not_just_200(tmp_path, monkeypatch):
    """Старая страница отвечает 200 сразу — ждём именно новое содержимое."""
    (tmp_path / 'index.html').write_bytes(b'new')
    bodies = [b'old', None, b'new']
    monkeypatch.setattr(gp, '_pages_http_body', lambda url: bodies.pop(0))
    monkeypatch.setattr(gp, 'GITHUB_PAGES_POLL_INTERVAL', 0)
    gp._pages_wait_and_verify('https://x/', tmp_path, ['index.html', '.nojekyll'], 5)
    assert bodies == []

    monkeypatch.setattr(gp, '_pages_http_body', lambda url: b'old')
    with pytest.raises(gp.GithubPagesError, match='новая версия'):
        gp._pages_wait_and_verify('https://x/', tmp_path, ['index.html'], 0)


def test_unreadable_and_unknown_files_do_not_slip_past_scan(tmp_path):
    """Незнакомое расширение проверяется, нечитаемый файл останавливает публикацию."""
    root = _site(tmp_path)
    (root / 'index.html').write_text('<a href="notes.cfg">x</a>', encoding='utf-8')
    (root / 'notes.cfg').write_text('ghp_abcdefghijklmnopqrstuvwx', encoding='utf-8')
    with pytest.raises(gp.GithubPagesError, match='notes.cfg:1'):
        gp.github_pages_publish(root, 'demo')

    (root / 'notes.cfg').write_bytes(b'\xff\xfe\x00\x81')
    with pytest.raises(gp.GithubPagesError, match='не читается'):
        gp.github_pages_publish(root, 'demo')


def test_inline_style_srcset_and_poster_are_collected(tmp_path):
    """Картинки из <style>, srcset и poster тоже едут на страницу; якоря и ?query не мешают."""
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
    """Заголовок самой страницы не задваивается, чужой — экранируется."""
    assert gp._pages_html_final('<title>Моё</title>', 'Demo', 'ru', False).count('<title') == 1
    assert '<title>a&lt;b</title>' in gp._pages_html_final('<p>x</p>', 'a<b', 'ru', False)


def test_gh_failure_is_not_missing_repo(monkeypatch):
    """Сбой сети — ошибка, а не «репозитория нет»."""
    def broken(cmd):
        raise gp.GithubPagesError('repos/vasyl/demo404: timeout')
    monkeypatch.setattr(gp, '_pages_run', broken)
    with pytest.raises(gp.GithubPagesError):
        gp._pages_repo_get('vasyl/demo404')


def _site(tmp_path):
    """Каталог страницы: index.html + style.css + две картинки + лишний файл."""
    root = tmp_path / 'site'
    root.mkdir()
    (root / 'index.html').write_text(
        '<h1>Привет</h1>\n'
        '<link rel="stylesheet" href="style.css">\n'
        '<img src="pic.png" alt="x">\n', encoding='utf-8')
    (root / 'style.css').write_text('body { background: url(bg.gif); }', encoding='utf-8')
    (root / 'pic.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * 20)
    (root / 'bg.gif').write_bytes(b'GIF89a' + b'0' * 20)
    (root / 'extra_unreferenced.txt').write_text('никто на этот файл не ссылается', encoding='utf-8')
    return root


def _fake(monkeypatch, repo_exists=False, private=False, marker=False, push_fails=False,
          unchanged=False):
    """Подменить `_pages_run`/`_pages_wait_and_verify` фейком, пишущим вызовы в `calls`."""
    calls = []

    def run(cmd):
        calls.append(list(cmd))
        if cmd[:3] == ['gh', 'api', 'user']:
            return json.dumps({'id': 42, 'login': 'vasyl'})
        if cmd[:2] == ['gh', 'repo']:
            return ''
        if cmd[:2] == ['gh', 'api']:
            spot = cmd[2]
            if spot == 'repos/vasyl/demo/contents/' + gp.GITHUB_PAGES_MARKER:
                if marker:
                    return json.dumps({'name': gp.GITHUB_PAGES_MARKER})
                raise gp.GithubPagesError('gh: Not Found (HTTP 404)')
            if spot == 'repos/vasyl/demo':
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
