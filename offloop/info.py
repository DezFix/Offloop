"""Сведения о песне из открытых баз: Deezer (альбом, год, жанр) и LRCLIB (текст). Ключи не нужны."""

from __future__ import annotations

import re

import requests

from .youtube import Offline

TIMEOUT = 10
AGENT = {"User-Agent": "Offloop (personal music player)"}
GENRES = {
    "rock": ("Rock", "Alternative", "Metal", "Indie Rock", "Hard Rock", "Indie"), "pop": ("Pop", "Indie Pop", "K-Pop"),
    "hiphop": ("Rap/Hip Hop",), "electronic": ("Dance", "Electro", "Techno/House"), "soul": ("R&B", "Soul & Funk"),
    "jazz": ("Jazz", "Blues"), "folk": ("Folk", "Country", "Singer & Songwriter"), "classical": ("Classical", "Opera"),
    "world": ("Latin Music", "African Music", "Reggae", "Asian Music", "Brazilian Music", "Indian Music", "Arabic Music"),
}
GENRE_OF = {name: group for group, names in GENRES.items() for name in names}


def plain(text: str) -> str:
    """Название без скобок, feat. и знаков, чтобы сравнивать разные базы."""
    text = re.sub(r"\(.*?\)|\[.*?\]|\b(feat|ft)\b.*", " ", text.lower())
    return re.sub(r"[\W_]+", "", text)


def fits(track: dict, title: str, artist: str, seconds: float) -> bool:
    """Та же ли это песня. Имена артистов бывают латиницей, поэтому хватает названия и длины."""
    gap = abs(track["duration"] - (seconds or 0))
    names = [plain(a) for a in track["artist"].split(",")]
    same_title = plain(track["title"]) == plain(title) != ""
    return (same_title and gap <= 8) or (gap <= 3 and plain(artist) in names)


class Info:
    def __init__(self) -> None:
        self.http = requests.Session()

    def _get(self, url: str, **params) -> dict | list:
        try:
            r = self.http.get(url, params=params, timeout=TIMEOUT, headers=AGENT)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            raise Offline(f"{type(e).__name__}: {e}"[:200]) from e
        if isinstance(data, dict) and data.get("error"):  # Deezer сообщает о лимите внутри обычного ответа
            raise Offline(str(data["error"])[:200])
        return data

    def facts(self, track: dict) -> dict:
        """Альбом, год, жанр. Пустой словарь: база не знает эту песню."""
        first = track["artist"].split(",")[0]
        found = self._get("https://api.deezer.com/search", q=f"{first} {track['title']}", limit=8).get("data") or []
        albums = {}
        for x in found:
            if fits(track, x["title"], x["artist"]["name"], x["duration"]):
                albums.setdefault(x["album"]["id"], x)
        if not albums:
            return {}
        # песня бывает в сборниках и переизданиях: нужен самый ранний выпуск
        dated = [(self._get(f"https://api.deezer.com/track/{x['id']}").get("release_date") or "", x)
                 for x in list(albums.values())[:4]]
        date, hit = min(dated, key=lambda d: d[0] if d[0] > "1900" else "9999")
        album = self._get(f"https://api.deezer.com/album/{hit['album']['id']}")
        names = [g["name"] for g in (album.get("genres") or {}).get("data", [])]
        return {
            "album": album.get("title"),
            "year": date[:4] if date[:4] > "1900" else None,
            "label": album.get("label"),
            "genres": names,
            "genre": next((GENRE_OF[n] for n in names if n in GENRE_OF), None),
            "link": hit.get("link"),
        }

    def lyrics(self, track: dict) -> dict:
        """Текст песни, по возможности со временем строк."""
        first = track["artist"].split(",")[0]
        found = self._get("https://lrclib.net/api/search", track_name=track["title"], artist_name=first)
        good = [x for x in found if fits(track, x.get("trackName") or "", x.get("artistName") or "", x.get("duration"))]
        good.sort(key=lambda x: (not x.get("syncedLyrics"), abs(track["duration"] - (x.get("duration") or 0))))
        if not good:
            return {}
        best = good[0]
        lines = []
        for line in (best.get("syncedLyrics") or "").splitlines():
            times = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", line)
            text = re.sub(r"\[[\d:.]+\]", "", line).strip()
            lines += [[int(m) * 60 + float(s), text] for m, s in times]
        return {"lines": sorted(lines), "text": best.get("plainLyrics") or "", "instrumental": bool(best.get("instrumental"))}
