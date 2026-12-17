"""Tabs that don't fit are reached with an arrow at each end: left on the left side, right on the right side."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QTabBar, QTabWidget, QToolButton


class _Bar(QTabBar):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def tabLayoutChange(self):
        super().tabLayoutChange()
        QTimer.singleShot(0, self.owner.arrange)


class EdgeTabs(QTabWidget):
    ARROW = 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self._first = 0
        self._arranging = False
        self.setTabBar(_Bar(self))
        self.tabBar().setUsesScrollButtons(False)
        self.tabBar().setElideMode(Qt.ElideNone)
        self.tabBar().setExpanding(False)
        self.back, self.forth = QToolButton(self), QToolButton(self)
        for button, arrow, tip, step in ((self.back, "‹", "Earlier tabs", -1), (self.forth, "›", "More tabs", 1)):
            button.setText(arrow)
            button.setStyleSheet("QToolButton{color:#e6edf3;font-size:18px;font-weight:600;background:#161b22;border:none}"
                                 "QToolButton:hover{color:#d4a017}QToolButton:disabled{color:#484f58}")
            button.setToolTip(tip)
            button.setAutoRaise(True)
            button.setAutoRepeat(True)
            button.clicked.connect(lambda _=False, s=step: self.scroll(s))
            button.hide()
        self.currentChanged.connect(self._reveal)

    def minimumSizeHint(self):
        return QSize(200, super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def showEvent(self, event):
        super().showEvent(event)
        self.arrange()

    def _widths(self) -> list[int]:
        bar = self.tabBar()
        return [bar.tabSizeHint(i).width() for i in range(bar.count())]

    def _last_first(self, widths: list[int]) -> int:
        """The furthest the row may scroll: the last tab is then fully in sight."""
        room, first = self.width() - 2 * self.ARROW, len(widths)
        while first > 0 and sum(widths[first - 1:]) <= room:
            first -= 1
        return min(first, max(0, len(widths) - 1))

    def scroll(self, step: int):
        self._first += step
        self.arrange()

    def _reveal(self, i: int):
        widths = self._widths()
        if not 0 <= i < len(widths):
            return
        if i < self._first:
            self._first = i
        while self._first < i and sum(widths[self._first:i + 1]) > self.width() - 2 * self.ARROW:
            self._first += 1
        self.arrange()

    def arrange(self):
        if self._arranging:
            return
        self._arranging = True
        try:
            bar, widths = self.tabBar(), self._widths()
            fits = sum(widths) <= self.width()
            limit = 0 if fits else self._last_first(widths)
            self._first = max(0, min(self._first, limit))
            h = max(bar.sizeHint().height(), 24)
            for button in (self.back, self.forth):
                button.setVisible(not fits)
            if fits:
                bar.setGeometry(0, bar.y(), min(self.width(), max(bar.sizeHint().width(), sum(widths))), h)
                bar.clearMask()
                return
            offset = sum(widths[:self._first])
            bar.setGeometry(self.ARROW - offset, bar.y(), sum(widths) + 2, h)
            from PySide6.QtCore import QRect
            from PySide6.QtGui import QRegion
            bar.setMask(QRegion(QRect(offset, 0, self.width() - 2 * self.ARROW, h)))      # nothing shows under the arrows
            self.back.setGeometry(0, bar.y(), self.ARROW, h)
            self.forth.setGeometry(self.width() - self.ARROW, bar.y(), self.ARROW, h)
            self.back.setEnabled(self._first > 0)
            self.forth.setEnabled(self._first < limit)
            self.back.raise_()
            self.forth.raise_()
        finally:
            self._arranging = False
