"""Workflow list and read-only dependency panel."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHeaderView, QScrollArea, QSizePolicy,
    QTableWidget, QTableWidgetItem, QWidget,
)

from theme import AMBER, BLUE, MUTED, VIOLET, icon
from widgets import SortHeader, button, label, layout, line
from workflows import GROUPS


class WorkflowTable(QTableWidget):
    picked = Signal(object)

    def __init__(self):
        super().__init__(0, 4)
        self.setHorizontalHeaderLabels(("Workflow", "Models", "LoRAs", "Model Family"))
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setObjectName("workflows")
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(52)
        header = SortHeader(self)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.moveSection(3, 2)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        self.setColumnWidth(3, 158)
        self.horizontalHeaderItem(3).setToolTip("Families of referenced models, including disabled models")
        self.sortItems(0, Qt.AscendingOrder)
        self.setSortingEnabled(True)
        self.currentCellChanged.connect(self.show_current)
        self.selected_path = None

    def show_current(self):
        item = self.item(self.currentRow(), 0)
        workflow = item.data(Qt.UserRole) if item else None
        if workflow:
            self.selected_path = workflow.path
        self.picked.emit(workflow)

    def fill(self, rows):
        self.blockSignals(True)
        self.setSortingEnabled(False)
        self.clearContents()
        self.setRowCount(len(rows))
        selected = None
        for row, workflow in enumerate(rows):
            item = QTableWidgetItem(icon("workflow", BLUE), workflow.path.stem)
            item.setData(Qt.UserRole, workflow)
            item.setToolTip(str(workflow.path))
            self.setItem(row, 0, item)
            if workflow.path == self.selected_path:
                selected = item
            families = workflow.model_families
            family = QTableWidgetItem(", ".join(families) or "—")
            family.setToolTip("\n".join(families) or "No models referenced")
            if not families:
                family.setForeground(QColor(MUTED))
            elif "Unknown" in families:
                family.setForeground(QColor(AMBER))
            self.setItem(row, 3, family)
            for col, group in enumerate(GROUPS[:2], 1):
                refs = [r for r in workflow.references if r.group == group]
                names = [r.name + (" (disabled)" if r.disabled else "") for r in refs]
                cell = QTableWidgetItem(", ".join(names) or "—")
                cell.setToolTip("\n".join(names))
                if not refs:
                    cell.setForeground(QColor(MUTED))
                elif any(not r.entry for r in refs):
                    cell.setForeground(QColor(AMBER))
                self.setItem(row, col, cell)
        self.setSortingEnabled(True)
        if rows:
            self.setCurrentItem(selected or self.item(0, 0))
        self.blockSignals(False)
        self.show_current()


class WorkflowDetails(QFrame):
    open_entry = Signal(int)

    def __init__(self):
        super().__init__(objectName="card")
        self.setMinimumWidth(368)
        outer = layout(self, gap=0, margins=(1, 1, 1, 1))
        header = layout(horizontal=True, margins=(20, 15, 18, 15))
        header.addWidget(label("Workflow details", "heading"))
        outer.addLayout(header)
        outer.addWidget(line())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        outer.addWidget(self.scroll, 1)

    def load(self, workflow):
        paper = QWidget(objectName="paper")
        body = layout(paper, margins=(19, 16, 19, 16), gap=10)
        self.scroll.setWidget(paper)
        if not workflow:
            empty = label("Select a workflow to view its references.")
            empty.setAlignment(Qt.AlignCenter)
            body.addWidget(empty)
            return
        body.addWidget(label(workflow.path.stem, "heading", True))
        body.addWidget(label(str(workflow.path), "muted", True))
        for group, symbol, color in zip(GROUPS, ("cube", "adapter", "layers"), (BLUE, VIOLET, MUTED)):
            refs = [r for r in workflow.references if r.group == group]
            if not refs and group == GROUPS[2]:
                continue
            body.addWidget(line())
            heading = layout(horizontal=True)
            mark = label("")
            mark.setPixmap(icon(symbol, color).pixmap(18, 18))
            heading.addWidget(mark)
            heading.addWidget(label(f"{group}  ·  {len(refs)}", "caption"), 1)
            body.addLayout(heading)
            if not refs:
                body.addWidget(label("None referenced"))
            for ref in refs:
                row = layout(horizontal=True)
                info = layout(gap=2)
                info.addWidget(label(ref.name, "", True))
                info.addWidget(label(ref.filename, "muted", True))
                row.addLayout(info, 1)
                if ref.entry:
                    link = button("View", lambda checked=False, uid=ref.entry.id: self.open_entry.emit(uid),
                                  "right", "link", BLUE)
                    link.setToolTip(ref.entry["Path"])
                    link.setAccessibleName(f"View {ref.name} in the inventory")
                    row.addWidget(link)
                details = ["Disabled"] if ref.disabled else []
                if group == "Models":
                    details.append(f"Model family · {ref.family}")
                if not ref.entry:
                    details.append("Multiple matches" if ref.ambiguous else "No inventory match")
                else:
                    if ref.filename_only:
                        details.append("Filename match only")
                    if group != "Models" and ref.family != "Unknown":
                        details.append(ref.family)
                if details:
                    note = label("  ·  ".join(details), "muted", True)
                    if not ref.entry:
                        note.setStyleSheet(f"color: {AMBER}")
                    info.addWidget(note)
                body.addLayout(row)
        body.addStretch()
