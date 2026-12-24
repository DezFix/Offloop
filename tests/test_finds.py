"""«Открытия»: малоизвестное и новинки. Без сети."""

import random
from datetime import date

import pytest

from offloop import finds
from offloop.app import create_app
from offloop.core import History, Taste, Track
from offloop.db import Store
from offloop.youtube import YouTube, number, parse
from test_app import HEAD, Facts, Tube, ask, listen, raw


def many(work, items):
    return [work(x) for x in items]


def person(name, listeners=0, near=(), singles=()):
    return {"id": name, "listeners": listeners, "songs": "VL" + name, "near": [{"id": i, "fans": f} for i, f in near],
            "singles": [{"id": f"{name}-{n}", "title": t, "year": y} for n, (t, y) in enumerate(singles)]}


def song(artist, n=0, title=None, plays=1000):
    return parse(raw(f"{artist}{n}", title=title or f"{artist} {n}", artists=[{"name": artist, "id": artist}])) | {"plays": plays, "artist_id": artist}


@pytest.mark.parametrize("text,value", [("1.6B plays", 1_600_000_000), ("27.3K", 27_300), ("269M monthly audience", 269_000_000), ("812", 812), (None, 0), ("нет", 0)])
def test_numbers(text, value):
    assert number(text) == value


def test_rare_goes_one_step_further_past_the_stars():
    people = {"star": person("star", 90_000_000, [("star2", 40_000_000), ("small", 900), ("heard", 10)]),
              "star2": person("star2", 80_000_000, [("tiny", 300)]), "small": person("small", 20_000), "tiny": person("tiny", 12_000),
              "heard": person("heard", 5)}
    songs = {"VLsmall": [song("small", n) for n in range(5)] + [song("star", 9)],
             "VLtiny": [song("tiny", 1, plays=9_000_000), song("tiny", 2, "Tiny (live)"), song("tiny", 3)]}
    found = finds.rare(["star"], {"heard"}, people.get, songs.get, many, random.Random(1))
    assert sorted((t["id"], fans) for t, fans, _ in found) == [("yt:vsmall0", 20_000), ("yt:vsmall1", 20_000), ("yt:vsmall2", 20_000), ("yt:vtiny3", 12_000)]


def test_new_takes_only_fresh_singles_and_fills_up_with_common():
    people = {"a": person("a", near=[("b", 5)], singles=[("Old", 2024), ("Now", 2026), ("Now (Remix)", 2026), ("Xmas", 2026)]), "b": person("b", singles=[("Hot", 2026)])}
    release = lambda i: [song(i)]
    found = finds.new(["a"], {2026}, people.get, release, lambda: [{"id": "c", "title": "Common"}], many, lambda t: "Xmas" in t, random.Random(1))
    assert [(t["artist"], near) for t, _, near in found] == [("a-1", True), ("b-0", True), ("c", False)]


def test_close_to_taste_comes_first():
    songs = [(Track("yt:far", "Far", "F", "yt:F"), False), (Track("yt:near", "Near", "N", "yt:N"), True)]
    assert finds.choose(songs, History(), Taste(), frozenset()).id == "yt:near"
    assert finds.choose(songs, History(), Taste(), frozenset({"yt:near"})).id == "yt:far"
    assert finds.choose(songs, History(last={"yt:near": 1.0, "yt:far": 1.0}), Taste(), frozenset()) is None


class Digger(Tube):
    asked = 0
    empty = False

    def explore(self, video):
        return super().explore(video) if video[1:].isdigit() else {}

    def brief(self, channel):
        self.check()
        self.asked += 1
        if channel.startswith("yt:UC"):
            return person(channel, 9_000_000, [] if self.empty else [(f"yt:S{channel[5:]}{n}", 100) for n in range(4)], [("Now", date.today().year)])
        return person(channel, 12_000)

    def songs(self, playlist):
        self.check()
        return [song(playlist[2:], n) for n in range(3)]

    def release(self, album):
        self.check()
        return [song(album)]

    def latest(self):
        self.check()
        return [] if self.empty else [{"id": f"C{n}", "title": f"Common {n}"} for n in range(20)]


@pytest.fixture
def env(tmp_path):
    store, tube = Store(tmp_path / "t.db"), Digger()
    app = create_app(store, tube, Facts(), background=False)
    yield app.test_client(), store, tube
    store.close()


