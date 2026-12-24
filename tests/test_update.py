"""Обновление: берём только новую версию с GitHub и только с верной контрольной суммой."""

import hashlib

import pytest

from offloop import update
from offloop.app import create_app
from offloop.db import Store
from offloop.update import Updater
from offloop.window import zoom_for
from offloop.youtube import Offline

BODY = b"setup" * 1000


class Answer:
    status_code = 200

    def __init__(self, data=None, body=b""):
        self.data, self.body = data, body

    def json(self):
        return self.data

    def iter_content(self, size):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class Hub:
    """GitHub с одним выпуском."""

    def __init__(self, version="0.9.0", **asset):
        name = f"Offloop-Setup-{version}.exe"
        self.body = BODY
        self.asset = {"name": name, "size": len(BODY), "digest": "sha256:" + hashlib.sha256(BODY).hexdigest(),
                      "browser_download_url": f"{update.FILES}v{version}/{name}"} | asset
        self.data = {"tag_name": "v" + version, "assets": [self.asset]}

    def get(self, url, **_):
        return Answer(self.data) if url == update.LATEST else Answer(body=self.body)


def make(tmp_path, hub, kind="exe"):
    return Updater(tmp_path, kind, hub, current="0.8.0")


def test_finds_and_downloads(tmp_path, monkeypatch):
    u, calls = make(tmp_path, Hub()), []
    monkeypatch.setattr(update.subprocess, "Popen", lambda args, **k: calls.append((args, k["env"])))
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "x")
    u.check()
    assert u.state()["version"] == "0.9.0" and not u.finish()
    u.fetch()
    assert u.stage == "ready" and u.file.read_bytes() == BODY
    assert u.finish() and "/VERYSILENT" in calls[0][0] and "/RELAUNCH=1" not in calls[0][0] and "_PYI_APPLICATION_HOME_DIR" not in calls[0][1]
    assert not u.finish()  # не получилось с первого раза: сами больше не пробуем
    u.restart = True
    assert u.finish() and "/RELAUNCH=1" in calls[1][0]
    u.file.write_bytes(b"x" * len(BODY))  # файл подменили
    assert not u.finish()


@pytest.mark.parametrize("hub", [Hub("0.8.0"), Hub("0.7.9"), Hub("1.0.0-beta"), Hub(digest=None), Hub(size=0), Hub(name="other.exe"),
                                 Hub(browser_download_url="https://example.com/Offloop-Setup-0.9.0.exe")])
def test_ignores_old_and_strange(tmp_path, hub):
    u = make(tmp_path, hub)
    u.check()
    assert u.found is None


@pytest.mark.parametrize("body", [b"evil!" * 1000, BODY[:-1], BODY + b"1"])
def test_broken_file_is_not_kept(tmp_path, body):
    hub = Hub()
    hub.body = body
    u = make(tmp_path, hub)
    u.check()
    u.fetch()
    assert u.stage == "" and u.error and not any(f.name.startswith("Offloop") for f in u.folder.iterdir())


def test_strange_answer_is_offline(tmp_path):
    hub = Hub()
    hub.data = {"message": "rate limit"}
    with pytest.raises(Offline):
        make(tmp_path, hub).check()


def test_window_learns_when_github_has_answered(tmp_path, monkeypatch):
    u, waits = make(tmp_path, Hub(), "apk"), []

    class Stop(BaseException):
        pass

    def wait(_):
        waits.append(u.state()["asked"])
        raise Stop

    monkeypatch.setattr(u.wake, "wait", wait)
    assert u.state()["asked"] is False
    u.opened()  # ещё не спросили ни разу: поток и так спросит
    assert not u.wake.is_set()
    for allowed in (True, False):
        with pytest.raises(Stop):
            u.run(lambda: allowed)
    assert waits == [True, True]
    u.opened()
    assert u.asked and not u.wake.is_set()  # спрашивали только что
    u.at -= update.OPENED + 1
    u.opened()
    assert not u.asked and u.wake.is_set()


def test_search_may_start_at_once(tmp_path, monkeypatch):
    """Поток обновлений мог обогнать create_app, упасть и замолчать на шесть часов."""

    class Now:
        def __init__(self, target, args=(), daemon=None):
            self.start = lambda: target(*args)

    class Quiet:
        kind, seen = "apk", []

        def run(self, allowed=lambda: None):
            self.seen.append(allowed())

    store = Store(tmp_path / "t.db")
    monkeypatch.setattr("offloop.app.threading.Thread", Now)
    create_app(store, google=Quiet(), updater=Quiet())
    assert Quiet.seen == [None, True]
    store.close()


def test_http(tmp_path):
    store, head = Store(tmp_path / "t.db"), {"X-Offloop": "1"}
    http = create_app(store, background=False).test_client()
    assert http.get("/api/update").json["on"] is False and http.get("/api/window").json == {"own": False, "max": False, "tray": False}
    assert http.post("/api/update/install", headers=head).status_code == 404
    assert http.post("/api/window/close").status_code == 403 and http.post("/api/window/boom", headers=head).status_code == 404
    apk = Hub(name="Offloop-0.9.0.apk", browser_download_url=update.FILES + "v0.9.0/Offloop-0.9.0.apk")
    u = make(tmp_path, apk, "apk")
    http = create_app(store, background=False, updater=u).test_client()
    assert http.post("/api/update/check", headers=head).json["version"] == "0.9.0"
    assert http.post("/api/update/get", headers=head).json["stage"] == "ready"
    assert http.post("/api/update/install", headers=head).json["path"] == str(u.file)
    store.close()


def test_zoom_grows_with_window():
    assert zoom_for(1240, 820) == zoom_for(380, 560) == 1
    assert 1.05 <= zoom_for(1920, 1040) <= 1.2 and 1.3 <= zoom_for(2560, 1400) <= 1.6 and 1.8 <= zoom_for(3840, 2120) <= 2.2
