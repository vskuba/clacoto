"""Опубликовать локальную HTML-страницу как публичную страницу GitHub Pages.

Страница живёт у автора (папка с html и картинками), а гость открывает ссылку
`https://OWNER.github.io/NAME/` — без аккаунта, без входа, с телефона. Публичная
публикация необратима в том смысле, что ссылка уже разойлась: поэтому по умолчанию
инструмент показывает **пробный прогон** (dry run) — цель, список файлов, размеры —
и ничего не создаёт, пока явнно не сказано `--yes`.

## Что здесь есть

* `github_pages_publish` — собрать страницу (doctype/lang/charset/viewport, robots,
  `.nojekyll`), отсканировать текстовые файлы на секреты и `--forbid`-регулярки,
  закоммитить под noreply-адресом GitHub, создать публичный репозиторий (или
  докоммитить поверх своего), запушить по HTTPS через gh-креденшал, включить Pages
  и дождаться, пока каждый файл отдастся новой версией.
* `github_pages_status` — сводка только для чтения: есть ли репозиторий,
  публичный ли, стоит ли метка этого инструмента, включён ли Pages и какой url.

CLI:

    python -m github_.github_pages publish <каталог или файл.html> --repo NAME \
        [--title TEXT] [--lang ru] [--index-ok] [--forbid REGEX ...] [--yes]
    python -m github_.github_pages status --repo NAME

⚠ Публикация в публичный репозиторий — ссылка становится публичной навсегда:
всё, что попало в коммит, видно каждому и могло бы быть закешировано. Поэтому
пробный прогон — режим по умолчанию, а `--yes` просит явного согласия.

⚠ Push именно по HTTPS с хелпером `!gh auth git-credential`: SSH на этой машине
отваливается с «Permission denied (publickey)», а `set -e`-подобная уверенность не
проверяет код возврата — каждый шаг проверяется, первая неудача останавливает.

⚠ Картинки на секреты не сканируются: в бинарных png/jpeg нет строк, которые
умеет чистить `logging_secret_clean`. Текстовые файлы (html/css/js/json/svg/txt)
сканируются построчно, и находка останавливает публикацию до единого вызова git.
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

from logging_.logging_secret import logging_secret_clean
from tool_.tool_cli import ToolArgumentParser

# Метка в корне репозитория: по ней следующий запуск узнаёт «свой» Pages-репозиторий
# и докоммитит поверх, а чужой репозиторий отвергнет, чтобы не перезаписать чужое.
GITHUB_PAGES_MARKER = '.pages-publish'

# Сколько секунд ждём, пока Pages соберётся и начнёт отдавать 200, и с каким шагом.
GITHUB_PAGES_WAIT_TIMEOUT = 180.0
GITHUB_PAGES_POLL_INTERVAL = 5.0

# Картинки и прочие бинарники: копируются, но на секреты не сканируются. Всё остальное
# считается текстом: незнакомое расширение проверяется, а не проскакивает молча.
GITHUB_PAGES_IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico',
                          '.bmp', '.avif', '.woff', '.woff2', '.ttf', '.mp3',
                          '.mp4', '.webm'}

# Типичные формы токенов, которые `logging_secret_clean` не вычленит сам.
GITHUB_PAGES_SECRET_PATTERNS = (
    re.compile(r'ghp_[A-Za-z0-9]{20,}'),                 # GitHub personal token
    re.compile(r'AKIA[0-9A-Z]{16}'),                     # AWS access key id
    re.compile(r'eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}'),  # JWT (header.…)
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),   # закрытый ключ
)

# Ссылки, которые не являются локальным файлом (в staging не копируются).
GITHUB_PAGES_EXTERNAL_REF = re.compile(r'^(?:[a-z][a-z0-9+.-]*:|//|#)', re.IGNORECASE)


class GithubPagesError(RuntimeError):
    """Публикация остановлена: пробный прогон нельзя показать, шаг не удался.

    Сообщение всегда говорит, **что** и **где** не так, но не печатает сам секрет.
    """


def github_pages_publish(source, repo_name, title=None, index_ok=False, forbid=(),
                         lang='ru', yes=False, wait_timeout=GITHUB_PAGES_WAIT_TIMEOUT) -> dict:
    """Собрать HTML-страницу и выложить её публичной страницей GitHub Pages.

    Ищут словами: опубликовать html страницу публично; github pages; gitlab pages; публичная ссылка; страница без входа; открыть другим людям; поделиться страницей.

    По умолчанию (`yes=False`) — **пробный прогон**: ничего не создаётся и не
    пушится, печатаются цель, список файлов с размерами и напоминание, что это
    станет публичным. С `yes=True` — настоящая публикация: git-репозиторий с
    noreply-адресом, публичный репозиторий на GitHub (или докоммит поверх своего),
    push по HTTPS, включение Pages и ожидание HTTP 200 у каждого файла.

    Args:
        source: каталог со страницей (нужен `index.html` либо единственный
            `*.html`) или путь к одному `.html`-файлу.
        repo_name: имя репозитория без владельца (`NAME` в `OWNER/NAME`).
        title: заголовок для `<title>` и сообщения коммита; пусто — `repo_name`.
        index_ok: True — разрешить индексацию поисковикам; иначе ставится
            `<meta name="robots" content="noindex,nofollow">`.
        forbid: регулярные выражения (регистронезависимо); совпадение в любом
            текстовом файле останавливает публикацию до создания репозитория.
        lang: значение `lang` у `<html>` при обёртке без doctype; по умолчанию `ru`.
        yes: False — пробный прогон; True — настоящая публикация.
        wait_timeout: сколько секунд ждать, пока Pages начнёт отдавать 200.

    Returns:
        dict: `{'dry_run', 'url', 'repo', 'files'}` — пробный прогон или итог.

    Raises:
        GithubPagesError: исходник не найден, нет html-входа, есть отсутствующий
            или сбегающий из каталога адрес, найден секрет/`--forbid`-hit, любой
            шаг git/gh/Pages упал с ненулевым кодом возврата.
    """
    source = Path(source)
    if not source.exists():
        raise GithubPagesError(f'источник не найден: {source}')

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

        message = f'Публикация страницы «{title}» через github_pages'
        repo_url = f'https://github.com/{repo_full}.git'
        info = _pages_repo_get(repo_full)
        if info is None:
            print(f'создаю публичный репозиторий {repo_full} …')
            _pages_run(['gh', 'repo', 'create', repo_full, '--public'])
            _pages_git_commit(stage, repo_url, owner, email, message)
            _pages_git_push(stage)
        else:
            if info.get('private'):
                raise GithubPagesError(
                    f'репозиторий {repo_full} не публичный — отказ (публичная '
                    f'публикация требует --public; удалите или переименейте его)')
            if not _pages_has_marker(repo_full):
                raise GithubPagesError(
                    f'{repo_full} чужой: нет метки {GITHUB_PAGES_MARKER} — этот '
                    f'инструмент его не создавал, отказываюсь перезаписывать')
            print(f'репозиторий {repo_full} уже есть — докоммичу поверх …')
            _pages_git_commit(stage, repo_url, owner, email, message, existing=True)
            _pages_git_push(stage)

        print('включаю GitHub Pages …')
        _pages_enable(repo_full)
        print(f'жду, пока {url} начнёт отдавать 200 …')
        _pages_wait_and_verify(url, stage, files, wait_timeout)
        print(f'готово, страница публична: {url}')
        return {'dry_run': False, 'url': url, 'repo': repo_full, 'files': files}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def github_pages_status(repo_name) -> dict:
    """Сводка только для чтения о Pages-репозитории: есть ли, публичный ли, свой ли, какой url.

    Ищут словами: статус github pages; включён ли pages; какой публичный url у
    страницы; мой ли репозиторий под pages.

    Args:
        repo_name: имя репозитория без владельца (`NAME` в `OWNER/NAME`).

    Returns:
        dict: `{'repo', 'exists', 'public', 'marker', 'pages', 'url'}`.

    Raises:
        GithubPagesError: репозитория нет или gh-запрос упал.
    """
    owner, _ = _pages_identity()
    repo_full = f'{owner}/{repo_name}'
    info = _pages_repo_get(repo_full)
    if info is None:
        raise GithubPagesError(f'репозитория {repo_full} нет — сначала github_pages_publish')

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
    """CLI-вход: `publish` (пробный прогон либо с `--yes`) и `status`.

    Args:
        argv: список аргументов; None — взять из `sys.argv`.

    Returns:
        int: код возврата — 0 успех, 1 ошибка публикации, 2 не та подкоманда.
    """
    parser = ToolArgumentParser(
        description='Публикация локальной HTML-страницы на GitHub Pages: публичная '
                    'ссылка, открываемая без аккаунта.')
    sub = parser.add_subparsers(dest='cmd')

    publish = sub.add_parser('publish', help='опубликовать страницу (по умолчанию — пробный прогон)')
    publish.add_argument('source', help='каталог со страницей или путь к .html-файлу')
    publish.add_argument('--repo', required=True, help='имя репозитория без владельца (NAME)')
    publish.add_argument('--title', default=None, help='заголовок страницы (по умолчанию — имя репозитория)')
    publish.add_argument('--lang', default='ru', help='lang у <html> при обёртке без doctype (по умолчанию ru)')
    publish.add_argument('--index-ok', action='store_true',
                         help='разрешить индексацию поисковикам (иначе noindex,nofollow)')
    publish.add_argument('--forbid', action='append', default=[],
                         help='регулярка запрещённого слова; совпадение останавливает публикацию (можно несколько)')
    publish.add_argument('--yes', action='store_true',
                         help='настоящая публикация (без него — только пробный прогон, ничего не меняется)')

    status = sub.add_parser('status', help='read-only сводка о Pages-репозитории')
    status.add_argument('--repo', required=True, help='имя репозитория без владельца (NAME)')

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
        print(f'остановлено: {err}', file=sys.stderr)
        return 1

    parser.print_help()
    return 2


# ── детали реализации ──

def _pages_stage(source: Path, title: str, index_ok: bool, lang: str) -> tuple:
    """Собрать чистый staging-каталог: только index.html и то, на что он ссылается.

    Возвращает `(stage_dir, files)`. Ничего не трогает на GitHub — это чистая
    локальная подготовка: обёртка html, копия всех ссылочных файлов, `.nojekyll`
    и метка. Отсутствующий или сбегающий из каталога адрес — ошибка.
    """
    root = source if source.is_dir() else source.parent
    entry = _pages_entry(source)
    entry_text = entry.read_text(encoding='utf-8', errors='replace')

    planned = {}   # относительный путь -> абсолютный исходник
    missing = []   # адреса, на которые ссылка есть, а файла нет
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
                    f'ссылка «{ref}» в {current.name} от корня сайта — на Pages страница лежит '
                    f'в подкаталоге, нужен относительный адрес')
            ref = urllib.parse.unquote(ref)
            rel = _pages_rel(root, current, ref)
            if rel is None:
                raise GithubPagesError(
                    f'ссылка «{ref}» в {current.name} уходит из каталога страницы — '
                    f'такой файл не копируется')
            target = root / rel
            if not target.is_file():
                missing.append(f'{current.name}: {ref}')
                continue
            _pages_check_target(target)
            if not target.resolve().is_relative_to(root.resolve()):
                raise GithubPagesError(f'файл «{ref}» лежит вне каталога страницы')
            if target == entry:
                continue
            planned.setdefault(rel, target)
            if target.suffix.lower() in ('.css', '.html', '.htm'):
                pending.append(target)

    if missing:
        raise GithubPagesError('страница ссылается на отсутствующие файлы: '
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
    """Текст пробного прогона: цель, файлы с размерами, что это станет публичным."""
    lines = [
        'ПРОБНЫЙ ПРОГОН (dry run) — ничего не создаётся и не пушится.',
        'Чтобы опубликовать по-настоящему, добавьте --yes.',
        '',
        f'Цель: {url}',
        'Это станет публичным: страницу откроет любой человек без аккаунта,',
        'и ссылка разойдётся — публичная публикация необратима.',
        '',
        'Файлы (относительный путь и размер):',
    ]
    for rel in files:
        size = (stage / rel).stat().st_size
        lines.append(f'  {size:>9} байт  {rel}')
    lines += [
        '',
        'Картинки и бинарники на секреты не сканируются — проверяются только',
        'текстовые файлы (html/css/js/json/svg/txt) построчно.',
    ]
    return '\n'.join(lines)


def _pages_html_final(text: str, title: str, lang: str, index_ok: bool) -> str:
    """Итоговый html: обёртка без doctype либо вставка robots в готовый head.

    Без doctype оборачиваем целиком: doctype, `lang`, charset, viewport, title,
    `body{margin:0}` и robots (если не `index_ok`). С doctype — не ломаем автора,
    а лишь добавляем robots-мету в head, если её нет и не `index_ok`.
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
    """Построчно отсканировать текстовые файлы на секреты и `--forbid`-регулярки.

    Секрет или совпадение с forbid бросает `GithubPagesError` с именем файла и
    номером строки, **не печатая сам секрет**. Картинки и бинарники не сканируются.
    """
    patterns = []
    for raw in forbid:
        try:
            patterns.append((raw, re.compile(raw, re.IGNORECASE)))
        except re.error as err:
            raise GithubPagesError(f'--forbid «{raw}» — неверное регулярное выражение: {err}')

    for path in sorted(stage.rglob('*')):
        if not path.is_file() or path.suffix.lower() in GITHUB_PAGES_IMAGE_EXT:
            continue
        rel = path.relative_to(stage).as_posix()
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            raise GithubPagesError(
                f'{rel}: не читается как текст, на секреты не проверить — публикация остановлена')
        for number, line in enumerate(text.splitlines(), start=1):
            secret = logging_secret_clean(line) != line
            token = any(pattern.search(line) for pattern in GITHUB_PAGES_SECRET_PATTERNS)
            if secret or token:
                raise GithubPagesError(
                    f'{rel}:{number}: найден секрет — публикация остановлена '
                    f'(значение не печатается)')
            for raw, pattern in patterns:
                if pattern.search(line):
                    raise GithubPagesError(
                        f'{rel}:{number}: совпало --forbid «{raw}» — публикация остановлена')


