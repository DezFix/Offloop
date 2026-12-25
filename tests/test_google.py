"""Синхронизация с подделанным сервером Google: он помнит любимое и плейлисты, как настоящий."""

import threading

import pytest

from offloop.app import create_app
from offloop.db import Store
from offloop.google import MANY, SETTLE, Google, merge, seconds, to_song
from offloop.youtube import Offline, parse

HEAD = {"X-Offloop": "1"}


def video(i, music=True, topic=True):
    return {"id": i, "snippet": {"title": f"Song {i}", "channelTitle": f"Artist {i}" + " - Topic" * topic, "channelId": "UC" + i,
                                 "categoryId": "10" if music else "27", "thumbnails": {}}, "contentDetails": {"duration": "PT3M20S"}}


class Answer:
    def __init__(self, code=200, data=None):
        self.status_code, self.data, self.content = code, data, data is not None

    def json(self):
        return self.data


def refuse(code, reason):
    return Answer(code, {"error": {"errors": [{"reason": reason}]}})


class Cloud:
    def __init__(self):
        self.likes, self.lists, self.names, self.lectures = [], {}, {}, set()
        self.quota, self.waiting, self.rows, self.writes = 10**6, 1, 0, 0
        self.hide_likes, self.channel = set(), "UCme"

    def post(self, url, data, timeout):
        if url.endswith("device/code"):
            return Answer(data={"device_code": "d", "user_code": "ABCD-EFGH", "verification_url": "https://www.google.com/device", "interval": 0})
        if url.endswith("revoke"):
            return Answer()
        if data["grant_type"] == "refresh_token":
            return Answer(data={"access_token": "a"} if data["refresh_token"] == "r" else {"error": "invalid_grant"})
        self.waiting -= 1
        return Answer(data={"error": "authorization_pending"} if self.waiting >= 0 else {"access_token": "a", "refresh_token": "r"})

    def request(self, method, url, params, json, timeout, headers):
        what = url.split("/v3/")[1]
        if method != "GET":
            self.quota -= 50
            self.writes += 1
            if self.quota < 0:
                return refuse(403, "quotaExceeded")
        if what == "channels":
            return Answer(data={"items": [{"id": self.channel, "snippet": {"title": "Me"}}]})
        if what == "videos/getRating":
            return Answer(data={"items": [{"videoId": i, "rating": "like" if i in self.likes else "none"} for i in params["id"].split(",")]})
        if what == "videos/rate":
            self.likes = [i for i in self.likes if i != params["id"]] + [params["id"]] * (params["rating"] == "like")
            return Answer(204)
        if what == "videos":
            ids = [i for i in self.likes if i not in self.hide_likes] if "myRating" in params else params["id"].split(",")
            start = int(params.get("pageToken", 0))
            page = {"items": [video(i, i not in self.lectures, i not in self.lectures) for i in ids[start : start + 50]]}
            return Answer(data=page | ({"nextPageToken": str(start + 50)} if start + 50 < len(ids) else {}))
        if what == "playlists" and method == "POST":
            rid = f"PL{len(self.names)}"
            self.names[rid], self.lists[rid] = json["snippet"]["title"], []
            assert json["status"]["privacyStatus"] == "private"
            return Answer(data={"id": rid})
        if what == "playlists" and method == "PUT":
            self.names[json["id"]] = json["snippet"]["title"]
            assert "description" in json["snippet"]
            return Answer(data={"id": json["id"]})
        if what == "playlists":
            return Answer(data={"items": [{"id": r, "snippet": {"title": n}, "contentDetails": {"itemCount": len(self.lists[r])}} for r, n in self.names.items()]})
        if method == "POST":
            self.rows += 1
            self.lists[json["snippet"]["playlistId"]].append((f"row{self.rows}", json["snippet"]["resourceId"]["videoId"]))
            return Answer(data={"id": "x"})
        if method == "DELETE":
            for rows in self.lists.values():
                rows[:] = [x for x in rows if x[0] != params["id"]]
            return Answer(204)
        return Answer(data={"items": [{"id": row, "contentDetails": {"videoId": i}} for row, i in self.lists[params["playlistId"]]]})

    def put(self, rid, name, ids):
        self.names[rid], self.lists[rid] = name, [(f"{rid}-{i}", i) for i in ids]


@pytest.fixture
def env(tmp_path):
    store, cloud = Store(tmp_path / "t.db"), Cloud()
    g = Google(store, cloud)
    store.set_google(client_id="c", client_secret="s", refresh="r")
    yield store, cloud, g
    store.close()


def song(store, i):
    store.save_tracks([parse({"videoId": i, "title": i, "artists": [{"name": i, "id": "UC"}], "length": "3:00", "videoType": "MUSIC_VIDEO_TYPE_ATV"})])
    return "yt:" + i


