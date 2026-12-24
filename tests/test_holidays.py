import random
from datetime import date, datetime

import pytest

from offloop.app import create_app
from offloop.core import Track
from offloop.db import Store
from offloop.holidays import choose, current, started
from offloop.youtube import NOT_WORLD, UNFIT, WORLDS, parse
from test_app import HEAD, Facts, Tube, ask, listen, raw


@pytest.mark.parametrize("day,name", [
    ((2026, 11, 30), None), ((2026, 12, 1), "newyear"), ((2027, 1, 14), "newyear"), ((2027, 1, 15), None),
    ((2027, 2, 6), None), ((2027, 2, 7), "love"), ((2027, 2, 14), "love"), ((2027, 2, 15), None),
    ((2026, 10, 24), "spooky"), ((2026, 10, 31), "spooky"), ((2026, 11, 1), None),
])
def test_dates(day, name):
    assert current(date(*day)) == name


def test_new_year_season_starts_in_december():
    begin = datetime(2026, 12, 1).timestamp()
    assert started("newyear", date(2026, 12, 23)) == started("newyear", date(2027, 1, 10)) == begin
    assert started("love", date(2027, 2, 10)) == datetime(2027, 2, 7).timestamp()


def songs(n):
    return [(Track(f"yt:h{i}", f"Snow {i}", f"A{i}"), 1) for i in range(n)]


def test_repeats_only_after_everything_was_heard():
    pool, heard, seen = songs(12), {}, []
    for at in range(12):
        t = choose(pool, heard, frozenset(), random.Random(at))
        seen.append(t.id)
        heard[t.id] = at
    assert len(set(seen)) == 12
    assert choose(pool, heard, frozenset(), random.Random(1)).id == seen[0]  # самая давняя


def test_covers_of_one_song_do_not_follow_each_other():
    pool = [(Track(f"yt:c{i}", "Last Christmas", f"A{i}"), 9) for i in range(20)] + songs(1)
    assert choose(pool, {"yt:c1": 1.0}, frozenset(), random.Random(1)).id == "yt:h0"
    assert choose([], {}, frozenset(), random.Random(1)) is None


class Santa(Tube):
    asked = 0

    def holiday(self, name, lang):
        self.check()
        self.asked += 1
        return {t["id"]: (t, 1) for t in (parse(raw(5000 + n, title=f"Snow {n}")) for n in range(50))}


@pytest.fixture
def env(tmp_path):
    store, tube, day = Store(tmp_path / "t.db"), Santa(), [date.today().replace(month=12, day=23)]
    yield create_app(store, tube, Facts(), background=False, today=lambda: day[0]).test_client(), store, tube, day
    store.close()


def test_holiday_songs_stay_apart(env):
    http, store, tube, _ = env
    assert http.get("/api/state").json["holiday"] == "newyear"
    before = store.for_algorithm([])
    for _ in range(12):
        r = ask(http, holiday="newyear", lang="ru").json
        assert r["by"] == ["holiday"] and r["track"]["title"].startswith("Snow")
        listen(http, r["track"]["id"], by=r["by"], jump=True)
    http.put(f"/api/marks/like/{r['track']['id']}", headers=HEAD)
    after = store.for_algorithm([])
    assert tube.asked == 1 and after.rated == before.rated == [] and after.recent == [] and store.favourites(3) == []
    assert not any(t.title.startswith("Snow") for t in store.pool())
    r = ask(http, now=r["track"]["id"]).json
    assert "holiday" not in r["by"] and r["track"]["title"].startswith("Song")


def test_love_songs_remain_ordinary_songs(env):
    http, store, _, day = env
    day[0] = date(2027, 2, 10)
    assert ask(http, holiday="love").json["by"] == ["holiday"]
    assert any(t.title.startswith("Snow") for t in store.pool())


@pytest.mark.parametrize("world", ["game", "screen"])
def test_games_and_films_play_all_year_and_stay_apart(env, world):
    http, store, tube, day = env
    day[0] = date(2027, 6, 1)
    seen = []
    for _ in range(12):
        r = ask(http, find=world).json
        assert r["by"] == ["holiday", world] and r["track"]["title"].startswith("Snow")
        seen.append(r["track"]["id"])
        listen(http, seen[-1], by=r["by"])
    assert len(set(seen)) == 12 and tube.asked == 1
    assert http.get("/api/state").json["history"][0]["by"] == ["holiday", world]
    assert store.for_algorithm([]).rated == [] and store.favourites(3) == []
    assert not any(t.title.startswith("Snow") for t in store.pool())
    http.put(f"/api/marks/like/{seen[0]}", headers=HEAD)  # понравилось: теперь это обычная песня
    assert seen[0] in {t.id for t in store.pool()}
    tube.down = True
    assert ask(http, find=world).json["by"] == ["holiday", world]  # из запаса


def test_playlists_of_games_and_films_are_told_apart():
    def fits(world, title):
        return bool(WORLDS[world][1].search(title)) and not any(x.search(title) for x in (NOT_WORLD, UNFIT))

    for title in ("My TOP 150 - Video Game Soundtracks", "Саундтреки из компьютерных игр", "Любимые саундтреки из видеоигр", "Retro Game Music"):
        assert fits("game", title), title
    for title in ("Музыка для игры или для чила :)", "Cozy Gaming Music 2026", "игра престолов музыка", "Video Game Music Piano Covers", "ROBLOX Music"):
        assert not fits("game", title), title
    for title in ("Best Movie Soundtracks", "TV Show Theme Songs", "Самые лучшие саундтреки и песни из фильмов", "Музыка из сериалов"):
        assert fits("screen", title), title
    for title in ("Песни из индийских фильмов", "Best movie soundtracks for studying", "Kid Show Theme Songs"):
        assert not fits("screen", title), title


def test_season_over_or_offline(env):
    http, _, tube, day = env
    tube.down = True
    assert ask(http, holiday="newyear").status_code == 503
    tube.down = False
    assert ask(http, holiday="newyear").status_code == 200
    tube.down = True
    assert ask(http, holiday="newyear").json["by"] == ["holiday"]  # из запаса
    tube.down = False
    day[0] = date(2027, 1, 15)
    assert http.get("/api/state").json["holiday"] is None
    assert "holiday" not in ask(http, holiday="newyear").json["by"]


def test_banned_song_is_not_offered(env):
    http, store, _, _ = env
    first = ask(http, holiday="newyear").json["track"]["id"]
    http.put(f"/api/marks/ban/{first}", headers=HEAD)
    assert first not in {t.id for t, _ in store.holiday("newyear")}


def test_reset_does_not_bring_welcome_back(env):
    http, _, _, _ = env
    assert http.get("/api/state").json["settings"]["welcomed"] is False
    http.patch("/api/settings", json={"welcomed": True, "theme": "light"}, headers=HEAD)
    s = http.post("/api/settings/reset", headers=HEAD).json["settings"]
    assert s["welcomed"] is True and s["theme"] == "dark"
