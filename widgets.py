"""Qt widgets for selecting a region and inspecting the local repair."""
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QRectF, QPointF, QSize
from PySide6.QtGui import (QColor, QIcon, QImage, QPainter, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QPushButton, QLabel, QSizePolicy, QSlider

from repair import Region

ROOT = Path(__file__).resolve().parent
MINT = "#73e5c2"
CENTER = Qt.AlignmentFlag.AlignCenter

PATHS = {
    "folder": "M2 7V5a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v1M2 7v12a2 2 0 0 0 2 2h15a2 2 0 0 0 2-2l1-8H6L4 19",
    "shield": "M12 2l8 3v6c0 5-4 9-8 11C8 20 4 16 4 11V5z M8 12l3 3 5-6",
    "box": "M3 9V4a1 1 0 0 1 1-1h5M15 3h5a1 1 0 0 1 1 1v5M21 15v5a1 1 0 0 1-1 1h-5M9 21H4a1 1 0 0 1-1-1v-5M8 12h8M12 8v8",
    "magic": "M10 4q0 9 9 9-9 0-9 9 0-9-9-9 9 0 9-9ZM19 2v6M16 5h6",
    "erase": "M3 15a2 2 0 0 1 0-3l9-9a2 2 0 0 1 3 0l6 6a2 2 0 0 1 0 3l-9 9H9zM7 8l9 9M11 21h11",
    "open": "M14 3h7v7M21 3L10 14M10 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-5",
    "plus": "M5 12h14M12 5v14",
    "minus": "M5 12h14",
}


def icon(key, color="#ced7e1"):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path stroke="{color}" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="{PATHS[key]}"/></svg>'
    pix = QPixmap(48, 48)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pix)


def label(text="", style="muted", centered=False):
    item = QLabel(text)
    item.setObjectName(style)
    item.setTextFormat(Qt.TextFormat.PlainText)
    if centered:
        item.setAlignment(CENTER)
    return item


def button(title, callback, style="", symbol="", primary=False):
    btn = QPushButton(title)
    btn.setObjectName("primary" if primary else style)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(callback)
    if symbol:
        btn.setIcon(icon(symbol, "#0c302d" if primary else "#d6e0ed"))
        btn.setIconSize(QSize(18, 18))
    return btn


def pixmap(frame):
    h, w, n = frame.shape
    fmt = QImage.Format.Format_RGB888 if n == 3 else QImage.Format.Format_RGBA8888
    return QPixmap.fromImage(QImage(frame.data, w, h, frame.strides[0], fmt).copy())


class DropArea(QWidget):
    highlighted = False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(2, 2, -2, -2)
        gradient = QRadialGradient(self.width() / 2, self.height() * .35, self.width() * .53)
        gradient.setColorAt(0, QColor("#1b3d3c" if self.highlighted else "#172b30"))
        gradient.setColorAt(1, QColor("#12171f"))
        pen = QPen(QColor(MINT if self.highlighted else "#435061"), 1.4)
        pen.setDashPattern([5, 5])
        p.setPen(pen)
        p.setBrush(gradient)
        p.drawRoundedRect(rect, 18, 18)


class Timeline(QSlider):
    """Jump directly to a clicked position and allow dragging from there."""
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            fraction = (event.position().x() - 7) / max(1, self.width() - 14)
            self.setValue(round(fraction * self.maximum()))
        super().mousePressEvent(event)