def _pages_json(cmd: list):
    """Выполнить gh-команду и разобрать вывод как JSON; невнятный вывод — ошибка."""
    try:
        return json.loads(_pages_run(cmd))
    except (GithubPagesError, ValueError) as err:
        raise GithubPagesError(f'{" ".join(cmd)}: неожиданный вывод: {err}')


def _pages_identity() -> tuple:
    """(login, noreply-email) текущего аккаунта gh; email никогда не настоящий."""
    try:
        user = _pages_json(['gh', 'api', 'user'])
    except GithubPagesError as err:
        raise GithubPagesError(f'не удалось прочитать аккаунт gh (нужен вход: gh auth login): {err}')
    login = user.get('login')
    if not login:
        raise GithubPagesError('gh api user не вернул login — проверьте gh auth status')
    email = f"{user.get('id')}+{login}@users.noreply.github.com"
    return login, email


def _pages_repo_get(repo_full: str):
    """Информация о репозитории либо None, если его нет (404)."""
    try:
        return _pages_json(['gh', 'api', f'repos/{repo_full}'])
    except GithubPagesError as err:
        if 'HTTP 404' in str(err):
            return None
        raise


def _pages_has_marker(repo_full: str) -> bool:
    """Есть ли в корне репозитория метка `GITHUB_PAGES_MARKER` (создавал ли этот инструмент)."""
    try:
        _pages_run(['gh', 'api', f'repos/{repo_full}/contents/{GITHUB_PAGES_MARKER}'])
        return True
    except GithubPagesError:
        return False


