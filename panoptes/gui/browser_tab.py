"""The Browser tab: Panoptes' own minimal browser, inside the app.

It shows a tab of the browser Panoptes drives (the Panoptes browser component, or the system browser chosen in
Settings) as a live picture, and passes your clicks, scrolling and typing through. No window of its own ever
appears. Links Panoptes finds open here; captchas a search engine asks for are solved here. The browser is started
only when something needs it and shuts down when nothing does.
"""
from __future__ import annotations

import asyncio
import base64

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget

IDLE_STOP_MS = 5 * 60 * 1000          # browser closed after 5 minutes with the tab out of sight
SAME_TAB_JS = r"""(() => {
  window.open = function (u) { if (u) location.href = u; return window; };
  document.addEventListener('click', e => {
    const a = e.target && e.target.closest ? e.target.closest('a[target]') : null;
    if (a && a.target !== '_self') a.target = '_self';
  }, true);
})()"""
SEARCH_URL = "https://duckduckgo.com/?q={q}"

KEYS = {Qt.Key_Return: ("Enter", 13, "\r"), Qt.Key_Enter: ("Enter", 13, "\r"), Qt.Key_Backspace: ("Backspace", 8, ""),
        Qt.Key_Tab: ("Tab", 9, ""), Qt.Key_Escape: ("Escape", 27, ""), Qt.Key_Delete: ("Delete", 46, ""),
        Qt.Key_Left: ("ArrowLeft", 37, ""), Qt.Key_Right: ("ArrowRight", 39, ""), Qt.Key_Up: ("ArrowUp", 38, ""),
        Qt.Key_Down: ("ArrowDown", 40, ""), Qt.Key_Home: ("Home", 36, ""), Qt.Key_End: ("End", 35, ""),
        Qt.Key_PageUp: ("PageUp", 33, ""), Qt.Key_PageDown: ("PageDown", 34, "")}


