"""Panoptes desktop app (PySide6). Same engine as the CLI, rendered live."""
from __future__ import annotations

import asyncio
import html
import json
import sys
import time
from urllib.parse import parse_qs, quote, urlparse

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter,
                           QPalette, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QFrame, QScrollArea, QGraphicsEllipseItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
                               QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from panoptes import __version__
from panoptes.config import KNOWN_KEYS, Config
from panoptes.detect import parse_target
from panoptes.engine import LOG_FILE, Engine, Events, investigation_options, make_client
from panoptes.models import KINDS, Entity, Finding, Report
from panoptes.breachintel import display
from panoptes.report import SEV_ORDER, breach_html, category_rank, export, graph_data
from panoptes.sources import SOURCES, SearchOptions
from panoptes.sources import accounts as accounts_mod
from panoptes.sources import sitedb
from panoptes import storage
from panoptes.gui.overview import STATUS_COLORS, Overview

ACCENT = "#d4a017"
FONTS = "-apple-system, 'Segoe UI', 'Helvetica Neue', Ubuntu, 'Noto Sans', Arial, sans-serif"
CATEGORY_COLORS = {"account": "#3fb950", "profile": "#58a6ff", "email": "#d2a8ff", "breach": "#f85149",
                   "exposure": "#f85149", "registration": "#79c0ff", "dns": "#79c0ff", "geolocation": "#e3b341",
                   "network": "#e3b341", "subdomain": "#8b949e", "lead": "#8b949e", "web": "#58a6ff",
                   "phone": "#58a6ff", "key": "#d2a8ff", "archive": "#8b949e", "summary": ACCENT, "insight": "#f85149",
                   "threat": "#f85149", "lookalike": "#f0883e", "person": "#ffa657", "location": "#e3b341",
                   "wallet": "#f778ba", "file": "#a5d6ff", "metadata": "#8b949e", "software": "#8b949e",
                   "url": "#8b949e", "tls": "#79c0ff", "related-domain": "#79c0ff", "image": "#a5d6ff",
                   "alt-account": "#56d364", "face": "#ffa657", "face-match": "#ff7b72", "image-link": "#ffa657",
                   "image-match": "#a5d6ff", "darkweb": "#bc8cff", "onion": "#bc8cff", "associate": "#79c0ff",
                   "activity": "#8b949e", "relationship": "#d2a8ff", "company": "#79c0ff", "geo": "#e3b341",
                   "sun": "#e3b341", "weather": "#e3b341", "history": "#d2a8ff", "alias": "#ffa657",
                   "record": "#d2a8ff", "news": "#8b949e", "code": "#79c0ff", "vehicle": "#7ee787"}
EXPANDED_SECTIONS = {"identity", "insights", "contact", "places", "social", "gaming", "dev", "accounts", "family", "associates", "travel", "work", "education", "legal",
                     "exposure", "finance", "vehicles", "activity"}
SEV_COLORS = {"high": "#f85149", "medium": "#d29922", "low": "#58a6ff", "info": "#8b949e"}
NODE_COLORS = {"username": "#3fb950", "email": "#d2a8ff", "domain": "#79c0ff", "ip": "#e3b341", "phone": "#58a6ff",
               "name": "#ffa657", "crypto": "#f778ba", "file": "#a5d6ff", "account": "#2ea043", "breach": "#f85149",
               "location": "#e3b341", "related-domain": "#79c0ff", "lookalike": "#f0883e", "person": "#ffa657",
               "wallet": "#f778ba", "hash": "#a5d6ff", "cve": "#f85149", "asn": "#e3b341", "vin": "#7ee787", "plate": "#7ee787",
               "aircraft": "#7ee787", "flight": "#7ee787", "ship": "#7ee787",
               "link": "#79c0ff", "tracker": "#e3b341", "iban": "#f778ba", "id-number": "#ffa657"}

STYLE = f"""
QWidget {{ background: #0d1117; color: #e6edf3; font-size: 13px; }}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextBrowser, QTreeWidget, QTableWidget {{
    background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 5px; selection-background-color: #1f6feb; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit#target {{ font-size: 16px; padding: 9px 12px; }}
QPushButton, QToolButton {{ background: #21262d; border: 1px solid #30363d; border-radius: 6px; padding: 7px 14px; }}
QPushButton:hover, QToolButton:hover {{ border-color: #8b949e; }}
QPushButton#primary {{ background: {ACCENT}; color: #0d1117; font-weight: 600; border: none; padding: 9px 22px; }}
QPushButton#primary:disabled {{ background: #5c4a14; color: #8b949e; }}
QPushButton#danger {{ background: #da3633; color: white; border: none; padding: 9px 18px; }}
QHeaderView::section {{ background: #161b22; color: #8b949e; border: none; border-bottom: 1px solid #30363d; padding: 6px; }}
QTreeWidget::item {{ padding: 3px 0; }}
QTreeWidget::item:selected, QTableWidget::item:selected {{ background: #1f6feb55; }}
QTabWidget::pane {{ border: 1px solid #30363d; border-radius: 6px; top: -1px; }}
QTabBar::tab {{ background: transparent; color: #8b949e; padding: 7px 14px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: #e6edf3; border-bottom: 2px solid {ACCENT}; }}
QProgressBar {{ background: #21262d; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QMenu {{ background: #161b22; border: 1px solid #30363d; }} QMenu::item:selected {{ background: #1f6feb55; }}
QMenuBar {{ background: #0d1117; }} QMenuBar::item:selected {{ background: #21262d; }}
QStatusBar {{ color: #8b949e; }}
QSplitter::handle {{ background: #30363d; }}
QCheckBox::indicator {{ width: 15px; height: 15px; }}
QLabel#muted {{ color: #8b949e; }}
"""


def eye_icon(size: int = 128) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = size / 2
    p.setPen(QPen(QColor(ACCENT), size * 0.07))
    p.setBrush(QColor("#0d1117"))
    p.drawEllipse(QRectF(size * 0.06, size * 0.06, size * 0.88, size * 0.88))
    grad = QRadialGradient(QPointF(c, c), size * 0.26)
    grad.setColorAt(0, QColor("#ffe08a"))
    grad.setColorAt(1, QColor(ACCENT))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(grad))
    p.drawEllipse(QPointF(c, c), size * 0.25, size * 0.25)
    p.setBrush(QColor("#0d1117"))
    p.drawEllipse(QPointF(c, c), size * 0.11, size * 0.11)
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(QPointF(c - size * 0.07, c - size * 0.07), size * 0.035, size * 0.035)
    p.end()
    return QIcon(pm)


# ----------------------------------------------------------------------------- background workers

class Bridge(QObject, Events):
    """Engine callbacks (worker thread) -> Qt signals (GUI thread)."""
    entity = Signal(object, int, object)
    finding = Signal(object, bool)
    progress = Signal(str, object, int, int)
    source_start = Signal(str, object)
    source_done = Signal(str, object, int, object)
    log = Signal(str, str)
    snapshot = Signal(object)
    captcha = Signal(str, object)
    wants_snapshots = True

    def ask_captcha(self, engine, timeout, ws_url=None, target=None):
        """Worker thread: ask in the app's status bar, wait for the click (or the timeout = skip)."""
        import threading
        box = {"event": threading.Event(), "answer": False, "target": target}
        self.captcha.emit(engine, box)
        box["event"].wait(timeout)
        return bool(box["answer"])

    def on_snapshot(self, snap): self.snapshot.emit(snap)
    def on_entity(self, entity, depth, via): self.entity.emit(entity, depth, via)
    def on_finding(self, finding, is_new): self.finding.emit(finding, is_new)
    def on_progress(self, source, entity, done, total): self.progress.emit(source, entity, done, total)
    def on_source_start(self, source, entity): self.source_start.emit(source, entity)
    def on_source_done(self, source, entity, count, error): self.source_done.emit(source, entity, count, error)
    def on_log(self, level, message): self.log.emit(level, message)


class TargetField(QLineEdit):
    """The search field. Enter closes the target being typed with '; ' so the next one can be typed straight away;
    the Search button or Ctrl+Enter starts the search."""
    submitted = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if e.modifiers() & Qt.ControlModifier:
                self.submitted.emit()
            else:
                self.next_target()
            e.accept()
            return
        super().keyPressEvent(e)

    def next_target(self):
        from panoptes.morsel import is_headers
        text = self.text().rstrip()
        if text and not is_headers(text):               # pasted email headers are one target, whatever they contain
            self.setText(text.rstrip("; ") + "; ")
        self.setCursorPosition(len(self.text()))


class WrappingBar(QWidget):
    """Two groups of controls side by side, or the second below the first when the window is too narrow for both."""

    def __init__(self, left: QWidget, right: QWidget):
        super().__init__()
        self.left, self.right, self.wrapped = left, right, False
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setColumnStretch(1, 1)
        self.grid.addWidget(left, 0, 0)
        self.grid.addWidget(right, 0, 2)

    def _both(self) -> int:
        return self.left.minimumSizeHint().width() + self.right.minimumSizeHint().width() + 2 * self.grid.horizontalSpacing()

    def minimumSizeHint(self):
        size = self.grid.minimumSize()
        size.setWidth(max(self.left.minimumSizeHint().width(), self.right.minimumSizeHint().width()))
        return size

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wrap = self.width() < self._both()
        if wrap != self.wrapped:
            self.wrapped = wrap
            self.grid.removeWidget(self.right)
            self.grid.addWidget(self.right, *((1, 0, Qt.AlignLeft) if wrap else (0, 2)))
            self.updateGeometry()


class SearchWorker(QThread):
    done = Signal(object)

    def __init__(self, targets: list[Entity], options: SearchOptions, bridge: Bridge, report: Report | None = None,
                 via: str | None = None, resume: bool = False, case_id: int | None = None):
        super().__init__()
        self.resume, self.stopped = resume, False
        self.targets, self.bridge, self.base_report, self.via = targets, bridge, report, via
        self.engine = Engine(Config.load(), options, bridge)
        self.engine.autosave, self.engine.case_id = True, case_id
        self.loop: asyncio.AbstractEventLoop | None = None
        self.task: asyncio.Task | None = None

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.task = self.loop.create_task(self.engine.run(self.targets, report=self.base_report, via=self.via,
                                                            resume=self.resume))
        try:
            self.loop.run_until_complete(self.task)
        except asyncio.CancelledError:
            self.bridge.log.emit("warning", "Search stopped - building the summary from what was found")
            try:
                self.loop.run_until_complete(self.engine.wrap_up())
            except Exception as exc:
                self.bridge.log.emit("error", f"Summary after stop failed: {exc}")
        except Exception as exc:
            self.bridge.log.emit("error", f"Search failed: {exc}")
        finally:
            pending = asyncio.all_tasks(self.loop)
            for t in pending:
                t.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self.loop.close()
        if self.engine.report and not self.engine.report.finished:
            self.engine.report.finished = time.time()
        self.done.emit(self.engine.report)

    def stop(self):
        self.stopped = True
        if self.loop and self.task and not self.task.done():
            self.loop.call_soon_threadsafe(self.task.cancel)


class UpdateWorker(QThread):
    message = Signal(str)
    done = Signal(object)

    def run(self):
        async def go():
            async with make_client(Config.load(), SearchOptions()) as client:
                return await sitedb.update_databases(client, force=True, log=self.message.emit)
        try:
            counts = asyncio.run(go())
            accounts_mod._catalog_cache.clear()
            self.message.emit("Merging catalog…")
            self.done.emit((counts, sitedb.catalog_stats()))
        except Exception as exc:
            self.done.emit(exc)


# ----------------------------------------------------------------------------- dialogs

CAPABILITIES = [
    ("cooperative", "Cooperative mode", "Sources share high-confidence facts to cross-verify each other's findings"),
    ("faces", "Face recognition", "Detect and match faces locally across target photos and profile pictures"),
    ("reverse_image", "Reverse image search", "Search the web for where target photos and avatars appear. "
                                              "Local photos are uploaded to Yandex for this - untick to keep them local."),
    ("alt_accounts", "Alt-account finder", "Look for alternate accounts on the same platforms (evidence required)"),
    ("discover_sites", "Learn new sites", "Check sites linked from found profiles and remember them for future searches"),
    ("darkweb", "Dark-web index", "Look for mentions on indexed .onion pages (Ahmia)"),
    ("websearch", "Search engines, news & records", "Bing dorks, Google News/GDELT, Wikipedia, ORCID, Interpol, FBI, FEC"),
    ("ocr", "Read text in images", "OCR for coordinates, addresses, signs, handles in photos and screenshots"),
    ("ai_vision", "AI image analysis", "Claude describes images and estimates where they were taken (needs anthropic_api_key)"),
    ("geoai", "Visual geolocation", "AI estimates where a photo was taken from its content (online Picarta; GeoCLIP if installed)"),
]


