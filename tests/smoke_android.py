"""Проверка APK на эмуляторе: музыка играет, в том числе с погашенным экраном, шторка управляет.

python tests/smoke_android.py Offloop.apk
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import websocket

APP = "app.offloop"
# «#» в конце: к адресу blob нельзя дописать «?again», с которым плеер заново открывает оборванную песню
TONE = """(() => {
  const rate = 8000, n = rate * 180, v = new DataView(new ArrayBuffer(44 + n)), text = (at, s) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF"); v.setUint32(4, 36 + n, true); text(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate, true); v.setUint16(32, 1, true); v.setUint16(34, 8, true); text(36, "data"); v.setUint32(40, n, true);
  for (let i = 0; i < n; i++) v.setUint8(44 + i, 128 + 40 * Math.sin(i * 440 * 2 * Math.PI / rate));
  const url = URL.createObjectURL(new Blob([v], {type: "audio/wav"}));
  source = () => url + "#"; els.forEach(drop);
})()"""


def adb(*args, check=True):
    return subprocess.run(["adb", *args], check=check, timeout=120, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def alive():
    """Отвечает ли сам эмулятор. adb get-state не годится: упавший он ещё долго считает подключённым."""
    try:
        return "ok" in subprocess.run(["adb", "shell", "echo", "ok"], timeout=20, capture_output=True, text=True).stdout
    except subprocess.TimeoutExpired:
        return False


def shot(name):
    with open(f"shots/{name}.png", "wb") as f:
        f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], timeout=60, capture_output=True).stdout)


def wait(what, get, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if value := get():
                print("есть:", what, flush=True)
                return value
        except (OSError, StopIteration, KeyError):
            pass
        time.sleep(1)
    raise SystemExit(f"НЕ ДОЖДАЛИСЬ: {what}")


class Page:
    """Страница внутри приложения через отладку WebView."""

    def __init__(self):
        pid = adb("shell", "pidof", APP, check=False).strip()
        if not pid:
            raise OSError("приложение ещё не запустилось")
        adb("forward", "tcp:9222", f"localabstract:webview_devtools_remote_{pid}")
        pages = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json", timeout=5))
        url = next(p["webSocketDebuggerUrl"] for p in pages if p["url"].startswith("http://127.0.0.1"))
        self.ws, self.n = websocket.create_connection(url, timeout=60, suppress_origin=True), 0

    def js(self, code):
        self.n += 1
        params = {"expression": code, "awaitPromise": True, "returnByValue": True}
        self.ws.send(json.dumps({"id": self.n, "method": "Runtime.evaluate", "params": params}))
        while (answer := json.loads(self.ws.recv())).get("id") != self.n:
            pass
        result = answer["result"]
        if "exceptionDetails" in result:
            raise SystemExit(f"Ошибка на странице: {result['exceptionDetails']}")
        return result["result"].get("value")


def main(apk):
    adb("install", "-r", apk)
    adb("logcat", "-c")
    # камеру эмулятора не включаем, он от неё падает: WebView сам покажет вместо неё тестовую картинку
    adb("shell", "echo '_ --use-fake-device-for-media-stream' > /data/local/tmp/webview-command-line")
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    page = wait("страница Offloop", Page, 90)
    try:
        wait("подобранная песня", lambda: page.js("typeof nxt !== 'undefined' && nxt && nxt.track.title"), 150)
    except SystemExit:
        print("подбор:", page.js("JSON.stringify({идёт: !!picking, ошибка: pickError && [pickError.name, pickError.message]})"), flush=True)
        print("YouTube Music:", page.js("fetch('/api/search?q=queen').then(async r => r.status + ' ' + (await r.text()).slice(0, 300))"), flush=True)
        raise
    time.sleep(3)
    shot("0-welcome")
    assert page.js("view.step") == 0, "нет приветствия при первом запуске"
    page.js("act('hi', -1)")
    time.sleep(1)
    shot("1-home")

    print("из YouTube Music:", page.js("nxt.track.artist + ' - ' + nxt.track.title"), flush=True)
    code = page.js("fetch(source(nxt.track), {headers: {Range: 'bytes=0-999'}}).then(r => r.status)")
    print("звук YouTube на этом сервере:", "есть" if code == 206 else f"не отдан, код {code}", flush=True)
    adb("shell", "pm", "grant", APP, "android.permission.CAMERA")
    page.js("act('scan')")
    wait("камера для QR-кода", lambda: page.js("$('#scan video')?.videoWidth"), 30)
    page.js("goBack()")
    assert page.js("!$('#scan').open && !eye"), "камера не выключилась"
    page.js(TONE)  # серверам GitHub YouTube часто не отдаёт звук: дальше вместо него три минуты тона

    page.js("act('wow')")
    spot = "playing && el().currentTime"
    sounds = "playing && !el().paused && graph.c.state === 'running' && el().currentTime"
    wait("звук", lambda: (page.js(spot) or 0) > 2, 40)
    # карточка должна появляться плавно: ловим промежуточные кадры
    seen = page.js("""new Promise(done => {
      act('full'); const seen = [], until = performance.now() + 6000, f = $('.full');
      const step = () => { seen.push(+getComputedStyle(f).opacity); performance.now() > until || (seen.length > 1 && !f.getAnimations().length) ? done(seen) : requestAnimationFrame(step); };
      requestAnimationFrame(step);
    })""")
    print("кадры появления карточки:", [round(x, 2) for x in seen], flush=True)
    assert any(0 < x < 1 for x in seen), "анимации не видно"
    time.sleep(3)
    shot("2-player")

    title = page.js("cur.track.title")
    media = lambda: next(iter(re.findall(r"Offloop app\.offloop.*?(?=\n    \S|\Z)", adb("shell", "dumpsys", "media_session"), re.S)), "")
    wait("песня в шторке", lambda: title[:12] in media(), 20)
    adb("shell", "input", "swipe", "540", "2", "540", "1600", "400")
    time.sleep(10)
    shot("3-shade")
    adb("shell", "cmd", "statusbar", "collapse")

    # погашенный экран: ставим песню почти в конец и ждём, что следующая начнётся сама
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
    wait("следующая песня готова", lambda: page.js("!!nxt"), 30)
    page.js("seek(el().duration - 25)")
    wait("следующая песня при погашенном экране", lambda: page.js("cur.track.title") != title, 60)
    # считаем по всем песням: какая-то могла смениться
    heard, last = 0, page.js("[cur.track.id, el().currentTime]")
    for _ in range(15):
        time.sleep(2)
        spot = page.js("[cur.track.id, el().currentTime]")
        if spot[0] != last[0]:
            print("смена песни:", last, "->", spot, flush=True)
        heard += max(0, spot[1] - (last[1] if spot[0] == last[0] else 0))
        last = spot
    print(f"за 30 секунд с погашенным экраном сыграло {heard:.0f} с", flush=True)
    assert heard > 20

    adb("shell", "cmd", "media_session", "dispatch", "pause")
    wait("пауза с гарнитуры", lambda: page.js("!playing"), 30)
    adb("shell", "cmd", "media_session", "dispatch", "play")
    wait("продолжение с гарнитуры", lambda: page.js("playing"), 30)
    # долгая пауза: обработка звука засыпает, а поток песни обрывается. Музыка должна продолжиться с того же места
    wait("звук после короткой паузы", lambda: (page.js(sounds) or 0) > 1, 20)
    for what, harm in (("долгой паузы", ""), ("обрыва на паузе", "el().src = '/api/stream/none'")):
        adb("shell", "cmd", "media_session", "dispatch", "pause")
        wait("пауза", lambda: page.js("!playing"), 20)
        at = page.js("lastPos")
        page.js(harm or "0")
        time.sleep(8)
        assert "PAUSED" in media(), "после паузы песня пропала из шторки"
        adb("shell", "cmd", "media_session", "dispatch", "play")
        wait(f"звук после {what}", lambda: at + 1 < (page.js(sounds) or 0) < at + 40, 30)

    now = page.js("cur.track.title")
    adb("shell", "cmd", "media_session", "dispatch", "next")
    wait("следующая с гарнитуры", lambda: page.js("cur.track.title") != now, 20)

    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "wm", "dismiss-keyguard")
    adb("shell", "am", "start", "-n", f"{APP}/.MainActivity")
    time.sleep(2)
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    wait("кнопка «Назад» закрывает плеер", lambda: page.js("!view.full"), 10)
    page.js("act('share', cur.track.id)")
    wait("системное окно «Поделиться»", lambda: "ChooserActivity" in adb("shell", "dumpsys", "activity", "activities"), 20)
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    time.sleep(2)

    # обновление: отдаём системе этот же APK, она должна поставить его поверх, не тронув данные
    adb("shell", "appops", "set", APP, "REQUEST_INSTALL_PACKAGES", "allow")
    adb("push", apk, "/data/local/tmp/new.apk")
    adb("shell", f"run-as {APP} sh -c 'mkdir -p files/updates && cp /data/local/tmp/new.apk files/updates/Offloop-test.apk'")
    folder = lambda: adb("shell", "pm", "path", APP, check=False).strip()
    old = folder()
    page.js(f"phone.install('/data/data/{APP}/files/updates/Offloop-test.apk')")
    wait("обновление поставилось", lambda: folder() not in ("", old), 60)
    time.sleep(3)
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    page = wait("страница после обновления", Page, 90)
    wait("песня после обновления", lambda: page.js("typeof nxt !== 'undefined' && nxt && nxt.track.title"), 150)
    assert page.js("view.step") != 0, "после обновления пропали данные: снова приветствие"
    shot("4-update")

    # виджет и машина включают музыку без окна
    assert f"{APP}/.Widget" in adb("shell", "dumpsys", "appwidget") or f"{APP}.Widget" in adb("shell", "dumpsys", "appwidget"), "виджета нет в списке"
    menu = adb("shell", f"run-as {APP} cat shared_prefs/music.xml")
    assert "wow:" in menu and "playmix:" in menu, "страница не передала список для машины"
    page.js("api('PATCH', 'settings', {welcomed: true}).then(() => 0)")
    adb("shell", "am", "force-stop", APP)
    adb("logcat", "-c")
    adb("shell", "am", "start-foreground-service", "-n", f"{APP}/.MusicService", "-a", "toggle")
    page = wait("страница без окна", Page, 90)
    wait("команда виджета дошла", lambda: page.js("typeof cur !== 'undefined' && cur && cur.play"), 60)
    page.js(TONE)
    page.js("phoneDo('wow:')")
    first = wait("звук без окна", lambda: page.js(sounds), 60)
    assert "MainActivity" not in adb("shell", "dumpsys activity activities | grep -i resumed", check=False), "окно открылось само"
    assert "PLAYING" in media() or "state=3" in media(), "машина не видит, что музыка играет"
    song = page.js("cur.track.id")
    adb("shell", "am", "start", "-W", "-n", f"{APP}/.MainActivity")
    time.sleep(3)
    assert page.js("cur.track.id") == song and page.js(sounds) > first, "музыка прервалась, когда открыли окно"
    shot("5-from-widget")
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    was = page.js(sounds)
    time.sleep(5)
    assert page.js(sounds) > was, "музыка прервалась, когда закрыли окно"
    print("Готово")


if __name__ == "__main__":
    if os.path.exists("shots/emulator-died"):  # от прошлой попытки
        os.remove("shots/emulator-died")
    try:
        main(sys.argv[1])
    except BaseException:
        # эмулятор на серверах GitHub иногда падает сам: тогда сборка повторит проверку
        if not alive():
            print("ЭМУЛЯТОР УПАЛ", flush=True)
            open("shots/emulator-died", "w").close()
            os._exit(1)
        raise
    finally:
        # снимок и журнал только для разбора: если эмулятор упал уже здесь, на итог проверки это не влияет
        try:
            shot("last")
            log = adb("logcat", "-d", check=False)
            with open("shots/log.txt", "w", encoding="utf-8") as f:
                f.write(log)
            print("\n".join(line for line in log.splitlines() if "Offloop:" in line or " Offloop " in line)[-6000:])
        except subprocess.TimeoutExpired:
            print("Журнал не собрался: эмулятор не отвечает")
