"""Interactive link-analysis graph (Maltego-style) for the desktop app.

Nodes are entities (searched things) and findings; edges show how each was found. Click to inspect, double-click to
open/search, right-click for transforms that extend the current case.

Arranging the nodes happens in a thread of its own and drawing in one widget, so the window never waits for either.
"""
from __future__ import annotations

import math
import random
import threading

from PySide6.QtCore import QEvent, QLineF, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QPainter, QPen, QPixmap, QStaticText
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSpinBox, QToolButton, QToolTip,
                               QVBoxLayout, QWidget)

from panoptes.models import Entity, Report

ACCENT = "#d4a017"
HINT = ("scroll to zoom · drag the background to pan · click a dot to see what it is · double-click to open/search · "
        "right-click for transforms")
COLORS = {"username": "#3fb950", "email": "#d2a8ff", "domain": "#79c0ff", "ip": "#e3b341", "phone": "#58a6ff",
          "name": "#ffa657", "crypto": "#f778ba", "file": "#a5d6ff", "company": "#79c0ff", "location": "#e3b341",
          "onion": "#bc8cff", "bssid": "#e3b341", "account": "#2ea043", "alt-account": "#56d364", "breach": "#f85149",
          "profile": "#58a6ff", "alias": "#ffa657", "relationship": "#d2a8ff", "associate": "#79c0ff",
          "image-link": "#ffa657", "face-match": "#ff7b72", "image-match": "#a5d6ff", "web": "#8b949e", "news": "#8b949e",
          "record": "#d2a8ff", "threat": "#f85149", "darkweb": "#bc8cff", "subdomain": "#6e7681", "summary": ACCENT,
          "insight": "#f85149", "lookalike": "#f0883e", "related-domain": "#79c0ff", "wallet": "#f778ba", "geo": "#e3b341",
          "hash": "#a5d6ff", "cve": "#f85149", "asn": "#e3b341", "vin": "#7ee787", "plate": "#7ee787",
          "aircraft": "#7ee787", "flight": "#7ee787", "ship": "#7ee787", "vehicle": "#7ee787",
          "link": "#79c0ff", "tracker": "#e3b341", "iban": "#f778ba", "id-number": "#ffa657"}
DEFAULT_CATS = {"account", "alt-account", "email", "alias", "profile", "location", "breach", "relationship", "associate",
                "image-link", "face-match", "threat", "darkweb", "related-domain", "wallet", "phone", "record", "news", "vehicle"}
ALL_CATS = sorted(set(COLORS) - {"username", "domain", "ip", "name", "crypto", "file", "company", "onion", "bssid",
                              "hash", "cve", "asn", "vin", "plate", "aircraft", "flight", "ship",
                              "link", "tracker", "iban", "id-number"}
                  | {"web", "subdomain", "lookalike", "image-match", "geo"})


