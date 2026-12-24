"""Окно Windows: своя шапка вместо системной и масштаб под размер окна.

Рамка, тень, прилипание к краям и системные анимации остаются от Windows: убираем только полосу заголовка.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes

from .tray import Tray, script

log = logging.getLogger("offloop")
WM_NCCALCSIZE, WM_NCLBUTTONDOWN, HTTOP = 0x83, 0xA1, 12
GWLP_WNDPROC, FRAME_CHANGED = -4, 0x37  # не двигать, не менять размер и порядок, пересчитать рамку
ACTIONS = ("min", "max", "close", "top", "show")


def zoom_for(width: float, height: float) -> float:
    """Во сколько раз увеличить интерфейс. Размеры в точках при 96 dpi, обычное окно 1240×820 даёт 1."""
    room = min(width / 1400, height / 860)
    return round(min(2.4, max(1.0, 1 + (room - 1) * 0.65)) * 20) / 20


class Desktop:
    """Мост между страницей и окном."""

    def __init__(self) -> None:
        self.form, self.own, self.keep = None, False, None
        self.normal, self.was, self.until = None, "Normal", 0.0
        self.tray, self.leaving = None, False
        self.where = lambda: "close"  # что прячет окно в трей: "close" крестик, "min" кнопка «Свернуть», "off" ничего

    def state(self) -> dict:
        return {"own": self.own, "max": bool(self.form) and str(self.form.WindowState) == "Maximized",
                "tray": bool(self.tray and self.tray.icon)}

    def tell(self, data: dict) -> None:
        """Страница сообщает, что играет: обновить значок и меню в трее."""
        if self.tray:
            self._later(lambda: self.tray.update(data))

    def _later(self, work) -> None:
        from System import Action

        self.form.BeginInvoke(Action(work))

    def act(self, what: str) -> None:
        if not self.form:
            return
        self._later(lambda: self._act(what))

    def _act(self, what: str) -> None:
        from System.Windows.Forms import FormWindowState as State

        form = self.form
        if what == "min" and self.where() == "min" and self._hide():
            return
        if what == "min":
            form.WindowState = State.Minimized
        elif what == "show":
            self.show()
        elif what == "quit":
            self.leaving = True
            form.Close()
        elif what == "max":
            form.WindowState = State.Normal if form.WindowState == State.Maximized else State.Maximized
        elif what == "close":
            form.Close()
        elif what == "top":  # тянут за верхний край: дальше размер меняет сама Windows
            user = ctypes.windll.user32
            user.ReleaseCapture()
            user.PostMessageW(wintypes.HWND(form.Handle.ToInt64()), WM_NCLBUTTONDOWN, HTTOP, 0)

    # ---------- трей
    def _hide(self) -> bool:
        if not self.tray or not self.tray.icon:  # без значка спрятанное окно было бы не вернуть
            return False
        self.form.Hide()
        self.tray.hint()
        return True

    def show(self) -> None:
        from System.Windows.Forms import FormWindowState as State

        self.form.Show()
        if self.form.WindowState == State.Minimized:
            ctypes.windll.user32.ShowWindow(wintypes.HWND(self.form.Handle.ToInt64()), 9)  # вернуть прежний размер
        self.form.Activate()

    def _closing(self, _, args) -> None:
        # при выключении Windows и установке обновления причина другая: тогда закрываемся по-настоящему
        if not self.leaving and str(args.CloseReason) == "UserClosing" and self.where() == "close" and self._hide():
            args.Cancel = True

    def _command(self, name: str) -> None:
        self.form.webview.CoreWebView2.ExecuteScriptAsync(script(name))

    def _with_tray(self) -> None:
        self.tray = Tray(self.form, self.show, lambda: self._act("quit"), self._command)
        self.form.FormClosing += self._closing
        self.form.FormClosed += lambda *_: self.tray.close()

    # ---------- подготовка окна
    @staticmethod
    def allow_drag() -> None:
        """Разрешить странице свойство app-region: за шапку можно будет тащить окно. Вызывать до создания окна."""
        from webview.platforms import edgechromium

        ready = edgechromium.EdgeChrome.on_webview_ready

        def patched(self, sender, args):
            if args.IsSuccess:
                sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
            ready(self, sender, args)

        edgechromium.EdgeChrome.on_webview_ready = patched

    def attach(self, form) -> None:
        self.form = form
        form.Resize += lambda *_: self._resized()
        self.normal = form.Size
        self.fit()
        self._take_header(form.Handle.ToInt64())
        self.own = True
        self._with_tray()

    def _resized(self) -> None:
        """WinForms при возврате размера прибавляет высоту заголовка, которого у нас нет. Возвращаем как было."""
        from System import Action

        now, size = str(self.form.WindowState), self.form.Size
        if now == "Normal":
            back = self.normal
            if self.was != "Normal":
                self.until = time.monotonic() + 0.5  # прибавка приходит вторым шагом, сразу после возврата
            if time.monotonic() < self.until and size.Width == back.Width and 0 < size.Height - back.Height < 100:
                self.form.BeginInvoke(Action(lambda: setattr(self.form, "Size", back)))
            else:
                self.normal = size
        self.was = now
        self.fit()

    def fit(self) -> None:
        size, dpi = self.form.ClientSize, ctypes.windll.user32.GetDpiForWindow(wintypes.HWND(self.form.Handle.ToInt64())) or 96
        if size.Width and size.Height:
            zoom = zoom_for(size.Width * 96 / dpi, size.Height * 96 / dpi)
            if abs(self.form.webview.ZoomFactor - zoom) > 0.01:
                self.form.webview.ZoomFactor = zoom

    def _take_header(self, handle: int) -> None:
        user = ctypes.WinDLL("user32")
        proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
        user.SetWindowLongPtrW.argtypes, user.SetWindowLongPtrW.restype = (wintypes.HWND, ctypes.c_int, proc), ctypes.c_void_p
        user.CallWindowProcW.argtypes = (ctypes.c_void_p, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
        user.CallWindowProcW.restype = ctypes.c_ssize_t
        user.IsZoomed.argtypes = user.GetDpiForWindow.argtypes = (wintypes.HWND,)
        user.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT)
        old = None

        def handler(hwnd, message, wide, long):
            if message != WM_NCCALCSIZE or not wide or not old:
                return user.CallWindowProcW(old, hwnd, message, wide, long)
            rect = ctypes.cast(long, ctypes.POINTER(wintypes.RECT)).contents
            top = rect.top
            result = user.CallWindowProcW(old, hwnd, message, wide, long)
            rect.top = top
            if user.IsZoomed(hwnd):  # развёрнутое окно Windows выдвигает за край экрана на толщину рамки
                dpi = user.GetDpiForWindow(hwnd)
                rect.top += user.GetSystemMetricsForDpi(33, dpi) + user.GetSystemMetricsForDpi(92, dpi)
            return result

        self.keep = proc(handler)  # Python не должен удалить функцию, пока живо окно
        old = user.SetWindowLongPtrW(handle, GWLP_WNDPROC, self.keep)
        user.SetWindowPos(handle, None, 0, 0, 0, 0, FRAME_CHANGED)


def run(webview, url: str, desktop: Desktop, single=None) -> None:
    """Открыть окно и ждать, пока его закроют."""
    ours = sys.platform == "win32"
    if ours:
        try:
            desktop.allow_drag()
        except Exception:
            log.exception("Своей шапки не будет")
            ours = False
    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window("Offloop", url + "?window" * ours, width=1240, height=820, min_size=(380, 560), background_color="#0d101a")

    def prepare():
        try:
            desktop.attach(window.native)
        except Exception:  # без своей шапки останется системная
            log.exception("Своя шапка не получилась")

    if ours:
        window.events.before_show += prepare
        if single:
            single.listen(lambda: desktop.act("show"))
    webview.start()
