"""Синхронизация плейлистов и любимого с YouTube через официальный YouTube Data API.

Вход по коду на google.com/device: одинаково работает на ПК и телефоне. Ключ у каждого свой.
Правила и лимиты: docs/GOOGLE.md
"""

from __future__ import annotations

import logging
import re
import threading
import time

import requests

from .db import Store
from .youtube import Offline, parse

log = logging.getLogger("offloop")
AUTH = "https://oauth2.googleapis.com"
API = "https://www.googleapis.com/youtube/v3"
SCOPE = "https://www.googleapis.com/auth/youtube"
TIMEOUT = 15
EVERY = 15 * 60  # раз во сколько секунд сверяться
PAUSE = 15  # после изменения ждём, не будет ли ещё
SETTLE = 15 * 60  # столько Google может не показывать только что добавленное
REFUSED = 10 * 365 * 86400  # песню Google не принял: столько не просим о ней снова и не считаем её удалённой
MANY = 20  # удаление большего числа песен за раз требует подтверждения
MUSIC = "10"  # категория «Музыка»
LIKES = "likes"
PAIR = "OFFLOOP1"  # с этого начинается QR-код для второго устройства


class Trouble(Exception):
    """Понятная пользователю причина остановки."""


def merge(local: set[str], remote: set[str], base: dict[str, float], now: float) -> dict[str, set[str]]:
    """Трёхстороннее сравнение. base: что было одинаковым в прошлый раз и когда записано."""
    fresh = {i for i, at in base.items() if now - at < SETTLE}
    return {
        "push": local - remote - base.keys(),
        "unpush": (remote & base.keys()) - local,
        "pull": remote - local - base.keys(),
        "unpull": (local & base.keys()) - remote - fresh,
    }


def seconds(iso: str) -> int:
    parts = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, m, s = (int(x or 0) for x in parts.groups()) if parts else (0, 0, 0, 0)
    return ((d * 24 + h) * 60 + m) * 60 + s


def is_music(video: dict) -> bool:
    s = video["snippet"]
    return s.get("categoryId") == MUSIC or s["channelTitle"].endswith(" - Topic")


def to_song(video: dict) -> dict | None:
    """Ответ YouTube Data API в песню Offloop."""
    s = video["snippet"]
    topic = s["channelTitle"].endswith(" - Topic")  # так подписаны песни YouTube Music
    pictures = s.get("thumbnails") or {}
    picture = pictures.get("maxres") or pictures.get("medium") or pictures.get("default")
    artist, title = s["channelTitle"].removesuffix(" - Topic"), s["title"]
    if not topic and " - " in title:
        artist, title = (x.strip() for x in title.split(" - ", 1))
    return parse({
        "videoId": video["id"], "title": title, "artists": [{"name": artist, "id": s["channelId"]}],
        "videoType": "MUSIC_VIDEO_TYPE_ATV" if topic else "MUSIC_VIDEO_TYPE_OMV",
        "duration_seconds": seconds((video.get("contentDetails") or {}).get("duration", "")),
        "thumbnails": [picture] if picture else [],
    }, any_length=True)