class Backend(QThread):
    """Its own asyncio loop and its own DevTools connection to the shared browser process."""
    frame = Signal(object)                 # QImage
    url_changed = Signal(str)
    title_changed = Signal(str)
    loading = Signal(bool)
    status = Signal(str)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.cdp = None
        self.own = self.session = self.own_target = None
        self.size = (1100, 760)
        self.started = False

    # ---- thread side
    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._start())
        except Exception as exc:            # no browser, failed launch...
            self.failed.emit(str(exc))
            return
        self.started = True
        self.loop.run_forever()
        try:
            self.loop.run_until_complete(self._shutdown())
        except Exception:
            pass
        self.loop.close()

    def call(self, fn, *args):
        """Run a coroutine function on the backend loop from the GUI thread (fire and forget)."""
        if self.loop and self.started:
            asyncio.run_coroutine_threadsafe(self._guard(fn, *args), self.loop)

    async def _guard(self, fn, *args):
        try:
            await fn(*args)
        except Exception as exc:
            self.status.emit(f"browser: {exc.__class__.__name__}")

    def stop(self):
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.wait(8000)

    async def _start(self):
        from pathlib import Path
        from panoptes import browser
        from panoptes.config import Config
        cfg = Config.load()
        exe = browser.executable_for(cfg)
        if not exe:
            raise RuntimeError("no browser: install the Panoptes browser in Settings > Components")
        window = (cfg.get("browser_window") or "hidden").lower()
        window = "hidden" if window not in ("hidden", "visible", "headless") else window
        exts = [x.strip() for x in (cfg.get("browser_extensions") or "").split(";") if x.strip() and Path(x.strip()).is_dir()]
        ws = await asyncio.to_thread(browser._process.start, exe, window, exts)
        browser._process.acquire()
        self.cdp = browser._CDP(await browser._WebSocket.connect(ws))
        await browser.settle_window(self.cdp, window)
        self.cdp.on("Page.screencastFrame", self._on_frame)
        self.cdp.on("Page.frameNavigated", self._on_nav)
        self.cdp.on("Target.detachedFromTarget", self._on_detached)
        self.cdp.on("Page.frameStartedLoading", lambda p, s: s == self.session and self.loading.emit(True))
        self.cdp.on("Page.loadEventFired", self._on_loaded)
        self.own_target = (await self.cdp.send("Target.createTarget", {"url": "about:blank",
                                                                   "background": window == "hidden"}))["targetId"]
        self.own = await self._attach(self.own_target)
        self.session = self.own
        await self._cast()
        self.status.emit("ready")

    async def _attach(self, target: str) -> str:
        session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
        await self.cdp.send("Page.enable", {}, session)
        # one tab, no pop-ups: links that would open a new window open here
        await self.cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": SAME_TAB_JS}, session)
        # the browser's own window stays minimized and never has focus: let the page act focused, so
        # clicks focus fields and typing reaches them
        await self.cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True}, session)
        await self._metrics(session)
        return session

    async def _metrics(self, session):
        w, h = self.size
        await self.cdp.send("Emulation.setDeviceMetricsOverride",
                            {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False}, session)

    async def _cast(self):
        w, h = self.size
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 75, "maxWidth": w, "maxHeight": h,
                                                     "everyNthFrame": 1}, self.session)
        # a screencast only sends frames when the page repaints: a still page needs one picture to begin with
        try:
            shot = await self.cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 75}, self.session,
                                       timeout=10)
            img = QImage.fromData(base64.b64decode(shot["data"]), "JPG")
            if not img.isNull():
                self.frame.emit(img)
        except RuntimeError:
            pass

    def _on_frame(self, params, session):
        if session != self.session:
            return
        asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]}, session))
        img = QImage.fromData(base64.b64decode(params["data"]), "JPG")
        if not img.isNull():
            self.frame.emit(img)

    def _on_nav(self, params, session):
        frame = params.get("frame") or {}
        if session == self.session and not frame.get("parentId"):
            self.url_changed.emit(frame.get("url", ""))

    def _on_loaded(self, _params, session):
        if session != self.session:
            return
        self.loading.emit(False)

        async def title():
            try:
                r = await self.cdp.send("Runtime.evaluate", {"expression": "document.title", "returnByValue": True},
                                        session, timeout=5)
                self.title_changed.emit((r.get("result") or {}).get("value") or "")
            except Exception:
                pass
        asyncio.ensure_future(title())

    def _on_detached(self, params, _session):
        if params.get("sessionId") == self.session and self.session != self.own:
            self.session = self.own                       # the captcha tab closed: back to our own tab
            asyncio.ensure_future(self._cast())
            self.status.emit("The check is done - back to your own page.")

    async def _shutdown(self):
        from panoptes import browser
        try:
            await self.cdp.send("Target.closeTarget", {"targetId": self.own_target}, timeout=5)
        except Exception:
            pass
        last = browser._process.release()
        if last:
            try:
                await self.cdp.send("Browser.close", timeout=5)
            except Exception:
                pass
        self.cdp.close()
        if last:
            await asyncio.to_thread(browser._process.stop)

    # ---- commands (run on the backend loop)
    async def navigate(self, url: str):
        await self.cdp.send("Page.navigate", {"url": url}, self.session)

    async def history(self, step: int):
        h = await self.cdp.send("Page.getNavigationHistory", {}, self.session)
        i = h["currentIndex"] + step
        if 0 <= i < len(h["entries"]):
            await self.cdp.send("Page.navigateToHistoryEntry", {"entryId": h["entries"][i]["id"]}, self.session)

    async def reload(self):
        await self.cdp.send("Page.reload", {}, self.session)

    async def mouse(self, kind: str, x: float, y: float, button: str = "none", clicks: int = 0, modifiers: int = 0):
        await self.cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": button,
                                                         "clickCount": clicks, "modifiers": modifiers}, self.session)

    async def wheel(self, x: float, y: float, dx: float, dy: float):
        await self.cdp.send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx,
                                                         "deltaY": dy}, self.session)

    async def key(self, name: str, code: int, text: str, modifiers: int):
        for kind in ("keyDown", "keyUp"):
            p = {"type": kind, "key": name, "code": name,
                 "windowsVirtualKeyCode": code, "modifiers": modifiers}
            if text and kind == "keyDown":
                p["text"] = text
            await self.cdp.send("Input.dispatchKeyEvent", p, self.session)

    async def text(self, text: str):
        await self.cdp.send("Input.insertText", {"text": text}, self.session)

    async def resize(self, w: int, h: int):
        self.size = (max(320, w), max(240, h))
        await self.cdp.send("Page.stopScreencast", {}, self.session)
        await self._metrics(self.session)
        await self._cast()

    async def show_target(self, target: str):
        """Show another tab of the same browser here - the page a search engine wants a captcha solved on."""
        await self.cdp.send("Page.stopScreencast", {}, self.session)
        self.session = await self._attach(target)
        await self._cast()
        r = await self.cdp.send("Runtime.evaluate", {"expression": "location.href", "returnByValue": True}, self.session)
        self.url_changed.emit((r.get("result") or {}).get("value") or "")


