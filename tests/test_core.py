import random

from offloop.core import (
    DAY, FAR, History, Play, Track, anchors, artist_names, candidates, choose_next, closeness, experiment_chance, learn, parsed_names,
    parsed_title, rest_days, resting, song_key,
)

NOW = 1_000_000_000.0


def song(i, genre="rock", artist=None, title=None):
    return Track(f"yt:{i}", title or f"Song {i}", artist or f"Artist {i}", genre=genre)


def play(track, ago=0, value=0.4, auto=True, by=("near",)):
    return Play(track, NOW - ago, value, auto, by)


def history(plays=(), rated=(), **extra):
    return History(now=NOW, last={p.track.id: p.at for p in plays}, recent=list(plays), rated=list(rated), **extra)


ROCK, JAZZ = [song(i) for i in range(100)], [song(i, "jazz") for i in range(100, 200)]
POOL = ROCK + JAZZ


def test_same_song_in_other_versions():
    assert song_key(song(1, artist="A", title="Night (Remix)")) == song_key(song(2, artist="A", title="Night feat. X"))
    assert song_key(song(1, artist="A", title="Night")) != song_key(song(2, artist="B", title="Night"))


def test_catalogue_is_parsed_once():
    pool = [song(i, artist=f"Кино {i}, B{i}", title=f"Once {i} (Remix)") for i in range(50)]
    first = candidates(pool, history(), 0, frozenset())
    known = parsed_title.cache_info().misses, parsed_names.cache_info().misses
    again = candidates([song(i, artist=t.artist, title=t.title) for i, t in enumerate(pool)], history(), 0, frozenset())
    assert again == first and len(first[1]) == 50
    assert (parsed_title.cache_info().misses, parsed_names.cache_info().misses) == known  # второй раз названия не разбираются
    assert artist_names(pool[3]) == {"kino3", "b3"} and song_key(pool[3])[0] == "once 3"


def test_rest():
    assert [rest_days(n, 3) for n in (0, 1, 2, 3, 9)] == [0, 3, 6, 12, 60]
    h = History(now=NOW, last={"a": NOW - 2 * DAY, "b": NOW - 400 * DAY}, often={"a": 1})
    assert resting(h, 3) == {"a"}
    assert resting(h, 0) == {"a", "b"}  # никогда не повторять


def test_beginning_is_only_similar_songs():
    links = {"yt:0": {t.id: n for n, t in enumerate(ROCK[1:40])}}
    h = history([play(ROCK[0], auto=False)])
    for seed in range(100):
        c = choose_next(POOL, h, links, anchors(h), "max", rng=random.Random(seed))
        assert c.by == ("near",) and c.to == "yt:0" and c.track.id in links["yt:0"]


def test_skipped_song_does_not_lead():
    """Пропустили джаз посреди рока: дальше снова рок, а не соседи пропущенной песни."""
    links = {"yt:0": {t.id: n for n, t in enumerate(ROCK[1:40])}, "yt:100": {t.id: n for n, t in enumerate(JAZZ[1:40])}}
    h = history([play(ROCK[0], 300, auto=False), play(JAZZ[0], 0, 0.0)])
    around = anchors(h, skipped=True)
    assert around["yt:100"] < 0 < around["yt:0"]
    for seed in range(50):
        assert choose_next(POOL, h, links, around, surprise=False, rng=random.Random(seed)).track.genre == "rock"


def test_chain_remembers_the_whole_session():
    h = history([play(song(i), 1000 - i * 200, auto=i != 0) for i in range(4)])
    around = anchors(h)
    assert list(around) == ["yt:3", "yt:2", "yt:1", "yt:0"]
    assert around["yt:3"] == 1 and around["yt:0"] == 0.8  # выбранная человеком песня держит тон
    # человек сам включил другую песню: прежний заход забыт
    assert list(anchors(history([*h.recent, play(JAZZ[0], auto=False)]))) == ["yt:100"]


def test_after_a_break_starts_from_favourites():
    around = anchors(history([play(ROCK[0], 20 * 3600)]), ["yt:7"])
    assert around["yt:7"] > around["yt:0"]
    assert anchors(history(), ["yt:7"]) == {"yt:7": 0.7}


def test_unanswered_experiment_does_not_lead_but_liked_one_does():
    quiet = anchors(history([play(ROCK[0], 200), play(JAZZ[0], 0, 0, by=("try",))]))
    assert quiet["yt:100"] < quiet["yt:0"]
    loved = anchors(history([play(ROCK[0], 200), play(JAZZ[0], 0, 1, by=("try",))]))
    assert loved["yt:100"] > loved["yt:0"]


