"""Артисты, чью музыку делает ИИ: открытые списки и правило, по которому песня считается такой.

Списки знают артистов по страницам Spotify, а у нас YouTube Music, поэтому сравниваем имена. Имя не уникально:
настоящие AURORA и Diesel делят его с ИИ-проектами. Поэтому длинного имени достаточно, а у короткого должна совпасть и песня.
На 7418 артистах из плейлистов YouTube Music такое правило не ошиблось ни разу (25.12.2026).

loved.music (https://loved.music) и Soul Over AI (https://souloverai.com), лицензия CC BY 4.0.
"""

from __future__ import annotations

import re

import requests

LOVED = "https://raw.githubusercontent.com/gounetmusic/loved-music-ai-artists/main/ai-artists.json"
SOUL = "https://raw.githubusercontent.com/xoundbyte/soul-over-ai/main/dist/artists.json"
DAYS = 7  # как часто обновлять
ENOUGH = 500  # короче список быть не может: значит, ответ изменился


def norm(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def sure(name: str) -> bool:
    """Достаточно ли редкое имя, чтобы не спутать с настоящим артистом."""
    return len(name) >= 10 or (" " in name and len(name) >= 7)


def fetch(http=requests) -> dict | None:
    """{"names": [...], "songs": ["имя|песня", ...]}. None: списки не ответили или изменились."""
    names, songs = set(), set()
    for url in (LOVED, SOUL):
        try:
            r = http.get(url, headers={"User-Agent": "Offloop"}, timeout=30)
            r.raise_for_status()
            data = r.json()
            for artist in data["artists"] if isinstance(data, dict) else data:
                who = norm(artist["name"])
                if not who or artist.get("removed"):
                    continue
                if sure(who):
                    names.add(who)
                songs |= {f"{who}|{title}" for t in artist.get("tracks") or [] if (title := norm(t["title"]))}
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            continue  # хватит и одного списка
    return {"names": sorted(names), "songs": sorted(songs)} if len(names) >= ENOUGH else None


def matches(artist: str, title: str, names: frozenset[str], songs: frozenset[str]) -> bool:
    whole, first = norm(artist), norm(artist.split(", ")[0])
    return whole in names or first in names or f"{first}|{norm(title)}" in songs
