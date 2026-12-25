"""YouTube Music: поиск, подборки и звук. Без аккаунта и ключей.

Почему так и чем это грозит: docs/API-LIMITS.md
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from .core import FAR, VERSION
from .engine import Engine

log = logging.getLogger("offloop")
log.getChild("yt").setLevel(logging.ERROR)  # yt-dlp предупреждает о JavaScript на каждой песне
TIMEOUT = 12
MIN_LENGTH, MAX_LENGTH = 60, 12 * 60  # длиннее обычно миксы и сборники
CHUNK = 1024 * 1024  # большие куски YouTube отдаёт медленно
URL_LIFE = 3 * 3600  # адрес звука живёт около шести часов
TRIES = 4  # YouTube иногда случайно отвечает 403, повтор помогает

# разделы YouTube Music, сведённые в наши жанры
GENRES = {
    "electronic": ("Dance & electronic",),
    "hiphop": ("Hip-hop",),
    "rock": ("Rock", "Indie & alternative", "Metal"),
    "pop": ("Pop", "K-Pop"),
    "soul": ("R&B & soul",),
    "jazz": ("Jazz", "Blues"),
    "folk": ("Folk & acoustic", "Country & Americana"),
    "ambient": ("Focus", "Sleep"),
    "classical": ("Classical",),
    "world": ("Latin", "African", "Reggae & caribbean", "Arabic", "Bollywood & Indian"),
}
# темы для миксов: порядок такой же, как на странице, пока человек не выбрал свои
THEMES = {
    "study": ("Focus",), "road": ("Commute",), "sport": ("Workout",), "sleep": ("Sleep",), "party": ("Party",), "rest": ("Chill",),
    "love": ("Romance",), "sad": ("Sad",), "good": ("Feel good",), "energy": ("Energize",), "game": ("Gaming",),
}
# жанры в поиске подробнее, чем у алгоритма: (разделы YouTube Music, наш жанр)
STYLES = {
    "pop": (("Pop",), "pop"), "rock": (("Rock",), "rock"), "indie": (("Indie & alternative",), "rock"), "metal": (("Metal",), "rock"),
    "hiphop": (("Hip-hop",), "hiphop"), "soul": (("R&B & soul",), "soul"), "electronic": (("Dance & electronic",), "electronic"),
    "kpop": (("K-Pop",), "pop"), "jazz": (("Jazz",), "jazz"), "blues": (("Blues",), "jazz"), "classical": (("Classical",), "classical"),
    "ambient": (("Focus", "Sleep"), "ambient"), "folk": (("Folk & acoustic",), "folk"), "country": (("Country & Americana",), "folk"),
    "reggae": (("Reggae & caribbean",), "world"), "latin": (("Latin",), "world"), "african": (("African",), "world"),
    "arabic": (("Arabic",), "world"), "bollywood": (("Bollywood & Indian",), "world"),
    "screen": (("Soundtracks & musicals",), None), "decades": (("Decades",), None),
}
# местные разделы вроде «Ukrainian rock»
LOCAL = {"pop": "pop", "rock": "rock", "hip-hop": "hiphop"}
# праздники: что искать и какие названия плейлистов подходят
HOLIDAY = {
    "newyear": ({"ru": ("новогодние песни", "русские новогодние песни", "песни про зиму и новый год"),
                     "en": ("Christmas hits", "Christmas classics", "modern Christmas songs")},
                re.compile(r"новогод|новый год|новым годом|рождеств|зим|christmas|xmas|holiday|new year", re.I)),
    "love": ({"ru": ("песни о любви", "песни про любовь 14 февраля"), "en": ("Valentine's Day love songs", "best love songs", "love songs classics")},
             re.compile(r"любв|любов|влюбл|love|valentine", re.I)),
    "spooky": ({"ru": ("песни на хэллоуин",), "en": ("Halloween party", "Halloween hits", "Halloween classics")},
               re.compile(r"хэллоуин|хеллоуин|halloween|spooky", re.I)),
}
# музыка из игр и кино: ищется так же, но доступна весь год
WORLDS = {
    "game": ({"ru": ("саундтреки из видеоигр", "музыка из компьютерных игр"),
              "en": ("best video game soundtracks", "video game music", "songs from video games", "retro video game music", "indie game soundtracks")},
             re.compile(r"из (компьютерных |видео ?)?игр|\b(video ?|indie |horror |retro )games?\b.*(music|soundtrack|ost|theme|song)|\bgames? (soundtrack|ost|theme)", re.I)),
    "screen": ({"ru": ("музыка из фильмов", "песни из фильмов", "музыка из сериалов"),
                "en": ("movie soundtracks", "best film scores", "iconic movie songs", "TV show theme songs", "best soundtracks of TV series")},
               re.compile(r"(из|к) ([\w-]+ ){0,3}(кино|фильм|сериал)|\b(movies?|films?|tv)\b.*(soundtrack|score|theme|song)", re.I)),
}
# музыка для игры, а не из игр, а также перепевки и подборки не о том
NOT_WORLD = re.compile(r"для (игр|комфорт)|gaming|study|studying|quiz|worst|\bfan\b|covers?\b|copyright|престол|индийск|childhood|concert", re.I)
UNFIT = re.compile(r"детск|для детей|\bkids?\b|children|toddler|nursery|караоке|karaoke|bollywood|hindi|tamil|telugu|punjabi", re.I)
# песни и официальные клипы: в плейлистах YouTube часто стоит клип, берём из него только звук
MUSIC = {"MUSIC_VIDEO_TYPE_ATV", "MUSIC_VIDEO_TYPE_OMV"}
CLIP_WORDS = re.compile(r"\s*[(\[][^)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|hd|4k|клип)\b[^)\]]*[)\]]", re.I)
# второй способ, если обычный не дал звука. Ему нужен JavaScript: работает на ПК, где есть Node или Deno
SPARE = {"js_runtimes": {"deno": {}, "node": {}}, "remote_components": ["ejs:github"], "extractor_args": {"youtube": {"player_client": ["tv_samsung"]}}}
NO_ANSWER = re.compile(r"unable to download|timed? ?out|rate.?limit|\b429\b", re.I)  # нет связи: другой способ не поможет
# виноват не трек, а связь, лимит запросов или устаревшая yt-dlp
NOT_THE_SONG = re.compile(r"not a bot|rate.?limit|\b429\b|try again|requested format|unable to download|timed? ?out", re.I)


class Offline(Exception):
    """Нет связи или сервис не отвечает."""


class Gone(Exception):
    """Песню нельзя сыграть: удалена или закрыта."""


def seconds(t: dict) -> int:
    if t.get("duration_seconds"):
        return int(t["duration_seconds"])
    total = 0
    for part in str(t.get("length") or t.get("duration") or "0").split(":"):
        total = total * 60 + (int(part) if part.isdigit() else 0)
    return total


def number(text) -> int:
    """«1.6B plays» в число."""
    m = re.match(r"([\d.,]+)\s*([KMB]?)", str(text or ""))
    try:
        return int(float(m[1].replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m[2]]) if m else 0
    except ValueError:
        return 0


def parse(t: dict, genre: str | None = None, any_length: bool = False) -> dict | None:
    """Ответ YouTube Music в песню Offloop. None: не подходит."""
    video, title, length = t.get("videoId"), (t.get("title") or "").strip(), seconds(t)
    artists = [a for a in t.get("artists") or [] if a.get("name")]
    if t.get("videoType") == "MUSIC_VIDEO_TYPE_OMV" and artists:  # «Артист - Песня (Official Video)»
        title = CLIP_WORDS.sub("", title).strip()
        if title.lower().startswith(artists[0]["name"].lower() + " - "):
            title = title[len(artists[0]["name"]) + 3 :].strip()
    if (
        not video
        or not title
        or not artists
        or t.get("isAvailable") is False
        or t.get("videoType") not in MUSIC  # без любительских видео и подкастов
        or not length
        or not (any_length or MIN_LENGTH <= length <= MAX_LENGTH)
    ):
        return None
    pictures = t.get("thumbnails") or t.get("thumbnail") or []
    return {
        "id": "yt:" + video,
        "title": title,
        "artist": ", ".join(a["name"] for a in artists),
        "artist_id": "yt:" + artists[0]["id"] if artists[0].get("id") else "",
        "mood": None,
        "genre": genre,
        "duration": length,
        "art": big(pictures[-1]["url"]) if pictures else None,
        "link": "https://music.youtube.com/watch?v=" + video,
    }


URL = re.compile(r"(https?://|www\.)\S+|\S+@\S+\.\w+|\b(bit\.ly|linktr\.ee|lnk\.to|smarturl\.it)/\S*", re.I)
SOURCE = re.compile(r"wikipedia|википеди|creative ?commons", re.I)  # откуда взят текст: по лицензии это нужно показывать


def clean(about: str) -> str:
    """Описание артиста без рекламных строк со ссылками."""
    lines = []
    for line in (about or "").splitlines():
        if URL.search(line) and not SOURCE.search(line):
            line = re.sub(r"\s{2,}", " ", URL.sub("", line)).strip() if len(line) > 300 else ""
            if not line:
                continue
        lines.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text if any(c.isalpha() for c in SOURCE.sub("", text)) else ""


def releases(a: dict) -> list[dict]:
    """Альбомы и синглы артиста, сначала новые."""
    found = {}
    for kind in ("singles", "albums"):  # в один год сингл обычно новее альбома
        for x in (a.get(kind) or {}).get("results") or []:
            if x.get("browseId"):
                art = x["thumbnails"][-1]["url"] if x.get("thumbnails") else None
                found.setdefault(x["browseId"], {"id": x["browseId"], "title": x.get("title") or "", "year": number(x.get("year")),
                                                 "single": kind == "singles", "art": big(art) if art else None})
    return sorted(found.values(), key=lambda r: -r["year"])


def big(url: str) -> str:
    return re.sub(r"=w\d+-h\d+", "=w480-h480", url)


def walk(node, key: str):
    """Все значения с таким ключом на любой глубине ответа."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                yield v
            yield from walk(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v, key)