def scrollable(widget: QWidget) -> QScrollArea:
    """Wrap a tall page so it scrolls instead of growing past the screen."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


def fit_to_screen(dialog: QDialog, width: int, height: int) -> None:
    """Open at a comfortable size that never exceeds the available screen."""
    parent = dialog.parentWidget()
    screen = (parent.screen() if parent else None) or QGuiApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        width, height = min(width, int(avail.width() * 0.92)), min(height, int(avail.height() * 0.88))
    dialog.resize(width, height)


BADGE = "<span style='color:#d29922;font-weight:600'>&#9888; use a burner account</span>"


def _browser_status() -> str:
    from panoptes import browser
    exe = browser.find_executable(Config.load().get("browser_path"))
    if exe:
        return f"<br><span style='color:#3fb950'>● Browser found:</span> <code>{html.escape(exe)}</code>"
    return ("<br><span style='color:#d29922'>○ No Chrome, Edge, Brave, Chromium or Vivaldi found - install one, or "
            "set browser_path.</span>")


class ComponentWorker(QThread):
    progress = Signal(object, str)
    done = Signal(str)                      # "" on success, else the error

    def __init__(self, key: str):
        super().__init__()
        import threading
        self.key = key
        self.cancel = threading.Event()

    def run(self):
        from panoptes import components
        try:
            components.get(self.key).install(lambda f, m: self.progress.emit(f, m), self.cancel)
            self.done.emit("")
        except components.Cancelled:
            self.done.emit("cancelled")
        except Exception as exc:
            self.done.emit(f"{exc.__class__.__name__}: {exc}"[:400])


class ComponentsPage(QWidget):
    """Download, compress and remove the large optional parts of Panoptes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QProgressBar
        from panoptes import components
        self.rows: dict[str, dict] = {}
        self.worker: ComponentWorker | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 18, 10)
        note = QLabel("Large add-ons are downloaded only if you want them. Their files are kept compressed by the "
                      "operating system and read straight from the compressed copy when Panoptes needs them - "
                      "nothing is unpacked, and nothing runs until it's used. Remove them at any time.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)
        for key, comp in components.COMPONENTS.items():
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 12, 0, 6)
            head = QHBoxLayout()
            head.addWidget(QLabel(f"<b>{html.escape(comp.title)}</b>"))
            head.addStretch(1)
            install, remove = QPushButton("Install"), QPushButton("Remove")
            head.addWidget(install)
            head.addWidget(remove)
            bl.addLayout(head)
            state = QLabel()
            state.setWordWrap(True)
            bl.addWidget(state)
            desc = QLabel(f"<span style='color:#8b949e'>{html.escape(comp.description)} "
                          f"({html.escape(comp.size_hint)})</span>")
            desc.setWordWrap(True)
            bl.addWidget(desc)
            bar = QProgressBar()
            bar.hide()
            msg = QLabel()
            msg.setObjectName("muted")
            msg.setWordWrap(True)
            bl.addWidget(bar)
            bl.addWidget(msg)
            lay.addWidget(box)
            install.clicked.connect(lambda _c=False, k=key: self.install(k))
            remove.clicked.connect(lambda _c=False, k=key: self.remove(k))
            self.rows[key] = {"state": state, "install": install, "remove": remove, "bar": bar, "msg": msg}
            self.refresh(key)
        lay.addStretch(1)

    def refresh(self, key: str):
        from panoptes import components
        r, st = self.rows[key], components.get(key).status()
        if st.installed:
            saved = f", compressed from {components.human(st.size)}" if st.compressed else ""
            r["state"].setText(f"<span style='color:#3fb950'>● installed {html.escape(st.version)} · "
                               f"{components.human(st.on_disk)} on disk{saved}</span>")
            r["install"].setText("Update")
        else:
            r["state"].setText("<span style='color:#6e7681'>○ not installed</span>")
            r["install"].setText("Install")
        r["remove"].setEnabled(st.installed)

    def install(self, key: str):
        r = self.rows[key]
        if self.worker is not None:                     # the button doubles as "Cancel" while running
            if self.worker.key == key:
                self.worker.cancel.set()
            return
        self.worker = ComponentWorker(key)
        r["bar"].show()
        r["bar"].setRange(0, 0)
        r["install"].setText("Cancel")
        r["remove"].setEnabled(False)

        def progress(frac, text):
            if frac is None:
                r["bar"].setRange(0, 0)
            else:
                r["bar"].setRange(0, 1000)
                r["bar"].setValue(int(frac * 1000))
            r["msg"].setText(text)

        def done(err):
            r["bar"].hide()
            r["msg"].setText("Done." if not err else ("Cancelled." if err == "cancelled" else f"Failed: {err}"))
            self.worker = None
            self.refresh(key)

        self.worker.progress.connect(progress)
        self.worker.done.connect(done)
        self.worker.start()

    def remove(self, key: str):
        from panoptes import components
        comp = components.get(key)
        if QMessageBox.question(self, "Panoptes", f"Remove {comp.title} from this computer?") != QMessageBox.Yes:
            return
        if key == "tor":
            from panoptes import tor
            tor.stop()                              # it can't be deleted while it runs
        if key == "browser":
            win = self.window().parent()
            if hasattr(win, "browser_tab"):
                win.browser_tab.shutdown()          # it can't be deleted while it runs
        comp.remove()
        self.rows[key]["msg"].setText("Removed." if not comp.installed() else "Couldn't remove everything - "
                                      "close anything still using it and try again.")
        self.refresh(key)


class SettingsDialog(QDialog):
    """API keys, account logins/sessions and network settings - grouped, each with how to get it.

    Every tab scrolls, a filter box finds a key by name or purpose, and each field shows whether it's set."""

    def __init__(self, parent=None):
        from panoptes.config import BURNER_KEYS, CHOICES, KEY_GROUPS, SECRET_KEYS

        super().__init__(parent)
        self.setWindowTitle("Settings - keys, logins & network")
        self.setMinimumSize(560, 360)
        fit_to_screen(self, 860, 820)
        self.cfg = Config.load()
        self.fields: dict[str, QLineEdit] = {}
        self.rows: dict[str, tuple[QWidget, str, int]] = {}
        self.marks: dict[str, QLabel] = {}
        self.site_sessions: QPlainTextEdit | None = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a setting… (e.g. github, breach, proxy)")
        self.find.setClearButtonEnabled(True)
        top.addWidget(self.find, 1)
        self.count = QLabel()
        self.count.setObjectName("muted")
        top.addWidget(self.count)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        notes = {
            "API keys": "All optional. Sources that need a missing key are skipped automatically.",
            "Logins & sessions": "Session cookies let Panoptes see what a logged-in user sees (like Toutatis / Instaloader). "
                                 "Fields marked " + BADGE + " should get a separate throwaway account, never your own: "
                                 "automated lookups can get an account rate-limited or banned, and the site sees which "
                                 "account looked. Stored only on this computer in ~/.panoptes/.",
            "Local search": "Panoptes can search the web through a Chrome, Edge or Brave browser on this computer - "
                            "no API key and no monthly limit, in exchange for some CPU and memory while a search "
                            "runs. It uses its own browser profile, never your personal one. " + _browser_status(),
            "Memory": "What Panoptes keeps on this computer. Nothing of it is ever sent anywhere.",
            "Network": "Tor lets Panoptes scan .onion services. Leave empty if you don't use it.",
        }
        for tab_index, (group, keys) in enumerate(KEY_GROUPS.items()):
            page = QWidget()
            page_lay = QVBoxLayout(page)
            page_lay.setContentsMargins(12, 10, 18, 10)
            note = QLabel(notes.get(group, ""))
            note.setWordWrap(True)
            note.setObjectName("muted")
            page_lay.addWidget(note)
            for key, (desc, how) in keys.items():
                row = QWidget()
                rl = QVBoxLayout(row)
                rl.setContentsMargins(0, 6, 0, 6)
                rl.setSpacing(2)
                head = QHBoxLayout()
                head.addWidget(QLabel(f"<b>{html.escape(key)}</b>"))
                mark = QLabel()
                self.marks[key] = mark
                head.addWidget(mark)
                if key in BURNER_KEYS:
                    head.addWidget(QLabel(BADGE))
                head.addStretch(1)
                rl.addLayout(head)
                if key in CHOICES:
                    edit = QComboBox()
                    edit.addItems(list(CHOICES[key]))
                    current = self.cfg.items().get(key, CHOICES[key][0])
                    edit.setCurrentIndex(max(0, edit.findText(current)))
                    edit.setToolTip(f"{desc}\n{how}")
                    edit.currentTextChanged.connect(lambda _t, k=key: self._mark(k))
                else:
                    edit = QLineEdit(self.cfg.items().get(key, ""))
                    edit.setPlaceholderText(desc)
                    edit.setToolTip(f"{desc}\nHow to get it: {how}")
                    if key in SECRET_KEYS:
                        edit.setEchoMode(QLineEdit.PasswordEchoOnEdit)
                    edit.textChanged.connect(lambda _t, k=key: self._mark(k))
                self.fields[key] = edit
                rl.addWidget(edit)
                hint = QLabel(f"<span style='color:#8b949e;font-size:11px'>{html.escape(desc)} · {html.escape(how)}</span>")
                hint.setWordWrap(True)
                hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
                rl.addWidget(hint)
                page_lay.addWidget(row)
                self.rows[key] = (row, f"{key} {desc} {how} {group}".lower(), tab_index)
            if group == "Logins & sessions":
                from panoptes import sessions
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 10, 0, 0)
                lbl = QLabel("<b>Any other site</b> that blocks anonymous checks (Pinterest, TikTok, Snapchat, Discord, "
                             "Quora…) " + BADGE + "<br>Log in with the burner account in your browser, open DevTools "
                             "(F12) → Network, click any request to the site and copy its <i>Cookie</i> request header. "
                             "One site per line: <code>pinterest.com = _pinterest_sess=…</code>. Each cookie is only "
                             "ever sent to its own site. Facebook, LinkedIn, Instagram and X have their own fields above.")
                lbl.setWordWrap(True)
                bl.addWidget(lbl)
                self.site_sessions = QPlainTextEdit(sessions.to_text(sessions.load()))
                self.site_sessions.setPlaceholderText("pinterest.com = _pinterest_sess=…" + chr(10) + "tiktok.com = sessionid=…")
                self.site_sessions.setMinimumHeight(110)
                bl.addWidget(self.site_sessions)
                page_lay.addWidget(box)
                self.rows["__sessions__"] = (box, "cookie session login burner pinterest tiktok snapchat discord other site",
                                             tab_index)
            page_lay.addStretch(1)
            self.tabs.addTab(scrollable(page), group.replace("&", "&&"))
        self.tabs.addTab(scrollable(ComponentsPage(self)), "Components")
        lay.addWidget(self.tabs, 1)
        env = QLabel("Environment variables named PANOPTES_<KEY> override these values.")
        env.setObjectName("muted")
        lay.addWidget(env)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.labels = [self.tabs.tabText(i) for i in range(self.tabs.count())]
        for key in self.fields:
            self._mark(key)
        self.find.textChanged.connect(self._filter)

    @staticmethod
    def _value(edit) -> str:
        return (edit.currentText() if isinstance(edit, QComboBox) else edit.text()).strip()

    def _mark(self, key: str):
        import os
        from panoptes.config import CHOICES
        edit, mark = self.fields[key], self.marks[key]
        if os.environ.get(f"PANOPTES_{key.upper()}"):
            mark.setText("<span style='color:#58a6ff'>● from environment</span>")
        elif isinstance(edit, QComboBox):
            default = self._value(edit) == CHOICES[key][0]
            mark.setText("<span style='color:#6e7681'>○ default</span>" if default
                         else "<span style='color:#3fb950'>● set</span>")
        elif edit.text().strip():
            mark.setText("<span style='color:#3fb950'>● set</span>")
        else:
            mark.setText("<span style='color:#6e7681'>○ not set</span>")
        n = sum(1 for e in self.fields.values() if isinstance(e, QLineEdit) and e.text().strip())
        self.count.setText(f"{n} of {sum(isinstance(e, QLineEdit) for e in self.fields.values())} set")

    def _filter(self, text: str):
        words = text.strip().lower().split()
        visible = [0] * self.tabs.count()
        for row, hay, tab in self.rows.values():
            show = all(w in hay for w in words)
            row.setVisible(show)
            visible[tab] += show
        for i, label in enumerate(self.labels):
            self.tabs.setTabText(i, f"{label}  ({visible[i]})" if words else label)
        if words and not visible[self.tabs.currentIndex()]:
            first = next((i for i, v in enumerate(visible) if v), None)
            if first is not None:
                self.tabs.setCurrentIndex(first)

    def save(self):
        from panoptes.config import CHOICES
        for key, edit in self.fields.items():
            value = self._value(edit)
            if key in CHOICES and value == CHOICES[key][0]:
                value = ""                  # the default isn't written to the config file
            self.cfg.set(key, value or None)
        self.cfg.save()
        from panoptes import sessions
        if self.site_sessions is not None:
            sessions.save(sessions.from_text(self.site_sessions.toPlainText()))
        self.accept()


