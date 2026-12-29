"""Interruptible Qt motion. State changes always take effect before feedback."""
from __future__ import annotations

import sys
from math import sin, pi

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QRect, QRectF, Qt, Signal, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QLineEdit, QPushButton,
    QListView, QStyle, QStyledItemDelegate, QWidget,
)

from .theme import colors, icon

PRESS, HOVER, COLOR = 90, 130, 170
TOGGLE, GLIDE, ENTER, EXIT, SEARCH, HANDOFF, ACTION, HOLD = 220, 260, 190, 140, 280, 220, 260, 1300
Ease = QEasingCurve.Type


def system_motion() -> bool:
    if sys.platform == "win32":
        import ctypes
        enabled = ctypes.c_int()
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return bool(enabled.value)
    return bool(QApplication.style().styleHint(QStyle.StyleHint.SH_Widget_Animate))


def motion(widget):
    window = widget.window()
    while window.parentWidget() and not hasattr(window, "motion_enabled"):
        window = window.parentWidget().window()
    return getattr(window, "motion_enabled", True)


class Tween(QVariantAnimation):
    """A retained transition with one owner, reversible from its current value."""

    def __init__(self, owner, changed):
        super().__init__(owner)
        self.owner = owner
        self.valueChanged.connect(changed)
        self._apply = changed

    def move(self, start, end, duration, curve=Ease.OutCubic):
        self.stop()
        if not motion(self.owner) or not self.owner.isVisible() or start == end:
            self._apply(end)
            return
        self.blockSignals(True)
        self.setDuration(duration)
        self.setEasingCurve(curve)
        self.setStartValue(start)
        self.setEndValue(end)
        self.setCurrentTime(0)
        self.blockSignals(False)
        self._apply(start)
        self.start()

    def settle(self):
        if self.state() == self.State.Running:
            self.stop()
            self._apply(self.endValue())


class Fade(QWidget):
    """Non-interactive snapshot over the live destination, discarded after use."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
        self.fade = Tween(self, self._paint_level)

    def cover(self, image, rect, duration=HANDOFF, direction=0):
        self.image = image
        self.direction = direction
        self.level = 1.
        self.setGeometry(rect)
        self.show()
        self.raise_()
        self.fade.move(1., 0., duration, Ease.InOutQuad)

    def _paint_level(self, level):
        self.level = level
        if not level:
            self.hide()
            self.image = QPixmap()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(self.level)
        pad = round((1 - self.level) * 5) if self.direction else 0
        painter.drawPixmap(self.rect().adjusted(pad, pad, -pad, -pad).translated(
            0, -self.direction * pad), self.image)


class Combo(QComboBox):
    """Qt owns popup placement, keyboard tracking, focus and dismissal."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setView(QListView(self))
        self.setItemDelegate(QStyledItemDelegate(self))
        self.reveal = Tween(self, self._position)
        self.ghost = None
        self.popup = None

    def showPopup(self):
        if self.ghost:
            self.ghost.fade.settle()
        super().showPopup()
        popup = self.view().window()
        if popup is self.window() or not popup.isVisible() or not motion(self):
            return
        self.popup = popup
        self.target = popup.geometry()
        self.direction = 1 if self.target.center().y() >= self.mapToGlobal(self.rect().center()).y() else -1
        self._position(0.)
        self.reveal.move(0., 1., ENTER)

    def _position(self, value):
        if self.popup and self.popup.isVisible():
            offset = round((1 - value) * 6)
            self.popup.setGeometry(self.target.adjusted(offset, 0, -offset, 0).translated(
                0, -self.direction * offset))
            if QApplication.platformName() != "offscreen":
                self.popup.setWindowOpacity(.45 + .55 * value)

    def hidePopup(self):
        popup = self.popup
        self.reveal.settle()
        if popup and popup.isVisible() and motion(self) and self.isVisible():
            host = self.window()
            rect = QRect(host.mapFromGlobal(popup.pos()), popup.size())
            if host.rect().contains(rect):
                if not self.ghost:
                    self.ghost = Fade(host)
                self.ghost.cover(popup.grab(), rect, EXIT, self.direction)
        self.popup = None
        super().hidePopup()


