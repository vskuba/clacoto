"""
Виртуальное окружение проекта: setup создаёт `.venv` и ставит зависимости сам.

«Просто выполни pip install -r requirements.txt» — тупик: ядро тонкое, а хуки,
доктор и половина инструментов живут поверх `requirements-tools.txt` (там же и
python-dotenv). Указание «поставь сам» срабатывает ровно у того, кто уже знает,
что ставить; чистая установка на голой system python умирала на
`No module named 'dotenv'` — включая сам setup. Поэтому зависимости заводит
`setup`, а не человек:

* `.venv` нет — создаём (`uv venv`, если uv в PATH, иначе `python3 -m venv`) и
  ставим `requirements-tools.txt`;
* `.venv` есть и зависимости импортируются — ничего не делаем (второй прогон —
  секунды);
* `.venv` есть, зависимостей нет — доустанавливаем в него, не пересоздавая;
* `.venv` — симлинк (связанная выкладка) или задан `CLACOTO_PYTHON` — только
  сообщаем: чужое окружение setup не трогает.

Отказ установки — отдельная красная строка и ненулевой код возврата setup-а;
файлы при этом разложены. Печатает каждое действие до того, как его сделать.

    python3 -m project_.project_venv [root]        # показать, что с .venv

Модуль намеренно на голом stdlib: его зовёт system python3, в котором нет пока
ничего — с него и начинается установка.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from project_.project_ import clacoto_submodule_dirs, clacoto_tool_dirs

# Каталог Clacoto: от него — путь к requirements-tools.txt, где бы проект ни стоял.
PROJECT_VENV_MODULES_DIR = Path(__file__).resolve().parents[1]
# Что ставим: инструменты слоя (dotenv, PIL, numpy, …) — не тощее ядро requirements.txt.
PROJECT_VENV_REQUIREMENTS = PROJECT_VENV_MODULES_DIR / 'requirements-tools.txt'
# Имя venv в корне проекта — его читают bin.sh.tmpl, hooks и `project_python`.
PROJECT_VENV_DIR = '.venv'
PROJECT_VENV_PYTHON = '.venv/bin/python'
# Проба «живы ли зависимости»: слой + пакеты, без которых половина модулей не импортируется.
# Первая позиция — сам слой: ловит слишком старый интерпретатор без PYTHONPATH.
PROJECT_VENV_PROBE_MODULES = ('dotenv', 'PIL', 'numpy', 'cryptography', 'Crypto')
PROJECT_VENV_PROBE = '''
import sys
missing = []
for name in sys.argv[1:]:
    try:
        __import__(name)
    except Exception as exc:
        missing.append(f'{name}: {exc}')
if missing:
    print('; '.join(missing))
    sys.exit(1)
'''
# Установка пакета — минуты (pydantic-ai, mcp), вечно висящий pip вешает и setup.
PROJECT_VENV_TIMEOUT = 1800.0


def project_venv_ensure(root='.', no_venv=False, say=None) -> dict:
    """
    Довести `.venv` проекта до живого: создать, доустановить или только доложить.

    Ищут словами: создать venv проекта; поставить зависимости clacoto;
    установка clacoto без pip вручную.

    Правила — в шапке файла. Идемпотентен: живой `.venv` прогоняется пробой и
    остаётся как есть; чужое окружение (`CLACOTO_PYTHON`, `.venv`-симлинк) не
    создаётся, не удаляется и не дополняется.

    Args:
        root: корень проекта.
        no_venv: ничего не создавать и не ставить (`setup --no-venv`); только диагноз.
        say: куда печатать действия; по умолчанию — stderr процесса.

    Returns:
        dict: {'state': 'skipped' | 'external' | 'symlink' | 'ok' | 'created' |
                       'installed' | 'broken' | 'failed',
               'python': путь к интерпретатору venv (или ''),
               'lines': [строки того, что делали/сообщили],
               'error': красная строка отказа или '',
               'reboot': перезапустить ли setup уже новым интерпретатором}.
    """
    say = say or (lambda text: print(text, file=sys.stderr, flush=True))
    root = Path(root).resolve()
    venv = root / PROJECT_VENV_DIR
    py = root / PROJECT_VENV_PYTHON
    out = {'state': '', 'python': str(py), 'lines': [], 'error': '', 'reboot': False}

    def report(line):
        out['lines'].append(line)
        say(line)

    env_py = os.environ.get('CLACOTO_PYTHON', '').strip()
    if no_venv:
        out['state'] = 'skipped'
        report('+ --no-venv: .venv не создаю, зависимости не ставлю')
        return out
    if env_py:
        out['state'] = 'external'
        out['python'] = env_py                    # работают им — .venv-путь из заготовки не в счёт
        report(f'+ CLACOTO_PYTHON={env_py}: venv не трогаю, зависимости — на стороне интерпретатора')
        return out
    if venv.is_symlink():
        ok, detail = project_venv_probe(str(py) if py.is_file() else '', root)
        out['state'] = 'symlink'
        report(f'+ {venv.name} — симлинк (связанная выкладка): в него не устанавливаю'
               + ('' if ok else f', и зависимости не импортируются ({detail})'))
        return out
    if not venv.exists():
        report('+ .venv нет — создаю окружение проекта и ставлю его зависимости')
        if not _project_venv_create(root, py, report):
            out['state'] = 'failed'
            out['error'] = (f'.venv не создан: {out["lines"][-1]} — починка: '
                            'python3 -m venv .venv && .venv/bin/python3 -m pip install -r '
                            f'{PROJECT_VENV_REQUIREMENTS} (или поставь uv в PATH)')
            return out
        out['state'] = 'created'
        out['reboot'] = True
        return out
    if not (py.is_file() and os.access(py, os.X_OK)):
        out['state'] = 'broken'
        out['error'] = (f'.venv есть, но {PROJECT_VENV_PYTHON} не исполняется — не пересоздаю '
                        f'и не удаляю: почини сам (python3 -m venv --clear {PROJECT_VENV_DIR}) '
                        'или снеси каталог и повтори setup')
        return out
    ok, detail = project_venv_probe(str(py), root)
    if ok:
        out['state'] = 'ok'                       # живой venv: второй прогон — без установки
        return out
    report(f'+ в существующем .venv не хватает зависимостей ({detail}) — ставлю в него')
    if not _project_venv_install(py, report):
        out['state'] = 'failed'
        out['error'] = (f'зависимости в .venv не встали: {out["lines"][-1]} — починка: '
                        f'.venv/bin/python3 -m pip install -r {PROJECT_VENV_REQUIREMENTS}')
        return out
    out['state'] = 'installed'
    out['reboot'] = True
    return out


def project_venv_probe(py: str, root='.'):
    """Живы ли зависимости слоя в этом интерпретаторе: проба импортом с PYTHONPATH как у входа.

    Args:
        py: путь к python; пусто — заведомо False.
        root: корень проекта (его `.clacoto` и `clacoto` уходят в PYTHONPATH пробы).

    Returns:
        tuple: (bool, причина отказа) — ''.
    """
    if not py or not (Path(py).is_file() and os.access(py, os.X_OK)):
        return False, 'интерпретатор не исполняется'
    root = Path(root).resolve()
    env = dict(os.environ, PYTHONPATH=':'.join(       # слой где лежит, там и в PYTHONPATH
        [str(d) for d in clacoto_tool_dirs(root) + clacoto_submodule_dirs(root)]
        + [str(PROJECT_VENV_MODULES_DIR)]))
    try:
        done = subprocess.run([py, '-c', PROJECT_VENV_PROBE, *PROJECT_VENV_PROBE_MODULES],
                              capture_output=True, text=True, timeout=120, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f'проба не запустилась: {exc}'
    if done.returncode != 0:
        detail = done.stdout.strip() or (done.stderr.strip().splitlines() or [''])[-1]
        return False, detail or f'код возврата {done.returncode}'
    return True, ''


# ----------------------------------------------------------------------- ниже

def _project_venv_create(root: Path, py: Path, report) -> bool:
    """Создать `.venv` и поставить в него requirements-tools.txt; False — строка отказа уже сказана."""
    uv = shutil.which('uv')
    if uv:
        report(f'  {uv} venv {root / PROJECT_VENV_DIR}')
        if subprocess.run([uv, 'venv', str(root / PROJECT_VENV_DIR)],
                          capture_output=True, text=True).returncode != 0:
            report('uv venv не прошёл')
            return False
        return _project_venv_install(py, report, uv=uv)
    base = shutil.which('python3') or sys.executable
    report(f'  {base} -m venv {root / PROJECT_VENV_DIR}')
    done = subprocess.run([base, '-m', 'venv', str(root / PROJECT_VENV_DIR)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        report('python3 -m venv не прошёл: ' + _project_venv_tail(done))
        return False
    return _project_venv_install(py, report)


def _project_venv_install(py: Path, report, uv: str = '') -> bool:
    """requirements-tools.txt в интерпретатор venv: uv, если умеет, иначе pip этого python-а."""
    uv = uv or (shutil.which('uv') or '')
    if uv:                                    # uv venv создаёт venv без pip — ставит сам uv
        cmd = [uv, 'pip', 'install', '--python', str(py), '-r', str(PROJECT_VENV_REQUIREMENTS)]
    else:
        cmd = [str(py), '-m', 'pip', 'install', '-r', str(PROJECT_VENV_REQUIREMENTS)]
    report('  ' + ' '.join(cmd) + '   # это минуты, не зависло')
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=PROJECT_VENV_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        report(f'установка не удалась: {exc}')
        return False
    if done.returncode != 0:
        report('pip не прошёл: ' + _project_venv_tail(done))
        return False
    return True


def _project_venv_tail(done) -> str:
    """Последняя осмысленная строка отказа процесса — без трейсбайла на пол-экрана."""
    lines = [one for one in (done.stderr or done.stdout or '').strip().splitlines() if one.strip()]
    return lines[-1] if lines else f'код возврата {done.returncode}'


if __name__ == '__main__':
    got = project_venv_ensure(sys.argv[1] if len(sys.argv) > 1 else '.')
    print(f"state={got['state']} reboot={got['reboot']} python={got['python']}")
    sys.exit(1 if got['error'] else 0)
