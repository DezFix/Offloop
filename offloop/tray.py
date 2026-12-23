"""Значок Offloop в трее Windows: музыка играет дальше, когда окно спрятано."""

from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("offloop")
WEB = Path(__file__).parent / "web"
# команды страницы, которые можно вызвать из меню. Порядок задаёт страница, черта: "-"
COMMANDS = ("toggle", "next", "prev", "like", "wow")
OURS = ("show", "quit")
EXISTS = 183


def clean_menu(value: dict) -> dict | None:
    """То, что прислала страница: подпись, песня и пункты меню на языке приложения."""
    items = value.get("menu")
    if not isinstance(items, list) or not all(isinstance(x, list) and len(x) == 2 and x[0] in (*COMMANDS, *OURS, "-") for x in items):
        return None
    if [x[0] for x in items].count("quit") != 1:  # без «Выйти» спрятанное окно было бы не закрыть
        return None
    return {"song": str(value.get("song") or "")[:200], "hint": str(value.get("hint") or "")[:200], "menu": [[k, str(n)[:60]] for k, n in items]}


class Tray:
    """Живёт в потоке окна: все методы вызываются из него."""

    def __init__(self, form, show, quit_, command) -> None:
        self.form, self.icon, self.told = form, None, False
        self.does = {"show": show, "quit": quit_} | {k: (lambda k=k: command(k)) for k in COMMANDS}

    def update(self, data: dict) -> None:
        if not self.icon:
            self._create()
        self.data = data
        self.icon.Text = (data["song"] or "Offloop")[:63]  # больше Windows не принимает
        self._fill()

    def hint(self) -> None:
        """Один раз за запуск сказать, куда делось окно."""
        if self.icon and not self.told and self.data["hint"]:
            self.told = True
            self.icon.ShowBalloonTip(5000, "Offloop", self.data["hint"], getattr(self.forms.ToolTipIcon, "None"))

    def close(self) -> None:
        if self.icon:
            self.icon.Visible = False  # иначе значок остаётся, пока на него не наведут мышь
            self.icon.Dispose()
            self.icon = None

    def _create(self) -> None:
        import System.Drawing as draw
        import System.Windows.Forms as forms

        self.forms, self.draw = forms, draw
        size = forms.SystemInformation.SmallIconSize
        picture = draw.Bitmap(draw.Bitmap(str(WEB / "icon.png")), size)
        self.icon = forms.NotifyIcon()
        self.icon.Icon = draw.Icon.FromHandle(picture.GetHicon())
        self.icon.MouseClick += self._click
        self.menu = forms.ContextMenuStrip()
        self.menu.ShowImageMargin = False
        self.menu.BackColor, self.menu.ForeColor = self._color("#181c2b"), self._color("#f2f4fb")
        self.menu.Font = draw.Font("Segoe UI", 10.0)
        look = forms.ToolStripProfessionalRenderer()
        look.RoundedEdges = False
        # система рисует светлое меню, поверх фона кладём цвета приложения. Текст рисуется после фона
        look.RenderToolStripBackground += lambda _, e: self._paint(e.Graphics, "#181c2b", e.AffectedBounds)
        look.RenderToolStripBorder += lambda _, e: self._border(e)
        look.RenderMenuItemBackground += lambda _, e: self._paint(
            e.Graphics, "#2b3150" if e.Item.Selected and e.Item.Enabled else "#181c2b", draw.Rectangle(0, 0, e.Item.Width, e.Item.Height))
        look.RenderSeparator += lambda _, e: self._line(e)
        self.menu.Renderer = look
        self.icon.ContextMenuStrip = self.menu
        self.icon.Visible = True

    def _color(self, value: str):
        return self.draw.ColorTranslator.FromHtml(value)

    def _paint(self, on, color: str, area) -> None:
        brush = self.draw.SolidBrush(self._color(color))
        on.FillRectangle(brush, area)
        brush.Dispose()

    def _border(self, e) -> None:
        pen = self.draw.Pen(self._color("#2f3550"))
        e.Graphics.DrawRectangle(pen, 0, 0, e.ToolStrip.Width - 1, e.ToolStrip.Height - 1)
        pen.Dispose()

    def _line(self, e) -> None:
        self._paint(e.Graphics, "#181c2b", self.draw.Rectangle(0, 0, e.Item.Width, e.Item.Height))
        self._paint(e.Graphics, "#2f3550", self.draw.Rectangle(10, e.Item.Height // 2, e.Item.Width - 20, 1))

    def _fill(self) -> None:
        rows = [["show", self.data["song"]], ["-", ""]] if self.data["song"] else []
        rows += self.data["menu"]
        if self.menu.Items.Count == len(rows):  # меню может быть открыто: меняем подписи на месте
            for item, (_, name) in zip(self.menu.Items, rows):
                item.Text = self._name(name)
            return
        self.menu.Items.Clear()
        for key, name in rows:
            if key == "-":
                self.menu.Items.Add(self.forms.ToolStripSeparator())
                continue
            item = self.forms.ToolStripMenuItem(self._name(name))
            item.ForeColor = self._color("#f2f4fb")
            item.AutoSize = False  # свой размер: иначе Windows прижимает текст к верху строки
            item.Size = self.draw.Size(self.menu.Font.Height * 16, int(self.menu.Font.Height * 1.8))
            item.Click += lambda *_, key=key: self._do(key)
            self.menu.Items.Add(item)
        if self.data["song"]:
            self.menu.Items[0].Font = self.draw.Font("Segoe UI", 10.0, self.draw.FontStyle.Bold)
        self.menu.AutoSize = False  # иначе Windows оставляет справа лишнее поле
        high = sum(i.Height + i.Margin.Vertical for i in self.menu.Items)
        self.menu.Size = self.draw.Size(self.menu.Font.Height * 16 + 2, high + self.menu.Padding.Vertical + 2)

    @staticmethod
    def _name(text: str) -> str:
        short = text if len(text) <= 34 else text[:33].rstrip() + "…"
        return short.replace("&", "&&")  # одиночный & Windows считает подчёркиванием буквы

    def _do(self, key: str) -> None:
        try:
            self.does[key]()
        except Exception:
            log.exception("Меню в трее: %s", key)

    def _click(self, _, e) -> None:
        if str(e.Button) == "Left":
            self._do("show")


class Single:
    """Один Offloop на папку с данными: повторный запуск показывает окно, спрятанное в трей."""

    def __init__(self, folder: Path) -> None:
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
        self.kernel.CreateEventW.restype = wintypes.HANDLE
        self.kernel.SetEvent.argtypes = (wintypes.HANDLE,)
        self.kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        name = hashlib.sha256(str(folder.resolve()).lower().encode()).hexdigest()[:24]
        self.event = self.kernel.CreateEventW(None, False, False, "Local\\Offloop-" + name)
        self.first = ctypes.get_last_error() != EXISTS

    def call(self) -> None:
        """Попросить уже открытый Offloop показаться."""
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
        self.kernel.SetEvent(self.event)

    def listen(self, show) -> None:
        def run():
            while self.kernel.WaitForSingleObject(self.event, 0xFFFFFFFF) == 0:
                show()

        threading.Thread(target=run, daemon=True).start()


def script(command: str) -> str:
    return f"act({json.dumps(command)}, '')"
