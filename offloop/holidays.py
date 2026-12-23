"""Праздничные «Удиви меня»: когда какой праздник и какую его песню включить.

Как и в core.py, здесь только расчёты: без сети и базы.
"""

from __future__ import annotations

import random
from datetime import date, datetime

from .core import ARTIST_GAP, Track, artist_names, song_key

# первый и последний день: (месяц, день)
HOLIDAYS = {
    "newyear": ((12, 1), (1, 14)),
    "love": ((2, 7), (2, 14)),
    "spooky": ((10, 24), (10, 31)),
}
# эти песни вне праздника не нужны. Песни о любви хороши всегда
ONLY_THEN = ("newyear", "spooky")


def current(day: date) -> str | None:
    """Какой сейчас праздник."""
    now = (day.month, day.day)
    for name, (first, last) in HOLIDAYS.items():
        if first <= now <= last if first <= last else now >= first or now <= last:
            return name
    return None


def started(name: str, day: date) -> float:
    """Когда начался этот праздник. Новый год в январе начался ещё в прошлом году."""
    first = HOLIDAYS[name][0]
    return datetime(day.year - ((day.month, day.day) < first), *first).timestamp()


def choose(
    songs: list[tuple[Track, int]], heard: dict[str, float], skip: frozenset[str], rng: random.Random | None = None
) -> Track | None:
    """Песня праздника. songs: песня и в скольких подборках она есть, heard: что звучало с начала праздника и когда."""
    rng = rng or random.Random()
    songs = [(t, n) for t, n in songs if t.id not in skip]
    played = sorted((t for t, _ in songs if t.id in heard), key=lambda t: heard[t.id])
    fresh = [(t, n) for t, n in songs if t.id not in heard]
    if not fresh:
        return played[0] if played else None  # прозвучали все: начинаем с самой давней
    titles = {song_key(t)[0] for t in played}  # у праздничных песен десятки перепевок
    artists = {a for t in played[-ARTIST_GAP:] for a in artist_names(t)}
    new = [(t, n) for t, n in fresh if song_key(t)[0] not in titles]
    best = [(t, n) for t, n in new if not artist_names(t) & artists] or new or fresh
    return rng.choices([t for t, _ in best], [n for _, n in best])[0]