def build_graph(report: Report, categories: set[str], max_nodes: int) -> tuple[list[dict], list[tuple[str, str, str]]]:
    nodes: dict[str, dict] = {}
    edges: list[tuple[str, str, str]] = []
    roots = [e for e, d, _ in report.entities.values() if d == 0]
    if len(roots) >= 2:
        # Several starting points describe one subject: tie them to a single hub so the picture reads as one person.
        nodes["subject"] = {"id": "subject", "label": report.meta.get("case") or "subject", "group": "summary",
                            "entity": None, "finding": None, "hub": True, "subject": True}
        edges += [("subject", str(e), "") for e in roots]
    for ent, depth, via in report.entities.values():
        nodes[str(ent)] = {"id": str(ent), "label": ent.value if ent.kind != "file" else ent.value.replace("\\", "/").split("/")[-1],
                           "group": ent.kind, "entity": ent, "finding": None}
    for ent, depth, via in report.entities.values():
        if via:
            src = via.split(" → ")[0]
            if src in nodes:
                edges.append((src, str(ent), via.split(" → ", 1)[-1]))
    budget = max_nodes - len(nodes)
    ranked = sorted((f for f in report.findings.values() if f.category in categories and f.category not in ("summary", "insight")),
                    key=lambda f: (-f.confidence, f.category))
    per_target: dict[tuple, int] = {}
    for f in ranked:
        if budget <= 0:
            break
        piv = next((p for p in f.pivots if str(p) in nodes), None)
        if piv is not None:  # the pivot is already a node: draw an edge with the finding as label
            edges.append((str(f.target), str(piv), f.title))
            continue
        k = (str(f.target), f.category)
        if per_target.get(k, 0) >= 60:
            continue
        per_target[k] = per_target.get(k, 0) + 1
        nid = f"f:{hash(f.key())}"
        label = f.title if f.category in ("account", "breach") else f.value
        nodes[nid] = {"id": nid, "label": label[:42], "group": f.category, "entity": None, "finding": f}
        edges.append((f"hub:{k[0]}:{k[1]}", nid, ""))
        budget -= 1
    # Category hubs (entity -> "account (82)" -> accounts) keep big result sets readable.
    for (target, cat), n in per_target.items():
        hid = f"hub:{target}:{cat}"
        nodes[hid] = {"id": hid, "label": f"{cat} ({n})", "group": cat, "entity": None, "finding": None, "hub": True}
        edges.append((target, hid, cat))
    edges = [e for e in edges if e[0] in nodes and e[1] in nodes]
    return list(nodes.values()), edges


REACH = 260.0       # nodes further apart than this barely push each other; without it big graphs turn into a hollow ring


def _seed(n: int, edges, lengths, rng):
    """A first arrangement that follows the links: every node starts around the one it hangs from, so the forces only
    have to loosen it up instead of untangling a random heap."""
    import numpy as np
    nbrs: list[list[int]] = [[] for _ in range(n)]
    for k, (a, b) in enumerate(edges):
        nbrs[a].append((b, lengths[k]))
        nbrs[b].append((a, lengths[k]))
    pos, placed = np.zeros((n, 2)), [False] * n
    for root in sorted(range(n), key=lambda i: -len(nbrs[i])):
        if placed[root]:
            continue
        placed[root] = True
        pos[root] = rng.normal(0, 200, 2) if any(placed[:root]) else (0, 0)
        queue = [(root, 0.0, 2 * math.pi)]                      # node, the direction it faces, how wide it may spread
        for node, facing, width in queue:
            kids = [(j, d) for j, d in nbrs[node] if not placed[j]]
            kids = list(dict(kids).items())
            for k, (j, d) in enumerate(kids):
                placed[j] = True
                angle = facing + width * ((k + 0.5) / len(kids) - 0.5)
                far = d * (1 + (k % 3) * 0.35) * max(1.0, len(kids) / 24)
                pos[j] = pos[node] + far * np.array([math.cos(angle), math.sin(angle)])
                queue.append((j, angle, math.pi * 1.2))
    return pos + rng.normal(0, 1.5, (n, 2))


