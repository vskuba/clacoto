"""Локальный порт хопа среды — то, чем стенд заменяет адрес базы.

Значит «хоп поднят»: на порту кто-то слушает. Скрипты стенда (`bin/db_state`,
`bin/release_state`) зовут `hop_port`, прежде чем открыть соединение; сервер
дашборда тот же порт не занимает.

Сам форвард живёт в `bin/hop` — файл без `.py`, обычным `import` его не взять,
поэтому он подгружается по пути.

    python3 -c "import sys; sys.path.insert(0,'bin'); from hop_port import hop_port; print(hop_port('stage'))"
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import socket
from pathlib import Path

_HOP = Path(__file__).resolve().parent / 'hop'


def _hop():
    spec = importlib.util.spec_from_loader(
        'hopd', importlib.machinery.SourceFileLoader('hopd', str(_HOP)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hop_port(env: str) -> int:
    """Локальный порт форварда среды; если его нет — поднять и вернуть порт."""
    return _hop().hop_start(env)


def reachable(port: int, timeout: float = 0.4) -> bool:
    """Слушает ли кто-то локальный порт — проверка, что хоп жив."""
    with socket.socket() as sock:
        sock.settimeout(timeout)
        return sock.connect_ex(('127.0.0.1', port)) == 0
