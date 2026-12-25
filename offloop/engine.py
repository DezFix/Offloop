"""Свежая yt-dlp без новой версии Offloop.

YouTube время от времени меняет выдачу звука, и чинит это только новая yt-dlp. Когда звук перестал открываться, берём её
с PyPI: это один файл на чистом Python. Ставим, только если его SHA-256 совпал с тем, что сообщает PyPI.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
import threading
import time
from contextlib import contextmanager
from importlib.machinery import PathFinder
from pathlib import Path

import requests

log = logging.getLogger("offloop")
INDEX = "https://pypi.org/pypi/yt-dlp/json"
FILES = "https://files.pythonhosted.org/packages/"
EVERY = 6 * 3600  # чаще искать новую бесполезно
BIGGEST = 20 * 1024 * 1024
NAME = re.compile(r"yt_dlp-([\d.]+)-py3-none-any\.whl")


def number(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in text.split(".") if x.isdigit())


class Finder:
    """Раньше всех отвечает, где лежит yt_dlp. В собранной программе встроенная копия иначе нашлась бы первой."""

    def __init__(self, wheel: Path) -> None:
        self.wheel = str(wheel)

    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] != "yt_dlp":
            return None
        return PathFinder.find_spec(name, [self.wheel] if name == "yt_dlp" else path)


class Engine:
    def __init__(self, folder: Path, http=None, allowed=lambda: True) -> None:
        self.folder, self.http, self.allowed = Path(folder) / "engine", http or requests.Session(), allowed
        self.asked = 0.0
        self._turn, self._users, self._ready = threading.Condition(), 0, False

    @contextmanager
    def using(self):
        """Пока звук ищут, менять библиотеку нельзя."""
        with self._turn:
            if not self._ready:
                self._ready = True
                self._start()
            self._users += 1
        try:
            yield
        finally:
            with self._turn:
                self._users -= 1
                self._turn.notify_all()

    @staticmethod
    def version() -> str:
        from yt_dlp.version import __version__

        return __version__

    def _start(self) -> None:
        """Скачанная раньше, если она новее встроенной. Иначе она больше не нужна."""
        files = sorted((f for f in self.folder.glob("*.whl") if NAME.fullmatch(f.name)), key=lambda f: number(NAME.fullmatch(f.name)[1]))
        if files and (number(NAME.fullmatch(files[-1].name)[1]) <= number(self.version()) or not self._use(files[-1])):
            files.append(None)
        for old in files[:-1]:
            try:
                old.unlink()
            except OSError as e:  # Windows держит открытый файл: удалится в другой раз
                log.info("Старая yt-dlp не удалилась: %s", e)

    def _use(self, wheel: Path) -> bool:
        """Переключиться на библиотеку из файла. Не открылась: остаётся прежняя."""
        old = {n: m for n, m in sys.modules.items() if n.partition(".")[0] == "yt_dlp"}
        finders = [f for f in sys.meta_path if isinstance(f, Finder)]
        for n in old:
            del sys.modules[n]
        sys.meta_path[:] = [Finder(wheel), *(f for f in sys.meta_path if f not in finders)]
        try:
            from yt_dlp import YoutubeDL

            with YoutubeDL({"quiet": True}) as y:
                y.get_info_extractor("Youtube")  # в собранной программе новой версии может не хватить модулей Python
            log.info("yt-dlp %s", self.version())
            return True
        except Exception:
            log.exception("Новая yt-dlp не открылась")
            for n in [n for n in sys.modules if n.partition(".")[0] == "yt_dlp"]:
                del sys.modules[n]
            sys.modules.update(old)
            sys.meta_path[:] = [*finders, *(f for f in sys.meta_path if not isinstance(f, Finder))]
            return False

    def renew(self) -> bool:
        """Звук не открывается: поискать yt-dlp новее. True: библиотека сменилась, можно пробовать снова."""
        with self._turn:
            if time.time() - self.asked < EVERY or not self.allowed():
                return False
            self.asked = time.time()
        try:
            wheel = self._fetch(number(self.version()))
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError) as e:
            log.info("Новая yt-dlp не скачалась: %r", e)
            return False
        if not wheel:
            return False
        with self._turn:
            if not self._turn.wait_for(lambda: not self._users, timeout=60):
                return False  # подхватится при следующем запуске
            if self._use(wheel):
                return True
        wheel.unlink(missing_ok=True)
        return False

    def _fetch(self, now: tuple[int, ...]) -> Path | None:
        r = self.http.get(INDEX, headers={"User-Agent": "Offloop"}, timeout=15)
        r.raise_for_status()
        about = r.json()
        found = next((f for f in about["urls"] if NAME.fullmatch(f["filename"]) and not f.get("yanked")), None)
        if not found or number(NAME.fullmatch(found["filename"])[1]) <= now:
            return None
        sha = found["digests"]["sha256"]
        if not found["url"].startswith(FILES) or not 0 < found["size"] < BIGGEST or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("чужой адрес или нет контрольной суммы")
        r = self.http.get(found["url"], headers={"User-Agent": "Offloop"}, timeout=60)
        r.raise_for_status()
        if hashlib.sha256(r.content).hexdigest() != sha:
            raise ValueError("файл повреждён")
        self.folder.mkdir(parents=True, exist_ok=True)
        wheel, part = self.folder / found["filename"], self.folder / "new.part"
        part.write_bytes(r.content)
        part.replace(wheel)
        return wheel