class Google:
    def __init__(self, store: Store, http=None) -> None:
        self.store, self.http = store, http or requests.Session()
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.flow: dict | None = None
        self.token, self.until = "", 0.0
        self.busy, self.error, self.asks, self.rev = False, "", None, 0

    # ---------- вход
    def status(self) -> dict:
        get = self.store.google
        return {
            "client": bool(get("client_id")), "on": bool(get("refresh")), "guest": bool(get("guest")), "account": get("account"), "busy": self.busy,
            "error": self.error, "asks": self.asks, "last": float(get("last") or 0), "rev": self.rev,
            "code": self.flow and self.flow["code"], "url": self.flow and self.flow["url"],
            "lists": self.store.google_lists(),
        }

    def set_client(self, client: str, secret: str) -> None:
        self.disconnect()
        self.store.set_google(client_id=client.strip(), client_secret=secret.strip())

    def _auth(self, path: str, **data) -> dict:
        try:
            r = self.http.post(f"{AUTH}/{path}", data=data, timeout=TIMEOUT)
            answer = r.json()
        except (requests.RequestException, ValueError) as e:
            raise Offline(f"{type(e).__name__}") from e
        return answer

    def connect(self) -> None:
        """Получить код, который человек введёт на странице Google."""
        a = self._auth("device/code", client_id=self.store.google("client_id") or "", scope=SCOPE)
        if "device_code" not in a:
            raise Trouble("Google не принял ключ. Проверь Client ID и тип «TVs and Limited Input devices»")
        self.error = ""
        self.flow = {"device": a["device_code"], "code": a["user_code"],
                     "url": a.get("verification_url") or a.get("verification_uri") or "https://www.google.com/device",
                     "until": time.time() + a.get("expires_in", 1800), "step": a.get("interval", 5)}

    def poll(self) -> bool:
        """Подтвердил ли человек вход. False: ждём дальше."""
        flow = self.flow
        if not flow:
            return True
        if time.time() > flow["until"]:
            self.flow, self.error = None, "Код устарел. Получи новый"
            return True
        a = self._auth("token", client_id=self.store.google("client_id"), client_secret=self.store.google("client_secret"),
                       device_code=flow["device"], grant_type="urn:ietf:params:oauth:grant-type:device_code")
        if self.flow is not flow:  # пока спрашивали, вход отменили
            return True
        if "refresh_token" in a:
            self.token, self.until = a["access_token"], time.time() + a.get("expires_in", 3600) - 60
            self.store.set_google(refresh=a["refresh_token"], account="", guest="")  # войти могли и в другой аккаунт
            self.flow = None
            return True
        if a.get("error") == "slow_down":
            flow["step"] += 5
        elif a.get("error") != "authorization_pending":
            self.flow = None
            self.error = ("Вход отменён" if a.get("error") == "access_denied"
                          else "Google не принял ключ. Проверь Client ID и тип «TVs and Limited Input devices»")
            return True
        return False

    def share(self) -> str:
        """Ключ и вход для QR-кода. Кто его прочитает, получит доступ к YouTube, поэтому показываем только по просьбе."""
        parts = [self.store.google(k) or "" for k in ("client_id", "client_secret", "refresh")]
        if not all(parts):
            raise Trouble("Сначала войди в Google")
        return "|".join([PAIR, *parts])

    def join(self, text: str) -> None:
        """Подключиться по QR-коду другого устройства. Прежний вход забываем, только когда новый проверен."""
        found = re.fullmatch(PAIR + r"\|([\w.-]+\.apps\.googleusercontent\.com)\|([\w-]{10,100})\|([\w/.~+=-]{10,600})", text)
        if not found:
            raise Trouble("Это не QR-код Offloop")
        client, secret, refresh = found.groups()
        a = self._auth("token", client_id=client, client_secret=secret, refresh_token=refresh, grant_type="refresh_token")
        if "access_token" not in a:
            raise Trouble("Этот QR-код больше не действует. Открой на ПК новый")
        with self.lock:
            # отзывать прежний вход нельзя: Google отключил бы и устройство, которое показало код
            self.store.forget_google()
            self.store.set_google(client_id=client, client_secret=secret, refresh=refresh, guest="1")
            self.flow, self.error, self.asks = None, "", None
            self.token, self.until = a["access_token"], time.time() + a.get("expires_in", 3600) - 60

    def disconnect(self) -> None:
        """Забыть вход. Песни и плейлисты остаются и здесь, и в YouTube."""
        # вход, полученный по QR-коду, общий: отзывает его только устройство, где входили
        refresh = None if self.store.google("guest") else self.store.google("refresh")
        self.flow, self.token, self.until, self.error, self.asks = None, "", 0.0, "", None
        with self.lock:
            self.store.forget_google()
        if refresh:
            try:
                self.http.post(f"{AUTH}/revoke", data={"token": refresh}, timeout=TIMEOUT)
            except requests.RequestException as e:
                log.info("Google не узнал об отключении: %s", type(e).__name__)

    # ---------- запросы
    def _bearer(self) -> str:
        if self.until < time.time():
            a = self._auth("token", client_id=self.store.google("client_id"), client_secret=self.store.google("client_secret"),
                           refresh_token=self.store.google("refresh"), grant_type="refresh_token")
            if a.get("error") == "invalid_grant":
                self.store.set_google(refresh="")
                raise Trouble("Google забыл этот вход. Войди ещё раз")
            if "access_token" not in a:
                raise Offline("вход не обновлён")
            self.token, self.until = a["access_token"], time.time() + a.get("expires_in", 3600) - 60
        return self.token

    def call(self, method: str, path: str, body: dict | None = None, **params) -> dict:
        for again in (False, True):
            try:
                r = self.http.request(method, f"{API}/{path}", params=params, json=body, timeout=TIMEOUT,
                                      headers={"Authorization": "Bearer " + self._bearer()})
            except requests.RequestException as e:
                raise Offline(type(e).__name__) from e
            if r.status_code != 401 or again:
                break
            self.until = 0.0
        if r.status_code < 300:
            return r.json() if r.content else {}
        try:
            reason = r.json()["error"]["errors"][0]["reason"]
        except (ValueError, KeyError, IndexError, TypeError):
            reason = ""
        log.info("YouTube API: %s %s, %s %s", method, path, r.status_code, reason)
        if reason in ("quotaExceeded", "dailyLimitExceeded"):
            raise Trouble("Дневной лимит Google исчерпан. Остальное перенесётся завтра")
        if reason in ("accessNotConfigured", "SERVICE_DISABLED"):
            raise Trouble("В проекте Google не включён YouTube Data API v3")
        if reason == "youtubeSignupRequired":
            raise Trouble("У этого аккаунта ещё нет канала YouTube. Создай его и попробуй снова")
        if r.status_code == 404 or reason in ("videoNotFound", "videoRatingDisabled", "playlistItemNotFound"):
            raise KeyError(reason)
        raise Offline(f"HTTP {r.status_code} {reason}")

    def pages(self, path: str, **params) -> list[dict]:
        found, page = [], None
        while True:
            a = self.call("GET", path, maxResults=50, **params, **({"pageToken": page} if page else {}))
            found += a.get("items", [])
            page = a.get("nextPageToken")
            if not page:
                return found

    def videos(self, ids: list[str]) -> dict[str, dict]:
        found = {}
        for n in range(0, len(ids), 50):
            a = self.call("GET", "videos", part="snippet,contentDetails", id=",".join(ids[n : n + 50]), maxResults=50)
            found |= {"yt:" + v["id"]: v for v in a.get("items", [])}
        return found

    def kinds(self, ids) -> dict[str, bool]:
        """Музыка это или обычное видео. Ответ помним: у YouTube спрашиваем один раз."""
        known = self.store.google_kinds()
        fresh = {i: is_music(v) for i, v in self.videos([i[3:] for i in ids if i not in known]).items()}
        self.store.set_google_kinds(fresh)
        return {i: k for i, k in (known | fresh).items() if i in ids}

    # ---------- сверка
    def sync(self, force: bool = False) -> None:
        """Свести любимое и плейлисты. force: человек подтвердил большое удаление."""
        with self.lock:
            if not self.store.google("refresh"):
                return
            self.busy, self.error, self.asks = True, "", None
            try:
                if not self.store.google("account") or not self.store.google("channel"):
                    me = (self.call("GET", "channels", part="snippet", mine="true").get("items") or [{}])[0]
                    channel, before = me.get("id") or "-", self.store.google("channel")
                    if before and before != channel:  # песен прошлого аккаунта здесь нет, но это не значит, что их удалили
                        self.store.forget_google_lists()
                    self.store.set_google(account=me["snippet"]["title"] if me else "Google", channel=channel)
                self._likes(force)
                self._playlists(force)
                self.store.set_google(last=str(time.time()))
            except Trouble as e:
                self.error = str(e)
            except Offline as e:
                log.info("Сверка с Google прервана: %s", e)
                self.error = "Google не отвечает. Попробую позже"
            except KeyError as e:  # плейлист исчез, пока шла сверка
                log.info("Сверка с Google прервана, нет %s", e)
                self.error = "Сверка не удалась. Попробую позже"
            finally:
                self.busy = False

    def _apply(self, key: str, name: str, local: set[str], remote: set[str], acts: dict, force: bool, gone=None) -> None:
        """Применить разницу. Каждый шаг сразу записывается, поэтому обрыв ничего не портит."""
        store, now = self.store, time.time()
        base = store.google_base(key)
        plan = merge(local, remote, base, now)
        if plan["unpull"] and gone:
            plan["unpull"] = gone(plan["unpull"])
        for side in ("unpull", "unpush"):
            size = len(plan[side])
            if size > MANY and size * 2 > len(local if side == "unpull" else remote) and not force:
                self.asks = {"name": name, "count": size, "here": side == "unpull"}
                plan[side] = set()
        same = (local & remote) - base.keys()
        store.set_google_base(key, same, now - SETTLE)
        store.set_google_base(key, base.keys() - local - remote, None)
        if plan["pull"]:
            got = acts["pull"](plan["pull"])
            store.set_google_base(key, got, now - SETTLE)
            self.rev += bool(got)
        if plan["unpull"]:
            acts["unpull"](plan["unpull"])
            store.set_google_base(key, plan["unpull"], None)
            self.rev += 1
        for act in ("push", "unpush"):
            for i in sorted(plan[act]):
                at = time.time()
                try:
                    acts[act](i)
                    if act == "push":  # человек выбрал её в Offloop: значит, музыка, какую бы рубрику ни указал автор
                        store.set_google_kinds({i: True})
                except KeyError as e:  # песню удалили или закрыли: остальные не страдают
                    log.info("Google пропустил %s: %s", i, e)
                    at += REFUSED
                if act == "push":
                    store.set_google_base(key, {i}, at)
                # убранное остаётся в base, пока Google его ещё показывает, иначе песня вернулась бы

    def _likes(self, force: bool) -> None:
        store = self.store
        videos = {"yt:" + v["id"]: v for v in self.pages("videos", part="snippet,contentDetails", myRating="like")
                  if is_music(v)}
        order = {i: n for n, i in enumerate(videos)}

        def pull(ids):
            songs = [s for s in (to_song(videos[i]) for i in ids) if s]
            store.save_tracks(songs)
            banned = {t["id"] for t in store.marked("ban")}
            got = {s["id"] for s in songs} - banned
            now = time.time()
            for i in got:
                store.set_mark(i, "like", True, now - order[i])
            return got

        def gone(ids):
            """Список любимого у Google может быть неполным, поэтому про каждую песню спрашиваем отдельно."""
            left, ids = set(), sorted(ids)
            for n in range(0, len(ids), 50):
                part = ",".join(i[3:] for i in ids[n : n + 50])
                for x in self.call("GET", "videos/getRating", id=part).get("items", []):
                    if x["rating"] != "like":
                        left.add("yt:" + x["videoId"])
            return left

        self._apply(LIKES, "", {t["id"] for t in store.marked("like")}, set(videos), {
            "pull": pull,
            "unpull": lambda ids: [store.set_mark(i, "like", False) for i in ids],
            "push": lambda i: self.call("POST", "videos/rate", id=i[3:], rating="like"),
            "unpush": lambda i: self.call("POST", "videos/rate", id=i[3:], rating="none"),
        }, force, gone)

    def _playlists(self, force: bool) -> None:
        store = self.store
        remote = {p["id"]: p for p in self.pages("playlists", part="snippet,contentDetails", mine="true")}
        local = {p["id"]: p for p in store.playlists()}
        links = {x["remote"]: x for x in store.google_lists()}
        for x in links.values():
            if x["remote"] not in remote or (x["on"] and x["playlist"] and x["playlist"] not in local):
                # список удалили с одной стороны: на другой его не трогаем
                store.set_google_list(x["remote"], on=False, gone=x["remote"] not in remote)
        taken = {x["playlist"] for x in links.values() if x["playlist"]}
        names = {p["name"].casefold(): p["id"] for p in local.values() if p["id"] not in taken}

        for rid, p in remote.items():
            title, count = p["snippet"]["title"], p["contentDetails"]["itemCount"]
            link, items = links.get(rid), None
            if not link:
                twin = names.pop(title.casefold(), None)
                on = twin is not None
                if not on and count:  # чужие видео и лекции сами не добавляем: их можно включить вручную
                    items = self._items(rid)
                    first = self.kinds(list(items)[:50])
                    on = sum(first.values()) * 2 > len(first)
                store.set_google_list(rid, title=title, count=count, on=on, playlist=twin)
            else:
                store.set_google_list(rid, title=title, gone=False, **({} if link["on"] else {"count": count}))
            link = store.google_list(rid)
            if not link["on"]:
                continue
            if not link["playlist"]:
                store.set_google_list(rid, playlist=store.add_playlist(title[:80]))
                link = store.google_list(rid)
                self.rev += 1
            elif link["playlist"] in local and local[link["playlist"]]["name"] != title[:80]:
                if rid in links and links[rid]["title"] == title:  # в YouTube название прежнее: переименовали здесь
                    title = local[link["playlist"]]["name"]
                    # без описания YouTube стёр бы его
                    self.call("PUT", "playlists", {"id": rid, "snippet": {"title": title, "description": p["snippet"].get("description", "")}}, part="snippet")
                    store.set_google_list(rid, title=title)
                else:
                    store.rename_playlist(link["playlist"], title[:80])
                    self.rev += 1
            self._one(rid, link["playlist"], title, self._items(rid) if items is None else items, force)

        known = {x["playlist"] for x in store.google_lists()}
        for p in local.values():
            if p["id"] in known:
                continue
            made = self.call("POST", "playlists", {"snippet": {"title": p["name"]}, "status": {"privacyStatus": "private"}},
                             part="snippet,status")
            store.set_google_list(made["id"], title=p["name"], count=0, on=True, playlist=p["id"])
            self._one(made["id"], p["id"], p["name"], {}, force)

    def _items(self, rid: str) -> dict[str, list[str]]:
        """Песни плейлиста и номера их строк, по порядку."""
        found: dict[str, list[str]] = {}
        for x in self.pages("playlistItems", part="contentDetails", playlistId=rid):
            found.setdefault("yt:" + x["contentDetails"]["videoId"], []).append(x["id"])
        return found

    def _one(self, rid: str, playlist: int, title: str, items: dict[str, list[str]], force: bool) -> None:
        store = self.store
        local = {t["id"] for p in store.playlists() if p["id"] == playlist for t in p["tracks"]}
        # обычные видео в Offloop не нужны: пришедшие раньше убираем, в YouTube они остаются
        videos = {i for i, music in self.kinds(items).items() if not music} - (local - store.google_base(rid).keys())
        for i in videos & local:
            store.set_item(playlist, i, False)
            self.rev += 1
        store.set_google_base(rid, videos, None)
        local -= videos
        items = {i: rows for i, rows in items.items() if i not in videos}
        store.set_google_list(rid, count=len(items))
        order = {i: n for n, i in enumerate(items)}

        def pull(ids):
            songs = [s for s in map(to_song, self.videos([i[3:] for i in ids]).values()) if s]
            store.save_tracks(songs)
            now = time.time()
            for s in songs:
                store.set_item(playlist, s["id"], True, now + order[s["id"]] / 1000)
            return {s["id"] for s in songs}

        def unpush(i):
            for row in items[i]:
                self.call("DELETE", "playlistItems", id=row)

        self._apply(rid, title, local, set(items), {
            "pull": pull,
            "unpull": lambda ids: [store.set_item(playlist, i, False) for i in ids],
            "push": lambda i: self.call("POST", "playlistItems", {"snippet": {
                "playlistId": rid, "resourceId": {"kind": "youtube#video", "videoId": i[3:]}}}, part="snippet"),
            "unpush": unpush,
        }, force)

    # ---------- фон
    def poke(self) -> None:
        """Что-то изменилось: сверить чуть позже."""
        self.wake.set()

    def run(self) -> None:
        """Запасной поток: ждёт подтверждения входа и сверяется, пока приложение открыто."""
        while True:
            try:
                if flow := self.flow:  # вход могут отменить в любой момент
                    time.sleep(flow["step"])
                    try:
                        done = self.poll()
                    except Offline as e:  # связь моргнула: код ещё действует, спрашиваем дальше
                        log.info("Google не ответил про вход: %s", e)
                        continue
                    if done:
                        self.sync()
                    continue
                self.sync()
            except Offline as e:
                log.info("Google не отвечает: %s", e)
            except Exception:  # поток один на всё время работы, он не должен умереть
                log.exception("Сбой сверки с Google")
                self.error = "Сверка не удалась. Попробую позже"
            finally:
                self.store.close()
            if self.wake.wait(EVERY) and not self.flow:
                self.wake.clear()
                time.sleep(PAUSE)
            self.wake.clear()
