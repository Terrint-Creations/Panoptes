"""A picture shown large over the window. A click beside it, or Esc, closes it."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QWidget


class Lightbox(QWidget):
    open_page = Signal(str)          # the picture's own address, for "open the original"

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.image: QImage | None = None
        self.caption = ""
        self.url = ""
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.hide()

    def show_image(self, image: QImage | None, caption: str = "", url: str = ""):
        self.image, self.caption, self.url = image, caption, url
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.update()

    def set_image(self, image: QImage):
        """The picture arrived after the box was opened."""
        self.image = image
        self.update()

    def _box(self) -> QRectF:
        if self.image is None or self.image.isNull():
            return QRectF()
        room_w, room_h = self.width() * 0.9, (self.height() - 60) * 0.9
        scale = min(room_w / self.image.width(), room_h / self.image.height(), 4.0)
        w, h = self.image.width() * scale, self.image.height() * scale
        return QRectF((self.width() - w) / 2, (self.height() - 40 - h) / 2, w, h)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(0, 0, 0, 215))
        box = self._box()
        f = QFont()
        f.setPointSize(10)
        p.setFont(f)
        p.setPen(QColor("#c9d1d9"))
        if box.isNull():
            p.drawText(self.rect(), Qt.AlignCenter, "Loading the picture…" if self.image is None else "The picture can't be shown")
        else:
            p.drawImage(box, self.image)
            size = f"{self.image.width()} × {self.image.height()}"
            p.drawText(QRectF(20, box.bottom() + 8, self.width() - 40, 40), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                       " · ".join(x for x in (self.caption, size, "click beside the picture or press Esc to close") if x))
        p.end()

    def mousePressEvent(self, e):
        if not self._box().contains(e.position()):
            self.hide()                         # clicked off the picture

    def mouseDoubleClickEvent(self, e):
        if self._box().contains(e.position()) and self.url.startswith("http"):
            self.hide()
            self.open_page.emit(self.url)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Escape, Qt.Key_Space, Qt.Key_Return):
            self.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.update()
