from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter


ICONS = Path(__file__).with_name("icons")
COLORS = dict(
    canvas="#10131B", surface="#191E2A", raised="#252D3D", hover="#2C374D",
    border="#303A4D", primary="#8CBBFF", ink="#0A2041", tint="#233B62", violet="#BDA7FF",
    text="#F3F6FA", secondary="#B3BFCE", muted="#9DAABD",
    success="#6ADCA6", warning="#FFCA80", danger="#FF9499",
)
LIGHT = dict(
    canvas="#F4F6FA", surface="#FFFFFF", raised="#EDF1F7", hover="#E4EBF5",
    border="#D7DFEB", primary="#185DC4", ink="#FFFFFF", tint="#DCEAFF", violet="#6841BC",
    text="#16202C", secondary="#445268", muted="#58677B",
    success="#106842", warning="#854800", danger="#B42338",
)


def colors(widget):
    window = widget.window()
    while window.parentWidget() and window.property("lightTheme") is None:
        window = window.parentWidget().window()
    return LIGHT if window.property("lightTheme") else COLORS


@lru_cache(maxsize=48)
def icon(name, color=None) -> QIcon:
    source = QIcon(str(ICONS / f"{name}.svg"))
    if not color:
        return source
    image = source.pixmap(64, 64)
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(image.rect(), QColor(color))
    painter.end()
    return QIcon(image)


