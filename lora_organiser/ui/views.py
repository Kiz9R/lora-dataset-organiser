"""Paint only visible project rows and dataset cells, including the first scan handoff."""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QWidget

from .accents import tinted
from .models import ITEM_ROLE
from .motion import HANDOFF, KeyboardMarker, Tween, motion
from .theme import colors, icon


def label(painter, rect, text, color, size=14, bold=False, align=Qt.AlignmentFlag.AlignLeft):
    font = painter.font()
    font.setPixelSize(size)
    font.setBold(bold)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter,
                     painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))


def box(painter, rect, color, radius=12, border=None):
    painter.setPen(QColor(border) if border else Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(rect, radius, radius)


PROJECT_ROLE = Qt.ItemDataRole.UserRole + 2


def cover_photo(painter, image, rect, radius):
    """Fill a decorative thumbnail. Full uncropped images remain in the inspector."""
    painter.save()
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(rect), radius, radius)
    painter.setClipPath(clip)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    scale = max(rect.width() / image.width(), rect.height() / image.height())
    crop = QRectF(0, 0, rect.width() / scale, rect.height() / scale)
    crop.moveCenter(QRectF(image.rect()).center())
    painter.drawPixmap(QRectF(rect), image, crop)
    painter.restore()


class ProjectCover(QWidget):
    """Fan out up to three cached thumbnails on selection, with an illustrated fallback."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(104)
        self.setMaximumHeight(355)
        self.images = []
        self.spread = 1.
        self.fan = Tween(self, self._spread)

    def set_photos(self, paths):
        self.images = [pic for path in paths if not (pic := QPixmap(path)).isNull()]
        self.fan.move(0., 1., 310)

    def _spread(self, value):
        self.spread = value
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = colors(self)
        bounds = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(bounds, 16, 16)
        gradient = QLinearGradient(bounds.topLeft(), bounds.bottomRight())
        gradient.setColorAt(0, tinted(p["primary"], 42))
        gradient.setColorAt(1, tinted(p["violet"], 36))
        painter.fillPath(shape, gradient)
        painter.setClipPath(shape)
        painter.translate(bounds.center())
        painter.setPen(QPen(tinted(p["primary"], 36), 1))
        for scale in (.58, .80, 1.02):
            radius = self.height() * scale
            painter.drawEllipse(QRectF(-radius, -radius, radius*2, radius*2))
        side = int(min(self.height() * .68, self.width() * .32))
        if not self.images:
            icon("collection").paint(painter, -side, -side*2//3, 2*side, 4*side//3)
            return
        for index, angle in ((2, 1), (1, -1), (0, 0)):
            if index >= len(self.images):
                continue
            painter.save()
            painter.translate(angle * side * (.45 + .28 * self.spread), abs(angle) * side * .05)
            painter.rotate(angle * (5 + 9 * self.spread))
            card = QRectF(-side/2, -side/2, side, side)
            box(painter, card.translated(0, 4), "#24091630", 12)
            box(painter, card, "#F6F9FF", 12)
            cover_photo(painter, self.images[index], card.adjusted(4, 4, -4, -4), 9)
            painter.restore()


def badge(painter, bounds, text, color):
    font = painter.font()
    font.setPixelSize(12)
    font.setBold(True)
    painter.setFont(font)
    width = min(bounds.width(), painter.fontMetrics().horizontalAdvance(text) + 22)
    pill = QRect(bounds.x(), bounds.center().y()-12, width, 24)
    box(painter, pill, tinted(color, 27), 12)
    label(painter, pill, text, color, 12, True, Qt.AlignmentFlag.AlignCenter)


class SeverityDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = colors(option.widget)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(p["tint"]))
        severity = index.data()
        tone = {"Warning": "warning", "Blocker": "danger"}.get(severity, "primary")
        badge(painter, option.rect.adjusted(10, 0, -4, 0), severity, p[tone])
        painter.restore()


class CardDelegate(QStyledItemDelegate):
    def __init__(self, parent):
        super().__init__(parent)
        self.marker = KeyboardMarker(parent)

    def sizeHint(self, option, index):
        if isinstance(self.parent(), AssetGrid):
            return self.parent().gridSize()
        return super().sizeHint(option, index)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = colors(option.widget)
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        card = option.rect.adjusted(4, 5, -5, -5)
        box(painter, card, p["tint" if selected else "hover" if hover else "surface"], 14, p["border"])
        item = index.data(ITEM_ROLE)
        if item:
            self._asset(painter, index, item, card, p, selected)
        else:
            self._project(painter, index, card, p)
        if option.state & QStyle.StateFlag.State_HasFocus:
            self.marker.paint(painter, card, p["primary"])
        painter.restore()

    def _project(self, painter, index, card, p):
        name, count, status, photos = index.data(PROJECT_ROLE)
        x, y = card.left()+14, card.center().y()
        thumb = QRect(x, y-26, 52, 52)
        photo = index.data(Qt.ItemDataRole.DecorationRole)
        if photo and not photo.isNull():
            cover_photo(painter, photo.pixmap(100, 100), thumb, 12)
        else:
            box(painter, thumb, p["raised"])
            icon("projects", p["primary"]).paint(painter, x+12, y-14, 28, 28)
        width = card.width()-124
        label(painter, QRect(x+66, y-26, width, 26), name, p["text"], 16, True)
        status_text = f"{count:,} images" if status == "Available" else status
        label(painter, QRect(x+66, y+2, width, 23), status_text,
              p["secondary" if status == "Available" else "warning"], 13)
        if index == self.parent().currentIndex():
            icon("arrow", p["primary"]).paint(painter, card.right()-34, y-10, 20, 20)

    def _asset(self, painter, index, item, card, p, selected):
        caption_view = self.parent().caption_view
        image = QRect(card.x()+7, card.y()+7, card.width()-14, 118 if not caption_view else 76)
        box(painter, image, p["canvas"], 9)
        artwork = index.data(Qt.ItemDataRole.DecorationRole)
        if artwork and not artwork.isNull():
            thumb = artwork.pixmap(320, 320)
            if not thumb.isNull():
                cover_photo(painter, thumb, image, 9)
        else:
            label(painter, image, "No preview", p["muted"], 12, align=Qt.AlignmentFlag.AlignCenter)
        if selected:
            dot = QRect(image.right()-28, image.top()+6, 23, 23)
            box(painter, dot, p["primary"], 11, p["surface"])
            icon("check", p["ink"]).paint(painter, dot.adjusted(2, 2, -2, -2))
        line = QRect(card.x()+12, image.bottom()+5, card.width()-24, 22)
        label(painter, line, item.image_relative_path, p["text"], 13, True)
        ready = item.caption_exists and not item.caption_empty
        state = "Caption ready" if ready else "Empty caption" if item.caption_exists else "Missing caption"
        if item.caption_ambiguous:
            state = "Ambiguous caption"
        if not item.image_readable:
            state = "Unreadable image"
        if caption_view and ready and item.image_readable:
            painter.setPen(QColor(p["secondary"]))
            font = painter.font()
            font.setBold(False)
            painter.setFont(font)
            painter.drawText(line.translated(0, 22).adjusted(0, 0, 0, 38), Qt.TextFlag.TextWordWrap, item.caption_text[:160])
        else:
            tone = "danger" if not item.image_readable else "success" if ready else "warning"
            badge(painter, line.translated(0, 26), state, p[tone])


class AssetGrid(QListView):
    def __init__(self):
        super().__init__()
        self.setObjectName("Grid")
        self.setAccessibleName("Dataset images")
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setItemDelegate(CardDelegate(self))
        self.setVerticalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.caption_view = False
        self.loading = False
        self.alpha = self.phase = 0.
        self.delay = QTimer(self, interval=180, singleShot=True)
        self.delay.timeout.connect(self._reveal)
        self.pulse = QTimer(self, interval=50)
        self.pulse.timeout.connect(self._tick)
        self.fade = Tween(self, self._opacity)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Reserve the vertical scrollbar even before a scan has populated the view.
        width = max(1, self.maximumViewportSize().width() - self.verticalScrollBar().sizeHint().width() - 4)
        columns = max(1, round(width / 190))
        size = QSize(width // columns, 198)
        if size != self.gridSize():
            self.setGridSize(size)

    def set_caption_view(self, index):
        self.caption_view = bool(index)
        self.viewport().update()

    def set_loading(self, loading):
        loading = loading and self.model().sourceModel().rowCount() == 0
        if self.loading == loading:
            return
        self.loading = loading
        self.delay.stop()
        self.pulse.stop()
        if loading:
            self.delay.start()
        else:
            self.fade.move(self.alpha, 0., HANDOFF)
        self.viewport().update()

    def _reveal(self):
        if self.loading:
            self.fade.move(self.alpha, 1., 150)
            self.sync_motion()

    def _opacity(self, alpha):
        self.alpha = alpha
        self.viewport().update()

    def sync_motion(self):
        if self.loading and self.isVisible() and motion(self) and not self.delay.isActive():
            self.pulse.start()
        else:
            self.pulse.stop()

    def _tick(self):
        self.phase = (self.phase + .065) % 2
        self.viewport().update()

    def hideEvent(self, event):
        self.pulse.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_motion()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.model().rowCount() and not self.alpha:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = colors(self)
        bounds = self.viewport().rect()
        if self.alpha:
            painter.setOpacity(self.alpha)
            painter.fillRect(bounds, QColor(p["canvas"]))
            w, h = self.gridSize().width(), self.gridSize().height()
            for y in range(0, bounds.height(), h):
                for col in range(max(1, bounds.width() // w)):
                    x = col*w
                    box(painter, QRect(x+4, y+5, w-9, h-10), p["surface"], 14)
                    painter.setOpacity(self.alpha * (.58 + .39 * abs(1-self.phase)))
                    height = 76 if self.caption_view else 118
                    box(painter, QRect(x+11, y+12, w-23, height), p["hover"], 9)
                    box(painter, QRect(x+16, y+height+23, 113, 10), p["hover"], 5)
                    box(painter, QRect(x+16, y+height+45, 84, 8), p["hover"], 4)
                    painter.setOpacity(self.alpha)
        elif not self.loading:
            message = ("No matches. Try another filter or search." if self.model().sourceModel().rowCount()
                       else "No images indexed. Add images to the folder and rescan.")
            glyph = "search" if self.model().sourceModel().rowCount() else "images"
            box(painter, QRect(bounds.center().x()-26, bounds.center().y()-58, 52, 52), p["tint"], 26)
            icon(glyph, p["primary"]).paint(painter, bounds.center().x()-13, bounds.center().y()-45, 26, 26)
            painter.setPen(QColor(p["muted"]))
            painter.drawText(bounds.adjusted(14, 54, -14, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, message)
