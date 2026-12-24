"""Обновление приложения с GitHub Releases.

Windows: скачивается само, ставится при закрытии или по кнопке. Android: скачивается по кнопке, дальше спрашивает система.
Файл запускаем, только если его SHA-256 совпал с тем, что сообщает GitHub.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

from . import __version__
from .youtube import Offline

log = logging.getLogger("offloop")
LATEST = "https://api.github.com/repos/DezFix/Offloop/releases/latest"
FILES = "https://github.com/DezFix/Offloop/releases/download/"
NAMES = {"exe": "Offloop-Setup-{}.exe", "apk": "Offloop-{}.apk"}
EVERY = 6 * 3600
OPENED = 3600  # приложение открыли: спрашиваем снова, если прошёл час
BIGGEST = 300 * 1024 * 1024


def number(text: str) -> tuple[int, ...] | None:
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(map(int, found.groups())) if found else None


def installed_kind() -> str | None:
    """exe, если программа поставлена установщиком. Запуск из исходников сам себя не обновляет."""
    if sys.platform == "win32" and getattr(sys, "frozen", False) and (Path(sys.executable).parent / "unins000.exe").exists():
        return "exe"
    return None


class Updater:
    def __init__(self, folder: Path, kind: str | None = None, http=None, current: str = __version__) -> None:
        self.folder, self.kind, self.http, self.current = Path(folder) / "updates", kind, http or requests.Session(), current
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.found: dict | None = None
        self.stage, self.progress, self.error, self.restart = "", 0, "", False
        self.asked, self.at = False, 0.0  # спросили ли GitHub и когда

    def state(self) -> dict:
        f = self.found or {}
        return {"on": bool(self.kind), "kind": self.kind, "version": f.get("version"), "size": f.get("size", 0),
                "stage": self.stage, "progress": self.progress, "error": self.error, "asked": self.asked}

    @property
    def file(self) -> Path:
        return self.folder / NAMES[self.kind].format(self.found["version"])

    def check(self) -> None:
        """Есть ли версия новее."""
        if not self.kind or self.stage == "loading":
            return
        try:
            r = self.http.get(LATEST, headers={"Accept": "application/vnd.github+json", "User-Agent": "Offloop"}, timeout=15)
            if r.status_code != 200:
                raise Offline(f"HTTP {r.status_code}")
            release = r.json()
            version = release["tag_name"].removeprefix("v")
            files = {a["name"]: a for a in release["assets"]}
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            raise Offline(type(e).__name__) from e
        self.error = ""
        new, asset = number(version), files.get(NAMES[self.kind].format(version))
        if not new or new <= number(self.current) or not asset:
            self.found, self.stage = None, ""
            return
        digest, url = asset.get("digest") or "", asset.get("browser_download_url") or ""
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not url.startswith(FILES) or not 0 < asset["size"] < BIGGEST:
            log.warning("Обновление %s пропущено: нет контрольной суммы или чужой адрес", version)
            self.found, self.stage = None, ""
            return
        self.found = {"version": version, "size": asset["size"], "sha": digest[7:], "url": url}
        self.stage = "ready" if self.whole() else ""

    def whole(self) -> bool:
        """Скачан ли файл целиком и тот ли он."""
        if not self.found or not self.file.is_file() or self.file.stat().st_size != self.found["size"]:
            return False
        with self.file.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == self.found["sha"]

    def fetch(self) -> None:
        """Скачать найденную версию."""
        if not self.lock.acquire(blocking=False):
            return
        try:
            if not self.found or self.stage == "ready":
                return
            self.stage, self.progress, self.error = "loading", 0, ""
            self.folder.mkdir(parents=True, exist_ok=True)
            for old in self.folder.glob("Offloop-*"):
                old.unlink(missing_ok=True)
            part, size, sha = self.file.with_suffix(".part"), 0, hashlib.sha256()
            with self.http.get(self.found["url"], headers={"User-Agent": "Offloop"}, timeout=30, stream=True) as r, part.open("wb") as f:
                if r.status_code != 200:
                    raise Offline(f"HTTP {r.status_code}")
                for chunk in r.iter_content(256 * 1024):
                    size += len(chunk)
                    if size > self.found["size"]:
                        break
                    sha.update(chunk)
                    f.write(chunk)
                    self.progress = size * 100 // self.found["size"]
            if size != self.found["size"] or sha.hexdigest() != self.found["sha"]:
                part.unlink(missing_ok=True)
                raise Offline("файл повреждён")
            part.replace(self.file)
            self.stage = "ready"
        except (requests.RequestException, Offline, OSError) as e:
            log.info("Обновление не скачалось: %s", e)
            self.stage, self.error = "", "Обновление не скачалось. Попробуй позже"
        finally:
            self.lock.release()

    def opened(self) -> None:
        """Приложение открыли или вернулись в него. На телефоне оно живёт в фоне, и поток мог давно не спрашивать."""
        if self.asked and time.time() - self.at > OPENED:
            self.asked = False
            self.wake.set()

    def run(self, allowed) -> None:
        """Запасной поток: ищет обновления, пока это разрешено в настройках."""
        while True:
            try:
                self.at = time.time()
                if allowed():
                    self.check()
                    self.asked = True
                    if self.found and self.kind == "exe":  # телефон не тратит мобильный интернет без спроса
                        self.fetch()
            except Offline as e:
                log.info("GitHub не ответил про обновления: %s", e)
            except Exception:  # поток один на всё время работы
                log.exception("Сбой проверки обновлений")
            self.asked = True
            self.wake.wait(EVERY)
            self.wake.clear()

    def finish(self) -> bool:
        """Окно закрыто: запустить установщик, если он готов. Сам пробует каждую версию один раз."""
        if self.kind != "exe" or self.stage != "ready" or not self.whole():
            return False
        tried = self.folder / "tried.txt"
        if not self.restart and tried.is_file() and tried.read_text() == self.found["version"]:
            return False
        tried.write_text(self.found["version"])
        # установщик не должен унаследовать окружение собранной программы, иначе новая версия не запустится
        env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))} | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetDllDirectoryW(None)
        subprocess.Popen([str(self.file), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", *(["/RELAUNCH=1"] if self.restart else [])],
                         env=env, close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
