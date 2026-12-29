"""Small, theme-aware visual cues shared by pages, dialogs and task feedback."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .motion import Button, GLIDE, Tween
from .theme import colors, icon


def tinted(color, alpha):
    result = QColor(color)
    result.setAlpha(alpha)
    return result


def glyph(button, name, tone="secondary"):
    button.setProperty("symbol", name)
    button.setProperty("symbolTone", tone)
    button.setIconSize(QSize(18, 18))
    button.setIcon(icon(name, colors(button)[tone]))
    return button


def refresh_glyphs(parent):
    for button in parent.findChildren(Button):
        name = button.property("symbol")
        if name:
            glyph(button, name, button.property("symbolTone"))


def line():
    divider = QFrame()
    divider.setObjectName("Line")
    divider.setFixedHeight(1)
    return divider


def text_label(text, style="Secondary"):
    widget = QLabel(text)
    widget.setObjectName(style)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


class Emblem(QWidget):
    """A semantic icon with an optional measured fraction around its perimeter."""

    def __init__(self, name, tone="primary", size=44):
        super().__init__()
        self.setFixedSize(size, size)
        self.name, self.tone = name, tone
        self.fraction = 0.
        self.transition = Tween(self, self._set_fraction)

    def set_symbol(self, name, tone):
        self.name, self.tone = name, tone
        self.update()

    def set_progress(self, fraction):
        target = min(1., max(0., float(fraction)))
        if self.transition.state() == self.transition.State.Running and self.transition.endValue() == target:
            return
        self.transition.move(self.fraction, target, 300)

    def _set_fraction(self, fraction):
        self.fraction = fraction
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = colors(self)[self.tone]
        ring = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter.setPen(QPen(tinted(color, 48), 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring)
        if self.fraction:
            pen = QPen(QColor(color), 2.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(ring, 1440, -round(5760 * self.fraction))
        painter.setBrush(tinted(color, 29))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(ring.adjusted(3, 3, -3, -3))
        inset = round(self.width() * .275)
        icon(self.name, color).paint(painter, self.rect().adjusted(inset, inset, -inset, -inset))


class Heading(QWidget):
    def __init__(self, name, title, subtitle="", tone="primary", compact=False):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.emblem = Emblem(name, tone, 40 if compact else 54)
        row.addWidget(self.emblem)
        copy = QVBoxLayout()
        copy.setSpacing(1)
        self.title = text_label(title, "Heading" if compact else "Title")
        copy.addWidget(self.title)
        self.subtitle = text_label(subtitle, "Muted" if compact else "Secondary")
        self.subtitle.setWordWrap(True)
        self.subtitle.setVisible(bool(subtitle))
        copy.addWidget(self.subtitle)
        row.addLayout(copy, 1)


class Segments(QFrame):
    """Two exclusive native buttons with one moving selection background."""

    currentIndexChanged = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("Segment")
        self.setFixedHeight(42)
        self.handle = QFrame(self)
        self.handle.setObjectName("SegmentHandle")
        self.handle.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.glide = Tween(self, self.handle.setGeometry)
        self.group = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        for i, (name, title) in enumerate((("grid", "Images"), ("caption", "Captions"))):
            button = glyph(Button(title), name)
            button.setObjectName("SegmentButton")
            button.setAccessibleName(title)
            button.setCheckable(True)
            button.installEventFilter(self)
            self.group.addButton(button, i)
            row.addWidget(button)
        self.group.button(0).setChecked(True)
        self.group.idToggled.connect(self._change)

    def currentIndex(self):
        return self.group.checkedId()

    def setCurrentIndex(self, index):
        button = self.group.button(index)
        if button:
            button.setChecked(True)

    def _change(self, index, checked):
        if checked:
            button = self.group.button(index)
            self.glide.move(self.handle.geometry(), button.geometry(), GLIDE)
            self.currentIndexChanged.emit(index)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Move, QEvent.Type.Resize) and obj.isChecked():
            self.glide.stop()
            self.handle.setGeometry(obj.geometry())
        return super().eventFilter(obj, event)