class Canvas(QWidget):
    selected = Signal(object)
    zoomChanged = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.photo = self.region = self.start = self.end = self.pan = None
        self.zoom = 1
        self.offset = QPointF()
        self.setToolTip("Drag to select. Scroll to zoom. Middle-drag to pan. Double-click to fit.")

    def show_frame(self, photo, area=None, editable=True):
        self.photo, self.region, self.editable = photo, area, editable
        self.start = self.pan = None
        self.setCursor(Qt.CursorShape.CrossCursor if editable else Qt.CursorShape.ArrowCursor)
        self.update()

    def _rect(self):
        size = self.photo.size()
        size.scale(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        w, h = size.width() * self.zoom, size.height() * self.zoom
        dx, dy = max(0., (w - self.width()) / 2), max(0., (h - self.height()) / 2)
        self.offset = QPointF(min(dx, max(-dx, self.offset.x())), min(dy, max(-dy, self.offset.y())))
        return QRectF((self.width()-w)/2, (self.height()-h)/2, w, h).translated(self.offset)

    def scale_by(self, amount, position=None):
        old = self.zoom
        self.zoom = max(1., min(12., self.zoom * amount))
        if position is None:
            position = QPointF(self.rect().center())
        delta = position - QPointF(self.rect().center())
        self.offset = delta - (delta - self.offset) * (self.zoom / old)
        self.zoomChanged.emit(self.zoom)
        self.update()

    def reset(self):
        self.offset = QPointF()
        self.scale_by(0)

    def wheelEvent(self, event):
        self.scale_by(1.25 ** (event.angleDelta().y() / 120), event.position())

    def mouseDoubleClickEvent(self, event):
        self.start = None
        self.reset()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self.pan = event.position() - self.offset
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self.editable and event.button() == Qt.MouseButton.LeftButton and self._rect().contains(event.position()):
            self.start = self.end = event.position()

    def mouseMoveEvent(self, event):
        if self.pan is not None:
            self.offset = event.position() - self.pan
        if self.start is not None:
            self.end = event.position()
        self.update()

    def mouseReleaseEvent(self, event):
        if self.pan is not None:
            self.pan = None
            self.setCursor(Qt.CursorShape.CrossCursor if self.editable else Qt.CursorShape.ArrowCursor)
        if self.start is None:
            return
        frame = self._rect()
        box = QRectF(self.start, event.position()).normalized().intersected(frame)
        self.start = None
        sx, sy = self.photo.width()/frame.width(), self.photo.height()/frame.height()
        x, y = round((box.left()-frame.left())*sx), round((box.top()-frame.top())*sy)
        w = round((box.right()-frame.left())*sx) - x
        h = round((box.bottom()-frame.top())*sy) - y
        if w >= 2 and h >= 2 and (w < self.photo.width() or h < self.photo.height()):
            self.selected.emit(Region(x, y, w, h))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#080b10"))
        if not self.photo:
            return
        frame = self._rect()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.photo.hasAlphaChannel():
            tile = QPixmap(24, 24)
            tile.fill(QColor("#303843"))
            t = QPainter(tile)
            for offset in (0, 12):
                t.fillRect(offset, offset, 12, 12, QColor("#3c4552"))
            t.end()
            p.drawTiledPixmap(frame.toRect().intersected(self.rect()), tile)
        p.drawPixmap(frame, self.photo, QRectF(self.photo.rect()))
        if self.start is not None:
            box = QRectF(self.start, self.end).normalized().intersected(frame)
        elif self.region:
            sx, sy = frame.width()/self.photo.width(), frame.height()/self.photo.height()
            a = self.region
            box = QRectF(frame.left()+a.x*sx, frame.top()+a.y*sy, a.w*sx, a.h*sy)
            if a.sparkle:
                box.adjust(-3, -3, 3, 3)
        else:
            return
        p.setPen(QPen(QColor("#123031"), 3))
        p.drawRect(box)
        p.setPen(QPen(QColor(MINT), 1.6))
        p.drawRect(box)
        p.setBrush(QColor(MINT))
        for pos in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight()):
            p.drawRect(QRectF(pos.x()-2, pos.y()-2, 4, 4))


class Detail(QWidget):
    """A matched pair of magnified crops, centered on the selected mark."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(86)
        self.setMaximumHeight(156)
        self.area = None

    def set_pair(self, area, before=None, after=None):
        self.area, self.before, self.after = area, before, after
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0c1118"))
        p.drawRoundedRect(self.rect(), 9, 9)
        p.setPen(QColor("#9eafc4"))
        if not self.area:
            icon("box", "#76899f").paint(p, self.width()//2-13, self.height()//2-28, 26, 26)
            p.drawText(self.rect().translated(0, 19), CENTER, "Select a watermark to preview")
            return
        a = self.area
        side = int(min((self.width()-8)/2, self.height()-23))
        for i, (pix, title) in enumerate(((self.before, "Before"), (self.after, "After"))):
            cx = self.width() * (.25 + i*.5)
            target = QRectF(cx-side/2, 0, side, side)
            span = max(a.w, a.h)*1.65
            x = max(0, min(pix.width()-span, a.x + (a.w-span)/2))
            y = max(0, min(pix.height()-span, a.y + (a.h-span)/2))
            source = QRectF(x, y, span, span).intersected(QRectF(pix.rect()))
            scale = side / max(source.width(), source.height())
            dest = QRectF(0, 0, scale*source.width(), scale*source.height())
            dest.moveCenter(target.center())
            p.drawPixmap(dest, pix, source)
            p.drawText(QRectF(cx-45, side, 90, 23), CENTER, title)