class InvestigationDialog(QDialog):
    """The full-investigation form: everything known about a subject, every capability switched on."""

    FIELDS = [("name", "Full name", "Jane Doe  (in quotation marks: only that name, not Jane Ann Doe)"), ("username", "Usernames", "jdoe, jane_d"),
              ("email", "Emails", "jane@example.com"), ("phone", "Phone numbers", "+1 555 010 0000"),
              ("domain", "Websites / domains", "example.com"), ("ip", "IP addresses", "203.0.113.7"),
              ("company", "Companies / organisations", "Acme Ltd; Example Inc  (separate with ;)"),
              ("location", "Places / coordinates", "Portland, OR; 40.6892, -74.0445  (separate with ;)"),
              ("crypto", "Crypto wallets", "bc1… / 0x…"), ("onion", ".onion sites", "needs Tor proxy in Settings"),
              ("file", "Images / documents", "paths or URLs"), ("plate", "Number plates", "AB12345, DK:AB12345, US-NY:ABC1234"),
              ("vin", "Vehicles (VIN)", "17-character VIN"), ("aircraft", "Aircraft", "TF-FIR, N628TS"), ("ship", "Boats and ships", "Venus, 2881"),
              ("flight", "Flights", "FI615, US Airways Flight 1549"),
              ("parcel", "Land numbers (Iceland)", "100861"),
              ("licence", "Tourism or aviation licences (Iceland)", "IS-001, IS.ATO-001"),
              ("link", "Links to posts or pages", "https://x.com/jdoe/status/…, a short link, a Discord invite"),
              ("tracker", "Tracking IDs", "ca-pub-…, G-…, UA-…, GTM-…"), ("iban", "Bank accounts (IBAN)", "IS14 0159 2600 …"),
              ("id-number", "National ID numbers", "kennitala, personnummer, CPF, CURP, codice fiscale, NIK, PAN…"),
              ("hash", "File hashes", "MD5 / SHA-1 / SHA-256"), ("asn", "Networks (AS numbers)", "AS13335"),
              ("cve", "Vulnerabilities", "CVE-2021-44228"),
              ("leave_out", "Leave out", "jdoe_other; Jane Ann Doe  (results that name these are left out; separate with ;)")]
    SEMICOLON = {"company", "location", "leave_out"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Full investigation")
        self.setMinimumWidth(700)
        lay = QVBoxLayout(self)
        intro = QLabel(f"<span style='color:{ACCENT};font-size:17px;font-weight:600'>◉ Full investigation</span><br>"
                       "<span style='color:#8b949e'>Fill in whatever you know - every field is optional. Separate multiple "
                       "values with commas (semicolons for companies and places). Panoptes runs every capability on "
                       "every item, follows what it discovers, cross-verifies it, then correlates everything into one case."
                       "</span>")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        fit_to_screen(self, 760, 900)
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 10, 0)
        form = QFormLayout()
        self.case = QLineEdit("Investigation")
        form.addRow("Case name", self.case)
        self.inputs: dict[str, QLineEdit] = {}
        for key, label, hint in self.FIELDS:
            edit = QLineEdit()
            edit.setPlaceholderText(hint)
            self.inputs[key] = edit
            if key == "file":
                row = QHBoxLayout()
                row.addWidget(edit, 1)
                browse = QPushButton("Browse…")
                browse.clicked.connect(self._browse)
                row.addWidget(browse)
                form.addRow(label, row)
            else:
                form.addRow(label, edit)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Context, what you're looking for, known facts…")
        self.notes.setFixedHeight(60)
        form.addRow("Notes", self.notes)
        body_lay.addLayout(form)

        box = QGroupBox("Options")
        grid = QGridLayout(box)
        self.depth = QSpinBox()
        self.depth.setRange(0, 4)
        self.depth.setValue(2)
        self.scope = QComboBox()
        self.scope.addItems(["quick", "standard", "full"])
        self.scope.setCurrentText("full")
        self.active = QCheckBox("Active recon (DNS brute force, zone transfer, lookalikes)")
        self.active.setChecked(True)
        self.perms = QCheckBox("Search usernames generated from the full name")
        self.perms.setChecked(True)
        self.nsfw = QCheckBox("Include NSFW sites")
        self.nsfw.setChecked(True)
        grid.addWidget(QLabel("Pivot depth"), 0, 0)
        grid.addWidget(self.depth, 0, 1)
        grid.addWidget(QLabel("Site scope"), 0, 2)
        grid.addWidget(self.scope, 0, 3)
        grid.addWidget(self.active, 1, 0, 1, 2)
        grid.addWidget(self.perms, 1, 2, 1, 2)
        grid.addWidget(self.nsfw, 2, 0, 1, 2)
        self.caps: dict[str, QCheckBox] = {}
        for i, (key, label, tip) in enumerate(CAPABILITIES):
            cb = QCheckBox(label)
            cb.setChecked(True)
            cb.setToolTip(tip)
            self.caps[key] = cb
            grid.addWidget(cb, 3 + i // 2, (i % 2) * 2, 1, 2)
        body_lay.addWidget(box)
        lay.addWidget(scrollable(body), 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Launch investigation")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primary")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _browse(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose images or documents", "",
                                                "Media & documents (*.jpg *.jpeg *.png *.tif *.tiff *.heic *.webp *.gif "
                                                "*.pdf *.docx *.xlsx *.pptx);;All files (*)")
        if paths:
            cur = [v for v in self.inputs["file"].text().split(",") if v.strip()]
            self.inputs["file"].setText(", ".join(cur + paths))

    def values(self) -> dict[str, list[str]]:
        out = {}
        for key, edit in self.inputs.items():
            raw = edit.text().strip()
            if key == "name":
                out[key] = [raw] if raw else []
            else:
                sep = ";" if key in self.SEMICOLON else ","
                out[key] = [v.strip() for v in raw.split(sep) if v.strip()]
        return out

    def _accept(self):
        if not any(v for k, v in self.values().items() if k != "leave_out"):
            QMessageBox.information(self, "Panoptes", "Fill in at least one field.")
            return
        self.accept()

    def build(self) -> tuple[list[Entity], SearchOptions, dict]:
        vals = self.values()
        from panoptes.exclude import split as minus_terms
        leave = [x.strip().strip('"“”') for x in vals.pop("leave_out", [])]
        for kind in vals:
            kept = []
            for v in vals[kind]:
                rest, minus = minus_terms(v)
                leave += minus
                kept += [rest] if rest else []
            vals[kind] = kept
        targets = [parse_target(v, kind) for kind, items in vals.items() for v in items]
        options = investigation_options(self.depth.value(), self.scope.currentText(), self.nsfw.isChecked(),
                                        not self.active.isChecked(), bool(vals["name"]) and self.perms.isChecked())
        for key, cb in self.caps.items():
            setattr(options, key, cb.isChecked())
        options.leave_out = list(dict.fromkeys(x for x in leave if x))
        if Config.load().get("tor_proxy"):
            options.pivot_kinds |= {"onion"}
        meta = {"case": self.case.text().strip() or "Investigation", "notes": self.notes.toPlainText().strip(),
                "form": {k: v for k, v in vals.items() if v}}
        return targets, options, meta


def show_comparison(parent, old_id: int, new_id: int):
    """What is new, changed or gone between two saved searches."""
    from panoptes.compare import compare, to_markdown
    old, new = storage.load_case(old_id), storage.load_case(new_id)
    if not old or not new:
        return
    dlg = QDialog(parent)
    dlg.setWindowTitle(f"Case #{old_id} compared with #{new_id}")
    dlg.resize(860, 620)
    lay = QVBoxLayout(dlg)
    view = QTextBrowser()
    view.setMarkdown(to_markdown(compare(old, new)))
    lay.addWidget(view)
    dlg.exec()


class CasesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Saved cases")
        self.resize(860, 480)
        self.selected: int | None = None
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ID", "Case", "Targets", "Findings", "Date"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.doubleClicked.connect(self._open)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        delete = QPushButton("Delete")
        delete.clicked.connect(self._delete)
        row.addWidget(delete)
        comp = QPushButton("Compare two")
        comp.setToolTip("Select two cases (Ctrl+click) to see what is new, changed or gone between them")
        comp.clicked.connect(self._compare)
        row.addWidget(comp)
        row.addStretch(1)
        open_btn = QPushButton("Open")
        open_btn.setObjectName("primary")
        open_btn.clicked.connect(self._open)
        row.addWidget(open_btn)
        lay.addLayout(row)
        self._load()

    def _load(self):
        cases = storage.list_cases(500)
        self.table.setRowCount(len(cases))
        for r, c in enumerate(cases):
            for col, val in enumerate((c["id"], c["name"] + (" (unfinished)" if c["open"] else ""), ", ".join(c["targets"]), c["findings"],
                                       time.strftime("%Y-%m-%d %H:%M", time.localtime(c["created"])))):
                self.table.setItem(r, col, QTableWidgetItem(str(val)))

    def _current(self) -> int | None:
        r = self.table.currentRow()
        return int(self.table.item(r, 0).text()) if r >= 0 else None

    def _open(self):
        self.selected = self._current()
        if self.selected is not None:
            self.accept()

    def _compare(self):
        ids = sorted({int(self.table.item(i.row(), 0).text()) for i in self.table.selectionModel().selectedRows()})
        if len(ids) != 2:
            QMessageBox.information(self, "Panoptes", "Select exactly two cases (Ctrl+click) to compare.")
            return
        show_comparison(self, *ids)

    def _delete(self):
        cid = self._current()
        if cid is not None and QMessageBox.question(self, "Delete case", f"Delete case #{cid}?") == QMessageBox.Yes:
            storage.delete_case(cid)
            self._load()


# ----------------------------------------------------------------------------- main window

ROLE_FINDING = Qt.UserRole + 1
ROLE_PROFILE = Qt.UserRole + 3


def _dur(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60}m {sec % 60:02d}s" if sec >= 60 else f"{sec}s"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._started_at = time.time()      # to notice when Panoptes is updated while this window is open
        self.setWindowTitle("Panoptes")
        from panoptes.gui.osintegration import app_icon
        self.setWindowIcon(app_icon())
        scr = QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else None
        self.resize(min(1400, int(avail.width() * 0.95)) if avail else 1400,
                    min(880, int(avail.height() * 0.92)) if avail else 880)
        self.worker: SearchWorker | None = None
        self.update_worker: UpdateWorker | None = None
        self.report: Report | None = None
        self.started_at = 0.0
        self.entity_items: dict[str, QTreeWidgetItem] = {}
        self.category_items: dict[tuple[str, str], QTreeWidgetItem] = {}
        self.finding_items: dict[tuple, QTreeWidgetItem] = {}
        self.activity_rows: dict[tuple, int] = {}
        self.pending: list[tuple[list[Entity], set[str] | None]] = []
        self.running: dict[tuple, tuple[float, str]] = {}
        self.source_actions: dict[str, QAction] = {}
        self.profile_root: QTreeWidgetItem | None = None
        self.profile_sections: dict[str, QTreeWidgetItem] = {}
        self.profile_qitems: dict[str, dict[str, QTreeWidgetItem]] = {}
        self.last_profile = None
        self._graph_dirty: object = None        # a report waiting to be drawn when the Graph tab is shown
        self._dossier_live = True               # the Overview follows the live profile until the user picks something

        self._build_menu()
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 12, 16, 8)
        root.setSpacing(10)
        root.addLayout(self._build_search_bar())
        root.addWidget(self._build_options_bar())

        vsplit = QSplitter(Qt.Vertical)
        hsplit = QSplitter(Qt.Horizontal)
        hsplit.addWidget(self._build_results())
        from panoptes.gui.tabs import EdgeTabs
        self.right_tabs = EdgeTabs()
        self.overview = QTextBrowser()
        self.overview.setOpenLinks(False)
        self.overview.anchorClicked.connect(self._on_link)
        self.overview.setHtml(self._welcome_html())
        self.details = QTextBrowser()
        self.details.setOpenLinks(False)
        self.details.anchorClicked.connect(self._on_link)
        self.details.setHtml("<p style='color:#8b949e'>Select a finding to see its details.</p>")
        from panoptes.gui.graph import GraphPanel
        from panoptes.sources import sources_for
        self.graph = GraphPanel(sources_for)
        self.graph.node_selected.connect(self._graph_selected)
        self.graph.search_entity.connect(lambda e: self.extend_case([e]))
        self.graph.run_transform.connect(lambda e, src: self.extend_case([e], only={src}))
        self.images: dict[str, object] = {}
        self._thumbs: dict[tuple[str, int], object] = {}
        self._opened_sections: set[str] = set()
        self._redraw = QTimer(self)                  # pictures arrive one by one: the page is redrawn once for several
        self._redraw.setSingleShot(True)
        self._redraw.timeout.connect(lambda: self.last_profile is not None and self._dossier_live
                                     and self.right_tabs.currentWidget() is self.overview
                                     and self._render_dossier(self.last_profile))
        self._detail_obj = None
        from PySide6.QtNetwork import QNetworkAccessManager
        self.net = QNetworkAccessManager(self)
        self.net.finished.connect(self._image_loaded)
        self.right_tabs.addTab(self.overview, "Overview")
        self.right_tabs.addTab(self.details, "Details")
        # Ask: a question about the case, answered from its findings with their sources (nothing is looked up)
        ask_tab = QWidget()
        ask_box = QVBoxLayout(ask_tab)
        self.ask_input = QLineEdit()
        self.ask_input.setPlaceholderText("Ask about this case… e.g. where do they work?  when were they born?  "
                                          "accounts in 2019?")
        self.ask_input.returnPressed.connect(self._ask)
        self.ask_answer = QTextBrowser()
        self.ask_answer.setOpenLinks(False)
        self.ask_answer.anchorClicked.connect(self._on_link)
        self.ask_answer.setHtml("<p style='color:#8b949e'>Answers come from this case's findings, most certain "
                                "first, each with where it came from.</p>")
        ask_box.addWidget(self.ask_input)
        ask_box.addWidget(self.ask_answer)
        self.right_tabs.addTab(ask_tab, "Ask")
        # Replay: how the case unfolded, in the order things were learned
        self.replay_view = QTextBrowser()
        self.replay_view.setPlainText("Run a search or open a case to see how it unfolded.")
        self.breaches = QTextBrowser()
        self.breaches.setOpenLinks(False)
        self.breaches.anchorClicked.connect(self._on_link)
        self._breach_report: Report | None = None
        self.right_tabs.addTab(self.breaches, "Breaches")
        self.right_tabs.addTab(self.graph, "Graph")
        self.right_tabs.addTab(self.replay_view, "Replay")
        from panoptes.gui.browser_tab import BrowserTab
        self.browser_tab = BrowserTab()
        self.browser_tab.want_components.connect(lambda: self.open_settings("Components"))
        self.right_tabs.addTab(self.browser_tab, "Browser")
        self.browser_tab.title_changed.connect(
            lambda t: self.right_tabs.setTabText(self.right_tabs.indexOf(self.browser_tab),
                                                 f"Browser · {t[:28]}" if t else "Browser"))
        self.graph.open_url.connect(self.open_url)
        self.graph.show_item.connect(self._go_to)
        self.right_tabs.currentChanged.connect(self._tab_changed)
        hsplit.addWidget(self.right_tabs)
        hsplit.setSizes([900, 520])
        self.meta: dict = {}
        vsplit.addWidget(hsplit)
        vsplit.addWidget(self._build_bottom_tabs())
        vsplit.setSizes([620, 220])
        root.addWidget(vsplit, 1)
        self.setCentralWidget(central)

        self.status_label = QLabel("Ready")
        self.statusBar().addWidget(self.status_label, 1)
        # "a search engine wants a captcha" - asked here, never by throwing a window in the person's face
        self.captcha_bar = QWidget()
        cb = QHBoxLayout(self.captcha_bar)
        cb.setContentsMargins(0, 0, 0, 0)
        self.captcha_text = QLabel()
        self.captcha_text.setStyleSheet(f"color:{ACCENT}")
        cb.addWidget(self.captcha_text)
        self.captcha_yes, self.captcha_no = QPushButton("Solve now"), QPushButton("Skip")
        cb.addWidget(self.captcha_yes)
        cb.addWidget(self.captcha_no)
        self.captcha_yes.clicked.connect(lambda: self._answer_captcha(True))
        self.captcha_no.clicked.connect(lambda: self._answer_captcha(False))
        self.captcha_bar.hide()
        self._captcha_box = None
        self.statusBar().addPermanentWidget(self.captcha_bar)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    # ---- construction
    def _build_menu(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction("New full investigation…", self.open_investigation)
        m.addAction("Open saved case…", self.open_case)
        m.addSeparator()
        for label, ext in (("Export HTML report…", "html"), ("Export Markdown…", "md"), ("Export JSON…", "json"),
                           ("Export CSV…", "csv"), ("Export graph (GraphML - Gephi, yEd)…", "graphml"),
                           ("Export STIX 2.1 (OpenCTI/MISP)…", "stix.json")):
            act = m.addAction(label)
            act.triggered.connect(lambda _=False, e=ext: self.export(e))
        m.addSeparator()
        m.addAction("Quit", self.close)
        t = mb.addMenu("&Tools")
        t.addAction("Update site databases", self.update_databases)
        t.addAction("Settings - keys, logins & network…", lambda: self.open_settings())
        t.addAction("Components - Panoptes browser, GeoCLIP…", lambda: self.open_settings("Components"))
        t.addSeparator()
        t.addAction("Open log folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_FILE.parent))))
        self._help_menu(mb)
        self.history_menu = mb.addMenu("H&istory")
        self.history_menu.setToolTipsVisible(True)
        self.history_menu.aboutToShow.connect(self._fill_history_menu)
        self._fill_history_menu()

    def _help_menu(self, mb):
        h = mb.addMenu("&Help")
        h.addAction("About Panoptes", lambda: QMessageBox.about(
            self, "About Panoptes",
            f"<h3>◉ Panoptes {__version__}</h3><p>The all-seeing OSINT super tool.</p>"
            "<p>One search fans out to every relevant capability - account discovery across five merged site "
            "databases, email/phone registrations, breaches, social platforms, images and faces, GEOINT, "
            "companies, infrastructure and the dark web - cross-verifies the results, then follows what it finds.</p>"
            "<p>Use responsibly and lawfully.</p>"))

    def _build_search_bar(self):
        row = QHBoxLayout()
        logo = QLabel(f"<span style='color:{ACCENT};font-size:22px;font-weight:700;letter-spacing:3px'>◉ PANOPTES</span>")
        row.addWidget(logo)
        row.addSpacing(12)
        self.target = TargetField()
        self.target.setObjectName("target")
        self.target.setPlaceholderText("name, username, email, phone, number plate, flight, domain, IP, company - or "
                                       "what you know: \"Anna, climbs, around Bergen, born about 1992\"")
        self.target.setToolTip("Enter adds the target and lets you type the next one (the same as typing ;)\n"
                               "Ctrl+Enter or the Search button starts the search\n\n"
                               "Put a name in quotation marks to get that name only: \"Jane Doe\" leaves out Jane Ann Doe\n"
                               "Put a minus before a term in quotation marks to leave it out: -\"jdoe_other\" -\"Jane Ann Doe\". "
                               "Nothing that names it is searched or shown\n\nA description is read into clues: exact identifiers "
                               "in it are searched, and everyone found is scored against the rest")
        self.target.submitted.connect(self.start_search)
        row.addWidget(self.target, 1)
        browse = QToolButton()
        browse.setText("📎")
        browse.setToolTip("Analyse an image or document")
        browse.clicked.connect(self._browse_file)
        row.addWidget(browse)
        self.kind = QComboBox()
        self.kind.addItems(["auto", "all"] + list(KINDS))
        self.kind.setToolTip("Target type - auto-detected by default; 'all' tries every plausible interpretation")
        self.kind.setToolTip("Target type (auto-detected by default)")
        row.addWidget(self.kind)
        self.search_btn = QPushButton("Search")
        self.search_btn.setObjectName("primary")
        self.search_btn.setToolTip("Search everything in the list (Ctrl+Enter)")
        self.search_btn.clicked.connect(self.start_search)
        row.addWidget(self.search_btn)
        self._add_time_slider(row)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.clicked.connect(self.stop_search)
        self.stop_btn.setVisible(False)
        row.addWidget(self.stop_btn)
        self.invest_btn = QPushButton("Full investigation…")
        self.invest_btn.setToolTip("Fill out a form with everything you know and run every capability")
        self.invest_btn.clicked.connect(self.open_investigation)
        row.addWidget(self.invest_btn)
        self.bell = QToolButton()
        self.bell.setCheckable(True)
        self.bell.setChecked(Config.load().get("bell") != "off")
        self.bell.toggled.connect(self._bell_toggled)
        self._show_bell()
        row.addWidget(self.bell)
        return row

    def _show_bell(self):
        on = self.bell.isChecked()
        self.bell.setText("🔔" if on else "🔕")
        self.bell.setAccessibleName("Sound on" if on else "Sound off")
        self.bell.setToolTip("Sound is on: the bell rings when a search finishes. Click to turn it off." if on else
                             "Sound is off. Click to hear the bell when a search finishes.")

    def _bell_toggled(self, on: bool):
        from panoptes.gui.sound import ding
        self._show_bell()
        cfg = Config.load()                              # what the settings window may have saved since
        cfg.set("bell", "on" if on else "off")
        cfg.save()
        if on:
            ding()                                       # what it will sound like

    def _ring(self, report: Report | None):
        """Ring when a whole search is done: not after Stop, and not while follow-up searches are still queued."""
        if report and self.bell.isChecked() and not self.pending and not getattr(self.worker, "stopped", False):
            from panoptes.gui.sound import ding
            ding()

    def _add_time_slider(self, row):
        """How long a search may take. Shorter presets run the sources that find the most per second first and leave
        out the slow ones that seldom find anything; what was left out can be run later by continuing the case."""
        from panoptes.planner import PRESETS
        row.addWidget(QLabel("Time"))
        self.max_time = QComboBox()
        for label, minutes in PRESETS:
            self.max_time.addItem(label, minutes)
        self.max_time.setToolTip("The search plans itself to fit this time and always ends with a finished summary.\n"
                                 "Quick and Short run the sources that find the most per second first and leave out slow ones "
                                 "that seldom find anything.\nPanoptes learns how long each source takes from your searches. "
                                 "A search that ran out of time can be continued.")
        saved = Config.load().get("time_preset")
        i = self.max_time.findData(int(saved)) if str(saved or "").isdigit() else -1
        self.max_time.setCurrentIndex(i if i >= 0 else self.max_time.count() - 1)
        self.max_time.currentIndexChanged.connect(self._time_changed)
        self.max_time_label = QLabel()          # kept for older callers; the preset names say it all
        row.addWidget(self.max_time)

    def _build_options_bar(self):
        row = QHBoxLayout()
        row.addWidget(QLabel("Depth"))
        self.depth = QSpinBox()
        self.depth.setRange(0, 4)
        self.depth.setValue(1)
        self.depth.setToolTip("Pivot hops: follow emails, usernames, domains and IPs discovered along the way")
        row.addWidget(self.depth)
        row.addSpacing(10)
        row.addWidget(QLabel("Site scope"))
        self.scope = QComboBox()
        self.scope.addItems(["quick", "standard", "full"])
        self.scope.setCurrentText("standard")
        self.scope.setToolTip("quick: cross-validated sites · standard: ~1.4k sites · full: ~11k sites")
        row.addWidget(self.scope)
        row.addSpacing(10)
        self.verify = QCheckBox("Verify hits")
        self.verify.setChecked(True)
        self.verify.setToolTip("Re-check every account hit with a random username to drop false positives")
        self.disputed = QCheckBox("Show disputed")
        self.disputed.setToolTip("Include account hits where the databases disagree 50/50")
        self.nsfw = QCheckBox("NSFW sites")
        self.nsfw.setChecked(True)
        for w in (self.verify, self.disputed, self.nsfw):
            row.addWidget(w)
        row.addSpacing(10)
        self.sources_btn = QToolButton()
        self.sources_btn.setText("Sources ▾")
        self.sources_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        for kind in KINDS:
            srcs = [s for s in SOURCES if kind in s.kinds and s.name not in self.source_actions]
            if not srcs:
                continue
            menu.addSection(kind.capitalize())
            for s in srcs:
                act = QAction(s.name, menu, checkable=True)
                act.setChecked(True)
                act.setToolTip(s.description)
                menu.addAction(act)
                self.source_actions[s.name] = act
        menu.setToolTipsVisible(True)
        self.sources_btn.setMenu(menu)
        row.addWidget(self.sources_btn)
        self.caps_btn = QToolButton()
        self.caps_btn.setText("Capabilities ▾")
        self.caps_btn.setPopupMode(QToolButton.InstantPopup)
        cmenu = QMenu(self)
        cmenu.setToolTipsVisible(True)
        self.cap_actions: dict[str, QAction] = {}
        for key, label, tip in CAPABILITIES:
            act = QAction(label, cmenu, checkable=True)
            act.setChecked(True)
            act.setToolTip(tip)
            cmenu.addAction(act)
            self.cap_actions[key] = act
        self.caps_btn.setMenu(cmenu)
        row.addWidget(self.caps_btn)
        row.addSpacing(10)
        row.addWidget(QLabel("Resources"))
        from panoptes.sources.base import PROFILE_HELP, PROFILES
        self.profile = QComboBox()
        for i, name in enumerate(PROFILES):
            self.profile.addItem(name)
            self.profile.setItemData(i, PROFILE_HELP.get(name, ""), Qt.ToolTipRole)
        self.profile.setCurrentText("balanced")
        self.profile.setToolTip("How hard Panoptes works your computer and network. Every profile runs the same checks "
                                "and finds the same things - only the speed differs.\n\n"
                                + "\n".join(f"{k}: {v}" for k, v in PROFILE_HELP.items()))
        row.addWidget(self.profile)
        self._refresh_sources()
        left, right = QWidget(), QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        left.setLayout(row)
        row = QHBoxLayout(right)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Filter"))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("text…")
        self.filter.setFixedWidth(180)
        self.filter.textChanged.connect(self._apply_filter)
        row.addWidget(self.filter)
        row.addWidget(QLabel("Min conf."))
        self.min_conf = QSlider(Qt.Horizontal)
        self.min_conf.setRange(0, 95)
        self.min_conf.setFixedWidth(110)
        self.min_conf_label = QLabel("0%")
        self.min_conf.valueChanged.connect(lambda v: (self.min_conf_label.setText(f"{v}%"), self._apply_filter()))
        row.addWidget(self.min_conf)
        row.addWidget(self.min_conf_label)
        return WrappingBar(left, right)

    def _time_changed(self, _index: int):
        cfg = Config.load()
        cfg.set("time_preset", str(self.max_time.currentData()))
        cfg.save()

    def _time_limit(self) -> float:
        from panoptes.planner import limit_seconds
        return limit_seconds(self.max_time.currentData())

    def _build_results(self):
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Finding", "Value", "Sources", "Conf."])
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tree.setColumnWidth(0, 260)
        self.tree.setColumnWidth(2, 210)
        self.tree.itemSelectionChanged.connect(self._show_details)
        self.tree.itemDoubleClicked.connect(self._open_item)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        return self.tree

    def _build_bottom_tabs(self):
        tabs = QTabWidget()
        self.activity = QTableWidget(0, 4)
        self.activity.setHorizontalHeaderLabels(["Source", "Target", "Progress", "Status"])
        self.activity.verticalHeader().setVisible(False)
        self.activity.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.activity.setSelectionMode(QAbstractItemView.NoSelection)
        h = self.activity.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Fixed)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.activity.setColumnWidth(2, 260)
        tabs.addTab(self.activity, "Activity")
        self.entities = QTableWidget(0, 3)
        self.entities.setHorizontalHeaderLabels(["Entity", "Depth", "Found via"])
        self.entities.verticalHeader().setVisible(False)
        self.entities.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.entities.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.entities.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tabs.addTab(self.entities, "Entities")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        from panoptes.gui.osintegration import mono_font
        self.log_view.setFont(mono_font(10))
        tabs.addTab(self.log_view, "Log")
        return tabs

    def _refresh_sources(self):
        cfg = Config.load()
        for s in SOURCES:
            act = self.source_actions.get(s.name)
            if act:
                ok, why = s.available(cfg)
                act.setEnabled(ok)
                act.setText(s.name if ok else f"{s.name}  ({why})")

    # ---- search lifecycle
    def _code_changed(self) -> bool:
        """Panoptes' files changed after this window opened (an update, an edit): the running app is older."""
        from pathlib import Path
        import panoptes
        started = getattr(self, "_started_at", None)
        if started is None:
            return False
        root = Path(panoptes.__file__).parent
        try:
            return any(p.stat().st_mtime > started for p in root.rglob("*.py"))
        except OSError:
            return False

    def start_search(self):
        if self.worker and self.worker.isRunning():
            return
        if self._code_changed() and not getattr(self, "_told_stale", False):
            self._told_stale = True
            if QMessageBox.question(self, "Panoptes was updated",
                                    "Panoptes was updated after this window was opened, so this window is still "
                                    "running the older version.\n\nRestart Panoptes now to use the new one?") \
                    == QMessageBox.Yes:
                import subprocess
                subprocess.Popen([sys.executable, "-P", "-m", "panoptes.gui", *[t for t in [self.target.text()] if t]])
                self.close()
                return
        from panoptes.morsel import is_headers
        from panoptes.exclude import split as minus_terms
        text = self.target.text()
        minus: list[str] = []
        if not is_headers(text):
            text, minus = minus_terms(text)       # -"term": left out of the search and its results
        # several targets are separated by ';' - but pasted email headers are full of them and are one target
        raw = [text.strip()] if is_headers(text) else [t.strip() for t in text.split(";") if t.strip()]
        if not raw:
            self.target.setFocus()
            return
        try:
            from panoptes.detect import parse_all
            kind = self.kind.currentText()
            targets = [e for t in raw for e in (parse_all(t) if kind == "all" else [parse_target(t, kind)])]
            from panoptes.morsel import expand
            targets = expand(targets)          # a description's exact identifiers are searched as typed
        except ValueError as exc:
            fix = self._input_problem(exc)
            if fix:
                bad = str(exc).split("'")[1] if "'" in str(exc) else ""
                self.target.setText(self.target.text().replace(bad, fix) if bad else fix)
                self.start_search()
            return
        options = SearchOptions(depth=self.depth.value(), scope=self.scope.currentText(), nsfw=self.nsfw.isChecked(),
                                verify=self.verify.isChecked(), include_disputed=self.disputed.isChecked())
        for key, act in self.cap_actions.items():
            setattr(options, key, act.isChecked())
        options.leave_out = minus
        if self.report is not None and "journal" in self.report.meta and getattr(self, "case_report", None) is self.report                 and {t.key() for t in targets} == {t.key() for t in self.report.targets}:
            box = QMessageBox(self)
            box.setWindowTitle("Unfinished search")
            box.setText("This search was stopped before it finished.\n\nContinue it (only what hadn't finished is asked), "
                        "or start a new one?")
            go = box.addButton("Continue", QMessageBox.AcceptRole)
            box.addButton("Start new", QMessageBox.DestructiveRole)
            cancel = box.addButton("Cancel", QMessageBox.RejectRole)
            box.setDefaultButton(go)
            box.exec()
            if box.clickedButton() is go:
                self.resume_case()
                return
            if box.clickedButton() is cancel:
                return
        self.launch(targets, options, {})

    def _input_problem(self, exc: Exception) -> str | None:
        """Say what's wrong with the input - never search something broken as if it were a username - and offer
        what was probably meant. Returns the chosen correction, if any."""
        ideas = getattr(exc, "suggestions", None) or []
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Panoptes - check the input")
        box.setText(str(exc) + ("\n\nDid you mean one of these?" if ideas else ""))
        buttons = {box.addButton(idea, QMessageBox.AcceptRole): idea for idea in ideas[:3]}
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.exec()
        return buttons.get(box.clickedButton())

    def open_investigation(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Panoptes", "A search is already running.")
            return
        dlg = InvestigationDialog(self)
        if dlg.exec():
            try:
                targets, options, meta = dlg.build()
            except ValueError as exc:
                QMessageBox.warning(self, "Panoptes", str(exc))
                return
            self.target.setText(" ; ".join(t.value for t in targets))
            self.launch(targets, options, meta)

    def launch(self, targets: list[Entity], options: SearchOptions, meta: dict):
        from panoptes.sources.base import apply_profile
        apply_profile(options, self.profile.currentText())
        options.time_limit = self._time_limit()
        options.include = {n for n, a in self.source_actions.items() if a.isChecked() and a.isEnabled()}
        self.meta = meta
        self._reset()
        self.right_tabs.setCurrentWidget(self.overview)
        self._dossier_live = True
        self.overview.setHtml(f"<h3 style='color:{ACCENT}'>Searching…</h3><p style='color:#8b949e'>"
                              f"{html.escape(', '.join(map(str, targets)))}</p><p style='color:#8b949e'>The profile "
                              "builds itself here as results come in, and the graph grows with it. When the search "
                              "finishes, both are re-checked and settle into their final form.</p>")
        self.bridge = Bridge()
        self.bridge.entity.connect(self._on_entity)
        self.bridge.finding.connect(self._on_finding)
        self.bridge.progress.connect(self._on_progress)
        self.bridge.source_start.connect(self._on_source_start)
        self.bridge.source_done.connect(self._on_source_done)
        self.bridge.log.connect(self._on_log)
        self.bridge.snapshot.connect(self._on_snapshot)
        self.bridge.captcha.connect(self._ask_captcha)
        self.worker = SearchWorker(targets, options, self.bridge)
        self.worker.done.connect(self._on_done)
        self.search_btn.setEnabled(False)
        self.stop_btn.setVisible(True)
        self.started_at = time.time()
        self.timer.start(500)
        self._on_log("info", f"Searching {', '.join(map(str, targets))} (depth {options.depth}, scope {options.scope})")
        self.worker.start()

    def stop_search(self):
        if self.worker:
            self.worker.stop()
            self.stop_btn.setEnabled(False)

    def _reset(self):
        self.tree.clear()
        self.profile_root = None
        self.profile_sections.clear()
        self.profile_qitems.clear()
        self.last_profile = None
        self._opened_sections.clear()
        self._thumbs.clear()
        self._graph_dirty = None
        self.entity_items.clear()
        self.category_items.clear()
        self.finding_items.clear()
        self.activity.setRowCount(0)
        self.activity_rows.clear()
        self.running.clear()
        self.entities.setRowCount(0)
        self.log_view.clear()
        self.report = None
        self.graph.render_report(None, keep_layout=False)
        self._show_breaches(None)
        self._profile_root_item()

    def _on_done(self, report: Report | None):
        self.report = report
        self.timer.stop()
        self._tick()
        self.search_btn.setEnabled(True)
        self.stop_btn.setVisible(False)
        self.stop_btn.setEnabled(True)
        # the search is over: its browser goes, and so does the Browser tab's unless you are reading a page in it
        if not self.browser_tab.browsing or self.right_tabs.currentWidget() is not self.browser_tab:
            if self.right_tabs.currentWidget() is self.browser_tab:
                self.right_tabs.setCurrentWidget(self.overview)
            self.browser_tab.shutdown()
        if report:
            report.meta.update(self.meta)
            elapsed = time.time() - self.started_at
            case_note = ""
            if report.findings:
                try:
                    again = getattr(self, "case_report", None) is report
                    self.case_id, self.case_report = self.worker.engine.save(), report
                    case_note = f" · case #{self.case_id} updated" if again else f" · saved as case #{self.case_id}"
                    if "journal" in report.meta:
                        case_note += " · unfinished: press Search to continue"
                except Exception as exc:
                    self._on_log("error", f"Could not save case: {exc}")
            self.status_label.setText(f"Done · {len(report.findings)} findings across {len(report.entities)} "
                                      f"entities in {elapsed:.1f}s{case_note} · File ▸ Export to save a report")
            # The worker has finished, so the report is safe to read here: settle the profile and graph.
            from panoptes.profile import build_profile
            profile = build_profile(report, final=True)
            self._render_profile(profile)
            if self._dossier_live or self.right_tabs.currentWidget() is self.overview:
                self._render_dossier(profile)
            self._show_graph(report, final=True)
            self._show_breaches(report)
            self.last_profile = profile
        self._ring(report)
        if self.pending:
            ents, only = self.pending.pop(0)
            QTimer.singleShot(200, lambda: self.extend_case(ents, only))
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(True)

    def _render_overview(self, report: Report):
        from panoptes.profile import build_profile
        self._render_dossier(build_profile(report, final=bool(report.finished)))

    def _ask(self):
        from panoptes.ask import ask
        q = self.ask_input.text().strip()
        if not q:
            return
        if self.last_profile is None:
            self.ask_answer.setHtml("<p style='color:#8b949e'>Run a search or open a case first.</p>")
            return
        a = ask(self.last_profile, q)
        if not a.items:
            self.ask_answer.setHtml(f"<p>{html.escape(a.text())}</p>")
            return
        rows = []
        for it in a.items[:25]:
            link = (f" · <a href='{html.escape(it.url, quote=True)}'>source page</a>"
                    if it.url and it.url.startswith("http") else "")
            rows.append(f"<li><b>{html.escape(it.value)}</b> <span style='color:#8b949e'>{html.escape(it.status)} "
                        f"{it.confidence:.0%} · {html.escape(it.label)} · {html.escape(', '.join(sorted(it.sources)[:2]))}"
                        f"</span>{link}</li>")
        more = f"<p style='color:#8b949e'>…and {len(a.items) - 25} more</p>" if len(a.items) > 25 else ""
        head = html.escape(a.text().splitlines()[0])
        self.ask_answer.setHtml(f"<p>{head}</p><ul>{''.join(rows)}</ul>{more}")

    def show_picture(self, u: str, caption: str = ""):
        """A clicked picture, large, over the window."""
        if not hasattr(self, "lightbox"):
            from panoptes.gui.lightbox import Lightbox
            self.lightbox = Lightbox(self)
            self.lightbox.open_page.connect(self.open_url)
        img = self._fetch_image(u)
        from PySide6.QtGui import QImage
        self.lightbox.show_image(img if img else QImage() if img is False else None, caption, u)

    def _fetch_image(self, u: str):
        """The picture if it is here, None while it is being fetched, False if there is none."""
        from PySide6.QtGui import QImage
        from PySide6.QtNetwork import QNetworkRequest
        if u not in self.images:
            if u.startswith("http"):
                self.images[u] = None
                req = QNetworkRequest(QUrl(u))
                req.setRawHeader(b"User-Agent", b"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36")
                req.setTransferTimeout(20000)
                self.net.get(req)
            else:
                img = QImage(u)
                self.images[u] = img if not img.isNull() else False
        return self.images[u]

    def _thumb(self, u: str, size: int) -> str:
        """An <img> for the Overview: a square with round corners, sharp on high-resolution screens."""
        from PySide6.QtGui import QImage, QPainterPath
        img = self._fetch_image(u)
        if not img:
            return ""
        name = f"thumb:{size}:{u}"
        if (u, size) not in self._thumbs:
            side = size * 2
            part = img.scaled(side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            out = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.Antialiasing)
            shape = QPainterPath()
            shape.addRoundedRect(0, 0, side, side, side / 8, side / 8)
            p.setClipPath(shape)
            p.drawImage((side - part.width()) // 2, (side - part.height()) // 2, part)
            p.end()
            self._thumbs[(u, size)] = out
        self.overview.document().addResource(3, QUrl(name), self._thumbs[(u, size)])
        return f'<img src="{html.escape(name, quote=True)}" width="{size}" height="{size}">'

    def _render_dossier(self, profile):
        """The Overview tab: the merged profile as a page to read (gui/overview.py)."""
        self.last_profile = profile
        meta = self.meta or {}
        page = Overview(self._thumb, self._opened_sections, self.overview.viewport().width()).page(profile, meta.get("case") or "", meta.get("notes") or "")
        bar = self.overview.verticalScrollBar()
        pos = bar.value()
        self.overview.setHtml(page)
        bar.setValue(pos)

    def _answer_person(self, key: str, said: str):
        """'Is this them?' answered. Found by one of the person's pages, as the list re-orders while a search runs."""
        if self.report is None or (self.worker and self.worker.isRunning()):
            self.status_label.setText("Answer when the search has finished")
            return
        from panoptes.identity import answer, resolve
        person = next((p for p in resolve(self.report).people if key in p.keys), None)
        if person is None:
            return
        verdict = {"yes": "right", "no": "wrong"}.get(said)
        answer(self.report, person, verdict)
        for cid in self.report.meta.get("united", []):        # a history view: the answer is kept in its searches
            case = storage.load_case(cid)
            if case is not None:
                answer(case, person, verdict)
                storage.update_case(cid, case)
        self._case_changed()

    def _case_changed(self):
        from panoptes.profile import build_profile
        if getattr(self, "case_id", None) and getattr(self, "case_report", None) is self.report:
            storage.update_case(self.case_id, self.report)
        profile = build_profile(self.report, final=True)
        self._render_profile(profile)
        self._render_dossier(profile)

    def _show_breaches(self, report: Report | None):
        """The Breaches tab: drawn now if it's visible, otherwise when it's opened. The tab names how many there are."""
        self._breach_report = report
        n = sum(1 for f in report.findings.values() if f.category == "breach" and f.title == "Data breach") if report else 0
        self.right_tabs.setTabText(self.right_tabs.indexOf(self.breaches), f"Breaches · {n}" if n else "Breaches")
        if self.right_tabs.currentWidget() is self.breaches:
            self._render_breaches()

    def _render_breaches(self):
        body = breach_html(self._breach_report) if self._breach_report else ""
        bar = self.breaches.verticalScrollBar()
        pos = bar.value()
        self.breaches.setHtml(
            f"<style>a{{color:#58a6ff}} small{{color:#8b949e}} h3{{color:{ACCENT}}}</style>"
            f'<div style="font-family:{FONTS};color:#e6edf3">'
            + (body or "<p style='color:#8b949e'>No breaches found. When one is, this tab says what leaked, where, when "
                       "and how certain that is.</p>") + "</div>")
        bar.setValue(pos)

    # ---- live profile
    def _on_snapshot(self, snap):
        self.last_profile = snap.profile
        self._render_profile(snap.profile)
        if self._dossier_live and self.right_tabs.currentWidget() is self.overview:
            self._render_dossier(snap.profile)
        self._show_graph(snap.report, final=snap.final)
        self._show_breaches(snap.report)

    def _show_graph(self, report, final: bool):
        """Draw now if the Graph tab is visible, otherwise when it's opened."""
        if self.right_tabs.currentWidget() is self.graph:
            self.graph.render_report(report, keep_layout=True)
            self._graph_dirty = None
        else:
            self._graph_dirty = report

    def _tab_changed(self, _i):
        w = self.right_tabs.currentWidget()
        self.browser_tab.visibility(w is self.browser_tab)
        if w is self.graph and self._graph_dirty is not None:
            self.graph.render_report(self._graph_dirty, keep_layout=True)
            self._graph_dirty = None
        elif w is self.breaches:
            self._render_breaches()
        elif w is self.overview and self.last_profile is not None:
            self._render_dossier(self.last_profile)
        elif w is self.replay_view and self.report is not None:
            from panoptes.replay import replay_text
            self.replay_view.setPlainText(replay_text(self.report))

    def _profile_root_item(self) -> QTreeWidgetItem:
        if self.profile_root is None:
            item = QTreeWidgetItem(["◉ PROFILE", "builds as results arrive", "", ""])
            f = item.font(0)
            f.setBold(True)
            f.setPointSize(f.pointSize() + 2)
            item.setFont(0, f)
            item.setForeground(0, QColor(ACCENT))
            item.setForeground(1, QColor("#c9d1d9"))
            item.setData(0, ROLE_PROFILE, "root")
            item.setToolTip(0, "Every finding across every searched entity, merged and sorted into one profile")
            self.tree.insertTopLevelItem(0, item)
            item.setExpanded(True)
            self.profile_root = item
        return self.profile_root

    def _render_profile(self, profile):
        """Update the Profile branch in place (no flicker, selection and expansion kept)."""
        from panoptes.profile import SECTIONS
        root = self._profile_root_item()
        h = profile.headline
        head = " · ".join(x for x in (h.get("name"), h.get("place")) if x) or "subject"
        root.setText(1, head)
        root.setText(2, f"{profile.item_count} items")
        root.setText(3, "final" if profile.final else "live")
        root.setForeground(3, QColor("#3fb950" if profile.final else ACCENT))
        order = [k for k, _ in SECTIONS]
        wanted = {sec.key for sec in profile.sections}
        for key in list(self.profile_sections):
            if key not in wanted:
                root.removeChild(self.profile_sections.pop(key))
                self.profile_qitems.pop(key, None)
        selected = self.tree.currentItem()
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        try:
            for sec in profile.sections:
                sitem = self.profile_sections.get(sec.key)
                if sitem is None:
                    sitem = QTreeWidgetItem([sec.title, "", "", ""])
                    f = sitem.font(0)
                    f.setBold(True)
                    sitem.setFont(0, f)
                    sitem.setForeground(0, QColor("#e6edf3"))
                    sitem.setData(0, ROLE_PROFILE, "section")
                    idx = sum(1 for k in self.profile_sections if order.index(k) < order.index(sec.key))
                    root.insertChild(idx, sitem)
                    sitem.setExpanded(sec.key in EXPANDED_SECTIONS)
                    self.profile_sections[sec.key] = sitem
                sitem.setText(1, str(sec.total))
                sitem.setForeground(1, QColor("#8b949e"))
                qitems = self.profile_qitems.setdefault(sec.key, {})
                keys = []
                for it in sec.items:
                    q = qitems.get(it.key)
                    if q is None:
                        q = qitems[it.key] = QTreeWidgetItem()
                    self._fill_profile_item(q, it)
                    keys.append(it.key)
                more_key = "__more__"
                if sec.total > len(sec.items):
                    q = qitems.get(more_key) or QTreeWidgetItem()
                    q.setText(0, f"… {sec.total - len(sec.items)} more")
                    q.setText(1, "see the entity branches below or export the report")
                    q.setForeground(0, QColor("#6e7681"))
                    q.setForeground(1, QColor("#6e7681"))
                    qitems[more_key] = q
                    keys.append(more_key)
                for k in [k for k in qitems if k not in keys]:
                    qitems.pop(k)
                current = [sitem.child(i) for i in range(sitem.childCount())]
                target = [qitems[k] for k in keys]
                if current != target:
                    sitem.takeChildren()
                    sitem.addChildren(target)
                for q in target:
                    self._filter_profile_item(q)
            # Re-ordering children drops the selection: put it back quietly (no details re-render).
            if selected is not None and selected.treeWidget() is self.tree and self.tree.currentItem() is not selected:
                self.tree.setCurrentItem(selected)
        finally:
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)

    def _fill_profile_item(self, q: QTreeWidgetItem, it):
        q.setData(0, ROLE_PROFILE, it)
        q.setText(0, it.label[:80])
        q.setText(1, it.value[:500])
        q.setText(2, ", ".join(sorted(it.sources - {"correlation"}) or ["correlation"]))
        q.setForeground(2, QColor("#8b949e"))
        if it.section == "insights":
            sev = it.severity or "info"
            q.setText(3, sev.upper())
            q.setForeground(0, QColor(SEV_COLORS.get(sev, "#8b949e")))
            q.setForeground(3, QColor(SEV_COLORS.get(sev, "#8b949e")))
        else:
            q.setText(3, it.confidence_label)
            q.setForeground(3, QColor(STATUS_COLORS.get(it.status, "#8b949e")))
            q.setForeground(0, QColor("#c9d1d9"))
        q.setForeground(1, QColor("#58a6ff" if it.url else "#e6edf3"))
        q.setToolTip(0, f"{it.status} · {it.independent} independent piece(s) of evidence · found via {', '.join(sorted(it.targets))}")
        q.setToolTip(1, it.url or it.value[:1000])
        # an account's own facts (name, ID, place, bio, picture, joined...) as rows beneath it
        facts = getattr(it, "facts", None) or []
        have = [(q.child(i).text(0), q.child(i).text(1)) for i in range(q.childCount())]
        want = [(a[:80], b[:500]) for a, b in facts]
        if have != want:
            q.takeChildren()
            for a, b in want:
                c = QTreeWidgetItem([a, b])
                c.setData(0, ROLE_PROFILE, it)
                c.setForeground(0, QColor("#8b949e"))
                c.setForeground(1, QColor("#58a6ff" if b.startswith("http") else "#c9d1d9"))
                c.setToolTip(1, b)
                q.addChild(c)

    def _filter_profile_item(self, q: QTreeWidgetItem):
        it = q.data(0, ROLE_PROFILE)
        if not hasattr(it, "value"):
            return
        text = self.filter.text().strip().lower()
        hide = (it.section != "insights" and it.confidence * 100 < self.min_conf.value()) or (
            text and text not in it.label.lower() and text not in it.value.lower()
            and not any(text in s.lower() for s in it.sources))
        q.setHidden(bool(hide))

    def _render_profile_item(self, it, switch: bool = True):
        """Details for a merged profile item: every finding behind it, where each came from, and pivots."""
        from panoptes.profile import SECTION_TITLES
        self._detail_obj = it
        if switch:
            self.right_tabs.setCurrentWidget(self.details)
        e = html.escape
        urls = []
        for f in it.findings[:8]:
            urls += self._images_for(f)
        images = self._image_html(list(dict.fromkeys(urls))[:6])
        value = f'<a href="{e(it.url)}">{e(it.value)}</a>' if it.url else e(it.value)
        about = next((f.data["about"] for f in it.findings if f.category == "breach" and f.data.get("about")), None)
        if about:
            value += f"<br><span style='color:#8b949e'>{e(about)}</span>"
        pivots, seen = [], set()
        for f in it.findings:
            for p in f.pivots:
                if p.key() not in seen:
                    seen.add(p.key())
                    pivots.append(f'<li><a href="panoptes://search?kind={quote(p.kind)}&value={quote(p.value)}">Search '
                                  f'{e(p.kind)}: <b>{e(p.value)}</b></a></li>')
        rows = "".join(
            f"<tr><td style='color:{CATEGORY_COLORS.get(f.category, '#8b949e')}'>{e(f.category)}</td>"
            f"<td>{e(f.title)}</td><td>{e(f.value[:160])}</td><td style='color:#8b949e'>{e(str(f.target))}</td>"
            f"<td style='color:#8b949e'>{e(', '.join(sorted(f.sources)))}</td><td>{int(f.confidence * 100)}%</td></tr>"
            for f in sorted(it.findings, key=lambda f: -f.confidence)[:60])
        notes = [f.data.get("note") for f in it.findings if isinstance(f.data.get("note"), str)]
        evidence = sorted({str(x) for f in it.findings for x in (f.data.get("corroborated_by") or [])})
        conflicts = sorted({str(f.data["conflicts_with"]) for f in it.findings if f.data.get("conflicts_with")})
        fact_rows = "".join(
            f"<tr><td style='color:#8b949e'>{e(a)}</td><td>"
            + (f"<a href='{e(b)}'>{e(b[:120])}</a>" if b.startswith("http") else e(b[:400])) + "</td></tr>"
            for a, b in (getattr(it, "facts", None) or []))
        facts = (f'<h4 style="color:{ACCENT}">What this profile says</h4><table cellpadding="3">{fact_rows}</table>'
                 if fact_rows else "")
        self.details.setHtml(f"""
        <div style="font-family:{FONTS};color:#e6edf3">
        <div style="color:{ACCENT};text-transform:uppercase;font-size:11px">Profile · {e(SECTION_TITLES.get(it.section, it.section))}</div>
        <h2 style="margin:4px 0">{e(it.label)}</h2>
        <p style="font-size:14px">{value}</p>
        {f'<p>{images}</p>' if images else ''}
        <table cellpadding="4">
        <tr><td style="color:#8b949e">Status</td><td style="color:{STATUS_COLORS.get(it.status, '#e6edf3')}">{e(it.status)}</td></tr>
        <tr><td style="color:#8b949e">Confidence</td><td>{it.confidence_label}</td></tr>
        <tr><td style="color:#8b949e">Independent evidence</td><td>{it.independent}</td></tr>
        {f'<tr><td style="color:#8b949e">The subject&#39;s own?</td><td>{int(it.ownership * 100)}% - {e(it.ownership_why)}</td></tr>' if it.ownership is not None else ''}
        {f'<tr><td style="color:#8b949e">Your verdict</td><td>{e(it.verdict)}</td></tr>' if it.verdict else ''}
        <tr><td style="color:#8b949e">Sources</td><td>{e(', '.join(sorted(it.sources)))}</td></tr>
        <tr><td style="color:#8b949e">Found via</td><td>{e(', '.join(sorted(it.targets)))}</td></tr>
        {f'<tr><td style="color:#8b949e">Note</td><td>{e(it.note)}</td></tr>' if it.note else ''}
        {f'<tr><td style="color:#8b949e">Corroborated by</td><td>{e("; ".join(evidence))}</td></tr>' if evidence else ''}
        {f'<tr><td style="color:#f85149">Conflicts</td><td>{e("; ".join(conflicts))}</td></tr>' if conflicts else ''}
        {f'<tr><td style="color:#8b949e">Notes</td><td>{e("; ".join(dict.fromkeys(notes)))}</td></tr>' if notes else ''}
        </table>
        {facts}
        {f'<h4 style="color:{ACCENT}">Pivot from here</h4><ul>{"".join(pivots[:12])}</ul>' if pivots else ''}
        <h4 style="color:#8b949e">{len(it.findings)} finding(s) behind this</h4>
        <table cellpadding="3" style="font-size:12px">{rows}</table>
        </div>""")

    def open_case(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Panoptes", "A search is running.")
            return
        dlg = CasesDialog(self)
        if dlg.exec() and dlg.selected is not None:
            self._open_case_id(dlg.selected)

    def _open_case_id(self, case_id: int):
        report = storage.load_case(case_id)
        if report is None:
            return
        self._show_report(report, case_id, f"Opened case #{case_id} · {len(report.findings)} findings")
        if "journal" in report.meta and QMessageBox.question(
                self, "Unfinished search", "This search was stopped before it finished. Continue it now?\n\n"
                "Only what hadn't finished is asked.") == QMessageBox.Yes:
            self.resume_case()

    def _show_report(self, report: Report, case_id: int | None, status: str):
        """Everything in the window is about this report now. `case_id` None: a view of several cases, saved nowhere."""
        self._reset()
        for ent, depth, via in report.entities.values():
            self._on_entity(ent, depth, via)
        for f in report.findings.values():
            self._on_finding(f, True)
        self.report = report
        self.meta = report.meta
        self.case_id, self.case_report = case_id, report if case_id is not None else None
        from panoptes.profile import build_profile
        profile = build_profile(report, final=True)
        self._render_profile(profile)
        self._render_dossier(profile)
        self._show_graph(report, final=True)
        self._show_breaches(report)
        self.target.setText(" ; ".join(t.value for t in report.targets))
        self.last_profile = profile
        self.status_label.setText(status)

    # ---- history
    def _fill_history_menu(self):
        """The latest entries, one click away. Built when the menu opens, so it is never out of date."""
        from panoptes import history
        m = self.history_menu
        m.clear()
        m.addAction("All history…", self.open_history)
        try:
            single, groups = history.entries(300)
        except Exception as exc:
            self._on_log("warning", f"history: {exc}")
            return
        for title, entries, n in (("Individual", single, 12), ("Combined", groups, 8)):
            if not entries:
                continue
            m.addSeparator()
            m.addAction(title).setEnabled(False)
            for e in entries[:n]:
                label = e.label if len(e.label) <= 60 else e.label[:57] + "…"
                times = len(e.cases)
                act = m.addAction(label.replace("&", "&&") + (f"  ({times} searches)" if times > 1 else ""))
                act.setToolTip(f"{e.kinds} · last searched {history.when(e.last)}")
                act.triggered.connect(lambda _=False, e=e: self._open_entry(e))

    def open_history(self):
        from panoptes.gui.history import HistoryDialog
        dlg = HistoryDialog(self)
        if not dlg.exec() or dlg.chosen is None:
            return
        if dlg.again:
            self._search_entry(dlg.chosen)
        elif isinstance(dlg.chosen, int):
            if not self._busy():
                self._open_case_id(dlg.chosen)
        else:
            self._open_entry(dlg.chosen)

    def _busy(self) -> bool:
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Panoptes", "A search is running.")
            return True
        return False

    def _open_entry(self, entry):
        """An entry of the history: its one search as it was saved, or all of them as one report."""
        from panoptes import history
        from panoptes.gui.history import HistoryDialog
        if self._busy():
            return
        if len(entry.cases) == 1 and HistoryDialog._whole(entry):
            self._open_case_id(entry.cases[0]["id"])
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            report = history.united(entry)
        finally:
            QApplication.restoreOverrideCursor()
        if report is None:
            return
        n = len(report.meta["united"])
        self._show_report(report, None, f"{entry.label}: {n} search{'es' * (n > 1)} united · {len(report.findings)} findings")

    def _search_entry(self, entry):
        if self._busy():
            return
        self.target.setText(" ; ".join(t.value for t in entry.targets))
        kind = entry.targets[0].kind
        self.kind.setCurrentText(kind if not entry.group and kind in KINDS else "auto")
        self.start_search()

    def resume_case(self):
        """Continue the opened case where its search stopped."""
        from panoptes.sources.base import apply_profile, options_from
        options = options_from(self.report.meta["journal"].get("options"))
        apply_profile(options, self.profile.currentText())
        options.time_limit = self._time_limit()
        self._dossier_live = True
        self.bridge = Bridge()
        for sig, slot in ((self.bridge.entity, self._on_entity), (self.bridge.finding, self._on_finding),
                          (self.bridge.progress, self._on_progress), (self.bridge.source_start, self._on_source_start),
                          (self.bridge.source_done, self._on_source_done), (self.bridge.log, self._on_log),
                          (self.bridge.snapshot, self._on_snapshot), (self.bridge.captcha, self._ask_captcha)):
            sig.connect(slot)
        self.worker = SearchWorker(list(self.report.targets), options, self.bridge, report=self.report, resume=True,
                                   case_id=self.case_id)
        self.worker.done.connect(self._on_done)
        self.search_btn.setEnabled(False)
        self.stop_btn.setVisible(True)
        self.started_at = time.time()
        self.timer.start(500)
        self._on_log("info", f"Continuing case #{self.case_id}")
        self.worker.start()

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Analyse an image or document", "",
                                              "Media & documents (*.jpg *.jpeg *.png *.tif *.tiff *.heic *.webp *.gif "
                                              "*.pdf *.docx *.xlsx *.pptx);;All files (*)")
        if path:
            self.target.setText(path)
            self.kind.setCurrentText("file")
            self.start_search()

    def _limit_note(self) -> str:
        limit = self.worker.engine.options.time_limit if self.worker else 0
        return f" of {limit / 60:.0f} min" if limit else ""

    def _tick(self):
        n = len(self.finding_items)
        now = time.time()
        for key, (since, progress) in self.running.items():
            row = self.activity_rows.get(key)
            if row is not None and self.activity.item(row, 3):
                self.activity.item(row, 3).setText(f"running · {_dur(now - since)}" + (f" · {progress}" if progress else ""))
        busy = sorted(self.running.items(), key=lambda kv: kv[1][0])[:3]
        still = ", ".join(f"{k[0]} ({_dur(now - v[0])})" for k, v in busy)
        state = "Searching" if self.worker and self.worker.isRunning() else "Finished"
        self.status_label.setText(f"{state} · {n} findings · {len(self.running)} sources running · "
                                  f"{_dur(now - self.started_at)}" + self._limit_note() + (f" · still working: {still}" if still else ""))

    # ---- event handlers
    def _on_entity(self, entity: Entity, depth: int, via):
        r = self.entities.rowCount()
        self.entities.insertRow(r)
        self.entities.setItem(r, 0, QTableWidgetItem(str(entity)))
        self.entities.setItem(r, 1, QTableWidgetItem(str(depth)))
        self.entities.setItem(r, 2, QTableWidgetItem(via or "search target"))
        self._entity_item(entity, depth, via)
        if depth:
            self._on_log("info", f"Pivot → {entity} (via {via})")

    def _entity_item(self, entity: Entity, depth: int = 0, via=None) -> QTreeWidgetItem:
        key = str(entity)
        item = self.entity_items.get(key)
        if item is None:
            item = QTreeWidgetItem([f"{'↳ ' if depth else '◉ '}{entity.value}", entity.kind, via or "", ""])
            f = item.font(0)
            f.setBold(True)
            f.setPointSize(f.pointSize() + 1)
            item.setFont(0, f)
            item.setForeground(0, QColor(ACCENT))
            item.setFirstColumnSpanned(False)
            self.tree.addTopLevelItem(item)      # after the Profile branch, which stays on top
            item.setExpanded(True)
            self.entity_items[key] = item
        return item

    def _category_item(self, entity: Entity, category: str) -> QTreeWidgetItem:
        key = (str(entity), category)
        item = self.category_items.get(key)
        if item is None:
            parent = self._entity_item(entity)
            item = QTreeWidgetItem([category, "", "", ""])
            item.setForeground(0, QColor(CATEGORY_COLORS.get(category, "#e6edf3")))
            f = item.font(0)
            f.setBold(True)
            item.setFont(0, f)
            # keep categories in a stable, meaningful order
            idx = sum(1 for i in range(parent.childCount())
                      if category_rank(parent.child(i).data(0, ROLE_FINDING + 1) or "") <= category_rank(category))
            item.setData(0, ROLE_FINDING + 1, category)
            parent.insertChild(idx, item)
            item.setExpanded(category not in ("subdomain", "lead", "url", "metadata", "lookalike", "software",
                                              "image-match", "darkweb", "geo", "activity"))
            self.category_items[key] = item
        return item

    def _on_finding(self, f: Finding, is_new: bool):
        key = f.key()
        item = self.finding_items.get(key)
        if item is None:
            cat = self._category_item(f.target, f.category)
            item = QTreeWidgetItem()
            item.setData(0, ROLE_FINDING, f)
            cat.addChild(item)
            self.finding_items[key] = item
            cat.setText(1, f"{cat.childCount()}")
            cat.setForeground(1, QColor("#8b949e"))
        conf = int(f.confidence * 100)
        item.setText(0, f.title)
        item.setText(1, display(f))
        item.setText(2, ", ".join(sorted(f.sources)))
        item.setText(3, f.confidence_label)
        item.setForeground(3, QColor("#8b949e" if f.is_check else "#3fb950" if conf >= 80 else "#e3b341" if conf >= 60 else "#f85149"))
        item.setForeground(2, QColor("#8b949e"))
        if f.url:
            item.setForeground(1, QColor("#58a6ff"))
        item.setToolTip(1, display(f) if f.category == "breach" else f.url or f.value)
        if f.category == "insight":
            sev = f.data.get("severity", "info")
            item.setForeground(0, QColor(SEV_COLORS.get(sev, "#8b949e")))
            item.setText(3, sev.upper())
            item.setForeground(3, QColor(SEV_COLORS.get(sev, "#8b949e")))
        elif f.category == "summary":
            item.setForeground(0, QColor(ACCENT))
        self._filter_item(item)

    def _activity_row(self, source: str, entity: Entity) -> int:
        key = (source, str(entity))
        if key not in self.activity_rows:
            r = self.activity.rowCount()
            self.activity.insertRow(r)
            self.activity.setItem(r, 0, QTableWidgetItem(source))
            self.activity.setItem(r, 1, QTableWidgetItem(str(entity)))
            bar = QProgressBar()
            bar.setRange(0, 0)
            bar.setFixedHeight(8)
            holder = QWidget()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(6, 0, 6, 0)
            lay.addWidget(bar)
            self.activity.setCellWidget(r, 2, holder)
            self.activity.setItem(r, 3, QTableWidgetItem("running"))
            self.activity_rows[key] = r
        return self.activity_rows[key]

    def _bar(self, row: int) -> QProgressBar:
        return self.activity.cellWidget(row, 2).findChild(QProgressBar)

    def _on_source_start(self, source, entity):
        self._activity_row(source, entity)
        self.running[(source, str(entity))] = (time.time(), "")

    def _on_progress(self, source, entity, done, total):
        bar = self._bar(self._activity_row(source, entity))
        bar.setRange(0, max(total, 1))
        bar.setValue(done)
        key = (source, str(entity))
        if key in self.running:
            self.running[key] = (self.running[key][0], f"{done}/{total}")

    def _on_source_done(self, source, entity, count, error):
        self.running.pop((source, str(entity)), None)
        r = self._activity_row(source, entity)
        bar = self._bar(r)
        bar.setRange(0, 1)
        bar.setValue(1)
        status = self.activity.item(r, 3)
        status.setText(f"error: {error}" if error else f"{count} findings")
        status.setForeground(QColor("#f85149" if error else "#3fb950" if count else "#8b949e"))

    def _ask_captcha(self, engine: str, box: dict):
        self._captcha_box = box
        self.captcha_text.setText(f"{engine} wants a captcha to keep searching (skipped in 60 s) ")
        self.captcha_bar.show()
        QTimer.singleShot(60_000, lambda b=box: self._answer_captcha(False, b))

    def _answer_captcha(self, yes: bool, box: dict | None = None):
        box = box or self._captcha_box
        if box is None or box["event"].is_set():
            return
        if yes and box.get("target"):
            self.right_tabs.setCurrentWidget(self.browser_tab)       # solve it right here, no window pops up
            self.browser_tab.show_target(box["target"])
        box["answer"] = yes
        box["event"].set()
        if box is self._captcha_box:
            self.captcha_bar.hide()
            self._captcha_box = None

    def _on_log(self, level: str, message: str):
        if level == "debug":
            return
        color = {"error": "ERROR", "warning": "WARN "}.get(level, "INFO ")
        self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')}  {color}  {message}")

    # ---- results interaction
    def _apply_filter(self):
        for items in self.profile_qitems.values():
            for q in items.values():
                self._filter_profile_item(q)
        for item in self.finding_items.values():
            self._filter_item(item)
        for cat in self.category_items.values():
            cat.setHidden(all(cat.child(i).isHidden() for i in range(cat.childCount())))

    def _filter_item(self, item: QTreeWidgetItem):
        f: Finding = item.data(0, ROLE_FINDING)
        if f is None:
            return
        text = self.filter.text().strip().lower()
        hide = f.confidence * 100 < self.min_conf.value() or (
            text and text not in f.title.lower() and text not in f.value.lower()
            and not any(text in s for s in f.sources))
        item.setHidden(bool(hide))

    def _selected_finding(self) -> Finding | None:
        items = self.tree.selectedItems()
        f = items[0].data(0, ROLE_FINDING) if items else None
        return f if isinstance(f, Finding) else None

    def _graph_selected(self, obj):
        if isinstance(obj, Finding):
            self._dossier_live = False
            item = self.finding_items.get(obj.key())
            if item:
                self.tree.blockSignals(True)
                self.tree.setCurrentItem(item)
                self.tree.blockSignals(False)
            self._render_details(obj, switch=False)

    def _go_to(self, obj):
        """The graph's card was clicked: to the item in the results, with its details open."""
        if isinstance(obj, Finding):
            item = self.finding_items.get(obj.key())
        else:
            item = self.entity_items.get(obj.key())
        if item is not None:
            up = item.parent()
            while up is not None:
                up.setExpanded(True)
                up = up.parent()
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(item)
            self.tree.blockSignals(False)
            self.tree.scrollToItem(item, QAbstractItemView.PositionAtCenter)
            self.tree.setFocus()
        if isinstance(obj, Finding):
            self._dossier_live = False
            self._render_details(obj)

    def _images_for(self, f: Finding) -> list[str]:
        urls = []
        if f.category in ("image", "face") and (f.url or f.value or "").startswith("http"):
            urls.append(f.url or f.value)
        for k in ("thumbnail", "avatar", "image"):
            v = f.data.get(k)
            if isinstance(v, str) and v.startswith("http"):
                urls.append(v)
        # The uploaded image is shown only for findings *about* it - a match shows the matched picture instead.
        if (f.category not in ("image-match", "web", "news", "lead") and f.target.kind == "file"
                and f.target.value.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
                                                                   ".tif", ".tiff"))):
            urls.append(f.target.value)
        for p in f.data.get("places", []) if isinstance(f.data.get("places"), list) else []:
            for g in self.finding_items.values():
                gf = g.data(0, ROLE_FINDING)
                if gf.url == p and gf.data.get("avatar"):
                    urls.append(gf.data["avatar"])
        return list(dict.fromkeys(urls))[:6]

    def _image_html(self, urls: list[str]) -> str:
        out = []
        for u in urls:
            img = self._fetch_image(u)
            if img:
                self.details.document().addResource(3, QUrl(u), img)  # 3 = QTextDocument.ImageResource
                w = min(360, img.width())
                out.append(f'<a href="panoptes://image?u={quote(u, safe="")}"><img src="{html.escape(u)}" width="{w}" style="margin:4px"></a>')
            elif img is None:
                out.append('<span style="color:#8b949e">loading image…</span>')
        return " ".join(out)

    def _image_loaded(self, reply):
        from PySide6.QtGui import QImage
        u = reply.request().url().toString()
        img = QImage()
        ok = reply.error() == reply.NetworkError.NoError and img.loadFromData(reply.readAll())
        self.images[u] = img if ok else False
        reply.deleteLater()
        if ok and getattr(self, "lightbox", None) is not None and self.lightbox.isVisible() and self.lightbox.url == u:
            self.lightbox.set_image(img)
        if ok and not self._redraw.isActive():
            self._redraw.start(400)
        if isinstance(self._detail_obj, Finding) and u in self._images_for(self._detail_obj):
            self._render_details(self._detail_obj, switch=False)
        elif hasattr(self._detail_obj, "findings") and any(u in self._images_for(f) for f in self._detail_obj.findings[:8]):
            self._render_profile_item(self._detail_obj, switch=False)

    def _show_details(self):
        items = self.tree.selectedItems()
        pitem = items[0].data(0, ROLE_PROFILE) if items else None
        if pitem is not None:
            if hasattr(pitem, "value"):
                self._dossier_live = False
                self._render_profile_item(pitem)
            elif self.last_profile is not None:          # the Profile root or a section: show the dossier
                self._dossier_live = True
                self._render_dossier(self.last_profile)
                self.right_tabs.setCurrentWidget(self.overview)
            return
        f = self._selected_finding()
        if not f:
            if items and items[0].parent() is None and self.report:
                self._dossier_live = True
                self._render_overview(self.report)
                self.right_tabs.setCurrentWidget(self.overview)
            return
        self._dossier_live = False
        self._render_details(f)

    def _render_details(self, f: Finding, switch: bool = True):
        self._detail_obj = f
        if switch:
            self.right_tabs.setCurrentWidget(self.details)
        e = html.escape
        images = self._image_html(self._images_for(f))
        who = getattr(self.last_profile, "people", None)
        theirs = who.of(f) if who is not None and f.category in ("account", "alt-account", "profile", "location", "image", "email", "phone") else None
        own = f" that the page shows this, {theirs:.0%} that the page is theirs" if theirs is not None else ""
        value = f'<a href="{e(f.url)}">{e(f.value)}</a>' if f.url else e(f.value)
        if f.category == "breach" and f.data.get("summary"):
            value += f"<br>{e(f.data['summary'])}"
            if f.data.get("about"):
                value += f"<br><span style='color:#8b949e'>{e(f.data['about'])}</span>"
        pivots = "".join(
            f'<li><a href="panoptes://search?kind={quote(p.kind)}&value={quote(p.value)}">Search {e(p.kind)}: '
            f'<b>{e(p.value)}</b></a></li>' for p in f.pivots)
        shown = {k: v for k, v in f.data.items() if f.category != "breach" or k not in ("documented", "about", "summary")}
        data = json.dumps(shown, indent=2, ensure_ascii=False, default=str) if shown else ""
        self.details.setHtml(f"""
        <div style="font-family:{FONTS};color:#e6edf3">
        <div style="color:{CATEGORY_COLORS.get(f.category, ACCENT)};text-transform:uppercase;font-size:11px">{e(f.category)}</div>
        <h2 style="margin:4px 0">{e(f.title)}</h2>
        <p style="font-size:14px;word-wrap:break-word">{value}</p>
        {f'<p>{images}</p>' if images else ''}
        <table cellpadding="4">
        <tr><td style="color:#8b949e">Target</td><td>{e(str(f.target))}</td></tr>
        <tr><td style="color:#8b949e">Confidence</td><td>{f.confidence_label}{own}</td></tr>
        <tr><td style="color:#8b949e">Independent evidence</td><td>{f.independent}</td></tr>
        <tr><td style="color:#8b949e">Confirmed by</td><td>{e(', '.join(sorted(f.sources)))}</td></tr>
        </table>
        {f'<h4 style="color:{ACCENT}">Pivot from here</h4><ul>{pivots}</ul>' if pivots else ''}
        {f'<h4 style="color:#8b949e">Details</h4><pre style="color:#c9d1d9">{e(data)}</pre>' if data else ''}
        </div>""")

    def _welcome_html(self) -> str:
        cats = "".join(f"<li><b>{k}</b> - {', '.join(s.name for s in SOURCES if k in s.kinds)}</li>" for k in KINDS)
        return f"""<div style="font-family:{FONTS};color:#e6edf3">
        <h2 style="color:{ACCENT}">◉ The all-seeing eye</h2>
        <p>Type anything - a username, email, phone, domain, IP, crypto wallet, profile URL, file path or a full name.
        For a deep dive, use <b>Full investigation…</b> and fill in everything you know.
        Panoptes detects what it is, runs every relevant source at once, merges duplicates, and follows
        what it discovers (emails → accounts → domains → IPs) up to the chosen depth.</p>
        <h4 style="color:#8b949e">Sources by target type</h4><ul>{cats}</ul>
        {self._key_hint()}
        <p style="color:#8b949e">Double-click a result to open it · right-click to pivot or copy.</p></div>"""

    def _key_hint(self) -> str:
        from panoptes import browser
        from panoptes.search import has_key
        cfg = Config.load()
        if has_key(cfg):
            return ""
        if browser.available(cfg):
            return (f"<p style='border-left:3px solid {ACCENT};padding-left:8px'><b>Local search is on:</b> web and "
                    "social-profile searches run through the browser on this computer - no API key or monthly limit. "
                    "A burner Facebook / LinkedIn login (Tools ▸ Settings ▸ Logins &amp; sessions) adds people search "
                    "by name.</p>")
        return (f"<p style='border-left:3px solid {ACCENT};padding-left:8px'><b>Tip:</b> search engines block automated "
                "queries. Get the <b>Panoptes browser</b> (Tools ▸ Components, about 200 MB) so Panoptes can search "
                "the web itself - no key, no monthly limit - or add a free <b>Brave Search</b> key "
                "(Tools ▸ Settings ▸ API keys).</p>")

    def _open_item(self, item: QTreeWidgetItem, _col: int):
        f = item.data(0, ROLE_FINDING) or item.data(0, ROLE_PROFILE)
        url = getattr(f, "url", None)
        # an account card's fact row (avatar, website...) opens its own link
        is_fact = item.parent() is not None and item.parent().data(0, ROLE_PROFILE) is f
        if is_fact and item.text(1).startswith("http"):
            url = item.text(1)
        if url:
            self.open_url(url)

    def open_url(self, url: str, where: str = ""):
        """Open a link: in Panoptes' Browser tab or the default browser, as Settings says (or as asked)."""
        from panoptes.config import Config
        where = where or (Config.load().get("open_links") or "panoptes")
        if where == "panoptes" and url.startswith(("http://", "https://")):
            self.right_tabs.setCurrentWidget(self.browser_tab)
            self.browser_tab.open(url)
        else:
            QDesktopServices.openUrl(QUrl(url))

    def open_settings(self, tab: str | None = None):
        dlg = SettingsDialog(self)
        if tab:
            for i in range(dlg.tabs.count()):
                if dlg.tabs.tabText(i).replace("&&", "&") == tab:
                    dlg.tabs.setCurrentIndex(i)
        if dlg.exec():
            self._refresh_sources()

    def _tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        f = item.data(0, ROLE_FINDING) if item else None
        pitem = item.data(0, ROLE_PROFILE) if item else None
        if f is None and hasattr(pitem, "findings"):
            f = pitem                         # a profile item acts like a finding with merged pivots
        if f is None:
            return
        menu = QMenu(self)
        if f.url:
            menu.addAction("Open in Panoptes browser", lambda: self.open_url(f.url, "panoptes"))
            menu.addAction("Open in your default browser", lambda: self.open_url(f.url, "system"))
            menu.addAction("Copy link", lambda: QGuiApplication.clipboard().setText(f.url))
        behind = [x for x in (f.findings if f is pitem else [f]) if x.kind not in ("check", "conclusion")]
        if self.report is not None and behind and not (self.worker and self.worker.isRunning()):
            menu.addAction("This is right", lambda: self._set_verdict(behind, "right"))
            menu.addAction("This is wrong / someone else", lambda: self._set_verdict(behind, "wrong"))
            if any(x.data.get("verdict") for x in behind):
                menu.addAction("Remove my verdict", lambda: self._set_verdict(behind, None))
        menu.addAction("Copy value", lambda: QGuiApplication.clipboard().setText(f.value))
        from panoptes.sources import sources_for
        if f is pitem:
            pivs = list(dict.fromkeys(p for x in pitem.findings for p in x.pivots))
        else:
            pivs = list(f.pivots)
        try:
            targets = pivs or [parse_target(f.value)]
        except ValueError:
            targets = []
        for p in targets[:4]:
            menu.addAction(f"Search {p.kind}: {p.value[:40]} (add to this case)", lambda p=p: self.extend_case([p]))
            sub = menu.addMenu(f"Run transform on {p.value[:30]}")
            for src in sources_for(p.kind):
                sub.addAction(src.name, lambda p=p, s=src.name: self.extend_case([p], only={s}))
            menu.addAction(f"New search for {p.value[:40]}", lambda p=p: self._search_entity(p))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _set_verdict(self, findings: list[Finding], verdict: str | None):
        """Your own verdict on an item: kept with the case, and measured by `panoptes calibration`."""
        from panoptes.calibration import mark
        mark(self.report, findings, verdict)
        self._case_changed()

    def extend_case(self, entities: list[Entity], only: set[str] | None = None):
        """Maltego-style: run a search (or a single transform) on an entity and merge it into the open case."""
        if self.worker and self.worker.isRunning():
            self.pending.append((entities, only))
            self._on_log("info", f"Queued: {', '.join(map(str, entities))} - runs when the current search finishes")
            return
        if self.report is None:
            self._search_entity(entities[0])
            return
        options = SearchOptions(depth=0 if only else 1, scope=self.scope.currentText(), nsfw=self.nsfw.isChecked(),
                                verify=self.verify.isChecked())
        for key, act in self.cap_actions.items():
            setattr(options, key, act.isChecked())
        options.include = only or {n for n, a in self.source_actions.items() if a.isChecked() and a.isEnabled()}
        from panoptes.sources.base import apply_profile
        apply_profile(options, self.profile.currentText())
        self.bridge = Bridge()
        for sig, slot in ((self.bridge.entity, self._on_entity), (self.bridge.finding, self._on_finding),
                          (self.bridge.progress, self._on_progress), (self.bridge.source_start, self._on_source_start),
                          (self.bridge.source_done, self._on_source_done), (self.bridge.log, self._on_log),
                          (self.bridge.snapshot, self._on_snapshot)):
            sig.connect(slot)
        label = f"transform {', '.join(only)}" if only else "manual pivot"
        self.worker = SearchWorker(entities, options, self.bridge, report=self.report, via=f"{label} → {label}",
                                   case_id=self.case_id if getattr(self, "case_report", None) is self.report else None)
        self.worker.done.connect(self._on_done)
        self.search_btn.setEnabled(False)
        self.stop_btn.setVisible(True)
        self.started_at = time.time()
        self.timer.start(500)
        self._on_log("info", f"Extending case with {label}: {', '.join(map(str, entities))}")
        self.worker.start()

    def _on_link(self, url: QUrl):
        if url.scheme() == "panoptes":
            q = parse_qs(urlparse(url.toString(QUrl.FullyEncoded)).query)
            if url.host() == "image":
                self.show_picture(q["u"][0], (q.get("c") or [""])[0])
                return
            if url.host() in ("unfold", "fold"):
                (self._opened_sections.add if url.host() == "unfold" else self._opened_sections.discard)(q["section"][0])
                self._render_dossier(self.last_profile)
                return
            if url.host() == "person":
                self._answer_person(q["key"][0], q["answer"][0])
                return
            self.extend_case([Entity(q["kind"][0], q["value"][0])])
        else:
            self.open_url(url.toString())

    def _search_entity(self, entity: Entity):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Panoptes", "A search is already running.")
            return
        self.target.setText(entity.value)
        self.kind.setCurrentText(entity.kind if entity.kind in KINDS else "auto")
        self.start_search()

    # ---- tools
    def export(self, ext: str):
        if not self.report or not self.report.findings:
            QMessageBox.information(self, "Panoptes", "Run a search first.")
            return
        name = "panoptes_" + "_".join(t.value for t in self.report.targets)[:60]
        name = "".join(c if c.isalnum() or c in "._-@" else "_" for c in name)
        label = "STIX 2.1 bundle" if ext == "stix.json" else ext.upper()
        path, _ = QFileDialog.getSaveFileName(self, "Export report", f"{name}.{ext}", f"{label} (*.{ext})")
        if path:
            out = export(self.report, path)
            self.status_label.setText(f"Report saved: {out}")
            if ext == "html":
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def update_databases(self):
        if self.update_worker and self.update_worker.isRunning():
            return
        self.update_worker = UpdateWorker()
        self.update_worker.message.connect(lambda m: (self._on_log("info", m), self.status_label.setText(m)))
        self.update_worker.done.connect(self._update_done)
        self.status_label.setText("Updating site databases…")
        self.update_worker.start()

    def _update_done(self, result):
        if isinstance(result, Exception):
            QMessageBox.warning(self, "Update failed", str(result))
            return
        counts, stats = result
        rows = "".join(f"<tr><td>{db}</td><td align=right>{n}</td></tr>" for db, n in counts.items())
        merged = "".join(f"<tr><td>{s}</td><td align=right>{v['sites']}</td><td align=right>{v['multi_source']}</td></tr>"
                         for s, v in stats.items())
        QMessageBox.information(self, "Site databases updated",
                                f"<b>Raw databases</b><table>{rows}</table><br><b>Merged catalog</b>"
                                f"<table><tr><th>Scope</th><th>Sites</th><th>In 2+ DBs</th></tr>{merged}</table>")
        self.status_label.setText("Site databases updated")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "lightbox", None) is not None and self.lightbox.isVisible():
            self.lightbox.setGeometry(self.rect())

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(5000)
        self.browser_tab.shutdown()
        super().closeEvent(event)


def main(targets: list[str] | None = None):
    if targets is None:
        targets = sys.argv[1:]
    from panoptes.gui import osintegration
    osintegration.set_process_app_id()          # before any window: the taskbar groups by this id
    app = QApplication.instance() or QApplication(sys.argv)
    osintegration.integrate(app)
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in ((QPalette.Window, "#0d1117"), (QPalette.Base, "#161b22"), (QPalette.Text, "#e6edf3"),
                        (QPalette.WindowText, "#e6edf3"), (QPalette.Button, "#21262d"), (QPalette.ButtonText, "#e6edf3"),
                        (QPalette.Highlight, "#1f6feb"), (QPalette.ToolTipBase, "#161b22"), (QPalette.ToolTipText, "#e6edf3"),
                        (QPalette.Link, "#58a6ff")):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)
    win = MainWindow()
    osintegration.integrate_window(win)         # taskbar icon + identity before the button appears
    win.show()
    if targets:
        win.target.setText(" ; ".join(targets))
        win.start_search()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
