"""Локальный сервер, общий для ПК и телефона."""

from __future__ import annotations

import logging
import socket
import threading
from pathlib import Path

from waitress import create_server

from .app import create_app
from .db import Store
from .update import Updater


def open_server(folder: Path, port: int = 0, updater: Updater | None = None, desktop=None):
    """Подготовить сервер. Возвращает его и адрес страницы."""
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    folder.mkdir(parents=True, exist_ok=True)
    # сокет занимаем сами, чтобы знать порт до запуска и никому его не уступить
    sock = socket.socket()
    sock.bind(("127.0.0.1", port))
    server = create_server(create_app(Store(folder / "offloop.db"), updater=updater, desktop=desktop), sockets=[sock], threads=12)
    return server, f"http://127.0.0.1:{sock.getsockname()[1]}/"


_url: str | None = None


def start_on_phone(folder: str) -> str:
    """Вызывает приложение Android. Повторный вызов возвращает тот же адрес."""
    global _url
    if _url is None:
        server, _url = open_server(Path(folder), updater=Updater(Path(folder), "apk"))
        threading.Thread(target=server.run, daemon=True).start()
    return _url
