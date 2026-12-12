"""
Команда `/tool-stats` в Claude Code: статистика инструментов проекта — сразу человеку, без токенов.

Хук на `UserPromptSubmit`: сообщение, начинающееся с `/tool-stats` (или фразой
«статистика инструментов», или одним словом `stats`), не уходит модели — хук сам печатает
отчёт `tool_.tool_stats` в stderr и выходит с кодом 2: промпт потреблён, модель не вызвана,
ни одного токена. Хук читает только журналы и опись — транскрипты и сеть не трогает.

    echo '{"prompt":"/tool-stats 30 html","cwd":"/proj"}' \\
      | python3 hooks/claude_hook/claude_hook_tool_stats.py

После команды можно указать число дней (`/tool-stats 30`) и формат файла (`html` или `pdf`):
отчёт ещё и запишется в `<корень проекта>/.clacoto/report/`, а путь к файлу — последней строкой.
Любой сбой внутри — молчаливый выход 0: хук не имеет права ронять ввод человека.

⚠ Код 2 в Claude Code означает «промпт заблокирован, показать человеку текст из stderr»:
после отчёта оркестратор дописывает строчку «Original prompt: …» с текстом сообщения —
это его часть, не хука. Сам промпт при этом остаётся в файлах истории сессии.
"""
import json
import os
import re
import sys
import time

# Хук живёт в `hooks/claude_hook/` внутри Clacoto: корень слоя — на три уровня выше файла.
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[2]))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — свой каталог ниже этажей: claude_hook.py не затеняет пакет

from tool_.tool_stats import (  # noqa: E402  (путь добавлен выше)
    tool_stats_collect, tool_stats_html, tool_stats_report, tool_stats_reports_dir)


def claude_hook_tool_stats_command(prompt: str) -> dict | None:
    """
    Разбор команды статистики: `/tool-stats`, «статистика инструментов» или `stats` в начале
    сообщения; регистр не важен. Дальше — необязательное число дней и необязательный формат.

    Args:
        prompt: текст сообщения человека (из поля `prompt` ввода хука).

    Returns:
        dict `{'days': int, 'fmt': ''|'html'|'pdf'}` — команда распознана; `None` — обычное
        сообщение, хук должен выйти 0 и ничего не читать. Число дней ограничено 1–365,
        последнее найденное число побеждает; формат — первое найденное слово `html`/`pdf`.
    """
    match = re.match(r'^\s*(?:/tool-stats|статистика\s+инструментов|stats)\b(?P<rest>.*)$',
                     prompt or '', re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    days, fmt = 7, ''
    for token in match.group('rest').split():
        if token.isdigit():
            days = max(1, min(int(token), 365))
        elif token.lower() in ('html', 'pdf') and not fmt:
            fmt = token.lower()
    return {'days': days, 'fmt': fmt}


def main() -> int:
    try:
        data = json.load(sys.stdin)
        command = claude_hook_tool_stats_command(str((data or {}).get('prompt') or ''))
        if not command:
            return 0  # не наша команда: выход без чтения журналов
        cwd = str((data or {}).get('cwd') or os.getcwd())
        stats = tool_stats_collect(days=command['days'], root=cwd)
        report = tool_stats_report(stats)
        path = _claude_hook_tool_stats_save(stats, command['fmt'])
        if path:
            report += f'\nОтчёт записан: {path}'
        sys.stderr.write(report + '\n')
        return 2  # промпт потреблён: отчёт показан человеку, модель не вызвана
    except Exception:
        return 0  # любой сбой — молчаливый выход: ввод человека не роняем


def _claude_hook_tool_stats_save(stats: dict, fmt: str) -> str:
    """
    Записать отчёт в `<корень проекта>/.clacoto/report/` в просившем формате; путь — последней строкой.

    Args:
        stats: словарь `tool_stats_collect` — HTML и PDF строятся из него.
        fmt: `'html'` или `'pdf'`; пусто — файл не нужен.

    Returns:
        str: абсолютный путь записанного файла; пусто — файл не писался или запись не вышла
        (нечитаемый дом, нет Chrome для PDF): отчёт при этом всё равно печатается.
    """
    if not fmt:
        return ''
    try:
        target = tool_stats_reports_dir()
        os.makedirs(target, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        path = os.path.join(target, f'tool-stats-{stamp}.{fmt}')
        if fmt == 'pdf':
            import tempfile
            from tool_.tool_stats import _tool_stats_pdf
            with tempfile.NamedTemporaryFile('w', suffix='.html', delete=False, encoding='utf-8') as tmp:
                tmp.write(tool_stats_html(stats))
                tmp_name = tmp.name
            try:
                _tool_stats_pdf(tmp_name, path)
            finally:
                os.unlink(tmp_name)
        else:
            with open(path, 'w', encoding='utf-8') as out:
                out.write(tool_stats_html(stats))
        return path
    except Exception:
        return ''


if __name__ == '__main__':
    sys.exit(main())