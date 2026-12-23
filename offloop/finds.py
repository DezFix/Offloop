"""«Открытия»: малоизвестные артисты и новинки рядом со вкусом слушателя.

Сети и базы здесь нет: всё нужное передаёт app.py.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable

from .core import TOP, VERSION, History, Taste, Track, candidates

KINDS = ("rare", "new")
SMALL = 500_000  # до стольких слушателей в месяц артист считается малоизвестным
HIT = 5_000_000  # песню с таким числом прослушиваний малоизвестной не назвать
LOOK = 16  # сколько артистов смотрим за один шаг
WANT = 12  # скольких артистов или новинок хватает
EACH = 3  # песен от одного артиста

Find = tuple[dict, int, bool]  # песня, слушателей у артиста, близко ли ко вкусу
Many = Callable[[Callable, Iterable], list]  # выполнить для всех сразу, неудачные ответы пропустить


def rare(seeds: list[str], known: set[str], brief, songs, many: Many, rng=random) -> list[Find]:
    """Небольшие артисты рядом с любимыми. Если рядом одни звёзды, идём ещё на шаг дальше."""
    seen, found = {*seeds, *known}, {}
    around = many(brief, seeds)
    for _ in range(2):
        near = {n["id"]: n["fans"] for a in around for n in a["near"] if n["id"] not in seen}
        order = rng.sample(sorted(near), len(near))
        order.sort(key=lambda i: near[i] if near[i] > SMALL else 0)  # сначала небольшие вперемешку, потом остальные
        seen.update(order[:LOOK])
        around = many(brief, order[:LOOK])
        found |= {a["id"]: a for a in around if 0 < a["listeners"] <= SMALL and a["songs"]}
        if len(found) >= WANT:
            break

    def best(artist):
        own = [t for t in songs(artist["songs"]) if t["artist_id"] == artist["id"] and t["plays"] < HIT and not VERSION.search(t["title"])]
        return [(t, artist["listeners"], True) for t in own[:EACH]]

    return [t for part in many(best, list(found.values())[:WANT]) for t in part]


def new(seeds: list[str], years: set[int], brief, release, latest, many: Many, unfit=lambda title: False, rng=random) -> list[Find]:
    """Свежие синглы любимых и похожих артистов. Если их мало, добавляем общие новинки."""

    def fresh(artists, count):
        return [s["id"] for a in artists for s in [s for s in a["singles"] if s["year"] in years and good(s["title"])][:count]]

    def good(title):
        return not VERSION.search(title) and not unfit(title)

    def first(album):
        return next(([t] for t in release(album) if good(t["title"])), [])

    own = many(brief, seeds)
    near = sorted({n["id"] for a in own for n in a["near"]} - set(seeds))
    close = fresh(own, 2) + fresh(many(brief, rng.sample(near, min(LOOK, len(near)))), 1)
    found = [(t, 0, True) for part in many(first, dict.fromkeys(close)) for t in part]
    if len(found) < WANT:
        common = [r["id"] for part in many(lambda _: latest(), [0]) for r in part if good(r["title"])]
        found += [(t, 0, False) for part in many(first, rng.sample(common, min(WANT, len(common)))) for t in part]
    return found


def left(songs: list[tuple[Track, bool]], history: History, skip: frozenset[str] = frozenset()) -> list[Track]:
    """Открытия, которых слушатель ещё не слышал."""
    return candidates([t for t, _ in songs], history, 0, skip)[1]


def choose(songs: list[tuple[Track, bool]], history: History, taste: Taste, skip: frozenset[str], rng=random) -> Track | None:
    """Сначала близкое ко вкусу и от артистов, которые давно не звучали."""
    polite, fresh = candidates([t for t, _ in songs], history, 0, skip)
    close = {t.id for t, near in songs if near}
    for group in ([t for t in polite if t.id in close], polite, fresh):
        if group:
            best = sorted(rng.sample(group, len(group)), key=taste.of, reverse=True)[:TOP]
            return rng.choices(best, [math.exp((taste.of(t) - taste.of(best[0])) / 0.25) for t in best])[0]
    return None