def stylesheet(theme: str = "dark") -> str:
    p = LIGHT if theme == "light" else COLORS
    return """
    * { font-family: 'Segoe UI'; font-size: 14px; color: %(text)s; }
    QMainWindow, QWidget#AppRoot, QWidget#Canvas, QScrollArea {
        background: %(canvas)s; border: none;
    }
    QDialog, QFrame#Rail { background: %(surface)s; }
    QFrame#Rail { border-right: 1px solid %(border)s; }
    QFrame#Bar { background: %(canvas)s; border-bottom: 1px solid %(border)s; }
    QFrame#Surface { background: %(surface)s; border: 1px solid %(border)s; border-radius: 16px; }
    QLabel { background: transparent; }
    QLabel#Title { font-size: 26px; font-weight: 700; }
    QLabel#Heading { font-size: 17px; font-weight: 600; }
    QFrame#Dock { background: %(surface)s; border: 1px solid %(border)s; border-radius: 16px; }
    QFrame#Line { background: %(border)s; border: none; }
    QFrame#Segment { background: %(raised)s; border-radius: 11px; }
    QFrame#SegmentHandle { background: %(tint)s; border-radius: 9px; }
    QPushButton#SegmentButton { min-height: 32px; padding: 0 7px; background: transparent; color: %(secondary)s; }
    QPushButton#SegmentButton:checked { color: %(primary)s; }
    QLabel#Hero { font-size: 32px; font-weight: 700; }
    QLabel#Strong { font-size: 15px; font-weight: 600; }
    QLabel#Brand { font-size: 19px; font-weight: 700; }
    QLabel#Overline { color: %(muted)s; font-size: 11px; letter-spacing: 1.4px; font-weight: 700; }
    QLabel#Muted { color: %(muted)s; font-size: 13px; }
    QLabel#Secondary { color: %(secondary)s; }
    QLabel#Accent { color: %(primary)s; font-weight: 600; }
    QLabel#Badge { color: %(primary)s; background: %(tint)s; border-radius: 13px; padding: 5px 12px; font-weight: 600; font-size: 13px; }
    QLabel[tone="danger"] { color: %(danger)s; }
    QLabel[tone="success"] { color: %(success)s; }
    QLabel[tone="warning"] { color: %(warning)s; }
    QLabel#Badge[tone="danger"] { background: rgba(236, 90, 104, 22); color: %(danger)s; }
    QLabel#Badge[tone="success"] { background: rgba(54, 181, 128, 22); color: %(success)s; }
    QLabel#Badge[tone="warning"] { background: rgba(222, 156, 46, 22); color: %(warning)s; }
    QPushButton { min-height: 38px; padding: 0 13px; border-radius: 11px;
        background: %(raised)s; border: 1px solid transparent; font-weight: 600; }
    QPushButton:hover { background: %(hover)s; }
    QPushButton:pressed { background: %(tint)s; }
    QPushButton[primary="true"] { background: %(primary)s; color: %(ink)s; }
    QPushButton[danger="true"] { color: %(danger)s; background: rgba(236,90,104,24); border: 1px solid rgba(236,90,104,52); }
    QPushButton[danger="true"]:hover { background: rgba(236,90,104,46); }
    QPushButton#InspectorButton:checked, QPushButton[soft="true"] { color: %(primary)s; background: %(tint)s; }
    QPushButton[large="true"] { min-height: 46px; border-radius: 13px; font-size: 15px; }
    QPushButton:disabled { border-color: transparent; }
    QPushButton#Nav, QPushButton#Theme { text-align: left; padding: 0 12px; background: transparent; color: %(secondary)s; min-height: 42px; }
    QPushButton#Nav[compact="true"], QPushButton#Theme[compact="true"] { text-align: center; padding: 0; }
    QPushButton#Nav:checked { color: %(primary)s; }
    QPushButton:disabled, QPushButton#Nav:disabled { color: %(muted)s; background: transparent; }
    QPushButton, QCheckBox { outline: none; }
    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
        min-height: 32px; padding: 3px 10px; background: %(raised)s;
        border: 1px solid %(border)s; border-radius: 10px; selection-background-color: %(primary)s;
        selection-color: %(ink)s; placeholder-text-color: %(muted)s; }
    QPlainTextEdit, QTextEdit { padding: 10px; }
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus { background: %(hover)s; }
    QSpinBox { padding-right: 30px; }
    QSpinBox::up-button, QSpinBox::down-button { width: 26px; border: none; background: transparent; }
    QSpinBox::up-button { subcontrol-position: top right; }
    QSpinBox::down-button { subcontrol-position: bottom right; }
    QSpinBox::up-arrow { image: url("%(up)s"); width: 15px; height: 15px; }
    QSpinBox::down-arrow { image: url("%(arrow)s"); width: 15px; height: 15px; }
    QComboBox { padding-right: 28px; }
    QComboBox::drop-down { width: 27px; border: none; }
    QComboBox::down-arrow { image: url("%(arrow)s"); width: 16px; height: 16px; }
    QComboBox QAbstractItemView { background: %(surface)s; border: none; padding: 0; selection-background-color: %(tint)s; selection-color: %(text)s; outline: none; }
    QComboBox QAbstractItemView::item { height: 40px; padding: 0 10px; }
    QLineEdit:disabled, QSpinBox:disabled, QPlainTextEdit:disabled { color: %(muted)s; background: %(canvas)s; }
    QListView, QTableView { background: %(surface)s; alternate-background-color: %(raised)s;
        border: 1px solid %(border)s; border-radius: 12px; outline: none; }
    QListView#Grid, QListView#Projects { background: transparent; border-color: transparent; }
    QListView::item:focus, QTableView::item:focus { color: %(primary)s; }
    QTableView::item:hover { background: %(raised)s; }
    QListView::item:selected, QTableView::item:selected { background: %(tint)s; color: %(text)s; }
    QListView#Tasks::item { padding: 8px 14px; }
    QHeaderView { background: transparent; border: none; }
    QHeaderView::section { background: %(raised)s; color: %(secondary)s; font-weight: 600; padding: 10px; border: none; }
    QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
    QScrollBar::handle:vertical { background: %(muted)s; border-radius: 3px; min-height: 30px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
    QToolTip { color: %(text)s; background: %(raised)s; border: 1px solid %(border)s; padding: 6px; }
    QSplitter::handle { background: transparent; width: 10px; height: 10px; }
    QSplitter::handle:hover { background: %(border)s; }
    """ % {**p, "up": (ICONS / "up.svg").as_posix(), "arrow": (ICONS / "down.svg").as_posix()}