class KeyboardMarker(QObject):
    """Show a small cue for keyboard navigation, even when input modes change in place."""

    def __init__(self, widget):
        super().__init__(widget)
        self.visible = False
        self.target = widget.viewport() if isinstance(widget, QListView) else widget
        widget.installEventFilter(self)
        if self.target is not widget:
            self.target.installEventFilter(self)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.FocusIn:
            show = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                                      Qt.FocusReason.ShortcutFocusReason)
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusOut):
            show = False
        elif kind == QEvent.Type.KeyPress:
            show = True
        else:
            return False
        if self.visible != show:
            self.visible = show
            self.target.update()
        return False

    def paint(self, painter, rect, color):
        if self.visible:
            painter.fillRect(rect.center().x() - 9, rect.bottom() - 5, 18, 2, QColor(color))


class Button(QPushButton):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.marker = KeyboardMarker(self)
        self.feedback = 0.
        self.tint = Tween(self, self._shade)
        self.pressed.connect(lambda: self._feedback(.20, PRESS))
        self.released.connect(self._rest)

    def _shade(self, value):
        self.feedback = value
        self.update()

    def _feedback(self, end, duration):
        self.tint.move(self.feedback, end, duration)

    def _rest(self):
        self._feedback(.10 if self.underMouse() else 0., HOVER)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._feedback(.10, HOVER)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._feedback(0., HOVER)

    def paintEvent(self, event):
        super().paintEvent(event)
        if (self.feedback or self.marker.visible) and self.isEnabled():
            painter = QPainter(self)
            color = colors(self)["ink" if self.property("primary") else "primary"]
            self.marker.paint(painter, self.rect(), color)
            if not self.feedback:
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setOpacity(self.feedback)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(self.rect(), 11, 11)


class ActionButton(Button):
    """Paint progress inside the original button footprint, keeping its label and size hint."""

    def __init__(self, text):
        super().__init__(text)
        self.busy = False
        self.available = True
        self.message = ""
        self.progress = None
        self.phase = self.blend = 0.
        self.transition = Tween(self, self._blend)
        self.loop = QTimer(self, interval=40)
        self.loop.timeout.connect(self._tick)
        self.reset = QTimer(self, singleShot=True, interval=1100)
        self.reset.timeout.connect(self.clear_feedback)

    def setEnabled(self, enabled):
        self.available = enabled
        super().setEnabled(enabled and not self.busy)

    def present(self, message, progress=None, *, busy=True, tone="primary"):
        entering = not self.message
        self.reset.stop()
        self.message, self.busy, self.progress, self.tone = message, busy, progress, tone
        self.setEnabled(self.available)
        self.setAccessibleDescription(message)
        if not busy:
            self.reset.start()
        if entering or (self.blend < 1 and self.transition.endValue() == 0.):
            self.transition.move(self.blend, 1., ACTION)
        self.sync_motion()
        self.update()

    def clear_feedback(self, immediate=False):
        self.reset.stop()
        self.busy = False
        self.setEnabled(self.available)
        self.setAccessibleDescription("")
        self.loop.stop()
        self.transition.stop()
        if immediate:
            self.message = ""
            self._blend(0.)
        else:
            self.transition.move(self.blend, 0., COLOR, Ease.InQuad)
            if not self.blend:
                self.message = ""

    def _blend(self, value):
        self.blend = value
        if not value and not self.busy and not self.reset.isActive():
            self.message = ""
        self.update()

    def sync_motion(self):
        if self.busy and self.progress is None and self.isVisible() and motion(self):
            if not self.loop.isActive():
                self.loop.start()
        else:
            self.loop.stop()

    def _tick(self):
        self.phase = (self.phase + .032) % 1
        self.update()

    def hideEvent(self, event):
        self.loop.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_motion()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.message or not self.blend:
            return
        p = colors(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.blend)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["tint" if self.busy else "raised"]))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 10, 10)
        painter.setPen(QColor(p[self.tone]))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.fontMetrics().elidedText(
            self.message, Qt.TextElideMode.ElideRight, self.width() - 6))
        if self.busy:
            width = self.width() - 20
            if self.progress is None:
                start, length = (.35 - .35 * sin(self.phase * 2 * pi)), .30
            else:
                start, length = 0, max(0, min(1, self.progress))
            painter.fillRect(10 + int(width * start), self.height() - 6, int(width * length), 3, QColor(p["primary"]))


