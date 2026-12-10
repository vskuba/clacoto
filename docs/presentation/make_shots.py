#!/usr/bin/env python3
"""Скриншоты презентации: все PNG каталога `shots/` собираются заново из песочницы `demo/`.

Песочница — учебный магазин «Удалой» (всё вымышлено): скрипт разворачивает его в
временной папке, делает git-репозиторием, подключает py_modules подмодулем и
прогоняет настоящие команды — `project_ai_setup`, `project_ai/bin/project_ai find`,
рецепты, хуки. Никакого интернета на просмотр презентации не нужно; для
ПЕРЕЗАПУСКА этого скрипта нужны headless Chrome и pip (venv с зависимостями).

    python3 docs/presentation/make_shots.py            # все кадры
    python3 docs/presentation/make_shots.py hook-panel # один кадр

Переменные: `SHOT_CHROME` — путь к Chrome (по умолчанию `google-chrome`).

Все пути в выводах маскируются на `~/shop` и `~`, чтобы в презентацию не попала
домашняя папка того, кто её собирает. Каждый кадр — вывод настоящей команды;
где кадр собран хуком на заготовленной стенограмме (застава), это помечено в
подписи слайда.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]                       # корень копии py_modules
DEMO = HERE / 'demo' / 'shop'
SHOTS = HERE / 'shots'
PROMPT = 'you@dev:~/shop$'

BASE = ['000000', 'cd3131', '0dbc79', 'e5e5e5', '2472c8', 'bc3fbc', '0a9dd4', 'cccccc']
BASE16 = ['0c0c0c', '1c1c1c', 'af0000', 'd7d7d7', '5f5faf', 'd75f87', '55d7d7', 'eeeeee']

# Что считается средой проекта: реестр сред раскомментирован (после установки — да).
SHOP_ENV_PY = '''"""Среда учебного магазина: одна dev-база, ключи с префиксом SHOP_."""
from project_.project_env import EnvRegistry

SHOP_ENV = EnvRegistry(envs=('dev',), hosts={'db': '127.0.0.1'}, http_roles=(),
                       databases={'orders': 'shop'}, key_prefix='SHOP')
''';


class Studio:
    """Песочница и отрисовка: собирает демо, прогоняет команды, рисует терминальные кадры."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.shop = tmp / 'shop'
        self.home = tmp / 'home'
        self.venv = tmp / 'venv'
        self.home.mkdir(parents=True)
        self.chrome = os.environ.get('SHOT_CHROME', 'google-chrome')
        self.has_chrome = bool(shutil.which(self.chrome)) or Path(self.chrome).exists()
        self.has_venv = self._make_venv()
        self._init_git()

    # — сборка песочницы —

    def _make_venv(self):
        """venv с зависимостями слоя: на нём же идут PDF- и dotenv-инструменты."""
        try:
            subprocess.run([sys.executable, '-m', 'venv', str(self.venv)],
                           capture_output=True, check=True, timeout=180)
            r = subprocess.run([str(self.venv / 'bin/pip'), 'install', '-q',
                                '-r', str(REPO / 'requirements.txt'),
                                'python-dotenv', 'pypdf', 'pypdfium2'],
                               capture_output=True, timeout=900)
            return r.returncode == 0 and (self.venv / 'bin/python').exists()
        except Exception:
            return False

    def _init_git(self):
        shutil.copytree(DEMO, self.shop)
        for junk in ('.git', '.venv', '.env.local', '.recipe', 'out', '.gitmodules'):
            p = self.shop / junk
            if p.is_dir():
                shutil.rmtree(p)
            elif p.is_file():
                p.unlink()
        self.git(self.shop, 'init', '-q', '-b', 'master')
        self.git(self.shop, 'add', '-A')
        self._commit('магазин: сайт, база, журнал, инструменты')
        mirror = self.tmp / 'py_modules_mirror.git'
        subprocess.run(['git', 'clone', '--quiet', '--bare', str(REPO), str(mirror)],
                       capture_output=True, check=True)
        self.git(self.shop, '-c', 'protocol.file.allow=always',
                 '-c', f'url.{mirror}.insteadOf=https://github.com/vskuba/py_modules',
                 'submodule', 'add', '--quiet', 'https://github.com/vskuba/py_modules',
                 'py_modules')
        self._commit('py_modules: подмодуль слоя инструментов')

    def _commit(self, text):
        self.git(self.shop, '-c', 'user.name=demo', '-c', 'user.email=demo@example.com',
                 'commit', '-qm', text)

    def git(self, cwd, *args):
        return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True)

    def env(self, **extra):
        env = {**os.environ, 'HOME': str(self.home),
               'PROJECT_AI_PYTHON': str(self.venv / 'bin/python') if self.has_venv else sys.executable}
        env.update({k: v for k, v in extra.items() if v})
        return env

    def tool(self, cmd_text):
        """Настоящая команда из жизни проекта; вернуть (stdout+stderr, код возврата)."""
        proc = subprocess.run(cmd_text, cwd=self.shop, env=self.env(), shell=True,
                              capture_output=True, text=True)
        return (proc.stdout or '') + (proc.stderr or ''), proc.returncode

    # — отрисовка —

    def mask(self, text):
        text = text.replace(str(self.shop), '~/shop').replace(str(self.tmp) + '/', '')
        return text.replace(str(Path.home()), '~')

    def term_shot(self, name, lines, size=(1280, 0)):
        """Нарисовать «терминал»: список пар (команда, вывод) в PNG через headless Chrome.

        Рядом кладётся `<name>.term.html` — тот же вывод HTML-фрагментом для страницы.

        Высота при нулевой высоте в `size` считается по числу строк вывода:
        чек-лист setup в 720 пикселей не влезает, а лишний хвост резать нельзя.
        """
        body, rows = [], 0
        for cmd, out in lines:
            body.append(f'<p class="cmd"><b>{esc(PROMPT)}</b> {esc(cmd)}</p>')
            rows += 2
            if out:
                rows += sum(1 + (len(ln) - 1) // 150 for ln in out.rstrip().splitlines())
                body.append(f'<pre>{ansi_html(self.mask(out))}</pre>')
        width, height = size
        height = height or min(3200, 60 + rows * 21)
        # Тот же вывод текстом: страница вставляет его как есть — шрифт как у текста, копируется.
        (SHOTS / f'{name}.term.html').write_text('\n'.join(body) + '\n', encoding='utf-8')
        if not self.has_chrome:
            print(f'  ⚠ {name}: нет Chrome — кадр пропущен')
            return None
        page_file = self.tmp / f'{name}.html'
        page_file.write_text(PAGE.replace('%s', '\n'.join(body)), encoding='utf-8')
        from web_.web_shot import web_shot_capture
        shot = SHOTS / f'{name}.png'
        web_shot_capture(str(page_file), str(shot), size=(width, height))
        return shot if shot.is_file() else None

    def img_shot(self, name, src):
        shot = SHOTS / f'{name}.png'
        if Path(src).is_file():
            shutil.copyfile(src, shot)
            return shot
        print(f'  ⚠ {name}: нет источника {src}')
        return None


def esc(text):
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def ansi_html(text):
    """ANSI (256-цветный, как печатает слой) в inline-стили; прочее — экранированным текстом."""
    out, opened = [], False
    for i, tok in enumerate(re.split(r'(\x1b\[[0-9;]*m)', text)):
        if i % 2:                                   # экранирующая последовательность
            if opened:
                out.append('</span>')
                opened = False
            codes = tok[2:-1].split(';')
            style, j = [], 0
            while j < len(codes):
                code = codes[j]
                if code == '0':
                    break
                if code == '1':
                    style.append('font-weight:700')
                elif code == '38' and codes[j + 1:j + 2] == ['5'] and codes[j + 2:j + 3]:
                    style.append(_xterm(int(codes[j + 2])))
                    j += 2
                elif code == '38' and codes[j + 1:j + 2] == ['2']:
                    j += 4
                j += 1
            if style:
                out.append(f'<span style="{";".join(style)}">')
                opened = True
        elif tok:
            out.append(esc(tok))
    if opened:
        out.append('</span>')
    return ''.join(out)


def _xterm(n):
    if n < 16:
        return 'color:#' + (BASE + BASE16)[n]
    if n < 232:
        n -= 16
        ramp = [0, 95, 135, 175, 215, 255]
        return f'color:#{ramp[n // 36]:02x}{ramp[(n // 6) % 6]:02x}{ramp[n % 6]:02x}'
    g = 8 + (n - 232) * 10
    return f'color:#{g:02x}{g:02x}{g:02x}'


PAGE = '''<!doctype html><meta charset="utf-8"><style>
body{margin:0;background:#12141a;color:#dfe4ee;font:14px/1.45 "DejaVu Sans Mono",monospace;padding:14px 18px}
p.cmd{margin:.7em 0 .2em;color:#8fb8ff}
pre{margin:0;white-space:pre-wrap;word-break:break-word}
</style>%s'''


# — кадры; каждый вызывается на свежесобранной песочнице, порядок задан списком —

def shot_setup_first(st):
    """До: первый запуск setup — он раскладывает шаблон и честно говорит, что не так."""
    out, _ = st.tool('py_modules/project_/bin/project_ai_setup')
    return st.term_shot('setup-first', [('git submodule add https://github.com/vskuba/py_modules py_modules '
                                         '&& py_modules/project_/bin/project_ai_setup', out)])


def shot_setup_after(st):
    """После: реестр раскомментирован, ключи и хуки на месте — тот же чек-лист без ❌."""
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    (st.shop / 'project_ai/project_ai_/project_ai_env.py').write_text(SHOP_ENV_PY, encoding='utf-8')
    (st.shop / '.env.local').write_text(
        'SHOP_DEV_MYSQL_PORT=3306\nSHOP_DEV_MYSQL_USER=shop\nSHOP_DEV_MYSQL_PASSWORD=shop-demo\n',
        encoding='utf-8')
    out, _ = st.tool('py_modules/project_/bin/project_ai_setup --claude-hooks')
    return st.term_shot('setup-after',
                        [('# раскомментировали реестр сред, дописали .env.local — второй запуск', out)])


def shot_find(st):
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    out, _ = st.tool('project_ai/bin/project_ai find "скриншот главной страницы сайта"')
    return st.term_shot('find-project', [('project_ai/bin/project_ai find "скриншот главной страницы сайта"', out)])


def shot_find_steps(st):
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    phrase = 'снять скриншот главной страницы сайта, поставить на него стрелку, собрать сводку в pdf'
    out, _ = st.tool(f'project_ai/bin/project_ai tool_.tool_find_steps "{phrase}"')
    return st.term_shot('find-steps', [(f'project_ai/bin/project_ai tool_.tool_find_steps "{phrase}"', out)])


def _recipes(st):
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    if (st.shop / '.recipe').is_dir():
        return ''
    save = 'PYTHONPATH=py_modules "$PROJECT_AI_PYTHON" -m tool_.recipe.tool_recipe_save'
    out1, _ = st.tool(save + " --task 'упал заказ — надо разобраться и доложить' --phrase "
                      "'разобрать упавший заказ' --step 'найти ошибки в журнале=project_ai/logs_/"
                      "log_errors.py:log_errors_find' --step 'поднять эти заказы из базы=project_ai/db_/"
                      "db_query.py:db_query' --step 'собрать отчёт в PDF=project_ai/report_/report_pdf.py:"
                      "report_pdf_render' --why order --why-text 'без порядка получаются повторные "
                      "запросы не по тем заказам'")
    out2, _ = st.tool(save + " --task 'показать главную страницу сайта с пометками в отчёте' --phrase "
                      "'главную страницу сайта со стрелками в pdf-отчёт' --step 'снять скриншот главной страницы сайта=project_ai/site_/"
                      "site_shot.py:site_shot_capture' --step 'поставить стрелки на кадр=image_/"
                      "image_arrow.py:image_arrows' --step 'кадр и сводку — в PDF=project_ai/report_/"
                      "report_pdf.py:report_pdf_render' --why split --why-text 'по отдельности эти "
                      "шаги есть в поиске, а вместе их никто не собирает'")
    return out1 + out2


def shot_recipes(st):
    out = _recipes(st)
    return st.term_shot('recipes-save', [('project_ai/bin/project_ai tool_.tool_recipe_save --task … --step '
                                          '«шаг=файл:функция» …', out)])


def shot_recipe_chain(st):
    """Рецепт, найденный словами: find показывает цепочку шагов до того, как что-то писано."""
    _recipes(st)
    out, _ = st.tool('project_ai/bin/project_ai find "главную страницу сайта со стрелками в pdf-отчёт"')
    return st.term_shot('recipe-chain', [('project_ai/bin/project_ai find "главную страницу сайта со стрелками в pdf-отчёт"', out)])


def shot_hook_panel(st):
    """Панель Claude Code: точный stdout хука `claude_hook_recipe_show` на живом журнале сессии."""
    _recipes(st)
    st.tool('project_ai/bin/project_ai find "разобрать упавший заказ" >/dev/null 2>&1')
    st.tool('project_ai/bin/project_ai tool_.tool_find_steps "снять скриншот главной страницы сайта, поставить на него '
            'стрелку, собрать сводку в pdf" >/dev/null 2>&1')
    journal = st.home / '.cache/claude_recipe_show/recipes.jsonl'
    session = ''
    if journal.is_file():
        for line in journal.read_text(encoding='utf-8').splitlines():
            session = json.loads(line).get('session') or session
    payload = json.dumps({'session_id': session, 'tool_name': 'Bash',
                          'tool_input': {'command': 'project_ai/bin/project_ai find "разобрать упавший заказ"'}},
                         ensure_ascii=False)
    env = st.env(TOOL_FIND_JOURNAL_FILE=str(journal))
    proc = subprocess.run(f"printf '%s' {shlex_quote(payload)} | PYTHONPATH=py_modules \"$PROJECT_AI_PYTHON\" "
                          '-m claude_.hook.claude_hook_recipe_show',
                          shell=True, cwd=st.shop, env=env, capture_output=True, text=True)
    try:
        message = json.loads(proc.stdout)['systemMessage']
    except Exception:
        message = proc.stdout + proc.stderr
    return st.term_shot('hook-panel',
                        [('# сессия звала поиск — панель Claude Code после команды (stdout хука)',
                          message + f'\n(exit {proc.returncode})')])


def shlex_quote(text):
    import shlex
    return shlex.quote(text)


def shot_gate(st):
    """Застава «сперва поиск»: Write в .py без поиска отменён (хук на заготовленной стенограмме)."""
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    transcript = st.tmp / 'transcript.jsonl'
    row = {'type': 'assistant', 'timestamp': '2026-12-05T10:00:00.000Z',
           'message': {'content': [{'type': 'tool_use', 'name': 'Bash',
                                    'input': {'command': 'ls project_ai'}}]}}
    transcript.write_text(json.dumps(row, ensure_ascii=False) + '\n', encoding='utf-8')
    payload = json.dumps({'session_id': 'demo-42', 'transcript_path': str(transcript),
                          'tool_name': 'Write',
                          'tool_input': {'file_path': str(st.shop / 'project_ai/db_/helper_new.py')}},
                         ensure_ascii=False)
    env = st.env()
    proc = subprocess.run(f"printf '%s' {shlex_quote(payload)} | PYTHONPATH=py_modules \"$PROJECT_AI_PYTHON\" "
                          '-m claude_.hook.gate.claude_gate_find_first',
                          shell=True, cwd=st.shop, env=env, capture_output=True, text=True)
    body = (proc.stdout or '') + (proc.stderr or '')
    try:                                   # человек видит причину, а не JSON-обёртку
        body = json.loads(proc.stdout)['hookSpecificOutput']['permissionDecisionReason']
    except Exception:
        pass
    return st.term_shot('gate-write', [('# сессия пишет project_ai/db_/helper_new.py; поиска за час не было',
                                        body + f'\n(exit {proc.returncode})')])


def _site_arrows(st):
    st.tool('project_ai/bin/project_ai site_shot site/index.html --out out/site.png --size 1280,800')
    st.tool('project_ai/bin/project_ai image_.image_arrow out/site.png reports/shop-week.png '
            '--mark "32,118,1215,38=промо-неделя" --mark "887,171,360,162=SKU-77: нет на складе"')


def shot_site_arrows(st):
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    _site_arrows(st)
    return st.img_shot('site-arrow', st.shop / 'reports/shop-week.png')


def shot_report_page(st):
    if not st.has_venv:
        print('  ⚠ report-page: нет venv — кадр пропущен')
        return None
    st.tool('py_modules/project_/bin/project_ai_setup >/dev/null 2>&1')
    _site_arrows(st)
    out, _ = st.tool('project_ai/bin/project_ai report_pdf reports/summary.md')
    if 'ok' not in out:
        print(f'  ⚠ report-page: отчёт не прошёл проверку: {out.strip()[-80:]}')
    return st.img_shot('report-page', st.shop / 'reports/summary-out/page-0.png')


# Порядок важен: setup-first требует песочницу до первого запуска setup.
BUILDERS = [
    ('setup-first', shot_setup_first),
    ('setup-after', shot_setup_after),
    ('find-project', shot_find),
    ('find-steps', shot_find_steps),
    ('recipes-save', shot_recipes),
    ('recipe-chain', shot_recipe_chain),
    ('hook-panel', shot_hook_panel),
    ('gate-write', shot_gate),
    ('site-arrow', shot_site_arrows),
    ('report-page', shot_report_page),
]


def main(argv=None):
    ap = argparse.ArgumentParser(description='Собрать кадры презентации.')
    ap.add_argument('only', nargs='*', help='имена кадров (по умолчанию все)')
    ns = ap.parse_args(argv)
    names = ns.only or [name for name, _ in BUILDERS]
    picked = [(n, fn) for n, fn in BUILDERS if n in names]
    SHOTS.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO))
    done, skipped = [], []
    # /dev/shm: в /tmp/ заставе путь кажется черновиком («слепая» зона) и она молчит.
    shm = Path('/dev/shm')
    base = str(shm) if shm.is_dir() and os.access(shm, os.W_OK) else None
    with tempfile.TemporaryDirectory(prefix='demo', dir=base) as tmp:
        studio = Studio(Path(tmp))
        for name, build in picked:
            done.append(name) if build(studio) else skipped.append(name)
            print(f'  {name}: {"ok" if name in done else "пропущен"}')
    print(f'Кадры: {len(done)} готово' + (f'; пропущено: {", ".join(skipped)}' if skipped else ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