def liked(store):
    return {t["id"][3:] for t in store.marked("like")}


def items(store, name):
    return [t["id"][3:] for p in store.playlists() if p["name"] == name for t in p["tracks"]]


def later(store):
    """Прошло время: Google уже точно показал всё записанное."""
    with store.db as db:
        db.execute("UPDATE google_base SET at=at-?", (SETTLE,))


def test_merge():
    old = dict.fromkeys("abcd", 0.0)
    assert merge(set("abx"), set("acy"), old, 10**6) == {"push": {"x"}, "unpush": {"c"}, "pull": {"y"}, "unpull": {"b"}}
    assert merge({"a"}, set(), {"a": 10**6}, 10**6)["unpull"] == set()  # только что добавлено, Google ещё не показывает
    assert merge(set("ab"), set("bc"), {}, 0) == {"push": {"a"}, "unpush": set(), "pull": {"c"}, "unpull": set()}


def test_song_from_api():
    assert (seconds("PT1H2M3S"), seconds("PT45S"), seconds("")) == (3723, 45, 0)
    assert to_song(video("a"))["artist"] == "Artist a"
    clip = video("b", topic=False)
    clip["snippet"]["title"] = "Band - Hit (Official Video)"
    assert (to_song(clip)["artist"], to_song(clip)["title"]) == ("Band", "Hit")


def test_sign_in(env):
    store, cloud, g = env
    store.set_google(refresh="")
    g.connect()
    assert g.status()["code"] == "ABCD-EFGH" and not g.poll()
    assert g.poll() and store.google("refresh") == "r" and g.status()["code"] is None


def test_first_sync_joins_both_sides_and_deletes_nothing(env):
    store, cloud, g = env
    cloud.likes, cloud.lectures = ["a", "b", "talk"], {"talk"}
    cloud.put("P1", "Утро", ["m", "n"])
    cloud.put("P2", "Лекции", ["talk"])
    store.set_mark(song(store, "x"), "like", True)
    twin = store.add_playlist("утро")
    store.set_item(twin, song(store, "z"), True)
    mine = store.add_playlist("Моё")
    store.set_item(mine, song(store, "q"), True)
    g.sync()
    assert g.error == "" and liked(store) == {"a", "b", "x"} and set(cloud.likes) == {"a", "b", "talk", "x"}
    assert set(items(store, "Утро")) == {"m", "n", "z"} and [i for _, i in cloud.lists["P1"]] == ["m", "n", "z"]
    assert "Лекции" not in {p["name"] for p in store.playlists()}
    made = next(r for r, n in cloud.names.items() if n == "Моё")
    assert [i for _, i in cloud.lists[made]] == ["q"]
    before = cloud.writes
    g.sync()
    assert cloud.writes == before  # повторная сверка ничего не меняет


def test_playlists_keep_only_music_and_youtube_is_untouched(env):
    store, cloud, g = env
    cloud.put("P1", "Утро", ["m", "n", "vlog", "talk"])
    g.sync()  # раньше видео попадали в плейлист: повторяем это состояние
    playlist = store.playlists()[0]["id"]
    assert "vlog" in items(store, "Утро")
    with store.db as db:
        db.execute("DELETE FROM google_kind")
    cloud.lectures = {"vlog", "talk", "own"}
    writes = cloud.writes
    for _ in range(2):
        g.sync()
        later(store)
    assert items(store, "Утро") == ["m", "n"] and cloud.writes == writes
    assert [i for _, i in cloud.lists["P1"]] == ["m", "n", "vlog", "talk"]
    assert store.google_lists()[0]["count"] == 2
    store.set_item(playlist, song(store, "own"), True)  # выбрано в Offloop: остаётся при любой рубрике
    for _ in range(3):
        g.sync()
        later(store)
    assert "own" in items(store, "Утро") and [i for _, i in cloud.lists["P1"]].count("own") == 1