def test_finds_play_in_a_row_without_repeats(env):
    http, _, _ = env
    seen = []
    for _ in range(12):
        r = ask(http, find="rare").json
        assert r["by"] == ["rare"] and r["fans"] == 12_000
        seen.append(r["track"]["id"])
        listen(http, seen[-1], by=["rare"])
    assert len(set(seen)) == 12
    assert http.get("/api/state").json["history"][0]["by"] == ["rare"]
    assert ask(http, find="new").json["by"] == ["new"]
    assert ask(http, find="nonsense").json["by"] not in (["rare"], ["new"])


def test_one_button_mixes_both(env):
    http, _, tube = env
    last, seen = None, []
    for _ in range(8):
        r = ask(http, find="any", last=last).json
        assert r["by"] in (["rare"], ["new"]) and r["by"] != [last]
        last = r["by"][0]
        seen.append(r["track"]["id"])
        listen(http, seen[-1], by=[last])
    assert len(set(seen)) == 8
    for kind in ("rare", "new"):  # одно закончилось: дальше играет другое
        rest = {t.id for t, _ in env[1].finds(kind, 365)}
        other = "new" if kind == "rare" else "rare"
        assert ask(http, find="any", last=other, skip=sorted(rest)).json["by"] == [other]


def test_one_button_without_network(env):
    http, _, tube = env
    ask(http, find="rare")
    tube.down = True
    assert ask(http, find="any", last="rare").json["by"] == ["rare"]  # новинок не достать, малоизвестное уже есть


def test_common_news_stay_out_of_usual_picks(env):
    http, store, _ = env
    ask(http, find="new")
    common = [t.id for t, near in store.finds("new", 45) if not near]
    assert common and not {t.id for t in store.pool()} & set(common)
    listen(http, common[0], by=["new"])
    assert common[0] in {t.id for t in store.pool()}


def test_banned_find_never_plays(env):
    http, store, _ = env
    first = ask(http, find="rare").json["track"]["id"]
    http.put(f"/api/marks/ban/{first}", headers=HEAD)
    assert first not in {t.id for t, _ in store.finds("rare", 365)}


def test_no_network_and_nothing_found(env):
    http, _, tube = env
    ask(http)
    tube.down = True
    assert ask(http, find="rare").status_code == 503
    tube.down, tube.empty = False, True
    r = ask(http, find="rare")
    assert r.status_code == 200 and r.json["by"] != ["rare"]  # музыка не прерывается


def test_youtube_answers_are_read():
    pics = [{"url": "https://x/a=w60-h60"}]

    class Api:
        def get_artist(self, channel):
            assert channel == "UC1"
            return {"monthlyListeners": "12.5K", "songs": {"browseId": "VLOL"}, "singles": {"results": [{"title": "One", "browseId": "MPRE1", "year": "2026"}, {"title": "?"}]},
                    "related": {"results": [{"title": "N", "browseId": "UC2", "subscribers": "3.1K"}]}}

        def get_playlist(self, playlist, limit):
            assert playlist == "OL"
            return {"tracks": [raw(1, views="1.6B plays"), raw(2, views=None)]}

        def get_album(self, album):
            return {"thumbnails": pics, "tracks": [raw(3, thumbnails=None), raw(4, length="0:20")]}

        def _send_request(self, what, body):
            def card(i, kind):
                go = {"browseEndpoint": {"browseId": i}}
                return {"musicTwoRowItemRenderer": {"title": {"runs": [{"text": "T", "navigationEndpoint": go}]}, "subtitle": {"runs": [{"text": kind}]}}}
            return {"x": [card("MPRE1", "Single"), card("MPRE2", "Album"), {"musicTwoRowItemRenderer": {}}]}

    tube = YouTube(Api())
    a = tube.brief("yt:UC1")
    assert a["listeners"] == 12_500 and a["near"] == [{"id": "yt:UC2", "fans": 3100}] and a["singles"] == [{"id": "MPRE1", "title": "One", "year": 2026}]
    assert [t["plays"] for t in tube.songs(a["songs"])] == [1_600_000_000, 0]
    assert [(t["id"], t["art"]) for t in tube.release("MPRE1")] == [("yt:v3", "https://x/a=w480-h480")]
    assert tube.latest() == [{"id": "MPRE1", "title": "T"}]
