"""Алгоритм подбора: обычно похожие песни, иногда эксперимент, а вкус изучается по ходу.

Здесь нет ни сети, ни Flask, ни базы, только расчёты. Описание: docs/RECOMMENDATIONS.md
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field
from functools import cache

DAY = 86400
TOP = 8  # из скольких лучших песен выбираем случайную
ARTIST_GAP = 8  # артист звучит не чаще раза в столько песен
HALF_LIFE = 45 * DAY  # за это время старая реакция теряет половину веса
FAR = 100  # место в списке похожих для песен, найденных через один шаг
SESSION_GAP = 6 * 3600  # после такого перерыва начинаем от любимого, а не с того же места

# эксперименты: как часто, сколько реакций нужно узнать до первого и сколько обычных песен между ними
EXPERIMENT = {"min": 0.05, "mid": 0.13, "max": 0.28}
AUTO = (0.04, 0.35)  # режим «Сам»: от почти никогда до каждой третьей песни
LEARN_FIRST = 8
CALM = 3

VERSION = re.compile(
    r"\b(remix|cover|karaoke|instrumental|sped up|slowed|nightcore|mashup|tribute|8d|live)\b|ремикс|кавер|караоке|минус", re.I
)


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    artist: str
    artist_id: str = ""
    mood: str | None = None
    genre: str | None = None

    @property
    def who(self) -> str:
        return self.artist_id or self.artist


@dataclass(frozen=True)
class Play:
    track: Track
    at: float
    value: float = 0.0  # реакция: больше нуля понравилась, меньше нуля пропущена
    auto: bool = True  # выбрало приложение, а не человек
    by: tuple[str, ...] = ()


@dataclass
class History:
    """Что уже звучало и как к этому отнеслись."""

    now: float = 0.0
    last: dict[str, float] = field(default_factory=dict)  # id песни и когда звучала, за всё время
    often: dict[str, int] = field(default_factory=dict)  # сколько раз за 30 дней
    recent: list[Play] = field(default_factory=list)  # последние прослушивания, старые первыми
    rated: list[tuple[Track, float, float]] = field(default_factory=list)  # (песня, реакция, время)
    tries: tuple[float, float] = (0.0, 0.0)  # удачные и неудачные эксперименты
    love: frozenset[str] = frozenset()  # жанры, выбранные при первом запуске
    artists: frozenset[str] = frozenset()  # артисты, которые уже звучали


# похожие песни: id песни -> {id похожей: место в списке}
Links = dict[str, dict[str, int]]


@dataclass(frozen=True)
class Choice:
    track: Track
    by: tuple[str, ...]  # near: похожая, try: эксперимент, пусто: просто новая
    to: str | None = None  # id песни, на которую похожа


# ---------- сравнение песен


def closeness(rank: int) -> float:
    """Первые в списке похожих ближе: 1, на 15-м месте 0,5, через один шаг около 0,13."""
    return 1 / (1 + rank / 15)


LATIN = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "ё": "e", "є": "ye", "ж": "zh", "з": "z",
    "и": "i", "і": "i", "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
})


# При каждом выборе сравнивается весь каталог, это тысячи песен. Разбор текста дорогой, а результат не меняется: запоминаем.
# Предел не нужен: разных названий не больше, чем песен в каталоге, а он и так читается целиком.
@cache
def parsed_names(artist: str) -> frozenset[str]:
    return frozenset(re.sub(r"[\W_]+", "", name.lower().translate(LATIN)) or name for name in artist.split(", "))


@cache
def parsed_title(title: str) -> str:
    low = title.lower()
    short = re.sub(r"\(.*?\)|\[.*?\]", " ", low)
    short = re.sub(r"\b(feat|ft|prod)\b.*", " ", short)
    short = re.sub(r"\b(remix|live|remaster(ed)?|acoustic|instrumental|extended|edit|version|mix)\b", " ", short)
    return re.sub(r"[\W_]+", " ", short).strip() or low.strip()


def artist_names(track: Track) -> frozenset[str]:
    """Все артисты песни латиницей: «Кино» и KINO это одна группа, хотя страниц у неё две."""
    return parsed_names(track.artist)


def song_key(track: Track) -> tuple[str, str]:
    """Одинаковый ключ у разных версий одной песни: (Remix), [Live], feat. и так далее."""
    return parsed_title(track.title), track.who.lower()


# ---------- отдых песен


def rest_days(plays_in_month: int, minimum: int) -> int:
    """Чем чаще песня звучала за 30 дней, тем дольше она отдыхает."""
    if plays_in_month <= 0:
        return 0
    return max(minimum, min(60, 3 * 2 ** (plays_in_month - 1)))


def resting(history: History, minimum: int) -> set[str]:
    if minimum == 0:  # не повторять никогда
        return set(history.last)
    return {
        i for i, at in history.last.items()
        if history.now - at < rest_days(max(1, history.often.get(i, 0)), minimum) * DAY
    }


# ---------- вкус


def fade(at: float, now: float) -> float:
    return 0.5 ** (max(0.0, now - at) / HALF_LIFE)


@dataclass
class Taste:
    """Чему научили реакции. Все оценки от -1 до 1, ноль означает «не знаю»."""

    genre: dict[str, tuple[float, float]] = field(default_factory=dict)  # (хорошо, плохо)
    artist: dict[str, float] = field(default_factory=dict)
    song: dict[str, float] = field(default_factory=dict)  # соседи понравившихся и пропущенных песен

    def of_genre(self, genre: str | None) -> float:
        good, bad = self.genre.get(genre or "", (0.0, 0.0))
        return (good - bad) / (good + bad + 1)

    def of(self, track: Track) -> float:
        return (
            0.6 * math.tanh(self.song.get(track.id, 0.0))
            + 0.5 * math.tanh(self.artist.get(track.who, 0.0))
            + 0.3 * self.of_genre(track.genre)
        )


def learn(history: History, links: Links) -> Taste:
    taste = Taste(genre={g: (1.5, 0.0) for g in history.love})
    for track, value, at in history.rated:
        weight = value * fade(at, history.now)
        taste.artist[track.who] = taste.artist.get(track.who, 0.0) + weight
        if track.genre:
            good, bad = taste.genre.get(track.genre, (0.0, 0.0))
            taste.genre[track.genre] = (good + max(0.0, weight), bad + max(0.0, -weight))
        for other, rank in links.get(track.id, {}).items():
            taste.song[other] = taste.song.get(other, 0.0) + weight * closeness(rank)
    return taste


def listener(history: History, tries: tuple[int, int]) -> str:
    """Каким слушателем человек кажется алгоритму. tries: удачные эксперименты и все."""
    if len(history.rated) < LEARN_FIRST:
        return "new"
    good, total = tries
    if total >= 4 and good * 2 >= total:
        return "explorer"
    if sum(value > 0 for _, value, _ in history.rated) < 0.4 * len(history.rated):
        return "picky"
    liked = [track.genre for track, value, _ in history.rated if value > 0 and track.genre]
    if liked and max(map(liked.count, liked)) >= 0.6 * len(liked):
        return "loyal"
    return "wide" if len(set(liked)) >= 4 else "easy"


# ---------- от чего отталкиваемся


def anchors(history: History, favourites: list[str] = (), skipped: bool = False) -> dict[str, float]:
    """Песни, на которые должна быть похожа следующая, и их вес. Пропущенные получают вес меньше нуля.

    Берём не одну последнюю песню, а весь заход: иначе подбор шаг за шагом уплывает.
    skipped: считать, что текущую песню сейчас пропустят.
    """
    found: dict[str, float] = {}
    plays = history.recent[::-1]
    fresh = not plays or history.now - plays[0].at > SESSION_GAP
    power, later = 1.0, plays[0].at if plays else 0.0
    for n, play in enumerate(plays):
        if later - play.at > SESSION_GAP:
            break
        later = play.at
        value = -0.3 if n == 0 and skipped else play.value
        trial = "try" in play.by and value <= 0
        if value < 0:
            weight = -0.5 * power
        elif trial:  # эксперимент без явной реакции не уводит за собой
            weight = 0.25 * power
        else:
            weight = power * (1.3 if value >= 1 else 1.0)
            power *= 0.7
        if not play.auto and value >= 0:  # человек сам выбрал песню: она задаёт тон, прошлое не важно
            found.setdefault(play.track.id, max(weight, 0.8))
            break
        found.setdefault(play.track.id, weight)
    if fresh:
        found = {i: w * 0.4 for i, w in found.items()}
    if fresh or not any(w > 0 for w in found.values()):
        for i in favourites:
            found.setdefault(i, 0.7)
    return found


# ---------- выбор следующей песни


def candidates(pool: list[Track], history: History, rest: int, skip: frozenset[str]) -> tuple[list[Track], list[Track]]:
    """Песни, которые можно предложить: от новых артистов и вообще все."""
    tired = resting(history, rest)
    recent = [p.track for p in history.recent]
    songs = {song_key(t) for t in pool if t.id in tired} | {song_key(t) for t in recent}
    fresh = [t for t in pool if t.id not in tired and t.id not in skip and song_key(t) not in songs]
    artists = {name for t in recent[-ARTIST_GAP:] for name in artist_names(t)}
    return [t for t in fresh if not artist_names(t) & artists], fresh


def experiment_share(history: History, power: str) -> float:
    """Какая доля песен сейчас эксперименты: приложение само подстраивает её под удачные и неудачные."""
    good, bad = history.tries
    if power == "auto":  # без реакций около 13 %, как «Иногда»
        return AUTO[0] + (AUTO[1] - AUTO[0]) * ((good + 1) / (good + bad + 2)) ** 1.8
    return EXPERIMENT.get(power, EXPERIMENT["mid"]) * min(1.8, max(0.3, 2 * (good + 1) / (good + bad + 2)))


def experiment_chance(history: History, power: str) -> float:
    """Сначала узнаём вкус, потом пробуем. Удачные эксперименты учащаются, неудачные редеют."""
    if len(history.rated) < LEARN_FIRST or any("try" in p.by for p in history.recent[-CALM:]):
        return 0.0
    if history.recent and history.recent[-1].value < 0:  # только что пропустили: не время
        return 0.0
    return experiment_share(history, power)


def choose_experiment(
    pool: list[Track], flow: dict[str, float], taste: Taste, history: History, rng: random.Random
) -> Track | None:
    """Что-то этакое: жанр, которого давно не было. Удачные жанры чаще, незнакомые иногда (Thompson sampling)."""
    heard = {p.track.genre for p in history.recent[-5:]}
    groups: dict[str, list[Track]] = {}
    for t in pool:
        if t.genre and t.genre not in heard and flow.get(t.id, 0) <= 0 and not VERSION.search(t.title):
            groups.setdefault(t.genre, []).append(t)
    if not groups:
        return None

    def luck(genre: str) -> float:
        good, bad = taste.genre.get(genre, (0.0, 0.0))
        return rng.betavariate(1 + good, 1 + 2 * bad)

    group = groups[max(sorted(groups), key=luck)]
    rng.shuffle(group)
    best = sorted(group, key=lambda t: taste.of(t) + 0.2 * (t.who not in history.artists), reverse=True)
    return rng.choice(best[:TOP])


def choose_next(
    pool: list[Track],
    history: History,
    links: Links,
    around: dict[str, float],
    power: str = "mid",
    rest: int = 0,
    skip: frozenset[str] = frozenset(),
    surprise: bool | None = None,
    rng: random.Random | None = None,
) -> Choice | None:
    """Выбрать следующую песню. around: из anchors(). surprise: эксперимент обязателен, запрещён или на усмотрение."""
    rng = rng or random.Random()
    polite, fresh = candidates(pool, history, rest, skip)
    taste = learn(history, links)
    flow: dict[str, float] = {}
    for seed, weight in around.items():
        for other, rank in links.get(seed, {}).items():
            flow[other] = flow.get(other, 0.0) + weight * closeness(rank)

    if surprise or (surprise is None and rng.random() < experiment_chance(history, power)):
        track = choose_experiment(polite or fresh, flow, taste, history, rng)
        if track:
            return Choice(track, ("try",))

    genres: dict[str, float] = {}
    known = {t.id: t.genre for t in pool} | {p.track.id: p.track.genre for p in history.recent}
    for seed, weight in around.items():
        if weight > 0 and known.get(seed):
            genres[known[seed]] = genres.get(known[seed], 0.0) + weight

    def score(t: Track) -> float:
        value = 1.2 * math.tanh(flow.get(t.id, 0.0)) + taste.of(t)
        if genres and t.genre:
            value += 0.25 if t.genre in genres else -0.35
        if t.who not in history.artists:
            value += 0.1
        return value - 0.5 * bool(VERSION.search(t.title))

    # сначала похожие песни новых артистов, потом любые похожие, и только в крайнем случае остальные
    for group, near in ((polite, True), (fresh, True), (polite, False), (fresh, False)):
        fits = [t for t in group if flow.get(t.id, 0) > 0] if near else list(group)
        if near and len(fits) < 3 and group is polite and len(fresh) > len(polite):
            continue  # выбирать не из чего: лучше тот же артист, чем случайная песня
        if fits:
            rng.shuffle(fits)
            best = sorted(((score(t), t) for t in fits), key=lambda x: x[0], reverse=True)[:TOP]
            weights = [math.exp((value - best[0][0]) / 0.25) for value, _ in best]
            track = rng.choices([t for _, t in best], weights)[0]
            if not near:
                return Choice(track, ())
            to = max((s for s, w in around.items() if w > 0 and track.id in links.get(s, {})),
                     key=lambda s: around[s] * closeness(links[s][track.id]), default=None)
            return Choice(track, ("near",), to)
    return None


def mix(
    tracks: list[Track], history: History, links: Links, rest: int, count: int, rng: random.Random | None = None
) -> list[Track]:
    """Микс на тему: ближе к вкусу, без недавно игравшего, не больше двух песен артиста."""
    rng = rng or random.Random()
    taste, tired = learn(history, links), resting(history, rest)
    fits = [t for t in tracks if not VERSION.search(t.title)]
    fresh = [t for t in fits if t.id not in tired]
    if len(fresh) < count // 2:  # почти всё уже звучало: лучше повторить, чем оставить микс пустым
        fresh += [t for t in fits if t.id in tired]
    # случайная добавка: иначе микс каждый день получался бы из одних и тех же артистов
    value = {t.id: taste.of(t) + 0.5 * rng.random() - (t.id in tired) for t in fresh}
    found: list[Track] = []
    songs, artists = set(), {}
    for t in sorted(fresh, key=lambda t: value[t.id], reverse=True):
        if len(found) == count:
            break
        if song_key(t) in songs or artists.get(t.who, 0) >= 2:
            continue
        songs.add(song_key(t))
        artists[t.who] = artists.get(t.who, 0) + 1
        found.append(t)
    rng.shuffle(found)
    row: list[Track] = []
    for t in found:  # один артист не звучит дважды подряд, если есть кем разделить
        near = lambda n: {x.who for x in row[max(0, n - 1) : n + 1]}
        row.insert(next((n for n in range(len(row), -1, -1) if t.who not in near(n)), len(row)), t)
    return row


def shelf(
    pool: list[Track], history: History, links: Links, rest: int, count: int, rng: random.Random | None = None
) -> list[Track]:
    """Песни для полки «Новое для тебя»: ближе всего к вкусу, по одной от артиста."""
    rng = rng or random.Random()
    taste = learn(history, links)
    _, fresh = candidates(pool, history, rest, frozenset())
    rng.shuffle(fresh)
    best: dict[str, Track] = {}
    for t in sorted(fresh, key=lambda t: taste.of(t) - 0.5 * bool(VERSION.search(t.title)), reverse=True):
        best.setdefault(t.who, t)
        if len(best) >= count * 3:
            break
    found = list(best.values())
    return rng.sample(found, min(count, len(found)))