def test_taste_spreads_to_similar_songs():
    links = {"yt:0": {"yt:1": 0, "yt:2": FAR}, "yt:100": {"yt:101": 0}}
    taste = learn(history(rated=[(ROCK[0], 1.0, NOW), (JAZZ[0], -1.0, NOW)]), links)
    assert taste.of(ROCK[1]) > taste.of(ROCK[2]) > taste.of(ROCK[50]) > 0 > taste.of(JAZZ[50]) > taste.of(JAZZ[1])
    old = learn(history(rated=[(ROCK[0], 1.0, NOW - 90 * DAY)]), links)
    assert 0 < old.of(ROCK[1]) < taste.of(ROCK[1])
    assert closeness(0) == 1 and closeness(15) == 0.5 and closeness(FAR) < 0.15


def test_experiments_wait_and_adapt():
    rated = [(song(i), 0.4, NOW) for i in range(10)]
    calm = [play(song(i), 500 - i) for i in range(4)]
    assert experiment_chance(history(calm, rated[:3]), "max") == 0  # вкус ещё не известен
    usual = experiment_chance(history(calm, rated), "mid")
    assert 0 < experiment_chance(history(calm, rated), "min") < usual < experiment_chance(history(calm, rated), "max")
    assert experiment_chance(history(calm, rated, tries=(6, 0)), "mid") > usual > experiment_chance(history(calm, rated, tries=(0, 6)), "mid")
    assert experiment_chance(history([*calm, play(song(9), by=("try",))], rated), "max") == 0  # не два подряд
    assert experiment_chance(history([*calm, play(song(9), value=-0.3)], rated), "max") == 0  # и не после пропуска


def test_experiment_is_another_genre_and_avoids_disliked():
    pool = POOL + [song(i, "pop") for i in range(200, 300)]
    rated = [(JAZZ[n], -1.0, NOW) for n in range(6)] + [(ROCK[n], 1.0, NOW) for n in range(6)]
    h = history([play(ROCK[0])], rated)
    got = [choose_next(pool, h, {}, {}, surprise=True, rng=random.Random(s)) for s in range(200)]
    assert all(c.by == ("try",) and c.track.genre != "rock" for c in got)
    assert sum(c.track.genre == "pop" for c in got) > 170


def test_artist_rests_and_nothing_repeats():
    pool = [song(i, artist=f"Artist {i % 20}") for i in range(200)]
    links = {t.id: {o.id: n for n, o in enumerate(random.Random(t.id).sample(pool, 60))} for t in pool}
    rng, plays = random.Random(5), [play(pool[0], auto=False)]
    for _ in range(60):
        h = history(plays)
        c = choose_next(pool, h, links, anchors(h), rng=rng)
        assert c.track.id not in h.last
        assert c.track.artist not in {p.track.artist for p in plays[-8:]}
        plays = [*plays, play(c.track)][-100:]


def test_same_band_in_two_alphabets():
    assert artist_names(song(1, artist="Кино")) == artist_names(song(2, artist="KINO"))
    assert artist_names(song(1, artist="A, B")) & artist_names(song(2, artist="B"))


def test_empty_pool():
    assert choose_next([], history(), {}, {}) is None


def test_listener_kinds():
    from offloop.core import listener

    def seen(*rated):
        return History(rated=[(Track(f"t{n}", "T", "A", genre=g), v, 0.0) for n, (g, v) in enumerate(rated)])

    rock, mix = [("rock", 0.4)] * 9, [(g, 0.4) for g in ("rock", "pop", "jazz", "folk") * 3]
    assert listener(seen(*rock[:7]), (0, 0)) == "new"
    assert listener(seen(*rock), (0, 0)) == "loyal"
    assert listener(seen(*rock), (2, 4)) == "explorer"
    assert listener(seen(*mix), (1, 4)) == "wide"
    assert listener(seen(*mix[:3], *[("pop", -0.3)] * 9), (0, 0)) == "picky"
    assert listener(seen(*[(None, 0.4)] * 9), (0, 0)) == "easy"


def test_auto_mode_finds_the_frequency_itself():
    from offloop.core import experiment_share

    def share(good, bad, power="auto"):
        return experiment_share(History(tries=(good, bad)), power)

    assert abs(share(0, 0) - share(0, 0, "mid")) < 0.01  # пока ничего не известно, как «Иногда»
    assert share(0, 6) < 0.06 < share(0, 1) < share(0, 0) < share(1, 0) < 0.25 < share(6, 0) <= 0.35
    assert share(0, 6) < share(0, 6, "max") and share(9, 0) > share(9, 0, "mid")