def test_phone_joins_by_qr(env, tmp_path):
    store, cloud, g = env
    key = {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "GOCSPX-abcdefghij", "refresh": "1//0abc-DEF_ghi"}
    store.set_google(**key)
    revoked, post = [], cloud.post

    def answer(url, data, timeout):
        if url.endswith("revoke"):
            revoked.append(data["token"])
        if data.get("refresh_token") == key["refresh"]:
            return Answer(data={"access_token": "a"})
        return post(url, data, timeout)

    cloud.post, cloud.likes = answer, ["a"]
    pc = create_app(store, google=g, background=False).test_client()
    assert pc.post("/api/google/share", json={}, headers=HEAD).json["svg"].startswith("<svg")
    assert pc.post("/api/google/share", json={}).status_code == 403
    assert key["refresh"] not in pc.get("/api/google").text

    phone_store = Store(tmp_path / "phone.db")
    phone_store.set_google(client_id="old", client_secret="old", refresh="old")
    pg = Google(phone_store, cloud)
    phone = create_app(phone_store, google=pg, background=False).test_client()
    for bad in ("https://example.com", g.share().replace("0abc", "gone")):
        assert phone.post("/api/google/join", json={"text": bad}, headers=HEAD).status_code == 400
        assert phone_store.google("refresh") == "old"  # неудача прежний вход не портит
    r = phone.post("/api/google/join", json={"text": g.share()}, headers=HEAD).json
    assert r["on"] and r["guest"] and liked(phone_store) == {"a"} and revoked == []
    pg.disconnect()
    assert revoked == [] and not pg.status()["on"]  # ПК остаётся подключённым
    g.disconnect()
    assert revoked == [key["refresh"]]
    phone_store.close()


def test_changes_go_both_ways(env):
    store, cloud, g = env
    cloud.likes = ["a", "b", "c"]
    cloud.put("P1", "Утро", ["m", "n", "o"])
    g.sync()
    later(store)
    store.set_mark("yt:a", "like", False)
    cloud.likes.remove("b")
    playlist = store.playlists()[0]["id"]
    store.set_item(playlist, "yt:m", False)
    cloud.lists["P1"] = [x for x in cloud.lists["P1"] if x[1] != "n"] + [("new", "p")]
    cloud.names["P1"] = "Вечер"
    g.sync()
    assert liked(store) == {"c"} == set(cloud.likes)
    assert items(store, "Вечер") == ["o", "p"] and [i for _, i in cloud.lists["P1"]] == ["o", "p"]


def test_short_answer_from_google_does_not_delete_likes(env):
    store, cloud, g = env
    cloud.likes = ["a", "b"]
    g.sync()
    later(store)
    cloud.hide_likes = {"a"}  # песня в любимом, но в списке её нет
    g.sync()
    assert liked(store) == {"a", "b"}


def test_mass_deletion_waits_for_yes(env):
    store, cloud, g = env
    cloud.likes = [f"s{i}" for i in range(MANY + 40)]
    g.sync()
    assert len(liked(store)) == MANY + 40
    later(store)
    cloud.likes = []
    g.sync()
    assert len(liked(store)) == MANY + 40 and g.asks["count"] == MANY + 40 and cloud.likes == []
    g.sync(force=True)
    assert liked(store) == set() and g.asks is None


def test_deleted_playlist_survives_on_the_other_side(env):
    store, cloud, g = env
    cloud.put("P1", "Один", ["m"])
    cloud.put("P2", "Два", ["n"])
    g.sync()
    store.drop_playlist(next(p["id"] for p in store.playlists() if p["name"] == "Один"))
    del cloud.names["P2"], cloud.lists["P2"]
    for _ in range(2):
        g.sync()
    assert [p["name"] for p in store.playlists()] == ["Два"] and list(cloud.names) == ["P1"] and cloud.lists["P1"]


def test_quota_stops_and_continues_tomorrow(env):
    store, cloud, g = env
    for i in "abcde":
        store.set_mark(song(store, i), "like", True)
    cloud.quota = 100
    g.sync()
    assert "лимит" in g.error and len(cloud.likes) == 2
    cloud.quota = 10**6
    g.sync()
    assert set(cloud.likes) == set("abcde") and g.error == ""


def test_forgotten_sign_in_asks_again(env):
    store, _, g = env
    store.set_google(refresh="old")
    g.sync()
    assert "ещё раз" in g.error and not g.status()["on"]


def test_known_songs_are_not_offered_as_new(env):
    store, cloud, g = env
    cloud.likes = ["a"]
    cloud.put("P1", "Утро", ["m"])
    g.sync()
    assert {"yt:a", "yt:m"} <= store.for_algorithm([]).last.keys()


def test_http(env):
    store, _, g = env
    http = create_app(store, google=g, background=False).test_client()
    bad = http.post("/api/google/client", json={"id": "x", "secret": "y"}, headers=HEAD)
    assert bad.status_code == 400
    ok = http.post("/api/google/client", json={"id": "1-a.apps.googleusercontent.com", "secret": "GOCSPX-abcdefghij"}, headers=HEAD).json
    assert ok["client"] and not ok["on"] and "GOCSPX" not in str(ok)
    assert http.post("/api/google/connect", json={}, headers=HEAD).json["code"] == "ABCD-EFGH"
    assert "GOCSPX" not in http.get("/api/state").text
    http.patch("/api/settings", json={"lang": "en"}, headers=HEAD)
    assert 'data-lang="en"' in http.get("/").text
    r = http.patch("/api/settings", json={"bands": [1] * 9, "width": 201}, headers=HEAD).json
    assert r["ignored"] == ["bands", "width"]


