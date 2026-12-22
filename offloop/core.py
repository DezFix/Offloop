"""Алгоритм разности: от текущей песни остаётся одна нить, остальное меняется.

Здесь нет ни сети, ни Flask, ни базы, только расчёты. Описание: docs/RECOMMENDATIONS.md
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field

DAY = 86400
TRAITS = ("near", "mood", "tempo", "genre")  # черты, которые можно держать как нить
FEATURES = ("mood", "tempo", "genre", "mode")  # черты самой песни, по ним считаем разницу
TEMPO_GAP = 8  # разница в ударах в минуту, которую считаем одним темпом
TOP = 10  # из скольких лучших песен выбираем случайную
ARTIST_GAP = 8  # артист звучит не чаще раза в столько песен
HALF_LIFE = 45 * DAY  # за это время старая реакция теряет половину веса
MAX_SAME_THREAD = 3  # сколько раз подряд приложение само берёт одну нить

# вес разности, вкуса и малоизвестности для каждой силы сюрприза
POWER = {"max": (0.60, 0.25, 0.15), "mid": (0.30, 0.55, 0.15), "min": (-0.60, 0.25, 0.15)}


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    artist: str
    artist_id: str = ""
    mood: str | None = None
    tempo: float | None = None
    genre: str | None = None
    mode: str | None = None  # major или minor
    plays: int = 0  # сколько раз песню слушали в источнике, 0: неизвестно
    near: frozenset[str] | None = field(default=None, compare=False)  # id похожих песен, известны только у текущей


@dataclass
class History:
    """Что уже звучало и как к этому отнеслись."""

    now: float = 0.0
    plays: list[tuple[str, float]] = field(default_factory=list)  # (id песни, время), старые первыми
    recent: list[Track] = field(default_factory=list)  # последние песни, старые первыми
    taste: list[tuple[Track, float, float]] = field(default_factory=list)  # (песня, оценка, время)
    jumps: list[tuple[tuple[str, ...], float, float]] = field(default_factory=list)  # (нити, оценка, время)
    love: frozenset[str] = frozenset()  # жанры, выбранные при первом запуске
    artists: frozenset[str] = frozenset()  # артисты, которые уже звучали


@dataclass(frozen=True)
class Choice:
    track: Track
    by: tuple[str, ...]  # что осталось общим
    released: tuple[str, ...] = ()  # какие нити пришлось отпустить


# ---------- сравнение песен


def tempo_gap(a: float, b: float) -> float:
    """Разница темпов. 70 и 140 часто слышатся одинаково, поэтому сверяем и вдвое."""
    return min(abs(a - b), abs(a - 2 * b), abs(2 * a - b))


def same(a: Track, b: Track, trait: str) -> bool:
    if trait == "near":
        return b.id in (a.near or ())
    x, y = getattr(a, trait), getattr(b, trait)
    if x is None or y is None:
        return False
    return tempo_gap(x, y) <= TEMPO_GAP if trait == "tempo" else x == y


def difference(a: Track, b: Track, hold: tuple[str, ...] = ()) -> float:
    """Насколько песни разные по всем чертам, кроме удержанных: от 0 до 1."""
    parts = []
    for trait in FEATURES:
        x, y = getattr(a, trait), getattr(b, trait)
        if trait in hold:
            continue
        if x is None or y is None:  # неизвестное не считаем разницей, иначе выигрывали бы песни без данных
            parts.append(0.0)
            continue
        parts.append(min(1.0, tempo_gap(x, y) / 40) if trait == "tempo" else float(x != y))
    return sum(parts) / len(parts) if parts else 0.0


def song_key(track: Track) -> tuple[str, str]:
    """Одинаковый ключ у разных версий одной песни: (Remix), [Live], feat. и так далее."""
    title = re.sub(r"\(.*?\)|\[.*?\]", " ", track.title.lower())
    title = re.sub(r"\b(feat|ft|prod)\b.*", " ", title)
    title = re.sub(r"\b(remix|live|remaster(ed)?|acoustic|instrumental|extended|edit|version|mix)\b", " ", title)
    title = re.sub(r"[\W_]+", " ", title).strip()
    return title or track.title.lower().strip(), track.artist_id or track.artist.lower()


# ---------- отдых песен


def rest_days(plays_in_month: int, minimum: int) -> int:
    """Чем чаще песня звучала за 30 дней, тем дольше она отдыхает. Срок 0 проверяет resting: такие песни не возвращаются."""
    if plays_in_month <= 0:
        return 0
    return max(minimum, min(60, 3 * 2 ** (plays_in_month - 1)))


def resting(history: History, minimum: int) -> set[str]:
    last: dict[str, float] = {}
    count: dict[str, int] = {}
    for track_id, at in history.plays:
        last[track_id] = max(at, last.get(track_id, 0))
        if history.now - at <= 30 * DAY:
            count[track_id] = count.get(track_id, 0) + 1
    if minimum == 0:  # не повторять никогда
        return set(last)
    # песня звучала давно: выбранный пользователем срок всё равно действует
    return {i for i, at in last.items() if history.now - at < rest_days(max(1, count.get(i, 0)), minimum) * DAY}


# ---------- обучение


def fade(at: float, now: float) -> float:
    return 0.5 ** (max(0.0, now - at) / HALF_LIFE)


def taste_scores(history: History) -> dict[tuple[str, str], float]:
    """Насколько нравятся настроения и жанры: от 0 до 1, без данных 0,5."""
    good: dict[tuple[str, str], float] = {}
    bad: dict[tuple[str, str], float] = {}
    for genre in history.love:
        good["genre", genre] = 2.0
    for track, value, at in history.taste:
        for trait in ("mood", "genre"):
            name = getattr(track, trait)
            if name is not None:
                side = good if value > 0 else bad
                side[trait, name] = side.get((trait, name), 0) + abs(value) * fade(at, history.now)
    return {k: (good.get(k, 0) + 1) / (good.get(k, 0) + bad.get(k, 0) + 2) for k in good.keys() | bad.keys()}


def choose_thread(now: Track, history: History, rng: random.Random) -> tuple[str, ...]:
    """Приложение само выбирает нить: удачные чаще, остальные иногда (Thompson sampling)."""
    known = [t for t in TRAITS if getattr(now, t) is not None]
    if not known:
        return ()
    last = [by for by, _, _ in history.jumps[-MAX_SAME_THREAD:]]
    if len(last) == MAX_SAME_THREAD and len(set(last)) == 1 and len(last[0]) == 1 and len(known) > 1:
        known = [t for t in known if t != last[0][0]]

    def draw(trait: str) -> float:
        good, bad = (4.0 if trait == "near" else 0.0), 0.0  # похожесть надёжнее, с неё и начинаем
        for by, value, at in history.jumps:
            if trait in by:
                weight = abs(value) * fade(at, history.now) / len(by)
                good, bad = (good + weight, bad) if value > 0 else (good, bad + weight)
        return rng.betavariate(1 + good, 1 + bad)

    order = sorted(known, key=draw, reverse=True)
    # два неудачных перехода подряд: следующий мягче, держим две нити
    rough = len(history.jumps) >= 2 and all(value < 0 for _, value, _ in history.jumps[-2:])
    return tuple(order[: 2 if rough else 1])


# ---------- выбор следующей песни


def choose_next(
    now: Track | None,
    pool: list[Track],
    history: History,
    hold: tuple[str, ...] | None = None,
    power: str = "max",
    rest: int = 7,
    skip: frozenset[str] = frozenset(),
    rng: random.Random | None = None,
) -> Choice | None:
    """Выбрать следующую песню. hold=None: нить выбирает приложение, пустой набор: полная неожиданность."""
    rng = rng or random.Random()
    if now is None:
        wanted: tuple[str, ...] = ()
    elif hold is None:
        wanted = choose_thread(now, history, rng)
        if power == "min" and len(wanted) == 1:
            more = [t for t in TRAITS if t not in wanted and getattr(now, t) is not None]
            wanted += tuple(rng.sample(more, min(1, len(more))))
    else:
        wanted = tuple(hold)

    tired = resting(history, rest)
    songs = {song_key(t) for t in pool if t.id in tired} | {song_key(t) for t in history.recent}
    if now:
        songs.add(song_key(now))
    fresh = [t for t in pool if t.id not in tired and t.id not in skip and song_key(t) not in songs]
    heard = [t for t in history.recent if t != now] + ([now] if now else [])
    artists = [t.artist_id or t.artist for t in heard]
    polite = [t for t in fresh if (t.artist_id or t.artist) not in artists[-ARTIST_GAP:]]

    taste = taste_scores(history)
    w_diff, w_taste, w_rare = POWER.get(power, POWER["max"])

    def score(track: Track, by: tuple[str, ...]) -> float:
        diff = difference(now, track, by) if now else rng.random()
        if w_diff < 0:
            diff -= 1  # мягкий сюрприз: чем ближе песня, тем лучше
        liked = (taste.get(("mood", track.mood or ""), 0.5) + taste.get(("genre", track.genre or ""), 0.5)) / 2
        if track.plays:
            rare = 1 - min(1.0, math.log10(track.plays + 1) / 6)
        else:  # популярность неизвестна: вперёд незнакомых артистов
            rare = float((track.artist_id or track.artist) not in history.artists)
        return w_diff * diff + w_taste * liked + w_rare * rare

    released: tuple[str, ...] = ()
    while True:
        # сначала песни новых артистов, и только если их нет, повторяем артиста
        for group in (polite, fresh):
            fits = [t for t in group if all(same(now, t, h) for h in wanted)]
            if fits:
                rng.shuffle(fits)
                best = sorted(((score(t, wanted), t) for t in fits), key=lambda x: x[0], reverse=True)[:TOP]
                weights = [max(0.01, value) ** 2 for value, _ in best]
                return Choice(rng.choices([t for _, t in best], weights)[0], wanted, released)
        if not wanted:
            return None
        released += wanted[:1]  # отпускаем нить, выбранную раньше других
        wanted = wanted[1:]
