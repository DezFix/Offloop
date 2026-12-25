"""Обмен данными между ПК и телефоном по домашней сети.

Обычно Offloop слушает только своё устройство. По кнопке ПК на пять минут открывает отдельный порт для одного обмена:
телефон читает QR-код, присылает свою копию и получает общую. Ключ есть только в QR-коде и по сети не идёт,
им подписаны обе копии, поэтому чужое устройство не может ни забрать данные, ни подсунуть свои.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from .backup import Foreign, check, merge, pack
from .db import Store

log = logging.getLogger("offloop")
CODE = re.compile(r"OFFLOOP2\|(\d{2,5})\|([\w-]{20,40})\|([\d.,]{7,400})")
OPEN = 300  # секунд
BIGGEST = 64 * 1024 * 1024


def sign(key: str, role: str, body: bytes) -> str:
    """role: запрос и ответ подписаны по-разному, чтобы запрос нельзя было вернуть вместо ответа."""
    return hmac.new(key.encode(), role.encode() + b"|" + body, hashlib.sha256).hexdigest()


def pressed(data: dict) -> bytes:
    return gzip.compress(json.dumps(data, ensure_ascii=False).encode())


def unpressed(body: bytes) -> dict:
    try:
        return check(json.loads(gzip.decompress(body)))
    except (OSError, EOFError, ValueError) as e:
        raise Foreign(repr(e)) from e


def addresses() -> list[str]:
    """Адреса этого ПК в домашних сетях. Первым тот, через который идёт интернет."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # ничего не отправляет, только выбирает сеть
            found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if (ip := ipaddress.ip_address(a)).is_private and not ip.is_loopback and not ip.is_link_local][:8]


class Swap:
    def __init__(self, store: Store, host: str = "0.0.0.0", changed=lambda: None) -> None:
        self.store, self.host, self.changed = store, host, changed
        self.server, self.timer, self.done = None, None, None
        self.lock = threading.Lock()

    def state(self) -> dict:
        return {"open": bool(self.server), "done": self.done}

    def open(self) -> str:
        """Открыть порт и вернуть текст для QR-кода. Пустой: этот ПК не в сети."""
        self.close()
        places = addresses()
        if not places:
            return ""
        key, swap = secrets.token_urlsafe(18), self

        class Door(BaseHTTPRequestHandler):
            timeout = 30

            def log_message(self, *_):
                pass

            def reply(self, code: int, body: bytes = b"", mark: str = ""):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                if mark:
                    self.send_header("X-Sign", mark)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # телефон ищет, по какому из адресов отвечает нужный ПК
                nonce = self.path.removeprefix("/hello/")
                self.reply(200, sign(key, "hello", nonce.encode()).encode()) if re.fullmatch(r"[\w-]{16,64}", nonce) else self.reply(404)

            def do_POST(self):
                size = self.headers.get("Content-Length") or ""
                if self.path != "/swap" or not size.isdigit() or int(size) > BIGGEST:
                    return self.reply(400)
                body = self.rfile.read(int(size))
                if not hmac.compare_digest(sign(key, "ask", body), self.headers.get("X-Sign") or ""):
                    return self.reply(403)
                try:
                    with swap.lock:
                        done = merge(swap.store, unpressed(body), both=True)
                        answer = pressed(pack(swap.store))
                    self.reply(200, answer, sign(key, "answer", answer))
                    swap.done = done
                    swap.changed()
                    threading.Thread(target=swap.close, args=(self.server,), daemon=True).start()  # один код, один обмен
                except Foreign as e:
                    log.warning("Чужая копия: %s", e)
                    self.reply(400)
                finally:
                    swap.store.close()

        self.done = None
        self.server = ThreadingHTTPServer((self.host, 0), Door)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.timer = threading.Timer(OPEN, self.close, args=(self.server,))
        self.timer.daemon = True
        self.timer.start()
        return f"OFFLOOP2|{self.server.server_port}|{key}|{','.join(places)}"

    def close(self, which=None) -> None:
        """which: закрыть именно этот порт, а не открытый позже."""
        server = self.server
        if server and which in (None, server):
            self.server = None
            self.timer.cancel()
            server.shutdown()
            server.server_close()

    def join(self, text: str) -> dict | None:
        """Телефон прочитал код: обменяться. None: это не тот код. requests.RequestException: ПК не отвечает."""
        code = CODE.fullmatch(text)
        if not code:
            return None
        port, key, places = code[1], code[2], [a for a in code[3].split(",") if home(a)][:8]
        nonce = secrets.token_urlsafe(18)

        def knock(place):
            try:
                r = requests.get(f"http://{place}:{port}/hello/{nonce}", timeout=5)
                return place if hmac.compare_digest(r.text, sign(key, "hello", nonce.encode())) else None
            except (requests.RequestException, TypeError):
                return None

        with ThreadPoolExecutor(8) as pool:
            place = next(filter(None, pool.map(knock, places)), None)
        if not place:
            raise requests.ConnectionError("ПК не отвечает")
        body = pressed(pack(self.store))
        r = requests.post(f"http://{place}:{port}/swap", data=body, headers={"X-Sign": sign(key, "ask", body)}, timeout=120)
        if r.status_code != 200 or not hmac.compare_digest(sign(key, "answer", r.content), r.headers.get("X-Sign") or ""):
            raise requests.ConnectionError(f"HTTP {r.status_code}")
        with self.lock:
            return merge(self.store, unpressed(r.content), both=True)


def home(address: str) -> bool:
    """Только домашние сети: чужой QR-код не должен отправить данные в интернет."""
    try:
        return ipaddress.ip_address(address).is_private
    except ValueError:
        return False