def layout(n: int, edges: list[tuple[int, int]], entity_mask: list[bool], iterations: int = 220,
           hub_mask: list[bool] | None = None, init=None, temp: float = 40.0, mobility=None):
    """Force-directed layout: nodes push each other away, links pull together. Written as matrix products, so a
    thousand nodes take a second or two, off the window's thread.

    `init` warm-starts from previous positions (a live graph that grows instead of re-shuffling)."""
    import numpy as np
    rng = np.random.default_rng(7)
    ei = np.array(edges, dtype=int).reshape(-1, 2)
    ent = np.array(entity_mask, dtype=bool)
    hub = np.array(hub_mask, dtype=bool) if hub_mask is not None else np.zeros(n, bool)
    lengths = (np.where(ent[ei[:, 0]] & ent[ei[:, 1]], 260.0, np.where(hub[ei[:, 1]], 150.0, 55.0))
               if len(ei) else np.array([]))
    pos = _seed(n, edges, lengths, rng) if init is None else np.array(init, dtype=float).reshape(n, 2)
    if n == 1:
        return pos
    charge = np.where(ent | hub, 1.0, 0.35)
    push = 2600.0 * np.outer(charge, charge)
    mob = np.ones(n) if mobility is None else np.array(mobility, dtype=float)
    gap, force = np.empty((n, n)), np.empty((n, n))
    a, b = ei[:, 0], ei[:, 1]
    for _ in range(iterations):
        sq = (pos * pos).sum(1)
        np.matmul(pos, pos.T, out=gap)
        gap *= -2.0
        gap += sq[:, None]
        gap += sq[None, :]
        np.maximum(gap, 0.0, out=gap)
        gap += 0.01                                             # squared distance between every two nodes
        np.divide(push, gap, out=force)
        gap *= 1 / REACH ** 2
        gap += 1.0
        force /= gap                                            # fades with distance: see REACH
        disp = pos * force.sum(1)[:, None] - force @ pos
        if len(ei):
            vec = pos[b] - pos[a]
            dist = np.sqrt((vec ** 2).sum(1)) + 0.01
            pull = ((dist - lengths) * 0.05 / dist)[:, None] * vec
            for axis in (0, 1):
                disp[:, axis] += np.bincount(a, pull[:, axis], n) - np.bincount(b, pull[:, axis], n)
        disp -= pos * 0.004
        length = np.sqrt((disp ** 2).sum(1)) + 1e-9
        step = np.minimum(length, temp) * mob
        pos += disp / length[:, None] * step[:, None]
        if step.max() < 0.4:
            break                                               # it has settled
        temp = max(2.0, temp * 0.985)
    return pos


def _radius(d: dict) -> int:
    return 20 if d.get("subject") else 16 if d["entity"] else 11 if d.get("hub") else 7


def _tip(d: dict) -> str:
    f = d["finding"]
    if f is None:
        return f"{d['group']}: {d['label']}"
    return f"{f.category} · {f.title}\n{f.value[:200]}\nconfidence {int(f.confidence * 100)}% · {', '.join(sorted(f.sources))}"


