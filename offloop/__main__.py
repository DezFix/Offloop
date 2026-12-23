"""Запуск Offloop на компьютере: python -m offloop"""

from __future__ import annotations

import argparse
import faulthandler
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

from .server import open_server
from .tray import Single
from .update import Updater, installed_kind
from .window import Desktop, run


def data_dir() -> Path:
    if custom := os.environ.get("OFFLOOP_DATA"):
        return Path(custom)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Offloop"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Offloop"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "offloop"


def main() -> None:
    args = argparse.ArgumentParser(prog="offloop", description="Плеер, который удивляет")
    args.add_argument("--browser", action="store_true", help="открыть в браузере, а не в своём окне")
    args.add_argument("--no-open", action="store_true", help="только сервер, ничего не открывать")
    args.add_argument("--port", type=int, default=0, help="порт, по умолчанию любой свободный")
    options = args.parse_args()
    log = os.environ.get("OFFLOOP_LOG")  # для проверок сборки: у готовой программы консоли нет
    logging.basicConfig(level=logging.INFO, format="%(relativeCreated)d %(threadName)s %(levelname)s %(name)s: %(message)s" if log else "%(levelname)s %(name)s: %(message)s",
                        **({"filename": log, "encoding": "utf-8"} if log else {}))
    if log:
        faulthandler.dump_traceback_later(50, repeat=True, file=open(log + ".stacks", "w"))  # где стоят потоки, если всё зависло

    single = None
    if sys.platform == "win32" and not options.browser and not options.no_open:
        single = Single(data_dir())
        if not single.first:
            return single.call()

    desktop, updater = Desktop(), Updater(data_dir(), installed_kind())
    server, url = open_server(data_dir(), options.port, updater, desktop)
    print("Offloop:", url, flush=True)

    window = None
    if not options.browser and not options.no_open:
        try:
            import webview as window
        except ImportError:
            print("Своё окно не установлено (pip install offloop[desktop]), открываю браузер")
    if window:
        threading.Thread(target=server.run, daemon=True).start()
        run(window, url, desktop, single)
        if updater.finish():
            os._exit(0)  # сразу освобождаем файлы для установщика
        return
    if not options.no_open:
        webbrowser.open(url)
    try:
        server.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