def parse_lists(answer: dict) -> list[dict]:
    """Плейлисты раздела. Разбор из ytmusicapi падает, если среди них попался клип."""
    found = {}
    for item in walk(answer, "musicTwoRowItemRenderer"):
        run = ((item.get("title") or {}).get("runs") or [{}])[0]
        target = next((b for b in walk(run, "browseId") if b.startswith("VL")), None)
        if target:
            art = next((t[-1]["url"] for t in walk(item, "thumbnails") if t), None)
            found.setdefault(target[2:], {"id": target[2:], "title": run["text"], "art": big(art) if art else None})
    return list(found.values())


class YouTube:
    def __init__(self, api=None, engine: Engine | None = None) -> None:
        self.http = requests.Session()
        self.engine = engine
        self._api = self._russian = api
        self._lock = threading.Lock()
        self._sections: dict[str, str] = {}
        self._sections_lock = threading.Lock()
        self._lists: dict[str, list[dict]] = {}
        self._urls: dict[str, tuple[dict, float]] = {}
        self._busy: dict[str, threading.Lock] = {}

    def _ask(self, what):
        """Запрос к YouTube Music. Любой сбой означает, что сейчас ответа нет."""
        try:
            with self._lock:
                if self._api is None:
                    from ytmusicapi import YTMusic

                    self._api = YTMusic()
            return what(self._api)
        except Exception as e:  # библиотека бросает разные ошибки, если ответ изменился
            if not isinstance(e, requests.RequestException):
                log.warning("YouTube Music ответил непонятно: %r", e)
            raise Offline(f"{type(e).__name__}: {e}"[:300]) from e

    # ---------- поиск и подборки
    def search(self, text: str) -> list[dict]:
        found = self._ask(lambda api: api.search(text, filter="songs", limit=40))
        tracks = [p for p in map(parse, found) if p]
        if not VERSION.search(text):  # сортировка устойчивая: порядок YouTube внутри групп сохраняется
            tracks.sort(key=lambda t: bool(VERSION.search(t["title"])))
        return tracks

    def radio(self, video: str) -> list[dict]:
        found = self._ask(lambda api: api.get_watch_playlist(video, radio=True, limit=50))["tracks"]
        return [p for p in map(parse, found) if p and p["id"] != "yt:" + video]

    def explore(self, video: str, rng=random) -> dict[str, tuple[dict, int]]:
        """Похожие песни и их место в списке. Радио всегда отдаёт один список, поэтому идём ещё на шаг от случайных песен из него."""
        near = self.radio(video)
        found = {t["id"]: (t, n) for n, t in reversed(list(enumerate(near)))}
        with ThreadPoolExecutor(2) as pool:
            hops = [pool.submit(self.radio, t["id"][3:]) for t in rng.sample(near, min(2, len(near)))]
        for hop in hops:
            if not hop.exception():
                far = [(t, FAR + n) for n, t in enumerate(hop.result())]
                for t, rank in far:
                    if t["id"] != "yt:" + video:
                        found.setdefault(t["id"], (t, rank))
        return found

    def sections(self) -> dict[str, str]:
        with self._sections_lock:  # ответы бывают разными: список один на всех и потом не меняется
            if not self._sections:
                answer = self._ask(lambda api: api.get_mood_categories())
                self._sections = {i["title"]: i["params"] for part in answer.values() for i in part}
            return self._sections

    def local_styles(self) -> dict[str, str]:
        """Разделы страны слушателя и наш жанр: {"Ukrainian rock": "rock"}."""
        known = {n for names in GENRES.values() for n in names}
        return {n: LOCAL[n.lower().split()[-1]] for n in self.sections() if n not in known and n.lower().split()[-1] in LOCAL}

    def lists(self, group: tuple[str, ...], local: str | None = None) -> list[dict]:
        """Готовые плейлисты из разделов YouTube Music."""
        sections = self.sections()
        names = [n for n in group if n in sections]
        names += [n for n, genre in self.local_styles().items() if genre == local]
        found: list[list[dict]] = []
        for name in names:
            if name not in self._lists:
                body = {"browseId": "FEmusic_moods_and_genres_category", "params": sections[name]}
                self._lists[name] = self._ask(lambda api: parse_lists(api._send_request("browse", body)))
            found.append(self._lists[name])
        # по очереди из каждого раздела, чтобы первый не вытеснил остальные
        longest = max(map(len, found), default=0)
        return list({p["id"]: p for n in range(longest) for part in found for p in part[n : n + 1]}.values())

    def genre_lists(self, genre: str) -> list[dict]:
        return self.lists(GENRES[genre], genre)

    def playlist(self, playlist: str, genre: str | None = None) -> list[dict]:
        found = self._ask(lambda api: api.get_playlist(playlist, limit=100))["tracks"]
        return [p for p in (parse(t, genre) for t in found) if p]

    def whole(self, playlist: str) -> tuple[str, list[dict], int]:
        """Чужой плейлист целиком: название, песни и сколько в нём всего."""
        found = self._ask(lambda api: api.get_playlist(playlist, limit=1000))
        tracks = [p for t in found["tracks"] if (p := parse(t, any_length=True))]
        return found.get("title") or "", list({t["id"]: t for t in tracks}.values()), len(found["tracks"])

    def songs_of(self, genre: str, rng=random) -> list[dict]:
        """Песни из двух случайных плейлистов жанра."""
        lists = self.genre_lists(genre)
        return [t for p in rng.sample(lists, min(2, len(lists))) for t in self.playlist(p["id"], genre)]

    def themed(self, theme: str, rng=random) -> list[dict]:
        """Песни на тему из нескольких плейлистов. Первые в разделе самые подходящие, остальные дают разнообразие."""
        festive = [fits for _, fits in HOLIDAY.values()]
        lists = [p for p in self.lists(THEMES[theme])
                 if not UNFIT.search(p["title"]) and (theme == "love" or not any(f.search(p["title"]) for f in festive))]
        first, rest = lists[:12], lists[12:]
        chosen = rng.sample(first, min(4, len(first))) + rng.sample(rest, min(3, len(rest)))

        def one(p):
            try:
                return self.playlist(p["id"])
            except Offline as e:
                return e

        with ThreadPoolExecutor(4) as pool:
            parts = list(pool.map(one, chosen))
        good = [p for p in parts if not isinstance(p, Offline)]
        if parts and not good:
            raise parts[0]
        return list({t["id"]: t for part in good for t in part}.values())

    def holiday(self, name: str, lang: str = "ru") -> dict[str, tuple[dict, int]]:
        """Песни праздника, игр или кино и в скольких подборках каждая встретилась. По-русски ищем и русские, и зарубежные."""
        words, fits = (HOLIDAY | WORLDS)[name]
        wrong = [NOT_WORLD, *(f for _, f in HOLIDAY.values())] if name in WORLDS else []
        asks = [*(words["ru"] if lang == "ru" else ()), *words["en"]]

        def quiet(work, *args):
            try:
                return work(*args)
            except Offline as e:
                return e

        def find(text):
            found = self._ask(lambda api: api.search(text, filter="playlists", limit=20))
            good = [p for p in found if fits.search(p.get("title") or "") and not any(x.search(p["title"]) for x in (UNFIT, *wrong))]
            return [p["browseId"].removeprefix("VL") for p in good if p.get("browseId")][:5]

        with ThreadPoolExecutor(6) as pool:
            parts = list(pool.map(lambda text: quiet(find, text), asks))
            ids = dict.fromkeys(i for part in parts if not isinstance(part, Offline) for i in part)
            lists = list(pool.map(lambda i: quiet(self.playlist, i), ids))
        trouble = next((x for x in [*parts, *lists] if isinstance(x, Offline)), None)
        found: dict[str, tuple[dict, int]] = {}
        for tracks in lists:
            by_artist: dict[str, int] = {}
            for t in {t["id"]: t for t in tracks}.values() if not isinstance(tracks, Offline) else ():
                who = t["artist_id"] or t["artist"]
                by_artist[who] = by_artist.get(who, 0) + 1
                if by_artist[who] <= 3 and not VERSION.search(t["title"]):  # авторы часто собирают плейлист из одних своих песен
                    found[t["id"]] = t, found.get(t["id"], (t, 0))[1] + 1
        if not found and trouble:
            raise trouble
        return found

    def _about(self, channel: str) -> str | None:
        """Описание по-русски. Остальное в русском ответе разбирается хуже."""
        try:
            if self._russian is None:
                from ytmusicapi import YTMusic

                self._russian = YTMusic(language="ru")
            return self._russian.get_artist(channel).get("description")
        except Exception as e:
            log.info("Описание по-русски не получено: %r", e)
            return None

    def artist(self, channel: str, lang: str = "ru") -> dict:
        """Страница артиста: описание, популярные песни, похожие артисты."""
        channel = channel.removeprefix("yt:")
        with ThreadPoolExecutor(1) as pool:
            about = pool.submit(self._about, channel) if lang == "ru" else None
            a = self._ask(lambda api: api.get_artist(channel))
        a["description"] = about and about.result() or a.get("description")
        songs = a.get("songs") or {}
        tracks = [p for p in map(parse, songs.get("results") or []) if p]
        if songs.get("browseId"):  # на самой странице только пять песен
            try:
                tracks = self.playlist(songs["browseId"].removeprefix("VL")) or tracks
            except Offline:
                pass
        near = (a.get("related") or {}).get("results") or []

        def picture(x):
            return big(x["thumbnails"][-1]["url"]) if x.get("thumbnails") else None

        return {
            "id": "yt:" + channel, "name": a.get("name"), "about": clean(a.get("description")), "releases": releases(a),
            "listeners": a.get("monthlyListeners"), "art": picture(a), "tracks": tracks[:50],
            "similar": [{"id": "yt:" + x["browseId"], "title": x["title"], "art": picture(x)} for x in near if x.get("browseId")],
        }

    # ---------- открытия
    def brief(self, channel: str) -> dict:
        """Коротко об артисте: сколько слушателей, свежие синглы, похожие артисты и где лежат песни."""
        a = self._ask(lambda api: api.get_artist(channel.removeprefix("yt:")))
        near = (a.get("related") or {}).get("results") or []
        singles = (a.get("singles") or {}).get("results") or []
        return {
            "id": channel, "listeners": number(a.get("monthlyListeners")), "songs": (a.get("songs") or {}).get("browseId") or "",
            "singles": [{"id": s["browseId"], "title": s.get("title") or "", "year": number(s.get("year"))} for s in singles if s.get("browseId")],
            "near": [{"id": "yt:" + x["browseId"], "fans": number(x.get("subscribers"))} for x in near if x.get("browseId")],
        }

    def songs(self, playlist: str) -> list[dict]:
        """Популярные песни артиста и сколько раз их слушали."""
        found = self._ask(lambda api: api.get_playlist(playlist.removeprefix("VL"), limit=20))["tracks"]
        return [p | {"plays": number(t.get("views"))} for t in found if (p := parse(t))]

    def release(self, album: str) -> list[dict]:
        """Песни альбома или сингла."""
        a = self._ask(lambda api: api.get_album(album))
        return [p for t in a["tracks"] if (p := parse(t | {"thumbnails": t.get("thumbnails") or a.get("thumbnails")}))]

    def album(self, album: str) -> dict:
        """Страница альбома: все песни, даже короткие вступления."""
        a = self._ask(lambda api: api.get_album(album))
        pictures = a.get("thumbnails") or []
        tracks = [parse(t | {"thumbnails": t.get("thumbnails") or pictures}, any_length=True) for t in a["tracks"]]
        return {"id": album, "title": a.get("title") or "", "year": number(a.get("year")), "art": big(pictures[-1]["url"]) if pictures else None,
                "single": a.get("type") == "Single", "artist": ", ".join(x["name"] for x in a.get("artists") or [] if x.get("name")),
                "tracks": [t for t in tracks if t]}

    def latest(self) -> list[dict]:
        """Общая страница новинок. Альбомы не берём: там бывают сборники и саундтреки."""
        answer = self._ask(lambda api: api._send_request("browse", {"browseId": "FEmusic_new_releases_albums"}))
        found = []
        for item in walk(answer, "musicTwoRowItemRenderer"):
            title, about = (((item.get(k) or {}).get("runs") or [{}])[0] for k in ("title", "subtitle"))
            album = next((i for i in walk(title, "browseId") if i.startswith("MPRE")), None)
            if album and about.get("text") == "Single":
                found.append({"id": album, "title": title.get("text") or ""})
        return found

    # ---------- звук
    def loudness(self, track_id: str) -> float | None:
        """Громкость всей песни в LUFS: YouTube измерил её сам. Обычно от -18 (тихая) до -5 (громкая)."""
        body = {"videoId": track_id.removeprefix("yt:"),
                "playbackContext": {"contentPlaybackContext": {"signatureTimestamp": int(time.time() // 86400) - 1}}}
        config = self._ask(lambda api: (api._send_request("player", body).get("playerConfig") or {}).get("audioConfig") or {})
        value = config.get("trackAbsoluteLoudnessLkfs")
        if value is None and "loudnessDb" in config:
            value = config["loudnessDb"] + config.get("loudnessTargetLkfs", -7)
        return round(value, 1) if isinstance(value, (int, float)) else None

    def _extract(self, video: str, refused: Offline | None = None) -> dict:
        """Обычный способ, потом запасной, потом свежая yt-dlp. refused: обычный дал адрес, но звука по нему нет."""
        problem = refused
        try:
            if not refused:
                return self._pull(video)
        except Offline as e:
            if NO_ANSWER.search(str(e)) or not self.engine:
                raise
            problem = e
        log.info("Обычный способ не дал звука: %s", problem)
        try:
            return self._pull(video, SPARE)
        except (Offline, Gone):
            if not self.engine.renew():
                raise problem
        return self._pull(video)

    def _pull(self, video: str, more: dict | None = None) -> dict:
        if not self.engine:
            return self._read(video, more or {})
        with self.engine.using():
            return self._read(video, more or {})

    @staticmethod
    def _read(video: str, more: dict) -> dict:
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import YoutubeDLError

        options = {
            "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "cachedir": False,
            "socket_timeout": TIMEOUT, "logger": log.getChild("yt"),
            "format": "bestaudio[ext=m4a][protocol=https]/bestaudio[protocol=https]", **more,
        }
        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info("https://music.youtube.com/watch?v=" + video, download=False)
        except YoutubeDLError as e:
            cause = (getattr(e, "exc_info", None) or (None, None))[1]
            if getattr(cause, "expected", False) and not NOT_THE_SONG.search(str(e)):
                raise Gone(str(e)) from e
            raise Offline(str(e)) from e
        return {"url": info["url"], "headers": info.get("http_headers") or {},
                "mime": "audio/mp4" if info.get("ext") == "m4a" else "audio/webm"}

    def sound(self, track_id: str, again: bool = False, refused: Offline | None = None) -> dict:
        """Адрес звука. again: старый адрес не сработал."""
        video = track_id.removeprefix("yt:")
        with self._lock:
            busy = self._busy.setdefault(video, threading.Lock())
        with busy:
            known, until = self._urls.get(video, (None, 0))
            if again or until < time.time():
                known = self._extract(video, refused) if refused else self._extract(video)
                with self._lock:
                    if len(self._urls) > 200:
                        self._urls.clear()
                    self._urls[video] = known, time.time() + URL_LIFE
            return known

    def chunk(self, track_id: str, start: int, end: int | None = None) -> tuple[bytes, int, str]:
        """Кусок звука, длина всей песни и тип. end включительно."""
        last = start + CHUNK - 1 if end is None else min(end, start + CHUNK - 1)
        why = ""
        for n in range(TRIES + 1):
            refused = None
            if n == TRIES:
                if not self.engine or why != "HTTP 403":
                    break
                refused = Offline(why)  # отказ каждый раз: YouTube что-то поменял, ищем другой способ
            sound = self.sound(track_id, again=n >= 2, refused=refused)  # сначала тот же адрес, потом новый
            try:
                r = self.http.get(sound["url"], headers={**sound["headers"], "Range": f"bytes={start}-{last}"}, timeout=TIMEOUT)
            except requests.RequestException as e:
                why = str(e)
                continue
            size = re.fullmatch(r"bytes \d+-\d+/(\d+)", r.headers.get("Content-Range", ""))
            if r.status_code == 206 and size and r.content:
                return r.content, int(size[1]), sound["mime"]
            if r.status_code == 416:
                raise ValueError("за концом песни")
            why = f"HTTP {r.status_code}"
            time.sleep(0.3 * n)
        raise Offline("звук не открылся: " + why)

    def works(self, track_id: str) -> bool:
        try:
            self.sound(track_id, again=True)
            self.chunk(track_id, 0, 1)
        except Gone:
            return False
        return True
