"""Копия данных, объединение и обмен между устройствами."""

import json
import time

import pytest
import requests

from offloop import swap as swap_module
from offloop.backup import Foreign, check, merge, pack
from offloop.db import Store
from offloop.swap import Swap, sign
from offloop.youtube import parse
from test_app import HEAD, env, listen, raw  # noqa: F401

SONGS = [parse(raw(i)) for i in range(12)]


@pytest.fixture
def two(tmp_path):
    a, b = Store(tmp_path / "a.db"), Store(tmp_path / "b.db")
    for s in (a, b):
        s.save_tracks(SONGS)
    yield a, b
    a.close(), b.close()


def played(store, n, heard=190):
    store.end_play(store.add_play(f"yt:v{n}", None, [], True), heard)


def send(a, b, both=False):
    return merge(b, check(json.loads(json.dumps(pack(a, {})))), both)


def look(store):
    return ({(r["track"], r["at"], r["value"]) for r in store.db.execute("SELECT * FROM play")}, [t["id"] for t in store.marked("like")], [t["id"] for t in store.marked("ban")],
            sorted((p["name"], tuple(t["id"] for t in p["tracks"])) for p in store.playlists()), store.banned_artists())


def test_copy_restores_everything_on_a_new_device(env, tmp_path):  # noqa: F811
    http, store, tube = env
    store.save_tracks(tube.all)
    listen(http, "yt:v1")
    listen(http, "yt:v2", heard=3)
    http.put("/api/marks/like/yt:v1", headers=HEAD)
    http.put("/api/marks/ban/yt:v2", headers=HEAD)
    http.put("/api/artists/yt:UC0123456789/ban", headers=HEAD)
    http.post("/api/playlists", json={"name": "Мой", "tracks": ["yt:v3", "yt:v4"]}, headers=HEAD)
    http.patch("/api/settings", json={"theme": "light"}, headers=HEAD)
    store.set_google(client_secret="тайна", refresh_token="тайна")
    copy = http.get("/api/backup")
    assert "тайна" not in copy.text
    from offloop.app import create_app
    other = Store(tmp_path / "new.db")
    new = create_app(other, tube, background=False).test_client()
    r = new.post("/api/backup", data=copy.data, headers=HEAD | {"Content-Type": "application/json"}).json
    assert (r["songs"], r["likes"], r["lists"], r["settings"]["theme"]) == (2, 1, 1, "light")
    assert look(other) == look(store) and other.heard() == {"yt:v1", "yt:v2"}
    again = new.post("/api/backup", data=copy.data, headers=HEAD | {"Content-Type": "application/json"}).json
    assert (again["plays"], again["songs"], again["likes"], again["lists"]) == (0, 0, 0, 0) and look(other) == look(store)
    # на устройстве, которым уже пользуются, настройки остаются свои
    new.patch("/api/settings", json={"theme": "dark"}, headers=HEAD)
    assert new.post("/api/backup", data=copy.data, headers=HEAD | {"Content-Type": "application/json"}).json["settings"]["theme"] == "dark"
    other.close()


def test_big_copy_is_accepted_and_junk_is_not(env):  # noqa: F811
    http, store, _ = env
    good = pack(store)
    assert http.post("/api/backup", json=good | {"pad": "x" * 600_000}, headers=HEAD).status_code == 200
    for bad in ({}, [], {"offloop": 2}, good | {"tracks": [["yt:v1"]]}, good | {"tracks": [["<b>", "t", "a", "", None, None, 1, None, None]]},
                good | {"plays": [1]}, good | {"since": "x"}, good | {"playlists": [{"uid": "1", "name": "x"}]}, {"theme": "dark"}):
        assert http.post("/api/backup", json=bad, headers=HEAD).status_code == 400
    evil = ["yt:x1", "T", "A", "", None, None, 100, "javascript:alert(1)", "javascript:alert(1)"]
    track = check(good | {"tracks": [evil]})["tracks"]["yt:x1"]
    assert track["art"] is None and track["link"].startswith("https://music.youtube.com/")


def test_file_only_adds_and_brings_back_what_was_removed(two):
    a, _ = two
    a.set_mark("yt:v1", "like", True)
    p = a.add_playlist("Мой")
    a.set_item(p, "yt:v2", True)
    copy = check(pack(a))
    a.set_mark("yt:v1", "like", False)
    a.drop_playlist(p)
    a.set_mark("yt:v5", "like", True)
    assert merge(a, copy)["lists"] == 1
    assert {t["id"] for t in a.marked("like")} == {"yt:v1", "yt:v5"} and [t["id"] for t in a.playlists()[0]["tracks"]] == ["yt:v2"]


