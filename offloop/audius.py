"""Audius: открытый каталог музыки. Ключ и вход не нужны.

Правила и открытые вопросы: docs/API-LIMITS.md
"""

from __future__ import annotations

import random

import requests

API = "https://api.audius.co/v1"
TIMEOUT = 12
MAX_LENGTH = 12 * 60  # длиннее обычно диджейские миксы и подкасты
MIN_LENGTH = 60
MIN_PLAYS = 300  # отсекает пробные загрузки

# настроения Audius, сведённые в шесть групп
MOODS = {
    "calm": ("Peaceful", "Easygoing", "Tender", "Romantic", "Sensual"),
    "sad": ("Melancholy", "Sentimental", "Yearning"),
    "happy": ("Upbeat", "Excited"),
    "energy": ("Energizing", "Empowering", "Stirring", "Rowdy"),
    "dark": ("Brooding", "Cool", "Sophisticated", "Serious"),
    "angry": ("Aggressive", "Defiant", "Fiery", "Gritty"),
}
GENRES = {
    "electronic": (
        "Electronic", "House", "Techno", "Trap", "Dubstep", "Drum & Bass", "Deep House", "Tech House", "Trance",
        "Future Bass", "Future House", "Progressive House", "Tropical House", "Electro", "Jungle", "Hardstyle",
        "Glitch Hop", "Jersey Club", "Moombahton", "Vaporwave"),
    "hiphop": ("Hip-Hop/Rap", "Lo-Fi"),
    "rock": ("Rock", "Alternative", "Metal", "Punk"),
    "pop": ("Pop", "Hyperpop"),
    "soul": ("R&B/Soul", "Funk", "Disco"),
    "jazz": ("Jazz", "Blues"),
    "folk": ("Folk", "Acoustic", "Country"),
    "ambient": ("Ambient", "Downtempo", "Experimental", "Soundtrack"),
    "classical": ("Classical",),
    "world": ("World", "Latin", "Reggae", "Dancehall"),
}
NOT_MUSIC = {"Podcasts", "Audiobooks", "Spoken Word", "Comedy", "Kids"}
MOOD_OF = {raw: group for group, raws in MOODS.items() for raw in raws}
GENRE_OF = {raw: group for group, raws in GENRES.items() for raw in raws}


class Offline(Exception):
    """Нет связи с Audius."""


def parse(t: dict) -> dict | None:
    """Ответ Audius в песню Offloop. None: песня не подходит."""
    access = t.get("access") or {}
    length = t.get("duration") or 0
    if (
        not t.get("is_streamable")
        or not access.get("stream", True)
        or t.get("is_delete")
        or t.get("is_unlisted")
        or t.get("is_stream_gated")
        or t.get("genre") in NOT_MUSIC
        or not MIN_LENGTH <= length <= MAX_LENGTH
        or not (t.get("title") or "").strip()
    ):
        return None
    user, art = t.get("user") or {}, t.get("artwork") or {}
    key = (t.get("musical_key") or "").lower()
    bpm = t.get("bpm") or 0
    return {
        "id": "audius:" + t["id"],
        "title": t["title"].strip(),
        "artist": (user.get("name") or user.get("handle") or "Неизвестный артист").strip(),
        "artist_id": "audius:" + str(user.get("id") or t.get("user_id") or ""),
        "mood": MOOD_OF.get(t.get("mood")),
        "tempo": float(bpm) if 40 <= bpm <= 240 else None,
        "genre": GENRE_OF.get(t.get("genre")),
        "mode": "minor" if "minor" in key else "major" if "major" in key else None,
        "plays": t.get("play_count") or 0,
        "duration": length,
        "art": art.get("480x480"),
        "mirrors": " ".join(m for m in art.get("mirrors") or [] if m.startswith("https://")),
        "link": "https://audius.co" + t["permalink"] if t.get("permalink") else None,
        "license": t.get("license"),
    }


class Audius:
    def __init__(self) -> None:
        self.http = requests.Session()

    def _get(self, path: str, params: dict) -> list[dict]:
        try:
            r = self.http.get(f"{API}/{path}", params=params, timeout=TIMEOUT)
            r.raise_for_status()
            return r.json().get("data") or []
        except (requests.RequestException, ValueError) as e:
            raise Offline(str(e)) from e

    def search(self, text: str) -> list[dict]:
        found = self._get("tracks/search", {"query": text, "limit": 50})
        return [p for p in map(parse, found) if p]

    def candidates(
        self,
        mood: str | None = None,
        tempo: float | None = None,
        genre: str | None = None,
        offset: int | None = None,
        rng: random.Random | None = None,
    ) -> list[dict]:
        """100 песен с нужными чертами из случайного места каталога, чтобы не ходить по одним хитам."""
        params: dict = {"limit": 100, "sort_method": "popular"}
        if mood:
            params["mood"] = list(MOODS[mood])
        if genre:
            params["genre"] = list(GENRES[genre])
        if tempo:
            params["bpm_min"], params["bpm_max"] = round(tempo - 8), round(tempo + 8)
        filters = sum(map(bool, (mood, tempo, genre)))
        spread = {0: 2000, 1: 1200, 2: 300, 3: 0}[filters]
        params["offset"] = (rng or random).randrange(0, spread + 1, 100) if offset is None else offset
        found = self._get("tracks/search", params)
        return [p for p in map(parse, found) if p and p["plays"] >= MIN_PLAYS]

    def stream_url(self, track_id: str) -> str:
        return f"{API}/tracks/{track_id.removeprefix('audius:')}/stream"

    def works(self, track_id: str) -> bool:
        """Отдаёт ли Audius звук. Offline: проверить не удалось."""
        try:
            r = self.http.get(self.stream_url(track_id), headers={"Range": "bytes=0-1"}, timeout=TIMEOUT, stream=True)
            r.close()
        except requests.RequestException as e:
            raise Offline(str(e)) from e
        if r.status_code >= 500 or r.status_code == 429:
            raise Offline(f"HTTP {r.status_code}")
        return r.ok
