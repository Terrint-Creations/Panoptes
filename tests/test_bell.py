"""The search field's Enter key and the bell that rings when a search is done."""
import os
import wave
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from panoptes.gui import app, sound  # noqa: E402


@pytest.fixture(scope="module")
def qt():
    yield QApplication.instance() or QApplication([])


def test_enter_adds_the_target_and_ctrl_enter_searches(qt):
    field, searches = app.TargetField(), []
    field.submitted.connect(lambda: searches.append(field.text()))
    QTest.keyClick(field, Qt.Key_Return)
    assert field.text() == ""                                   # nothing typed, nothing to separate
    QTest.keyClicks(field, "jane@example.org")
    QTest.keyClick(field, Qt.Key_Return)
    QTest.keyClick(field, Qt.Key_Return)                        # a second press adds no empty target
    QTest.keyClicks(field, "janedoe")
    QTest.keyClick(field, Qt.Key_Enter)
    assert field.text() == "jane@example.org; janedoe; " and field.cursorPosition() == len(field.text())
    assert searches == []
    QTest.keyClick(field, Qt.Key_Return, Qt.ControlModifier)
    assert searches == ["jane@example.org; janedoe; "]


def test_enter_in_the_middle_of_a_word_does_not_split_it(qt):
    field = app.TargetField()
    field.setText("janedoe")
    field.setCursorPosition(4)
    QTest.keyClick(field, Qt.Key_Return)
    assert field.text() == "janedoe; "


def _window(on=True, pending=(), stopped=False):
    bell = QToolButton()
    bell.setCheckable(True)
    bell.setChecked(on)
    return SimpleNamespace(bell=bell, pending=list(pending), worker=SimpleNamespace(stopped=stopped))


def test_the_bell_rings_only_for_a_finished_search(qt, monkeypatch):
    rung = []
    monkeypatch.setattr(sound, "ding", lambda: rung.append(1))
    ring = app.MainWindow._ring
    ring(_window(), object())
    assert rung == [1]
    ring(_window(on=False), object())
    ring(_window(stopped=True), object())
    ring(_window(pending=["another search"]), object())
    ring(_window(), None)                                       # it failed: there is no report
    assert rung == [1]


def test_bell_sound_ships_with_the_package():
    with wave.open(str(sound.BELL)) as w:
        assert 0.5 < w.getnframes() / w.getframerate() < 3


def test_the_button_remembers(qt, monkeypatch):
    saved = {}
    cfg = SimpleNamespace(set=saved.__setitem__, save=lambda: None)
    monkeypatch.setattr(app.Config, "load", classmethod(lambda cls: cfg))
    monkeypatch.setattr(sound, "ding", lambda: saved.update(rung=saved.get("rung", 0) + 1))
    w = _window()
    w._show_bell = lambda: app.MainWindow._show_bell(w)
    w.bell.setChecked(False)
    app.MainWindow._bell_toggled(w, False)
    assert saved == {"bell": "off"} and w.bell.text() == "🔕"
    w.bell.setChecked(True)
    app.MainWindow._bell_toggled(w, True)
    assert saved == {"bell": "on", "rung": 1} and w.bell.text() == "🔔"


def test_the_window_fits_a_small_laptop(qt):
    from PySide6.QtWidgets import QLabel
    left, right = QLabel("options"), QLabel("filter")
    left.setMinimumWidth(900)
    right.setMinimumWidth(400)
    bar = app.WrappingBar(left, right)
    assert bar.minimumSizeHint().width() <= 900
    for width, below in ((1500, False), (1000, True), (1500, False)):
        bar.resize(width, 80)
        bar.show()
        qt.processEvents()
        assert bar.wrapped is below and (right.y() > left.y()) is below