def test_exchange_makes_both_the_same_and_respects_removals(two):
    a, b = two
    played(a, 1), played(b, 2)
    a.set_mark("yt:v1", "like", True), b.set_mark("yt:v2", "like", True)
    pa, pb = a.add_playlist("Дорога"), b.add_playlist("дорога")
    a.set_item(pa, "yt:v3", True), b.set_item(pb, "yt:v4", True)
    a.ban_artist("yt:UC0123456789", "Someone", True)

    def exchange():
        send(a, b, True), send(b, a, True)

    exchange()
    assert a.heard() == b.heard() == {"yt:v1", "yt:v2"} and len(a.playlists()) == len(b.playlists()) == 1
    assert {t["id"] for t in b.playlists()[0]["tracks"]} == {"yt:v3", "yt:v4"} and look(a)[0] == look(b)[0] and b.banned_artists()
    a.set_mark("yt:v2", "like", False)
    b.set_item(pb, "yt:v3", False)
    b.rename_playlist(pb, "Для машины")
    a.ban_artist("yt:UC0123456789", "", False)
    b.set_mark("yt:v1", "ban", True)
    exchange()
    for s in two:
        assert [t["id"] for t in s.marked("like")] == [] and [t["id"] for t in s.marked("ban")] == ["yt:v1"] and not s.banned_artists()
        assert [(p["name"], [t["id"] for t in p["tracks"]]) for p in s.playlists()] == [("Для машины", ["yt:v4"])]
    a.drop_playlist(pa)
    exchange()
    assert a.playlists() == b.playlists() == []
    b.set_mark("yt:v2", "like", True)  # вернули после удаления: возвращается везде
    exchange()
    assert [t["id"] for t in a.marked("like")] == ["yt:v2"]


def test_cleared_history_does_not_come_back(two):
    a, b = two
    played(a, 1)
    send(a, b, True)
    a.clear_history()
    played(a, 3)
    send(b, a, True)
    assert a.heard() == {"yt:v3"} and b.heard() == {"yt:v1"}


def test_order_of_history_survives_the_exchange(two):
    a, b = two
    played(a, 1)
    time.sleep(0.01)
    played(b, 2)
    send(a, b, True)
    assert [t["id"] for t in b.history()] == ["yt:v2", "yt:v1"] and b.for_algorithm([]).recent[-1].track.id == "yt:v2"


def test_unfinished_play_is_completed_later(two):
    a, b = two
    p = a.add_play("yt:v1", None, [], True)
    send(a, b, True)
    a.end_play(p, 190)
    assert send(a, b, True)["plays"] == 0 and look(a)[0] == look(b)[0]


def test_phone_and_pc_exchange_by_code(two, monkeypatch):
    pc, phone = two
    played(pc, 1), played(phone, 2)
    monkeypatch.setattr(swap_module, "addresses", lambda: ["127.0.0.1"])
    changed = []
    door = Swap(pc, "127.0.0.1", lambda: changed.append(1))
    code = door.open()
    port, key = code.split("|")[1:3]
    url = f"http://127.0.0.1:{port}"
    assert requests.post(url + "/swap", data=b"x", headers={"X-Sign": "00"}, timeout=5).status_code == 403
    assert requests.get(url + "/swap", timeout=5).status_code == 404
    assert requests.post(url + "/swap", data=b"x", headers={"X-Sign": sign(key, "ask", b"x")}, timeout=5).status_code == 400
    with pytest.raises(requests.RequestException):  # чужой ключ
        Swap(phone).join(code.replace(key, "A" * 24))
    assert Swap(phone).join(code)["songs"] == 1
    assert pc.heard() == phone.heard() == {"yt:v1", "yt:v2"} and door.done["songs"] == 1 and changed
    for _ in range(50):
        if not door.server:
            break
        time.sleep(0.05)
    assert not door.state()["open"]  # один код, один обмен
    with pytest.raises(requests.RequestException):
        Swap(phone).join(code)
    assert Swap(phone).join("OFFLOOP1|x") is None
    with pytest.raises(requests.RequestException):  # только домашняя сеть
        Swap(phone).join(f"OFFLOOP2|80|{'a' * 24}|8.8.8.8")


def test_only_copy_format_is_read(two):
    with pytest.raises(Foreign):
        check({"offloop": 1})