class Switch(QCheckBox):
    def __init__(self, text):
        super().__init__(text)
        self.marker = KeyboardMarker(self)
        self.setAccessibleName(text)
        self.setMinimumHeight(42)

        self.level = 0.
        self.slide = Tween(self, self._level)

    def show_state(self, enabled):
        self.blockSignals(True)
        self.setChecked(enabled)
        self.blockSignals(False)
        self.slide.move(self.level, float(enabled), TOGGLE, Ease.OutBack)

    def _level(self, level):
        self.level = level
        self.update()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = colors(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.55)
        self.marker.paint(painter, self.rect(), p["primary"])
        compact = self.width() < 100
        if not compact:
            painter.setPen(QColor(p["secondary"]))
            painter.drawText(self.rect().adjusted(12, 0, -45, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        x = (self.width() - 38) / 2 if compact else self.width() - 48
        y = (self.height() - 22) / 2
        t = min(1., max(0., self.level))
        a, b = QColor(p["muted"]), QColor(p["primary"])
        color = QColor.fromRgbF(*(u + (v-u)*t for u,v in zip(a.getRgbF(), b.getRgbF())))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(x, y, 38, 22), 11, 11)
        stretch = 4 * sin(pi*t)
        painter.setBrush(QColor(p["canvas"]))
        painter.drawRoundedRect(QRectF(x+3+16*self.level-stretch/2, y+3, 16+stretch, 16), 8, 8)


class Rail(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Rail")
        self.indicator = QFrame(self)
        self.indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.indicator.lower()
        self.leading = Tween(self, self._top)
        self.trailing = Tween(self, self._bottom)
        self.active = None

    def _top(self, value):
        rect = self.indicator.geometry()
        rect.setTop(value)
        self.indicator.setGeometry(rect)

    def _bottom(self, value):
        rect = self.indicator.geometry()
        rect.setBottom(value)
        self.indicator.setGeometry(rect)

    def select(self, button, animate=True):
        self.active = button
        old, target = self.indicator.geometry(), button.geometry()
        self.leading.stop()
        self.trailing.stop()
        self.indicator.setStyleSheet(f"background: {colors(self)['tint']}; border-radius: 11px;")
        if not animate or old.width() != target.width() or not motion(self) or not self.isVisible():
            self.indicator.setGeometry(target)
            return
        up = target.top() < old.top()
        self.leading.move(old.top(), target.top(), GLIDE if up else GLIDE + 35, Ease.OutCubic if up else Ease.InOutCubic)
        self.trailing.move(old.bottom(), target.bottom(), GLIDE + 35 if up else GLIDE, Ease.InOutCubic if up else Ease.OutCubic)

    def eventFilter(self, obj, event):
        if obj is self.active and event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            self.select(obj, False)
        return super().eventFilter(obj, event)


class Search(QLineEdit):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("Search filenames and captions")
        self.setPlaceholderText("Search images and captions")
        self.setClearButtonEnabled(True)
        self.addAction(icon("search"), self.ActionPosition.LeadingPosition)
        self.setMaximumWidth(245)
        self.setToolTip("Ctrl+F to search. Escape keeps your query.")
        self.unroll = Tween(self, self.setMaximumWidth)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.unroll.move(self.width(), max(245, self.parentWidget().width() - 190), SEARCH)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if not self.text():
            self.unroll.move(self.width(), 245, SEARCH, Ease.InOutQuad)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.clearFocus()
            self.unroll.move(self.width(), 245, SEARCH, Ease.InOutQuad)
            return
        super().keyPressEvent(event)


class DeleteIndicator(QWidget):
    """A bin with a lifting lid and a progress ring driven by the actual hold."""

    def __init__(self, button):
        super().__init__()
        self.setFixedSize(80, 80)
        self.button = button
        button.progress_changed.connect(self.update)

    def paintEvent(self, event):
        level = self.button.level
        danger = QColor(colors(self)["danger"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(40, 40)
        painter.setPen(Qt.PenStyle.NoPen)
        tint = QColor(danger)
        tint.setAlpha(26)
        painter.setBrush(tint)
        painter.drawEllipse(QRectF(-33, -33, 66, 66))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(tint, 3))
        ring = QRectF(-37, -37, 74, 74)
        painter.drawEllipse(ring)
        pen = QPen(danger, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawArc(ring, 90 * 16, -round(360 * 16 * level))

        pen.setWidthF(2.2)
        painter.setPen(pen)
        bin_path = QPainterPath()
        bin_path.moveTo(-10, -5)
        bin_path.lineTo(-8.5, 10)
        bin_path.quadTo(-8.2, 13, -5, 13)
        bin_path.lineTo(5, 13)
        bin_path.quadTo(8.2, 13, 8.5, 10)
        bin_path.lineTo(10, -5)
        painter.drawPath(bin_path)
        painter.drawLine(-3, -1, -3, 7)
        painter.drawLine(3, -1, 3, 7)
        if motion(self):
            lift = 1 - (1 - min(1, level * 3)) ** 3
            painter.translate(0, -5 * lift)
            painter.rotate(-15 * lift)
        painter.drawLine(-13, -8, 13, -8)
        painter.drawRoundedRect(QRectF(-5, -13, 10, 5), 2, 2)


class HoldButton(Button):
    """Emit completion only after a single uninterrupted press."""

    progress_changed = Signal()

    completed = Signal()

    def __init__(self):
        super().__init__("Hold to delete")
        self.setProperty("danger", True)
        self.setMinimumWidth(210)
        self.setAutoDefault(False)
        self.setAccessibleDescription("Hold the button or Space for 1.3 seconds. Release early to cancel.")
        self.level = 0.
        self.hold = QVariantAnimation(self, duration=HOLD)
        self.hold.setStartValue(0.)
        self.hold.setEndValue(1.)
        self.hold.valueChanged.connect(self._level)
        self.reverse = Tween(self, self._level)
        self.hold.finished.connect(self._confirm)
        self.pressed.connect(self._begin)
        self.released.connect(self.cancel_hold)
        self.confirmed = False

    def _level(self, value):
        self.level = value
        self.progress_changed.emit()
        self.update()

    def _begin(self):
        if not self.confirmed:
            self.reverse.stop()
            self.hold.stop()
            self._level(0.)
            self.hold.start()

    def cancel_hold(self):
        if not self.confirmed:
            self.hold.stop()
            self.reverse.move(self.level, 0., COLOR)

    def _confirm(self):
        if self.isDown() and self.isVisible() and self.isEnabled() and not self.confirmed:
            self.confirmed = True
            self.setDown(False)
            self.completed.emit()

    def event(self, event):
        if event.type() in (QEvent.Type.FocusOut, QEvent.Type.Hide, QEvent.Type.WindowDeactivate,
                            QEvent.Type.UngrabMouse, QEvent.Type.EnabledChange, QEvent.Type.Leave):
            if hasattr(self, "hold"):
                self.cancel_hold()
        return super().event(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = colors(self)
        danger = QColor(palette["danger"])
        ink = QColor(palette["surface"])
        if not self.isEnabled():
            painter.setOpacity(.55)
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(frame, 13, 13)
        tint = QColor(danger)
        tint.setAlphaF(.13 + self.feedback * .45)
        painter.fillPath(shape, tint)
        outline = QColor(danger)
        outline.setAlphaF(.35 + self.feedback)
        painter.strokePath(shape, QPen(outline, 1))
        self.marker.paint(painter, self.rect(), danger)
        font = painter.font()
        font.setPixelSize(15)
        font.setBold(True)
        painter.setFont(font)
        text = "Release to cancel" if self.hold.state() == self.hold.State.Running else self.text()
        painter.setPen(danger)
        painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, text)
        if self.level:
            # Clip both the fill and the second text pass so the label stays legible across the edge.
            painter.setClipPath(shape)
            painter.setClipRect(QRectF(0, 0, self.width() * self.level, self.height()),
                                Qt.ClipOperation.IntersectClip)
            painter.fillRect(self.rect(), danger)
            painter.setPen(ink)
            painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, text)