def test_rename_goes_both_ways(env):
    store, cloud, g = env
    cloud.put("P1", "Старое", ["a"])
    g.sync()
    playlist = store.playlists()[0]["id"]
    store.rename_playlist(playlist, "Моё")
    g.sync()
    assert cloud.names["P1"] == "Моё" and store.playlists()[0]["name"] == "Моё"
    cloud.names["P1"] = "Из YouTube"
    g.sync()
    assert cloud.names["P1"] == "Из YouTube" and store.playlists()[0]["name"] == "Из YouTube"


def test_new_playlist_does_not_inherit_the_link_of_a_deleted_one(env):
    store, cloud, g = env
    cloud.put("P1", "Старое", ["a", "b"])
    g.sync()
    later(store)
    store.drop_playlist(store.playlists()[0]["id"])
    new = store.add_playlist("Новое")  # SQLite выдаёт новому плейлисту освободившийся номер
    store.set_item(new, song(store, "z"), True)
    g.sync()
    assert cloud.names["P1"] == "Старое" and [i for _, i in cloud.lists["P1"]] == ["a", "b"]
    made = next(r for r, n in cloud.names.items() if n == "Новое")
    assert [i for _, i in cloud.lists[made]] == ["z"]


def test_deleted_playlist_can_be_switched_on_again(env):
    store, cloud, g = env
    cloud.put("P1", "Один", ["a"])
    cloud.put("P2", "Два", ["b"])
    g.sync()
    store.drop_playlist(next(p["id"] for p in store.playlists() if p["name"] == "Один"))
    g.sync()
    store.set_google_list("P1", on=True)
    g.sync()
    assert g.error == "" and items(store, "Один") == ["a"]


def test_song_refused_by_google_stays_here(env):
    store, cloud, g = env
    playlist = store.add_playlist("Моё")
    store.set_item(playlist, song(store, "closed"), True)
    store.set_mark("yt:closed", "like", True)
    real = cloud.request

    def request(method, url, params, json, timeout, headers):
        if method == "POST" and ("playlistItems" in url or url.endswith("rate")):
            cloud.writes += 1
            return refuse(404, "videoNotFound")
        return real(method, url, params, json, timeout, headers)

    cloud.request = request
    g.sync()
    writes = cloud.writes
    for _ in range(2):
        later(store)
        g.sync()
    assert items(store, "Моё") == ["closed"] and liked(store) == {"closed"}
    assert cloud.writes == writes  # и не просим о ней каждый раз


def test_other_account_does_not_delete_songs(env):
    store, cloud, g = env
    cloud.likes = ["a", "b"]
    cloud.put("P1", "Утро", ["m"])
    g.sync()
    later(store)
    other = Cloud()
    other.channel, other.waiting = "UCother", 0
    g.http = other
    g.connect()
    assert g.poll()
    g.sync()
    assert liked(store) == {"a", "b"} and items(store, "Утро") == ["m"]


def test_lost_connection_does_not_stop_sign_in(env, monkeypatch):
    store, cloud, g = env
    store.set_google(refresh="")
    g.connect()
    answers = iter([Offline("нет сети"), True])

    def poll():
        x = next(answers)
        if isinstance(x, Exception):
            raise x
        g.flow = None
        return x

    class Stop(BaseException):
        pass

    def wait(_):
        raise Stop

    monkeypatch.setattr(g, "poll", poll)
    monkeypatch.setattr(g.wake, "wait", wait)
    done = []
    monkeypatch.setattr(g, "sync", lambda: done.append(1))
    with pytest.raises(Stop):
        g.run()
    assert done == [1, 1]  # после входа и ещё раз на обычном круге


def test_sync_button_works_while_songs_are_being_searched(env):
    store, cloud, g = env
    started, free = threading.Event(), threading.Event()

    class Slow:
        def explore(self, video):
            started.set()
            free.wait(10)
            return {}

        def songs_of(self, genre):
            return []

        def facts(self, track):
            return {}

    synced = threading.Event()
    g.sync = lambda force=False: synced.set() if force else None
    http = create_app(store, Slow(), Slow(), google=g).test_client()
    http.post("/api/plays", json={"track": song(store, "x")}, headers=HEAD)
    try:
        assert started.wait(5)
        http.post("/api/google/sync", json={"force": True}, headers=HEAD)
        assert synced.wait(2)
    finally:
        free.set()
