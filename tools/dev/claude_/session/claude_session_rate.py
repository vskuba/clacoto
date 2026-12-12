"""Снимок лимитов подписки Anthropic: каталог и признак «тот же аккаунт».

Claude Code при каждом ходе кладёт `rate_limits` в `~/.cache/claude-rate/<sessionId>.json`.
Окна подписки — у аккаунта, а не у сессии: после `/clear` или на другой машине
снимок мог оставить прежний аккаунт — брать окна из чужого файла нельзя.

Признак «тот же аккаунт»: сброс семидневного окна у записей одного аккаунта
сходится с точностью до дрейфа — Anthropic сдвигает недельный сброс у того же
аккаунта на часы, а расхождение в дни — это уже другой аккаунт. Пустой сброс
не совпадает ни с чем: это «аккаунт неизвестен», а не сброс.
"""
import os

# Каталог снимков `rate_limits`, что их пишет статусная строка Claude Code.
CLAUDE_SESSION_RATE_DIR = '~/.cache/claude-rate'
# Сходство сбросов одного аккаунта, сек: часы дрейфа — ещё он же, дни — уже другой.
CLAUDE_SESSION_RATE_DRIFT = 4 * 3600


def claude_session_rate_same(left, right) -> bool:
    """Один ли это аккаунт подписки по двум значениям `seven_day.resets_at`."""
    a, b = _claude_session_rate_num(left), _claude_session_rate_num(right)
    return bool(a) and bool(b) and abs(a - b) < CLAUDE_SESSION_RATE_DRIFT


def _claude_session_rate_num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0