def _pages_git_commit(stage: Path, repo_url: str, owner: str, email: str,
                      message: str, existing: bool = False) -> None:
    """Git-репозиторий в staging: init main, noreply-автор, коммит; для существующего — поверх."""
    _pages_run(['git', '-C', str(stage), 'init', '-b', 'main'])
    _pages_run(['git', '-C', str(stage), 'config', 'user.name', owner])
    _pages_run(['git', '-C', str(stage), 'config', 'user.email', email])
    _pages_run(['git', '-C', str(stage), 'remote', 'add', 'origin', repo_url])
    if existing:
        # Докоммит поверх текущего main: без force push, общая история сохраняется.
        _pages_run(['git', '-C', str(stage), 'fetch', 'origin', 'main'])
        _pages_run(['git', '-C', str(stage), 'reset', '--soft', 'FETCH_HEAD'])
    _pages_run(['git', '-C', str(stage), 'add', '-A'])
    if not _pages_run(['git', '-C', str(stage), 'status', '--porcelain']).strip():
        raise GithubPagesError('страница не изменилась — публиковать нечего')
    _pages_run(['git', '-C', str(stage), 'commit', '-m', message])


def _pages_git_push(stage: Path) -> None:
    """Push по HTTPS через gh-креденшал (SSH на этой машине отваливается)."""
    _pages_run(['git', '-C', str(stage),
                '-c', 'credential.helper=',
                '-c', 'credential.helper=!gh auth git-credential',
                'push', '-u', 'origin', 'main'])


