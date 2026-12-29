from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QAbstractTableModel, QModelIndex, QSize, Qt, QSortFilterProxyModel
from PySide6.QtGui import QIcon

from ..domain import DatasetItem, ValidationIssue


ITEM_ROLE = Qt.ItemDataRole.UserRole + 1


class AssetListModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[DatasetItem] = []
        self._icon_cache: dict[str, QIcon] = {}

    def set_items(self, items: list[DatasetItem]) -> None:
        self.beginResetModel()
        self.items = items
        self._icon_cache.clear()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            caption = "Caption ready" if item.caption_exists and not item.caption_empty else "Needs caption"
            if item.caption_ambiguous:
                caption = "Ambiguous caption"
            return f"{item.image_relative_path}\n{caption}"
        if role == Qt.ItemDataRole.DecorationRole and item.thumbnail_path:
            if item.thumbnail_path not in self._icon_cache:
                self._icon_cache[item.thumbnail_path] = QIcon(item.thumbnail_path)
            return self._icon_cache[item.thumbnail_path]
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(190, 178)
        if role == Qt.ItemDataRole.ToolTipRole:
            dimensions = f"{item.width}×{item.height}" if item.width and item.height else "Unreadable"
            state = "Caption present" if item.caption_exists else "Caption missing"
            if item.caption_ambiguous:
                state = "Ambiguous caption. Review in Quality."
            return f"{item.image_relative_path}\n{dimensions}\n{state}"
        if role == ITEM_ROLE:
            return item
        return None


class AssetFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.query = ""
        self.state_filter = "all"

    def set_query(self, query: str) -> None:
        self.query = query.casefold().strip()
        self.invalidateFilter()

    def set_state_filter(self, state_filter: str) -> None:
        self.state_filter = state_filter
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        item = model.items[source_row]
        if self.query and self.query not in item.image_relative_path.casefold() and self.query not in item.caption_text.casefold():
            return False
        if self.state_filter == "missing" and item.caption_exists:
            return False
        if self.state_filter == "empty" and not (item.caption_exists and item.caption_empty):
            return False
        if self.state_filter == "unreadable" and item.image_readable:
            return False
        return True


class IssueTableModel(QAbstractTableModel):
    HEADERS = ("Severity", "Issue", "Affected", "What to do")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.issues: list[ValidationIssue] = []

    def set_issues(self, issues: list[ValidationIssue]) -> None:
        self.beginResetModel()
        self.issues = issues
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.issues)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        issue = self.issues[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return (
                issue.severity.value.title(), issue.title, str(len(issue.affected_item_ids)), issue.recommendation
            )[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return issue.explanation
        return None