class GraphCanvas(QWidget):
    """Draws the whole graph itself. One widget and a few arrays instead of an object per dot, line and label, so
    panning and zooming stay smooth with thousands of nodes."""
    picked = Signal(object)             # node dict, or None when the background was clicked
    opened = Signal(object)             # node dict
    menu_at = Signal(object, object)    # node dict, QPoint
    touched = Signal()

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMinimumSize(200, 160)
        self.scale_, self.offset = 1.0, QPointF(0, 0)
        self.selected: str | None = None
        self.found: set[str] | None = None          # ids matching the highlight box; None when it's empty
        self._drag = self._pressed = None
        self._dots: dict[tuple, QPixmap] = {}
        self._texts: dict[tuple, QStaticText] = {}
        self.set_graph([], [], [])

    # ---- data
    def set_graph(self, nodes: list[dict], edges: list[tuple[int, int, str]], pos):
        import numpy as np
        self.nodes, self.edges = nodes, edges
        self.pos = np.array(pos, dtype=float).reshape(len(nodes), 2)
        self.index = {d["id"]: i for i, d in enumerate(nodes)}
        self.radius = np.array([_radius(d) for d in nodes], dtype=float)
        self.ends = np.array([(a, b) for a, b, _ in edges], dtype=int).reshape(-1, 2)
        self.main = [bool(d["entity"] or d.get("hub")) for d in nodes]
        if self.selected not in self.index:
            self.selected = None
        self._relight()

    def _relight(self):
        """Which nodes and links are bright: all, or what is selected or highlighted."""
        n = len(self.nodes)
        lit = [True] * n
        if self.selected is not None:
            i = self.index[self.selected]
            lit = [False] * n
            lit[i] = True
            for a, b in self.ends:
                if i in (a, b):
                    lit[a] = lit[b] = True
        elif self.found is not None:
            lit = [d["id"] in self.found for d in self.nodes]
        self.lit = lit
        self._lines: tuple[list, list] = ([], [])
        for a, b in self.ends:
            (ax, ay), (bx, by) = self.pos[a], self.pos[b]
            on = lit[a] and lit[b] if self.selected is None else self.index[self.selected] in (a, b)
            self._lines[0 if on else 1].append(QLineF(ax, ay, bx, by))
        self.update()

    def select(self, node_id: str | None):
        self.selected = node_id if node_id in self.index else None
        self._relight()

    def highlight(self, ids: set[str] | None):
        self.found = ids
        self._relight()

    def neighbours(self, node_id: str) -> int:
        i = self.index.get(node_id)
        return len({int(b if a == i else a) for a, b in self.ends if i in (a, b)})

    # ---- view
    def fit(self):
        if len(self.nodes):
            (x0, y0), (x1, y1) = self.pos.min(0) - 60, self.pos.max(0) + 60
            self.scale_ = min(self.width() / max(x1 - x0, 1), self.height() / max(y1 - y0, 1), 2.0)
            self.offset = QPointF(self.width() / 2 - (x0 + x1) / 2 * self.scale_, self.height() / 2 - (y0 + y1) / 2 * self.scale_)
        self.update()

    def zoom(self, factor: float, at: QPointF):
        new = max(0.02, min(12.0, self.scale_ * factor))
        self.offset = at - (at - self.offset) * (new / self.scale_)
        self.scale_ = new
        self.update()

    def _screen(self):
        return self.pos * self.scale_ + (self.offset.x(), self.offset.y())

    def node_at(self, p) -> dict | None:
        if not self.nodes:
            return None
        d = self._screen() - (p.x(), p.y())
        dist = (d ** 2).sum(1) ** 0.5 - self.radius
        i = int(dist.argmin())
        return self.nodes[i] if dist[i] <= 3 else None

    def edge_at(self, p) -> str:
        """The label of the link under the pointer."""
        if not len(self.ends):
            return ""
        s = self._screen()
        a, b = s[self.ends[:, 0]], s[self.ends[:, 1]]
        v, w = b - a, (p.x(), p.y()) - a
        t = ((v * w).sum(1) / ((v ** 2).sum(1) + 1e-9)).clip(0, 1)
        dist = ((a + v * t[:, None] - (p.x(), p.y())) ** 2).sum(1)
        i = int(dist.argmin())
        return self.edges[i][2] if dist[i] < 25 else ""

    # ---- drawing
    def _dot(self, d: dict, big: bool) -> QPixmap:
        r = _radius(d) * (1.8 if big else 1)
        ring = bool(d["entity"] or d.get("subject"))
        key = (d["group"], r, ring, self.devicePixelRatioF())
        if key not in self._dots:
            size = int(2 * r + 6)
            pm = QPixmap(int(size * key[3]), int(size * key[3]))
            pm.setDevicePixelRatio(key[3])
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            q.setBrush(QColor(COLORS.get(d["group"], "#8b949e")))
            q.setPen(QPen(QColor(ACCENT), 2.5) if ring else Qt.NoPen)
            q.drawEllipse(QPointF(size / 2, size / 2), r, r)
            q.end()
            self._dots[key] = pm
        return self._dots[key]

    def _font(self, d: dict) -> QFont:
        font = QFont()
        font.setPointSize(11 if d["entity"] else 9 if d.get("hub") else 7)
        font.setBold(bool(d["entity"] or d.get("hub")))
        return font

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d1117"))
        if not self.nodes:
            return
        p.save()
        p.translate(self.offset)
        p.scale(self.scale_, self.scale_)
        p.setRenderHint(QPainter.Antialiasing, len(self.ends) < 1500)
        for lines, color in ((self._lines[1], "#1b2027"), (self._lines[0], "#30363d" if self.selected is None else "#6e7681")):
            if lines:
                pen = QPen(QColor(color), 1)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawLines(lines)
        p.restore()
        screen, w, h = self._screen(), self.width(), self.height()
        zoomed = self.scale_ > 0.9
        fonts = {k: self._font(v) for k, v in ((0, {"entity": None}), (1, {"entity": None, "hub": True}), (2, {"entity": True}))}
        # findings first, then the groups and targets they belong to, so those stay on top
        for main in (False, True):
            for i, d in enumerate(self.nodes):
                if self.main[i] is not main:
                    continue
                x, y = screen[i]
                if not (-400 < x < w + 40 and -40 < y < h + 40):
                    continue
                big = self.found is not None and d["id"] in self.found
                p.setOpacity(1.0 if self.lit[i] else 0.25)
                dot = self._dot(d, big)
                half = dot.width() / dot.devicePixelRatio() / 2
                p.drawPixmap(QPointF(x - half, y - half), dot)
                if main or zoomed or big or (self.selected is not None and self.lit[i] and self.neighbours_few):
                    kind = 2 if d["entity"] else 1 if d.get("hub") else 0
                    key = (d["label"], kind)
                    text = self._texts.get(key)
                    if text is None:
                        text = self._texts[key] = QStaticText(d["label"])
                        text.setTextFormat(Qt.PlainText)
                        text.prepare(font=fonts[kind])
                    p.setFont(fonts[kind])
                    p.setPen(QColor("#e6edf3" if d["entity"] else "#9da7b3"))
                    p.drawStaticText(QPointF(x + self.radius[i] + 4, y - 8), text)
        if len(self._texts) > 6000:
            self._texts.clear()

    @property
    def neighbours_few(self) -> bool:
        return sum(self.lit) <= 40

    # ---- mouse
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.touched.emit()
            self._pressed = e.position()
            self._drag = None if self.node_at(e.position()) else e.position() - self.offset
            if self._drag is not None:
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.offset = e.position() - self._drag
            self.update()
        elif not e.buttons():
            self.setCursor(Qt.PointingHandCursor if self.node_at(e.position()) else Qt.OpenHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._pressed is None:
            return
        moved = (e.position() - self._pressed).manhattanLength() > 4
        self._drag = self._pressed = None
        self.setCursor(Qt.OpenHandCursor)
        if not moved:
            node = self.node_at(e.position())
            self.select(node["id"] if node else None)
            self.picked.emit(node)

    def mouseDoubleClickEvent(self, e):
        node = self.node_at(e.position())
        if node:
            self.opened.emit(node)

    def contextMenuEvent(self, e):
        node = self.node_at(e.pos())
        if node:
            self.menu_at.emit(node, e.globalPos())

    def wheelEvent(self, e):
        self.touched.emit()
        self.zoom(1.18 if e.angleDelta().y() > 0 else 1 / 1.18, e.position())

    def event(self, e):
        if e.type() == QEvent.ToolTip:
            node = self.node_at(e.pos())
            text = _tip(node) if node else self.edge_at(e.pos())
            QToolTip.showText(e.globalPos(), text, self) if text else QToolTip.hideText()
            return True
        return super().event(e)


class GraphPanel(QWidget):
    node_selected = Signal(object)          # Finding or Entity
    search_entity = Signal(object)          # Entity -> extend the case with a full search
    run_transform = Signal(object, str)     # (Entity, source name) -> single transform
    open_url = Signal(str, str)             # (url, "" | "panoptes" | "system")
    show_item = Signal(object)              # the card was clicked: Finding or Entity to go to
    _arranged = Signal(object)              # a finished layout, from its thread
    SMALL = 120                             # up to here a layout is quick enough to do at once

    def __init__(self, sources_for_kind):
        super().__init__()
        self.sources_for_kind = sources_for_kind
        self.report: Report | None = None
        self.categories = set(DEFAULT_CATS)
        self._pos: dict[str, tuple[float, float]] = {}    # node id -> last position (live graphs grow in place)
        self._user_view = False                           # the user zoomed/panned: stop auto-fitting
        self._hidden: set[str] = set()
        self._working = False                             # a layout is running in its thread
        self._again = False                               # something changed meanwhile: draw once more after it
        self._arranged.connect(self._show)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        cats = QToolButton()
        cats.setText("Show ▾")
        cats.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self)
        for c in ALL_CATS:
            act = QAction(c, menu, checkable=True)
            act.setChecked(c in self.categories)
            act.toggled.connect(lambda on, c=c: (self.categories.add(c) if on else self.categories.discard(c), self.refresh()))
            menu.addAction(act)
        cats.setMenu(menu)
        bar.addWidget(cats)
        bar.addWidget(QLabel("Max nodes"))
        self.max_nodes = QSpinBox()
        self.max_nodes.setRange(20, 3000)
        self.max_nodes.setValue(350)
        self.max_nodes.setSingleStep(50)
        self.max_nodes.editingFinished.connect(self.refresh)
        bar.addWidget(self.max_nodes)
        self.find = QLineEdit()
        self.find.setPlaceholderText("highlight…")
        self.find.textChanged.connect(self._highlight)
        bar.addWidget(self.find, 1)
        for text, fn in (("Re-layout", self.relayout), ("Fit", self.fit)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        lay.addLayout(bar)
        self.view = GraphCanvas()
        self.view.touched.connect(self._touched)
        self.view.picked.connect(self._picked)
        self.view.opened.connect(self._opened)
        self.view.menu_at.connect(self._menu)
        self.hint = QLabel(HINT)
        self.hint.setStyleSheet("color:#8b949e;font-size:11px")
        # What the clicked dot is: a card over the graph's corner.
        from PySide6.QtWidgets import QTextBrowser
        self.info = QTextBrowser(self.view)
        self.info.setOpenLinks(False)
        self.info.anchorClicked.connect(self._card_link)
        self.info.viewport().installEventFilter(self)       # a click anywhere else on the card goes to the item
        self.info.setToolTip("Click to go to this item · click a link to open it")
        self._card = None
        self.info.setStyleSheet("QTextBrowser{background:rgba(22,27,34,235);border:1px solid #30363d;border-radius:8px;"
                                "padding:8px;color:#e6edf3;font-size:12px}")
        self.info.setFixedWidth(340)
        self.info.hide()
        lay.addWidget(self.view, 1)
        lay.addWidget(self.hint)

    # ---- rendering
    def _touched(self):
        self._user_view = True

    def render_report(self, report: Report | None, keep_layout: bool = True):
        """Draw `report`. With keep_layout, nodes already on screen stay put and new ones grow out of their
        neighbours - so a graph redrawn every few seconds during a search doesn't jump around."""
        if not keep_layout or report is None:
            self._pos.clear()
            self._hidden.clear()
            self._user_view = False
        self.report = report
        self.refresh()

    def relayout(self):
        self._pos.clear()
        self._hidden.clear()
        self._user_view = False
        self.refresh()

    def refresh(self):
        if not self.report:
            self._again = self._working
            self.view.set_graph([], [], [])
            self.info.hide()
            self.hint.setText(HINT)
            return
        if self._working:
            self._again = True
            return
        data, edges = build_graph(self.report, self.categories, self.max_nodes.value())
        if self._hidden:
            data = [n for n in data if n["id"] not in self._hidden]
            edges = [e for e in edges if e[0] not in self._hidden and e[1] not in self._hidden]
        if not data:
            self.view.set_graph([], [], [])
            return
        idx = {n["id"]: i for i, n in enumerate(data)}
        links = [(idx[a], idx[b], label) for a, b, label in edges]
        job = dict(nodes=data, edges=links, report=self.report)
        if all(n["id"] in self._pos for n in data) and len(data) == len(self._pos):
            job["pos"] = [self._pos[n["id"]] for n in data]         # the same nodes: nothing to arrange
            self._show(job)
            return
        work = dict(n=len(data), edges=[(a, b) for a, b, _ in links], entity_mask=[n["entity"] is not None for n in data],
                    hub_mask=[bool(n.get("hub")) for n in data], **self._warm_start(data, links))
        if len(data) <= self.SMALL:
            job["pos"] = layout(**work)
            self._show(job)
            return
        self._working = True
        self.hint.setText(f"Arranging {len(data)} nodes…")

        def run():
            try:
                job["pos"] = layout(**work)
            except Exception:                       # never leave the graph waiting for a layout that failed
                job["pos"] = None
            try:
                self._arranged.emit(job)
            except RuntimeError:
                pass                                # the window was closed meanwhile
        threading.Thread(target=run, daemon=True, name="graph-layout").start()

    def _warm_start(self, data: list[dict], links) -> dict:
        """Nodes already on screen barely move; new ones start beside what they're linked to."""
        if not any(n["id"] in self._pos for n in data):
            return {}
        nbrs: dict[int, list[int]] = {}
        for a, b, _ in links:
            nbrs.setdefault(a, []).append(b)
            nbrs.setdefault(b, []).append(a)
        rnd, init = random.Random(len(data)), []
        for i, n in enumerate(data):
            if n["id"] in self._pos:
                init.append(self._pos[n["id"]])
                continue
            anchor = next((self._pos[data[j]["id"]] for j in nbrs.get(i, []) if data[j]["id"] in self._pos), None)
            spread = 60 if anchor else 300
            ax, ay = anchor or (0.0, 0.0)
            init.append((ax + rnd.uniform(-spread, spread), ay + rnd.uniform(-spread, spread)))
        return dict(init=init, iterations=90, temp=25.0, mobility=[0.06 if n["id"] in self._pos else 1.0 for n in data])

    def _show(self, job: dict):
        self._working = False
        if job["pos"] is not None and job["report"] is not None and self.report is not None:
            nodes = job["nodes"]
            self._pos = {n["id"]: (float(x), float(y)) for n, (x, y) in zip(nodes, job["pos"])}
            self.view.set_graph(nodes, job["edges"], job["pos"])
            self.hint.setText(f"{len(nodes)} nodes · {len(job['edges'])} links · {HINT}")
            self._highlight(self.find.text())
            if self.view.selected is None:
                self.info.hide()
            if not self._user_view:
                self.fit()
        if self._again:
            self._again = False
            self.refresh()

    def fit(self):
        self.view.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._user_view:
            QTimer.singleShot(0, self.fit)

    # ---- interaction
    def _picked(self, node: dict | None):
        if node is None:
            self.info.hide()
            return
        self._show_info(node)
        obj = node["finding"] if node["finding"] is not None else node["entity"]
        if obj is not None:
            self.node_selected.emit(obj)

    def _card_link(self, url):
        if url.scheme() == "panoptes":
            self.show_item.emit(self._card)
        else:
            self.open_url.emit(url.toString(), "")

    def eventFilter(self, watched, event):
        if watched is self.info.viewport() and event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton \
                and self._card is not None and not self.info.anchorAt(event.position().toPoint()) \
                and not self.info.textCursor().hasSelection():
            self.show_item.emit(self._card)
            return True
        return super().eventFilter(watched, event)

    @staticmethod
    def _linked(text: str) -> str:
        """Text with every web address in it as a link."""
        import html as h
        import re
        return "".join(f"<a href='{h.escape(x, quote=True)}' style='color:#58a6ff'>{h.escape(x[:90])}{'…' if len(x) > 90 else ''}</a>"
                       if x.startswith(("http://", "https://")) else h.escape(x)
                       for x in re.split(r"(https?://[^\s<>\"',]+)", text) if x)

    def _show_info(self, d: dict):
        import html as h
        self._card = d["finding"] if d["finding"] is not None else d["entity"]
        self.info.viewport().setCursor(Qt.PointingHandCursor if self._card is not None else Qt.ArrowCursor)
        f, e = d["finding"], d["entity"]
        rows: list[str] = []
        if f is not None:
            link = f.url or (f.value if f.value.startswith("http") else None)
            value = h.escape(f.value[:400])
            rows.append(f"<span style='color:#8b949e'>{h.escape(f.category)}</span> &nbsp;<b>{h.escape(f.title)}</b>")
            rows.append(f"<a href='{h.escape(link)}' style='color:#58a6ff'>{value}</a>" if link else value)
            rows.append(f"confidence <b>{int(f.confidence * 100)}%</b> · found about <i>{h.escape(str(f.target))}</i>")
            rows.append("sources: " + h.escape(", ".join(sorted(f.sources))))
            shown = 0
            for k, v in f.data.items():
                if shown >= 10 or k in ("trust_adjusted", "databases", "verified", "disputed", "http_status", "pass") or v in (None, "", [], {}):
                    continue
                text = ", ".join(map(str, v)) if isinstance(v, (list, tuple, set)) else str(v)
                rows.append(f"<span style='color:#8b949e'>{h.escape(k.replace('_', ' '))}:</span> "
                            + self._linked(text if text.startswith("http") else text[:160]))
                shown += 1
        elif e is not None:
            n = sum(1 for x in (self.report.findings.values() if self.report else []) if x.target.key() == e.key())
            info = self.report.entities.get(e.key()) if self.report else None
            rows.append(f"<span style='color:#8b949e'>{h.escape(e.kind)}</span> &nbsp;<b>{h.escape(e.value)}</b>")
            rows.append(f"{n} findings about it")
            if info:
                rows.append("searched as one of the targets" if info[1] == 0 else
                            f"found {info[1]} hop(s) away, via {h.escape(str(info[2]))}")
            rows.append("<span style='color:#8b949e'>double-click to search it again · right-click for transforms</span>")
        else:
            rows.append(f"<div style='color:#8b949e'>{h.escape(d['group'])}</div><b>{h.escape(d['label'])}</b>")
            rows.append(f"groups {self.view.neighbours(d['id'])} connected item(s)")
        if self._card is not None:
            rows.append("<a href='panoptes://item' style='color:#d4a017'>Go to this item</a>")
        self.info.setHtml("<br>".join(rows))
        self.info.document().setTextWidth(320)
        height = min(int(self.info.document().size().height()) + 24, max(120, self.view.height() - 20))
        self.info.setFixedHeight(height)
        self.info.move(10, 10)
        self.info.show()
        self.info.raise_()

    def _highlight(self, text: str):
        t = text.strip().lower()
        self.view.highlight({d["id"] for d in self.view.nodes if t in d["label"].lower()} if t else None)

    def _opened(self, d: dict):
        if d["entity"] is not None:
            self.search_entity.emit(d["entity"])
        elif d["finding"] is not None and d["finding"].url:
            self.open_url.emit(d["finding"].url, "")

    def _hide(self, d: dict):
        self._hidden.add(d["id"])
        self._pos.pop(d["id"], None)
        self.refresh()

    def _menu(self, d: dict, at):
        menu = QMenu(self)
        targets: list[Entity] = []
        if d["entity"] is not None:
            targets = [d["entity"]]
        elif d["finding"] is not None:
            targets = list(d["finding"].pivots)
            if d["finding"].url:
                u = d["finding"].url
                menu.addAction("Open in Panoptes browser", lambda: self.open_url.emit(u, "panoptes"))
                menu.addAction("Open in your default browser", lambda: self.open_url.emit(u, "system"))
        for ent in targets[:4]:
            menu.addAction(f"Search {ent.kind}: {ent.value[:40]} (add to case)", lambda e=ent: self.search_entity.emit(e))
            sub = menu.addMenu(f"Run transform on {ent.value[:30]}")
            for src in self.sources_for_kind(ent.kind):
                sub.addAction(src.name, lambda e=ent, s=src.name: self.run_transform.emit(e, s))
        menu.addSeparator()
        menu.addAction("Hide node", lambda: self._hide(d))
        menu.exec(at)