def _pages_enable(repo_full: str) -> None:
    """Включить Pages из ветки main в корне; 409 (уже включён) — не ошибка."""
    cmd = ['gh', 'api', '-X', 'POST', f'repos/{repo_full}/pages',
           '-f', 'source[branch]=main', '-f', 'source[path]=/']
    try:
        _pages_run(cmd)
    except GithubPagesError as err:
        if '409' not in str(err) and 'already' not in str(err).lower():
            raise


def _pages_wait_and_verify(url: str, stage: Path, files: list, timeout: float) -> str:
    """Ждать, пока каждый файл отдастся ровно тем, что опубликовано.

    ⚠ Кода 200 мало: при обновлении старая страница отвечает 200 сразу, и инструмент
    рапортовал бы «готово» по прежней версии.
    """
    deadline = time.monotonic() + timeout
    for rel in (f for f in files if not f.startswith('.')):
        want = (stage / rel).read_bytes()
        address = url + urllib.parse.quote(rel)
        while _pages_http_body(address) != want:
            if time.monotonic() > deadline:
                raise GithubPagesError(
                    f'за {timeout:.0f} с не появилась новая версия файла: {address}')
            time.sleep(GITHUB_PAGES_POLL_INTERVAL)
    return url


def _pages_entry(source: Path) -> Path:
    """Html-вход: сам файл, либо index.html в каталоге, либо единственный *.html."""
    if source.is_file():
        if source.suffix.lower() not in ('.html', '.htm'):
            raise GithubPagesError(f'ожидался .html-файл или каталог, получено: {source}')
        return source
    index = source / 'index.html'
    if index.is_file():
        return index
    htmls = sorted(p for p in source.glob('*.html') if p.is_file())
    htmls += sorted(p for p in source.glob('*.htm') if p.is_file())
    if not htmls:
        raise GithubPagesError(f'в каталоге {source} нет ни index.html, ни одного *.html')
    if len(htmls) > 1:
        raise GithubPagesError(
            f'в каталоге {source} несколько html-файлов — укажите файл или назовите '
            f'главный index.html: ' + ', '.join(p.name for p in htmls))
    return htmls[0]


