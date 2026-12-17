"""The graph: arranged off the window's thread, drawn in one widget, and everything on it still reachable."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
np = pytest.importorskip("numpy")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from panoptes.gui.graph import GraphPanel, build_graph, layout  # noqa: E402
from panoptes.models import Entity, Finding, Report  # noqa: E402


@pytest.fixture(scope="module")
def qt():
    yield QApplication.instance() or QApplication([])


def _report(n=10):
    jane = Entity("username", "janedoe")
    r = Report(targets=[jane])
    r.entities[jane.key()] = (jane, 0, None)
    for i in range(n):
        r.add(Finding(category="account" if i % 2 else "email", title=f"Site {i}", value=f"https://site{i}.example/janedoe",
                      url=f"https://site{i}.example/janedoe", source="t", target=jane, confidence=0.9))
    return r


def _panel(qt, report):
    g = GraphPanel(lambda kind: [])
    g.resize(900, 600)
    g.show()
    g.render_report(report)
    _wait(qt, g)
    return g


def _wait(qt, g):
    end = time.time() + 20
    while g._working and time.time() < end:
        qt.processEvents()
        time.sleep(0.005)
    qt.processEvents()
    assert not g._working


def test_layout_keeps_linked_nodes_close_and_others_apart():
    edges = [(0, 1), (0, 2)] + [(1, i) for i in range(3, 20)] + [(2, i) for i in range(20, 40)]
    pos = layout(40, edges, [True] + [False] * 39, hub_mask=[False, True, True] + [False] * 37)
    assert np.isfinite(pos).all()
    own = np.linalg.norm(pos[3:20] - pos[1], axis=1).mean()
    other = np.linalg.norm(pos[3:20] - pos[2], axis=1).mean()
    assert own < other
    gaps = np.linalg.norm(pos[:, None] - pos[None], axis=-1) + np.eye(40) * 1e9
    assert gaps.min() > 5                                        # no two dots on top of each other


def test_a_grown_graph_leaves_known_nodes_where_they_were(qt):
    r = _report(10)
    g = _panel(qt, r)
    before = dict(g._pos)
    r.add(Finding(category="account", title="New", value="https://new.example/j", source="t", target=r.targets[0], confidence=0.9))
    g.render_report(r)
    _wait(qt, g)
    assert len(g._pos) == len(before) + 1
    moved = [np.hypot(*np.subtract(g._pos[k], before[k])) for k in before if k in g._pos]
    assert np.median(moved) < 60


def test_a_big_graph_is_arranged_in_the_background(qt):
    r = _report(60)
    for k in range(5):
        e = Entity("username", f"other{k}")
        r.entities[e.key()] = (e, 1, f"{r.targets[0]} → found")
        for i in range(50):
            r.add(Finding(category="account", title=f"S{k}-{i}", value=f"https://s{k}{i}.example", source="t", target=e, confidence=0.8))
    g = GraphPanel(lambda kind: [])
    g.resize(900, 600)
    g.show()
    g.render_report(r)
    assert g._working                                            # returned at once
    g.max_nodes.setValue(200)
    g.refresh()                                                  # asked again meanwhile: drawn after the first
    _wait(qt, g)
    want, _ = build_graph(r, g.categories, 200)
    assert {d["id"] for d in g.view.nodes} == {d["id"] for d in want}


def test_clear_while_arranging_stays_clear(qt):
    r = _report(40)
    for i in range(200):
        r.add(Finding(category=("account", "email", "alias", "profile", "news")[i % 5], title=f"T{i}", value=f"v{i}", source="t",
                      target=r.targets[0], confidence=0.8))
    g = GraphPanel(lambda kind: [])
    g.render_report(r)
    g.render_report(None, keep_layout=False)
    _wait(qt, g)
    assert g.view.nodes == []


def test_click_search_open_highlight_and_hide(qt):
    g = _panel(qt, _report(10))
    picked, searched, opened = [], [], []
    g.node_selected.connect(picked.append)
    g.search_entity.connect(searched.append)
    g.open_url.connect(lambda u, how: opened.append(u))
    view = g.view

    def at(i):
        x, y = view._screen()[i]
        return QPointF(x, y).toPoint()
    ent = next(i for i, d in enumerate(view.nodes) if d["entity"])
    dot = next(i for i, d in enumerate(view.nodes) if d["finding"])
    assert view.node_at(QPointF(at(dot)))["finding"] is not None
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, at(ent))
    assert str(picked[-1]) == "username:janedoe" and g.info.isVisible() and view.lit.count(True) < len(view.nodes)
    QTest.mouseDClick(view, Qt.LeftButton, Qt.NoModifier, at(ent))
    assert str(searched[-1]) == "username:janedoe"
    QTest.mouseDClick(view, Qt.LeftButton, Qt.NoModifier, at(dot))
    assert opened == [view.nodes[dot]["finding"].url]
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, view.rect().bottomRight() - view.rect().center() / 50)
    view.select(None)
    g.find.setText("site 3")
    assert sum(view.lit) == 1
    g.find.setText("")
    gone = view.nodes[dot]["id"]
    g._hide(view.nodes[dot])
    _wait(qt, g)
    assert gone not in {d["id"] for d in view.nodes}
    g.relayout()
    _wait(qt, g)
    assert gone in {d["id"] for d in view.nodes}                 # Re-layout brings hidden dots back


def test_zoom_keeps_the_point_under_the_mouse(qt):
    g = _panel(qt, _report(6))
    v, p = g.view, QPointF(300, 200)
    world = (p - v.offset) / v.scale_
    v.zoom(1.5, p)
    assert ((p - v.offset) / v.scale_ - world).manhattanLength() < 1e-6
    v.grab()                                                     # draws without an error when zoomed in, labels and all
    assert v.edge_at(QPointF(-5000, -5000)) == ""