class Screen(QWidget):
    """The page picture; mouse, wheel and keys go through to the browser."""
    resized = Signal(int, int)

    def __init__(self, tab: "BrowserTab"):
        super().__init__()
        self.tab = tab
        self.image: QImage | None = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self._last_move = 0.0
        self.message = "The browser starts when you open a link or a search engine wants a captcha."

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d1117"))
        if self.image is not None:
            p.drawImage(QRectF(0, 0, self.image.width() * self._scale(), self.image.height() * self._scale()),
                        self.image)
        else:
            p.setPen(QColor("#8b949e"))
            f = QFont()
            f.setPointSize(11)
            p.setFont(f)
            p.drawText(self.rect().adjusted(30, 30, -30, -30), Qt.AlignCenter | Qt.TextWordWrap, self.message)
        p.end()

    def _scale(self) -> float:
        if self.image is None or self.image.width() == 0:
            return 1.0
        return min(self.width() / self.image.width(), self.height() / self.image.height())

    def _page(self, pos: QPointF) -> tuple[float, float]:
        """Widget position -> page position (CSS pixels of the emulated viewport)."""
        w, h = self.tab.backend.size if self.tab.backend else (self.width(), self.height())
        s = self._scale()
        if self.image is None:
            return pos.x(), pos.y()
        return (pos.x() / s) * (w / self.image.width()), (pos.y() / s) * (h / self.image.height())

    @staticmethod
    def _mods(e) -> int:
        m = e.modifiers()
        return (1 if m & Qt.AltModifier else 0) | (2 if m & Qt.ControlModifier else 0) | \
               (4 if m & Qt.MetaModifier else 0) | (8 if m & Qt.ShiftModifier else 0)

    def _button(self, e) -> str:
        return {Qt.LeftButton: "left", Qt.RightButton: "right", Qt.MiddleButton: "middle"}.get(e.button(), "none")

    def mousePressEvent(self, e):
        self.setFocus()
        x, y = self._page(e.position())
        self.tab.send("mouse", "mousePressed", x, y, self._button(e), 1, self._mods(e))

    def mouseDoubleClickEvent(self, e):
        x, y = self._page(e.position())
        self.tab.send("mouse", "mousePressed", x, y, self._button(e), 2, self._mods(e))

    def mouseReleaseEvent(self, e):
        x, y = self._page(e.position())
        self.tab.send("mouse", "mouseReleased", x, y, self._button(e), 1, self._mods(e))

    def mouseMoveEvent(self, e):
        import time
        if time.monotonic() - self._last_move < 0.03:       # ~30 moves a second is plenty
            return
        self._last_move = time.monotonic()
        x, y = self._page(e.position())
        self.tab.send("mouse", "mouseMoved", x, y, "none", 0, self._mods(e))

    def wheelEvent(self, e):
        x, y = self._page(e.position())
        d = e.angleDelta()
        self.tab.send("wheel", x, y, -d.x(), -d.y())

    def keyPressEvent(self, e):
        mods = self._mods(e)
        if (e.modifiers() & Qt.ControlModifier) and e.key() == Qt.Key_V:
            self.tab.send("text", QGuiApplication.clipboard().text())
            return
        if e.key() in KEYS:
            name, code, text = KEYS[e.key()]
            self.tab.send("key", name, code, text, mods)
            return
        if e.text() and e.text().isprintable() and not (e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.tab.send("text", e.text())

    def resizeEvent(self, e):
        self.resized.emit(self.width(), self.height())
        super().resizeEvent(e)


class BrowserTab(QWidget):
    """Toolbar + screen. `open(url)` shows a page; `show_target(id)` shows a captcha tab of the search's browser."""
    want_components = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.backend: Backend | None = None
        self.browsing = False            # you opened a page yourself (not only a search's captcha)
        self._pending: list[tuple] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 6, 6, 0)
        for text, tip, fn in (("◀", "Back", lambda: self.send("history", -1)),
                              ("▶", "Forward", lambda: self.send("history", 1)),
                              ("⟳", "Reload", lambda: self.send("reload"))):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bar.addWidget(b)
        self.address = QLineEdit()
        self.address.setPlaceholderText("Address - or open any link Panoptes found")
        self.address.returnPressed.connect(lambda: self.open(self.address.text()))
        bar.addWidget(self.address, 1)
        ext = QPushButton("Open in your browser")
        ext.setToolTip("Open this page in your default browser instead")
        ext.clicked.connect(lambda: self.address.text().startswith("http") and
                            QDesktopServices.openUrl(QUrl(self.address.text())))
        bar.addWidget(ext)
        self.install = QPushButton("Get the Panoptes browser…")
        self.install.clicked.connect(self.want_components.emit)
        self.install.hide()
        bar.addWidget(self.install)
        lay.addLayout(bar)
        self.state = QLabel("")
        self.state.setStyleSheet("color:#8b949e;font-size:11px;padding:0 8px")
        lay.addWidget(self.state)
        self.screen = Screen(self)
        self.screen.resized.connect(self._resized)
        lay.addWidget(self.screen, 1)
        self.idle = QTimer(self)
        self.idle.setSingleShot(True)
        self.idle.timeout.connect(self.shutdown)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(lambda: self.send("resize", self.screen.width(), self.screen.height()))

    # ---- lifecycle
    def ensure(self) -> bool:
        from panoptes import browser
        from panoptes.config import Config
        if self.backend is not None:
            return True
        if not browser.executable_for(Config.load()):
            self.screen.message = ("No browser to use yet. Install the Panoptes browser (Settings > Components, about "
                                   "200 MB on disk) or Chrome, Edge or Brave.")
            self.install.show()
            self.screen.update()
            return False
        self.install.hide()
        self.backend = Backend()
        self.backend.size = (max(320, self.screen.width()), max(240, self.screen.height()))
        self.backend.frame.connect(self._frame)
        self.backend.url_changed.connect(self._url)
        self.backend.title_changed.connect(self.title_changed.emit)
        self.backend.loading.connect(lambda on: self.state.setText("Loading…" if on else getattr(self, "_hint", "")))
        self.backend.status.connect(self._status)
        self.backend.failed.connect(self._failed)
        self.state.setText("Starting the browser…")
        self.backend.start()
        return True

    def _status(self, text: str):
        if text == "ready":
            self.state.setText(getattr(self, "_hint", ""))
            for args in self._pending:
                self.backend.call(*args)
            self._pending.clear()
        else:
            self.state.setText(text)

    def _failed(self, why: str):
        self.state.setText(f"The browser couldn't start: {why}")
        self.backend = None

    def send(self, cmd: str, *args):
        if not self.ensure():
            return
        fn = getattr(self.backend, cmd)
        if self.backend.started:
            self.backend.call(fn, *args)
        else:
            self._pending.append((fn, *args))

    def shutdown(self):
        self.browsing = False
        if self.backend is not None:
            self.backend.stop()
            self.backend = None
            self.screen.image = None
            self.screen.message = "The browser was closed to save resources. Open a link to start it again."
            self.screen.update()

    def visibility(self, shown: bool):
        """Stop the browser a while after the tab is out of sight; keep it while it's in use."""
        if shown:
            self.idle.stop()
        elif self.backend is not None:
            self.idle.start(IDLE_STOP_MS)

    # ---- actions
    title_changed = Signal(str)

    def open(self, url: str):
        from urllib.parse import quote_plus
        url = url.strip()
        if url and "://" not in url:
            # words, not an address: search for them
            looks_like_host = " " not in url and "." in url.split("/")[0]
            url = ("https://" + url) if looks_like_host else SEARCH_URL.format(q=quote_plus(url))
        self.address.setText(url)
        self.browsing = True
        self.send("navigate", url)

    def show_target(self, target: str):
        self.send("show_target", target)
        self._hint = "Solve the check below - the search continues by itself once it's done."
        self.state.setText(self._hint)

    def _frame(self, img: QImage):
        self.screen.image = img
        self.screen.update()

    def _url(self, url: str):
        if url and url != "about:blank":
            self.address.setText(url)

    def _resized(self, _w, _h):
        if self.backend is not None:
            self._resize_timer.start(250)