def _pages_refs(current: Path, text: str) -> list:
    """Адреса, на которые ссылается файл: src/href у html, url(...) у css."""
    if current.suffix.lower() == '.css':
        return _pages_css_refs(text)
    collector = _PagesRefCollector()
    collector.feed(text)
    collector.close()
    return collector.refs


def _pages_css_refs(text: str) -> list:
    """Адреса из `url(...)` в css."""
    return re.findall(r'url\(\s*[\'"]?([^\'")]+)[\'"]?\s*\)', text)


def _pages_rel(root: Path, current: Path, ref: str):
    """Относительный posix-путь от root для ссылки ref; None, если уходит из каталога."""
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
    """Отвергнуть симлинк и имена, похожие на ключ/секрет (.env*, *key*, *secret*, *token*)."""
    if target.is_symlink():
        raise GithubPagesError(f'символическая ссылка не принимается: {target.name}')
    low = target.name.lower()
    if low.startswith('.env') or any(word in low for word in ('key', 'secret', 'token')):
        raise GithubPagesError(f'имя файла похоже на ключ или секрет: {target.name}')


def _pages_run(cmd: list) -> str:
    """Выполнить git/gh-команду и вернуть stdout; ненулевой код возврата — ошибка.

    ⚠ Каждая команда проверяется: `FileNotFoundError` (нет gh/git) и ненулевой код
    превращаются в `GithubPagesError` с хвостом stderr, чтобы публикация остановилась
    на первом сбое, а не поехала дальше по упавшему шагу.
    """
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError:
        raise GithubPagesError(f'команда не найдена: {cmd[0]} (установите её и повторите)')
    except subprocess.CalledProcessError as err:
        tail = (err.stderr or err.stdout or '').strip()[:300]
        raise GithubPagesError(f'{" ".join(cmd)}: {tail}')
    return done.stdout


def _pages_http_body(url: str):
    """Тело ответа 200 мимо кэша; None — не 200 или нет соединения."""
    try:
        with urllib.request.urlopen(f'{url}?t={time.time_ns()}', timeout=10) as response:
            return response.read() if response.status == 200 else None
    except OSError:
        return None


class _PagesRefCollector(HTMLParser):
    """Собрать все локальные src/href из html-разметки (внешние отсеивает вызывающий)."""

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